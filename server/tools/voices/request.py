"""Written requests with marks for how they are spoken.

    Open the [pause 0.7] display settings and [repeat make the] text bigger.
    Rename it to [correct March budget | no wait, | April budget]. [aside Two minutes, I'm almost done.]
    [distance 2.5] [noise cafe 10] 把这个窗口[pause 0.5]拖到[correct 左边 | 不对， | 右边]。[other 你还在用会议室吗？]

  [pause S]             S seconds of silence between the words on either side
  [repeat W]            W is said twice
  [correct A | E | B]   A is said, taken back with the words E, and replaced by B; E may be left out: [correct A | B]
  [aside W]             the user says W to someone nearby
  [other W]             someone else says W
  [noise KIND DB]       background noise for the whole clip, DB below the user's voice; KIND is one of NOISES
  [distance M]          metres between the user and the microphone

Only [pause] may appear inside another mark. Numbers, dates, file names, shortcuts and units are written as usual, and
reading.py says how they are read. A symbol it cannot read is an error: write it out the way it is said. The voice follows
the punctuation: end with ... where someone breaks off and says nothing more, as in "Open the... [pause 2]".
"""

import re
from dataclasses import dataclass, replace

from .reading import LATIN, is_row, read_out, respelled, unit

LANGS = ("en", "zh")
NOISES = ("room", "office", "cafe")
ROLES = ("request", "repeat", "retracted", "edit", "aside", "other")
DISTANCE = (0.3, 5.0)
SNR = (-5.0, 60.0)
PAUSE = (0.05, 30.0)

HAN = "㐀-䶿一-鿿"
SPELLED = f"[{LATIN}]+(?:['-][{LATIN}]+)*"
MARKS = "，。！？；：、…—–"
TOKEN = re.compile(
    f"(?P<word>[{HAN}]|(?:(?<!\\S)[.](?=[a-z])|[^\\s{HAN}{MARKS}\"'“”‘《》「」()（）,.!?;:]|(?<=\\d),(?=\\d{{3}}(?!\\d))"
    f"|(?:(?<=[\\w+#%])[.]|(?<=[{LATIN}\\d_+#%]):)(?=[{LATIN}\\d_\\\\/])|(?<=[{LATIN}\\d])'(?=[{LATIN}\\d]))+)"
    f"|(?P<tail>[,.!?;:{MARKS}]+)|(?P<skip>[\\s\"'“”‘《》「」()（）]+)"
)
COMMA = {"en": ",", "zh": "，"}


class RequestError(ValueError):
    pass


@dataclass(frozen=True)
class Word:
    """`said` is how `text` is read, where that is not how it is written. `space` tells that a space came before it."""

    text: str
    role: str
    tail: str = ""
    pause: float | None = None
    said: str = ""
    space: bool = False

    @property
    def units(self) -> list[str]:
        """The English words or Mandarin characters that are heard."""
        return re.findall(f"[{HAN}]|{SPELLED}", self.said or self.text)


@dataclass(frozen=True)
class Turn:
    """Words one person says to one listener: the user to the computer ("user"), the user to someone nearby ("aside"),
    or someone else ("other")."""

    who: str
    words: tuple[Word, ...]


@dataclass(frozen=True)
class Request:
    text: str
    lang: str
    turns: tuple[Turn, ...]
    noise: tuple[str, float] | None = None
    distance: float | None = None
    trailing: float = 0.0

    @property
    def words(self) -> tuple[Word, ...]:
        return tuple(w for t in self.turns for w in t.words)

    @property
    def intended(self) -> str:
        """The request that stands once repeats, corrections and talk to others are taken out."""
        return join([w for w in self.words if w.role == "request"], self.lang)

    def spoken(self, turn: Turn) -> str:
        """What the synthesizer is given for a turn. The marks at a pause are the ones at which it stops most often."""
        words = []
        for word, following in zip(turn.words, [*turn.words[1:], None]):
            tail = word.tail
            if following is not None and following.pause is not None:
                if self.lang == "zh":
                    tail = (tail or "……") + "\n"
                elif not tail.endswith((".", "!", "?")):
                    tail = "..."
            elif following is not None and following.role != word.role and word.role in ("repeat", "retracted", "edit"):
                tail = tail or COMMA[self.lang]
            words.append(Word(word.said or word.text, word.role, tail))
        return join(words, self.lang)


def join(words: list[Word], lang: str) -> str:
    out = ""
    for word in words:
        if out and (lang == "en" or _latin(out[-1]) and _latin(word.text[0]) or word.space and out[-1] not in MARKS and not (_han(out[-1]) and _han(word.text[0]))):
            out += " "
        out += word.text + word.tail
    return out


def _latin(char: str) -> bool:
    return re.match(f"[{LATIN}]", char) is not None


def _han(char: str) -> bool:
    return re.match(f"[{HAN}]", char) is not None


