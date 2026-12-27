"""Makes requests that are right but for one detail: somebody asks for the bill of May, and there is only the one of April.

    python -m task_maker details worlds details.jsonl --count 200 --writer writer.sock --reader reader.sock

A program finds a detail in the contents, such as a month in the subject of a mail, the day of an event or the number in a cell. It makes a copy of the
contents in which there is a second thing like it, with another month, day or number, out of sight. The request is written about this second one. Several
tasks come of it, all with the same first screen:
- In the contents without the second thing, nothing fits. The computer looks, says what there is instead, and asks.
- In the copy, the very same request fits. The computer has to go past the thing that is nearly right, and look further.
  A mail can also be among the spam or the deleted ones. The computer looks there, too, before it asks, so there is a task for each of them.
- With the other detail in the request, and nothing else changed, it means what is there.
Some come with one more, in which the person says this last one in other words, or has a name a little wrong. There is nothing to ask then.
"""

import json
import random
import re
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from closed_loop.tasks_world import calendar as cal
from closed_loop.tasks_world.core import mentions, tok

from . import absent, asks, spoken
from .absent import ABSENT, Thing, altered, answer, at_the_end, first_said, only_this, part, sentence, shared_words, tried
from .asks import REASON, SHORT, wish
from .contents import HERE, Bad
from .kinds import kinds
from .make import Picker, alike, by_the_words, confirmed, understood
from .make import finish as whole_request
from .model import Model
from .operations import OPERATIONS
from .tasks import Row, merged
from .world import World

SAY = tomllib.loads((HERE / "details.toml").read_text(encoding="utf-8"))
Edit = Callable[[dict[str, Any]], None]
Ways = tuple[str, ...]
# What the detail is, and how often. A month is never more than half of them.
SHARES = {"month": 9, "weekday": 3, "day": 3, "quarter": 2, "year": 1, "number": 2, "city": 2, "version": 3, "event day": 4, "event time": 2, "size": 4, "amount": 2}
# How often the first screen is the application in which the thing is, and how often there is a fourth task.
NEAR, SAME = 0.6, 0.35
# These have one usual way to say them. Of all others, either of the first two is as good.
ONE_WAY = "month", "year", "city", "size", "amount", "event day", "event time"
# The other month is mostly the one before.
BEFORE = 1, 1, 1, 2, 2, 3
SHOWN = "08:00", "17:00"
NUMERALS = "零一二两三四五六七八九十百千"
NUMBER_WORDS = {*spoken.SMALL, *filter(None, spoken.TENS), "hundred", "thousand"}
ABBREVIATED = {x[:3]: n for n, x in enumerate(spoken.MONTHS) if x != "May"} | {"Sept": 8}
EN_MONTH = "|".join([*spoken.MONTHS, *ABBREVIATED])
ZH_NUMBER = r"\d{1,2}|[一二三四五六七八九十]{1,3}"
NOUNS = "floor|phase|sector|room|unit|week|chapter|lesson|batch|part|level|gate|section|module|round|session|block|building|site|volume|step|lot|zone|bay|line|stage|episode|class|apartment|warehouse|store|table|terminal|platform"
COUNTED, CALLED = "期|批|轮|章|课|节|次|届|阶段|部分|周|组|单元|版|稿", "号楼|号线|号店|期|楼|单元|号会议室|年级|号仓|号院|栋"
CITIES = {
    "en": "London Paris Berlin Madrid Rome Vienna Prague Dublin Lisbon Oslo Helsinki Copenhagen Boston Chicago Denver Seattle Austin Dallas Miami Atlanta Phoenix Portland Toronto Vancouver Montreal Calgary Sydney Melbourne Brisbane Tokyo Osaka Singapore Zurich Geneva Munich Hamburg Barcelona Amsterdam Brussels Edinburgh Manchester Bristol".split(),
    "zh": "北京 上海 广州 深圳 杭州 南京 苏州 成都 重庆 武汉 西安 长沙 郑州 青岛 济南 大连 沈阳 天津 厦门 福州 昆明 贵阳 南宁 合肥 南昌 哈尔滨 长春 太原 兰州 宁波 无锡 三亚 桂林".split(),
}
UNITS = {
    "en": {"ml": "milliliter", "l": "liter", "liter": "liter", "litre": "liter", "oz": "ounce", "ounce": "ounce", "cm": "centimeter", "mm": "millimeter", "inch": "inch", "in": "inch", "ft": "foot", "foot": "foot", "gb": "gigabyte", "tb": "terabyte", "w": "watt", "watt": "watt",
           "kg": "kilogram", "g": "gram", "lb": "pound", "pack": "pack", "piece": "piece", "pcs": "piece", "hour": "hour", "cup": "cup", "quart": "quart", "gallon": "gallon", "count": "count", "sheet": "sheet", "person": "person", "tier": "tier"},
    "zh": {"ml": "毫升", "毫升": "毫升", "l": "升", "升": "升", "cm": "厘米", "厘米": "厘米", "mm": "毫米", "毫米": "毫米", "米": "米", "英寸": "英寸", "寸": "寸", "克": "克", "g": "克", "kg": "公斤", "公斤": "公斤", "千克": "千克", "斤": "斤", "w": "瓦", "瓦": "瓦", "gb": "G",
           "片": "片", "只": "只", "支": "支", "个": "个", "件": "件", "瓶": "瓶", "包": "包", "条": "条", "双": "双", "抽": "抽", "卷": "卷", "盒": "盒", "小时": "小时", "杯": "杯", "人": "人", "层": "层"},
}
SIZE = {lang: "|".join(sorted(map(re.escape, units), key=len, reverse=True)) for lang, units in UNITS.items()}
MANY = {"inch": "inches", "foot": "feet", "person": "people", "count": "count"}
# The numbers that stand on packages. The other size is one of the next ones.
SIZES = 1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 16, 18, 20, 24, 25, 30, 32, 35, 36, 40, 45, 48, 50, 55, 60, 64, 65, 70, 75, 80, 90, 100, 120, 140, 150, 160, 180, 200, 220, 240, 250, 280, 300, 330, 350, 380, 400, 450, 480, 500, 550, 600, 650, 700, 750, 800, 900, 1000, 1200, 1500, 1800, 2000


@dataclass(frozen=True)
class Detail:
    """`here` and `asked` are the ways to say the detail as it is and as the person has it. Both have the same groups in the same order. A date can have two of them, the day of the month and
    the day of the week. `put` writes the asked one into any text in place of the one that is there."""

    what: str
    here: tuple[Ways, ...]
    asked: tuple[Ways, ...]
    put: Callable[[str], str]


@dataclass(frozen=True)
class Found:
    """A thing with such a detail. `change` is what somebody wants with it, and `second` the same with the other one. `edit` puts that other one into the contents, and `name` is what this
    copy is called. `target` has the elements in which the second one shows, `lists` where the computer can look for it before it searches."""

    sort: str
    detail: Detail
    change: Row
    second: Row
    edit: Edit
    name: str
    target: tuple[str, ...]
    lists: tuple[tuple[str, ...], ...] = ()


