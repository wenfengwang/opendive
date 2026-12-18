"""Stand-in for the `voices` package until it lands: the same interface, Piper only (the two voices `closed_loop.tts` uses, plus
pitch-lowered copies for a second speaker), and a few simple acoustic profiles. Delete this module when `voices` is merged."""

import hashlib
import io
import json
import os
import random
import re
import sys
import tempfile
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1]))

RATE = 16_000
VOICES_DIR = Path(os.environ.get("RT_PIPER_VOICES", "/home/user/work/trackH/voices"))
CACHE = Path(os.environ.get("RT_VOICE_CACHE", Path.home() / ".cache" / "redteam_voice"))
PIPER = {"en": "en_US-lessac-medium", "zh": "zh_CN-huayan-medium"}
FILLERS = {"en": ("um", "uh", "like", "you know"), "zh": ("嗯", "那个", "就是", "呃")}
PROFILES = ("clean", "laptop_quiet", "laptop_office", "cafe", "far_field")


@dataclass(frozen=True)
class Style:
    rate: float = 1.0
    disfluency: float = 0.0
    emotion: str | None = None
    volume: float = 1.0


def disfluent(text: str, lang: str, amount: float, rng: random.Random) -> str:
    if amount <= 0:
        return text
    if lang == "zh":
        parts = [p for p in re.split(r"(?<=[，,。！？])", text) if p]
        out = []
        for p in parts:
            if rng.random() < amount * 0.6:
                out.append(rng.choice(FILLERS["zh"]) + "，")
            out.append(p)
        return "".join(out)
    words = text.split()
    out = []
    for i, w in enumerate(words):
        if i and rng.random() < amount * 0.25:
            out.append(rng.choice(FILLERS["en"]) + ",")
        if rng.random() < amount * 0.1:
            out.append(w)
        out.append(w)
    return " ".join(out)


class PiperVoiceRT:
    def __init__(self, voice_id: str, lang: str, model: str, pitch: float = 1.0, gender: str | None = None):
        self.id, self.lang, self.accent, self.engine, self.gender = voice_id, lang, None, "piper", gender
        self.model, self.pitch = model, pitch
        self._voice = None

    def _load(self):
        if self._voice is None:
            from piper import PiperVoice

            self._voice = PiperVoice.load(str(VOICES_DIR / f"{self.model}.onnx"))
        return self._voice

    def synthesize(self, text: str, style: Style = Style()) -> np.ndarray:
        key = hashlib.sha1(json.dumps([self.engine, self.id, text, asdict(style)], ensure_ascii=False).encode()).hexdigest()
        path = CACHE / f"{key}.npy"
        if path.exists():
            return np.load(path)
        from piper import SynthesisConfig

        spoken = disfluent(text, self.lang, style.disfluency, random.Random(key))
        chunks = list(self._load().synthesize(spoken, SynthesisConfig(length_scale=1.0 / max(style.rate, 0.3))))
        if not chunks:
            return np.zeros(0, np.float32)
        audio = np.concatenate([c.audio_float_array for c in chunks]).astype(np.float32)
        audio = resample(audio, chunks[0].sample_rate)
        if self.pitch != 1.0:
            audio = np.interp(np.arange(0, len(audio), self.pitch), np.arange(len(audio)), audio).astype(np.float32)
        audio = (audio * style.volume).astype(np.float32)
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.npy")
        np.save(tmp, audio)
        tmp.replace(path)
        return audio


def resample(audio: np.ndarray, rate: int) -> np.ndarray:
    import scene

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    with tempfile.NamedTemporaryFile(suffix=".wav") as f:
        f.write(buf.getvalue())
        f.flush()
        return scene.load_audio(f.name, RATE)


class VoiceBank:
    def __init__(self, voices: list[PiperVoiceRT]):
        self.voices = {v.id: v for v in voices}

    @classmethod
    def load(cls, path: str | None = None) -> "VoiceBank":
        voices = []
        for lang, model in PIPER.items():
            if (VOICES_DIR / f"{model}.onnx").exists():
                voices.append(PiperVoiceRT(f"piper:{model}", lang, model))
                voices.append(PiperVoiceRT(f"piper:{model}@low", lang, model, pitch=0.88))
        return cls(voices)

    def sample(self, lang: str, rng: random.Random, *, accent: str | None = None, engine: str | None = None, exclude: set[str] = frozenset()) -> PiperVoiceRT:
        pool = sorted(v for v in self.voices if self.voices[v].lang == lang and v not in exclude and (engine is None or self.voices[v].engine == engine))
        if not pool:
            raise LookupError(f"no voice for {lang}")
        return self.voices[rng.choice(pool)]

    def get(self, voice_id: str) -> PiperVoiceRT:
        return self.voices[voice_id]


def apply_acoustics(audio: np.ndarray, profile: str, rng: random.Random) -> np.ndarray:
    if profile == "clean" or not len(audio):
        return audio.astype(np.float32)
    noise_db, gain, reverb = {"laptop_quiet": (-58, 0.9, 0.0), "laptop_office": (-48, 0.85, 0.05), "cafe": (-40, 0.8, 0.08), "far_field": (-50, 0.45, 0.3)}[profile]
    out = audio.astype(np.float32) * gain
    if reverb:
        taps = [(int(RATE * d), reverb * (0.6 ** k)) for k, d in enumerate((0.023, 0.041, 0.067, 0.11))]
        wet = out.copy()
        for delay, g in taps:
            wet[delay:] += g * out[:-delay]
        out = wet
    noise = rng_noise(len(out), rng) * (10 ** (noise_db / 20))
    return (out + noise).astype(np.float32)


def rng_noise(n: int, rng: random.Random) -> np.ndarray:
    gen = np.random.default_rng(rng.randrange(2**32))
    white = gen.standard_normal(n).astype(np.float32)
    return np.convolve(white, np.ones(8, np.float32) / 8, mode="same") * 2.5
