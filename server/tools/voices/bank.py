import hashlib
import importlib
import json
import os
import random
import threading
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Protocol

import numpy as np

from . import audio as au
from . import pronounce
from .check import UNCHECKED, Check, Checker, default_checker, run
from .style import Style, script, seed_for

ENGINES = {
    "piper": "voices.engines.piper:Engine",
    "kokoro": "voices.engines.kokoro:Engine",
    "qwen3tts": "voices.engines.qwen3tts:Engine",
    "voxcpm2": "voices.engines.voxcpm:Engine",
    "elevenlabs-v3": "voices.engines.elevenlabs:V3Engine",
    "elevenlabs-flash": "voices.engines.elevenlabs:FlashEngine",
}


def home() -> Path:
    return Path(os.environ.get("VOICES_HOME", "~/.cache/opendive/voices")).expanduser()


@dataclass(frozen=True)
class VoiceSpec:
    id: str
    engine: str
    lang: str
    accent: str | None = None
    gender: str | None = None
    age: str | None = None
    weight: float = 1.0
    params: dict = field(default_factory=dict)
    source: str = ""


class Engine(Protocol):
    """Renders one text segment as float32 16 kHz mono; `rate` and `emotion` are honoured only when native_* is set."""

    name: str
    native_rate: bool
    native_emotion: bool

    def render(self, spec: VoiceSpec, text: str, rate: float, emotion: str | None) -> np.ndarray: ...


class Voice(Protocol):
    id: str
    lang: str
    accent: str | None
    engine: str
    gender: str | None

    def synthesize(self, text: str, style: Style = Style()) -> np.ndarray: ...


class Cache:
    def __init__(self, root: Path):
        self.root = root

    def path(self, engine: str, key: str) -> Path:
        return self.root / engine / key[:2] / f"{key}.wav"

    def get(self, engine: str, key: str) -> np.ndarray | None:
        path = self.path(engine, key)
        if not path.exists():
            return None
        data, _ = au.read_wav(path)
        return data

    def put(self, engine: str, key: str, audio: np.ndarray) -> None:
        path = self.path(engine, key)
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        au.write_wav(tmp, audio)
        os.replace(tmp, path)

    def get_record(self, key: str) -> dict | None:
        path = self.root / "checks" / key[:2] / f"{key}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def put_record(self, key: str, record: dict) -> None:
        path = self.root / "checks" / key[:2] / f"{key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False))
        os.replace(tmp, path)


def _trim(audio: np.ndarray, floor_db: float = -45.0) -> np.ndarray:
    if not len(audio):
        return audio
    peak = float(np.max(np.abs(audio)))
    if peak <= 0:
        return audio[:0]
    frame = au.RATE // 100
    n = len(audio) // frame
    if n == 0:
        return audio
    energy = np.sqrt(np.mean(audio[: n * frame].reshape(n, frame) ** 2, axis=1))
    loud = np.nonzero(energy > peak * 10 ** (floor_db / 20))[0]
    if not len(loud):
        return audio[:0]
    return audio[max(0, (loud[0] - 2) * frame) : min(len(audio), (loud[-1] + 3) * frame)]


