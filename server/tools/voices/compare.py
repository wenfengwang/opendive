"""A text and what a recognizer wrote down for it, in a form in which only what was said makes a difference.

Recognizers write numbers in their own way: "ten forty-seven" comes back as "1047" or "10:47". Numbers therefore
become digits on both sides. Where one side writes as one word what the other writes as several ("Media Wiki",
"P S four"), both become one word. Mandarin becomes toneless pinyin, digits too, because a recognizer chooses freely
among characters that sound the same. It also writes "B3-D9" when somebody says "B three to D nine".
"""

import re
import unicodedata

from .realism import normalize

_SMALL = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen"
_ORDINAL = "zeroth first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth"
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety"
_NUMBERS = {word: n for words in (_SMALL, _ORDINAL) for n, word in enumerate(words.split())}
_NUMBERS |= {form: 10 * n for n, word in enumerate(_TENS.split(), 2) for form in (word, f"{word[:-1]}ieth")}
_LAST = re.compile(rf"\b({'|'.join(_ORDINAL.split())}|\w+ieth)\b", re.I)
_SCALES = {"hundred": 100, "thousand": 10**3, "million": 10**6, "billion": 10**9}

_HAN = {char: n for n, char in enumerate("零一二三四五六七八九")} | {"〇": 0, "两": 2}
_PLACES = {"十": 10, "百": 100, "千": 1000}
_GROUPS = {"万": 10**4, "亿": 10**8}
_SYLLABLES = dict(zip("0123456789", "ling yi er san si wu liu qi ba jiu".split()))
_CELL = r"(?<![a-z\d])[a-z]{1,2}\d{1,3}(?![a-z\d])"
_HAN_NUMBER = re.compile(f"[0-9{''.join([*_HAN, *_PLACES, *_GROUPS])}]+")


def pair(text: str, heard: str, lang: str) -> tuple[list[str], list[str]]:
    a, b = units(text, lang), units(heard, lang)
    return (_join(a, b), _join(b, a)) if lang == "en" else (a, b)


def units(text: str, lang: str) -> list[str]:
    """Words in English and syllables in Mandarin, with every digit of a number on its own."""
    text = unicodedata.normalize("NFKC", text.replace("½", " 1/2")).lower()
    text = re.sub(rf"({_CELL})[-–:]({_CELL})", r"\1到\2" if lang == "zh" else r"\1 to \2", text)
    if lang == "zh":
        from pypinyin import lazy_pinyin

        text = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"百分之\1", text)
        text = re.sub(r"(?<=\d)[.:](?=\d)", "点", text)
        text = re.sub(r"(?<=[a-z\d一二两三四五六七八九])时(?![间候])", "十", text)
        said = lazy_pinyin("".join(normalize(_HAN_NUMBER.sub(_mandarin, text), "zh")), errors=list)
        return [_SYLLABLES.get(syllable, syllable) for syllable in said]
    text = re.sub(r"\$\s*(\d[\d.,]*)", r"\1 dollars ", text).replace("%", " percent ")
    text = re.sub(r"\b1\s*[/⁄]\s*2\b", " and a half ", text)
    text = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", text)
    text = re.sub(r"(?<=\w)\.(?=[a-z]{2})", " dot ", text)
    text = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", text)
    return _english(normalize(text, "en"))


def numbers(text: str, lang: str) -> list[str]:
    """The digits of every number in a text, also of those that are written in words."""
    if lang == "zh":
        return re.findall(r"\d+", _HAN_NUMBER.sub(_mandarin, unicodedata.normalize("NFKC", text).replace("百分之", " ")))
    parts = re.split(r"[,;:.!?]+(?:\s+|$)", _LAST.sub(r"\1, ", text))
    return [number for part in parts for number in re.findall(r"\d+", "".join(unit if unit.isdigit() else " " for unit in units(part, lang)))]


def _join(words: list[str], other: list[str]) -> list[str]:
    known, out = set(other), []
    while words:
        n = next((n for n in range(min(6, len(words)), 1, -1) if "".join(words[:n]) in known), 1)
        out.append("".join(words[:n]))
        words = words[n:]
    return out


def _english(words: list[str]) -> list[str]:
    out, total, group, room = [], 0, None, 0
    for word, after in zip([*words, ""], [*words[1:], "", ""]):
        spoken = 1 if word == "a" and after in _SCALES else 0 if word == "oh" and group is not None else _NUMBERS.get(word)
        if group is not None and word == "and" and room >= 100 and after in _NUMBERS:
            continue
        if group is not None and word == "point" and (after in _NUMBERS or after.isdigit()):
            continue
        if group is not None and word == "hundred":
            group, room = group * 100, 100
        elif group is not None and word in _SCALES:
            total, group, room = total + group * _SCALES[word], 0, _SCALES[word]
        elif group is not None and spoken and spoken < room:
            group, room = group + spoken, 10 if spoken >= 20 else 0
        else:
            if group is not None:
                out += str(total + group)
            total, group, room = 0, None, 0
            if spoken is not None:
                group, room = spoken, 10 if spoken >= 20 else 0
            elif word.isdigit() and not word.startswith("0"):
                group = int(word)
            else:
                out += word if word.isdigit() else [word] if word else []
    return out


def _mandarin(run: re.Match) -> str:
    parts = re.findall(r"\d+|\D", run[0])
    if not any(p in _PLACES or p in _GROUPS for p in parts):
        return "".join(p if p.isdigit() else str(_HAN[p]) for p in parts)
    total, group, n, place = 0, 0, None, 1
    for p in parts:
        if p in _GROUPS:
            total, group, n, place = (total + group + (n or 0)) * _GROUPS[p], 0, None, _GROUPS[p]
        elif p in _PLACES:
            group, n, place = group + (1 if n is None else n) * _PLACES[p], None, _PLACES[p]
        elif p in "零〇":
            n, place = None, 1
        else:
            n = int(p) if p.isdigit() else _HAN[p]
    return str(total + group + (n or 0) * max(1, place // 10))
