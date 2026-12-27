"""What can be asked for in LibreOffice: functions of its own menus, each with the places and the values it makes sense for.

A program listed everything that is in the menus. functions.tsv has what an open-weight model held to be of daily use, and whatever else has
tasks here. What has no tasks has a reason there.

A place is {"kind", "at": [...], "says", "holds"}. `at` lists the ways to point at it that mean the same to a person, the usual one first,
as office.py understands them: a column with or without its heading, for example.

names.json has what a function is called in such programs, as far as people would not say it anyway. Two open-weight models made this list.
"""

import calendar
import random
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import PurePath
from typing import Any

from task_maker import spoken

from .colors import COLORS, INKS
from .files import letter

Row = dict[str, Any]
Place = dict[str, Any]
Steps = list[Row]
Value = Callable[[random.Random, Row, Row, Place], Any]

# The others have no Chinese letters, so a Chinese text would stay as it is.
FONTS = {"en": ("Liberation Serif", "Liberation Mono", "DejaVu Sans", "Ubuntu"), "zh": ("Noto Serif CJK SC", "Noto Sans Mono CJK SC")}
PAGES = {"landscape": {"landscape": True}, "all four margins 1 cm": {"margins": 1000}, "all four margins 3 cm": {"margins": 3000}, "paper size A5": {"width": 14800, "height": 21000}, "paper size A4": {"width": 21000, "height": 29700}}
LAYOUTS = {"only a title": 19, "one text in the middle of the slide": 32, "a title and two columns": 3, "a title and two boxes, one above the other": 14, "a title and four boxes": 18, "a title and six boxes": 34}
# Chosen in the window, this one leaves another kind of box in the file than the same command without a window does.
NOT_ALIKE = "one text in the middle of the slide"
TABLE_STYLES = ("Box List Green", "Box List Yellow", "Elegant", "Financial", "Simple List Shaded")
UNITS = {"en": (("inch", "inches"), 2540, (0.3, 0.5, 0.75, 1), (1, 1.5, 2, 3)), "zh": (("cm", "cm"), 1000, (0.8, 1, 1.5, 2), (3, 4, 5, 8))}


@dataclass(frozen=True)
class Function:
    """`does` is how the place is afterwards. `value` picks what goes into the braces of `does`, and `given` tells a reader how to write it."""

    app: str
    id: str
    places: tuple[str, ...]
    steps: Callable[[Row, Any], Steps]
    does: str
    value: Value | None = None
    given: str = ""
    clicks: int = 2
    weight: float = 1.0
    looks: bool = False
    typed: bool = False


def run(command: str, **args: Any) -> Callable[[Row, Any], Steps]:
    return lambda at, _: [{"at": at, "command": command, "args": args}]


def step(name: str, argument: str = "") -> Callable[[Row, Any], Steps]:
    return lambda at, value: [{"at": at, "name": name, "args": {argument: value} if argument else {}}]


def typed_formula(at: Row, value: Row) -> Steps:
    """With a heading, the cell for it is the one above, or two above if there is nothing to work out for the first row."""
    above = re.sub(r"^([A-Z]+)(\d+).*", lambda m: f"{m[1]}{int(m[2]) - value.get('above', 1)}", at["cells"])
    heading = [{"at": at | {"cells": above}, "name": "value", "args": {"value": value["heading"]}}] if "heading" in value else []
    return [*heading, {"at": at, "name": "formula", "args": {"formula": value["formula"]}}]


def styled(name: str) -> Callable[[Row, Any], Steps]:
    return run("StyleApply", Style=name, FamilyName="CharacterStyles")


