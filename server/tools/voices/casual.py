"""Marks plain requests the way people talk while they are thinking.

    python -m voices.casual plain.jsonl requests.jsonl [--rate correct=0.3 --rate bystander=0]

plain.jsonl has one request per line, written like the lines for voices.speak but without marks. "instead" is optional and
says what somebody could have said by mistake for a part of the text, such as the other files in the same folder:

    {"id": "7", "lang": "en", "split": "train", "text": "Rename this file to April budget.", "instead": {"April budget": ["March budget"]}}

requests.jsonl is ready for voices.speak:

    {"id": "7", "lang": "en", "split": "train", "text": "[distance 1.2] Rename this file to, um, [pause 0.9] [correct March budget | no wait, | April budget]."}

RATES says how often a request gets each kind of mark, if its text has a place for it. The same line always gets the same
marks. What was asked for never changes: `intended` in clips.jsonl is the plain text plus words such as "um" and "okay".
Noise is off: it ends with the clip, so a model could learn that the user has finished when the noise stops. Only turn it on
if the same noise goes on through the whole recording.

Everything here follows from word lists and chance, except what people nearby say. Those lines are in bystanders.jsonl. An
open-weight model wrote them (refs/README.md), and training and test share none of them.
"""

import argparse
import json
import math
import random
import re
import sys
import zlib
from functools import cache
from pathlib import Path

from .request import LANGS, NOISES, RequestError, parse
from .style import FILLERS, OPENERS

LINES = Path(__file__).with_name("bystanders.jsonl")
RATES = {"opener": 0.2, "repeat": 0.15, "correct": 0.15, "hesitate": 0.35, "bystander": 0.08, "noise": 0.0, "distance": 0.3}
FIELDS = {"id", "lang", "split", "text"}

EDITS = {
    "en": ("no wait,", "sorry,", "no,", "oh wait, no,", "uh, no,", "I mean,", "actually,", "no no,"),
    "zh": ("不对，", "啊不对，", "不是，", "说错了，", "哦不，", "等一下，", "不不，", "不是不是，"),
}
HESITATIONS = {lang: tuple(w for w in words if w not in ("I mean", "然后")) for lang, words in FILLERS.items()}
BACK = {"en": ("okay,", "sorry,", "right,", "so,", "anyway,"), "zh": ("嗯，", "好，", "那个，", "哦对，", "然后，")}

_SMALL = "the a an to in on into from of for with and my your this that these those at as or then its their our"
_SPAN = {
    "en": re.compile(
        rf"(?:(?<=^)|(?<=[.!?,;]\s))(?P<start>[A-Za-z']+(?:\s(?:{_SMALL.replace(' ', '|')}|me|you|I)\b)?)(?=\s)"
        rf"|(?<=\s)(?P<small>(?:{_SMALL.replace(' ', '|')})(?:\s(?:{_SMALL.replace(' ', '|')}))?)(?=\s[A-Za-z])"
    ),
    "zh": re.compile(
        r"(?:^|(?<=[，。！？；]))(?:帮我把|帮我|给我|我想|我要|麻烦你?|请你?|能不能|可不可以|可以|你|把|先|再|然后|那个|这个|就|在|用|从"
        r"|打开|关掉|关闭|新建|复制|删掉|删除|搜一下|搜索|找一下|查一下|点一下|点击|选中|选择|播放|设置|保存|发送)"
    ),
}
_SLOT = {
    "en": re.compile(rf"\b(?:{_SMALL.replace(' ', '|')})\b(?=\s[A-Za-z])(?!\s(?:{_SMALL.replace(' ', '|')})\b)|[,;](?=\s)", re.I),
    "zh": re.compile(
        r"(?:^|(?<=[，。！？；]))(?:帮我|给我|请|麻烦)?(?:把|在|用|从|给)|[调回拖移发改存放传贴换滚跳转]到|[改换标设变调][成为]|[发回传打转寄享]给"
        r"|[就字题]叫|(?<!目)的(?=[^，。！？；、确士])|[这那]个|[，；]"
    ),
}
_ENDS = {"en": re.compile(r"[.!?,;]+(?=\s)"), "zh": re.compile(r"[，。！？；]+(?=.)")}