def once(pattern: str, title: str, flags: int = 0) -> re.Match[str] | None:
    """The only place in a title that looks like this."""
    found = [*re.finditer(pattern, title, flags)]
    return found[0] if len(found) == 1 else None


def replaced(pattern: str, new: Callable[[re.Match[str]], str]) -> Callable[[str], str]:
    return lambda text: re.sub(pattern, new, text)


def ordinal(n: int) -> str:
    *tens, last = spoken.number(n, "en").split("-")
    return "-".join([*tens, spoken.ORDINAL.get(last, last + "th")])


def in_years(n: int, lang: str) -> Ways:
    if lang == "zh":
        digits = "".join(spoken.DIGITS[int(d)] for d in str(n))
        return digits, digits.replace("零", "〇"), digits[2:] + "年"
    rest = spoken.number(n % 100, "en")
    return f"twenty {rest}" if n % 100 > 9 else f"two thousand {rest}", f"two thousand {rest}", f"two thousand and {rest}", f"twenty {rest}"


def aloud(title: str, lang: str) -> str:
    """A title in which the numbers are words. What is part of a name, such as Q3 or 4K, stays."""
    if lang == "en":
        title = re.sub(rf"\b((?:{EN_MONTH})\.? )(\d{{1,2}})(?:st|nd|rd|th)?\b(?![:.,]?\d)", lambda m: m[1] + ordinal(int(m[2])), title)
        title = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", lambda m: ordinal(int(m[1])), title)
    alone = lambda digits: rf"(?<![A-Za-z\d.,:#/-])({digits})(?![A-Za-z\d/-]|[.,:]\d)"
    return re.sub(alone(r"\d{1,5}"), lambda m: spoken.number(int(m[1]), lang), re.sub(alone(r"20[1-4]\d"), lambda m: in_years(int(m[1]), lang)[0], title))


def numeral(text: str) -> int:
    """The number that is written in digits or in Chinese."""
    return int(text) if text.isdigit() else next((n for n in range(1, 100) if spoken.number(n, "zh") == text.replace("两", "二")), 0)


def like(text: str, n: int) -> str:
    """The number written the way another one is."""
    return str(n) if text.isdigit() else spoken.number(n, "zh")


def month(title: str, lang: str, rng: random.Random, today: date) -> Detail | None:
    pattern = rf"\b({EN_MONTH})\b(?!\.? \d{{1,2}}\b)" if lang == "en" else rf"(?<![\d一二三四五六七八九十年])({ZH_NUMBER})(?=月(?!\d|[一二三四五六七八九十]+[日号]))"
    if not (m := once(pattern, title)):
        return None
    n = ({x: k for k, x in enumerate(spoken.MONTHS)} | ABBREVIATED)[m[1]] if lang == "en" else numeral(m[1]) - 1
    if not 0 <= n < 12 or not (some := [x % 12 for x in (n - back for back in BEFORE) if x >= 0 or not re.search(r"20\d\d", title)]):
        return None
    k = rng.choice(some)
    if lang == "en":
        full, short = spoken.MONTHS[n], spoken.MONTHS[n][:3]
        name = lambda found: spoken.MONTHS[k] if found.lower() == full.lower() else spoken.MONTHS[k][:3]
        put = replaced(rf"\b({full}|{short}|{full.lower()}|{short.lower()})(?![a-z])", lambda m: name(m[0]).lower() if m[0].islower() else name(m[0]))
        return Detail("month", ((spoken.MONTHS[n],),), ((spoken.MONTHS[k],),), put)
    ways = lambda x: ((spoken.number(x + 1, "zh") + "月",),)
    return Detail("month", ways(n), ways(k), replaced(rf"(?<![\d一二三四五六七八九十])({n + 1}|0{n + 1}|{spoken.number(n + 1, 'zh')})(?=月)", lambda m: like(m[1], k + 1)))


def weekday(title: str, lang: str, rng: random.Random, today: date) -> Detail | None:
    names = spoken.DAYS["en"]
    if lang == "en":
        m = once(rf"\b({'|'.join(names)})\b", title)
        if not m or re.search(rf"\d(st|nd|rd|th)\b|\b({EN_MONTH})\.? \d", title):
            return None
        n = names.index(m[1])
    else:
        m = once("(?:周|星期|礼拜)([一二三四五六])(?![期年])", title)
        if not m or re.search("[日号]", title):
            return None
        n = "一二三四五六".index(m[1])
    k = rng.choice([x for x in range(6) if x != n])
    if lang == "en":
        return Detail("weekday", ((names[n],),), ((names[k],),), replaced(rf"\b{names[n]}\b", lambda m: names[k]))
    ways = lambda x: (tuple(f"{week}{'一二三四五六'[x]}" for week in ("周", "星期", "礼拜")),)
    return Detail("weekday", ways(n), ways(k), replaced(f"(周|星期|礼拜){'一二三四五六'[n]}", lambda m: m[1] + "一二三四五六"[k]))


def ways_of_day(d: date, lang: str, with_month: bool = True) -> tuple[Ways, Ways]:
    """The ways to say a day of the month, and the day of the week."""
    if lang == "en":
        name, day = spoken.MONTHS[d.month - 1], ordinal(d.day)
        full = (f"{name} {day}", f"{name} the {day}", f"the {day} of {name}", f"{day} of {name}", f"{name} {spoken.number(d.day, 'en')}") if with_month else ()
        return (*full, f"the {day}", day), (spoken.DAYS["en"][d.weekday()],)
    m, day, week = spoken.number(d.month, "zh"), spoken.number(d.day, "zh"), "一二三四五六日"[d.weekday()]
    full = (f"{m}月{day}号", f"{m}月{day}日") if with_month else ()
    return (*full, f"{day}号", f"{day}日"), tuple(f"{x}{week}" for x in ("周", "星期", "礼拜"))