def two_columns(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """What a table is sorted by: a column in which some rows are alike, and one more for those."""
    t = next(t for t in file["tabs"] if t["name"] == place["at"][0]["sheet"])
    values = [[row[c] for row in t["rows"]] for c in range(len(t["headings"]))]
    full = [(c, len({*some}) / len(some)) for c, some in enumerate(values) if "" not in some and len({*some}) >= 2 and in_people_s_order(some)]
    alike, others = [c for c, share in full if share <= 0.5], [c for c, share in full if share > 0.8]
    if len(t["rows"]) < 8 or not alike or not others:
        return None
    a, b = rng.choice(alike), rng.choice(others)
    return {"first": t["headings"][a], "second": t["headings"][b], "columns": [a, b]}


def among(*options: Any) -> Value:
    return lambda rng, known, file, place: rng.choice(options)


def written(kind: str) -> Value:
    """One of the short texts that were written for this person."""
    return lambda rng, known, file, place: rng.choice(known["short"][kind])


def new_tab(rng: random.Random, known: Row, file: Row, place: Place) -> str | None:
    taken = {t["name"].casefold() for t in file["tabs"]}
    free = [t for t in known["short"]["tabs"] if t.casefold() not in taken and not re.search(r"[\[\]*?:/\\']", t)]
    return rng.choice(free) if free else None


def length(which: int) -> Value:
    def value(rng: random.Random, known: Row, file: Row, place: Place) -> str:
        (one, more), _, *sizes = UNITS[known["lang"]]
        size = rng.choice(sizes[which])
        return f"{size:g} {one if size == 1 else more}"

    return value


def hundredths(length: str) -> int:
    """A length in hundredths of a millimetre, the way LibreOffice counts."""
    size, unit = length.split()
    return round(float(size) * (1000 if unit == "cm" else 2540))


def replaced(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """A word that stands there more than once, and another one of the same kind."""
    words = place.get("repeated", [])
    if len(words) < 2:
        return None
    find, by = rng.sample(words, 2)
    return {"find": find, "replace": by}


CHARTS = ("column", "bar", "line", "pie")


def a_chart(rng: random.Random, known: Row, file: Row, place: Place) -> Row:
    """The kind of chart, and sometimes a title, which is what the table is about."""
    at = place["at"][0]
    t = next(t for t in file["tabs"] if t["name"] == at["sheet"])
    # The heading of the numbers becomes the title by itself, so nobody asks for that one.
    title = at["sheet"] if rng.random() < 0.4 and at["sheet"] not in t["headings"] else ""
    return {"type": rng.choice(CHARTS), "title": title, "named": f", with the title “{title}”" if title else "", "typed": [title] if title else []}


def a_pivot(rng: random.Random, known: Row, file: Row, place: Place) -> Row:
    return {"rows": rng.choice(place["groups"]), "data": rng.choice(place["numbers"]), "how": rng.choice(("sum", "sum", "sum", "average"))}


def a_picture(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    pictures = [p for p, f in known["files"].items() if f["kind"] == "png"]
    if not pictures:
        return None
    path = PurePath(rng.choice(sorted(pictures)))
    return {"path": str(path), "name": path.stem, "folder": path.parent.name}


def picture(at: Row, value: Row) -> Steps:
    return [{"at": at, "name": "picture", "args": {"path": value["path"]} | ({"below": True} if value.get("below") else {})}]


def style(name: str) -> Callable[[Row, Any], Steps]:
    return run("StyleApply", Style=name, FamilyName="ParagraphStyles")


def size_of(rng: random.Random, known: Row, file: Row, place: Place) -> int:
    return rng.choice((20, 24, 28, 36, 48) if "slide" in place["kind"] else (16, 18, 20, 24) if place["kind"] in ("title", "header", "heading") else (8, 9, 12, 14, 16, 18))


def letters(app: str, dialog: str, places: tuple[str, ...], weight: float) -> list[Function]:
    """The settings for letters that have a field of their own in the toolbar."""
    return [
        Function(app, f"{dialog} size", places, lambda at, v: [{"at": at, "command": "FontHeight", "args": {"FontHeight.Height": float(v)}}], "the letters have the size {value}", size_of, "the number of points", 2, weight, looks=True),
        Function(app, f"{dialog} font", places, lambda at, v: [{"at": at, "command": "CharFontName", "args": {"CharFontName.FamilyName": v}}], "the font is {value}", lambda rng, known, file, place: rng.choice(FONTS[known["lang"]]), f"one of {', '.join(f for some in FONTS.values() for f in some)}", 2, weight * 0.7, looks=True),
        Function(app, f"{dialog} color", places, lambda at, v: [{"at": at, "command": "Color", "args": {"Color": COLORS[v]}}], "the letters are {value}", among(*INKS), f"one of {', '.join(COLORS)}", 2, weight, looks=True),
    ]


# What stands in a cell when there is nothing to say.
NOTHING = {"en": ("None", "Unknown"), "zh": ("无", "未知", "待定", "暂无")}


def completed(value: Any, column: list[Any]) -> bool:
    """Whether LibreOffice makes a longer word of it while it is typed, one that stands in the same column already."""
    typed = str(value).casefold()
    return any(isinstance(x, str) and len(x) > len(typed) and x.casefold().startswith(typed) for x in column)


def a_filling(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """The same for all empty cells of a column: a zero among numbers, and among words one that says so or one that stands in this column already."""
    t = next(t for t in file["tabs"] if t["name"] == place["at"][0]["sheet"])
    c = next(c for c in range(len(t["headings"])) if letter(c) == place["empty"][0].rstrip("0123456789"))
    column = [t["headings"][c], *(row[c] for row in t["rows"])]
    some = [v for v in ([0] if place["numbers"] else [*NOTHING[known["lang"]], *place["words"] * 2]) if not completed(v, column)]
    if not some:
        return None
    value = rng.choice(some)
    return {"value": value, "cells": place["empty"], "named": "the number 0" if value == 0 else f"“{value}”", "typed": [] if value == 0 else [value]}


# What has to be told about a cell so that it is not changed into a number, a date or a longer word.
KEPT = {"zeros": "with every zero in front", "parts": "with the slash, and not as a date", "version": "with the zero at the end", "month": "as these words, and not as a date", "place": "just this, and nothing after it"}


def a_code(rng: random.Random, known: Row, file: Row, place: Place) -> Row:
    code = place["code"]
    return code | {"kept": KEPT[code["kind"]], "said": spoken.signs(code["value"], known["lang"])}


# The names of what is counted in money.
MONEY = re.compile(r"price|cost|fee|amount|budget|total|salar|wage|rent|revenue|sales|spen[dt]|expense|paid|payment|balance|income|profit|usd|dollar|euro|[$€¥]|价|费|金额|额|成本|预算|工资|薪|租金|收入|支出|营收|利润|元|钱|款", re.IGNORECASE)
# What is counted or compared, although its name speaks of money as well, such as the number of sales.
NO_MONEY = re.compile(r"\b(number|count|units?|qty|quantity|ratio|percent\w*|rate|discount|margin)\b|%|率|折扣|占比|比例|数量|人数|次数|个数|起订", re.IGNORECASE)
# The results are what a formula that was asked for just before gives. They are not there at the start.
CELLS = ("header", "row", "column", "cell", "some rows", "rest of a column", "some columns", "block", "results")
NUMBERS = ("numbers", "rest of the numbers", "some columns with numbers", "block of numbers", "results that are numbers")
# From how many rows on a table is long, and how many of them may be without a value for the column still to be one with numbers.
LONG = 40
GAPS = 0.25
# Nobody finds a row below this one without its number.
FAR_DOWN = 150
FROM_A_FILE = "the {what} there is the {which} one, which stands in the file “{file}”"
LOOKS = {"clicks": 1, "looks": True}
CALC = [
    Function("scalc", "Bold", (*CELLS, "title"), run("Bold"), "the letters are bold", weight=2, **LOOKS),
    Function("scalc", "Italic", CELLS, run("Italic"), "the letters are italic", **LOOKS),
    Function("scalc", "UnderlineSingle", ("header", "row", "cell", "title"), run("UnderlineSingle"), "the letters are underlined", **LOOKS),
    Function("scalc", "UnderlineDouble", ("header", "title", "cell"), run("UnderlineDouble"), "the letters are underlined with two lines", clicks=3, weight=0.6, looks=True),
    Function("scalc", "Strikeout", ("row", "cell", "some rows"), run("Strikeout"), "the letters are crossed out", clicks=3, looks=True),
    Function("scalc", "WrapText", ("notes", "header"), run("WrapText"), "text that is too long for a cell goes on in a second line", **LOOKS),
    Function("scalc", "ChangeCaseToUpper", ("header", "title", "cell"), run("ChangeCaseToUpper"), "the text is all in capital letters", clicks=3, weight=0.6),
    Function("scalc", "ChangeCaseToLower", ("cell", "header"), run("ChangeCaseToLower"), "the text is all in small letters, without any capitals", clicks=3, weight=0.5),
    Function("scalc", "ChangeCaseToTitleCase", ("cell", "header", "title"), run("ChangeCaseToTitleCase"), "every word begins with a capital letter", clicks=3, weight=1.2),
    Function("scalc", "ChangeCaseToSentenceCase", ("cell", "title"), run("ChangeCaseToSentenceCase"), "only the first word begins with a capital letter, all other letters are small", clicks=3, weight=0.8),
    Function("scalc", "CommonAlignHorizontalCenter", ("header", "column", "title", "rest of a column", "some columns", "block", "results"), run("CommonAlignHorizontalCenter"), "the text is in the middle of the cells", weight=2, **LOOKS),
    Function("scalc", "CommonAlignRight", ("header", "column", "rest of a column", "some columns", "block"), run("CommonAlignRight"), "the text is at the right edge of the cells", weight=1.5, **LOOKS),
    Function("scalc", "CommonAlignLeft", NUMBERS, run("CommonAlignLeft"), "the numbers are at the left edge of the cells", weight=1.5, **LOOKS),
    Function("scalc", "CommonAlignTop", ("row", "some rows"), run("CommonAlignTop"), "the text is at the top of the cells", weight=0.5, **LOOKS),
    Function("scalc", "CommonAlignVerticalCenter", ("row", "header", "some rows"), run("CommonAlignVerticalCenter"), "the text is halfway between the top and the bottom of the cells", weight=0.7, **LOOKS),
    Function("scalc", "CommonAlignJustified", ("notes",), run("CommonAlignJustified"), "the text is spread out so that its lines are even on both sides, left and right", clicks=3, weight=0.7, looks=True),
    Function("scalc", "NumberFormatThousands", ("large numbers",), run("NumberFormatThousands"), "the numbers are shown with a comma after the thousands", clicks=3, weight=1.5, looks=True),
    Function("scalc", "NumberFormatPercent", ("fractions", "results that are shares"), run("NumberFormatPercent"), "the numbers are shown as percentages", weight=2, **LOOKS),
    Function("scalc", "NumberFormatCurrency", NUMBERS, run("NumberFormatCurrency"), "the numbers are shown as an amount of money", weight=2, **LOOKS),
    Function("scalc", "NumberFormatDecimal", NUMBERS, run("NumberFormatDecimal"), "the numbers are shown as plain numbers with two decimals", weight=1.5, **LOOKS),
    *letters("scalc", "FormatCellDialog", (*CELLS, "title"), 1.5),
    Function("scalc", "FormatCellDialog background", CELLS, lambda at, v: [{"at": at, "command": "BackgroundColor", "args": {"BackgroundColor": COLORS[v]}}], "the background of the cells is {value}", among(*COLORS), f"one of {', '.join(COLORS)}", 2, 3, looks=True),
    Function("scalc", "InsertAnnotation", ("cell",), step("comment", "words"), "a comment on the cell says: {value}", written("comments"), "the words of the comment", 3, 2, typed=True),
    Function("scalc", "InsertRowsBefore", ("row",), run("InsertRowsBefore"), "there is a new empty row right above it", weight=1.5),
    Function("scalc", "InsertRowsAfter", ("row",), run("InsertRowsAfter"), "there is a new empty row right below it", weight=1.5),
    Function("scalc", "InsertColumnsBefore", ("column",), run("InsertColumnsBefore"), "there is a new empty column right in front of it, on its left", weight=1.5),
    Function("scalc", "InsertColumnsAfter", ("column",), run("InsertColumnsAfter"), "there is a new empty column right after it, on its right", weight=1.5),
    Function("scalc", "DeleteRows", ("row", "two rows", "some rows"), run("DeleteRows"), "it is gone from the table, and the rows below have moved up", weight=2),
    Function("scalc", "DeleteColumns", ("column", "some columns"), run("DeleteColumns"), "it is gone from the table, and the columns after it have moved over", weight=1.5),
    Function("scalc", "RowHeight", ("row", "header", "some rows"), lambda at, v: [{"at": at, "command": "RowHeight", "args": {"RowHeight": hundredths(v)}}], "it is {value} high", length(0), "the height as in “0.5 inches” or “2 cm”", 4),
    Function("scalc", "ColumnWidth", ("column", "some columns"), lambda at, v: [{"at": at, "command": "ColumnWidth", "args": {"ColumnWidth": hundredths(v)}}], "it is {value} wide", length(1), "the width as in “1.5 inches” or “4 cm”", 4, 1.5),
    Function("scalc", "SetOptimalColumnWidth", ("column",), step("optimal width"), "it is just as wide as its longest text needs, no more and no less", clicks=4, weight=1.5),
    Function("scalc", "FillDown", ("cells below each other",), run("FillDown"), "all of them hold what now stands in the uppermost one", clicks=3, weight=1.5),
    Function("scalc", "FillUp", ("cells below each other",), run("FillUp"), "all of them hold what now stands in the lowest one", clicks=3, weight=1.5),
    *(Function("scalc", f"{id}CellStyles", ("header", "row", "cell"), run("StyleApply", Style=name, FamilyName="CellStyles"), f"the cells have the cell style “{name}”", clicks=2) for id, name in (("Warning", "Warning"), ("Accent2", "Accent 2"), ("Accent3", "Accent 3"))),
    Function("scalc", "InsertColumnBreak", ("column",), run("InsertColumnBreak"), "when the tab is printed, a new page begins with this column", clicks=3),
    Function("scalc", "DeleteCell", ("cell",), run("DeleteCell", Flags="U"), "this one cell is taken out, and everything below it in the same column has moved up by one row; the other columns stay as they are", clicks=4, weight=0.6),
    Function("scalc", "InsertCell", ("cell",), run("InsertCell", Flags="V"), "there is a new empty cell in this place, and what stood there and below it in the same column has moved down by one row; the other columns stay as they are", clicks=4, weight=0.6),
    Function("scalc", "SortAscending", ("sorted column",), run("SortAscending"), "all rows of the table are in the order of this column, the smallest or first in the alphabet on top", clicks=1, weight=2),
    Function("scalc", "SortDescending", ("sorted column",), run("SortDescending"), "all rows of the table are in the order of this column, the largest or last in the alphabet on top", clicks=1, weight=2),
    Function("scalc", "DataSort", ("table",), lambda at, v: [{"at": at, "name": "sort", "args": {"columns": v["columns"]}}], "the rows are in the order of “{first}”, and those with the same “{first}” are in the order of “{second}”, both from the smallest or first in the alphabet on", two_columns, "the headings of the two columns in this order", 7, 1.5),
    Function("scalc", "DefinePrintArea", ("table",), run("DefinePrintArea"), "only this table comes out when somebody prints the tab", clicks=4, weight=0.8),
    Function("scalc", "DataFilterAutoFilter", ("table",), run("DataFilterAutoFilter"), "the headings have the little arrows for filtering", clicks=1),
    Function("scalc", "FreezePanes", ("headings and above",), run("FreezePanes"), "these rows stay in place when somebody scrolls down", clicks=2, weight=1.5),
    Function("scalc", "FreezePanesRow", ("list",), run("FreezePanesRow"), "the first row of this tab stays in place when somebody scrolls down", clicks=3),
    Function("scalc", "FreezePanesColumn", ("list",), run("FreezePanesColumn"), "the first column of this tab stays in place when somebody scrolls to the right", clicks=3),
    Function("scalc", "ToggleSheetGrid", ("tab",), run("ToggleSheetGrid"), "the grey lines between the cells of this tab are not shown any more"),
    Function("scalc", "Hide", ("tab",), run("Hide"), "it is hidden"),
    Function("scalc", "Move", ("tab",), step("move sheet", "to"), "it is the {value} of the tabs", among("first", "last"), "first or last", 5, 1.5),
    Function("scalc", "Protect", ("tab",), step("protect sheet"), "it is protected, so that nobody changes a cell there by accident; it needs no password", clicks=3, weight=1),
    Function("scalc", "RenameTable", ("tab",), step("rename sheet", "to"), "it is called “{value}”", new_tab, "the new name", 4, 2, typed=True),
    Function("scalc", "Add", ("tabs",), step("add sheet", "to"), "there is a new empty tab at the end, called “{value}”", new_tab, "the name of the new tab", 4, 1.5, typed=True),
    Function("scalc", "Remove", ("tab",), step("delete sheet"), "it is deleted, with everything in it", clicks=3),
    Function("scalc", "Delete", ("cell", "notes", "rest of a column", "block"), run("ClearContents"), "nothing stands there any more, but the cells are still there", clicks=1, weight=1.5),
    Function("scalc", "SearchDialog", ("list",), lambda at, v: [{"at": at, "name": "replace", "args": v}], "everywhere in this tab “{find}” is replaced by “{replace}”", replaced, "such as “old word -> new word”", 6, 2),
    Function("scalc", "look up", ("corrected cell",), lambda at, v: [{"at": at, "name": "value", "args": {"value": v["value"]}}], FROM_A_FILE, lambda rng, known, file, place: place["corrected"], "this number or word", 6, 6),
    Function("scalc", "fill the empty cells", ("empty cells",), lambda at, v: [{"at": at | {"cells": c}, "name": "value", "args": {"value": v["value"]}} for c in v["cells"]], "each of them holds {named}, and the cells between them are as before", a_filling, "what is written into them", 5, 3, typed=True),
    Function("scalc", "type as it is", ("cell for a code",), lambda at, v: [{"at": at, "name": "value", "args": {"value": v["value"]}}], "it holds “{value}”, {kept}", a_code, "these letters, digits and signs as they are to stand there, such as 0042, 3/8 or 1.10", 3, 4),
    Function("scalc", "MergeCells", ("title row",), run("MergeCells"), "they are one single cell, with the title at its left edge as before", clicks=3, weight=0.6),
    Function("scalc", "InsertObjectChart", ("chart columns",), lambda at, v: [{"at": at, "name": "chart", "args": {"kind": v["type"]} | ({"title": v["title"]} if v["title"] else {})}], "there is a {type} chart of them on the same tab{named}", a_chart, "the kind of chart, one of column, bar, line, pie, and its title if it gets one, such as “pie, Sales 2027”", 5, 4, typed=True),
    Function("scalc", "DataDataPilotRun", ("pivot source",), lambda at, v: [{"at": at, "name": "pivot", "args": {"rows": v["rows"], "data": v["data"], "how": {"sum": "SUM", "average": "AVERAGE"}[v["how"]]}}], "there is a pivot table of it that shows the {how} of “{data}” for every “{rows}”", a_pivot, "such as “sum of Amount for every Category”", 7, 4),
    Function("scalc", "ToggleMergeCells", ("title row",), run("ToggleMergeCells"), "they are one single cell, with the title in the middle", clicks=1),
]

TEXT = ("words", "paragraph", "heading", "some paragraphs")
WRITER = [
    Function("swriter", "look up", ("corrected cell",), lambda at, v: [{"at": at, "name": "words", "args": {"words": v["words"]}}], FROM_A_FILE, lambda rng, known, file, place: place["corrected"], "this number or word", 6, 6),
    Function("swriter", "InsertGraphic", ("paragraph",), picture, "the picture “{name}” from the folder “{folder}” stands right below it", a_picture, "the name of the picture", 5, 4),
    Function("swriter", "Bold", ("words", "paragraph", "some paragraphs"), run("Bold"), "the letters are bold", weight=2, **LOOKS),
    Function("swriter", "Italic", TEXT, run("Italic"), "the letters are italic", weight=1.5, **LOOKS),
    Function("swriter", "UnderlineSingle", ("words", "heading"), run("UnderlineSingle"), "the letters are underlined", **LOOKS),
    Function("swriter", "Strikeout", ("words", "paragraph", "some paragraphs"), run("Strikeout"), "the letters are crossed out", **LOOKS),
    Function("swriter", "SuperScript", ("words",), run("SuperScript"), "they are small and raised above the line", clicks=3, weight=0.3, looks=True),
    Function("swriter", "SubScript", ("words",), run("SubScript"), "they are small and lowered below the line", clicks=3, weight=0.3, looks=True),
    Function("swriter", "ChangeCaseToLower", ("heading", "title", "words"), run("ChangeCaseToLower"), "it is all in small letters, without any capitals", clicks=3, weight=0.6),
    Function("swriter", "ChangeCaseToTitleCase", ("heading", "title", "words"), run("ChangeCaseToTitleCase"), "every word begins with a capital letter", clicks=3, weight=1),
    Function("swriter", "ChangeCaseToSentenceCase", ("heading", "title"), run("ChangeCaseToSentenceCase"), "only the first word begins with a capital letter, all other letters are small", clicks=3, weight=1),
    Function("swriter", "ChangeCaseToUpper", ("heading", "title"), run("ChangeCaseToUpper"), "it is all in capital letters", clicks=3),
    Function("swriter", "SpacePara115", ("paragraph", "whole text", "some paragraphs"), run("SpacePara115"), "the line spacing is one point one five", clicks=3, weight=0.7, looks=True),
    Function("swriter", "SpacePara15", ("paragraph", "whole text", "some paragraphs"), run("SpacePara15"), "the line spacing is one and a half", looks=True),
    Function("swriter", "SpacePara2", ("paragraph", "whole text", "some paragraphs"), run("SpacePara2"), "the line spacing is double", looks=True),
    Function("swriter", "CommonAlignHorizontalCenter", ("heading", "paragraph"), run("CommonAlignHorizontalCenter"), "it is centered on the page", weight=2, **LOOKS),
    Function("swriter", "CommonAlignRight", ("paragraph", "heading", "some paragraphs"), run("CommonAlignRight"), "it is at the right edge of the page", **LOOKS),
    Function("swriter", "CommonAlignJustified", ("paragraph", "some paragraphs"), run("CommonAlignJustified"), "its lines are even on both sides, left and right", weight=1.5, **LOOKS),
    Function("swriter", "DefaultBullet", ("numbered list",), run("DefaultBullet"), "it has bullets instead of numbers", clicks=1),
    Function("swriter", "DefaultNumbering", ("bulleted list",), run("DefaultNumbering"), "it has numbers instead of bullets", clicks=1, weight=1.5),
    Function("swriter", "RemoveBullets", ("bulleted list", "numbered list"), run("RemoveBullets"), "it has no bullets and no numbers any more", clicks=3),
    Function("swriter", "DecrementLevel", ("lower point",), run("DecrementLevel"), "it is one level further in, as a part of the point before it", weight=1),
    Function("swriter", "MoveUp", ("lower point",), run("MoveUp"), "it stands one place further up in the list"),
    Function("swriter", "MoveDown", ("upper point",), run("MoveDown"), "it stands one place further down in the list"),
    Function("swriter", "InsertPagebreak", ("start of a heading",), run("InsertPagebreak"), "it begins on a new page", weight=1.5),
    Function("swriter", "InsertAnnotation", ("words",), step("comment", "words"), "a comment on them says: {value}", written("comments"), "the words of the comment", 3, 1.5, typed=True),
    Function("swriter", "InsertFootnote", ("words",), step("footnote", "words"), "a footnote right after them says: {value}", written("comments"), "the words of the footnote", 4, 1.2, typed=True),
    Function("swriter", "InsertEndnote", ("words",), step("endnote", "words"), "an endnote right after them, whose text is at the very end of the document, says: {value}", written("comments"), "the words of the endnote", 4, 0.5, typed=True),
    Function("swriter", "InsertPageHeader", ("whole text",), step("header", "words"), "every page has a header that says: {value}", written("headings"), "the words of the header", 4, 1, typed=True),
    Function("swriter", "InsertPageFooter", ("whole text",), step("footer", "words"), "every page has a footer that says: {value}", written("headings"), "the words of the footer", 4, 1, typed=True),
    Function("swriter", "InsertPageNumberField", ("whole text",), step("page number"), "every page has its number at the bottom, in the footer", clicks=5, weight=1.5),
    Function("swriter", "InsertBookmark", ("heading",), step("bookmark", "to"), "there is a bookmark on it that is called “{value}”", written("tabs"), "the name of the bookmark", 4, 0.8, typed=True),
    Function("swriter", "FormatColumns", ("whole text",), step("columns", "count"), "the text runs in {value} columns next to each other on the page", among(2, 2, 3), "the number of columns", 4, 1.5),
    Function("swriter", "InsertTable", ("end of a paragraph",), lambda at, v: [{"at": at, "command": "InsertTable", "args": {"Columns": int(v["columns"]), "Rows": int(v["rows"])}}], "a new empty table with {columns} columns and {rows} rows stands right after it",
             lambda rng, known, file, place: {"columns": rng.randint(2, 6), "rows": rng.randint(2, 8)}, "such as “3 columns, 5 rows”", 4),
    Function("swriter", "InsertRowsBefore", ("table row",), run("InsertRowsBefore"), "there is a new empty row right above it"),
    Function("swriter", "InsertRowsAfter", ("table row",), run("InsertRowsAfter"), "there is a new empty row right below it"),
    Function("swriter", "InsertColumnsBefore", ("table column",), run("InsertColumnsBefore"), "there is a new empty column right in front of it, on its left"),
    Function("swriter", "InsertColumnsAfter", ("table column",), run("InsertColumnsAfter"), "there is a new empty column right after it, on its right"),
    Function("swriter", "DeleteRows", ("table row",), run("DeleteRows"), "it is gone from the table", weight=1.5),
    Function("swriter", "DeleteColumns", ("table column",), run("DeleteColumns"), "it is gone from the table"),
    Function("swriter", "MergeCells", ("cells of a table",), run("MergeCells"), "they are one single cell", clicks=2, weight=1.5),
    Function("swriter", "SetRowHeight", ("table row",), lambda at, v: [{"at": at, "name": "row height", "args": {"height": hundredths(v)}}], "it is {value} high", length(0), "the height as in “0.5 inches” or “2 cm”", 5, 0.8),
    Function("swriter", "HeadingRowsRepeat", ("whole table",), run("HeadingRowsRepeat"), "its first row comes again at the top of the next page if the table goes on there", clicks=2, weight=0.4),
    Function("swriter", "AutoFormat", ("whole table",), step("table style", "to"), "it has the table style {value}", among(*TABLE_STYLES), f"one of {', '.join(TABLE_STYLES)}", 4, 1),
    Function("swriter", "DeleteTable", ("whole table",), run("DeleteTable"), "it is gone from the document"),
    Function("swriter", "Heading2ParaStyle", ("heading",), style("Heading 2"), "it has the style Heading 2", weight=1.5),
    Function("swriter", "Heading3ParaStyle", ("heading",), style("Heading 3"), "it has the style Heading 3"),
    Function("swriter", "TextBodyParaStyle", ("heading",), style("Text body"), "it has the style for ordinary text and is no heading any more", clicks=2, weight=0.7),
    Function("swriter", "PreformattedParaStyle", ("paragraph",), style("Preformatted Text"), "it has the style for preformatted text", clicks=2, weight=0.4),
    Function("swriter", "EmphasisCharStyle", ("words",), styled("Emphasis"), "they have the character style Emphasis", clicks=2, weight=0.5),
    Function("swriter", "StrongEmphasisCharStyle", ("words",), styled("Strong Emphasis"), "they have the character style Strong Emphasis", clicks=2, weight=0.5),
    Function("swriter", "SourceCharStyle", ("words",), styled("Source Text"), "they have the character style Source Text", clicks=2),
    Function("swriter", "NumberListStyle", ("bulleted list",), run("StyleApply", Style="Numbering 123", FamilyName="NumberingStyles"), "it has the list style “Numbering 123”", clicks=3),
    Function("swriter", "QuoteParaStyle", ("paragraph", "some paragraphs"), style("Quotations"), "it has the style for quotations", clicks=3),
    Function("swriter", "SubtitleParaStyle", ("paragraph",), style("Subtitle"), "it has the style for a subtitle", clicks=2, weight=0.5),
    Function("swriter", "PageDialog", ("whole text",), lambda at, v: [{"at": at, "name": "page", "args": PAGES[v]}], "the pages have this set: {value}", among(*PAGES), f"one of {', '.join(PAGES)}", 5, 1.5),
    Function("swriter", "SearchDialog", ("whole text",), lambda at, v: [{"at": at, "name": "replace", "args": v}], "everywhere in the document “{find}” is replaced by “{replace}”", replaced, "such as “old word -> new word”", 6, 2),
]

SHAPES = ("slide title", "slide body")
SHAPE_BOXES = ("slide title box", "slide body box")
IMPRESS = [
    Function("simpress", "Bold", SHAPES, run("Bold"), "the letters are bold", weight=2, **LOOKS),
    Function("simpress", "Italic", SHAPES, run("Italic"), "the letters are italic", **LOOKS),
    Function("simpress", "UnderlineSingle", ("slide title",), run("UnderlineSingle"), "the letters are underlined", **LOOKS),
    Function("simpress", "UnderlineDouble", ("slide title",), run("UnderlineDouble"), "the letters are underlined with two lines", clicks=3, weight=0.5, looks=True),
    Function("simpress", "Strikeout", SHAPES, run("Strikeout"), "the letters are crossed out", weight=0.8, **LOOKS),
    Function("simpress", "ChangeCaseToUpper", SHAPES, run("ChangeCaseToUpper"), "the text is all in capital letters", clicks=3, weight=0.7),
    Function("simpress", "ChangeCaseToLower", ("slide title",), run("ChangeCaseToLower"), "the text is all in small letters, without any capitals", clicks=3, weight=0.4),
    Function("simpress", "ChangeCaseToTitleCase", SHAPES, run("ChangeCaseToTitleCase"), "every word begins with a capital letter", clicks=3, weight=1),
    Function("simpress", "ChangeCaseToSentenceCase", ("slide title",), run("ChangeCaseToSentenceCase"), "only the first word begins with a capital letter, all other letters are small", clicks=3),
    Function("simpress", "SpacePara15", ("slide body",), run("SpacePara15"), "the line spacing is one and a half", clicks=3, weight=1, looks=True),
    Function("simpress", "SpacePara2", ("slide body",), run("SpacePara2"), "the line spacing is double", clicks=3, weight=0.8, looks=True),
    Function("simpress", "LeftPara", ("slide title",), run("LeftPara"), "the text is aligned with the left edge of its box", **LOOKS),
    Function("simpress", "CenterPara", ("slide body",), run("CenterPara"), "the text is centered inside its box", weight=1.5, **LOOKS),
    Function("simpress", "RightPara", SHAPES, run("RightPara"), "the text is aligned with the right edge of its box", **LOOKS),
    Function("simpress", "JustifyPara", ("slide body",), run("JustifyPara"), "the lines of the text are even on both sides, left and right", clicks=3, weight=1, looks=True),
    Function("simpress", "FillShadow", SHAPES, run("FillShadow"), "the box has a shadow, and not only its letters", clicks=3, weight=0.7, looks=True),
    Function("simpress", "ObjectAlignLeft", ("slide body box",), run("ObjectAlignLeft"), "the box is moved to the left edge of the slide", clicks=3, weight=1),
    Function("simpress", "ObjectAlignRight", SHAPE_BOXES, run("ObjectAlignRight"), "the box is moved to the right edge of the slide", clicks=3, weight=0.7),
    Function("simpress", "AlignUp", SHAPE_BOXES, run("AlignUp"), "the box is moved to the upper edge of the slide", clicks=3, weight=0.7),
    Function("simpress", "AlignMiddle", SHAPE_BOXES, run("AlignMiddle"), "the box is moved up or down to the middle of the slide", clicks=3, weight=0.7),
    Function("simpress", "Backward", ("slide body box",), run("Backward"), "the box is one layer further back, behind the box that it was in front of", clicks=3),
    Function("simpress", "DefaultNumbering", ("slide body",), run("DefaultNumbering"), "the points are numbered", clicks=1, weight=1.5),
    *letters("simpress", "FontDialog", SHAPES, 1.3),
    Function("simpress", "FormatArea", SHAPES, lambda at, v: [{"at": at, "name": "fill", "args": {"color": COLORS[v]}}], "the box behind the text is filled with {value}", among(*COLORS), f"one of {', '.join(COLORS)}", 3, 1.5, looks=True),
    Function("simpress", "InsertGraphic", ("slide",), picture, "the picture “{name}” from the folder “{folder}” is on it", a_picture, "the name of the picture", 5, 4),
    Function("simpress", "InsertSlide", ("slide",), run("InsertPage"), "a new empty slide comes right after it", clicks=1, weight=1.5),
    Function("simpress", "DuplicateSlide", ("slide",), step("duplicate slide"), "it is there twice, the copy right after it", weight=1.5),
    Function("simpress", "DeleteSlide", ("slide",), step("delete slide"), "it is deleted", weight=2),
    Function("simpress", "HideSlide", ("slide",), run("HideSlide"), "it is hidden, so it is skipped when the slides are shown", weight=1.5),
    Function("simpress", "MoveSlideFirst", ("later slide",), run("MovePageFirst"), "it is the first slide", clicks=3),
    Function("simpress", "MoveSlideLast", ("slide",), run("MovePageLast"), "it is the last slide", clicks=3, weight=1.5),
    Function("simpress", "MoveSlideUp", ("later slide",), run("MovePageUp"), "it comes one place earlier", clicks=1),
    Function("simpress", "MoveSlideDown", ("slide",), run("MovePageDown"), "it comes one place later", clicks=1),
    Function("simpress", "ExpandPage", ("slide",), run("ExpandPage"), "it is gone, and every one of its points has become the title of a slide of its own", clicks=2),
    Function("simpress", "SummaryPage", ("slide",), run("SummaryPage"), "there is a new slide at the very end that sums up: it lists the titles of all slides from this one on", clicks=2),
    Function("simpress", "DisplayMasterBackground", ("slide",), run("DisplayMasterBackground"), "it no longer shows the background of the master slide", clicks=2),
    Function("simpress", "DisplayMasterObjects", ("slide",), run("DisplayMasterObjects"), "it no longer shows the objects of the master slide", clicks=2),
    Function("simpress", "SlideSetup", ("slide",), lambda at, v: [{"at": at, "name": "background", "args": {"color": COLORS[v]}}], "the background of the slide is {value}", among(*COLORS), f"one of {', '.join(COLORS)}", 6, 1.5),
    Function("simpress", "HeaderAndFooter number", ("all slides",), step("slide numbers"), "every slide shows its number", clicks=4, weight=1.5),
    Function("simpress", "HeaderAndFooter footer", ("all slides",), step("slide footer", "words"), "every slide has a footer at the bottom that says: {value}", written("headings"), "the words of the footer", 5, 1.2, typed=True),
    Function("simpress", "InsertTable", ("slide",), lambda at, v: [{"at": at, "name": "table", "args": {"rows": int(v["rows"]), "columns": int(v["columns"])}}], "there is a new empty table with {columns} columns and {rows} rows on it",
             lambda rng, known, file, place: {"columns": rng.randint(2, 6), "rows": rng.randint(2, 6)}, "such as “3 columns, 5 rows”", 5),
    Function("simpress", "AssignLayout", ("slide",), lambda at, v: [{"at": at, "command": "AssignLayout", "args": {"WhatLayout": LAYOUTS[v]}}], "it has the layout with {value}", among(*(x for x in LAYOUTS if x != NOT_ALIKE)), f"one of {', '.join(LAYOUTS)}", 1),
    Function("simpress", "SearchDialog", ("all slides",), lambda at, v: [{"at": at, "name": "replace", "args": v}], "everywhere on the slides “{find}” is replaced by “{replace}”", replaced, "such as “old word -> new word”", 6, 1.5),
]


def another(rng: random.Random, known: Row, file: Row, place: Place) -> Row | None:
    """What somebody may write over what stands in a table: a number of about that size, another word of the column, or a day not far from that one."""
    t = next(t for t in file["tabs"] if t["name"] == place["at"][0]["sheet"])
    letters, row = re.match(r"([A-Z]+)(\d+)", place["at"][0]["cells"]).groups()
    there = {letter(c): [r[c] for r in t["rows"]] for c in range(len(t["headings"]))}.get(letters, [])
    n = int(row) - t["top"] - 1
    now = there[n] if 0 <= n < len(there) else ""
    if isinstance(now, int | float):
        some = [v for v in (round(now * rng.uniform(0.45, 1.7), len(str(now).partition(".")[2]) or None) for _ in range(20)) if v not in there]
        return {"value": some[0], "named": f"the number {some[0]}"} if some else None
    if re.fullmatch(r"\d{4}-\d\d-\d\d", now):
        day = str(date.fromisoformat(now) + timedelta(days=rng.choice((-1, 1)) * rng.randint(3, 25)))
        return {"value": day, "named": f"the date {day}", "day": True}
    words = sorted({w for w in there if isinstance(w, str) and re.match(r"[^\d\s].{0,23}$", w)} - {now}) if now else []
    return {"value": (word := rng.choice(words)), "named": f"“{word}”"} if words else None


# To take away what something looks like, and to write into a cell that may hold something already. They have no places, because only the pairs of either.py ask for them.
AWAY = [
    *(Function(app, f"no {id}", (), run(command, **args), so, looks=True) for app in ("scalc", "swriter", "simpress") for id, command, args, so in (
        ("Bold", "Bold", {"Bold": False}, "the letters are not bold any more"),
        ("Italic", "Italic", {"Italic": False}, "the letters are upright again and not slanting"),
        ("UnderlineSingle", "UnderlineNone", {}, "the letters are not underlined any more"),
        ("Strikeout", "Strikeout", {}, "the letters are not crossed out any more"),
    )),
    Function("scalc", "no CommonAlignHorizontalCenter", (), lambda at, v: run("CommonAlignHorizontalCenter" if v else "CommonAlignLeft")(at, v), "the text is at the left edge of the cells", looks=True),
    Function("swriter", "no CommonAlignHorizontalCenter", (), run("CommonAlignLeft"), "it is at the left edge of the page", looks=True),
    Function("scalc", "no FormatCellDialog background", (), run("BackgroundColor", BackgroundColor=-1), "the cells have no color behind them any more", looks=True),
    *letters("swriter", "FontDialog", (), 1),
    Function("scalc", "write", (), lambda at, v: [{"at": at, "name": "typed", "args": {"words": v["value"]}} if v.get("day") else {"at": at, "name": "value", "args": {"value": v["value"]}}], "it holds {named}", another, "the number or the words that stand there afterwards", 3),
]

def does(function: Function, value: Any) -> str:
    return function.does.format(**value) if isinstance(value, dict) else function.does.format(value=value)


def cut(text: Any, most: int = 60) -> str:
    text = str(text)
    return text if len(text) <= most else (text[:most].rsplit(" ", 1)[0] if " " in text[:most] else text[:most]) + " ..."


def chinese(text: str) -> bool:
    return any(ord(c) > 0x2E80 for c in text)


def in_people_s_order(values: list[Any]) -> bool:
    """Whether LibreOffice sorts these values the way people would: it puts October before September, 10 of 12 before 9 of 12, and 1/4 before 1/8."""
    words = {v for v in values if isinstance(v, str) and v}
    if any(re.match(rf"({'|'.join((*spoken.MONTHS, *spoken.DAYS['en']))})\b|周[一二三四五六日]|星期", w) for w in words) or len({w.split("/")[1] for w in words if re.fullmatch(r"\d+/\d+", w)}) > 1:
        return False
    natural = lambda w: [(0, int(x), "") if x.isdecimal() else (1, 0, x.casefold()) for x in re.findall(r"\d+|\D+", w)]
    return sorted(words, key=str.casefold) == sorted(words, key=natural)


def sayable(text: Any) -> bool:
    """Whether somebody can say this name, and whoever hears it finds it on the screen. In files from elsewhere that is not so for many."""
    text = str(text)
    if chinese(text):
        return bool(re.fullmatch(r"[\u4e00-\u9fffA-Za-z\d、·]{2,18}", text))
    return len(text) < 50 and bool(re.fullmatch(r"(19|20)\d\d|[A-Za-z][A-Za-z'’&-]+( ([A-Za-z'’&-]+|\d{1,2})){0,6}", text)) and not re.search(r"[a-z][A-Z]", text)


# What stands in brackets behind the name of a column, such as （元/千克）, or a unit without them, such as the g in 称重g and the TWh in Coal - TWh. Nobody reads it out.
UNIT = re.compile(r"(?:(?P<open>\s*[（(\[【])|(?<=[\u4e00-\u9fff])(?=(?:[mkμ]?g|m[lL]|[ckm]?m[23²³]?|ha)$)|(?<=[a-z])\s(?:[-–]\s)?(?=(?:[ckm]m|[ckm]?m[23²³]|kg|ml|[kMGT]Wh?)$))(?P<unit>[^（()）\[\]【】]*)(?(open)[)）\]】]\s*)$")


# These say that something stands in a column, but not what.
SAYS_NOTHING = re.compile(r"(values?|data|figures?|numbers?|results?|数值|数据|值|指标值|结果)", re.IGNORECASE)


def heard(headings: list[Any]) -> list[bool]:
    """Which columns of a file from elsewhere have a name that can be said, without its unit, tells what is in it, and means no other one."""
    plain = [UNIT.sub("", str(h)) for h in headings]
    return [sayable(h) and not SAYS_NOTHING.fullmatch(h) and plain.count(h) == 1 for h in plain]


def without_number(heading: str) -> str:
    """Nobody reads out the number of a chapter."""
    return re.sub(r"^\s*([（(]?[一二三四五六七八九十\d]+[）)、.．]\s*|[\d.]+\s+|第[一二三四五六七八九十\d]+[章节]\s*)+", "", heading).strip()


def words_of(texts: Iterable[str]) -> list[str]:
    return [w for t in texts for w in (re.split(r"[，。；：、！？\s“”（）]+", t) if chinese(t) else re.findall(r"[A-Za-z][A-Za-z'-]+", t))]


def repeated(words: list[str], texts: list[str]) -> list[str]:
    """Words that stand there two to fifteen times and never as a part of others, because a search finds those too and minds no capitals."""
    whole = "\n".join(texts).casefold()
    return sorted(w for w, n in Counter(words).items() if 2 <= n <= 15 and not re.search(r"\d", w) and len(w) >= (2 if chinese(w) else 4) and whole.count(w.casefold()) == n)


def spread(some: list[int], most: int) -> list[int]:
    return some if len(some) <= most else [some[i * len(some) // most] for i in range(most)]


# The headings of numbers that count nothing.
ONLY_NAMES = re.compile(
    r"\b(date|year|extension|ext|phone|id|code|zip|rank|serial|latitude|longitude|lat|lon|direction|bearing|azimuth|sorting|type|flag)\b|\b(number|no)\.?$|^(quarter|month|week|day|hour|time|round|block)$|\b[uv][- ]?(wind|component)\b"
    r"|日期|年份|年度|编号|电话|分机|号码|工号|单号|页码|邮编|经度|纬度|坐标|风向|[uv]风|方位|代码|编码|排名|类型|号\d*$|^([年月日时旬]|月份|季度|周次|区组)$",
    re.IGNORECASE,
)


def counts(head: str, values: list[Any]) -> bool:
    """Whether numbers say how many or how much, and not which one, such as years, dates like 20270301 and telephone numbers."""
    return not ONLY_NAMES.search(head) and not any(all(low <= v <= high and v == int(v) for v in values) for low, high in ((1900, 2100), (19000101, 21001231)))


def numeric(values: list[Any]) -> bool:
    """Whether these are numbers, with a few cells among them that are still empty."""
    full = [v for v in values if v != ""]
    return bool(full) and all(isinstance(v, int | float) for v in full) and len(values) - len(full) <= GAPS * len(values)


def calc_places(file: Row) -> list[Place]:
    own = "source" not in file
    out: list[Place] = [{"kind": "tabs", "at": [{"sheet": file["tabs"][0]["name"]}], "says": "the tabs of the file", "holds": ", ".join(t["name"] for t in file["tabs"])}]
    for t in file["tabs"]:
        name, top, heads, rows, below = t["name"], t["top"], t["headings"], t["rows"], t.get("below", [])
        # The row with the totals, if it comes right after the table and not after an empty row.
        total = below[0][0] if below else ""
        first, last, end = top + 1, top + len(rows), letter(len(heads) - 1)
        often = Counter(str(row[0]) for row in rows)
        # In a long table a few of the rows and cells are enough to pick from. In a diary the same names come again and again.
        named = [] if t.get("diary") else spread([r for r, row in enumerate(rows, first) if own or often[str(row[0])] == 1 and sayable(row[0])], len(rows) if own else 60)
        said = [True] * len(heads) if own else heard(heads)
        columns = [[row[c] for row in rows] for c in range(len(heads))]
        number = [bool(c) and said[c] and numeric(values) for c, values in enumerate(columns)]

        def place(kind: str, at: list[Row], says: str, holds: str = "", **more: Any) -> None:
            out.append({"kind": kind, "at": [{"sheet": name} | a for a in at], "says": f"{says} the tab “{name}”", "holds": holds} | more)

        def called(r: int) -> str:
            """A row by its name if it has one of its own, and by its number far down in a long table."""
            return f"row {r}, “{rows[r - first][0]}”," if r in named and often[str(rows[r - first][0])] == 1 else f"row {r}"

        place("tab", [{}], "", ", ".join(heads))
        place("table", [{"cells": f"A{top}:{end}{last}"}], "the whole table in", ", ".join(heads))
        long = len(rows) > 12
        if long:
            texts = [v for row in rows for v in row if isinstance(v, str) and not v[:4].isdigit()]
            place("list", [{"cells": f"A{first}"}], "", ", ".join(heads), repeated=[w for w in repeated(texts, texts) if own or sayable(w)])
        if top > 1:
            place("headings and above", [{"cells": f"A{first}"}, {"rows": [first, first]}], f"row {top} with the headings and the {top - 1} rows above it in", ", ".join(heads))
        place("header", [{"cells": f"A{top}:{end}{top}"}, {"rows": [top, top]}], f"row {top} with the headings in", ", ".join(heads))
        if t["title"]:
            place("title", [{"cells": "A1"}, {"cells": f"A1:{end}1"}, {"rows": [1, 1]}], "cell A1, the title above the table in", t["title"])
            place("title row", [{"cells": f"A1:{end}1"}], f"the cells A1 to {end}1 with the title above the table in", t["title"])
        for c, head in enumerate(heads):
            if not said[c]:
                continue
            col, values = letter(c), columns[c]
            spans = [{"columns": [col, col]}, *({"cells": f"{col}{a}:{col}{b}"} for b in dict.fromkeys((last, last + len(below))) for a in (top, first))]
            some, shown = f"column {col}, “{head}”, in", ", ".join(cut(v, 24) for v in values[:4]) + ", ..."
            place("column", spans, some, shown)
            full = [v for v in values if v != ""]
            if number[c]:
                place("numbers", spans, some, shown)
                if max(full) >= 1000 and counts(str(head), full):
                    place("large numbers", spans, some, shown)
                if 0 <= min(full) and max(full) <= 1 and any(v % 1 for v in full):
                    place("fractions", spans, some, shown)
            for r in range(first + 2, last - 6, 9):
                n = r + 3 + (r + c) % 3
                if r not in named or n not in named:
                    continue
                if "" != values[r - first] and len({*values[r - first : n - first + 1]}) > 1:
                    place("cells below each other", [{"cells": f"{col}{r}:{col}{n}"}], f"the cells {col}{r} to {col}{n}, column “{head}” from the row “{rows[r - first][0]}” down to the row “{rows[n - first][0]}”, in", cut(values[r - first]))
            if len(rows) > LONG:
                for part in (0.2, 0.45, 0.65):
                    r = min(first + int(len(rows) * part) + 2 * c, last - 8)
                    for kind in ("rest of a column", *(("rest of the numbers",) if number[c] else ())):
                        place(kind, [{"cells": f"{col}{r}:{col}{last}"}], f"the cells {col}{r} to {col}{last}, which is the column “{head}” from {called(r)} down to the last row {f'before “{total}”' if total else 'of the table'}, in", cut(values[r - first]))
            if long and len({*values}) > 3 and in_people_s_order(values):
                place("sorted column", [{"cells": f"{col}{first}"}, {"cells": f"{col}{top}"}, {"cells": f"{col}{last}"}], some, shown)
            if len(full) < len(values):
                place("notes", [{"cells": f"{col}{first}:{col}{last}"}], f"the cells under the heading “{head}”, {col}{first} to {col}{last}, in", shown)
                empty = [f"{col}{r}" for r, v in enumerate(values, first) if v == ""]
                if 2 <= len(empty) <= 5 and full and int(empty[-1].removeprefix(col)) <= FAR_DOWN:
                    numbers, words = all(isinstance(v, int | float) for v in full), sorted({v for v in full if isinstance(v, str) and (own or sayable(v))})
                    place("empty cells", [{"cells": empty[0]}], f"the {len(empty)} cells under the heading “{head}” in which nothing stands yet, {', '.join(empty)}, in", shown, empty=empty, numbers=numbers, words=words if len(words) <= 6 else [])
            if number[c] and all(row[c] == "" for row in below):
                where = f"the empty cell in the row “{total}” at the end of the table, under the column “{head}”, in" if total else f"the empty cell right under the column “{head}” in"
                place("under a column", [{"cells": f"{col}{last + 1}"}], where, shown, column=c)
        for a in range(1, len(heads)):
            for b in range(a + 1, min(a + 4, len(heads))):
                if not all(said[a : b + 1]):
                    break
                x, y = letter(a), letter(b)
                kinds = lambda name: (name, *((f"{name} {'with' if name == 'some columns' else 'of'} numbers",) if all(number[a : b + 1]) else ()))
                for kind in kinds("some columns"):
                    place(kind, [{"columns": [x, y]}, {"cells": f"{x}{top}:{y}{last}"}, {"cells": f"{x}{first}:{y}{last}"}], f"the {b - a + 1} columns {x} to {y}, from “{heads[a]}” to “{heads[b]}”, in", ", ".join(heads[a : b + 1]))
                if len(rows) >= 10:
                    many = 3 + (5 * a + 3 * b) % 14
                    r = first + 1 + (17 * a + 7 * b) % max(1, len(rows) - many - 2)
                    if (n := r + many - 1) < last and (t.get("diary") or r in named and n in named):
                        for kind in kinds("block"):
                            place(kind, [{"cells": f"{x}{r}:{y}{n}"}], f"the cells {x}{r} to {y}{n}, which are the columns “{heads[a]}” to “{heads[b]}” from {called(r)} down to {called(n)} in", " | ".join(cut(v, 24) for v in rows[r - first][a : b + 1]))
        def without(kinds: tuple[str, ...], parts: list[list[Row]], says: str, holds: str) -> None:
            for kind in kinds:
                out.append(all_but([[{"sheet": name} | a for a in at] for at in parts], kind, f"{says} the tab “{name}”", holds))

        if len(heads) > 3 and len(rows) > 3:
            for c, head in enumerate(heads):
                if said[c]:
                    sides = [[{"columns": [a, b]}, {"cells": f"{a}{top}:{b}{last}"}, {"cells": f"{a}{first}:{b}{last}"}, *[{"cells": f"{a}{top}:{b}{last + len(below)}"}] * bool(below)] for a, b in ((letter(x), letter(y)) for x, y in ((0, c - 1), (c + 1, len(heads) - 1)) if x <= y)]
                    others = [n for x, n in enumerate(number) if x != c]
                    without(("some columns", *(("some columns with numbers",) if all(others) else ())), sides, f"all columns except column {letter(c)}, “{head}”, in", ", ".join(heads))
            # Not the first one, because nobody could say then whether the headings are meant too.
            near = [r for r in named if first < r <= FAR_DOWN]
            for r in spread(near, 6) if not below else ():
                upper = [{"rows": [first, r - 1]}, {"cells": f"A{first}:{end}{r - 1}"}, {"rows": [top, r - 1]}, {"cells": f"A{top}:{end}{r - 1}"}, *[{"rows": [1, r - 1]}] * (top > 1)]
                lower = ([{"rows": [r + 1, last]}, {"cells": f"A{r + 1}:{end}{last}"}] * 3)[: len(upper)]
                without(("some rows",), [upper] + [lower] * (r < last), f"all rows under the headings except row {r}, “{rows[r - first][0]}”, in", ", ".join(heads))
            if total:
                without(("some rows",), [[{"rows": [first, last]}, {"cells": f"A{first}:{end}{last}"}, {"rows": [top, last]}, *[{"rows": [1, last]}] * (top > 1)]], f"all rows under the headings except the last one, “{total}”, in", ", ".join(heads))
            for c, head in enumerate(heads):
                if c and said[c] and near:
                    col, r = letter(c), near[(7 * c + 1) % len(near)]
                    # The row with the totals may belong to it or not, and so may the heading.
                    ends = [last, *[last + len(below)] * any(row[c] != "" for row in below)]
                    sides = [[{"cells": f"{col}{a}:{col}{r - 1}"} for a in (first, top) for _ in ends]] + [[{"cells": f"{col}{r + 1}:{col}{b}"} for _ in range(2) for b in ends]] * (r < last)
                    without(("block", *(("block of numbers",) if number[c] else ())), sides, f"all cells in column {col}, “{head}”, except the one in row {r}, “{rows[r - first][0]}”, in", ", ".join(cut(v, 24) for v in columns[c][:4]) + ", ...")
        for c in (c for c in range(1, len(heads)) if number[c] and "" not in columns[c]):
            labels = columns[c - 1]
            if said[c - 1] and not number[c - 1] and "" not in labels and len({*labels}) == len(labels) <= 20:
                a, b = letter(c - 1), letter(c)
                place("chart columns", [{"cells": f"{a}{top}:{b}{last}"}], f"the columns {a} and {b}, “{heads[c - 1]}” and “{heads[c]}”, with their headings, rows {top} to {last}, in", ", ".join(cut(v, 24) for v in labels[:4]) + ", ...")
        groups = [heads[c] for c in range(len(heads)) if said[c] and not number[c] and "" not in columns[c] and 2 <= len({*columns[c]}) <= min(12, len(rows) // 2)]
        if groups and any(number) and len(rows) >= 8:
            place("pivot source", [{"cells": f"A{top}:{end}{last}"}], "the whole table in", ", ".join(heads), groups=groups, numbers=[heads[c] for c in range(len(heads)) if number[c]])
        free = len(heads)
        for r in range(top, top + 3):
            place("beside the table", [{"cells": f"{letter(free + 1)}{r}"}], f"the empty cell {letter(free + 1)}{r}, to the right of the table, in", ", ".join(heads))
        # Whether the row with the totals gets one as well is left open.
        place("new column", [{"cells": f"{letter(free)}{first}:{letter(free)}{n}"} for n in dict.fromkeys((last, last + len(below) * bool(total)))], "the first empty column to the right of the table in", ", ".join(heads))
        if len(rows) > 3 and in_time([row[0] for row in rows]):
            place("new column from the second row on", [{"cells": f"{letter(free)}{first + 1}:{letter(free)}{last}"}], "the first empty column to the right of the table in", ", ".join(heads))
        for cell, code in t.get("codes", {}).items():
            c, row = ord(cell[0]) - 65, rows[int(cell[1:]) - first]
            place("cell for a code", [{"cells": cell}], f"the empty cell {cell}, column “{heads[c]}” of the row “{row[0]}”, in", ", ".join(cut(r[c]) for r in rows[:4]), code=code)
        for cell, corrected in t.get("corrected", {}).items():
            c, row = ord(cell[0]) - 65, rows[int(cell[1:]) - first]
            if completed(corrected["value"], [heads[c], *columns[c]]):
                continue
            place("corrected cell", [{"cells": cell}], f"cell {cell}, column “{heads[c]}” of the row “{row[0]}”, in", cut(row[c]), corrected=corrected)
        for r in named:
            row = rows[r - first]
            holds = " | ".join(cut(v, 24) for v in row)
            n = r + 2 + (r * 7) % 6
            if n in named and n <= last:
                place("some rows", [{"rows": [r, n]}, {"cells": f"A{r}:{end}{n}"}], f"the {n - r + 1} rows {r} to {n}, from “{row[0]}” down to “{rows[n - first][0]}”, in", holds)
            place("row", [{"rows": [r, r]}, {"cells": f"A{r}:{end}{r}"}], f"row {r}, “{row[0]}”, in", holds)
            if r + 1 in named:
                place("two rows", [{"rows": [r, r + 1]}, {"cells": f"A{r}:{end}{r + 1}"}], f"rows {r} and {r + 1}, “{row[0]}” and “{rows[r - first + 1][0]}”, in", holds)
            for c, v in enumerate(row):
                if not blank(v) and said[c] and (own or c < 8):
                    place("cell", [{"cells": f"{letter(c)}{r}"}], f"cell {letter(c)}{r}, column “{heads[c]}” of the row “{row[0]}”, in", cut(v))
    return without_people(file, out)


def blank(value: Any) -> bool:
    """Whether nobody sees anything there."""
    return isinstance(value, str) and not value.strip()


def all_but(parts: list[list[Row]], kind: str, says: str, holds: str) -> Place:
    """All of something but one. If that one is in the middle, there is a place before it, and `rest` is the one after it. `at` lists the ways to point at it for both of them in the same order."""
    first, *rest = [{"kind": kind, "at": at, "says": says, "holds": holds, "but": True} for at in parts]
    return first | ({"rest": rest[0] | {"after": True}} if rest else {})


def month(words: Any) -> int:
    """The number of a month such as “March 2027”, “2027-03” or “三月”, and 0 for anything else."""
    low = str(words).casefold()
    if m := re.fullmatch(r"\d{4}[-/年](\d{1,2})月?|(\d{1,2})月", low):
        return int(m[1] or m[2])
    if m := re.fullmatch("([一二三四五六七八九]|十[一二]?)月", low):
        return 10 * (m[1][0] == "十") + "一二三四五六七八九".find(m[1][-1]) + 1
    m = re.fullmatch(r"([a-z]{3,9})\.?( \d{4})?", low)
    return next((n for n in range(1, 13) if m and calendar.month_name[n].casefold().startswith(m[1])), 0)


def year(words: Any) -> int:
    """The year that is all of a label, such as 2027 or “2027年”, and 0 for anything else."""
    return int(m[1]) if (m := re.fullmatch(r"\s*((?:19|20)\d\d)年?\s*", str(words))) else 0


def in_time(labels: list[Any]) -> bool:
    """Whether each row is the month or the year after the one before, so that people compare them."""
    months, years = [*map(month, labels)], [*map(year, labels)]
    steps = lambda some: {b - a for a, b in zip(some, some[1:])}
    return all(months) and {n % 12 for n in steps(months)} == {1} or all(years) and steps(years) == {1}


def without_people(file: Row, places: list[Place]) -> list[Place]:
    """In files from elsewhere no request may say the name of somebody."""
    if not (people := [n.casefold() for n in file.get("names", ())]):
        return places
    clean = lambda text: not any(n in text.casefold() for n in people)
    return [p | ({"repeated": [*filter(clean, p["repeated"])]} if "repeated" in p else {}) for p in places if clean(p["says"])]


SMALL_WORDS = frozenset("""a an and any are as at be been both but by can could did do does each either even every for from had has have he her here his how i if in into is it its just may me might more most must my no nor not of off on
once only onto or our out over own per shall she should so some such than that the their them then there these they this those though through to too under until up us very was we were what when where which while who whom whose why will with would yet you your""".split())
# With these a request says where something is.
WORDS_FOR_PLACES = frozenset("above after before behind below beside between bottom comment document end file final first footnote heading last line list next page paragraph part phrase second section sentence start table text third title top word words".split())


def phrases(text: str) -> list[str]:
    """Pieces of a paragraph that a person could point out, each of them only once in it."""
    if chinese(text):
        parts = [p for s in re.split(r"[，。；：、！？“”（）]", text) if 3 <= len(p := s.strip()) <= 14]
    else:
        words = text.split()
        pieces = [words[i : i + n] for i in range(len(words)) for n in (2, 3) if i + n <= len(words)]
        plain = lambda some: not any(w[-1] in ".,;:!?)" for w in some[:-1]) and all(w.casefold().strip(".,;:!?()'") not in SMALL_WORDS for w in (some[0], some[-1]))
        parts = [" ".join(p).strip(".,;:!?()") for p in pieces if plain(p)]
    return [p for p in dict.fromkeys(parts) if text.count(p) == 1 and len(p) > 2]


def around(first: int, left_out: int, last: int) -> list[list[Row]]:
    """The paragraphs before and after one of them."""
    return [[{"paragraphs": [a, b]}] for a, b in ((first, left_out - 1), (left_out + 1, last)) if a <= b]


def writer_places(file: Row) -> list[Place]:
    out: list[Place] = []
    blocks, own = file["blocks"], "source" not in file
    whole = "\n".join(str(b.get("words", "")) for b in blocks)
    # A part that begins with this heading, if it can be told from the others.
    called = lambda heading: heading if own else name if sayable(name := without_number(heading)) and whole.count(name) == 1 else ""

    def place(kind: str, at: list[Row], says: str, holds: str = "", **more: Any) -> None:
        out.append({"kind": kind, "at": at, "says": says, "holds": holds} | more)

    texts = [b["words"] for b in blocks if "words" in b] + [str(c) for b in blocks for row in b.get("table", ()) for c in row]
    place("whole text", [{"paragraphs": "all"}], "the whole document", next(t for t in texts if t), repeated=[w for w in repeated([w for t in texts for w in (phrases(t) if chinese(t) else words_of([t]))], texts) if own or sayable(w)])
    under, nth, n = "", 0, 0
    lost = False
    while n < len(blocks):
        b, one = blocks[n], [{"paragraphs": [n, n]}]
        part = f"in the part “{under}”" if under else "in the document"
        if b.get("other") or blank(b.get("words")):
            n += 1
            continue
        if "table" in b and (own or not lost and all(sayable(h) for h in b["table"][0]) and len(b["table"][0]) > 1):
            rows = b["table"]
            place("whole table", [{"table": 0, "cells": "A1"}], f"the table {part}", " | ".join(map(str, rows[0])))
            for r, row in enumerate(rows[1:], 2):
                if [x[:2] for x in rows].count(row[:2]) > 1:
                    continue
                place("table row", [{"table": 0, "cells": f"{letter(c)}{r}"} for c in range(len(row))], f"row {r} of the table {part}, “{', '.join(str(x) for x in row[:2] if x != '')}”", " | ".join(map(str, row)))
                place("cells of a table", [{"table": 0, "cells": f"A{r}:B{r}"}], f"the first two cells of row {r} of the table {part}, “{row[0]}” and “{row[1]}”", " | ".join(map(str, row)))
            for cell, corrected in b.get("corrected", {}).items():
                c, r = ord(cell[0]) - 65, int(cell[1:])
                place("corrected cell", [{"table": 0, "cells": cell}], f"the empty cell under “{rows[0][c]}” in row {r}, “{rows[r - 1][0]}”, of the table {part}", "", corrected=corrected)
            for c, head in enumerate(rows[0]):
                place("table column", [{"table": 0, "cells": f"{letter(c)}{r}"} for r in range(1, len(rows) + 1)], f"column {c + 1} of the table {part}, “{head}”")
        elif b.get("style") == "Title":
            place("title", one, "the title of the document", b["words"])
        elif "style" in b:
            under, nth = called(b["words"]) if b["style"].startswith("Heading") else "", 0
            lost = not under
            if not lost:
                place("heading", one, f"the heading “{under}”")
                if n > 3:
                    place("start of a heading", [{"paragraphs": [n, n], "cursor": "start"}], f"the part “{under}”")
                m = n
                while m + 1 < len(blocks) and blocks[m + 1].get("words", "").strip() and not {"style", "list", "other"} & blocks[m + 1].keys():
                    m += 1
                for size, which in ((m - n, f"all {m - n} paragraphs in"), (2, "the first two paragraphs in"), (3, "the first three paragraphs in")):
                    if 2 <= size <= min(8, m - n - (which[0] == "t")):
                        place("some paragraphs", [{"paragraphs": [n + 1, n + size]}], f"{which} the part “{under}”", blocks[n + 1]["words"])
                if 3 < m - n:
                    place("some paragraphs", [{"paragraphs": [m - 1, m]}], f"the last two paragraphs in the part “{under}”", blocks[m - 1]["words"])
                for left in range(n + 1, m + 1) if 3 <= m - n <= 8 else ():
                    out.append(all_but(around(n + 1, left, m), "some paragraphs", f"all paragraphs in the part “{under}” except {'the last one' if left == m else f'number {left - n}'}", blocks[n + 1]["words"]))
        elif lost or "table" in b:
            pass
        elif "list" in b:
            m = n
            while m + 1 < len(blocks) and "list" in blocks[m + 1]:
                m += 1
            points = [x["words"] for x in blocks[n : m + 1]]
            if len(points) > 1:
                place("bulleted list" if b["list"] == "bullets" else "numbered list", [{"paragraphs": [n, m]}], f"the whole list {part}", " / ".join(cut(p, 40) for p in points))
                for i in range(min(len(points), 6)) if len(points) > 2 else ():
                    out.append(all_but(around(n, n + i, m), "some paragraphs", f"all points of the list {part} except point {i + 1}, “{cut(points[i], 40)}”,", " / ".join(cut(p, 40) for p in points)))
                for i, p in enumerate(points[: len(points) if own else 9]):
                    for kind, there in (("upper point", i < len(points) - 1), ("lower point", i > 0)):
                        if there:
                            place(kind, [{"paragraphs": [n + i, n + i], "cursor": "start"}], f"point {i + 1} of the list {part}", p)
            n = m
        else:
            nth += 1
            which = f"paragraph {nth} {part}"
            # Nobody counts further than that.
            if own or nth <= 5:
                place("paragraph", one, which, b["words"])
                place("end of a paragraph", [{"paragraphs": [n, n], "cursor": "end"}], which, b["words"])
                some = [p for p in phrases(b["words"]) if own or sayable(p) and whole.count(p) == 1]
                for p in some if own else [] if b.get("mixed") else spread(some, 3):
                    place("words", [{"paragraphs": [n, n], "words": p}], f"the words “{p}” in {which}", b["words"])
        n += 1
    return without_people(file, out)


# How often a search may come across something that has to be found.
MOST_FOUND = 5


def found(file: Row, words: str) -> list[int]:
    """The blocks in which a search comes across these words, one after the other: inside other words too, and without minding capitals."""
    said = lambda b: [b["words"]] if "words" in b else [str(cell) for row in b.get("table", ()) for cell in row]
    return [n for n, b in enumerate(file["blocks"]) for x in said(b) for _ in range(x.casefold().count(words.casefold()))]


def standing(file: Row, words: str) -> list[int]:
    """The same for whoever reads the text, and only minds whole words."""
    if chinese(words):
        return found(file, words)
    said = lambda b: [b["words"]] if "words" in b else [str(cell) for row in b.get("table", ()) for cell in row]
    return [n for n, b in enumerate(file["blocks"]) for x in said(b) for _ in re.findall(rf"(?<!\w){re.escape(words)}(?!\w)", x, re.IGNORECASE)]


def few_words(file: Row, picked: Iterable[str]) -> list[Place]:
    """The paragraphs that can be told and in which some of these words stand. `found` says as what a search comes across them, and how often it finds something."""
    out: list[Place] = []
    own = "source" not in file
    for place in writer_places(file):
        if place["kind"] != "paragraph":
            continue
        [n, _], text = place["at"][0]["paragraphs"], place["holds"]
        for words in dict.fromkeys(w for w in picked if w in text and len(w) < 0.7 * len(text) and not re.search(r"\d", w)):
            places = found(file, words)
            if places.count(n) == 1 == standing(file, words).count(n) and len(places) <= MOST_FOUND and (own or sayable(words)):
                what = "word" if re.fullmatch(r"[^\W\d_]+", words) and not chinese(words) else "words"
                # A double click does not stop at a hyphen or an apostrophe.
                if what == "word" and (words.casefold() in SMALL_WORDS | WORDS_FOR_PLACES or re.search(rf"[-‑–'’]{words}\b|\b{words}[-‑–'’]", text)):
                    continue
                out.append({"kind": "words", "at": [{"paragraphs": [n, n], "words": words}], "says": f"the {what} “{words}” in {place['says']}", "holds": text, "found": [places.index(n) + 1, len(places)]})
    return without_people(file, out)


def impress_places(file: Row) -> list[Place]:
    slides = file["slides"]
    own = "source" not in file
    texts = [t for s in slides for t in (s["title"], *s.get("points", ()), *([s["subtitle"]] if "subtitle" in s else ()))]
    out: list[Place] = [{"kind": "all slides", "at": [{"slide": 0}], "says": "all slides", "holds": slides[0]["title"], "repeated": repeated([w for t in texts for w in (phrases(t) or [t] if chinese(t) else words_of([t]))], texts) if own else []}]
    for n, s in enumerate(slides):
        slide = f"slide {n + 1}" + (f", “{s['title']}”" if own or sayable(s["title"]) else "")
        holds = " / ".join(cut(p, 40) for p in s.get("points", [s.get("subtitle", "")]))
        out.append({"kind": "slide", "at": [{"slide": n}], "says": slide, "holds": holds})
        if n > 1:
            out.append({"kind": "later slide", "at": [{"slide": n}], "says": slide, "holds": holds})
        # Which of its boxes has the title is only known of our own slides.
        if not own:
            continue
        out.append({"kind": "slide title", "at": [{"slide": n, "shape": 0}], "says": f"the title of {slide}", "holds": s["title"]})
        out.append({"kind": "slide title box", "at": [{"slide": n, "shape": 0}], "says": f"the box with the title of {slide}", "holds": s["title"]})
        if n:
            out.append({"kind": "slide body box", "at": [{"slide": n, "shape": 1}], "says": f"the box with the text under the title of {slide}", "holds": holds})
            out.append({"kind": "slide body", "at": [{"slide": n, "shape": 1}], "says": f"the text under the title of {slide}", "holds": holds})
    return without_people(file, out)


PLACES = {"xlsx": calc_places, "docx": writer_places, "pptx": impress_places}
APPS = {"xlsx": "scalc", "docx": "swriter", "pptx": "simpress"}
