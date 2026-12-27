"""The parts of realtime.py that work inside SGLang-Omni 0.3.0. One process takes in sound and pictures, and one runs the decoder.

SGLang-Omni knows the base model and its streaming, but not the format of model-format.md. The classes here replace what it does
right before and after the decoder: a unit's tokens come from History, and each choice of the model goes through a Writer. The base
model's three rules against free choice are in SGLang-Omni's own sampler, which is never called.
"""

import json
from array import array
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from importlib.metadata import version
from itertools import groupby, islice
from pathlib import Path
from typing import Any

import torch
from safetensors.torch import load_file
from sglang.srt.managers.schedule_batch import FINISH_MATCHED_TOKEN, Req
from sglang.srt.model_executor.forward_batch_info import CaptureHiddenMode
from sglang.srt.sampling.sampling_params import SamplingParams
from sglang_omni.config import EngineArgs
from sglang_omni.models.minicpm_o import native_stages
from sglang_omni.models.minicpm_o.components import sglang_thinker
from sglang_omni.models.minicpm_o.components.streaming_perception import MiniCPMOPerceptionState, PreparedImageFeatures
from sglang_omni.models.minicpm_o.engine_builder import MiniCPMOThinkerEngineBuilder, check_window_kv_cache
from sglang_omni.models.minicpm_o.native_config import MiniCPMODuplexPipelineConfig, MiniCPMODuplexWindow, stages
from sglang_omni.models.minicpm_o.native_thinker_model_runner import MiniCPMOThinkerModelRunner
from sglang_omni.models.minicpm_o.session_adapters import ThinkerAdapter
from sglang_omni.models.minicpm_o.thinker_state import DuplexUnitRequestData, MiniCPMOThinkerSessionState
from sglang_omni.proto.session import SESSION_METADATA_KEY, SessionIdentity, TimedChunk
from sglang_omni.scheduling.engine_factory import SGLangGenerationEngineBuilder
from sglang_omni.scheduling.sglang_backend.ar_session import ARSessionBridge, ARSessionPreparation, BridgeSession, SessionUnit
from sglang_omni.scheduling.sglang_backend.output_processor import SGLangOutputProcessor
from sglang_omni.scheduling.sglang_backend.request_data import EmbeddingSpan

from .base import use_resampler
from .format import (
    AUDIO_SLOT, UNIT, UNIT_END, VIEW_POSITIONS, VIEW_SLOT, Action, Codec, ContextFull, History, Result, Settings, Span, Unit, Writer, action_to_json,
)
from .realtime import Feed, drop_oldest, is_drawn, unread
from .screens import Memory, Tiler

ENGINE = "0.3.0"
ROOM = 1024
PART = 512


@dataclass(kw_only=True)
class Senses(MiniCPMOPerceptionState):
    tiler: Tiler
    memory: Memory = field(default_factory=Memory)

    def prepare_image(self, picture: dict[str, Any]) -> PreparedImageFeatures:
        views, shapes = self.tiler(tuple(picture["size"]), picture["pixels"], self.max_slice_nums)
        return PreparedImageFeatures(pixel_values=views, tgt_sizes=shapes)

    def encode_images(self, screens: tuple[PreparedImageFeatures, ...]) -> tuple[torch.Tensor, ...]:
        def encode(views: list[torch.Tensor], shapes: torch.Tensor) -> torch.Tensor:
            return super(Senses, self).encode_images((PreparedImageFeatures(pixel_values=views, tgt_sizes=shapes),))[0]

        return tuple(self.memory(screen.pixel_values, screen.tgt_sizes, encode) for screen in screens)


class Perception(native_stages.PerceptionHooks):
    def __init__(self, *parts: Any, lora: Path | None, **options: Any):
        super().__init__(*parts, **options)
        self.tiler = Tiler(self.processor.image_processor, "cuda")
        if lora and (digest := use_resampler(self.image_encoder, lora)):
            print(f"resampler read: {digest}", flush=True)

    def open(self, identity: Any, request: Any) -> None:
        self.states[identity] = Senses(
            tokenizer=self.tokenizer, processor=self.processor, audio_encoder=self.audio_encoder, image_encoder=self.image_encoder,
            max_slice_nums=request.params["tiles"], mel_filter_bank=self.mel_filter_bank, tiler=self.tiler,
        )

    def append_batch(self, appends: list[Any]) -> list[Any]:
        done = super().append_batch(appends)
        for append in appends:
            unit, tiles = append.payload.request.metadata[SESSION_METADATA_KEY]["chunk"]["payload"], append.payload.request.params["tiles"]
            unit["rows"] = [count for picture in unit.pop("images") for count in self.tiler.rows(tuple(picture["size"]), tiles)]
            # Passing GPU memory to the other process takes help from the driver, and it lets everyone wait for a second or two while a
            # large program ends on any card of the machine. So the vectors go through host memory, and the history stays there.
            append.payload.data |= {"input_embeds": append.payload.data["input_embeds"].cpu(), "silence_unit_plan": None}
        return done