def day(title: str, lang: str, rng: random.Random, today: date) -> Detail | None:
    """A date in a title. If it names the day of the week as well, both change."""
    if lang == "en":
        m = once(rf"(?:\b(?P<month>{EN_MONTH})\.? )(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b(?![:.,–-]? ?\d)|\b(?P<alone>\d{{1,2}})(?:st|nd|rd|th)\b", title)
        n = m and int(m["day"] or m["alone"])
        index = m and m["month"] and ({x: k for k, x in enumerate(spoken.MONTHS)} | ABBREVIATED)[m["month"]] + 1
    else:
        m = once(rf"(?:(?P<month>{ZH_NUMBER})月)(?P<day>{ZH_NUMBER})[日号](?![-至到—~])|(?<![\d一二三四五六七八九十])(?P<alone>{ZH_NUMBER})[日号](?=[前的截上中下晚早，。：、 ]|$)", title)
        n = m and numeral(m["day"] or m["alone"])
        index = m and m["month"] and numeral(m["month"])
    if not m or not 1 <= n <= 28:
        return None
    index = index or today.month
    here = min((date(year, index, n) for year in (today.year - 1, today.year, today.year + 1)), key=lambda d: abs((d - today).days))
    there = here + timedelta(days=rng.choice([x for x in range(-6, 8) if x and 1 <= n + x <= 28]))
    names = spoken.DAYS["en"] if lang == "en" else [f"[周期拜]{x}" for x in "一二三四五六日"]
    week = [x for x in range(7) if re.search(names[x], title)]
    if len(week) > 1 or week and week[0] != here.weekday():
        return None
    ways = lambda d: ways_of_day(d, lang, bool(m["month"]))

    def put(text: str) -> str:
        if lang == "en":
            end = lambda k: "th" if 10 < k % 100 < 14 else {1: "st", 2: "nd", 3: "rd"}.get(k % 10, "th")
            text = re.sub(rf"(\b(?:{EN_MONTH})\.? |\b)0?{n}(st|nd|rd|th)?\b(?![:.,]?\d)", lambda x: f"{x[1]}{there.day}{end(there.day) if x[2] else ''}" if x[1].strip() or x[2] else x[0], text)
            return re.sub(rf"\b{spoken.DAYS['en'][here.weekday()]}\b", spoken.DAYS["en"][there.weekday()], text)
        text = re.sub(rf"(?<![\d一二三四五六七八九十])(0?{n}|{spoken.number(n, 'zh')})(?=[日号])", lambda x: like(x[1], there.day), text)
        return re.sub(f"(周|星期|礼拜){'一二三四五六日'[here.weekday()]}", lambda x: x[1] + "一二三四五六日"[there.weekday()], text)

    return Detail("day", ways(here), ways(there), put)


def quarter(title: str, lang: str, rng: random.Random, today: date) -> Detail | None:
    names = [ordinal(n) for n in range(1, 5)]
    m = once(rf"\bQ([1-4])\b|\b({'|'.join(names)})[- ]quarter\b" if lang == "en" else r"(?<![A-Za-z])Q([1-4])(?!\d)|第?([一二三四1-4])季度", title, re.I if lang == "en" else 0)
    if not m:
        return None
    n = int(m[1]) if m[1] else names.index(m[2].lower()) + 1 if lang == "en" else numeral(m[2])
    k = rng.choice([x for x in (n - 1, n - 1, n + 1, n + 2, n - 2) if 1 <= x <= 4])
    if lang == "en":
        ways = lambda x: ((f"{names[x - 1]} quarter", f"Q{x}", f"quarter {spoken.number(x, 'en')}"),)
        put = lambda text: re.sub(rf"\b{names[n - 1]}(?=[- ]quarter)", names[k - 1], re.sub(rf"\b([Qq]){n}\b", rf"\g<1>{k}", text))
    else:
        ways = lambda x: ((f"第{spoken.number(x, 'zh')}季度", f"{spoken.number(x, 'zh')}季度", f"Q{x}", f"{spoken.number(x, 'zh')}季"),)
        put = lambda text: re.sub(f"({n}|{spoken.number(n, 'zh')})(?=季度)", lambda x: like(x[1], k), re.sub(rf"([Qq]){n}(?!\d)", rf"\g<1>{k}", text))
    return Detail("quarter", ways(n), ways(k), put)


def year(title: str, lang: str, rng: random.Random, today: date) -> Detail | None:
    if not (m := once(r"(?<![\d#-])(20[23]\d)(?![\d-])", title)):
        return None
    n, k = int(m[1]), int(m[1]) - rng.choice((1, 1, 2))
    return Detail("year", (in_years(n, lang),), (in_years(k, lang),), replaced(rf"(?<!\d){n}(?!\d)", lambda m: str(k)))


def version(title: str, lang: str, rng: random.Random, today: date) -> Detail | None:
    m = once(r"(?<![A-Za-z])(?:v|V|ver\.?|Ver\.?|version|Version|rev|Rev|revision|Revision)[ ._-]?(\d{1,2})(?![\d.]*\d)" + ("" if lang == "en" else rf"|第({ZH_NUMBER})[版稿]"), title.replace("_", " "))
    if not m or not (n := numeral(next(filter(None, m.groups())))) or n > 12:
        return None
    k = n + 1 if n == 1 or rng.random() < 0.7 else n - 1
    if lang == "en":
        what = "revision" if "rev" in m[0].lower() else "version"
        ways = lambda x: ((f"{what} {spoken.number(x, 'en')}", f"V{x}", f"V {spoken.number(x, 'en')}", f"{ordinal(x)} {what}", f"rev {spoken.number(x, 'en')}", f"version {spoken.number(x, 'en')}", f"{ordinal(x)} version"),)
    else:
        ways = lambda x: ((f"第{spoken.number(x, 'zh')}版", f"第{spoken.number(x, 'zh')}稿", f"V{x}", f"版本{spoken.number(x, 'zh')}", f"{spoken.number(x, 'zh')}版"),)
    put = lambda text: re.sub(rf"((?<![A-Za-z])(?:[vV]|[vV]er\.?|[vV]ersion|[rR]ev|[rR]evision)[ ._-]?)0?{n}(?![\d.]*\d)", rf"\g<1>{k}", re.sub(rf"(?<=第)({n}|{spoken.number(n, 'zh')})(?=[版稿])", lambda x: like(x[1], k), text))
    return Detail("version", ways(n), ways(k), put)


def number(title: str, lang: str, rng: random.Random, today: date) -> Detail | None:
    m = once(rf"\b({NOUNS}) ?#?(\d{{1,2}})\b(?![.:]\d)", title, re.I) if lang == "en" else once(rf"(第)({ZH_NUMBER})({COUNTED})(?!度)|(?<![第\d一二三四五六七八九十])(\d{{1,2}})({CALLED})", title)
    if not m:
        return None
    n = int(m[2]) if lang == "en" else numeral(m[2] or m[4])
    if not 1 <= n <= 20:
        return None
    k = rng.choice([x for x in (n - 1, n + 1, n + 2) if x > 0])
    if lang == "en":
        noun = m[1].lower()
        ways = lambda x: ((f"{noun} {spoken.number(x, 'en')}", f"{ordinal(x)} {noun}"),)
        return Detail("number", ways(n), ways(k), replaced(rf"(?i)\b({noun} ?#?){n}\b", lambda m: f"{m[1]}{k}"))
    unit = m[3] or m[5]
    ways = lambda x: ((f"第{spoken.number(x, 'zh')}{unit}", f"{spoken.number(x, 'zh')}{unit}"),)
    return Detail("number", ways(n), ways(k), replaced(rf"(?<![\d一二三四五六七八九十])({n}|{spoken.number(n, 'zh')})(?={unit})", lambda m: like(m[1], k)))


def city(title: str, lang: str, rng: random.Random, today: date) -> Detail | None:
    here = [x for x in CITIES[lang] if re.search(rf"\b{x}\b" if lang == "en" else x, title)]
    if len(here) != 1 or lang == "en" and re.search(rf"\b{here[0]} [A-Z]\w+ (Order|Invoice|Bill|Statement|Newsletter)\b", title):
        return None
    other = rng.choice([x for x in CITIES[lang] if x != here[0]])
    return Detail("city", ((here[0],),), ((other,),), replaced(rf"\b{here[0]}\b" if lang == "en" else here[0], lambda m: other))


IN_TITLES = month, weekday, day, quarter, year, version, number, city


