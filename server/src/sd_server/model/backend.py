"""What the session needs from a streaming multimodal model, independent of which model it is.

The session cuts media time into fixed units. For each unit it calls `prefill` with that unit's audio and
one frame, then drains `generate`. The backend keeps its own context across units; `reset` starts a new one.
All methods block and run on a worker thread, except `interrupt`, which may be called from any thread
and makes a running `generate` return early.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Listening:
    """The model chose to stay silent for this unit."""


@dataclass(frozen=True)
class TurnEnd:
    """The model finished what it was saying; whatever it writes next starts a new turn."""


BackendEvent = Text | Listening | TurnEnd


class StreamingBackend(Protocol):
    def reset(self, system_prompt: str) -> None: ...

    def add_text(self, text: str) -> None:
        """Queue text for the next `prefill`."""

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float, crops: Sequence[Image.Image] = ()) -> None:
        """Append one unit: mono float32 audio at 16 kHz and the frame captured for it. `t` is the unit's end time.
        `crops` are extra pictures of parts of the screen, shown after the frame."""

    def generate(self) -> Iterator[BackendEvent]: ...

    def interrupt(self) -> None: ...
