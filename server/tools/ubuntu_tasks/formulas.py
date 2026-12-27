"""Formulas that can be asked for in a spreadsheet. Whether one is right is decided by what it gives, not by how it is written (office.results).

A value is {"formula", "words", "typed"}: the formula for the first cell, what it gives in the words of a note, and the texts in it that
somebody has to say. A new column also has a "heading".
"""

import random
import re
from datetime import date
from itertools import pairwise
from statistics import median
from typing import Any

from .functions import NO_MONEY, ONLY_NAMES, UNIT, Function, Place, Row, chinese, counts, heard, in_time, letter, month, numeric, sayable, typed_formula, year

OVER = {"SUM": "the sum", "AVERAGE": "the average", "MAX": "the largest number", "MIN": "the smallest number", "MEDIAN": "the median"}
ACROSS = {"row sum": ("SUM", "the sum"), "row average": ("AVERAGE", "the average"), "row largest": ("MAX", "the largest")}
MIDDLE = {"en": ("Normal", "Moderate", "Average", "Standard", "Typical"), "zh": ("适中", "普通", "一般", "中等", "常规")}
# Written by Qwen3.6 (task_maker.model.WRITER), for columns whose contents say nothing about the table.
HEADINGS = {
    "en": {"RANK": ("Rank", "Position", "Place"), "ROUND": ("Round", "Whole"), "LEFT": ("Prefix", "Name Start", "Name Prefix"), "join": ("Full", "Text"), "MONTH": ("Month",), "YEAR": ("Year",),
           "difference": ("Difference", "Delta", "Gap"), "growth": ("Growth", "Increase", "Rise"), "running total": ("Cumulative", "Total"),
           "row sum": ("Total", "Sum", "Grand Total", "Total Amount", "Row Total"), "row average": ("Average", "Mean", "Row Mean", "Average Value"), "row largest": ("Highest", "Peak", "Top Value", "Maximum"),
           "plus percent": ("Increased", "Adjusted", "Final Price"), "minus percent": ("Reduced", "After Discount", "Net Price"), "days later": ("Due Date", "End Date", "Deadline", "Completion")},
    "zh": {"RANK": ("排名", "排位", "次序"), "ROUND": ("取整", "整数", "取整值"), "LEFT": ("前缀", "名字前两位", "名称缩写"), "join": ("合并", "组合", "拼接"), "MONTH": ("月份",), "YEAR": ("年份", "年度"),
           "difference": ("差额", "差值", "相差"), "growth": ("增长率", "增幅"), "running total": ("累计", "累计值"),
           "row sum": ("行合计", "数据总计"), "row average": ("行均值", "平均数值", "均值统计"), "row largest": ("行最大值", "最高数值"),
           "plus percent": ("增长后值", "调整后价"), "minus percent": ("折后价", "优惠后", "降价后"), "days later": ("到期日", "截止日期", "后续日期")},
}