@dataclass(kw_only=True)
class State(MiniCPMOThinkerSessionState):
    history: History
    random: torch.Generator
    second: SessionIdentity | None
    feed: Feed | None = None
    given: list[int] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    read: int = 0
    read_ahead: int = 0


@dataclass(kw_only=True)
class Part(DuplexUnitRequestData):
    """Some units of the history without its old screens. The last token is given, not picked."""

    last: int


class Adapter(ThinkerAdapter):
    """Makes one request for the decoder out of each unit, and messages for Engine.step out of what the model writes.

    A history that outgrows the context loses its old screens and has to be read again from the start. To have that done in time, each
    session has a second one inside the decoder. While no unit is waiting, it reads what will be left. SGLang-Omni's drafts are made for
    such moments: any unit that arrives goes first. But a draft is thrown away afterwards, and a Part stays. The second sessions share
    room for that many tokens. One that finds none left reads the rest when it is due, and that answer may be late.
    """

    bridge: ARSessionBridge

    def __init__(self, *parts: Any, settings: Settings, room: int, **options: Any):
        super().__init__(*parts, **options)
        self.codec, self.room = Codec(self.tokenizer, settings), room
        self.unit, self.unit_end, self.audio, self.view = self.tokenizer.convert_tokens_to_ids([UNIT, UNIT_END, AUDIO_SLOT, VIEW_SLOT])

    def open(self, identity: SessionIdentity, request: Any) -> None:
        history, random = History(self.codec, self.codec.prefix(request.params["prompt"])), torch.Generator("cuda")
        random.seed()
        second = SessionIdentity(f"{identity.id}/second", identity.open_index) if self.room else None
        self.states[identity] = State(
            history=history, second=second, sampling=request.params["sampling"], speech_detector=None, random=random,
        )
        if second:
            self.states[second] = self.states[identity]
            self.bridge.sessions[second.id] = BridgeSession(session_identity=second)
            self._open_empty(second)

    def _open_empty(self, identity: SessionIdentity) -> None:
        if not self.bridge.open_streaming_session(identity.id):
            raise RuntimeError("the decoder can't take another session")

    def close(self, identity: SessionIdentity) -> None:
        state = self.states.pop(identity, None)
        if state and state.second in self.states:
            self.bridge.close_session(self.bridge.sessions[state.second.id])

    def prepare_unit(self, identity: SessionIdentity, chunk: Any, payload: Any) -> ARSessionPreparation:
        state, given = self.states[identity], chunk.payload
        *views, sound = payload.data["input_embeds"].split(VIEW_POSITIONS)
        if len(views) != sum(given["rows"]):
            raise ValueError("the screen could not be read")
        view = iter(views)
        # The pictures leave the history first. Without a copy, the sound would keep their memory.
        unit = Unit(sound.clone(), tuple(tuple(islice(view, count)) for count in given["rows"]), given["result"] and Result(**given["result"]))
        if self.window.sliding_window_mode == "off" and not state.history.fits(unit):
            state.history.shorten()
            if state.second:
                self._go_on_from_second(identity, state)
            else:
                state.read, state.kept_token_count = 0, None
        try:
            state.history.observe(unit)
        except ContextFull:
            payload.data = None
            return ARSessionPreparation(bypass_generation=True)
        return replace(super().prepare_unit(identity, chunk, payload), reset_history=state.feed is not None and not state.read)

    def _go_on_from_second(self, identity: SessionIdentity, state: State) -> None:
        """What the second session has read becomes the memory of the first. The second starts over."""
        bridge, second = self.bridge, state.second
        sessions, slots = bridge.bridge_scheduler.session_controller.sessions, bridge.bridge_scheduler.tree_cache.session.slots
        bridge.release_streaming_session(identity.id)
        sessions[identity.id] = sessions.pop(second.id)
        sessions[identity.id].session_id = identity.id
        if second.id in slots:
            slots[identity.id] = slots.pop(second.id)
        bridge.sessions[identity.id].embedding_spans, bridge.sessions[second.id].embedding_spans = bridge.sessions[second.id].embedding_spans, []
        self._open_empty(second)
        state.read, state.read_ahead, state.kept_token_count = state.read_ahead, 0, None

    def build(self, identity: SessionIdentity, chunk: Any, payload: Any) -> DuplexUnitRequestData:
        state = self.states[identity]
        state.feed, state.given = Feed(Writer(state.history, lambda action: state.actions.append(action) or True, chunk.payload["only_listen"])), chunk.payload["given"]
        spans = [*unread(state.history.spans, state.read)]
        ids = [token for span in spans for token in span.ids]
        return DuplexUnitRequestData(
            **self._request(payload, ids, self.codec.settings.max_output), unit_embedding_spans=self._places(spans), thinker_state=state,
            unit_token_index=len(ids) - 1 - ids[::-1].index(self.unit), unit_index=chunk.seq,
        )

    def _next_part(self, state: State) -> list[Span]:
        """The next units for the second session, once there are enough of them and as long as there is room."""
        room = self.room - sum(other.read_ahead for name, other in self.states.items() if name == other.second)
        spans, size = [], 0
        for span in unread(state.history.without_old_screens(), state.read_ahead):
            spans.append(span)
            size += len(span.ids)
            if size > room:
                break
            if size >= PART and span.ids == (self.unit_end,):
                return spans
        return []

    def _read_on(self, after: SessionUnit) -> None:
        """Of the sessions with something to read in advance, the one with the longest history goes next. Its context is full first."""
        states = [state for name, state in self.states.items() if name == state.second]
        states.sort(key=lambda state: sum(len(span.ids) for span in state.history.spans), reverse=True)
        following = next((state for state in states if self._next_part(state)), None)
        for state in states:
            self.bridge.sessions[state.second.id].draft_source_unit = after if state is following else None

    def build_draft(self, identity: SessionIdentity, payload: Any, chunk: Any) -> Part | None:
        state = self.states[identity]
        # One at a time, because a unit has to wait for the pass that is running.
        if identity != state.second or any(session.unit for session in self.bridge.sessions.values()):
            return None
        spans = self._next_part(state)
        ids = [token for span in spans for token in span.ids]
        return Part(
            **self._request(payload, ids[:-1], 1), unit_embedding_spans=self._places(spans), thinker_state=state,
            unit_token_index=0, is_draft=True, last=ids[-1],
        ) if ids else None

    def keep_draft(self, identity: SessionIdentity, output_ids: list[int]) -> None:
        if output_ids:
            session = self.bridge.sessions[identity.id]
            self.states[identity].read_ahead += session.unit.prompt_length + len(output_ids)
            session.unit.is_draft = False
            self._read_on(session.unit)

    def _request(self, payload: Any, ids: list[int], limit: int) -> dict[str, Any]:
        until_done = SamplingParams(max_new_tokens=limit, temperature=1.0, ignore_eos=True, skip_special_tokens=False)
        until_done.normalize(self.tokenizer)
        request = Req(payload.request_id, "", array("q", ids), until_done, vocab_size=self.vocab_size)
        request.tokenizer = self.tokenizer
        return {"req": request, "input_ids": torch.tensor(ids), "max_new_tokens": limit, "stage_payload": payload}

    def _places(self, spans: list[Span]) -> list[EmbeddingSpan]:
        """Each run of slots takes the vectors of one view, or those of the sound."""
        places, position = [], 0
        for span in spans:
            vectors = iter(span.payload if span.part == "screen" else [span.payload])
            for is_slot, run in groupby(span.ids, lambda token: token in (self.view, self.audio)):
                length = len(list(run))
                if is_slot:
                    places.append(EmbeddingSpan(start=position, end=position + length, input_embeds=next(vectors)))
                    if len(places[-1].input_embeds) != length:
                        raise ValueError(f"{length} slots for a view or a sound, but {len(places[-1].input_embeds)} vectors came")
                position += length
        return places

    def plan_history_cut(self, identity: Any, request_data: DuplexUnitRequestData, history_length: int, history_capacity: int) -> Any:
        state = self.states[identity]
        units = len(state.unit_starts)
        cut = super().plan_history_cut(identity, request_data, history_length, history_capacity)
        if cut:
            drop_oldest(state.history, units - len(state.unit_starts))
        return cut

    def stream(self, identity: Any, request_data: DuplexUnitRequestData, output: Any) -> Iterator[TimedChunk]:
        state = self.states[identity]
        while state.actions:
            yield self._message(request_data, action=action_to_json(state.actions.pop(0)))

    def flush(self, identity: Any, request_data: DuplexUnitRequestData) -> Iterator[TimedChunk]:
        state = self.states[identity]
        feed = state.feed
        if list(request_data.req.output_ids) != feed.fed:
            raise RuntimeError("the decoder did not go on from the tokens it was given")
        state.history.generated(feed.writer.ids)
        yield self._message(request_data, ids=feed.writer.ids, picked=feed.picked, problem=feed.writer.problem, odds=[odd.item() for odd in feed.odds])

    def _message(self, request_data: DuplexUnitRequestData, **told: Any) -> TimedChunk:
        return TimedChunk("text", 0, 0, request_data.unit_index, told)

    def result(self, identity: Any, request_data: DuplexUnitRequestData) -> Any:
        state, read = self.states[identity], len(request_data.req.origin_input_ids)
        state.unit_starts.append(request_data.session_history_length + request_data.unit_token_index)
        state.kept_token_count, state.read = (None, read + len(state.feed.fed)) if state.feed.stays else (read, read)
        if state.second:
            self._read_on(self.bridge.sessions[identity.id].unit)
        request_data.stage_payload.data = None
        return request_data.stage_payload


