"""Numbers, days and times in the words people say."""

import re
from datetime import datetime

DAYS = {"en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"), "zh": ("周一", "周二", "周三", "周四", "周五", "周六", "周日")}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
SMALL = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth", "twenty": "twentieth", "thirty": "thirtieth"}
DIGITS = "零一二三四五六七八九"


def number(n: int, lang: str) -> str:
    if lang == "en":
        for size, name in ((1000, "thousand"), (100, "hundred")):
            if n >= size:
                return f"{number(n // size, lang)} {name}" + (f" {number(n % size, lang)}" if n % size else "")
        return SMALL[n] if n < 20 else TENS[n // 10] + (f"-{SMALL[n % 10]}" if n % 10 else "")
    if n >= 10000:
        return number(n // 10000, lang) + "万" + (("零" if n % 10000 < 1000 else "") + number(n % 10000, lang) if n % 10000 else "")
    out, zero = "", False
    for size, name in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        d = n // size % 10
        if d:
            out, zero = out + ("零" if zero else "") + DIGITS[d] + name, False
        else:
            zero = bool(out)
    return re.sub("^一十", "十", out).replace("二千", "两千") or "零"


def date(iso: str, lang: str) -> str:
    d = datetime.fromisoformat(iso)
    if lang == "zh":
        return f"{number(d.month, lang)}月{number(d.day, lang)}号{DAYS[lang][d.weekday()]}"
    *tens, last = number(d.day, lang).split("-")
    return f"{DAYS[lang][d.weekday()]}, {MONTHS[d.month - 1]} " + "-".join([*tens, ORDINAL.get(last, last + "th")])


def time(hhmm: str, lang: str) -> str:
    h, m = map(int, hhmm.split(":"))
    h12 = (h + 11) % 12 + 1
    if lang == "en":
        return SMALL[h12] + (f" {number(m, lang)}" if m else "") + (" AM" if h < 12 else " PM")
    return ("上午" if h < 12 else "下午" if h < 18 else "晚上") + ("两" if h12 == 2 else number(h12, lang)) + "点" + ("半" if m == 30 else f"{number(m, lang)}分" if m else "")


def says_date(words: str, iso: str, lang: str) -> bool:
    """Whether this day of the month is named, in words."""
    if lang == "zh":
        return bool(re.search(f"(?<![一二三四五六七八九十]){date(iso, lang)[:-2]}", words.replace("日", "号")))
    month, day = date(iso, lang).casefold().replace("-", " ").split(", ")[1].split(" ", 1)
    return bool(re.search(rf"\b({month} (the )?{day}|{day}( of)? {month})\b", words.casefold().replace("-", " ")))


def span(start: str, end: str, lang: str) -> str:
    a, b = time(start, lang), time(end, lang)
    if lang == "en":
        return f"from {a[:-3] if a[-2:] == b[-2:] else a} to {b}"
    return f"{a}到{b[2:] if a[:2] == b[:2] else b}"


def says(words: str, n: int, lang: str) -> bool:
    if lang == "zh":
        return bool(re.search(rf"(?<![零一二三四五六七八九十百千万]){number(n, lang).replace('两', '二')}(?![零一二三四五六七八九十百千万])", words.replace("两", "二")))
    flat = lambda t: " " + " ".join(re.sub(r"[^a-z]+", " ", t.casefold().replace(" a hundred", " one hundred").replace(" a thousand", " one thousand")).replace(" and ", " ").split()) + " "
    return flat(number(n, lang)) in flat(" " + words)


def numbers(words: str, lang: str) -> set[str]:
    """The numbers that are said, without the ones that are often no number, such as one."""
    if lang == "zh":
        words = re.sub(r"(周|星期|礼拜)[一二三四五六]|百分之", " ", re.sub(r"\d+", lambda m: f" {number(int(m[0]), lang)} {''.join(DIGITS[int(d)] for d in m[0])} ", words))
        return {re.sub("^百", "一百", n) for n in re.findall("[零一二三四五六七八九十百千万]+", words.replace("两", "二"))} - {"一", "二"}
    words = re.sub(r"\d+", lambda m: f" . {number(int(m[0]), lang)} . {' '.join(SMALL[int(d)] for d in m[0])} . {' '.join(number(int(p), lang) for p in re.findall('..?', m[0]))} . ", words.casefold())
    words = re.sub(r"\ba (?=hundred|thousand)", "one ", re.sub(r"(hundred|thousand) and ", r"\1 ", words.replace("-", " ")))
    one = "|".join([*SMALL, *TENS[2:], "hundred", "thousand"])
    return {n for n in re.findall(rf"\b(?:{one})(?: (?:{one}))*\b", re.sub(" +", " ", words))} - {"one"}
