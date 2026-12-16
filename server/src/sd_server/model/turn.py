"""A turn-based multimodal model behind `StreamingBackend`.

The model is not trained to read audio and frames as they arrive, so the backend keeps the latest frame and the
audio since the speaker started. Once `silence_units` silent units follow speech it calls `respond` once with that frame
and audio and writes the answer out as one `Text` per piece, then `TurnEnd`. Text queued with `add_text` triggers a call the same way.
`respond(system_prompt, frame, audio, texts)` yields pieces of the model's text.
"""

import time
from collections.abc import Callable, Iterable, Iterator

import numpy as np
from PIL import Image

from .backend import BackendEvent, Listening, Text, TurnEnd

Respond = Callable[[str, "Image.Image | None", "np.ndarray | None", list[str]], Iterable[str]]

INTERRUPTED = "[Interrupted: the user took control. Your unfinished commands were dropped.]"


class TurnBackend:
    def __init__(self, respond: Respond, *, silence_units: int = 1, speech_rms: float = 0.01, max_audio_seconds: float = 30.0):
        self.respond = respond
        self.silence_units = silence_units
        self.speech_rms = speech_rms
        self.max_samples = int(max_audio_seconds * 16000)
        self.last_prefill: dict = {}
        self.last_generate: dict = {}
        self.trace: list[dict] = []
        self.prompt = ""
        self._texts: list[str] = []
        self._audio: list[np.ndarray] = []
        self._frame: Image.Image | None = None
        self._speaking = False
        self._silent = 0
        self._interrupted = False

    def reset(self, system_prompt: str) -> None:
        self.prompt = system_prompt
        self._texts.clear()
        self._audio.clear()
        self.trace.clear()
        self._speaking = False
        self._silent = 0
        self._interrupted = False

    def add_text(self, text: str) -> None:
        self._texts.append(text)

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float) -> None:
        if frame is not None:
            self._frame = frame
        if audio is None or not len(audio):
            return
        if float(np.sqrt(np.mean(np.square(audio)))) >= self.speech_rms:
            self._speaking = True
            self._silent = 0
            self._audio.append(audio)
        elif self._speaking:
            self._silent += 1
            self._audio.append(audio)

    def generate(self) -> Iterator[BackendEvent]:
        self.last_generate = {}
        ready = self._speaking and self._silent >= self.silence_units
        if not ready and not self._texts:
            yield Listening()
            return
        audio = np.concatenate(self._audio)[-self.max_samples:] if self._audio and self._speaking else None
        texts = ([INTERRUPTED] if self._interrupted else []) + self._texts
        self._texts, self._audio, self._speaking, self._silent, self._interrupted = [], [], False, 0, False
        started = time.perf_counter()
        first = None
        pieces = []
        for piece in self.respond(self.prompt, self._frame, audio, texts):
            if first is None:
                first = (time.perf_counter() - started) * 1000
            pieces.append(piece)
            yield Text(piece)
        self.last_generate = {"first_piece_ms": first, "total_ms": (time.perf_counter() - started) * 1000, "audio_s": 0 if audio is None else len(audio) / 16000}
        self.trace.append({**self.last_generate, "text": "".join(pieces)})
        yield TurnEnd()

    def interrupt(self) -> None:
        self._interrupted = True