def pick(scores: torch.Tensor, requests: list[Any]) -> list[int]:
    tokens = scores.argmax(-1)
    for row, request in enumerate(requests):
        if isinstance(request.data, Part):
            tokens[row] = request.data.last
            continue
        state, count = request.data.thinker_state, len(request.data.thinker_state.feed.picked)
        how, is_given = state.sampling, count < len(state.given)
        if is_given:
            tokens[row] = state.given[count]
        if how:
            odds = (scores[row] / how["temperature"]).log_softmax(-1)
            if not is_given and is_drawn(state.history.codec.text(state.feed.fed), how["digits"]):
                tokens[row] = torch.multinomial(odds.exp(), 1, generator=state.random)
            state.feed.odds.append(odds[tokens[row]])
    return tokens.tolist()


class Runner(MiniCPMOThinkerModelRunner):
    def sample_next_token_ids(self, logits_output: Any, forward_batch: Any, schedule_batch: Any, requests: list[Any]) -> torch.Tensor:
        scores, tokens = logits_output.next_token_logits, []
        for request, token in zip(requests, pick(scores, requests), strict=True):
            if not isinstance(request.data, Part):
                feed = request.data.thinker_state.feed
                token = feed.take(token)
                if feed.writer.done:
                    request.data.req.request_finish(FINISH_MATCHED_TOKEN(token))
            tokens.append(token)
        return torch.tensor(tokens, dtype=torch.long, device=scores.device)

    def requested_capture_hidden_mode_prefill(self, schedule_batch: Any, requests: list[Any]) -> CaptureHiddenMode:
        return CaptureHiddenMode.NULL

    def requested_capture_hidden_mode_decode(self, schedule_batch: Any, requests: list[Any]) -> CaptureHiddenMode:
        return CaptureHiddenMode.NULL

    def post_process_outputs(self, result: Any, scheduler_output: Any, outputs: Any) -> None:
        pass


