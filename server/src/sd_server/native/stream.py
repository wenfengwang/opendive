"""The reference for running the model live: one session at a time, one unit after the other.

It runs on the base model's own streaming code and shows what the model sees and writes. It is not built for speed.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .base import MODEL_ID, load_base
from .format import AUDIO_SLOT, PROMPT, VIEW_SLOT, Action, Codec, History, Reply, Result, Settings, Span, Unit, Writer

LEAD_MS = 35


def first_choice(scores: Any) -> int:
    return int(scores.argmax())


@dataclass(frozen=True)
class Step:
    """What the model wrote in one unit. picked also has what the Writer took out again, and problem says why."""

    reply: Reply
    picked: tuple[int, ...]
    problem: str | None


class Engine:
    """A unit goes in, and what the model writes comes out. pick chooses the next token from the scores of all tokens."""

    def __init__(self, stream: "Stream", codec: Codec, pick: Callable[[Any], int] = first_choice):
        self.stream, self.codec, self.pick = stream, codec, pick

    def start(self, prompt: str = PROMPT) -> None:
        self.history = History(self.codec, self.codec.prefix(prompt))
        self.stream.start(self.history.ids)

    def step(self, sound: np.ndarray, screen: Image.Image | None = None, result: Result | None = None,
             send: Callable[[Action], bool] = lambda action: True) -> Step:
        """send gets an action as soon as it is complete and says whether it left for the desktop."""
        views = () if screen is None else (screen,) * self.stream.views(screen)
        scores = self.stream.read(self.history.observe(Unit(sound, views, result)))
        start, writer, picked = self.stream.length, Writer(self.history, send), []
        while True:
            picked.append(self.pick(scores))
            kept = len(writer.ids)
            writer.add(picked[-1])
            if writer.done:
                break
            scores = self.stream.feed(writer.ids[kept:] or picked[-1:])
        written = self.history.generated(writer.ids)
        self.stream.rewind(start)
        self.stream.feed([token for span in written for token in span.ids])
        return Step(self.codec.read_reply(written[:-1]), tuple(picked), writer.problem)


class Stream:
    """The base model's streaming steps without its voice and without its rules for generating."""

    def __init__(self, model: Any, settings: Settings):
        # as_duplex always calls this, and it would read two pickle files.
        model.init_tts = lambda *_, **__: None
        model.llm.lm_head.float().register_forward_pre_hook(lambda _, inputs: (inputs[0].float(),))
        unit_ms = round(settings.unit_seconds * 1000)
        self.duplex = model.as_duplex(generate_audio=False, chunk_ms=unit_ms, first_chunk_ms=unit_ms + LEAD_MS)
        self.model, self.decoder = model, self.duplex.decoder
        self.tiles = max(1, settings.max_views - 1)
        self.slots = {name: self.duplex.tokenizer.convert_tokens_to_ids(slot) for name, slot in (("img", VIEW_SLOT), ("audio", AUDIO_SLOT))}

    def start(self, prefix: Sequence[int]) -> None:
        self.model.reset_session(reset_token2wav_cache=False)
        self.duplex._reset_streaming_state()
        self.decoder.reset()
        self.model.init_streaming_processor()
        self.feed(prefix)

    def views(self, screen: Image.Image) -> int:
        grid = self.duplex.processor.image_processor.get_sliced_grid(screen.size, self.tiles, nerver_split=False)
        return 1 + grid[0] * grid[1] if grid else 1

    def read(self, spans: Sequence[Span]) -> Any:
        """Takes in what one unit brings, and returns the scores for the first token of the answer."""
        parts = {span.part: span for span in spans}
        screen, result = parts.get("screen"), parts.get("result")
        done = self.duplex.streaming_prefill(audio_waveform=parts["audio"].payload, frame_list=[screen.payload[0]] if screen else None,
                                             max_slice_nums=self.tiles, batch_vision_feed=True)
        if not done["success"]:
            raise RuntimeError(f"the model did not take the unit: {done['reason']}")
        scores = self.duplex.pending_logits
        read = [token for part in self.duplex.prefill_schema_tokens.pop()
                for token in ([part] if isinstance(part, int) else [self.slots[part[0]]] * part[1])]
        if result:
            scores = self.feed(result.ids)
            read += result.ids
        if read != [token for span in spans for token in span.ids]:
            raise RuntimeError("the unit was not read in the form of model-format.md")
        return scores

    def feed(self, ids: Sequence[int]) -> Any:
        return self.decoder.feed(self.decoder.embed_tokens(list(ids)), return_logits=True)[0]

    @property
    def length(self) -> int:
        return self.decoder.get_cache_length()

    def rewind(self, length: int) -> None:
        self.decoder.cache.crop(length)


def load(weights: str | Path = MODEL_ID, checkpoint: Path | None = None) -> Engine:
    """checkpoint is what training exports: format.json and a LoRA in adapter/. Without it the base model runs untrained."""
    model, processor = load_base(weights)
    settings = Settings()
    if checkpoint:
        from peft import PeftModel

        settings = Settings.load(checkpoint)
        model.llm = PeftModel.from_pretrained(model.llm, str(checkpoint / "adapter")).merge_and_unload()
    model.requires_grad_(False)
    return Engine(Stream(model, settings), Codec(processor.tokenizer, settings))
