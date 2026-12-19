"""Correcting a transcript against the text on the screen.

Speech recognition often writes an on-screen label as a sound-alike: "And do that" for the Undo button, 终止 for the
重置 button. `correct` replaces a span of the transcript with an on-screen phrase when the two sound the same: Chinese
characters are compared by toneless pinyin, Latin words by a coarse spelling-to-sound key (`latin_key`). Spans are tried
at the phrase's length, and one word shorter or longer for Latin text. A span that already is an on-screen phrase, or
that only differs from the phrase by an ending (Calculate, Calculator), is kept.

`ScreenText` reads the text of a frame with OCR on its own thread, so that the words are ready by the time the speech has
been transcribed.
"""

import re
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from PIL import Image

TOKEN = re.compile(r"[㐀-鿿]|[A-Za-z0-9']+")
CJK = re.compile(r"[㐀-鿿]")
SPLIT = re.compile(r"[,.;:!?·•◉○▾✕#|/()\[\]{}<>\"，。；：！？、（）“”‘’《》【】]+")
LATIN_SOUNDS = (("ph", "f"), ("ck", "k"), ("qu", "kw"), ("c", "k"), ("q", "k"), ("x", "ks"), ("z", "s"), ("y", "i"), ("h", ""))


@dataclass(frozen=True)
class Fix:
    text: str
    swaps: tuple[tuple[str, str], ...] = ()


def latin_key(word: str) -> str:
    key = word.lower().replace("'", "")
    for spelled, sound in LATIN_SOUNDS:
        key = key.replace(spelled, sound)
    return re.sub(r"[aeiou]+", "a", key)


def _pinyin(char: str) -> str:
    from pypinyin import lazy_pinyin

    return lazy_pinyin(char)[0]


def _key(tokens: Iterable[str]) -> str:
    return re.sub(r"(.)\1+", r"\1", "".join(_pinyin(t) if CJK.match(t) else latin_key(t) for t in tokens))


def _distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


@dataclass(frozen=True)
class _Phrase:
    tokens: tuple[str, ...]
    surface: str
    key: str
    cjk: bool


def phrases(items: Iterable[str], max_words: int = 4, max_chars: int = 6) -> list[_Phrase]:
    """The short labels in `items` (lines of on-screen text), split at punctuation: 1 to `max_words` Latin words or 2 to
    `max_chars` Chinese characters, without digits."""
    found: dict[tuple[str, ...], _Phrase] = {}
    for item in items:
        for part in SPLIT.split(unicodedata.normalize("NFKC", item)):
            tokens = TOKEN.findall(part)
            if not tokens or any(t.isdigit() for t in tokens):
                continue
            cjk = all(CJK.match(t) for t in tokens)
            if any(CJK.match(t) for t in tokens) != cjk:
                continue
            if not (2 <= len(tokens) <= max_chars if cjk else len(tokens) <= max_words):
                continue
            key = _key(tokens)
            if len(key) >= 3:
                lowered = tuple(t.lower() for t in tokens)
                found.setdefault(lowered, _Phrase(lowered, part.strip(), key, cjk))
    return list(found.values())


def _inflected(a: str, b: str) -> bool:
    shared = 0
    for x, y in zip(a, b):
        if x != y:
            break
        shared += 1
    return shared >= 0.7 * min(len(a), len(b))


def correct(text: str, items: Iterable[str], threshold: float = 1.0) -> Fix:
    """`text` with sound-alike spans replaced by on-screen phrases from `items`. `threshold` is the least similarity of the
    two sound keys (1 - edit distance / longer length); 1.0 replaces only spans that sound exactly like the phrase."""
    table = phrases(items)
    if not table:
        return Fix(text)
    spans = [(m.start(), m.end(), m.group().lower()) for m in TOKEN.finditer(text)]
    tokens = [s[2] for s in spans]
    known = {p.key for p in table} | {"".join(p.tokens) for p in table}
    candidates = []
    for phrase in table:
        n = len(phrase.tokens)
        for size in ({n} if phrase.cjk else {n - 1, n, n + 1} - {0}):
            for i in range(len(tokens) - size + 1):
                window = tokens[i:i + size]
                joined = "".join(window)
                if joined == "".join(phrase.tokens) or any(bool(CJK.match(t)) != phrase.cjk for t in window):
                    continue
                key = _key(window)
                if joined in known or (key in known and key != phrase.key):
                    continue
                if not phrase.cjk and _inflected(joined, "".join(phrase.tokens)):
                    continue
                similarity = 1 - _distance(key, phrase.key) / max(len(key), len(phrase.key))
                if similarity >= threshold:
                    candidates.append((similarity, -abs(size - n), i, i + size, phrase.surface))
    candidates.sort(reverse=True)
    taken: set[int] = set()
    chosen = []
    for _, _, a, b, surface in candidates:
        if taken & set(range(a, b)):
            continue
        taken |= set(range(a, b))
        chosen.append((a, b, surface))
    out, swaps = text, []
    for a, b, surface in sorted(chosen, reverse=True):
        swaps.append((text[spans[a][0]:spans[b - 1][1]], surface))
        out = out[:spans[a][0]] + surface + out[spans[b - 1][1]:]
    return Fix(out, tuple(reversed(swaps)))


def context(lines: Iterable[str], max_lines: int = 60, max_chars: int = 24) -> str:
    """The short on-screen lines (labels, names, menu items) as recognition context, comma-separated: at most `max_lines`
    lines of at most `max_chars` characters, without lines that are only digits, prices or symbols."""
    kept: list[str] = []
    for line in lines:
        line = re.sub(r"[◉○▾✕📄·#]", " ", unicodedata.normalize("NFKC", line)).strip()
        if line and len(line) <= max_chars and TOKEN.search(line) and not re.fullmatch(r"[\d\s$€¥.,:/%+-]+", line) and line not in kept:
            kept.append(line)
    return ", ".join(kept[:max_lines])


def rapid_ocr() -> Callable[[Image.Image], list[str]]:
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR()

    def read(frame: Image.Image) -> list[str]:
        result, _ = engine(np.ascontiguousarray(np.asarray(frame.convert("RGB"))[:, :, ::-1]))
        return [line[1] for line in result or []]

    return read


class ScreenText:
    """The text of the newest frame handed to `look`, read by `read(frame) -> lines` on one background thread. `look`
    never blocks and drops the frame when a read is running. `lines(wait)` waits at most `wait` seconds for a running
    read and returns the newest finished one (empty before the first). `read_at` is the wall-clock start and end of the
    newest finished read."""

    def __init__(self, read: Callable[[Image.Image], list[str]], clock: Callable[[], float] = time.time):
        self.read = read
        self.clock = clock
        self.read_at: tuple[float, float] | None = None
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._done.set()
        self._lines: list[str] = []
        self.error: BaseException | None = None

    def look(self, frame: Image.Image | None) -> None:
        if frame is None:
            return
        with self._lock:
            if not self._done.is_set():
                return
            self._done.clear()
        threading.Thread(target=self._read, args=(frame,), daemon=True).start()

    def _read(self, frame: Image.Image) -> None:
        started = self.clock()
        try:
            lines = self.read(frame)
            with self._lock:
                self._lines = lines
                self.read_at = (started, self.clock())
        except Exception as error:
            self.error = error
        finally:
            self._done.set()

    def lines(self, wait: float = 0.0) -> list[str]:
        self._done.wait(wait)
        with self._lock:
            return list(self._lines)
