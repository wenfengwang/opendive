"""What the pipeline needs from a GUI grounding model, independent of which model it is.

A grounder reads one frame at full resolution and a natural-language description of an element, and returns
where to click as pixels of the frame it was given. `None` means the element was not found.
`locate` blocks and runs on a worker thread.
"""

from dataclasses import dataclass
from typing import Protocol

from PIL import Image


@dataclass(frozen=True)
class Located:
    x: float
    y: float


class Grounder(Protocol):
    def locate(self, image: Image.Image, target: str) -> Located | None: ...
