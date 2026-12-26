"""How numbers, file names, shortcuts, units and strings of letters are said, when a request writes them the usual way.

    read_out("20%", "en")  twenty percent        read_out("20%", "zh")      百分之二十
    read_out("a1.py", "en")  a one dot py        read_out("Ctrl+C", "zh")   Ctrl C
    read_out("AH13", "en")   A H thirteen        read_out("AH13", "zh")     A H 十三
    respelled("xlsx")        X L S X             respelled("pycharm")       Pie Charm

Mandarin says a number in English if an English word follows it at once, as in "The Impact of 5G Technology".
"""

import re

LATIN = "A-Za-zÀ-ÖØ-öø-ÿ"
MONTHS = "January February March April May June July August September October November December".split()
_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
_HAN = "零一二三四五六七八九"

_UNITS = {
    "pt": ("point", "磅"), "px": ("pixels", "像素"), "mm": ("millimeters", "毫米"), "cm": ("centimeters", "厘米"), "km": ("kilometers", "公里"), "kg": ("kilograms", "公斤"),
    "ms": ("milliseconds", "毫秒"), "s": ("seconds", "秒"), "sec": ("seconds", "秒"), "min": ("minutes", "分钟"), "mins": ("minutes", "分钟"), "h": ("hours", "小时"),
    "hz": ("hertz", "赫兹"), "khz": ("kilohertz", "千赫"), "x": ("x", "倍"), "°": ("degrees", "度"), "°c": ("degrees Celsius", "摄氏度"), "°f": ("degrees Fahrenheit", "华氏度"),
}
_MONEY = {"$": ("dollars", "美元"), "€": ("euros", "欧元"), "£": ("pounds", "英镑"), "¥": ("yuan", "元")}
_SYMBOLS = {".": ("dot", "点"), "/": ("slash", "斜杠"), "\\": ("backslash", "反斜杠"), "_": ("underscore", "下划线"), "-": ("dash", "杠"), "+": ("plus", "加"), "&": ("and", "and"), "=": ("equals", "等于"), "#": ("hash", "井号"), "~": ("tilde", "波浪号")}
_MISREAD = {"docx": "doc X", "gimp": "GIMP", "libreoffice": "LibreOffice", "macos": "Mac O S", "pycharm": "Pie Charm", "vscode": "VS Code", "winrar": "Win Rar"}
_LETTER_A = "Eigh"  # English voices read "A seven" as "a seven"
_KEYBOARD = "qwertyuiop asdfghjkl zxcvbnm"
_WORDS = {"ctrl", "hmm", "iii", "nth", "shh"}
_KEYS = set("ctrl control cmd command alt option opt shift win windows fn super meta esc enter tab space".split())
_COUNTED = "个张份条行列页次位名人倍天年周分秒小种块段句字件本杯家间台部辆套层只把颗项门封步轮晚遍"
_CELL = r"[A-Z]{1,3}\d{1,5}"
_RATIO = re.compile(r"\bratio|aspect|widescreen|比例|宽高比|纵横比|横纵比|长宽比|宽屏", re.I)
_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_COUNTED_ROW = re.compile(r"(?:[\d一二两三四五六七八九十百千几每整首末尾次隔逐跨换断折空新某该哪各单月段全]|(?<!不)多|标题|[表开]头|数据|[合总小]计|汇总|空白|当前|选中|表格|[署签]名|命令|任务|所[在有]|整块|起始|多少|[这那]些)\s?$")
_THIS_ROW = re.compile(r"[这那的]\s?$")
_OKAY = re.compile(r"(?:^|[，。！？、；：,.!?;:]|嗯|啊|呃|哦|好)\s?[这那]\s?$"), re.compile(r"\s*(?:$|[，。！？、；,.!?;]|[吧吗啊呀啦了就我你咱])")
_ROW_WORD = re.compile(r"\s?(?:[高号距首尾头]|数(?![学据])|标题|列|间距|与行)")
_NAMED_ROW = re.compile(r"[^\s，。！？、；：,.!?;:]\s?$"), re.compile(r"\s?(?:[里上并]|对应|开头|交叉|，?在\s?[A-Z]|的?[^，。！？、,.!?]{0,8}[列格])")
_AFTER_NAME = re.compile(r"[^\s，。！？、；：,.!?;:]\s$"), re.compile(r"[^，。！？、,.!?啊呀了]")
_IN_COLUMN = re.compile(r"(?:的(?:[\s，,]|那个|这个|就是|嗯|呃)*|\s?)[A-Z]\s?列")
_NO_ROW = re.compile(r"\s?(?:[程为动李人驶政星走事业情家使踪善装道吗吧]|得通|不行|不\s?(?:$|[，。！？,.!?]))")
_SAME_SOUND = {"重命名": "虫", "调出": "掉"}
_OTHER_WORD = re.compile(r"[执运进不可自银旅流举发步先平另通例施骑飞并出同爬送推履绝暂盛风品言试放就还也都才能准强]\s?$")