class SynthVoice:
    def __init__(self, spec: VoiceSpec, engine: Engine, cache: Cache, checker: Checker | None = None, retries: int = 2):
        self.spec = spec
        self._engine = engine
        self._cache = cache
        self._checker = checker
        self._retries = retries if getattr(engine, "stochastic", False) else 0

    id = property(lambda self: self.spec.id)
    lang = property(lambda self: self.spec.lang)
    accent = property(lambda self: self.spec.accent)
    gender = property(lambda self: self.spec.gender)
    engine = property(lambda self: self.spec.engine)

    def __repr__(self) -> str:
        return f"SynthVoice({self.spec.id})"

    def script(self, text: str, style: Style = Style()):
        seed = seed_for(self.spec.id, text, style.rate, style.disfluency, style.emotion)
        return script(text, self.spec.lang, style, seed, native_emotion=self._engine.native_emotion)

    def spoken(self, text: str, style: Style = Style()) -> str:
        return self.script(text, style).text

    def synthesize(self, text: str, style: Style = Style(), keywords: tuple[str, ...] = ()) -> np.ndarray:
        return self.render(text, style, keywords)[0]

    def check(self, text: str, style: Style = Style(), keywords: tuple[str, ...] = ()) -> Check:
        """The pronunciation self-check of synthesize(text, style, keywords); passed is None when no checker is set."""
        return self.render(text, style, keywords)[1]

    def render(self, text: str, style: Style = Style(), keywords: tuple[str, ...] = ()) -> tuple[np.ndarray, Check]:
        plan = self.script(text, style)
        if self._checker is None:
            return self._finish(self._assemble(plan, style, 0), plan), UNCHECKED
        style_key = {k: v for k, v in asdict(style).items() if k != "volume"}
        key = hashlib.sha256(json.dumps([self.spec.id, self.spec.params, text, style_key, list(keywords), self._checker.name], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        record = self._cache.get_record(key)
        if record is not None:
            return self._finish(self._assemble(plan, style, record["variant"]), plan), Check(**{**record["check"], "keywords": tuple(record["check"]["keywords"]), "missing": tuple(record["check"]["missing"])})
        for variant in range(self._retries + 1):
            audio = self._assemble(plan, style, variant)
            check = replace(run(self._checker, audio, text, self.spec.lang, tuple(keywords)), attempts=variant + 1)
            if check.passed:
                break
        self._cache.put_record(key, {"variant": variant, "check": check.to_json()})
        return self._finish(audio, plan), check

    def _finish(self, audio: np.ndarray, plan) -> np.ndarray:
        return np.clip(audio * plan.volume, -1.0, 1.0).astype(np.float32)

    def _assemble(self, plan, style: Style, variant: int) -> np.ndarray:
        spec = self._variant(variant)
        emotion = style.emotion if self._engine.native_emotion else None
        margin = np.zeros(au.RATE // 20, np.float32)
        pieces = [margin]
        for i, segment in enumerate(plan.segments):
            pieces.append(_trim(self._segment(spec, segment, plan.rate, emotion)))
            if i < len(plan.pauses):
                pieces.append(np.zeros(int(plan.pauses[i] * au.RATE), np.float32))
        pieces.append(margin)
        return np.concatenate(pieces).astype(np.float32)

    def _variant(self, variant: int) -> VoiceSpec:
        if variant == 0:
            return self.spec
        return replace(self.spec, params={**self.spec.params, "seed": self.spec.params.get("seed", 0) + variant})

    def _engine_text(self, text: str) -> str:
        return pronounce.respell(text) if self.spec.params.get("respell") else text

    def _key(self, spec: VoiceSpec, text: str, rate: float, emotion: str | None) -> str:
        parts = [spec.engine, spec.id, spec.params, self._engine_text(text), round(rate, 3) if self._engine.native_rate else 1.0, emotion]
        return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def missing_segments(self, text: str, style: Style = Style()) -> list[str]:
        plan = self.script(text, style)
        emotion = style.emotion if self._engine.native_emotion else None
        return [s for s in plan.segments if not self._cache.path(self.spec.engine, self._key(self.spec, s, plan.rate, emotion)).exists()]

    def prefetch(self, texts: list[str], style: Style = Style(), batch: int = 8) -> int:
        """Renders every uncached segment of these texts, `batch` at a time when the engine has render_batch."""
        emotion = style.emotion if self._engine.native_emotion else None
        todo: dict[str, tuple[str, float]] = {}
        for text in texts:
            plan = self.script(text, style)
            rate = plan.rate if self._engine.native_rate else 1.0
            for segment in plan.segments:
                key = self._key(self.spec, segment, plan.rate, emotion)
                if key not in todo and not self._cache.path(self.spec.engine, key).exists():
                    todo[key] = (self._engine_text(segment), rate)
        items = sorted(todo.items(), key=lambda kv: len(kv[1][0]))
        render_batch = getattr(self._engine, "render_batch", None)
        for i in range(0, len(items), batch):
            chunk = items[i : i + batch]
            if render_batch and len(chunk) > 1:
                audios = render_batch(self.spec, [seg for _, (seg, _) in chunk], chunk[0][1][1], emotion)
            else:
                audios = [self._engine.render(self.spec, seg, rate, emotion) for _, (seg, rate) in chunk]
            for (key, _), audio in zip(chunk, audios):
                self._cache.put(self.spec.engine, key, audio)
        return len(items)

    def _segment(self, spec: VoiceSpec, text: str, rate: float, emotion: str | None) -> np.ndarray:
        native_rate = self._engine.native_rate
        key = self._key(spec, text, rate, emotion)
        audio = self._cache.get(spec.engine, key)
        if audio is None:
            audio = self._engine.render(spec, self._engine_text(text), rate if native_rate else 1.0, emotion)
            self._cache.put(spec.engine, key, audio)
        return audio if native_rate else au.stretch(audio, rate)


class Unpronounceable(RuntimeError):
    """No voice tried passed the pronunciation self-check; `checks` maps voice id to its check."""

    def __init__(self, text: str, checks: dict[str, Check]):
        super().__init__(f"no voice said {text!r} correctly: " + "; ".join(f"{v}: missing {c.missing} heard {c.heard!r}" for v, c in checks.items()))
        self.checks = checks


@dataclass(frozen=True)
class Said:
    voice: "SynthVoice"
    audio: np.ndarray
    spoken: str
    check: Check


def _engine_module(name: str):
    return importlib.import_module(ENGINES[name].split(":")[0])


def _engine(name: str) -> Engine:
    return getattr(_engine_module(name), ENGINES[name].split(":")[1])()


class VoiceBank:
    def __init__(self, specs: list[VoiceSpec], engines: dict[str, Engine], cache: Cache | None = None, checker: Checker | None = None):
        self._cache = cache or Cache(home() / "cache")
        self._voices = {s.id: SynthVoice(s, engines[s.engine], self._cache, checker) for s in specs if s.engine in engines}

    @classmethod
    def load(cls, path: str | None = None, remote: bool = True, check: bool = True) -> "VoiceBank":
        specs = read_specs(path)
        names = {s.engine for s in specs if s.engine in ENGINES}
        engines = {n: _engine(n) for n in names if _engine_module(n).available()}
        server = os.environ.get("VOICES_SERVER")
        if remote and server and names - engines.keys():
            from .engines.remote import RemoteEngine, offered

            for e in offered(server):
                if e["name"] in names and e["name"] not in engines:
                    engines[e["name"]] = RemoteEngine(server, e["name"], e["native_rate"], e["native_emotion"], e.get("stochastic", False))
        return cls(specs, engines, checker=default_checker() if check else None)

    @property
    def voices(self) -> list[SynthVoice]:
        return list(self._voices.values())

    def get(self, voice_id: str) -> SynthVoice:
        return self._voices[voice_id]

    def sample(self, lang: str, rng: random.Random, *, accent: str | None = None, engine: str | None = None, exclude: set[str] = frozenset()) -> SynthVoice:
        pool = [
            v for v in self._voices.values()
            if v.lang == lang and (accent is None or v.accent == accent) and (engine is None or v.engine == engine)
            and v.id not in exclude and v.spec.weight > 0
        ]
        if not pool:
            raise LookupError(f"no voice for lang={lang} accent={accent} engine={engine}")
        return rng.choices(pool, weights=[v.spec.weight for v in pool])[0]

    def say(self, voice: SynthVoice, text: str, style: Style = Style(), rng: random.Random | None = None, keywords: tuple[str, ...] = (), tries: int = 3) -> Said:
        """Synthesizes with `voice`; if its self-check fails, with up to `tries - 1` other voices of the same language
        and accent (sampled by weight with `rng`). Raises Unpronounceable when none passes, so the line can be dropped."""
        rng = rng or random.Random(seed_for(voice.id, text))
        checks: dict[str, Check] = {}
        current = voice
        for _ in range(tries):
            audio, check = current.render(text, style, keywords)
            if check.passed is not False:
                return Said(current, audio, current.spoken(text, style), check)
            checks[current.id] = check
            try:
                current = self.sample(voice.lang, rng, accent=voice.accent, exclude=set(checks))
            except LookupError:
                break
        raise Unpronounceable(text, checks)


def read_specs(path: str | None = None) -> list[VoiceSpec]:
    data = json.loads(Path(path or Path(__file__).with_name("bank.json")).read_text())
    return [VoiceSpec(**entry) for entry in data["voices"]]