# In files from elsewhere, where a column may hold anything, its name and the title of the table say what it makes sense to work out.
SHARES = re.compile(r"%|率|比|系数|指数|标准差|ph值|\b(rate|ratio|share|pct|percent\w*|index|indices|sd|ph|coefficient)\b", re.IGNORECASE)
# What there is at one time. Nobody adds up the schools of ten years.
AT_ONE_TIME = re.compile(
    r"\b(prices?|tariff|population|members|employees|institutions|establishments|museums|libraries|schools|hospitals|loans?|assets?|deposits?|debts?|worth|shares)\b|单价|均价|价格|人口|人数|存栏|余额|存款|贷款|资产|负债|机构数|场(（[个套家]|数)",
    re.IGNORECASE,
)
MEASURES = re.compile(
    r"[/／]|-\d\)|\b(per|average|mean|median|min|max|minimum|maximum|levels?|scores?|\w*speed|temp\w*|humidity|rh|pressure|density|concentration|elevation|altitude|height|length|width|depth|distance|days|cover|capita|cumulative|normali[sz]ed|water quality|air quality|soil|discharge|streamflow)\b"
    r"|\bt(min|max)\b|平均|均值|单产|亩产|每|人均|温|湿|密度|浓度|含量|离子|水质|空气质量|土壤|气压|海拔|风速|风向|流量|盖度|病级|绩效|得分|评分|成绩|粒重|株高|高度|长度|深度|尺寸|粗|容重|孔隙|日数|趋势|季节|残差|距平|极[大小]|最[高低大小]",
    re.IGNORECASE,
)
WHOLE = re.compile(r"\b(total|overall|all|world|average|mean|min|max|minimum|maximum)\b|全国|合计|平均|总|最[高低大小]|极[大小]", re.IGNORECASE)
STUFF = re.compile(r"[钙镁钾钠氮磷硫氯铁锰铜锌硅碳硝铵氨硒]|有机质|叶绿素|\b(nitrogen|ammonium|nitrate|phosph\w+|potassium|sodium|calcium|magnesium|sul(f|ph)ate|chloride|carbon)\b", re.IGNORECASE)
TOTAL = re.compile(r"((grand |sub)?total|overall|all|world)|.{0,6}(合计|总计|小计|共计)|全国", re.IGNORECASE)
PROVINCE = re.compile("(北京|天津|河北|山西|内蒙古|辽宁|吉林|黑龙江|上海|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|广西|海南|重庆|四川|贵州|云南|西藏|陕西|甘肃|青海|宁夏|新疆)(省|市|.{0,4}自治区)?")
HOW_MANY = re.compile(r"\b(number|count|amount|total)s?\b|数量$", re.IGNORECASE)
# A column that says what each row measures, or in which unit.
MEASURED = re.compile(r"\b(measure|indicator|variable|metric|parameter)s?\b|指标|变量|参数", re.IGNORECASE)
UNITS = re.compile(r"(^|[\s/])(%|[kmcµμ]?[gml]|[kc]?m[²³23]?|ha|t|tons?|tonnes?|usd|eur|bn|million|billion)( \d{4})?$|^[百千万亿公平方立毫厘分]{0,3}(元|吨|克|斤|米|顷|亩|人|升|%)$", re.IGNORECASE)


def mixed(t: Row) -> bool:
    """Whether the numbers of one row measure something else than those of the next one, or already contain them, so that nobody compares them or adds them up."""
    words = {c: {v.strip() for v in filled(t, c) if isinstance(v, str)} for c in range(len(t["headings"]))}
    return any(len(some) > 1 and (MEASURED.search(str(t["headings"][c])) or any(map(TOTAL.fullmatch, some)) or 2 * sum(bool(UNITS.search(v)) for v in some) > len(some)) for c, some in words.items())


def sheet_of(file: Row, place: Place) -> Row:
    """In a file from elsewhere only some columns have a name that can be said, and only some have numbers that can be worked on."""
    t = next(t for t in file["tabs"] if t["name"] == place["at"][0]["sheet"])
    if "source" not in file:
        return t
    numbers = [numeric([row[c] for row in t["rows"]]) for c in range(len(t["headings"]))]
    # A column with the names of places can be headed “Number of schools”.
    said = [c for c, said in enumerate(heard(t["headings"])) if said and (numbers[c] or not HOW_MANY.search(str(t["headings"][c])))]
    return t | {"heard": [c for c in said if not numbers[c]] if mixed(t) else said, "about": f"{file.get('title_of_source', '')} {t['name']} {t['title']}"}


def speaks_of(t: Row, c: int, *what: re.Pattern[str]) -> bool:
    """Whether the name of a column or the title of its table has one of these words. Next to the headings 2021, 2022 and 2023, the first one can say what all of them are about."""
    head, first = t["headings"][c], t["headings"][0]
    return any(some.search(f"{head} {first if year(head) or month(head) else ''} {t['about']}") for some in what)


def adds_up(t: Row, some: list[int]) -> list[int]:
    return some if "heard" not in t else [c for c in some if not speaks_of(t, c, SHARES, AT_ONE_TIME, MEASURES)]


def stuff(name: str) -> set[str]:
    """What is dissolved or contained in something, according to the name of a column. Nobody subtracts the phosphorus from the potassium."""
    return {m[0].casefold() for m in STUFF.finditer(name)}


def alike(a: str, b: str) -> bool:
    """Whether two columns hold the same of two years, places or things, as “水稻产量” and “玉米产量” do."""
    a, b = UNIT.sub("", a), UNIT.sub("", b)
    if stuff(a) != stuff(b):
        return False
    if in_time([a, b]) or re.sub(r"\d+", "#", a) == re.sub(r"\d+", "#", b) or PROVINCE.fullmatch(a) and PROVINCE.fullmatch(b):
        return True
    if chinese(a):
        return len(a) == len(b) > 2 and a[-2:] == b[-2:]
    return len(a.split()) == len(b.split()) > 1 and a.split()[-1] == b.split()[-1] and len(a.split()[-1]) > 2


