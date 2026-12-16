import time
from dataclasses import dataclass, field

from PIL import Image

from .base import Located


@dataclass
class FakeGrounder:
    """Answers from a table of target description to pixel position, and records every call."""

    answers: dict[str, tuple[float, float]] = field(default_factory=dict)
    delay: float = 0.0
    calls: list[tuple[tuple[int, int], str]] = field(default_factory=list)
    images: list[Image.Image] = field(default_factory=list)

    def locate(self, image: Image.Image, target: str) -> Located | None:
        self.calls.append((image.size, target))
        self.images.append(image)
        if self.delay:
            time.sleep(self.delay)
        point = self.answers.get(target)
        return None if point is None else Located(*point)