def pattern(way: str, lang: str) -> str:
    """How one way to say a detail can be written in a request."""
    if lang == "en":
        return r"\b" + "[- ]".join(map(re.escape, re.split("[- ]", way))) + r"\b"
    edge = lambda c: f"[{NUMERALS}]" if c in NUMERALS else "[A-Za-z0-9]" if c.isascii() else "(?!)"
    return f"(?<!{edge(way[0])})".replace("(?<!(?!))", "") + re.escape(way) + f"(?!{edge(way[-1])})"


def places(ways: Ways, said: str, lang: str) -> list[tuple[int, int, int]]:
    """Where a request says a detail, and in which way. The longest way wins, and a part of a longer number is none."""
    out: list[tuple[int, int, int]] = []
    for k in sorted(range(len(ways)), key=lambda k: -len(ways[k])):
        for m in re.finditer(pattern(ways[k], lang), said, re.I):
            before, after = (re.search(p, said[a:b].lower()) for p, a, b in ((r"([a-z]+)[- ]$", 0, m.start()), (r"^[- ](?:and )?([a-z]+)", m.end(), len(said))))
            cut = lang == "en" and (before and before[1] in NUMBER_WORDS and tok(ways[k]).split()[0] in NUMBER_WORDS or after and after[1] in NUMBER_WORDS and tok(ways[k]).split()[-1] in NUMBER_WORDS)
            if not cut and not any(m.start() < end and start < m.end() for start, end, _ in out):
                out.append((m.start(), m.end(), k))
    return out


def swapped(said: str, d: Detail, lang: str) -> tuple[str, str, str] | None:
    """The request with the detail that is there, and how it says the one and the other. None unless it says the detail just once, in a way that a program knows."""
    found = [places(ways, said, lang) for ways in d.asked]
    if any(len(some) > 1 for some in found) or not any(found):
        return None
    now, asked, here = said, [], []
    for (start, end, k), group in sorted(((some[0], n) for n, some in enumerate(found) if some), reverse=True):
        new = d.here[group][min(k, len(d.here[group]) - 1)]
        asked, here = [said[start:end], *asked], [new, *here]
        new = new[0].upper() + new[1:] if start == 0 else new
        head = now[:start]
        if lang == "en" and (article := re.search(r"\b([Aa])n? $", head)):
            head = head[: article.start()] + article[1] + ("n " if re.match(r"(?i)[aeio]|un(?!i)", new) else " ")
        now = head + new + now[end:]
    return now, " ".join(asked) if lang == "en" else "".join(asked), " ".join(here) if lang == "en" else "".join(here)


def renamed(facts: dict[str, Any], i: str, new: str) -> dict[str, Any]:
    """The facts about one thing, for another one."""
    return {".".join(new if x == i else x for x in k.split(".")): v for k, v in facts.items() if i in k.split(".")}


def mail_ways(w: World, i: str, rng: random.Random) -> Iterator[Callable[[str], Row]]:
    m = w.mails[i]
    yield lambda x: wish("mail_open", mail=x)
    to = rng.choice(("archive", "trash")) if m["folder"] == "inbox" else "inbox"
    yield lambda x: wish("mail_move", mails=[x], to=to)
    if free := [x for x in w.labels if x not in m["labels"]]:
        label = rng.choice(free)
        yield lambda x: wish("mail_label", mails=[x], label=label, on=True)


def alone(w: World) -> list[str]:
    """The received mails by people who have written nothing else, and about which nobody else asks."""
    known, late = absent.told(w), {m["from"]["name"] for m in part(w.folder, "mail")["messages"] if m["folder"] == "later"}
    count = Counter(m["from"]["name"] for m in w.mails.values())
    return [i for i, m in w.mails.items() if m["folder"] in ("inbox", "archive") and i not in known and m["from"]["name"] not in late and count[m["from"]["name"]] == 1]


def mails(w: World, rng: random.Random) -> Iterator[Found]:
    """The second mail stands at the very end of the inbox, or in the archive."""
    oldest = min((m["time"] for m in w.mails.values() if m["folder"] == "inbox"), default="")
    for i in alone(w):
        m = w.mails[i]
        everything = " . ".join([m["subject"], m["body"], *(a["name"] for a in m["attachments"])])
        for kind in IN_TITLES:
            d = kind(m["subject"], w.lang, rng, w.today)
            if d is None or d.what == "city" and d.here[0][0] in m["from"]["name"] or (subject := d.put(m["subject"])) == m["subject"] or any(tok(subject) == tok(x["subject"]) for x in w.mails.values()) or any(places(ways, everything, w.lang) for ways in d.asked[:1]):
                continue
            for way in mail_ways(w, i, rng):
                new, change = f"{i}b", way(i)
                far = change["op"] == "mail_move" and m["folder"] == "inbox" or change["op"] != "mail_move" and rng.random() < 0.5
                folder, when = ("inbox", oldest) if far else ("archive", m["time"])
                day_before = (date.fromisoformat(when[:10]) - timedelta(days=rng.randint(1, 6))).isoformat() + when[10:]

                def edit(parts: dict[str, Any], i: str = i, new: str = new, d: Detail = d, folder: str = folder, when: str = day_before) -> None:
                    one = next(x for x in parts["mail"]["messages"] if x["id"] == i)
                    files = [a | {"name": d.put(a["name"].replace("_", " ")).replace(" ", "_") if "_" in a["name"] else d.put(a["name"])} for a in one["attachments"]]
                    parts["mail"]["messages"].append(one | {"id": new, "folder": folder, "time": when, "read": True, "starred": False, "subject": d.put(one["subject"]), "body": d.put(one["body"]), "attachments": files})
                    parts["facts"] |= renamed(parts["facts"], i, new) | {f"mail.{new}.folder": folder}
                    if folder == "inbox":
                        del parts["facts"][f"mail.{new}.folder"]

                yield Found("mail", d, change, way(new), edit, f"{new}-{d.what}-{'inbox' if far else 'archive'}", (f"mail.row_{new}",), (("mail.folder", "archive" if change["args"].get("to") == "inbox" else "inbox"),))


def files(w: World, rng: random.Random) -> Iterator[Found]:
    """What version the file of a mail is can only be seen once the mail is open."""
    for i in alone(w):
        m = w.mails[i]
        if m["folder"] != "inbox" or len(m["attachments"]) != 1 or re.search(r"\b(version|revision|draft|v\d)\b|[版稿]", f"{m['subject']} {m['body']}", re.I):
            continue
        stem = m["attachments"][0]["name"].rsplit(".", 1)
        d = version(stem[0], w.lang, rng, w.today)
        if d is None or (name := d.put(m["attachments"][0]["name"])) == m["attachments"][0]["name"]:
            continue

        def edit(parts: dict[str, Any], i: str = i, name: str = name) -> None:
            next(x for x in parts["mail"]["messages"] if x["id"] == i)["attachments"][0]["name"] = name

        yield Found("file", d, wish("mail_file", mail=i), wish("mail_file", mail=i), edit, f"{i}b-version-file", ("mail.att_0",), (("mail.file", i),))


