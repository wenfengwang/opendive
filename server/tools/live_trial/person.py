"""A real person in place of the recorded user: sound that arrives while they speak, and nothing that says when they are done."""

import threading
import time
import wave
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from desktops.voice import RATE

CHUNK = 320
CHUNK_SECONDS = CHUNK / RATE
LOOK_SECONDS = 0.01
QUIET = 10 ** (-46 / 20)
ABOVE_THE_ROOM, BELOW_THE_LOUDEST = 3, 0.3
PAUSE_SECONDS, SHORT_SECONDS = 0.4, 0.1


class Microphone:
    """Sound that comes over a connection, in chunks of 20 ms. It takes the place of a `Voice`, whose clock starts with the first chunk.

    `hear` waits until the sound is there, because silence in a gap would tell the model that the person has finished.
    What has been heard is dropped, unless `keep` is set. Only how loud each chunk was stays.
    """

    def __init__(self, over: threading.Event, keep: bool = False):
        self.over, self.keep = over, keep
        self.zero = 0.0
        self.levels: list[float] = []
        self.waits: list[float] = []
        self._lock = threading.Lock()
        self._held = np.zeros(0, np.int16)
        self._first = 0
        self._kept: list[bytes] = []

    def put(self, chunk: bytes) -> None:
        sound = np.frombuffer(chunk, "<i2")
        if len(sound) != CHUNK:
            raise ValueError(f"a chunk has {CHUNK} samples, not {len(sound)}")
        with self._lock:
            if not self.levels:
                self.zero = time.monotonic() - CHUNK_SECONDS
            self.levels.append(float(np.sqrt(np.mean((sound / 32768) ** 2))))
            self._held = np.append(self._held, sound)
            if self.keep:
                self._kept.append(chunk)

    def hear(self, start: float, end: float) -> np.ndarray:
        """The sound between two monotonic times, once `end` has passed. When the card is over, it doesn't wait any longer."""
        first, last = (round((t - self.zero) * RATE) for t in (start, end))
        self.over.wait(max(0.0, end - time.monotonic()))
        while CHUNK * len(self.levels) < last and not self.over.wait(LOOK_SECONDS):
            pass
        with self._lock:
            self.waits.append(max(0.0, time.monotonic() - end))
            heard = self._held[first - self._first : last - self._first].astype(np.float32) / 32768
            self._held, self._first = self._held[last - self._first :].copy(), last
        return heard

    def late(self) -> float:
        """How many seconds of sound are missing by now."""
        return max(0.0, time.monotonic() - self.zero - CHUNK_SECONDS * len(self.levels))

    def save(self, path: Path) -> None:
        with wave.open(str(path), "wb") as file:
            file.setparams((1, 2, RATE, 0, "NONE", ""))
            file.writeframes(b"".join(self._kept))


class Person:
    """Nobody knows what they still want to say. So neither silence nor the model's own word ends a card."""

    def quiet(self) -> None:
        return None

    def heard(self, until: float) -> None:
        return None

    def last(self) -> tuple[int, float]:
        return 0, 0.0


def spoken(levels: Sequence[float]) -> list[tuple[float, float]]:
    """From when to when somebody spoke, in seconds. `levels` are those of a microphone whose gain has been set to the person's voice."""
    least = max(QUIET, min(ABOVE_THE_ROOM * np.quantile(levels, 0.1), BELOW_THE_LOUDEST * max(levels)))
    loud = np.flatnonzero(np.array(levels) > least)
    spans: list[list[int]] = []
    for n in loud.tolist():
        if spans and (n - spans[-1][1]) * CHUNK_SECONDS < PAUSE_SECONDS:
            spans[-1][1] = n + 1
        else:
            spans.append([n, n + 1])
    return [(a * CHUNK_SECONDS, b * CHUNK_SECONDS) for a, b in spans if (b - a) * CHUNK_SECONDS >= SHORT_SECONDS]
