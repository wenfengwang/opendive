"""MiniCPM-o 4.5 in full-duplex mode as a `StreamingBackend`.

One instance is one session: the context cache of the language model lives in the wrapper, and the audio encoder cache
and the streaming processor live in the loaded model, so two sessions need two loaded models.
`lora` is the directory of a PEFT adapter for the language model, merged into the weights at load; `slices` is the
number of high-resolution slices cut from each frame besides its overview (1 is the overview alone).
`window` is the model's own sliding window over the language model cache: "off", "basic" (drop the oldest units
when the cache passes `window_high_tokens`, down to `window_low_tokens`) or "context".

The duplex wrapper returns one result per unit, so text arrives in one `Text` event per unit, not token by token.
Text input waits until the model's turn has ended: fed mid-turn, the model repeats it as its own output.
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
        window: str = "basic",
        window_high_tokens: int = 8000,
        window_low_tokens: int = 6000,
        interrupt_note: str | None = INTERRUPTED,
        lora: str | None = None,
        slices: int = 1,
    ):
        import torch
        from transformers import AutoModel

        model = AutoModel.from_pretrained(
            model_path, trust_remote_code=True, attn_implementation=attn_implementation, torch_dtype=torch.bfloat16,
        )
        if lora:
            from peft import PeftModel

            model.llm = PeftModel.from_pretrained(model.llm, lora).merge_and_unload()
        model.eval().to(device)
        self._torch = torch
        self.duplex = model.as_duplex(
            generate_audio=False, sliding_window_mode=window,
            basic_window_high_tokens=window_high_tokens, basic_window_low_tokens=window_low_tokens,
        )
        self.slices = slices
        self.max_new_tokens = max_new_tokens_per_unit
        self.decode_mode = decode_mode
        self.temperature = temperature
        self.last_prefill: dict[str, Any] = {}
        self.last_generate: dict[str, Any] = {}
        self.trace: list[dict[str, Any]] = []
        self._texts: list[str] = []
        self._interrupted = False
        self.interrupt_note = interrupt_note

    def reset(self, system_prompt: str) -> None:
        self._texts.clear()
        self.trace.clear()
        self._interrupted = False
        self.duplex.model.reset_session(reset_token2wav_cache=False)
        self.duplex.prepare(prefix_system_prompt=system_prompt)

    def add_text(self, text: str) -> None:
        self._texts.append(text)

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float) -> None:
        if self._interrupted:
            self._interrupted = False
            self.duplex.current_turn_ended = True
            if self.interrupt_note:
                self._texts.insert(0, self.interrupt_note)
        texts = []
        if self.duplex.current_turn_ended:
            texts, self._texts = self._texts, []
        self.last_prefill = self.duplex.streaming_prefill(
            audio_waveform=audio, frame_list=[frame] if frame is not None else None,
            text_list=texts or None, max_slice_nums=self.slices, batch_vision_feed=False,
        )
        self._sync()

    def generate(self) -> Iterator[BackendEvent]:
        started = time.perf_counter()
        before = len(self.duplex.total_ids)
        result = self.duplex.streaming_generate(
            max_new_speak_tokens_per_chunk=self.max_new_tokens, decode_mode=self.decode_mode, temperature=self.temperature,
        )
        self._sync()
        tokens = self.duplex.tokenizer.convert_ids_to_tokens(self.duplex.total_ids[before:])
        self.last_generate = {**result, "wall_ms": (time.perf_counter() - started) * 1000, "tokens": tokens}
        self.trace.append({"tokens": tokens, "listen": result["is_listen"], "end_of_turn": result["end_of_turn"], "cost_llm": result["cost_llm"]})
        if result["is_listen"]:
            yield Listening()
            return
        if result["text"]:
            yield Text(result["text"])
        if result["end_of_turn"]:
            yield TurnEnd()

    def cache_tokens(self) -> int:
        return self.duplex.decoder.get_cache_length()

    def interrupt(self) -> None:
        self._interrupted = True

    def _sync(self) -> None:
        self._torch.cuda.synchronize()
