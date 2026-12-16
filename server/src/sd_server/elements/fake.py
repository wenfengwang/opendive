from dataclasses import dataclass, field

from PIL import Image

from .base import Element


@dataclass
class FakeExtractor:
    """Returns a fixed list and records every call."""

    elements: list[Element] = field(default_factory=list)
    delay: float = 0.0
    calls: list[tuple[int, int]] = field(default_factory=list)

    def extract(self, image: Image.Image) -> list[Element]:
        self.calls.append(image.size)
        if self.delay:
            import time

            time.sleep(self.delay)
        return list(self.elements)
