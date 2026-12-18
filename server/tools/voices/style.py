import hashlib
import random
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Style:
    rate: float = 1.0
    disfluency: float = 0.0
    emotion: str | None = None
    volume: float = 1.0


@dataclass(frozen=True)
class Script:
    """What a voice actually says: text segments separated by silent pauses (seconds)."""

    segments: tuple[str, ...]
    pauses: tuple[float, ...]
    rate: float
    volume: float

    @property
    def text(self) -> str:
        return " ".join(self.segments)


EMOTIONS = {
    "impatient": {"rate": 1.15, "pause": 0.5, "volume": 1.1, "disfluency": -0.2},
    "hesitant": {"rate": 0.88, "pause": 1.6, "volume": 0.9, "disfluency": 0.35},
    "annoyed": {"rate": 1.05, "pause": 0.7, "volume": 1.15, "disfluency": 0.0},
    "confused": {"rate": 0.92, "pause": 1.3, "volume": 1.0, "disfluency": 0.25},
    "excited": {"rate": 1.1, "pause": 0.7, "volume": 1.1, "disfluency": 0.0},
    "tired": {"rate": 0.85, "pause": 1.4, "volume": 0.85, "disfluency": 0.1},
    "calm": {"rate": 0.95, "pause": 1.0, "volume": 1.0, "disfluency": 0.0},
}

FILLERS = {
    "en": ("uh", "um", "uh", "um", "er", "like", "you know", "I mean"),
    "zh": ("嗯", "呃", "那个", "就是", "这个", "嗯", "呃", "然后"),
}
OPENERS = {"en": ("uh", "um", "so", "okay so", "hmm"), "zh": ("嗯", "呃", "那个", "就是", "嗯那个")}
ZH_PIVOTS = ("把", "在", "到", "给", "点", "打开", "找", "选", "改成", "叫", "的", "再", "然后", "里面")
ZH_PUNCT = "，。、！？；：,.!?"


def seed_for(*parts: object) -> int:
    return int.from_bytes(hashlib.sha256("\x1f".join(map(str, parts)).encode()).digest()[:8], "big")


def script(text: str, lang: str, style: Style, seed: int, native_emotion: bool = False) -> Script:
    rng = random.Random(seed)
    mood = {} if native_emotion or style.emotion is None else EMOTIONS.get(style.emotion, {})
    level = min(1.0, max(0.0, style.disfluency + (mood.get("disfluency", 0.0) if style.disfluency > 0 or style.emotion == "hesitant" else 0.0)))
    rate = style.rate * mood.get("rate", 1.0)
    volume = style.volume * mood.get("volume", 1.0)
    pause_scale = mood.get("pause", 1.0)
    text = " ".join(text.split())
    if level <= 0 or not text:
        return Script((text,), (), rate, volume)
    units = _units(text, lang)
    units = _restart(units, lang, level, rng)
    units = _repeat(units, lang, level, rng)
    units = _fillers(units, lang, level, rng)
    if rng.random() < 0.7 * level:
        opener = rng.choice(OPENERS[lang])
        first = units[0]
        if lang == "en" and len(first) > 1 and first[1:2].islower() and first != "I":
            units[0] = first[0].lower() + first[1:]
        units.insert(0, opener + ("," if lang == "en" else "，"))
    segments, pauses = _split(units, lang, level, pause_scale, rng)
    return Script(tuple(segments), tuple(pauses), rate, volume)


def _units(text: str, lang: str) -> list[str]:
    if lang == "en":
        return text.split(" ")
    pattern = "|".join(sorted(map(re.escape, ZH_PIVOTS), key=len, reverse=True))
    parts = re.split(f"([{ZH_PUNCT}]|{pattern})", text)
    units: list[str] = []
    for part in filter(None, parts):
        if units and (part in ZH_PUNCT or part in ZH_PIVOTS) and not units[-1].endswith(tuple(ZH_PUNCT)):
            units[-1] += part
        else:
            units.append(part)
    return units


def _joiner(lang: str) -> str:
    return " " if lang == "en" else ""


def _inner_slots(units: list[str]) -> list[int]:
    return list(range(1, len(units)))


def _fillers(units: list[str], lang: str, level: float, rng: random.Random) -> list[str]:
    slots = _inner_slots(units)
    if not slots:
        return units
    count = sum(rng.random() < 0.22 * level for _ in slots)
    for slot in sorted(rng.sample(slots, min(count, len(slots))), reverse=True):
        filler = rng.choice(FILLERS[lang])
        units.insert(slot, f"{filler}," if lang == "en" else f"{filler}，")
        if not units[slot - 1].endswith((",", ".", "?", "!", "，", "。", "？", "！", "…", "—")):
            units[slot - 1] += "," if lang == "en" else "，"
    return units


def _repeat(units: list[str], lang: str, level: float, rng: random.Random) -> list[str]:
    if rng.random() >= 0.5 * level:
        return units
    if lang == "en":
        short = [i for i, u in enumerate(units) if 1 <= len(u.strip(",.?!")) <= 4]
        if short:
            i = rng.choice(short)
            units.insert(i, units[i].strip(",.?!"))
        return units
    i = rng.randrange(len(units))
    head = units[i][: rng.choice((1, 2))].strip(ZH_PUNCT)
    if head:
        units[i] = head + "，" + units[i]
    return units


def _restart(units: list[str], lang: str, level: float, rng: random.Random) -> list[str]:
    if len(units) < 3 or rng.random() >= 0.4 * level:
        return units
    end = rng.randrange(1, len(units) - 1)
    start = max(0, end - rng.choice((1, 2, 3)))
    restart = _joiner(lang).join(units[start:end]).strip(ZH_PUNCT + " ")
    if not restart:
        return units
    mark = "—" if lang == "en" else "……"
    return units[:start] + [restart + mark] + units[start:]


def _split(units: list[str], lang: str, level: float, pause_scale: float, rng: random.Random) -> tuple[list[str], list[float]]:
    cuts = [i for i in range(1, len(units)) if rng.random() < 0.12 * level]
    if len(units) >= 4 and rng.random() < 0.5 * level:
        cuts.append(rng.randrange(len(units) // 3, 2 * len(units) // 3 + 1) or 1)
    cuts = sorted(set(c for c in cuts if 0 < c < len(units)))
    segments, pauses, prev = [], [], 0
    for cut in cuts + [len(units)]:
        segment = _joiner(lang).join(units[prev:cut]).strip()
        if segment:
            if segments:
                pauses.append(round(pause_scale * (0.3 + 1.1 * level * rng.random()), 3))
            segments.append(segment)
        prev = cut
    trail = "..." if lang == "en" else "……"
    for i in range(len(segments) - 1):
        if not segments[i].endswith((".", "?", "!", "。", "？", "！", "…", "—")):
            segments[i] = segments[i].rstrip(",，、 ") + trail
    return segments, pauses
