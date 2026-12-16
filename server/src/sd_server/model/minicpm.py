"""MiniCPM-o 4.5 in full-duplex mode as a `StreamingBackend`.

One loaded model serves one session at a time: `reset` rewinds its streaming state. The duplex wrapper returns
one result per unit, so text arrives in one `Text` event per unit, not token by token. Speech synthesis is off.
"""

import time
from collections.abc import Iterator
from typing import Any

import numpy as np
from PIL import Image

from .backend import BackendEvent, Listening, Text, TurnEnd

MODEL_ID = "openbmb/MiniCPM-o-4_5"
INTERRUPTED = "[Interrupted: the user took control. Your unfinished commands were dropped.]"


class MiniCPMBackend:
    def __init__(
        self,
        model_path: str = MODEL_ID,
        *,
        device: str = "cuda",
        attn_implementation: str = "sdpa",
        max_new_tokens_per_unit: int = 20,
        decode_mode: str = "sampling",
        temperature: float = 0.7,
    ):
        import torch
        from transformers import AutoModel

        model = AutoModel.from_pretrained(
            model_path, trust_remote_code=True, attn_implementation=attn_implementation, torch_dtype=torch.bfloat16,
        )
        model.eval().to(device)
        self._torch = torch
        self.duplex = model.as_duplex(generate_audio=False)
        self.max_new_tokens = max_new_tokens_per_unit
        self.decode_mode = decode_mode
        self.temperature = temperature
        self.last_prefill: dict[str, Any] = {}
        self.last_generate: dict[str, Any] = {}
        self._texts: list[str] = []
        self._interrupted = False

    def reset(self, system_prompt: str) -> None:
        self._texts.clear()
        self._interrupted = False
        self.duplex.prepare(prefix_system_prompt=system_prompt)

    def add_text(self, text: str) -> None:
        self._texts.append(text)

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float) -> None:
        texts, self._texts = self._texts, []
        if self._interrupted:
            self._interrupted = False
            self.duplex.current_turn_ended = True
            texts.insert(0, INTERRUPTED)
        self.last_prefill = self.duplex.streaming_prefill(
            audio_waveform=audio, frame_list=[frame] if frame is not None else None,
            text_list=texts or None, max_slice_nums=1, batch_vision_feed=False,
        )
        self._sync()

    def generate(self) -> Iterator[BackendEvent]:
        started = time.perf_counter()
        result = self.duplex.streaming_generate(
            max_new_speak_tokens_per_chunk=self.max_new_tokens, decode_mode=self.decode_mode, temperature=self.temperature,
        )
        self._sync()
        self.last_generate = {**result, "wall_ms": (time.perf_counter() - started) * 1000}
        if result["is_listen"]:
            yield Listening()
            return
        if result["text"]:
            yield Text(result["text"])
        if result["end_of_turn"]:
            yield TurnEnd()

    def interrupt(self) -> None:
        self._interrupted = True

    def _sync(self) -> None:
        self._torch.cuda.synchronize()
