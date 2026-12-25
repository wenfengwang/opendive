import json
import math
import random
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import audio as au
from .bank import home

PROFILES = ("clean", "laptop_quiet", "laptop_office", "cafe", "far_field")


@dataclass(frozen=True)
class Profile:
    distance: tuple[float, float]
    noise: tuple[str, ...]
    snr_db: tuple[float, float]
    gain_db: tuple[float, float]
    mic: bool
    agc: bool


SETTINGS = {
    "laptop_quiet": Profile((0.4, 0.8), ("room",), (32.0, 42.0), (0.0, 0.0), True, True),
    "laptop_office": Profile((0.4, 0.8), ("office",), (14.0, 24.0), (0.0, 0.0), True, True),
    "cafe": Profile((0.4, 0.8), ("cafe",), (6.0, 14.0), (0.0, 0.0), True, True),
    "far_field": Profile((2.0, 4.5), ("room", "office"), (22.0, 30.0), (-16.0, -10.0), True, False),
}
SPEECH_DBFS = -26.0
MIC_DBFS = -72.0
CLOSE = 0.5
QUIET_ROOM_DBFS = -60.0


def apply_acoustics(audio: np.ndarray, profile: str, rng: random.Random, assets: Path | None = None) -> np.ndarray:
    if profile not in PROFILES:
        raise ValueError(f"unknown acoustic profile {profile!r}; one of {PROFILES}")
    audio = np.asarray(audio, dtype=np.float32)
    if profile == "clean" or not len(audio):
        return audio.copy()
    p = SETTINGS[profile]
    bank = _assets(str(assets or home() / "acoustics"))
    speech = to_level(audio, SPEECH_DBFS)
    rir = bank.rir(rng.uniform(*p.distance), rng)
    wet = _convolve(speech, rir)[: len(speech) + len(rir) // 4]
    wet = to_level(wet, SPEECH_DBFS + rng.uniform(*p.gain_db))
    noise = bank.noise(rng.choice(p.noise), len(wet), rng)
    if p.mic:
        mic = MicResponse.sample(rng)
        wet, noise = mic(wet), mic(noise)
    snr = rng.uniform(*p.snr_db)
    noise *= _rms(_active(wet)) / max(_rms(noise), 1e-9) / 10 ** (snr / 20)
    mixed = wet + noise
    if p.mic:
        mixed += _hiss(len(mixed), MIC_DBFS, rng)
    if p.agc:
        mixed = agc(mixed, target_dbfs=rng.uniform(-23.0, -19.0))
    return limit(mixed)


def record(
    user: np.ndarray, other: np.ndarray | None, distance: float | None, noise: tuple[str, float] | None, split: str, place: random.Random,
    rng: random.Random, assets: Path | None = None,
) -> np.ndarray:
    """What one microphone picks up. Without `distance` the user is close to it and there is no room. `other` is someone
    1 to 2.5 m farther away. `noise` is a kind and its level in dB below the user's voice. `split` is train or test; the two
    share no room and no part of a noise recording. `place` chooses the room and the microphone, `rng` the rest."""
    bank = _assets(str(assets or home() / "acoustics")) if distance or noise or other is not None else None
    mic = MicResponse.sample(place)
    near = distance or CLOSE
    dbfs = SPEECH_DBFS - min(14.0, max(0.0, 20 * math.log10(near / CLOSE)))
    if distance:
        user = _convolve(user, bank.rir(near, place, split))[: len(user)]
    voice = mixed = to_level(user, dbfs)
    if other is not None:
        far = near + place.uniform(1.0, 2.5)
        mixed = voice + to_level(_convolve(other, bank.rir(far, place, split))[: len(other)], dbfs - 20 * math.log10(far / near))
    if distance or noise:
        voice, mixed = mic(voice), mic(mixed)
    if noise:
        kind, below = noise
        background = mic(bank.noise(kind, len(mixed), rng, split))
        mixed = mixed + background * (_rms(_active(voice)) / max(_rms(background), 1e-9) / 10 ** (below / 20))
    return limit(mixed + _hiss(len(mixed), QUIET_ROOM_DBFS, rng))


def limit(x: np.ndarray, knee: float = 0.7) -> np.ndarray:
    over = np.abs(x) > knee
    out = x.copy()
    out[over] = np.sign(x[over]) * (knee + (1 - knee) * np.tanh((np.abs(x[over]) - knee) / (1 - knee)))
    return out.astype(np.float32)


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.0


def _active(x: np.ndarray) -> np.ndarray:
    frame = au.RATE // 50
    n = len(x) // frame
    if n == 0:
        return x
    frames = x[: n * frame].reshape(n, frame)
    energy = np.sqrt(np.mean(frames**2, axis=1))
    return frames[energy > 0.1 * energy.max()].reshape(-1) if energy.max() > 0 else x


def _hiss(n: int, dbfs: float, rng: random.Random) -> np.ndarray:
    return np.random.default_rng(rng.getrandbits(32)).normal(0, 10 ** (dbfs / 20), n).astype(np.float32)


def to_level(x: np.ndarray, dbfs: float) -> np.ndarray:
    return x * (10 ** (dbfs / 20) / max(_rms(_active(x)), 1e-9))


def _convolve(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    n = len(x) + len(h) - 1
    size = 1 << (n - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(h, size), size)[:n].astype(np.float32)


@dataclass(frozen=True)
class MicResponse:
    """Laptop MEMS microphone behind a chassis port: high-pass, presence peak, top-end roll-off."""

    highpass: float
    peak: float
    width: float
    boost: float
    rolloff: float

    @classmethod
    def sample(cls, rng: random.Random) -> "MicResponse":
        return cls(rng.uniform(120.0, 260.0), rng.uniform(2500.0, 4500.0), rng.uniform(0.25, 0.45), rng.uniform(2.0, 6.0), rng.uniform(5500.0, 7000.0))

    def gain_db(self, freqs: np.ndarray) -> np.ndarray:
        f = np.maximum(freqs, 1.0)
        return (
            -10 * np.log10(1 + (self.highpass / f) ** 4)
            + self.boost * np.exp(-0.5 * (np.log2(f / self.peak) / self.width) ** 2)
            - 10 * np.log10(1 + (f / self.rolloff) ** 8)
        )

    def __call__(self, x: np.ndarray) -> np.ndarray:
        size = 1 << max(10, (len(x) - 1).bit_length())
        gain = 10 ** (self.gain_db(np.fft.rfftfreq(size, 1 / au.RATE)) / 20)
        return np.fft.irfft(np.fft.rfft(x, size) * gain, size)[: len(x)].astype(np.float32)


def agc(x: np.ndarray, target_dbfs: float = -20.0, max_gain_db: float = 24.0, min_gain_db: float = -12.0) -> np.ndarray:
    """Frame-wise automatic gain like a laptop's capture AGC: fast attack, slow recovery, noise pumped up in pauses."""
    frame = au.RATE // 100
    n = -(-len(x) // frame)
    padded = np.concatenate([x, np.zeros(n * frame - len(x), np.float32)])
    level = np.sqrt(np.mean(padded.reshape(n, frame) ** 2, axis=1)) + 1e-9
    want = np.clip(target_dbfs - 20 * np.log10(level), min_gain_db, max_gain_db)
    gains = np.empty(n)
    g = 0.0
    for i in range(n):
        g = g + (want[i] - g) * (0.5 if want[i] < g else 0.012)
        gains[i] = g
    per_sample = np.repeat(10 ** (gains / 20), frame)[: len(x)]
    kernel = np.hanning(2 * frame + 1)
    per_sample = np.convolve(per_sample, kernel / kernel.sum(), mode="same")
    return (x * per_sample).astype(np.float32)


class Assets:
    """RIRs with their source-microphone distance, and noise recordings by kind, listed in <dir>/index.json."""

    def __init__(self, root: Path):
        index = json.loads((root / "index.json").read_text())
        self.root = root
        self.rirs = index["rirs"]
        self.noises: dict[str, list[dict]] = {}
        for entry in index["noises"]:
            self.noises.setdefault(entry["kind"], []).append(entry)

    def rir(self, distance: float, rng: random.Random, split: str | None = None) -> np.ndarray:
        rirs = [r for r in self.rirs if split is None or (split == "test") == (zlib.crc32(r["room"].encode()) % 5 == 0)]
        ranked = sorted(rirs, key=lambda r: abs(r["distance"] - distance))
        close = [r for r in ranked if abs(r["distance"] - distance) <= max(0.25, 0.2 * distance)] or ranked[:5]
        h = _load(str(self.root / rng.choice(close)["path"]))
        onset = int(np.argmax(np.abs(h) > 0.2 * np.max(np.abs(h))))
        h = h[max(0, onset - 16) :]
        return (h / max(float(np.max(np.abs(h))), 1e-9)).astype(np.float32)

    def noise(self, kind: str, length: int, rng: random.Random, split: str | None = None) -> np.ndarray:
        entry = rng.choice(self.noises[kind])
        data = _load(str(self.root / entry["path"]))
        if split:
            edge = len(data) * 4 // 5
            data = data[edge:] if split == "test" else data[:edge]
        if len(data) < length:
            data = np.tile(data, -(-length // len(data)))
        start = rng.randrange(0, len(data) - length + 1)
        return data[start : start + length].astype(np.float32).copy()


@lru_cache(maxsize=8)
def _assets(root: str) -> Assets:
    return Assets(Path(root))


@lru_cache(maxsize=512)
def _load(path: str) -> np.ndarray:
    return au.load(path)