def parse(text: str, lang: str) -> Request:
    if lang not in LANGS:
        raise RequestError(f"unknown language {lang!r}; one of {LANGS}")
    reader = _Reader(lang)
    noise = distance = None
    for name, body in _items(text.replace("’", "'")):
        if name is None:
            reader.words(body, "request")
        elif name == "pause":
            reader.pause(body)
        elif name == "repeat":
            reader.spans(body, "repeat")
            reader.spans(body, "request")
        elif name == "correct":
            parts = body.split("|")
            if len(parts) not in (2, 3):
                raise RequestError(f"[correct A | E | B] or [correct A | B], not [correct {body}]")
            reader.spans(parts[0], "retracted")
            if len(parts) == 3:
                reader.spans(parts[1], "edit")
            reader.spans(parts[-1], "request")
        elif name in ("aside", "other"):
            reader.spans(body, name)
        elif name == "noise" and noise is None:
            kind, _, level = body.partition(" ")
            if kind not in NOISES:
                raise RequestError(f"unknown noise {kind!r}; one of {NOISES}")
            noise = (kind, _number(level, SNR, "noise level in dB"))
        elif name == "distance" and distance is None:
            distance = _number(body, DISTANCE, "distance in metres")
        elif name in ("noise", "distance"):
            raise RequestError(f"[{name}] given twice")
        else:
            raise RequestError(f"unknown mark [{name}]")
    turns = reader.finish()
    if not any(w.role == "request" for t in turns for w in t.words):
        raise RequestError(f"nothing is said to the computer in {text!r}")
    return Request(text, lang, turns, noise, distance, reader.waiting or 0.0)


class _Reader:
    def __init__(self, lang: str):
        self.lang = lang
        self.turns: list[tuple[str, list[Word]]] = []
        self.waiting: float | None = None

    def pause(self, body: str) -> None:
        self.waiting = (self.waiting or 0.0) + _number(body, PAUSE, "pause in seconds")

    def spans(self, body: str, role: str) -> None:
        before = self._count(role)
        for name, inner in _items(body):
            if name is None:
                self.words(inner, role)
            elif name == "pause":
                self.pause(inner)
            else:
                raise RequestError(f"[{name}] cannot be inside another mark")
        if self._count(role) == before:
            raise RequestError(f"a mark has no words: {body!r}")

    def words(self, text: str, role: str) -> None:
        who = role if role in ("aside", "other") else "user"
        text = re.sub(r"(?<=\d) +(?=%)", "", text)
        at = 0
        while at < len(text):
            token = TOKEN.match(text, at)
            if token is None:
                raise RequestError(f"write out {text[at]!r} in {text.strip()!r} the way it is said")
            space, at = at > 0 and text[at - 1].isspace(), token.end()
            if token["word"] and token["word"].strip("-") == "":
                self._add_tail(who, " -")
            elif token["word"]:
                word = token["word"]
                if self.lang == "en" and _han(word):
                    raise RequestError(f"{word!r} in an English request")
                if not self.turns or self.turns[-1][0] != who:
                    self.turns.append((who, []))
                self.turns[-1][1].append(Word(word, role, "", self.waiting, self._said(word, text[: token.start()], text[at:]), space))
                if not self.turns[-1][1][-1].units:
                    raise RequestError(f"write out {word!r} the way it is said")
                self.waiting = None
            elif token["tail"]:
                self._add_tail(who, token["tail"])

    def _add_tail(self, who: str, tail: str) -> None:
        if self.turns and self.turns[-1][0] == who and self.waiting is None:
            words = self.turns[-1][1]
            words[-1] = replace(words[-1], tail=words[-1].tail + tail)

    def _said(self, word: str, before: str, after: str) -> str:
        if _han(word) or re.fullmatch(SPELLED, word):
            return unit(word, self.lang, before) or respelled(word)
        try:
            return read_out(word, self.lang, before, after)
        except ValueError as error:
            raise RequestError(str(error)) from None

    def _count(self, role: str) -> int:
        return sum(w.role == role for _, words in self.turns for w in words)

    def finish(self) -> tuple[Turn, ...]:
        return tuple(Turn(who, tuple(self._rows(words))) for who, words in self.turns)

    def _rows(self, words: list[Word]) -> list[Word]:
        text = [" " * w.space + w.text + w.tail for w in words]
        return [
            replace(w, said="航") if w.text == "行" and is_row("".join(text[:k]) + " " * w.space, w.tail + "".join(text[k + 1 :])) else w
            for k, w in enumerate(words)
        ]


def _items(text: str):
    at = 0
    while at < len(text):
        start = text.find("[", at)
        plain = text[at:] if start < 0 else text[at:start]
        if "]" in plain:
            raise RequestError(f"unmatched ']' in {text!r}")
        if plain:
            yield None, plain
        if start < 0:
            return
        depth, end = 1, start + 1
        while depth:
            if end == len(text):
                raise RequestError(f"mark is not closed: {text[start:]!r}")
            depth += {"[": 1, "]": -1}.get(text[end], 0)
            end += 1
        name, _, body = text[start + 1 : end - 1].strip().partition(" ")
        yield name, body.strip()
        at = end


def _number(text: str, limits: tuple[float, float], what: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise RequestError(f"{what} must be a number, not {text!r}") from None
    if not limits[0] <= value <= limits[1]:
        raise RequestError(f"{what} must be between {limits[0]} and {limits[1]}, not {value}")
    return value
