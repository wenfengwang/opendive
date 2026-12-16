"""MiniCPM-o 4.5 in full-duplex mode as a `StreamingBackend`.

One instance is one session: the context cache of the language model lives in the wrapper, and the audio encoder cache
and the streaming processor live in the loaded model, so two sessions need two loaded models.
`window` is the model's own sliding window over the language model cache: "off", "basic" (drop the oldest units
when the cache passes `window_high_tokens`, down to `window_low_tokens`) or "context".

The duplex wrapper returns one result per unit, so text arrives in one `Text` event per unit, not token by token.
Text input waits until the model's turn has ended: fed mid-turn, the model repeats it as its own output.
A unit may carry several pictures: `streaming_prefill` takes a `frame_list` and a `max_slice_nums` per picture, and feeds each as
`<image>`, 64 embeddings, `</image>` (plus `<slice>` groups when its slice count is above 1). The first is the screen, the rest are crops.
"""

import time
from collections.abc import Iterator, Sequence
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
        window: str = "off",
        window_high_tokens: int = 8000,
        window_low_tokens: int = 6000,
        frame_slices: int = 1,
        crop_slices: int = 1,
    ):
        import torch
        from transformers import AutoModel

        model = AutoModel.from_pretrained(
            model_path, trust_remote_code=True, attn_implementation=attn_implementation, torch_dtype=torch.bfloat16,
        )
        model.eval().to(device)
        self._torch = torch
        self.duplex = model.as_duplex(
            generate_audio=False, sliding_window_mode=window,
            basic_window_high_tokens=window_high_tokens, basic_window_low_tokens=window_low_tokens,
        )
        self.max_new_tokens = max_new_tokens_per_unit
        self.frame_slices = frame_slices
        self.crop_slices = crop_slices
        self.decode_mode = decode_mode
        self.temperature = temperature
        self.listen_prob_scale = 1.0
        self.last_prefill: dict[str, Any] = {}
        self.last_generate: dict[str, Any] = {}
        self.trace: list[dict[str, Any]] = []
        self._texts: list[str] = []
        self._interrupted = False

    def reset(self, system_prompt: str) -> None:
        self._texts.clear()
        self.trace.clear()
        self._interrupted = False
        self.duplex.prepare(prefix_system_prompt=system_prompt)

    def add_text(self, text: str) -> None:
        self._texts.append(text)

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float, crops: Sequence[Image.Image] = ()) -> None:
        if self._interrupted:
            self._interrupted = False
            self.duplex.current_turn_ended = True
            self._texts.insert(0, INTERRUPTED)
        texts = []
        if self.duplex.current_turn_ended:
            texts, self._texts = self._texts, []
        frames = ([frame] if frame is not None else []) + list(crops)
        slices = ([self.frame_slices] if frame is not None else []) + [self.crop_slices] * len(crops)
        self.last_prefill = self.duplex.streaming_prefill(
            audio_waveform=audio, frame_list=frames or None,
            text_list=texts or None, max_slice_nums=slices or 1, batch_vision_feed=False,
        )
        self._sync()

    def generate(self) -> Iterator[BackendEvent]:
        started = time.perf_counter()
        before = len(self.duplex.total_ids)
        result = self.duplex.streaming_generate(
            max_new_speak_tokens_per_chunk=self.max_new_tokens, decode_mode=self.decode_mode, temperature=self.temperature,
            listen_prob_scale=self.listen_prob_scale,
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

    def grounder(self, max_slice_nums: int = 9):
        """A grounder on the weights this backend already holds: no second copy in GPU memory."""
        from ..grounding.minicpm import MiniCPMGrounder

        return MiniCPMGrounder(self.duplex.model, self.duplex.tokenizer, max_slice_nums=max_slice_nums)

    def cache_tokens(self) -> int:
        return self.duplex.decoder.get_cache_length()

    def interrupt(self) -> None:
        self._interrupted = True

    def _sync(self) -> None:
        self._torch.cuda.synchronize()