_SWAPS = {
    "en": (
        "two three four five six seven eight nine", "eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen",
        "twenty thirty forty fifty sixty seventy eighty ninety", "the_first the_second the_third the_fourth the_fifth the_sixth",
        "Monday Tuesday Wednesday Thursday Friday Saturday Sunday", "January February April June July August September October November December",
        "red blue green yellow orange purple black white gray pink brown", "today tomorrow", "morning afternoon evening", "left right", "top bottom",
        "next previous", "bigger smaller", "larger smaller", "wider narrower", "bold italic", "ascending descending", "dark_mode light_mode",
        "scroll_up scroll_down", "turn_on turn_off", "zoom_in zoom_out", "^show hide", "^enable disable", "^increase decrease", "^copy move", "^open close",
    ),
    "zh": (
        "红色 蓝色 绿色 黄色 橙色 紫色 黑色 白色 灰色 粉色", "左边 右边", "左侧 右侧", "上面 下面", "顶部 底部", "左上角 右上角 左下角 右下角", "上一个 下一个", "上一页 下一页",
        "早上 上午 下午 晚上", "今天 明天 后天", "上周 这周 下周", "上个月 这个月 下个月", "周一 周二 周三 周四 周五 周六 周日", "星期一 星期二 星期三 星期四 星期五 星期六",
        "放大 缩小", "调大 调小", "调高 调低", "升序 降序", "深色 浅色", "横向 纵向", "加粗 斜体", "^打开 关掉", "^开启 关闭", "^复制 剪切",
    ),
}
_CLAUSE = {"en": r"(?:(?<=^)|(?<=[.!?,;]\s)|(?<=\band\s))", "zh": r"(?:(?<=^)|(?<=[，。！？；]))"}
_FIXED = re.compile(r"\bright(?=\s(?:now|away|there|after|before|here|click)\b)|\b(?:all|that's)\sright\b|\bnext\sto\b", re.I)
_PAIR = re.compile(r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)-(two|three|four|five|six|seven|eight|nine)\b", re.I)
_COUNT = re.compile(r"(第?[一二两三四五六七八九十百]*)([二三四五六七八九])(分钟|秒|点|号|月|个|张|页|行|列|条|次|倍|封|段|楼)(?!五|角|底)")


@cache
def _lines(lang: str, split: str) -> tuple[dict, ...]:
    rows = [json.loads(line) for line in LINES.read_text(encoding="utf-8").splitlines()]
    return tuple(r for r in rows if (r["lang"], r["split"]) == (lang, split))


def casual(text: str, lang: str, split: str, rng: random.Random, instead: dict[str, list[str]] | None = None, rates: dict[str, float] = RATES) -> str:
    """The text with marks. `rng` decides which."""
    if "[" in text:
        raise RequestError(f"the text has marks already: {text!r}")
    text = " ".join(text.split())
    edits: list[tuple[int, int, str]] = []

    def change(places: list, write) -> None:
        free = [p for p in places if all(p[1] < a or b < p[0] for a, b, _ in edits)]
        if free:
            place = rng.choice(free)
            edits.append((place[0], place[1], write(*place)))

    def lucky(kind: str) -> bool:
        return rng.random() < rates[kind]

    en, gap = lang == "en", " " if lang == "en" else ""
    if lucky("correct"):
        named, listed = _instead(text, instead or {}, lang), _swaps(text, lang)
        change(named or listed, lambda a, b, others: f"[correct {rng.choice(others)} | {rng.choice(EDITS[lang])} | {text[a:b]}]")
    if lucky("repeat"):
        change([m.span() for m in _SPAN[lang].finditer(text)], lambda a, b: f"[repeat {text[a:b]}]")
    rate = rates["hesitate"]
    while rng.random() < rate:
        change([(m.end(), m.end()) for m in _SLOT[lang].finditer(text) if m.end() < len(text)], lambda a, _: _hesitation(text[:a], lang, rng))
        rate /= 3
    if lucky("bystander"):
        change([(m.end(), m.end()) for m in _ENDS[lang].finditer(text)] + [(len(text), len(text))], lambda a, _: gap + _talk(lang, split, rng, a < len(text)))
    for a, b, new in sorted(edits, reverse=True):
        text = text[:a] + new + text[b:]
    if lucky("opener") and not text.startswith("["):
        first = text if not en or text.startswith("I ") or text[1:2].isupper() else text[0].lower() + text[1:]
        opener = rng.choice(OPENERS[lang])
        text = (opener[0].upper() + opener[1:] + ", " if en else opener + "，") + first
    marks = []
    if lucky("distance"):
        marks.append(f"[distance {round(math.exp(rng.uniform(math.log(0.5), math.log(4.0))), 1)}]")
    if lucky("noise"):
        marks.append(f"[noise {rng.choice(NOISES)} {rng.randint(5, 30)}]")
    text = " ".join([*marks, text])
    parse(text, lang)
    return text


