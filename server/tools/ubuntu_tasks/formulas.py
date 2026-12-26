"""Formulas that can be asked for in a spreadsheet. Whether one is right is decided by what it gives, not by how it is written (office.results).

A value is {"formula", "words", "typed"}: the formula for the first cell, what it gives in the words of a note, and the texts in it that
somebody has to say. A new column also has a "heading".
"""

import random
import re
from typing import Any

from .functions import Function, Place, Row, letter, sayable, typed_formula

OVER = {"SUM": "the sum", "AVERAGE": "the average", "MAX": "the largest number", "MIN": "the smallest number", "MEDIAN": "the median"}
# Written by Qwen3.6 (task_maker.model.WRITER), for columns whose contents say nothing about the table.
HEADINGS = {
    "en": {"RANK": ("Rank", "Position", "Place"), "ROUND": ("Round", "Whole"), "LEFT": ("Prefix",), "join": ("Full", "Text"), "MONTH": ("Month",), "YEAR": ("Year",),
           "difference": ("Difference", "Delta", "Gap"), "growth": ("Growth", "Increase", "Rise"), "running total": ("Cumulative", "Total")},
    "zh": {"RANK": ("排名", "排位", "次序"), "ROUND": ("取整", "整数", "取整值"), "LEFT": ("前缀",), "join": ("合并", "组合", "拼接"), "MONTH": ("月份",), "YEAR": ("年份", "年度"),
           "difference": ("差额", "差值", "相差"), "growth": ("增长率", "增幅"), "running total": ("累计", "累计值")},
}


def sheet_of(file: Row, place: Place) -> Row:
    """In a file from elsewhere only some columns have a name that can be said."""
    t = next(t for t in file["tabs"] if t["name"] == place["at"][0]["sheet"])
    return t | {"heard": [c for c, h in enumerate(t["headings"]) if sayable(h) and t["headings"].count(h) == 1]} if "source" in file else t


def columns(t: Row) -> list[int]:
    return [c for c in t.get("heard", range(len(t["headings"]))) if c]


def number_columns(t: Row) -> list[int]:
    """Without years and dates such as 20270301, which nobody adds up."""
    return [
        c for c in columns(t) if all(isinstance(row[c], int | float) for row in t["rows"])
        and not any(all(low <= row[c] <= high and row[c] == int(row[c]) for row in t["rows"]) for low, high in ((1900, 2100), (19000101, 21001231)))
    ]


def word_columns(t: Row) -> list[int]:
    """Columns in which a few words come up again and again."""
    out = []
    for c in columns(t):
        words = [row[c] for row in t["rows"]]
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
        if not some:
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
    values = sorted(row[c] for row in t["rows"])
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
        if least is None:
            return None
        sign, said = (">", "more than") if above else ("<", "less than")
        if name == "COUNTIF":
            return {"formula": f'=COUNTIF({span(t, c)},"{sign}{least}")', "words": f"how many numbers in the column “{t['headings'][c]}” are {said} {least}", "typed": []}
        w = rng.choice(words)
        word = rng.choice([row[w] for row in t["rows"]])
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
        if not words or not numbers and name != "COUNTIF":
            return None
        w = rng.choice(words)
        word = rng.choice([row[w] for row in t["rows"]])
        rows_with = f"the rows with “{word}” under “{t['headings'][w]}”"
        if name == "COUNTIF":
            return {"formula": f'=COUNTIF({span(t, w)},"{word}")', "words": f"the number of {rows_with}", "typed": []}
        c = rng.choice(numbers)
        what = {"SUMIF": "sum", "AVERAGEIF": "average"}[name]
        return {"formula": f'={name}({span(t, w)},"{word}",{span(t, c)})', "words": f"the {what} of “{t['headings'][c]}” in {rows_with}", "typed": []}

    return value