def read_out(token: str, lang: str, before: str = "", after: str = "") -> str:
    """The words for a token with digits or symbols. `before` and `after` are the text around it."""
    if lang == "zh" and not re.match(rf"\s?(?:{'|'.join(map(re.escape, _UNITS))})(?![A-Za-z])", after, re.I) and re.match(r"\s?[A-Za-z]", after):
        lang = "en"
    said = (_whole(token, lang, before, after) or _pieces(token, lang)).split()
    return " ".join(said)


def unit(word: str, lang: str, before: str) -> str:
    """The words for a unit that stands after a number and a space, or nothing for any other word."""
    return _UNITS[word.lower()][lang == "zh"] if len(word) > 1 and word.lower() in _UNITS and re.search(r"\d ?$", before) else ""


def is_row(before: str, after: str) -> bool:
    """Is 行 a row between these texts (háng)? Voices often say it as in "all right" (xíng), above all in 那行, "that row"."""
    if _NO_ROW.match(after) or _OKAY[0].search(before) and _OKAY[1].match(after):
        return False
    if _COUNTED_ROW.search(before) or _THIS_ROW.search(before):
        return True
    if before.strip() and _IN_COLUMN.match(after) and not re.search(r"[执运进]\s?$", before):
        return True
    named = any(a.search(before) and b.match(after) for a, b in (_NAMED_ROW, _AFTER_NAME))
    return not _OTHER_WORD.search(before) and (named or _ROW_WORD.match(after) is not None)


def same_sound(char: str, before: str, after: str) -> str:
    """A character that is only said the way `char` is meant here, where voices often say it the other way: 行 as a row, 重命名, 调出. Nothing for all others."""
    if char == "行":
        return "航" if is_row(before, after) else ""
    return next((other for word, other in _SAME_SOUND.items() if (char + after).startswith(word)), "")


def respelled(word: str, shortest: int = 3) -> str:
    """The way to write a name or a string of letters so that voices read it right, or nothing for a word they read as it is."""
    low = word.lower()
    if low in _MISREAD:
        return _MISREAD[low]
    one_by_one = not re.search("[aeiouyà-ÿ]", low) or len(set(low)) == 1 or low in _KEYBOARD
    return " ".join(word.upper()) if len(word) >= shortest and (word.islower() or word.isupper()) and one_by_one and low not in _WORDS else ""


