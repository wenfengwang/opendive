"""What the session needs from a streaming multimodal model, independent of which model it is.

The session cuts media time into fixed units. For each unit it calls `prefill` with that unit's audio and
one frame, then drains `generate` or takes one `propose` decision from a DirectBackend. The backend keeps its
own context across units; `reset` starts a new one.
All methods block and run on a worker thread, except `interrupt`, which may be called from any thread
and makes a running `generate` return early.
"""

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class Text:
    """`basis` is the `t` of the `prefill` whose frame this text was decided from, or None for the unit being generated."""

    text: str
    basis: float | None = None


@dataclass(frozen=True)
class Listening:
    """The model chose to stay silent for this unit."""


@dataclass(frozen=True)
class TurnEnd:
    """The model finished what it was saying; whatever it writes next starts a new turn."""


BackendEvent = Text | Listening | TurnEnd


@dataclass
class DirectCommand:
    """One completed line. Only the engine sets sent_id, after publication and before the next prefill."""

    line: str
    sent_id: str | None = None


@dataclass
class WithdrawInputs:
    """Withdraw pending inputs. The engine counts requests written, not actions stopped."""

    line: str
    sent_count: int = 0


DirectDecision = DirectCommand | WithdrawInputs


class DirectBackend(ABC):
    @abstractmethod
    def propose(self) -> DirectDecision | Listening | None:
        """Make one live decision instead of streaming partial text. Unsent proposals expire this unit."""


class StreamingBackend(Protocol):
    def reset(self, system_prompt: str) -> None: ...

    def add_text(self, text: str) -> None:
        """Queue text for the next `prefill`."""

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float) -> None:
        """Append one unit: mono float32 audio at 16 kHz and the frame captured for it. `t` is the unit's end time."""

    def generate(self) -> Iterator[BackendEvent]: ...

    def interrupt(self) -> None: ...
