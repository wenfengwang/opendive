"""The user's microphone: spoken lines that play in real time, on the clock all desktops share."""

import json
import math
import threading
import time
import wave
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path
from typing import Any

import numpy as np

RATE = 16_000
HISS_DBFS = -60.0
WORD_ERR_SECONDS = 0.1


@dataclass(frozen=True)
class Clip:
    """`sound` is mono, from -1 to 1. `words` are the user's own, with `t`, `end` and `text`, in seconds from the start of the clip."""

    sound: np.ndarray
    words: tuple[dict[str, Any], ...]

    @property
    def end(self) -> float:
        return self.words[-1]["end"] if self.words else 0.0

    @property
    def asked(self) -> float:
        """When the user has said everything to the computer. A word to somebody else can still follow."""
        return max((word["end"] for word in self.words if word.get("role") != "aside"), default=0.0)


SILENT = Clip(np.zeros(0, np.float32), ())


def clip_id(line: str) -> str:
    return sha1(line.encode()).hexdigest()[:12]


def load(folder: str | Path, lines: Iterable[str] | Mapping[str, str]) -> dict[str, Clip]:
    """The clips of these lines, as `python -m voices.speak` wrote them into `folder`. A mapping gives the names of the clips if they are not those of `clip_id`."""
    names = lines if isinstance(lines, Mapping) else {line: clip_id(line) for line in lines}
    rows = map(json.loads, Path(folder, "clips.jsonl").read_text(encoding="utf-8").splitlines())
    words = {row["id"]: tuple(word for word in row["words"] if word["role"] != "other") for row in rows}
    return {line: Clip(words=words[name], sound=_sound(Path(folder, "clips", f"{name}.wav"))) for line, name in names.items()}


def _sound(path: Path) -> np.ndarray:
    with wave.open(str(path)) as file:
        if (file.getframerate(), file.getnchannels(), file.getsampwidth()) != (RATE, 1, 2):
            raise ValueError(f"{path.name} is not mono sound with 16 bits at {RATE} Hz")
        return np.frombuffer(file.readframes(file.getnframes()), "<i2").astype(np.float32) / 32768


class Voice:
    """Nobody hears a moment before it has passed, and what was heard cannot change any more.

    Between two lines there is the same quiet hiss as in the clips. Digital silence would give away that the user has finished.
    `background` can be heard all the time, also while the user speaks. It starts again when it is over.
    """

    def __init__(self, background: np.ndarray | None = None) -> None:
        self.zero = time.monotonic()
        self._lock = threading.Lock()
        self._said: list[tuple[int, np.ndarray]] = []
        self._hiss = np.random.default_rng(0).normal(0, 10 ** (HISS_DBFS / 20), 10 * RATE).astype(np.float32)
        self._background = background

    def say(self, clip: Clip) -> float:
        """Starts the clip now, and returns the monotonic time of its first sample."""
        with self._lock:
            first = math.ceil((time.monotonic() - self.zero) * RATE)
            self._said.append((first, clip.sound))
        return self.zero + first / RATE

    def hear(self, start: float, end: float) -> np.ndarray:
        """The sound between two monotonic times. Waits until `end` has passed."""
        time.sleep(max(0.0, end - time.monotonic()))
        with self._lock:
            said = [*self._said]
        a, b = (round((t - self.zero) * RATE) for t in (start, end))
        heard = np.take(self._hiss, np.arange(a, b), mode="wrap")
        for first, sound in said:
            i, j = max(a, first), min(b, first + len(sound))
            if i < j:
                heard[i - a : j - a] = sound[i - first : j - first]
        if self._background is not None:
            heard = np.clip(heard + np.take(self._background, np.arange(a, b), mode="wrap"), -1, 1)
        return heard
