"""MiniCPM-o 4.5, or its fine-tune Realtime-Venus-Omni (which adds `<delegate>` and `<backend>` tokens), as the front of route A.

Both have MiniCPM-o's duplex wrapper, so the loading, the session and the text-queueing rule of `MiniCPMBackend` apply
as they are; only the output is read differently: the unit's new token ids decoded with their control tokens, since
Venus's delegate tags are special tokens that the wrapper's own text drops. MiniCPM-o has no such tokens and writes
the tags as plain text when its prompt asks for them.
"""

import time

import numpy as np
from PIL import Image

from ..model.minicpm import MiniCPMBackend
from .front import Unit

DEFAULT_PROMPT = "Streaming Omni Conversation."


class OmniFront(MiniCPMBackend):
    def __init__(self, model_path: str, *, max_new_tokens_per_unit: int = 40, decode_mode: str = "sampling", temperature: float = 0.7, window: str = "basic"):
        super().__init__(model_path, max_new_tokens_per_unit=max_new_tokens_per_unit, decode_mode=decode_mode, temperature=temperature, window=window, interrupt_note=None)

    def reset(self, system: str) -> None:
        super().reset(system or DEFAULT_PROMPT)

    def unit(self, audio: np.ndarray, frame: Image.Image | None, texts: list[str]) -> Unit:
        started = time.perf_counter()
        for text in texts:
            self.add_text(text)
        self.prefill(audio, frame, time.time())
        prefilled = time.perf_counter()
        before = len(self.duplex.total_ids)
        for _ in self.generate():
            pass
        raw = self.duplex.tokenizer.decode(self.duplex.total_ids[before:], skip_special_tokens=False)
        return Unit(bool(self.last_generate.get("is_listen")), raw, bool(self.last_generate.get("end_of_turn")),
                    (prefilled - started) * 1000, (time.perf_counter() - prefilled) * 1000)