def merged(weights: Iterable[tuple[str, torch.Tensor]], lora: Path, device: torch.device) -> Iterator[tuple[str, torch.Tensor]]:
    """The weights with a LoRA added to them on this device."""
    config, parts = json.loads((lora / "adapter_config.json").read_text()), load_file(lora / "adapter_model.safetensors", str(device))
    for name, weight in weights:
        layer = f"base_model.model.{name.removeprefix('llm.').removesuffix('.weight')}"
        if f"{layer}.lora_A.weight" in parts:
            down, up = (parts.pop(f"{layer}.lora_{part}.weight").float() for part in "AB")
            weight = (weight.to(device).float() + up @ down * (config["lora_alpha"] / config["r"])).to(weight.dtype)
        yield name, weight
    if parts:
        raise ValueError(f"the LoRA changes {len(parts)} weights that the model doesn't have")


class Decoder(sglang_thinker.MiniCPMOThinkerForCausalLM):
    lora: Path | None = None

    def load_weights(self, weights: Iterable[tuple[str, torch.Tensor]]) -> None:
        super().load_weights(merged(weights, self.lora, next(self.parameters()).device) if self.lora else weights)


class Builder(MiniCPMOThinkerEngineBuilder):
    def __init__(self, *, window: MiniCPMODuplexWindow, settings: Settings, lora: Path | None, room: int):
        super().__init__(window=window)
        self.settings, self.lora, self.room = settings, lora, room

    def generation_defaults(self, *, dtype: str) -> dict[str, Any]:
        return super().generation_defaults(dtype=dtype) | {"enable_return_hidden_states": False}

    def pre_infra_setup(self, checkpoint_dir: str) -> None:
        super().pre_infra_setup(checkpoint_dir)
        Decoder.lora = self.lora
        # SGLang-Omni looks its own class up under this name while it starts, whatever SGLang's registry says.
        sglang_thinker.MiniCPMOThinkerForCausalLM = Decoder

    def make_model_runner(self, model_worker: Any, output_proc: Any) -> Runner:
        return Runner(model_worker, output_proc)

    def validate_after_model_setup(self, model: Any, server_args: Any) -> None:
        super().validate_after_model_setup(model, server_args)
        if not isinstance(model, Decoder):
            raise RuntimeError("SGLang-Omni has loaded its own decoder, without the LoRA")

    def make_adapters(self, model: Any) -> tuple[None, None]:
        self.adapter = Adapter(
            self.tokenizer, model.config.vocab_size, window=self.window, rotary_embedding=model.model.layers[0].self_attn.rotary_emb,
            random_seed=0, is_draft_enabled=False, settings=self.settings, room=self.room,
        )
        return None, None

    def build_runtime(self, **parts: Any) -> Any:
        check_window_kv_cache(self.window, parts["token_to_kv_pool_allocator"].get_kvcache())
        scheduler, runner = SGLangGenerationEngineBuilder.build_runtime(self, **parts | {"output_proc": SGLangOutputProcessor()})
        self.adapter.bridge = scheduler.session_bridge
        return scheduler, runner


