"""Numbers, days and times in the words people say."""

import re
from datetime import datetime

DAYS = {"en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"), "zh": ("周一", "周二", "周三", "周四", "周五", "周六", "周日")}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
SMALL = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth", "twenty": "twentieth", "thirty": "thirtieth"}
DIGITS = "零一二三四五六七八九"
# What tells that something stands in a table.
A_TABLE = {"en": r"\b((spread|work)? ?sheets?|work ?books?|tables?|columns?|rows?|cells?|tabs?|excel|formulas?)\b", "zh": "(?<![代手电])表(?![示现达面])|单元格|格子|[这那每一几空个]格|(?<!系)列|栏|(?<![银进旅执运举飞航])行(?![程李业动])|标签|工作簿|公式"}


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


def days(words: str, lang: str) -> set[tuple[int, int]]:
    """The days that are said, each as month and day."""
    count = lambda n: next((d for d in range(1, 32) if n in (str(d), number(d, lang))), 0)
    if lang == "zh":
        return {(count(m), count(d)) for m, d in re.findall(r"([一二三四五六七八九十]+|\d+)月([一二三四五六七八九十]+|\d+)[日号]", words)}
    nth = {" ".join([*(some := number(d, lang).split("-"))[:-1], ORDINAL.get(some[-1], some[-1] + "th")]): d for d in range(1, 32)}
    a_month, a_day = "|".join(MONTHS), "|".join(sorted(nth, key=len, reverse=True))
    words = re.sub(r"[-\s]+", " ", words)
    found = [*re.findall(rf"\b({a_month}),? (?:the )?({a_day})\b", words, re.IGNORECASE), *((m, d) for d, m in re.findall(rf"\b({a_day}) (?:day )?of ({a_month})\b", words, re.IGNORECASE))]
    return {(MONTHS.index(m.capitalize()) + 1, nth[d.casefold()]) for m, d in found}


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


def signs(value: str, lang: str) -> str:
    """How people read out 0042, 3/8, 1.10 and March 2026, so that nothing gets lost."""
    point, slash, gap = ("point", " slash ", " ") if lang == "en" else ("点", "斜杠", "")
    if parts := re.fullmatch(r"(\d+)/(\d+)", value):
        return slash.join(number(int(n), lang) for n in parts.groups())
    if re.fullmatch(r"\d+(\.\d+)?", value):
        return gap.join(point if c == "." else SMALL[int(c)] if lang == "en" else DIGITS[int(c)] for c in value)
    return re.sub(r"\b20(\d\d)\b", lambda y: f"twenty {number(int(y[1]), lang)}", value)


def aloud(digits: str, before: str, after: str, lang: str) -> str:
    """A number of a sentence as people say it there. What is no plain number, such as 10:30, stays as it is."""
    whole, _, part = digits.replace(",", "").partition(".")
    if not re.fullmatch(r"(0|[1-9]\d{0,5}|[1-9]\d{0,2}(,\d{3})+)(\.\d+)?", digits) or before.endswith(("-", "–", "−")) or int(whole) >= 10**6:
        return digits
    n, is_year = int(whole), not part and len(digits) == 4 and 1900 <= int(whole) < 2100
    if lang == "zh":
        if is_year and re.match(r"\s*(年|$)", after):
            return "".join(DIGITS[int(c)] for c in whole)
        two = n == 2 and not part and not re.search(r"[第题片页表]\s*$", before) and re.match(r"\s*[个张行列段条页处格份项种次倍天周年位块本组点厘毫公英万千亿]", after)
        return ("两" if two else number(n, lang)) + (f"点{''.join(DIGITS[int(c)] for c in part)}" if part else "")
    if is_year and not 2000 <= n < 2010:
        return f"{number(n // 100, lang)} {number(n % 100, lang) if n % 100 > 9 else f'oh {SMALL[n % 100]}' if n % 100 else 'hundred'}"
    return number(n, lang) + (f" point {' '.join(SMALL[int(c)] for c in part)}" if part else "")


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
