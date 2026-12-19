"""Single-session native policy. Only the weights survive a reset."""

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
from PIL import Image

from ..engine import EngineConfig
from ..model.backend import BackendEvent, Listening, Text, TurnEnd
from .base import MODEL_ID, load_base
from .layout import WAIT, SegmentStream, Step, Stream
from .minicpm_encoder import LayoutConfig, MiniCPMEncoder


class NativeBackend:
    def __init__(self, model_path: str = MODEL_ID, *, checkpoint: str | Path | None = None,
                 layout: str = "turns", step_seconds: float = 0.2, max_new_tokens: int = 48):
        settings = dict(layout=layout, step_seconds=step_seconds, max_output=max_new_tokens)
        if checkpoint is not None:
            self.config = LayoutConfig.load(checkpoint, **settings)
            adapter = Path(checkpoint) / "adapter"
            if not (adapter / "adapter_model.safetensors").is_file():
                raise ValueError(f"missing native adapter weights in {adapter}")
        else:
            self.config = LayoutConfig(**settings)
        self.model, self.processor = load_base(model_path)
        if checkpoint is not None:
            from peft import PeftModel

            self.model.llm = PeftModel.from_pretrained(self.model.llm, str(adapter)).merge_and_unload()
            self.model.eval()
        self._stop = threading.Event()
        self.trace: list[dict] = []
        self._texts: list[str] = []
        self._clear()

    def engine_config(self) -> EngineConfig:
        return EngineConfig(unit_seconds=self.config.step_seconds, result_frame_wait=0, fixed_steps=True)

    def _clear(self) -> None:
        self._stop.clear()
        self._texts.clear()
        self.trace.clear()
        self._frame = None
        self._stream = None
        self._cache = None
        self._next = None

    def reset(self, system_prompt: str) -> None:
        self._clear()
        self._new_stream()

    def _new_stream(self) -> None:
        encoder = MiniCPMEncoder(self.model, self.processor, self.config)
        if len(encoder.target(WAIT)) + len(encoder.end) > self.config.max_output:
            raise ValueError("native max_output cannot fit <wait> and its terminator")
        stream = SegmentStream if self.config.layout == "segments" else Stream
        self._stream = stream(encoder, self.config.context, self.config.max_output)
        self._cache = self._next = self._frame = None

    def add_text(self, text: str) -> None:
        self._texts.append(text)

    def interrupt(self) -> None:
        self._stop.set()

    def close(self) -> None:
        self._clear()
        self.model = self.processor = None

    def _forward(self, **inputs):
        out = self.model.llm(**inputs, past_key_values=self._cache, use_cache=True, logits_to_keep=1, return_dict=True)
        self._cache = out.past_key_values
        return out.logits[:, -1].argmax(dim=-1, keepdim=True)

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float) -> None:
        import torch

        self._stop.clear()
        texts, self._texts = self._texts, []
        record = dict(t=t, vision_encoded=False, vision_tokens=0, reset=False, input_tokens=0, output_tokens=0, cache_tokens=0,
                      raw="", line="", invalid=False, interrupted=False, encode_ms=0.0, prefill_ms=0.0, decode_ms=0.0)
        self.trace.append(record)
        started = time.perf_counter()
        try:
            with torch.inference_mode():
                if frame is not None:
                    rgb = frame.convert("RGB") if frame.mode != "RGB" else frame
                    key = (rgb.size, rgb.tobytes())
                    frame = None if key == self._frame else rgb
                    self._frame = key
                record["vision_encoded"] = frame is not None
                step = Step(audio if audio is not None else np.empty(0, np.float32), frame, tuple(texts))
                prefix = self._stream.observe(step)
                if prefix.reset:
                    self._cache = None
                embeddings = self._stream.encoder.embeddings(prefix.delta)
                torch.cuda.synchronize()
                encoded = time.perf_counter()
                self._next = self._forward(inputs_embeds=embeddings)
                torch.cuda.synchronize()
                record.update(reset=prefix.reset, input_tokens=embeddings.shape[1],
                              vision_tokens=sum(len(b.ids) for b in prefix.delta if b.kind == "image"),
                              encode_ms=(encoded - started) * 1000, prefill_ms=(time.perf_counter() - encoded) * 1000)
        except Exception:
            record["invalid"] = True
            self._new_stream()
            raise

    def generate(self) -> Iterator[BackendEvent]:
        import torch

        started = time.perf_counter()
        record = self.trace[-1]
        try:
            with torch.inference_mode():
                line = self._decode(record)
                torch.cuda.synchronize()
                record.update(line=line, cache_tokens=self._cache.get_seq_length(),
                              decode_ms=(time.perf_counter() - started) * 1000)
        except Exception:
            record["invalid"] = True
            self._new_stream()
            raise
        if record["interrupted"]:
            return
        if line == WAIT:
            yield Listening()
        else:
            yield Text(line)
            yield TurnEnd()

    def _decode(self, record: dict) -> str:
        import torch

        stream = self._stream
        mark = stream.used
        if self._cache.get_seq_length() != mark:
            raise RuntimeError("native cache length differs from observation prefix")
        end, = stream.encoder.end
        ids = []
        token, self._next = self._next, None
        if stream.readout and not self._stop.is_set():
            token = self._forward(input_ids=torch.tensor([stream.readout], device=token.device))
        while not self._stop.is_set() and len(ids) < self.config.max_output:
            ids.append(token.item())
            token = self._forward(input_ids=token)
            if ids[-1] == end:
                break
        ended = bool(ids) and ids[-1] == end
        raw = self.processor.tokenizer.decode(ids[:-1] if ended else ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
        # Commit, trace and dispatch share one interrupt boundary, even during a later KV rewrite.
        interrupted = self._stop.is_set()
        record.update(observed_tokens=mark, output_tokens=len(ids), raw=raw, terminated=ended, interrupted=interrupted)
        generated = tuple(ids)
        if isinstance(stream, SegmentStream):
            canonical, record["invalid"] = stream.finish(raw, generated, interrupted)
            if canonical is None:
                self._cache.crop(mark)
            elif canonical != generated:
                self._cache.crop(mark + len(stream.readout))
                self._forward(input_ids=torch.tensor([canonical], device=token.device))
            if self._cache.get_seq_length() != stream.used:
                raise RuntimeError("native cache length differs from committed segments")
            return raw if canonical is not None else WAIT
        if not interrupted and ended:
            try:
                stream.finish(raw, generated_ids=generated)
                return raw
            except ValueError:
                pass
        record["invalid"] = not interrupted
        answer = stream.finish(WAIT)
        self._cache.crop(mark)
        self._forward(input_ids=torch.tensor([answer.ids], device=token.device))
        return WAIT
