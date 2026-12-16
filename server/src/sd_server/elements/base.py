"""A list of the things on a screen that can be pointed at, found from pixels alone, independent of which parser finds them.

An extractor reads one frame at full resolution and returns elements numbered from 1 in reading order. Boxes and
centers are pixels of the frame it was given. `kind` is "text" for a line of text and "icon" for a detected control
without a readable label; a detected control that holds text is "text" with the control's box.
`extract` blocks and runs on a worker thread.
"""

from dataclasses import dataclass
from typing import Protocol

from PIL import Image

Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Element:
    id: int
    kind: str
    text: str
    box: Box

    @property
    def center(self) -> tuple[float, float]:
        return ((self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2)


class Extractor(Protocol):
    def extract(self, image: Image.Image) -> list[Element]: ...


def reading_order(items: list[tuple[str, str, Box]]) -> list[Element]:
    """Numbers (kind, text, box) triples top to bottom, left to right within a row of similar height."""
    heights = sorted(box[3] - box[1] for _, _, box in items)
    row = max(8, heights[len(heights) // 2] * 0.6) if heights else 8
    ordered = sorted(items, key=lambda item: (round((item[2][1] + item[2][3]) / 2 / row), item[2][0]))
    return [Element(i + 1, kind, text, box) for i, (kind, text, box) in enumerate(ordered)]


def serialize(elements: list[Element], size: tuple[int, int], *, max_elements: int = 120, max_text: int = 28) -> str:
    """One line per element: `id|text|x,y`, with x,y the center on a 0..99 grid. Icons have no text: `id|icon|x,y`.

    Past `max_elements`, long lines of text are dropped first, then the rest in reading order.
    """
    kept = elements
    if len(kept) > max_elements:
        short = [e for e in kept if e.kind == "icon" or len(e.text) <= 40]
        kept = short if len(short) <= max_elements else short[:max_elements]
    width, height = size
    lines = []
    for e in kept:
        x, y = e.center
        label = "icon" if e.kind == "icon" else e.text.replace("|", "/")[:max_text]
        lines.append(f"{e.id}|{label}|{min(99, int(x / width * 100))},{min(99, int(y / height * 100))}")
    return "\n".join(lines)