def create_perception(model_path: str, *, gpu_id: int, lora: str | None, **options: Any) -> Any:
    native_stages.PerceptionHooks = partial(Perception, lora=lora and Path(lora))
    scheduler = native_stages.create_perception_scheduler(model_path, gpu_id=gpu_id, **options)
    if not isinstance(scheduler.session_hooks, Perception):
        raise RuntimeError("SGLang-Omni has loaded its own perception, without the checkpoint's resampler")
    return scheduler


def create_decoder(
    model_path: str, *, gpu_id: int, total_gpu_memory_fraction: float, settings: dict[str, Any], lora: str | None, room: int, **options: Any,
) -> Any:
    native_stages.MiniCPMOThinkerEngineBuilder = partial(Builder, settings=Settings(**settings), lora=lora and Path(lora), room=room)
    return native_stages.create_thinker_scheduler(model_path, gpu_id=gpu_id, total_gpu_memory_fraction=total_gpu_memory_fraction, **options)


class Pipeline(MiniCPMODuplexPipelineConfig):
    settings: dict[str, Any]
    lora: str | None
    room: int

    def stage_factory_kwargs(self, stage_name: str) -> dict[str, Any]:
        kwargs = super().stage_factory_kwargs(stage_name) | {"lora": self.lora}
        if stage_name == "thinker":
            context = self.stage_named(stage_name).engine.context_length
            tokens = self.max_sessions * context + (self.room or context)
            kwargs |= {"settings": self.settings, "room": self.room, "kv_cache_tokens": tokens}
            kwargs["server_args_overrides"] = {"max_running_requests": self.max_sessions * (2 if self.room else 1) + 1}
        return kwargs


def pipeline(weights: str | Path, settings: Settings, lora: Path | None, sessions: int, window: tuple[int, int] | None) -> Pipeline:
    if version("sglang-omni") != ENGINE:
        raise RuntimeError(f"this needs SGLang-Omni {ENGINE}, because it replaces parts of it")
    if settings.unit_seconds != 1:
        raise ValueError("SGLang-Omni only takes units of one second")
    perception, decoder, *_ = stages()
    perception.factory_path, decoder.factory_path = f"{__name__}.create_perception", f"{__name__}.create_decoder"
    decoder.next, decoder.terminal, decoder.gpu_memory_fraction = None, True, 0.85
    # The sound of all sessions is encoded in one block, which grows every second. Without a limit PyTorch keeps one of every size.
    perception.gpu_memory_fraction, perception.total_reserve_bytes = None, (8 + sessions) << 29
    context = min(settings.context, window[0] + ROOM) if window else settings.context
    decoder.engine = EngineArgs(**decoder.engine.model_dump(exclude_unset=True), context_length=context, enable_fp32_lm_head=True)
    marks = {"basic_window_high_tokens": window[0], "basic_window_low_tokens": window[1]} if window else {"sliding_window_mode": "off"}
    return Pipeline(
        model_path=str(weights), max_sessions=sessions, mps="off", window=MiniCPMODuplexWindow(**marks), stages=[perception, decoder],
        settings=asdict(settings), lora=lora and str(lora), room=0 if window else min(sessions, 2) * context,
    )
