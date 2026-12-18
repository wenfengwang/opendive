"""The probe's video: a gradient, the frame number in the top row of blocks, and a textured band that moves every frame
so that frames take several packets, like a screen being scrolled."""

import asyncio
import fractions
import time
from collections.abc import Callable

import av
import numpy as np
from aiortc import MediaStreamTrack

from sd_server.simclient import BIT_BLOCK, FRAME_BITS, read_frame_number

BAND = (300, 500)
STEP = 7


def background(width: int, height: int) -> np.ndarray:
    image = np.full((height, width, 3), 96, dtype=np.uint8)
    image[:, :, 1] = np.linspace(40, 200, width, dtype=np.uint8)[None, :]
    return image


def texture(width: int) -> np.ndarray:
    rng = np.random.default_rng(7)
    blocks = rng.integers(0, 2, size=((BAND[1] - BAND[0]) // 16 + 1, (width + 64) // 16 + 1, 1), dtype=np.uint8) * 255
    return blocks.repeat(16, axis=0).repeat(16, axis=1)[:BAND[1] - BAND[0]].repeat(3, axis=2)


def band(texture: np.ndarray, number: int, width: int) -> np.ndarray:
    shift = (number * STEP) % 64
    return texture[:, shift:shift + width]


def read_number(rgb: np.ndarray) -> int:
    return read_frame_number(rgb)


def band_error(rgb: np.ndarray, number: int, drawn: np.ndarray) -> float:
    """Mean absolute difference of the moving band from the band of frame `number`: a frame decoded against a lost
    reference shows parts of older frames there."""
    got = rgb[BAND[0]:BAND[1]:4, ::4].astype(np.int16)
    return float(np.abs(got - band(drawn, number, rgb.shape[1])[::4, ::4]).mean())


def damage(rgb: np.ndarray) -> float:
    """Mean absolute difference from the drawn picture outside the number and the moving band, on an 8-pixel grid."""
    height, width, _ = rgb.shape
    expected = background(width, height)
    rows = np.r_[BIT_BLOCK + 8:BAND[0]:8, BAND[1] + 8:height:8]
    got = rgb[rows, ::8].astype(np.int16)
    return float(np.abs(got - expected[rows, ::8]).mean())


class ProbeVideoTrack(MediaStreamTrack):
    """Paced frames; `captured[n]` is the wall time frame n was made, the ground truth for capture-to-server latency."""

    kind = "video"

    def __init__(self, width: int = 1200, height: int = 752, fps: int = 15, wall: Callable[[], float] = time.time):
        super().__init__()
        self.width, self.height, self.fps, self._wall = width, height, fps, wall
        self.captured: dict[int, float] = {}
        self.count = 0
        self._start: float | None = None
        self._background = background(width, height)
        self._texture = texture(width)

    async def recv(self) -> av.VideoFrame:
        if self._start is None:
            self._start = time.monotonic()
        delay = self._start + self.count / self.fps - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        pts = round((time.monotonic() - self._start) * 90_000)
        number = self.count
        self.captured[number] = self._wall()
        image = self._background.copy()
        image[BAND[0]:BAND[1]] = band(self._texture, number, self.width)
        for bit in range(FRAME_BITS):
            image[:BIT_BLOCK, bit * BIT_BLOCK:(bit + 1) * BIT_BLOCK] = 255 if (number >> bit) & 1 else 0
        frame = av.VideoFrame.from_ndarray(image, format="rgb24")
        frame.pts, frame.time_base = pts, fractions.Fraction(1, 90_000)
        self.count += 1
        return frame