def _hesitation(before: str, lang: str, rng: random.Random) -> str:
    pause = f"[pause {round(min(3.0, max(0.3, rng.lognormvariate(math.log(0.8), 0.5))), 1)}]"
    filler, kind = rng.choice(HESITATIONS[lang]), rng.random()
    open_end = before[-1].isalpha()
    if lang == "en":
        comma = "," if open_end else ""
        return f" {pause}" if kind < 0.35 else f"{comma} {filler},{f' {pause}' if kind < 0.75 else ''}"
    comma = "，" if open_end else ""
    return pause if kind < 0.35 else f"{pause}{filler}，" if kind < 0.75 else f"{comma}{filler}，"


def _talk(lang: str, split: str, rng: random.Random, more: bool) -> str:
    line, kind = rng.choice(_lines(lang, split)), rng.random()
    said = [f"[other {line['other']}]"] * (kind < 0.75) + [f"[aside {line['aside']}]"] * (kind >= 0.25)
    if more and rng.random() < 0.4:
        said.append(rng.choice(BACK[lang]))
    return (" " if lang == "en" else "").join(said)


def _instead(text: str, instead: dict[str, list[str]], lang: str) -> list[tuple[int, int, list[str]]]:
    edge = r"(?<![\w'-]){}(?![\w'-])" if lang == "en" else "{}"
    return [(*m.span(), others) for right, others in instead.items() if others for m in re.finditer(edge.format(re.escape(right)), text)]


def _swaps(text: str, lang: str) -> list[tuple[int, int, list[str]]]:
    found = []
    fixed = [m.span() for m in _FIXED.finditer(text)]
    for group in _SWAPS[lang]:
        words = [w.replace("_", " ") for w in group.lstrip("^").split()]
        place = _CLAUSE[lang] if group.startswith("^") else ""
        whole = r"(?<![\w'-])(?:{})(?![\w'-])" if lang == "en" else "(?:{})"
        for m in re.finditer(place + whole.format("|".join(words)), text, re.I):
            name = m[0][0].isupper() and words[0][0].islower() and not re.search(r"(?:^|[.!?]\s)$", text[: m.start()])
            if not name and all(m.end() <= a or b <= m.start() for a, b in fixed):
                found.append((*m.span(), words))
    if lang == "en":
        found += [(*m.span(), [f"{m[1]}-{n}" for n in "two three four five six seven eight nine".split()]) for m in _PAIR.finditer(text)]
    else:
        found += [(*m.span(), [f"{m[1]}{n}{m[3]}" for n in "二三四五六七八九"]) for m in _COUNT.finditer(text)]
    others = [(a, b, [w for w in words if w.lower() not in text.lower()]) for a, b, words in found]
    return [place for place in others if place[2]]


def _rate(text: str) -> tuple[str, float]:
    kind, _, value = text.partition("=")
    if kind not in RATES:
        raise argparse.ArgumentTypeError(f"unknown kind {kind!r}; one of {', '.join(RATES)}")
    return kind, float(value)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m voices.casual", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("plain", type=Path)
    parser.add_argument("requests", type=Path)
    parser.add_argument("--rate", type=_rate, action="append", default=[], metavar="KIND=SHARE", help=f"change one of {RATES}")
    args = parser.parse_args()
    rates, rows, wrong = RATES | dict(args.rate), [], []
    for number, line in enumerate(args.plain.read_text(encoding="utf-8").splitlines(), 1):
        row = json.loads(line)
        instead = row.pop("instead", None)
        try:
            if not FIELDS <= row.keys() or row["lang"] not in LANGS:
                raise RequestError(f"a request has {sorted(FIELDS)} and lang is one of {LANGS}")
            rng = random.Random(zlib.crc32(f"{row['id']} {row.get('seed')}".encode()))
            rows.append(row | {"text": casual(row["text"], row["lang"], row["split"], rng, instead, rates)})
        except RequestError as error:
            wrong.append(f"{args.plain.name}, line {number}: {error}")
    if wrong:
        sys.exit("\n".join(wrong))
    args.requests.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    print(f"{len(rows)} requests, {sum('[' in r['text'] for r in rows)} with marks")


if __name__ == "__main__":
    main()