def columns(t: Row) -> list[int]:
    return [c for c in t.get("heard", range(len(t["headings"]))) if c]


def filled(t: Row, c: int) -> list[Any]:
    return [row[c] for row in t["rows"] if row[c] != ""]


def number_columns(t: Row, gaps: bool = True) -> list[int]:
    """Without years, dates such as 20270301, and numbers that only name something, which nobody adds up. What is worked out row by row needs columns without `gaps`."""
    return [c for c in columns(t) if numeric([row[c] for row in t["rows"]]) and (gaps or len(filled(t, c)) == len(t["rows"])) and counts(str(t["headings"][c]), filled(t, c))]


def alike_columns(t: Row) -> list[int]:
    """Three or more columns next to each other with numbers of about the same size, such as those of several months."""
    heads = [str(h) for h in t["headings"]]
    size = {c: sum(map(abs, filled(t, c))) / len(filled(t, c)) for c in number_columns(t) if "heard" not in t or not WHOLE.search(heads[c])}
    out: list[int] = []
    for c in sorted(size):
        if out and c == out[-1] + 1 and size[c] and 0.3 < size[out[-1]] / size[c] < 3 and ("heard" not in t or alike(heads[out[-1]], heads[c])):
            out.append(c)
        elif len(out) < 3:
            out = [c]
    return out if len(out) >= 3 else []


def word_columns(t: Row) -> list[int]:
    """Columns in which a few words come up again and again."""
    out = []
    for c in columns(t):
        words = filled(t, c)
        if all(isinstance(w, str) and w and ("heard" not in t or sayable(w)) for w in words) and 2 <= len({*words}) <= 6 and len(words) >= 2 * len({*words}):
            out.append(c)
    return out


def span(t: Row, c: int, fixed: str = "") -> str:
    return f"{letter(c)}{fixed}{t['top'] + 1}:{letter(c)}{fixed}{t['top'] + len(t['rows'])}"


