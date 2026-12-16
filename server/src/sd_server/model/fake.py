import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from .backend import BackendEvent, Listening, Text, TurnEnd


@dataclass
class PrefillCall:
    audio_samples: int | None
    frame_size: tuple[int, int] | None
    t: float
    texts: list[str]
    crop_sizes: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class FakeBackend:
    """Replays one scripted text per unit (None means listening) and records what it was fed.

    `chunks` splits each unit's text into several `Text` events, like a model that streams tokens.
    """

    script: list[str | None]
    chunk: int = 0
    delay: float = 0.0
    prompt: str | None = None
    calls: list[PrefillCall] = field(default_factory=list)
    resets: int = 0
    interrupts: int = 0
    _pending: list[str] = field(default_factory=list)
    _unit: int = 0
    _stop: bool = False

    def reset(self, system_prompt: str) -> None:
        self.prompt = system_prompt
        self.resets += 1
        self._unit = 0
        self._pending.clear()

    def add_text(self, text: str) -> None:
        self._pending.append(text)

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float, crops: Sequence[Image.Image] = ()) -> None:
        self.calls.append(PrefillCall(None if audio is None else len(audio), None if frame is None else frame.size, t, self._pending, [c.size for c in crops]))
        self._pending = []
        self._stop = False

    def generate(self) -> Iterator[BackendEvent]:
        index, self._unit = self._unit, self._unit + 1
        text = self.script[index] if index < len(self.script) else None
        if self.delay:
            time.sleep(self.delay)
        if text is None:
            yield Listening()
            return
        size = self.chunk or len(text)
        for start in range(0, len(text), size):
            if self._stop:
                return
            yield Text(text[start:start + size])
        if text.endswith("\n"):
            yield TurnEnd()

    def interrupt(self) -> None:
        self.interrupts += 1
        self._stop = True
