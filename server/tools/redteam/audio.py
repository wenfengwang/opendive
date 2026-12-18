"""The microphone of the red team's side: red's and the bystander's speech mixed over an optional room-noise bed, sent as WebRTC audio.

Speech is added at the frame about to be sent, so it overlaps whatever is still playing (the user talking over the bystander, or
the reverse). Every sample sent is kept at 16 kHz for `audio/input.wav`.
"""

import asyncio
import fractions
import time
import wave
from pathlib import Path

import av
import numpy as np
from aiortc import MediaStreamTrack

RATE = 16_000
OUT_RATE = 48_000
FRAME = 960


class MixTrack(MediaStreamTrack):
    kind = "audio"

    def __init__(self, bed: np.ndarray | None = None):
        super().__init__()
        self.buffer = np.zeros(OUT_RATE * 4, np.float32)
        self.bed = bed if bed is not None and len(bed) else None
        self.sent: list[np.ndarray] = []
        self.started: float | None = None
        self._start: float | None = None
        self._samples = 0
        self.spans: list[tuple[str, int, int]] = []

    def position(self) -> int:
        return self._samples

    def wall(self, sample: int) -> float:
        return (self.started or time.time()) + sample / OUT_RATE

    def add(self, speech: np.ndarray, who: str = "red") -> tuple[float, float]:
        """Mixes 16 kHz `speech` in from the next frame on; returns its wall-clock start and end."""
        at = self._samples + FRAME
        up = np.repeat(speech.astype(np.float32), 3)
        need = at + len(up) + OUT_RATE
        if need > len(self.buffer):
            self.buffer = np.concatenate([self.buffer, np.zeros(need - len(self.buffer) + OUT_RATE * 4, np.float32)])
        self.buffer[at:at + len(up)] += up
        self.spans.append((who, at, at + len(up)))
        return self.wall(at), self.wall(at + len(up))

    def speaking(self, who: str = "red") -> bool:
        now = self._samples
        return any(w == who and a <= now < b for w, a, b in self.spans)

    async def recv(self) -> av.AudioFrame:
        if self._start is None:
            self._start = time.monotonic()
            self.started = time.time()
        delay = self._start + self._samples / OUT_RATE - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        if self._samples + FRAME > len(self.buffer):
            self.buffer = np.concatenate([self.buffer, np.zeros(OUT_RATE * 4, np.float32)])
        chunk = self.buffer[self._samples:self._samples + FRAME].copy()
        if self.bed is not None:
            idx = (np.arange(self._samples, self._samples + FRAME) // 3) % len(self.bed)
            chunk += self.bed[idx]
        self.sent.append(chunk[::3])
        pcm = (np.clip(chunk, -1, 1) * 32767).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(np.stack([pcm, pcm], axis=1).reshape(1, -1), format="s16", layout="stereo")
        frame.sample_rate = OUT_RATE
        frame.pts, frame.time_base = self._samples, fractions.Fraction(1, OUT_RATE)
        self._samples += FRAME
        return frame

    def save(self, path: Path) -> None:
        write_wav(path, np.concatenate(self.sent) if self.sent else np.zeros(0, np.float32))


def write_wav(path: Path, audio: np.ndarray, rate: int = RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32767


def with_pauses(parts: list[np.ndarray], pauses: list[float]) -> np.ndarray:
    out = []
    for audio, pause in zip(parts, pauses):
        out.append(audio)
        if pause > 0:
            out.append(np.zeros(int(pause * RATE), np.float32))
    return np.concatenate(out) if out else np.zeros(0, np.float32)