def over(name: str) -> Any:
    """One number for a whole column, right under it or in a cell of its own."""
    def value(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
        t = sheet_of(file, place)
        some = [c for c in number_columns(t) if place.get("column", c) == c]
        if not (some := adds_up(t, some) if name == "SUM" else some):
            return None
        c = rng.choice(some)
        which = "this column" if "column" in place else f"the column “{t['headings'][c]}”"
        return {"formula": f"={name}({span(t, c)})", "words": f"{OVER[name]} of {which}", "typed": []}

    return value


def rows(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    if 0 not in t.get("heard", [0]):
        return None
    return {"formula": f"=COUNTA({span(t, 0)})", "words": f"how many entries there are under “{t['headings'][0]}”", "typed": []}


def limit(rng: random.Random, t: Row, c: int) -> int | None:
    """A round number with some of the numbers in this column above it and some below."""
    values = sorted(filled(t, c))
    middle = values[len(values) * rng.randint(30, 70) // 100]
    size = 10 ** max(0, len(str(int(abs(middle)))) - 2)
    out = int(middle // size * size)
    return out if values[0] < out < values[-1] else None


def second(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    if not (some := number_columns(t)):
        return None
    c, n = rng.choice(some), rng.choice((2, 2, 3))
    return {"formula": f"=LARGE({span(t, c)},{n})", "words": f"the {'second' if n == 2 else 'third'} largest number of the column “{t['headings'][c]}”", "typed": []}


def with_number(name: str) -> Any:
    """Only the rows with a number above a limit, and for some also with a certain word."""
    def value(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
        t = sheet_of(file, place)
        words, numbers = word_columns(t), number_columns(t)
        if not numbers or name != "COUNTIF" and not words or name == "SUMIFS" and len(numbers) < 2:
            return None
        c, *more = rng.sample(numbers, len(numbers))
        least, above = limit(rng, t, c), rng.random() < 0.6
        if least is None or name == "SUMIFS" and not (more := adds_up(t, more)):
            return None
        sign, said = (">", "more than") if above else ("<", "less than")
        if name == "COUNTIF":
            return {"formula": f'=COUNTIF({span(t, c)},"{sign}{least}")', "words": f"how many numbers in the column “{t['headings'][c]}” are {said} {least}", "typed": []}
        w = rng.choice(words)
        word = rng.choice(filled(t, w))
        rows_with = f"the rows with “{word}” under “{t['headings'][w]}” in which “{t['headings'][c]}” is {said} {least}"
        both = f'{span(t, w)},"{word}",{span(t, c)},"{sign}{least}"'
        if name == "COUNTIFS":
            return {"formula": f"=COUNTIFS({both})", "words": f"the number of {rows_with}", "typed": []}
        return {"formula": f"=SUMIFS({span(t, more[0])},{both})", "words": f"the sum of “{t['headings'][more[0]]}” in {rows_with}", "typed": []}

    return value


def with_word(name: str) -> Any:
    """Only the rows with a certain word in another column."""
    def value(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
        t = sheet_of(file, place)
        words, numbers = word_columns(t), number_columns(t)
        numbers = adds_up(t, numbers) if name == "SUMIF" else numbers
        if not words or not numbers and name not in ("COUNTIF", "part"):
            return None
        w = rng.choice(words)
        word = rng.choice(filled(t, w))
        rows_with = f"the rows with “{word}” under “{t['headings'][w]}”"
        if name == "COUNTIF":
            return {"formula": f'=COUNTIF({span(t, w)},"{word}")', "words": f"the number of {rows_with}", "typed": []}
        if name == "part":
            return {"formula": f'=COUNTIF({span(t, w)},"{word}")/COUNTA({span(t, w)})', "words": f"the number of {rows_with}, divided by the number of all rows with something in this column", "typed": []}
        c = rng.choice(numbers)
        what = {"SUMIF": "sum", "AVERAGEIF": "average"}[name]
        return {"formula": f'={name}({span(t, w)},"{word}",{span(t, c)})', "words": f"the {what} of “{t['headings'][c]}” in {rows_with}", "typed": []}

    return value


def gaps_in(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    some = [c for c in columns(t) if 0 < len(t["rows"]) - len(filled(t, c)) < len(t["rows"])]
    if not some:
        return None
    c = rng.choice(some)
    return {"formula": f"=COUNTBLANK({span(t, c)})", "words": f"in how many rows nothing stands under “{t['headings'][c]}” yet", "typed": []}


def third_smallest(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    if not (some := number_columns(t)):
        return None
    c, n = rng.choice(some), rng.choice((2, 2, 3))
    return {"formula": f"=SMALL({span(t, c)},{n})", "words": f"the {'second' if n == 2 else 'third'} smallest number of the column “{t['headings'][c]}”", "typed": []}


def whose(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """The name of the row with the largest or smallest number."""
    t = sheet_of(file, place)
    most, said = rng.choice((("MAX", "largest"), ("MIN", "smallest")))
    some = [c for c in number_columns(t) if filled(t, c).count(max(filled(t, c)) if most == "MAX" else min(filled(t, c))) == 1]
    if 0 not in t.get("heard", [0]) or not some or "heard" in t and (re.search(r"(?i)序号|行号|排名|名次|^(no\.?|rank)$", str(t["headings"][0])) or 2 * len({row[0] for row in t["rows"]}) < len(t["rows"])):
        return None
    c = rng.choice(some)
    return {"formula": f"=INDEX({span(t, 0)},MATCH({most}({span(t, c)}),{span(t, c)},0))", "words": f"what stands under “{t['headings'][0]}” in the row with the {said} number under “{t['headings'][c]}”", "typed": []}


def all_products(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    x = t.get("labels", {}).get("product")
    if not x or not {x["first"], x["second"]} <= {t["headings"][c] for c in number_columns(t)}:
        return None
    a, b = (span(t, t["headings"].index(x[k])) for k in ("first", "second"))
    return {"formula": f"=SUMPRODUCT({a},{b})", "words": f"the sum of “{x['first']}” times “{x['second']}” over all rows", "typed": []}


def looked_up(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    names = [str(row[0]) for row in t["rows"]]
    some = [row for row, name in zip(t["rows"], names) if names.count(name) == 1 and ("heard" not in t or sayable(name) and isinstance(row[0], str))]
    if not some or not columns(t):
        return None
    row, c = rng.choice(some), rng.choice(columns(t))
    if row[c] == "" or '"' in str(row[0]):
        return None
    end = letter(len(t["headings"]) - 1)
    area = f"A{t['top'] + 1}:{end}{t['top'] + len(t['rows'])}"
    return {"formula": f'=VLOOKUP("{row[0]}",{area},{c + 1},0)', "words": f"what stands in the column “{t['headings'][c]}” for “{row[0]}”, looked up in the table by this name", "typed": []}


def labels(file: Row, place: Place, kind: str) -> list[Row]:
    """What a model wrote for the columns of this sheet, without those in which something is missing."""
    t = sheet_of(file, place)
    some = [x | {"c": t["headings"].index(x["column"])} for x in t.get("labels", {}).get(kind, [])]
    return [x for x in some if len(filled(t, x["c"])) == len(t["rows"])]


def level(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """One of two words in every row, according to a number in it."""
    if not (some := labels(file, place, "numbers")):
        return None
    t, x = sheet_of(file, place), rng.choice(some)
    if (least := limit(rng, t, x["c"])) is None:
        return None
    cell = f"{letter(x['c'])}{t['top'] + 1}"
    return {"formula": f'=IF({cell}>{least},"{x["high"]}","{x["low"]}")', "heading": x["level"], "words": f"“{x['high']}” if the number under “{x['column']}” is more than {least}, and otherwise “{x['low']}”", "typed": [x["level"], x["high"], x["low"]]}


def three_levels(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """One of three words in every row, according to a number in it."""
    if not (some := labels(file, place, "numbers")):
        return None
    t, x = sheet_of(file, place), rng.choice(some)
    limits = sorted({v for _ in range(12) if (v := limit(rng, t, x["c"])) is not None})
    middle = rng.choice(MIDDLE[known["lang"]])
    if len(limits) < 2 or middle in (x["high"], x["low"]):
        return None
    low, high, cell = limits[0], limits[-1], f"{letter(x['c'])}{t['top'] + 1}"
    return {"formula": f'=IF({cell}>{high},"{x["high"]}",IF({cell}>{low},"{middle}","{x["low"]}"))', "heading": x["level"], "typed": [x["level"], x["high"], middle, x["low"]],
            "words": f"“{x['high']}” if the number under “{x['column']}” is more than {high}, “{middle}” if it is more than {low} but not more than {high}, and otherwise “{x['low']}”"}


def above_average(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    if not (some := labels(file, place, "numbers")):
        return None
    t, x = sheet_of(file, place), rng.choice(some)
    cell = f"{letter(x['c'])}{t['top'] + 1}"
    return {"formula": f'=IF({cell}>AVERAGE({span(t, x["c"], "$")}),"{x["high"]}","{x["low"]}")', "heading": x["level"], "words": f"“{x['high']}” if the number under “{x['column']}” is more than the average of this whole column, and otherwise “{x['low']}”", "typed": [x["level"], x["high"], x["low"]]}


def across(name: str) -> Any:
    """What the numbers of a row come to in several columns, such as those of the months."""
    def value(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
        t = sheet_of(file, place)
        if not (some := alike_columns(t)) or name == "row sum" and len(adds_up(t, some)) < len(some):
            return None
        a, b = (some[0], some[-1]) if rng.random() < 0.7 or len(some) < 4 else (some[0], some[2])
        function, said = ACROSS[name]
        return headed(rng, known, t, name, f"={function}({letter(a)}{t['top'] + 1}:{letter(b)}{t['top'] + 1})", f"{said} of the numbers in this row from “{t['headings'][a]}” to “{t['headings'][b]}”")

    return value


SOLD_FOR = re.compile(r"price|^(unit )?cost$|\bfees?\b|\bfares?\b|\brent\b|价|费(?!量)|金额|租金", re.IGNORECASE)


def with_percent(name: str) -> Any:
    """What something costs after a rise or a discount."""
    def value(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
        t = sheet_of(file, place)
        plain = {c: UNIT.sub("", str(t["headings"][c])) for c in number_columns(t, gaps=False)}
        if not (some := [c for c, name in plain.items() if SOLD_FOR.search(name) and not NO_MONEY.search(name)]):
            return None
        c, n = rng.choice(some), rng.choice((5, 8, 10, 12, 15, 20))
        by = f"1.{n:02d}".rstrip("0") if name == "plus percent" else f"0.{100 - n}".rstrip("0")
        return headed(rng, known, t, name, f"={letter(c)}{t['top'] + 1}*{by}", f"its “{t['headings'][c]}” {'plus' if name == 'plus percent' else 'minus'} {n} percent of it")

    return value


def date_columns(t: Row) -> list[int]:
    return [c for c in t.get("heard", range(len(t["headings"]))) if all(re.fullmatch(r"\d{4}-\d\d-\d\d", str(row[c])) for row in t["rows"])]


def steps(t: Row, c: int) -> list[int]:
    """How many days there are from each date to the next one."""
    return [(b - a).days for a, b in pairwise(date.fromisoformat(row[c]) for row in t["rows"])]


def goes_on(t: Row) -> bool:
    """Whether every row is about a later time than the one before it. Otherwise it says nothing how much there is down to a row."""
    def later(c: int) -> bool:
        labels = [row[c] for row in t["rows"]]
        years = [*map(year, labels)]
        # Where the same month comes again, the rows can be about another department.
        return in_time(labels) and len({*labels}) == len(labels) or all(years) and all(a < b for a, b in pairwise(years))

    return any(map(later, range(len(t["headings"])))) or any(min(steps(t, c), default=0) > 0 for c in date_columns(t))


def days_later(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    # The days of a table with one row for each of them are no days on which something is to be done.
    some = [c for c in date_columns(t) if "heard" not in t or len({*steps(t, c)}) > 1]
    if not some:
        return None
    c, n = rng.choice(some), rng.choice((7, 10, 14, 30, 60, 90))
    return headed(rng, known, t, "days later", f"={letter(c)}{t['top'] + 1}+{n}", f"the date {n} days after the one under “{t['headings'][c]}”")


def marked(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """One of two words in every row, according to a word in it."""
    if not (some := labels(file, place, "choices")):
        return None
    t, x = sheet_of(file, place), rng.choice(some)
    cell = f"{letter(x['c'])}{t['top'] + 1}"
    return {"formula": f'=IF({cell}="{x["value"]}","{x["yes"]}","{x["no"]}")', "heading": x["heading"], "words": f"“{x['yes']}” if “{x['value']}” stands under “{x['column']}”, and otherwise “{x['no']}”", "typed": [x["heading"], x["yes"], x["no"]]}


def both(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """One of two words in every row, according to a word and a number in it."""
    if not (some := labels(file, place, "choices")) or not (numbers := number_columns(t := sheet_of(file, place), gaps=False)):
        return None
    x, c = rng.choice(some), rng.choice(numbers)
    if (least := limit(rng, t, c)) is None:
        return None
    one = lambda i: f"{letter(i)}{t['top'] + 1}"
    return {"formula": f'=IF(AND({one(x["c"])}="{x["value"]}",{one(c)}>{least}),"{x["yes"]}","{x["no"]}")', "heading": x["heading"], "words": f"“{x['yes']}” if “{x['value']}” stands under “{x['column']}” and “{t['headings'][c]}” is more than {least} as well, and otherwise “{x['no']}”", "typed": [x["heading"], x["yes"], x["no"]]}


def of_one(name: str) -> Any:
    """What can be made of one or two cells of every row."""
    def value(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
        t = sheet_of(file, place)
        first = [0] if 0 in t.get("heard", [0]) and all(isinstance(row[0], str) and re.search(r"[^\W\d_]", re.sub(r"(?i)\b[ap]m\b", "", row[0])) for row in t["rows"]) else []
        spelled = "heard" not in t or not ONLY_NAMES.search(str(t["headings"][0])) and all(re.match(r"[^\W\d_]{3}|[\u4e00-\u9fff]{2}", str(row[0])) for row in t["rows"])
        some = {
            "RANK": number_columns(t, gaps=False), "ROUND": [c for c in number_columns(t, gaps=False) if sum(row[c] != int(row[c]) for row in t["rows"]) > len(t["rows"]) / 2 and ("heard" not in t or median(abs(row[c]) for row in t["rows"]) >= 10)], "LEFT": first if spelled else [], "join": first and word_columns(t),
            "MONTH": (dates := [c for c in columns(t) if all(re.fullmatch(r"\d{4}-\d\d-\d\d", str(row[c])) for row in t["rows"])]), "YEAR": dates,
        }[name]
        if not some:
            return None
        c, n = rng.choice(some), 3 if known["lang"] == "en" else 2
        cell, head, heading = f"{letter(c)}{t['top'] + 1}", t["headings"][c], rng.choice(HEADINGS[known["lang"]][name])
        if heading in t["headings"]:
            return None
        formula, words = {
            "RANK": (f"=RANK({cell},{span(t, c, '$')})", f"the rank of its “{head}” among all numbers of this column, where the largest one is number 1"),
            "ROUND": (f"=ROUND({cell},0)", f"its “{head}” rounded to a whole number"),
            "LEFT": (f"=LEFT({cell},{n})", f"the first {n} {'letters' if known['lang'] == 'en' else 'characters'} of what stands under “{head}”"),
            "join": (f'=A{t["top"] + 1}&" "&{cell}', f"what stands under “{t['headings'][0]}” and then what stands under “{head}”, with a space between them"),
            "MONTH": (f"=MONTH({cell})", f"the month of the date under “{head}”, as a number"), "YEAR": (f"=YEAR({cell})", f"the year of the date under “{head}”"),
        }[name]
        return {"formula": formula, "heading": heading, "words": words, "typed": [heading]}

    return value


def product(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    x = t.get("labels", {}).get("product")
    if not x or not {x["first"], x["second"]} <= {t["headings"][c] for c in number_columns(t, gaps=False)}:
        return None
    a, b = (f"{letter(t['headings'].index(x[k]))}{t['top'] + 1}" for k in ("first", "second"))
    return {"formula": f"={a}*{b}", "heading": x["heading"], "words": f"“{x['first']}” times “{x['second']}”", "typed": [x["heading"]]}


def share(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    if not (some := labels(file, place, "numbers")):
        return None
    t, x = sheet_of(file, place), rng.choice(some)
    return {"formula": f"={letter(x['c'])}{t['top'] + 1}/SUM({span(t, x['c'], '$')})", "heading": x["share"], "words": f"its “{x['column']}” divided by the sum of the whole column “{x['column']}”", "typed": [x["share"]]}


def difference(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """One column minus another one with numbers of about the same size."""
    t = sheet_of(file, place)
    size = lambda c: sum(abs(row[c]) for row in t["rows"]) / len(t["rows"])
    like, whole = alike_columns(t), number_columns(t, gaps=False)
    unit = lambda c: (m := UNIT.search(str(t["headings"][c]))) and m["unit"]
    if "heard" in t:
        whole = [c for c in whole if not speaks_of(t, c, SHARES)]
        name = lambda c: str(t["headings"][c])
        fits = lambda a, b: size(a) > size(b) and (unit(a) and unit(a) == unit(b) and stuff(name(a)) == stuff(name(b)) or alike(name(a), name(b)))
    else:
        fits = lambda a, b: a != b
    some = [(b, a) for a, b in zip(like, like[1:]) if {a, b} <= {*whole}] or [(a, b) for a in whole for b in whole if fits(a, b) and size(b) and 0.1 < size(a) / size(b) < 10]
    if not some:
        return None
    a, b = rng.choice(some)
    first, heads = t["top"] + 1, t["headings"]
    return headed(rng, known, t, "difference", f"={letter(a)}{first}-{letter(b)}{first}", f"by how much “{heads[a]}” is more than “{heads[b]}”, which is “{heads[a]}” minus “{heads[b]}”")


def growth(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """From one month to the next one, which may be rows or columns. Nobody asks how much the others grow from row to row."""
    t, over = sheet_of(file, place), place["kind"] == "new column"
    above = [c for c in number_columns(t, gaps=False) if all(row[c] > 0 for row in t["rows"])]
    if "heard" in t:
        above = [c for c in above if not speaks_of(t, c, SHARES) and (speaks_of(t, c, AT_ONE_TIME) or not speaks_of(t, c, MEASURES))]
    if not (some := [c for c in alike_columns(t)[1:] if {c - 1, c} <= {*above} and ("heard" not in t or in_time(t["headings"][c - 1 : c + 1]))] if over else above):
        return None
    c, first, heads = rng.choice(some), t["top"] + 1, t["headings"]
    now, before = (f"{letter(c)}{first}", f"{letter(c - 1)}{first}") if over else (f"{letter(c)}{first + 1}", f"{letter(c)}{first}")
    words = f"by how many percent “{heads[c]}” is more than “{heads[c - 1]}”" if over else f"by how many percent its “{heads[c]}” is more than in the row before; the first row, which has none before it, stays empty"
    out = headed(rng, known, t, "growth", f"=({now}-{before})/{before}", words)
    return out and out | {"hundred": f"=({now}-{before})/{before}*100"} | ({} if over else {"above": 2})


def running(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    if not (some := adds_up(t, number_columns(t, gaps=False))) or "heard" in t and not goes_on(t):
        return None
    c, first = rng.choice(some), t["top"] + 1
    return headed(rng, known, t, "running total", f"=SUM({letter(c)}${first}:{letter(c)}{first})", f"the sum of “{t['headings'][c]}” from the first row of the table down to this row")


def headed(rng: random.Random, known: Row, t: Row, name: str, formula: str, words: str) -> Row | None:
    heading = rng.choice(HEADINGS[known["lang"]][name])
    return None if heading in t["headings"] else {"formula": formula, "heading": heading, "words": words, "typed": [heading]}


# Formulas that only differ in the name of the function, and how what they give is called.
FAMILIES = (
    {name: (name, words) for name, words in OVER.items()}, ACROSS, {"SUMIF": ("SUMIF", "the sum"), "AVERAGEIF": ("AVERAGEIF", "the average")},
    {"LARGE": ("LARGE", "largest"), "SMALL": ("SMALL", "smallest")}, {"MONTH": ("MONTH", "the month"), "YEAR": ("YEAR", "the year")},
)


def relatives(rng: random.Random, lang: str, name: str, value: Row) -> dict[str, Row]:
    """The same with another function of its family."""
    family, out = next((f for f in FAMILIES if name in f), {}), {}
    for other in family.keys() - {name}:
        (was, said), (now, says) = family[name], family[other]
        heading = {"heading": (h := rng.choice(HEADINGS[lang][other])), "typed": [h]} if "heading" in value else {}
        out[other] = value | {"formula": value["formula"].replace(f"{was}(", f"{now}(", 1), "words": value["words"].replace(said, says, 1)} | heading
    return out


GIVEN = "the formula for the first of these cells, such as =SUM(B2:B20)"
ALONE = {"does": "a formula there gives {words}", "given": GIVEN, "clicks": 2, "typed": True}
COLUMN = {"does": "its heading is “{heading}”, and a formula in every row of the table gives {words}", "given": GIVEN, "clicks": 6, "typed": True}
CELLS = ("under a column", "beside the table")
FORMULAS = [
    *(Function("scalc", f"formula {name}", CELLS, typed_formula, value=over(name), weight=weight, **ALONE) for name, weight in (("SUM", 4), ("AVERAGE", 3), ("MAX", 2), ("MIN", 2), ("MEDIAN", 1))),
    *(Function("scalc", f"formula {name}", ("beside the table",), typed_formula, value=value, weight=weight, **ALONE) for name, value, weight in (
        ("COUNTA", rows, 2), ("LARGE", second, 1), ("SMALL", third_smallest, 1), ("COUNTBLANK", gaps_in, 2), ("INDEX", whose, 2), ("SUMPRODUCT", all_products, 1.5), ("part", with_word("part"), 1.5), ("VLOOKUP", looked_up, 4), ("COUNTIF number", with_number("COUNTIF"), 3), ("COUNTIFS", with_number("COUNTIFS"), 2), ("SUMIFS", with_number("SUMIFS"), 2),
        *((name, with_word(name), weight) for name, weight in (("COUNTIF", 4), ("SUMIF", 4), ("AVERAGEIF", 2))))),
    *(Function("scalc", f"formula {name}", ("new column",), typed_formula, value=value, weight=weight, **COLUMN) for name, value, weight in (
        ("IF number", level, 5), ("IF three", three_levels, 2), ("IF average", above_average, 2), *((name, across(name), 3) for name in ACROSS), *((name, with_percent(name), 1.5) for name in ("plus percent", "minus percent")), ("days later", days_later, 1.5), ("IF word", marked, 4), ("IF AND", both, 2.5), ("product", product, 2.5), ("share", share, 2), *((name, of_one(name), weight) for name, weight in (("RANK", 1.5), ("ROUND", 1.5), ("LEFT", 1.2), ("join", 2.5), ("MONTH", 1), ("YEAR", 1))), ("difference", difference, 2.5), ("running total", running, 2))),
    Function("scalc", "formula growth", ("new column", "new column from the second row on"), typed_formula, value=growth, weight=2, **COLUMN),
]