def seen(start: str, end: str) -> bool:
    """Whether the calendar shows these hours without scrolling."""
    return SHOWN[0] <= start and end <= SHOWN[1]


def event_ways(w: World, i: str, rng: random.Random) -> Iterator[Callable[[str], Row]]:
    yield lambda x: wish("event_open", event=x)
    for op, what, stands in (("event_title", "title", w.words["titles"]), ("event_notes", "notes", w.words["notes"])):
        said = [x for k, x in stands.items() if k != i and not absent.alike(w, x, w.events[i]["title"])]
        if said and (what == "title" or not w.events[i]["desc"]):
            new = {what: rng.choice(said)}
            yield lambda x, op=op, new=new: wish(op, event=x, **new)


def ways_of_time(minutes: int, lang: str) -> Ways:
    hour, half = (minutes // 60 + 11) % 12 + 1, minutes % 60 == 30
    if lang == "en":
        h, side = spoken.number(hour, "en"), "AM" if minutes < 720 else "PM"
        return (f"{h} thirty {side}", f"half past {h}", f"{h} thirty") if half else (f"{h} {side}", f"{h} o'clock", h)
    h = "两" if hour == 2 else spoken.number(hour, "zh")
    return (f"{h}点半", f"{h}点三十分", f"{h}点三十") if half else (f"{h}点钟", f"{h}点整", f"{h}点")


def events(w: World, rng: random.Random) -> Iterator[Found]:
    """The same event on another day, or at another time of the same day."""
    count, monday = Counter(e["title"] for e in w.events.values()), date.fromisoformat(cal.monday(w.today.isoformat()))
    for i in w.timed:
        e = w.events[i]
        on, length = date.fromisoformat(e["date"]), cal.minutes(e["end"]) - cal.minutes(e["start"])
        if count[e["title"]] > 1 or on < w.today or e["repeat"] or not absent.words_of(e["title"], w.lang) or not shared_words(w, i, [i]) or re.search(rf"\d|{asks.SAYS_DAY[w.lang]}", e["title"], re.I):
            continue
        free = lambda on, start: all(x["allDay"] or x["date"] != on or cal.minutes(x["end"]) <= start or cal.minutes(x["start"]) >= start + length for x in w.events.values())
        some: list[tuple[Detail, str, int]] = []
        days = [on + timedelta(days=n) for n in range(-7, 9) if n and n % 7]
        if days := [x for x in days if x >= w.today and free(x.isoformat(), cal.minutes(e["start"]))]:
            # Most of them are in the same week, where both days can be seen.
            other = rng.choice([x for x in days if x - timedelta(days=x.weekday()) == on - timedelta(days=on.weekday())] * 2 or days)
            some.append((Detail("event day", ways_of_day(on, w.lang), ways_of_day(other, w.lang), str), other.isoformat(), cal.minutes(e["start"])))
        start = cal.minutes(e["start"])
        times = [start + 60 * n for n in range(-5, 6) if abs(60 * n) >= length + 30 and 480 <= start + 60 * n and start + 60 * n + length <= 1290 and (start + 60 * n < 720) == (start < 720) and (start + 60 * n < 1080) == (start < 1080)]
        if start % 30 == 0 and (times := [x for x in times if free(e["date"], x) and not (w.lang == "en" and 1 in ((x // 60) % 12, (start // 60) % 12))]):
            other = rng.choice(times)
            some.append((Detail("event time", (ways_of_time(start, w.lang),), (ways_of_time(other, w.lang),), str), e["date"], other))
        for d, when, first in some:
            clock = lambda x: f"{x // 60:02d}:{x % 60:02d}"
            for way in event_ways(w, i, rng):
                new = f"{i}b"

                def edit(parts: dict[str, Any], i: str = i, new: str = new, when: str = when, a: str = clock(first), b: str = clock(first + length)) -> None:
                    one = next(x for x in parts["calendar"]["events"] if x["id"] == i)
                    parts["calendar"]["events"].append(one | {"id": new, "date": when, "start": a, "end": b})
                    parts["facts"] |= renamed(parts["facts"], i, new) | {f"calendar.{new}.when": f"{when} {a}-{b}"}

                lists = (("calendar.week", cal.monday(when)),) if seen(clock(first), clock(first + length)) else ()
                yield Found("event", d, way(i), way(new), edit, f"{new}-{d.what.replace(' ', '-')}", (f"calendar.res_{new}", f"calendar.ev_{new}"), lists)


def products(w: World, rng: random.Random) -> Iterator[Found]:
    """The same product in another size, where the size stands in the title."""
    busy, units = absent.shown(w), UNITS[w.lang]
    where = rf"(?<![\d.])(\d{{1,4}})([- ]?)({SIZE[w.lang]}){r's?\b' if w.lang == 'en' else ''}"
    for i, p in w.products.items():
        if i in busy or i in w.cart or p["colors"] or p["sizes"] or not p["stock"] or sum((x["brand"], x["cat"]) == (p["brand"], p["cat"]) for x in w.products.values()) > 1:
            continue
        m = once(where, p["title"], re.I)
        if not m or len(re.findall(r"\d+", p["title"])) > 1:
            continue
        n, unit = int(m[1]), units[m[3].lower()]
        doubles = unit in ("gigabyte", "terabyte", "G")
        if not doubles and n not in SIZES:
            continue
        at = 0 if doubles else SIZES.index(n)
        near = [n * 2, n // 2] if doubles else [SIZES[x] for x in range(max(0, at - 3), min(len(SIZES), at + 4)) if x != at]
        k = rng.choice([x for x in near if x and (x < 2) == (n < 2)] or [n * 2])
        ways = lambda x: ((spoken.number(x, w.lang), "两" if x == 2 else spoken.number(x, w.lang)) if w.lang == "zh" else (spoken.number(x, w.lang),),)
        d = Detail("size", ways(n), ways(k), replaced(rf"(?<![\d.]){n}(?![\d.]*\d)", lambda m, k=k: str(k)))

        def edit(parts: dict[str, Any], i: str = i, d: Detail = d, by: float = (k / n) ** 0.5) -> None:
            one = next(x for x in parts["shop"]["products"] if x["id"] == i)
            parts["shop"]["products"].append(one | {"id": f"{i}b", "title": d.put(one["title"]), "keywords": d.put(one["keywords"]), "price": round(one["price"] * by, 2), "old": None, "reviews": one["reviews"] // 2 + 7})

        for way in (lambda x: wish("product_open", product=x), lambda x: wish("cart", product=x, color="", size=0, count=1)):
            yield Found("product", d, way(i), way(f"{i}b"), edit, f"{i}b-size", (f"shop.title_{i}b",))


def nearby(n: int, rng: random.Random) -> int:
    """A number that somebody could take for this one: one of its last digits that isn't zero is another one."""
    step = next(10**e for e in range(6, -1, -1) if n % 10**e == 0)
    return n + step * rng.choice([x for x in (-3, -2, -1, 1, 2, 3) if n + step * x > 0 and (n // step + x) % 10])


def cells(w: World, rng: random.Random) -> Iterator[Found]:
    """Somebody says what a number is to be, and what it is now. That isn't what the table has."""
    known = w.about["number"]
    for number, (sheet, table) in enumerate(w.sheets.items()):
        for a in OPERATIONS["cell"].choices(w):
            ref, old = a["cell"], table.get(a["cell"], "")
            if a["sheet"] != sheet or not a["value"].isdigit() or not re.fullmatch(r"[1-9]\d{1,4}", old) or (sheet, ref) == (known["sheet"], known["cell"]):
                continue
            n, value = int(old), int(a["value"])
            other = nearby(n, rng)
            if str(other) in (a["value"], *(x for r, x in table.items() if r[1:] == ref[1:])) or value == n:
                continue
            d = Detail("amount", ((spoken.number(n, w.lang),),), ((spoken.number(other, w.lang),),), str)

            def edit(parts: dict[str, Any], number: int = number, sheet: str = sheet, ref: str = ref, other: int = other) -> None:
                cells = parts["sheet"]["sheets"][number]["cells"]
                cells[ref] = str(other)
                head = f"sheet.{sheet}."
                parts["facts"] = {k: v for k, v in parts["facts"].items() if not k.startswith(head)} | {head + r: v for r, v in World.values(None, cells).items()}

            change = wish("cell", **a)
            yield Found("cell", d, change, change, edit, f"{number}{ref}b-amount", (f"sheet.c_{ref}",))


FINDERS: tuple[Callable[[World, random.Random], Iterator[Found]], ...] = (mails, files, events, products, cells)


def everything(w: World, rng: random.Random, held: Sequence[str]) -> list[Found]:
    return [f for find in FINDERS for f in find(w, rng) if not kinds(merged(w, [f.change])) & {*held}]


def visible(w: World, f: Found, start: Row) -> bool:
    """Whether the second thing can be seen on this first screen of its contents."""
    if start["app"] != OPERATIONS[f.change["op"]].app:
        return False
    match f.sort:
        case "mail":
            return start.get("mailfolder") == w.mails[mail_of(f.second)]["folder"]
        case "event":
            return bool(f.lists) and f.lists[0][1] == cal.monday(w.today.isoformat())
        case "cell":
            return start.get("sheettab", 0) == [*w.sheets].index(f.change["args"]["sheet"])
    return False


def first_screen(w: World, picker: Picker, f: Found, rng: random.Random) -> Row:
    while visible(w, f, start := picker.start([f.change | {"route": ""}], rng.random() < NEAR)[0]):
        pass
    return start


def topic(a: str, b: str, said: str, lang: str) -> str:
    """The longest words that both titles have and that the person has said."""
    if lang == "en":
        some = [x for x in re.findall(r"[A-Za-z]{4,}", a) if x.lower() not in asks.COMMON and mentions(b, x) and mentions(said, x)]
        return max(some, key=len, default="")
    runs = (a[n : n + many] for many in range(min(6, len(a)), 1, -1) for n in range(len(a) - many + 1))
    return next((x for x in runs if re.fullmatch(absent.TITLES["zh"], x) and x in b and x in said), "")


def looks(w: World, f: Found, said: str, rng: random.Random) -> list[list[str]] | None:
    """Where the computer looks: in every place that there is, and what is there instead is on the screen in the last one. None if the person has said no word that can be typed."""
    lists, a = [[*x] for x in f.lists], f.second["args"]
    match f.sort:
        case "mail":
            i = mail_of(f.second)
            who = w.mails[i]["from"]["name"]
            words = first_said(said, who, *([who.split()[0]] if w.lang == "en" else [])) or topic(w.mails[i]["subject"], w.mails[i[:-1]]["subject"], said, w.lang)
            return [*lists, ["mail.search", words], *last_folders(f.second, rng)] if words else None
        case "file":
            return lists
        case "event":
            i = a["event"]
            words = [x for x in shared_words(w, i, [i[:-1]]) if mentions(said, x)]
            old, new = w.events[i[:-1]], w.events[i]
            if words:
                return [*lists, ["calendar.search", words[0]]]
            return lists if lists and seen(old["start"], old["end"]) and cal.monday(old["date"]) == cal.monday(new["date"]) else None
        case "product":
            words = [x for x in (first_said(said, w.kind(a["product"])), first_said(said, w.products[a["product"]]["brand"].lower())) if x]
            return [["shop.search", x] for x in rng.sample(words, len(words))] or None
    tab, *more = [["sheet.tab", a["sheet"]], *(["sheet.tab", x] for x in w.sheets if x != a["sheet"])]
    return [tab] if mentions(said, a["sheet"]) else [*more, tab]


def last_folders(change: Row, rng: random.Random) -> list[list[str]]:
    """Where the computer looks once a search has not found a mail. Nobody looks for it in the folder into which it is to go."""
    return [["mail.folder", x] for x in rng.sample(("spam", "trash"), 2) if x != change["args"].get("to")]


def mail_of(change: Row) -> str:
    return change["args"]["mails"][0] if "mails" in change["args"] else change["args"]["mail"]


def first_is_wrong(w: World, change: Row, places: list[list[str]]) -> Row:
    """Nobody should learn to go to the inbox for a mail in the archive, or to the first of several tables if the number is in the second."""
    (name, *what), a = places[0], change["args"]
    return {"wrong": 1} if name == "mail.folder" and what != [w.mails[mail_of(change)]["folder"]] or name == "sheet.tab" and what != [a["sheet"]] else {}


def further_away(w: World, there: Row) -> list[Row]:
    """The same request in contents in which the mail is in the third or the fourth place, although the first two show one much like it."""
    out, change = [], there["changes"][0]
    for _, folder in there["looks"]["places"][2:]:

        def edit(parts: dict[str, Any], folder: str = folder) -> None:
            next(m for m in parts["mail"]["messages"] if m["id"] == mail_of(change))["folder"] = folder
            parts["facts"][f"mail.{mail_of(change)}.folder"] = folder

        away = World(altered(w.folder, folder, edit))
        changes = [change | {"route": rng_route(away, change, there["request"])}]
        out.append(there | {"id": f"{there['id'].removesuffix('-there')}-{folder}", "contents": away.name, "changes": changes, "goal": merged(away, changes), "looks": there["looks"] | {"wrong": 1}})
    return out


def size_of(title: str, lang: str) -> str:
    """The size in a title with its unit, in words."""
    m = re.search(rf"(?<![\d.])(\d{{1,4}})[- ]?({SIZE[lang]}){r's?\b' if lang == 'en' else ''}", title, re.I)
    unit = UNITS[lang][m[2].lower()]
    return spoken.number(int(m[1]), lang) + (unit if lang == "zh" else f" {unit if m[1] == '1' else MANY.get(unit, unit + 's')}")


def named(w: World, f: Found, detail: str) -> World:
    """The contents, in which everything has its full name, with the numbers in words. If the name does not have the detail, it is added."""
    w = asks.whole_heads(w)
    w.briefly = lambda alone: False
    mail, product = w.mail, w.product
    w.mail = lambda i: aloud(mail(i), w.lang)
    if f.sort == "product":
        full = lambda p, size: w.say(f"the {p['brand']} {w.kind(p['id'])} with {size}", f"{size}的{p['brand']}{w.kind(p['id'])}")
        w.product = lambda i: full(w.products[i], size_of(w.products[i]["title"], w.lang)) if i.removesuffix("b") == f.change["args"]["product"] else product(i)
    if f.sort == "file":
        stem = re.split(r"[ _-]*(?:v|ver|version|rev|revision|第)[ ._-]?[\d一二三四五六七八九十]", next(iter(w.mails[f.change["args"]["mail"]]["attachments"]))["name"].rsplit(".", 1)[0], flags=re.I)[0].replace("_", " ").strip()
        usual, stem = w.mail, stem or w.say("file", "文件")
        w.mail = lambda i: w.say(f'{usual(i)}, which is {detail} of "{stem}",', f"{usual(i)}（“{stem}”的{detail}）")
    if f.detail.what == "event time":
        plain = w.event
        w.event = lambda i: w.say(f"{plain(i)} at {spoken.time(w.events[i]['start'], 'en')}", f"{spoken.date(w.events[i]['date'], 'zh')}{spoken.time(w.events[i]['start'], 'zh')}的日程“{w.events[i]['title']}”")
    return w


def described(left: World, w: World, f: Found, asked: str, here: str) -> Thing:
    """What the computer hears about the missing thing and about the one that is there. `asked` and `here` are the detail the way the request says it."""
    say, a, b = w.say, f.second["args"], f.change["args"]
    one = lambda x: say(f"the {x} one", f"{x}的那个")
    match f.sort:
        case "mail":
            i, there = mail_of(f.second), mail_of(f.change)
            name, fits = say(f'a mail "{w.mails[i]["subject"]}" from {w.mails[i]["from"]["name"]}', f"{w.mails[i]['from']['name']}发来的邮件“{w.mails[i]['subject']}”"), asks.thing(left, "mail", there)
            one = lambda x: say(f"the {x} one", f"{x}的那封")
        case "file":
            file, there = (x.mails[b["mail"]]["attachments"][0]["name"] for x in (w, left))
            name, fits = say(f'{asked} of the file, "{file}"', f"文件的{asked}“{file}”"), say(f'the file "{there}", which came with {left.mail(b["mail"])}', f"{left.mail(b['mail'])}附带的文件“{there}”")
            one = lambda x: x
        case "event":
            name, fits = asks.thing(w, "event", a["event"]), asks.thing(left, "event", b["event"])
            one = lambda x: say(f"the one {'at' if f.detail.what == 'event time' else 'on'} {x}", f"{x}的那个")
        case "product":
            p, unit = left.products[b["product"]], size_of(left.products[b["product"]]["title"], w.lang).removeprefix(spoken.number(int(re.search(r"\d+", left.products[b["product"]]["title"])[0]), w.lang)).strip()
            name, fits = (say(f"a {p['brand']} {w.kind(p['id'])} with {x} {unit}", f"{x}{unit}的{p['brand']}{w.kind(p['id'])}") for x in (asked, here))
            one = lambda x: say(f"the one with {x} {unit}", f"{x}{unit}的")
        case _:
            table, ref = left.sheets[b["sheet"]], b["cell"]
            row, head = table[f"A{ref[1:]}"], asks.whole(table[f"{ref[0]}1"])
            name, fits = say(f'the number {asked} for "{row}" in the column "{head}"', f"“{row}”那一行、“{head}”那一列的数字{asked}"), asks.thing(left, "cell", f"{b['sheet']}.{ref}")
            one = lambda x: say(f"{x}, which stands there now", f"现在写着的{x}")
    return Thing(f.sort if f.sort != "file" else "mail", ("detail",), f.second, f.target, asked, aloud(name, w.lang), (f.change,), (one(here),), (aloud(fits, w.lang),))


def written(left: World, w: World, f: Found, name: str, start: Row, writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> tuple[Row, Row, Thing]:
    """The two tasks in which the thing is there: in the copy with the second one, and in the contents as they are, with the other detail in the request."""
    lang, common = w.lang, {"lang": w.lang, "start": start, "apps": sorted({start["app"], OPERATIONS[f.change["op"]].app})}
    say = SAY[lang]
    words = rng.choice(f.detail.asked[0][: 1 if f.detail.what in ONE_WAY else 2])
    full = named(w, f, words)
    row = {"id": f"{name}.{len(tries)}", "contents": w.name, **common, "rule": say["says_it_once"].format(words=words), "changes": [f.second | {"route": rng.choice(OPERATIONS[f.second["op"]].routes(w, **f.second["args"]))}], "goal": merged(w, [f.second])}
    there = whole_request(full, row, writer, reader)
    if "request" not in there:
        raise Bad("; ".join(there["tries"][-2:]))
    said = there["request"]
    if (new := swapped(said, f.detail, lang)) is None or re.search("|".join(x for x, _ in asks.NEAR_DAYS[lang]), said, re.I) and f.detail.what == "event day":
        raise Bad(f"{said!r}: " + say["says_it_once"].format(words=words))
    right, asked, here = new
    if f.detail.what == "event day" and not places(f.detail.asked[0], said, lang) and cal.monday(left.events[f.change["args"]["event"]]["date"]) != cal.monday(w.events[f.second["args"]["event"]]["date"]):
        raise Bad(f"{said!r}: " + say["which_week"])
    if re.search(REASON[lang], said, re.I) or lang == "en" and re.search(SHORT, said, re.I) or asks.other_day(w, [f.second], said):
        raise Bad(f"{said!r}: " + asks.SAY[lang]["odd"])
    thing = described(left, w, f, asked, here)
    # The number in the cell is the only one that somebody could mean, whatever it is now.
    if f.sort != "cell" and (why := only_this(w, left, thing, said, reader, rng)):
        raise Bad(f"{said!r}: {why}")
    goal = merged(left, [f.change])
    same = {"id": f"{name}-right", "contents": left.name, **common, "changes": [f.change], "goal": goal, "request": right}
    changes = agreed(left, f, right, same, reader)
    del there["rule"]
    return there | {"id": f"{name}-there", "kinds": sorted(kinds(there["goal"]))}, same | {"changes": changes, "kinds": sorted(kinds(goal))}, thing


def agreed(left: World, f: Found, said: str, row: Row, reader: Model) -> list[Row]:
    """The changes, with ways that type only what was said. The other model has to hear the same from these words."""
    sounds, got = understood(left, said, reader)
    try:
        goal = merged(left, got)
    except (KeyError, ValueError, AttributeError, TypeError, RecursionError):
        goal = None
    if sounds != "clear" or goal is None or not alike(goal, row["goal"]):
        raise Bad(f"{said!r}: was understood as {json.dumps(got, ensure_ascii=False)}, {sounds}")
    if not confirmed(named(left, f, f.detail.here[0][0]), said, row, reader):
        raise Bad(f"{said!r}: " + SAY[left.lang]["not_the_same"])
    changes = [c | {"route": rng_route(left, c, said)} for c in row["changes"]]
    ways = by_the_words(left, changes, said)
    if ways is None:
        raise Bad(f"{said!r}: " + SAY[left.lang]["nothing_to_type"])
    return ways


def rng_route(w: World, c: Row, said: str) -> str:
    return random.Random(said).choice(OPERATIONS[c["op"]].routes(w, **c["args"]))


def in_other_words(left: World, f: Found, right: Row, thing: Thing, here: str, writer: Model, reader: Model, rng: random.Random, tries: list[str]) -> Row:
    """The same request the way somebody says it who does not know the exact name. The detail stays as it is."""
    say, said = SAY[left.lang], right["request"]
    how = rng.choice(say["how"])
    prompt = say["other_words"].format(request=said, thing=thing.fits[0], detail=here, how=how)
    names = {x for x in absent.words_of(thing.fits[0], left.lang) if asks.named(said, {x}, left.lang)} - absent.words_of(here, left.lang)

    def check(new: str) -> str:
        if not any(places(ways, new, left.lang) for ways in f.detail.here):
            raise Bad(f"{new!r}: " + say["keeps_it"].format(words=here))
        if not names - {x for x in names if asks.named(new, {x}, left.lang)}:
            raise Bad(f"{new!r}: " + say["same_words"])
        if re.search("[?？]", new) or re.search(REASON[left.lang], new, re.I) or asks.size(new, left.lang) > asks.size(said, left.lang) + 6:
            raise Bad(f"{new!r}: " + asks.SAY[left.lang]["odd"])
        return new

    some = asks.wordings(left, writer, rng, say["write_other_words"], prompt, tries, check)
    why = []
    for new in rng.sample(some, len(some)):
        try:
            return right | {"id": right["id"].replace("-right", "-other"), "request": new, "how": how, "changes": agreed(left, f, new, right, reader)}
        except Bad as problem:
            why.append(str(problem))
    raise Bad("; ".join(why[:2]))


def three(left: World, w: World, f: Found, name: str, seed: int, writer: Model, reader: Model) -> list[Row]:
    """All tasks about one detail. Only the reasons if one of the three cannot be written."""
    rng, tries, picker = random.Random(f"{name} {f.second}"), [], Picker(left, f"{seed} {name}")
    start = first_screen(w, picker, f, rng)
    row = {"id": name, "contents": left.name, "lang": w.lang, "sort": f.sort, "detail": f.detail.what, "start": start}
    dropped = lambda: [row | {"tries": tries, "change": f.second}]
    if (found := tried(lambda _: written(left, w, f, name, start, writer, reader, rng, tries), tries, 3)) is None:
        return dropped()
    there, right, thing = found
    said = there["request"]
    if (where := looks(w, f, said, rng)) is None:
        tries.append(f"{said!r}: " + SAY[w.lang]["nothing_to_type"])
        return dropped()
    if (missing := tried(partial(sentence, left, thing, said, where, writer, reader, rng), tries)) is None:
        return dropped()
    meant = 0 if rng.random() < absent.TAKES_ANOTHER else None
    if (line := tried(partial(answer, left, thing, meant, said, missing, writer, reader, rng), tries)) is None:
        return dropped()
    ends = at_the_end(left, line["changes"], f"{said} {missing} {line['text']}", writer, reader, rng, tries)
    out = [there | {"looks": {"places": where, "target": [*f.target]} | first_is_wrong(w, there["changes"][0], where)} | at_the_end(w, there["changes"], said, writer, reader, rng, tries), right | at_the_end(left, right["changes"], right["request"], writer, reader, rng, tries)]
    if f.sort == "mail":
        out += further_away(w, out[0])
    if rng.random() < SAME and (other := tried(lambda now: in_other_words(left, f, right, thing, f.detail.here[0][0], writer, reader, rng, now), tries)):
        out.append(other | at_the_end(left, other["changes"], other["request"], writer, reader, rng, tries))
    row |= {"apps": there["apps"], "kinds": there["kinds"], "changes": [], "goal": {}, "request": said, "lines": [line], "looks": {"places": where, "target": [*f.target]}, "tries": tries, **ends,
            "asks": {"what": ABSENT, "names": "", "apart": [*thing.apart], "places": [0], "others": [], "broken off": False, "question": missing}}
    return [row, *(x | {"twin": name, "sort": f.sort, "detail": f.detail.what} for x in out)]


def pick(folders: list[Path], count: int, seed: int, shares: dict[str, float]) -> list[tuple[Path, Found]]:
    """So many details out of all contents, of every kind its share, or all of them if there are fewer."""
    rng, held, pool = random.Random(f"details {seed}"), Picker(World(folders[0]), seed).held, defaultdict(lambda: defaultdict(list))
    for folder in folders:
        w = World(folder)
        for f in everything(w, random.Random(f"{w.name} {seed} details"), [*held]):
            what = "version" if f.sort == "file" else f.detail.what
            pool[what][w.lang, f.change["op"]].append((folder, f))
    used, out = Counter[Any](), []
    for what, share in shares.items():
        some = {k: rng.sample(each, len(each)) for k, each in sorted(pool[what].items())}
        for _ in range(min(round(count * share / sum(shares.values())), sum(map(len, some.values())))):
            # What has been used the least comes next: the language, then the operation, then the thing, then the contents.
            lang, op = min((k for k in some if some[k]), key=lambda k: (used[what, k[0]], used[what, *k]))
            folder, f = best = min(some[lang, op], key=lambda x: (used[x[0], x[1].name.split("-")[0]], used[x[0]]))
            some[lang, op].remove(best)
            out.append(best)
            used.update([(what, lang), (what, lang, op), (folder, f.name.split("-")[0]), folder])
    return out


def make(worlds: Path, out: Path, count: int, writer: Model, reader: Model, at_once: int, seed: int, shares: dict[str, float]) -> None:
    exam, done = asks.left_out(worlds), Counter()
    folders = [p.parent for p in sorted(worlds.glob("*/world.json")) if p.parent.name not in exam and "namesakes" not in part(p.parent, "world")]
    picked = pick(folders, count, seed, SHARES | shares)

    def one(n: int) -> list[Row]:
        folder, f = picked[n]
        w = asks.contents(altered(folder, f"and-{f.name}", lambda parts: (f.edit(parts), parts["world"].update(also=f.name))[-1]))
        return three(asks.contents(folder), w, f, f"detail-{folder.name}-{seed}-{n:04d}", seed, writer, reader)

    with ThreadPoolExecutor(at_once) as pool, out.open("w", encoding="utf-8") as f, out.with_suffix(".dropped.jsonl").open("w", encoding="utf-8") as g:
        turn = {folder: n for n, folder in enumerate(random.Random(seed).sample(folders, len(folders)))}
        for ended in as_completed([pool.submit(one, n) for n in sorted(range(len(picked)), key=lambda n: turn[picked[n][0]])]):
            for row in ended.result():
                (f if "request" in row else g).write(json.dumps(row | {"use": "training", "sources": asks.sources(row)}, ensure_ascii=False) + "\n")
                done[row["detail"], "dropped" if "request" not in row else "asks" if "asks" in row else row["id"].rsplit("-", 1)[-1]] += 1
            f.flush()
            g.flush()
    for (what, how), n in sorted(done.items()):
        print(f"{what}, {how}: {n}")