def looked_up(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    names = [str(row[0]) for row in t["rows"]]
    some = [row for row, name in zip(t["rows"], names) if "heard" not in t or sayable(name) and names.count(name) == 1 and isinstance(row[0], str)]
    if not some or not columns(t):
        return None
    row, c = rng.choice(some), rng.choice(columns(t))
    if row[c] == "" or '"' in str(row[0]):
        return None
    end = letter(len(t["headings"]) - 1)
    area = f"A{t['top'] + 1}:{end}{t['top'] + len(t['rows'])}"
    return {"formula": f'=VLOOKUP("{row[0]}",{area},{c + 1},0)', "words": f"what stands in the column “{t['headings'][c]}” for “{row[0]}”, looked up in the table by this name", "typed": []}


def labels(file: Row, place: Place, kind: str) -> list[Row]:
    """What a model wrote for the columns of this sheet."""
    t = sheet_of(file, place)
    return [x | {"c": t["headings"].index(x["column"])} for x in t.get("labels", {}).get(kind, [])]


def level(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """One of two words in every row, according to a number in it."""
    if not (some := labels(file, place, "numbers")):
        return None
    t, x = sheet_of(file, place), rng.choice(some)
    if (least := limit(rng, t, x["c"])) is None:
        return None
    cell = f"{letter(x['c'])}{t['top'] + 1}"
    return {"formula": f'=IF({cell}>{least},"{x["high"]}","{x["low"]}")', "heading": x["level"], "words": f"“{x['high']}” if the number under “{x['column']}” is more than {least}, and otherwise “{x['low']}”", "typed": [x["level"], x["high"], x["low"]]}


def marked(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """One of two words in every row, according to a word in it."""
    if not (some := labels(file, place, "choices")):
        return None
    t, x = sheet_of(file, place), rng.choice(some)
    cell = f"{letter(x['c'])}{t['top'] + 1}"
    return {"formula": f'=IF({cell}="{x["value"]}","{x["yes"]}","{x["no"]}")', "heading": x["heading"], "words": f"“{x['yes']}” if “{x['value']}” stands under “{x['column']}”, and otherwise “{x['no']}”", "typed": [x["heading"], x["yes"], x["no"]]}


def both(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """One of two words in every row, according to a word and a number in it."""
    if not (some := labels(file, place, "choices")) or not (numbers := number_columns(t := sheet_of(file, place))):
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
        some = {
            "RANK": number_columns(t), "ROUND": [c for c in number_columns(t) if sum(row[c] != int(row[c]) for row in t["rows"]) > len(t["rows"]) / 2], "LEFT": first, "join": first and word_columns(t),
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
            "LEFT": (f"=LEFT({cell},{n})", f"the first {n} letters of what stands under “{head}”"),
            "join": (f'=A{t["top"] + 1}&" "&{cell}', f"what stands under “{t['headings'][0]}” and then what stands under “{head}”, with a space between them"),
            "MONTH": (f"=MONTH({cell})", f"the month of the date under “{head}”, as a number"), "YEAR": (f"=YEAR({cell})", f"the year of the date under “{head}”"),
        }[name]
        return {"formula": formula, "heading": heading, "words": words, "typed": [heading]}

    return value


def product(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    x = t.get("labels", {}).get("product")
    if not x:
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
    some = [(a, b) for a in number_columns(t) for b in number_columns(t) if a != b and size(b) and 0.1 < size(a) / size(b) < 10]
    if not some:
        return None
    a, b = rng.choice(some)
    first, heads = t["top"] + 1, t["headings"]
    return headed(rng, known, t, "difference", f"={letter(a)}{first}-{letter(b)}{first}", f"by how much “{heads[a]}” is more than “{heads[b]}”, which is “{heads[a]}” minus “{heads[b]}”")


def growth(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    some = [c for c in number_columns(t) if all(row[c] > 0 for row in t["rows"])]
    if not some:
        return None
    c = rng.choice(some)
    now, before = f"{letter(c)}{t['top'] + 2}", f"{letter(c)}{t['top'] + 1}"
    out = headed(rng, known, t, "growth", f"=({now}-{before})/{before}", f"by how many percent its “{t['headings'][c]}” is more than in the row before; the first row, which has none before it, stays empty")
    return out and out | {"above": 2, "hundred": f"=({now}-{before})/{before}*100"}


def running(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    t = sheet_of(file, place)
    if not (some := number_columns(t)):
        return None
    c, first = rng.choice(some), t["top"] + 1
    return headed(rng, known, t, "running total", f"=SUM({letter(c)}${first}:{letter(c)}{first})", f"the sum of “{t['headings'][c]}” from the first row of the table down to this row")


def headed(rng: random.Random, known: Row, t: Row, name: str, formula: str, words: str) -> Row | None:
    heading = rng.choice(HEADINGS[known["lang"]][name])
    return None if heading in t["headings"] else {"formula": formula, "heading": heading, "words": words, "typed": [heading]}


GIVEN = "the formula for the first of these cells, such as =SUM(B2:B20)"
ALONE = {"does": "a formula there gives {words}", "given": GIVEN, "clicks": 2, "typed": True}
COLUMN = {"does": "its heading is “{heading}”, and a formula in every row of the table gives {words}", "given": GIVEN, "clicks": 6, "typed": True}
CELLS = ("under a column", "beside the table")
FORMULAS = [
    *(Function("scalc", f"formula {name}", CELLS, typed_formula, value=over(name), weight=weight, **ALONE) for name, weight in (("SUM", 4), ("AVERAGE", 3), ("MAX", 2), ("MIN", 2), ("MEDIAN", 1))),
    *(Function("scalc", f"formula {name}", ("beside the table",), typed_formula, value=value, weight=weight, **ALONE) for name, value, weight in (
        ("COUNTA", rows, 2), ("LARGE", second, 1), ("VLOOKUP", looked_up, 4), ("COUNTIF number", with_number("COUNTIF"), 3), ("COUNTIFS", with_number("COUNTIFS"), 2), ("SUMIFS", with_number("SUMIFS"), 2),
        *((name, with_word(name), weight) for name, weight in (("COUNTIF", 4), ("SUMIF", 4), ("AVERAGEIF", 2))))),
    *(Function("scalc", f"formula {name}", ("new column",), typed_formula, value=value, weight=weight, **COLUMN) for name, value, weight in (
        ("IF number", level, 5), ("IF word", marked, 4), ("IF AND", both, 2.5), ("product", product, 2.5), ("share", share, 2), *((name, of_one(name), weight) for name, weight in (("RANK", 1.5), ("ROUND", 1.5), ("LEFT", 1.2), ("join", 2.5), ("MONTH", 1), ("YEAR", 1))), ("difference", difference, 2.5), ("running total", running, 2))),
    Function("scalc", "formula growth", ("new column from the second row on",), typed_formula, value=growth, weight=2, **COLUMN),
]