def _whole(token: str, lang: str, before: str, after: str) -> str | None:
    zh = lang == "zh"
    if (m := re.fullmatch(r"(\d{1,2}):(\d{1,2})", token)) and (len(m[2]) == 1 or _RATIO.search(before[-40:] + " " + after[:40])):
        return f"{number(m[1], lang)} {'比' if zh else 'by'} {number(m[2], lang)}"
    if m := re.fullmatch(r"(\d{1,2}):([0-5]\d)(?:([ap])\.?m\.?)?", token, re.I):
        return _time(int(m[1]), int(m[2]), m[3], zh, after)
    if m := re.fullmatch(r"(\d{1,2})([ap])\.?m\.?", token, re.I):
        return ("上午" if m[2] in "aA" else "下午") + _count(int(m[1]), "点") + "点" if zh else f"{cardinal(int(m[1]))} {m[2].upper()}M"
    if m := re.fullmatch(r"(\d{4})([-/.])(\d{1,2})\2(\d{1,2})", token):
        return _date(int(m[1]), int(m[3]), int(m[4]), zh)
    if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", token):
        month, day = (int(m[1]), int(m[2])) if int(m[1]) <= 12 else (int(m[2]), int(m[1]))
        return _date(int(m[3]), month, day, zh)
    if m := re.fullmatch(rf"([$€£¥])({_NUMBER})", token):
        amount = m[2].removesuffix(".00")
        whole, _, cents = amount.partition(".")
        if zh or len(cents) != 2:
            return f"{number(amount, lang)} {_MONEY[m[1]][zh]}"
        return f"{number(whole, lang)} {_MONEY[m[1]][0]} {number(cents.lstrip('0') or '0', lang)}"
    if m := re.fullmatch(rf"([-−+]?)({_NUMBER})%", token):
        return f"{_sign(m[1], zh)}百分之{number(m[2], lang)}" if zh else f"{_sign(m[1], zh)} {number(m[2], lang)} percent"
    if m := re.fullmatch(r"(\d+)(st|nd|rd|th)", token, re.I):
        return "第" + number(m[1], lang) if zh else ordinal(int(m[1]))
    if m := re.fullmatch(rf"([-−+]?)({_NUMBER})({'|'.join(map(re.escape, _UNITS))})", token, re.I):
        return f"{_sign(m[1], zh)} {number(m[2], lang, m[3].lower() in ('min', 'h', 'x'))} {_UNITS[m[3].lower()][zh]}"
    if m := re.fullmatch(rf"({_NUMBER})[x×*]({_NUMBER})", token, re.I):
        return f"{number(m[1], lang)} {'乘' if zh else 'by'} {number(m[2], lang)}"
    if (m := re.fullmatch(r"([1-9])/([2-9])", token)) and m[1] < m[2]:
        if zh:
            return f"{mandarin(int(m[2]))}分之{mandarin(int(m[1]))}"
        part = {"2": "half", "4": "quarter"}.get(m[2]) or ordinal(int(m[2]))
        return f"{cardinal(int(m[1]))} {part}{'s' * (m[1] != '1')}"
    if m := re.fullmatch(rf"({_NUMBER})[-–~]({_NUMBER})(%?)", token):
        if zh:
            return f"{'百分之' * bool(m[3])}{number(m[1], lang)}到{'百分之' * bool(m[3])}{number(m[2], lang)}"
        return f"{number(m[1], lang)} to {number(m[2], lang)}{' percent' * bool(m[3])}"
    if m := re.fullmatch(rf"({_CELL})[:-]({_CELL})", token):
        return f"{_pieces(m[1], lang)} {'到' if zh else 'to'} {_pieces(m[2], lang)}"
    if m := re.fullmatch(rf"([-−+]?)({_NUMBER})", token):
        return f"{_sign(m[1], zh)} {_plain(m[2], lang, before, after)}"
    return None


def _plain(written: str, lang: str, before: str, after: str) -> str:
    if not written.isdigit():
        return number(written, lang)
    if lang == "en":
        if any(before.rstrip().endswith(m) for m in MONTHS) and 0 < int(written) < 32:
            return ordinal(int(written))
        return year(int(written)) if re.fullmatch(r"(?:1[1-9]|20)\d\d", written) and written[1:3] != "00" else number(written, lang)
    after = after.lstrip()
    named = re.search(r"[A-Za-z]\s?$", before)
    if after.startswith("年") and len(written) == 4 or re.match(r"邮箱|邮件|网", after) or named and (len(written) == 4 or len(written) == 3 and written[2] != "0"):
        return "".join(_HAN[int(d)] for d in written)
    if after[:1] in tuple("月号日") and written == "2" and not after.startswith("月份的"):
        return "二"
    counted = after[:1] in tuple(_COUNTED + "点") and not before.rstrip().endswith(("第", "到", "至", "点"))
    return _count(int(written), after) if counted else number(written, lang)


def _count(n: int, after: str) -> str:
    return "两" if n == 2 else mandarin(n)


def number(written: str, lang: str, counted: bool = False) -> str:
    """A number without its unit. Long ones without separators are read digit by digit."""
    digit = (lambda d: _HAN[int(d)]) if lang == "zh" else (lambda d: _ONES[int(d)])
    plain = written.replace(",", "")
    whole, _, part = plain.partition(".")
    if part:
        return "".join([number(whole, lang), "点", *map(digit, part)]) if lang == "zh" else " ".join([number(whole, lang), "point", *map(digit, part)])
    if len(whole) > 1 and whole[0] == "0" or len(whole) > 4 and plain == written and not whole.endswith("00") or len(whole) > 12:
        return ("" if lang == "zh" else " ").join(map(digit, whole))
    if lang == "zh":
        return "两" if counted and whole == "2" else mandarin(int(whole))
    return cardinal(int(whole))


def cardinal(n: int) -> str:
    for size, name in ((10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            return f"{cardinal(n // size)} {name}" + (f" {cardinal(n % size)}" if n % size else "")
    if n < 20:
        return _ONES[n]
    return _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")


def ordinal(n: int) -> str:
    said = cardinal(n)
    head, last = said[: -len(re.split(r"[ -]", said)[-1])], re.split(r"[ -]", said)[-1]
    return head + (_ORDINAL.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th"))


def year(n: int) -> str:
    first, last = divmod(n, 100)
    return f"{cardinal(first)} " + ("hundred" if last == 0 else f"oh {_ONES[last]}" if last < 10 else cardinal(last))


def mandarin(n: int) -> str:
    if n < 10:
        return _HAN[n]
    for size, name in ((10**8, "亿"), (10**4, "万")):
        if n >= size:
            rest = n % size
            return mandarin(n // size).replace("二", "两", n // size == 2) + name + (("零" if rest < size // 10 else "") + mandarin(rest).replace("十", "一十", 10 <= rest < 20) if rest else "")
    out, zero = "", False
    for size, name in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        d, n = divmod(n, size)
        if d:
            out += "零" * zero + ("两" if d == 2 and size == 1000 else _HAN[d]) + name
        zero = bool(out) and not d
    return out.removeprefix("一") if out.startswith("一十") else out


def _sign(sign: str, zh: bool) -> str:
    return "" if not sign else ("加" if zh else "plus") if sign == "+" else "负" if zh else "minus"


def _time(hour: int, minute: int, half: str | None, zh: bool, after: str) -> str:
    if zh:
        said = _count(hour, "点") + "点" + ("" if not minute else ("零" if minute < 10 else "") + mandarin(minute) + "分")
        return ("上午" if half in ("a", "A") else "下午" if half else "") + said
    named = bool(half) or re.match(r"\s?[ap]\.?m\b", after, re.I)
    said = "" if not minute and named else ("o'clock" if hour <= 12 else "hundred") if not minute else f"oh {_ONES[minute]}" if minute < 10 else cardinal(minute)
    return f"{cardinal(hour)} {said}" + (f" {half.upper()}M" if half else "")


def _date(y: int, month: int, day: int, zh: bool) -> str:
    if not (0 < month <= 12 and 0 < day <= 31):
        raise ValueError(f"no such date: {y}-{month}-{day}")
    if zh:
        return "".join(_HAN[int(d)] for d in str(y)) + f"年{mandarin(month)}月{mandarin(day)}号"
    return f"{MONTHS[month - 1]} {ordinal(day)} {year(y)}"


def _pieces(token: str, lang: str) -> str:
    zh, out = lang == "zh", []
    if row := re.search(r"([^\w\s]|_)\1\1", token):
        raise ValueError(f"write out {row[0]!r} in {token!r} the way it is said")
    if token[-2:] == "C#":
        return " ".join(filter(None, [token[:-2] and _pieces(token[:-2], lang), "C sharp"]))
    parts = re.findall(rf"[{LATIN}]+(?:'[a-z]+)?|\d+(?:\.\d+)?(?!\d)|.", token)
    keys = "+" in parts and parts[0].lower() in _KEYS
    column = re.fullmatch(r"([A-Z]{1,2})\d+", token)
    for k, part in enumerate(parts):
        last, following = parts[k - 1] if k else "", parts[k + 1] if k + 1 < len(parts) else ""
        if part[0].isdigit():
            digits = zh and re.fullmatch(r"\d{4}", part)
            out.append("".join(_HAN[int(d)] for d in part) if digits else year(int(part)) if re.fullmatch(r"[1-9]\d[1-9]\d", part) and not zh else number(part, lang))
        elif re.match(f"[{LATIN}]", part):
            out.append((_LETTER_A if part == "A" and not zh else " ".join(part)) if column else respelled(part, 2 if part.islower() else 3) or part)
        elif part == "+" and keys and following:
            continue
        elif part == "-" and last[-1:].isalnum() and following.isalnum() and not (last[-1].isdigit() and following[0].isdigit()):
            continue
        elif part == "#" and following[:1].isdigit():
            out.append("井号" if zh else "number")
        elif part == "%":
            out.append("百分号" if zh else "percent")
        elif part in _SYMBOLS and (last or following or part in "&+=/"):
            out.append(_SYMBOLS[part][zh])
        elif part not in ",':":
            raise ValueError(f"write out {part!r} in {token!r} the way it is said")
    return " ".join(out)
