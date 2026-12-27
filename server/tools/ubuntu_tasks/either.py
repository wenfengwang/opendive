"""Pairs of tasks with the same request and the same screen but for one spot, so that only whoever looks at it knows what to do.

Both halves come from the contents of one person. The file with the spot is written twice in the same way, once as it is and once with
another number, another word, another look or nothing there. In the file manager a file has another name or is missing, and in the settings
something is set differently. Every half is a task of its own with a result of its own, and refuses what is right in the other one.

    decides     what: both have something else to do        where: both do the same in another place
                whether: only one has anything to do        copy: both write down what stands there

`by` is what the spot is: number, word, empty cell, look, list, switch or file.
"""

import json
import math
import os
import random
import re
import shutil
from collections import Counter
from collections.abc import Callable
from copy import copy, deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from task_maker import spoken
from task_maker.model import Model, listed, record, text

from . import home as files
from . import switches
from .compare import norm
from .contents import LANGUAGES
from .desk import Office, Window
from .files import letter
from .formulas import number_columns
from .functions import APPS, chinese, does, sayable
from .make import FUNCTIONS, SAY, SCREEN, SEEN, SOUNDS, SOURCES, Bad, Picker, answers, ask, by_person, column, computer, folders_of, misread, screen, senseless, slides_in, slip, unspoken

Row = dict[str, Any]
# How often a pair is of which kind. LibreOffice has about seven in ten of them.
KINDS: dict[str, float] = {
    "limit": 0.09, "status": 0.07, "cell look": 0.04, "table look": 0.06, "text look": 0.07, "slide look": 0.06, "kind of list": 0.04,
    "same number": 0.06, "most": 0.04, "gap": 0.03, "marked": 0.08, "marked text": 0.05, "missing": 0.04,
    "number again": 0.08, "word again": 0.06, "title again": 0.08,
    "switch": 0.06, "which switch": 0.06, "file there": 0.07, "which file": 0.06, "name of a file": 0.06,
}
# How often only one of the halves has anything to do, where both is possible.
ONE_SIDED = 0.3
# The rows and columns, and the lines of a text, that are on the screen at the start.
ROWS, COLUMNS, LINES = 34, 9, 22
ROUND = (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10)
CELL = ("Bold", "Italic", "UnderlineSingle", "Strikeout", "FormatCellDialog color", "FormatCellDialog background", "Delete", "InsertAnnotation")
ROW = ("Bold", "Italic", "Strikeout", "FormatCellDialog color", "FormatCellDialog background", "DeleteRows", "InsertRowsAfter", "InsertRowsBefore")
COLORED = ("FormatCellDialog color", "FormatCellDialog background")
COLORS_SAID = ("yellow", "orange", "red", "green", "blue", "purple")
# What can be seen of a place, and how it is said to be there or not.
LOOKS = {"Bold": ("in bold letters", "in letters that are not bold"), "Italic": ("in slanting letters", "in upright letters"), "UnderlineSingle": ("underlined", "not underlined"), "Strikeout": ("crossed out", "not crossed out"),
         "CommonAlignHorizontalCenter": ("in the middle", "not in the middle but at the left")}
# What is done with a place because of what it looks like, besides taking that away.
THEN = {"scalc": ("Bold", "Italic", "UnderlineSingle", "Strikeout", "FormatCellDialog color", "FormatCellDialog background"), "swriter": ("Italic", "UnderlineSingle", "Strikeout", "CommonAlignHorizontalCenter", "CommonAlignRight", "FontDialog color", "FontDialog size"),
        "simpress": ("Bold", "Italic", "FontDialog color", "FontDialog size")}
MARKS = {"yellow": "with a yellow background", "orange": "with an orange background", "green": "with a green background"}
# What somebody writes behind the name of a file.
NOTES = {"en": (("old", "new"), ("draft", "final"), ("v1", "v2"), ("2025", "2026")), "zh": (("旧版", "新版"), ("草稿", "定稿"), ("第一版", "第二版"), ("2025", "2026"))}
# Which pages of the settings show a switch without scrolling is known from looking at them.
IN_VIEW = {"Style", "Show Personal folder", "Auto-hide the Dock", "Panel mode", "Hot Corner", "Active Screen Edges", "Lock Screen Notifications", "Always Show Accessibility Menu", "High Contrast", "Large Text", "Enable Animations",
           "Files", "Terminal", "File History", "Automatically Delete Trash Content", "Automatically Delete Temporary Files", "Location", "Fractional Scaling"}


@dataclass
class Half:
    """What makes this half out of the file at hand, what the description says about it then, and what is right here."""

    now: str
    changes: list[Row]
    steps: list[Row] = field(default_factory=list)
    edit: Callable[[Row], None] | None = None
    looks: list[str] = field(default_factory=list)
    names: dict[str, str] = field(default_factory=dict)
    settings: Row = field(default_factory=dict)


@dataclass
class Case:
    """`notes` is what both models are told about the wish, and `hidden` what the request must not say."""

    kind: str
    decides: str
    by: str
    app: str
    notes: str
    rules: list[str]
    halves: list[Half]
    start: Row
    steps: int
    path: str = ""
    spot: Row = field(default_factory=dict)
    hidden: list[str] = field(default_factory=list)


def where_of(place: Row) -> tuple[int, int]:
    """The row and the column of a cell, as they are counted in the tables of the description."""
    letters, row = re.match(r"([A-Z]+)(\d+)", place["at"][0]["cells"]).groups()
    return int(row), column(letters)


def tab_of(file: Row, place: Row) -> Row:
    return next(t for t in file["tabs"] if t["name"] == place["at"][0]["sheet"])


def value_of(file: Row, place: Row) -> Any:
    t, (r, c) = tab_of(file, place), where_of(place)
    return t["rows"][r - t["top"] - 1][c]


def written(place: Row, value: Any) -> Row:
    return {"at": place["at"][0], "name": "value", "args": {"value": value}} if value != "" else {"at": place["at"][0], "command": "ClearContents", "args": {}}


def with_cells(sheet: str, cells: dict[tuple[int, int], Any]) -> Callable[[Row], None]:
    def edit(file: Row) -> None:
        t = next(t for t in file["tabs"] if t["name"] == sheet)
        for (r, c), value in cells.items():
            t["rows"][r - t["top"] - 1][c] = value

    return edit


def shown_number(value: float) -> str:
    return f"{value:,.10g}" if isinstance(value, float) else f"{value:,}"


class Maker:
    """Makes the cases for one person out of the places that a Picker knows."""

    def __init__(self, picker: Picker):
        self.picker, self.rng, self.known, self.lang = picker, picker.rng, picker.known, picker.known["lang"]

    def files_of(self, *kinds: str) -> list[str]:
        return sorted(p for p in self.picker.places if self.known["files"][p]["kind"] in kinds)

    def cells(self, fits: Callable[[Row, int, Any], bool]) -> tuple[str, Row]:
        """A cell that is on the screen at the start, and in whose tab nothing is added up."""
        found = []
        for path in self.files_of("xlsx"):
            file = self.known["files"][path]
            for p in self.picker.places[path]:
                if p["kind"] == "cell" and (rc := where_of(p))[0] <= ROWS and rc[1] < COLUMNS and not (t := tab_of(file, p)).get("below") and len(t["rows"]) >= 5 and rc[1] and fits(t, rc[1], value_of(file, p)):
                    found.append((path, p))
        if not found:
            raise Bad("no cell")
        # Every tab as often as the others, and in it every column.
        path, place = self.rng.choice([self.rng.choice(some) for some in grouped(found, lambda x: (x[0], x[1]["at"][0]["sheet"], where_of(x[1])[1]))])
        return path, place

    def row_of(self, path: str, place: Row) -> Row:
        r = where_of(place)[0]
        return next((p for p in self.picker.places[path] if p["kind"] == "row" and p["at"][0]["sheet"] == place["at"][0]["sheet"] and p["at"][0]["rows"] == [r, r]), place)

    def change(self, path: str, place: Row, some: tuple[str, ...], but: tuple[str, ...] = ()) -> Row:
        c = self.picker.change(path, False, fits=lambda p: p is place, only=lambda f: f.id in some and f.id not in but)
        return c

    def done_to(self, path: str, app: str, place: Row, some: tuple[str, ...], but: tuple[str, ...]) -> Row:
        """The same for a place that has no tasks with this function otherwise."""
        id = self.rng.choice([x for x in some if x not in but and x not in self.picker.kept_out.get(app, ())])
        f = FUNCTIONS[app, id]
        return {"function": id, "place": place, "value": f.value(self.rng, self.known, self.known["files"][path], place) if f.value else None}

    def two_changes(self, path: str, place: Row, some: tuple[str, ...]) -> list[Row]:
        """Two that somebody chooses between: often two colors, otherwise two different things."""
        first = self.change(path, place, COLORED if self.rng.random() < 0.55 else some)
        if first["function"] in COLORED:
            others = [v for v in COLORS_SAID if v != first["value"]]
            return [first, first | {"value": self.rng.choice(others)}]
        return [first, self.change(path, place, some, (first["function"],))]

    def start(self, path: str, rows: list[int], sheet: str) -> Row:
        """The file with the spot in sight and nothing selected that has to do with it."""
        t = next(t for t in self.known["files"][path]["tabs"] if t["name"] == sheet)
        free = [r for r in range(t["top"] + 1, min(ROWS, t["top"] + len(t["rows"])) + 1) if r not in rows]
        if not free:
            raise Bad("no neutral cell")
        return {"open": [{"file": path, "at": {"sheet": sheet, "cells": f"{letter(self.rng.randrange(min(COLUMNS, len(t['headings']))))}{self.rng.choice(free)}", "row": 0}}]}

    def cases(self, one: Row, other: Row, when: tuple[str, str], app: str) -> str:
        """Both cases for the writing model, in either order."""
        some = [SAY["either"]["case"].format(when=w, then=told(app, c)) if c else SAY["either"]["nothing"].format(when=w) for w, c in zip(when, (one, other))]
        self.rng.shuffle(some)
        return "\n".join(some)

    def one_sided(self) -> bool:
        return self.rng.random() < ONE_SIDED

    def in_cells(self, kind: str, decides: str, by: str, path: str, place: Row, when: tuple[str, str], states: list[tuple[list[Row], Callable[[Row], None] | None, str]], changes: list[Row | None]) -> Case:
        sheet, clicks = place["at"][0]["sheet"], [FUNCTIONS["scalc", c["function"]].clicks for c in changes if c]
        halves = [Half(now, [c] if c else [], steps, edit) for (steps, edit, now), c in zip(states, changes)]
        return Case(kind, decides, by, "scalc", self.cases(*changes, when, "scalc"), [SAY["either"]["unsure"]], halves, self.start(path, [where_of(place)[0]], sheet), 1 + max(clicks), path, place["at"][0])

    # A number that is over a limit or under it, a word that is this one or that one, and a cell in which nothing stands.

    def limit(self) -> Case:
        rng = self.rng
        path, place = self.cells(lambda t, c, v: counted(t, c) and v != "" and v >= 3)
        file, (r, c), sheet = self.known["files"][path], where_of(place), place["at"][0]["sheet"]
        value, ten = value_of(file, place), 10 ** math.floor(math.log10(value_of(file, place)))
        limits = [n for m in ROUND if (n := round(m * ten, 6)) == int(n) and 0.04 * value <= abs(n - value) <= 0.45 * value]
        if not limits:
            raise Bad("no round number near it")
        limit = int(rng.choice(limits))
        other = 2 * limit - value + (limit - value) * rng.uniform(-0.3, 0.3)
        other = max(1, round(other)) if isinstance(value, int) else round(other, len(str(value).partition(".")[2]))
        if (other > limit) == (value > limit) or other in (value, limit):
            raise Bad("no number on the other side")
        target = place if rng.random() < 0.6 else self.row_of(path, place)
        some = CELL if target is place else ROW
        if self.one_sided():
            changes = [self.change(path, target, some), None]
            rng.shuffle(changes)
        else:
            changes = self.two_changes(path, target, some)
        over = lambda v: f"the number in {place['says']}, is {'over' if v > limit else 'under'} {limit:,}"
        states = [([written(place, v)], with_cells(sheet, {(r, c): v}), f"{place['at'][0]['cells']} holds {shown_number(v)}") for v in (value, other)]
        return self.in_cells("limit", "whether" if None in changes else "what", "number", path, place, (over(value), over(other)), states, changes)

    def status(self) -> Case:
        rng = self.rng
        few = lambda t, c, v: isinstance(v, str) and 0 < len(v) <= 24 and not v[:1].isdigit()
        path, place = self.cells(few)
        file, (r, c), sheet = self.known["files"][path], where_of(place), place["at"][0]["sheet"]
        values = [row[c] for row in tab_of(file, place)["rows"] if row[c] != ""]
        some = sorted({*values})
        if not 2 <= len(some) <= max(6, len(values) // 3) or not all(few(None, c, v) for v in some):
            raise Bad("no column with a few words")
        value = value_of(file, place)
        other = rng.choice([v for v in some if v != value])
        target = place if rng.random() < 0.4 else self.row_of(path, place)
        if self.one_sided():
            changes = [self.change(path, target, CELL if target is place else ROW), None]
            rng.shuffle(changes)
        else:
            changes = self.two_changes(path, target, CELL if target is place else ROW)
        when = lambda v: f"in {place['says']}, there stands “{v}”"
        states = [([written(place, v)], with_cells(sheet, {(r, c): v}), f"{place['at'][0]['cells']} says “{v}”") for v in (value, other)]
        return self.in_cells("status", "whether" if None in changes else "what", "word", path, place, (when(value), when(other)), states, changes)

    def missing(self) -> Case:
        rng = self.rng
        path, place = self.cells(lambda t, c, v: v != "" and (isinstance(v, int | float) or len(str(v)) <= 24))
        file, (r, c), sheet = self.known["files"][path], where_of(place), place["at"][0]["sheet"]
        value = value_of(file, place)
        if isinstance(value, str) and re.match(r"\d", value):
            raise Bad("a date or a number of another kind")
        filled = 0 if isinstance(value, int | float) else {"en": rng.choice(("None", "Unknown", "Open", "To check")), "zh": rng.choice(("无", "未知", "待定", "待确认"))}[self.lang]
        fill = {"function": "write", "place": place, "value": {"value": filled, "named": "the number 0" if filled == 0 else f"“{filled}”"}}
        mark = self.change(path, self.row_of(path, place), ROW)
        first = fill if rng.random() < 0.65 else mark
        when = (f"nothing stands in {place['says']}, so far", f"something stands in {place['says']}, already")
        states = [([written(place, v)], with_cells(sheet, {(r, c): v}), f"{place['at'][0]['cells']} {'is empty' if v == '' else 'is filled'}") for v in ("", value)]
        return self.in_cells("missing", "whether", "empty cell", path, place, when, states, [first, None])

    # What something looks like, and to take that away or to give it.

    def looked(self, kind: str, path: str, place: Row, ids: tuple[str, ...], app: str, start: Row, by_itself: float = 0.0) -> Case:
        rng = self.rng
        id = rng.choice(ids)
        give, take = FUNCTIONS[app, id], FUNCTIONS[app, f"no {id}"]
        has, lacks = LOOKS[id]
        on, off = {"function": id, "place": place, "value": None}, {"function": f"no {id}", "place": place, "value": None}
        looks = [str(then) for k, (_, then) in self.picker.after(path, give.steps(place["at"][0], None)).items() if re.search(r"CharWeight|CharPosture|CharUnderline|CharStrikeout|HoriJustify|ParaAdjust|portions", k)]
        if not looks:
            raise Bad("it looks like that already")
        # To give it to what lacks it and to take it from what has it is a click on the same button, for which nobody has to look.
        changes: list[Row | None] = [off, None] if rng.random() < 0.5 else [None, on]
        if rng.random() < 0.5:
            first = self.done_to(path, app, place, THEN[app], (id,))
            changes = [first, first | {"value": rng.choice([v for v in COLORS_SAID if v != first["value"]])} if first["function"].endswith(("color", "background")) else self.done_to(path, app, place, THEN[app], (id, first["function"]))]
        when = (f"{place['says']} is {has}", f"{place['says']} is {lacks}")
        halves = [Half(f"it is {how}", [c] if c else [], steps, None, [f"{place['says'][0].upper()}{place['says'][1:]} is {how}."]) for how, c, steps in ((has, changes[0], give.steps(place["at"][0], None)), (lacks, changes[1], []))]
        return Case(kind, "whether" if None in changes else "what", "look", app, self.cases(*changes, when, app), [SAY["either"]["unsure"]], halves, start, 1 + take.clicks, path, place["at"][0])

    def cell_look(self) -> Case:
        path, place = self.cells(lambda t, c, v: v != "")
        target = place if self.rng.random() < 0.5 else self.row_of(path, place)
        return self.looked("cell look", path, target, ("Bold", "Strikeout", "Italic", "UnderlineSingle") if target is place else ("Bold", "Strikeout", "Italic"), "scalc", self.start(path, [where_of(place)[0]], place["at"][0]["sheet"]))

    def table_look(self) -> Case:
        rng, found = self.rng, []
        for path in self.files_of("xlsx"):
            tabs = {t["name"]: t for t in self.known["files"][path]["tabs"]}
            found += [(path, p) for p in self.picker.places[path] if p["kind"] in ("header", "title") or p["kind"] == "column" and column(p["at"][0]["columns"][0]) < COLUMNS and len(tabs[p["at"][0]["sheet"]]["rows"]) >= 5]
        if not found:
            raise Bad("no headings")
        path, place = rng.choice([rng.choice(some) for some in grouped(found, lambda x: (x[0], x[1]["kind"]))])
        ids = {"header": ("Bold", "Italic", "UnderlineSingle", "CommonAlignHorizontalCenter"), "title": ("Bold", "UnderlineSingle"), "column": ("Bold", "Italic", "CommonAlignHorizontalCenter")}[place["kind"]]
        return self.looked("table look", path, place, ids, "scalc", self.start(path, [], place["at"][0]["sheet"]))

    def blocks_in_view(self, path: str) -> range:
        """The paragraphs that are on the first screen of a document."""
        lines, blocks = 0.0, self.known["files"][path]["blocks"]
        wide = 42 if self.lang == "zh" else 92
        for n, b in enumerate(blocks):
            lines += 1.35 * len(b["table"]) if "table" in b else 2.6 if "style" in b else 0.3 + -(-len(b["words"]) // wide)
            if lines > LINES:
                return range(n)
        return range(len(blocks))

    def beside(self, path: str, but: list[int]) -> Row:
        some = [n for n in self.blocks_in_view(path) if n not in but and self.known["files"][path]["blocks"][n].get("words")]
        if not some:
            raise Bad("no neutral paragraph")
        return {"open": [{"file": path, "at": {"paragraphs": [self.rng.choice(some)] * 2}}]}

    def text_look(self) -> Case:
        found = [(path, p) for path in self.files_of("docx") for seen in [self.blocks_in_view(path)] for p in self.picker.places[path] if p["kind"] in ("title", "heading", "paragraph") and p["at"][0]["paragraphs"][0] in seen]
        if not found:
            raise Bad("no text in view")
        path, place = self.rng.choice([self.rng.choice(some) for some in grouped(found, lambda x: (x[0], x[1]["kind"]))])
        ids = ("Bold", "Italic", "UnderlineSingle", "Strikeout", "CommonAlignHorizontalCenter") if place["kind"] == "paragraph" else ("Italic", "UnderlineSingle", "CommonAlignHorizontalCenter")
        return self.looked("text look", path, place, ids, "swriter", self.beside(path, [place["at"][0]["paragraphs"][0]]))

    def slide_look(self) -> Case:
        found = [(path, p) for path in self.files_of("pptx") for p in self.picker.places[path] if p["kind"] in ("slide title", "slide body")]
        if not found:
            raise Bad("no slides")
        path, place = self.rng.choice(found)
        return self.looked("slide look", path, place, ("Bold", "Italic", "UnderlineSingle"), "simpress", {"open": [{"file": path, "at": {"slide": place["at"][0]["slide"]}}]})

    def kind_of_list(self) -> Case:
        found = [(path, p) for path in self.files_of("docx") for seen in [self.blocks_in_view(path)] for p in self.picker.places[path] if p["kind"] in ("bulleted list", "numbered list") and p["at"][0]["paragraphs"][1] in seen]
        if not found:
            raise Bad("no list")
        path, place = self.rng.choice(found)
        a, b = place["at"][0]["paragraphs"]
        change = lambda id: {"function": id, "place": place, "value": None}
        when = (f"{place['says']} has bullets", f"{place['says']} has numbers")
        changes = [change("DefaultNumbering"), change("DefaultBullet")]

        def edit(sort: str) -> Callable[[Row], None]:
            def on(file: Row) -> None:
                for block in file["blocks"][a : b + 1]:
                    block["list"] = sort

            return on

        bulleted = place["kind"] == "bulleted list"
        halves = [Half(f"it has {sort}", [c], [] if (sort == "bullets") == bulleted else [{"at": place["at"][0], "command": id, "args": {}}], edit(sort)) for sort, c, id in (("bullets", changes[0], "DefaultBullet"), ("numbers", changes[1], "DefaultNumbering"))]
        return Case("kind of list", "what", "list", "swriter", self.cases(*changes, when, "swriter"), [SAY["either"]["unsure"]], halves, self.beside(path, [*range(a, b + 1)]), 2, path, place["at"][0])

    # Which of two places it is.

    def two_rows(self, path: str, place: Row) -> Row:
        """Another cell in the same column that is in sight too."""
        (r, c), sheet = where_of(place), place["at"][0]["sheet"]
        others = [p for p in self.picker.places[path] if p["kind"] == "cell" and p["at"][0]["sheet"] == sheet and (x := where_of(p))[1] == c and x[0] != r and x[0] <= ROWS]
        if not others:
            raise Bad("no other row")
        return self.rng.choice(others)

    def named_by(self, kind: str, by: str, path: str, places: list[Row], states: list[tuple[list[Row], Callable[[Row], None] | None, list[str]]], mark: str, now: str, whole_row: bool, some: tuple[str, ...], hidden: list[str], rows: list[int]) -> Case:
        """The same change in one place or in the other one. The request only knows what is so there."""
        targets = [self.row_of(path, p) for p in places] if whole_row else places
        first = self.change(path, targets[0], some)
        changes = [first, first | {"place": targets[1]}]
        notes = SAY["either"]["one"].format(mark=mark, what=SAY["either"]["row" if whole_row else "cell"], then=so("scalc", first))
        halves = [Half(f"{now} {p['at'][0]['cells']}", [c], steps, edit, looks) for p, c, (steps, edit, looks) in zip(places, changes, states)]
        return Case(kind, "where", by, "scalc", notes, [SAY["either"]["only_by"]], halves, self.start(path, rows, places[0]["at"][0]["sheet"]), 1 + FUNCTIONS["scalc", first["function"]].clicks, path, places[0]["at"][0], hidden)

    def names_in(self, path: str, places: list[Row], but: str = "") -> list[str]:
        """What the rows of these cells are called, which nobody says who does not know which row it is."""
        file = self.known["files"][path]
        t = tab_of(file, places[0])
        return [str(n) for p in places for n in [t["rows"][where_of(p)[0] - t["top"] - 1][0]] if str(n) and norm(str(n)) not in norm(but)]

    def swapped(self, kind: str, fits: Callable[[Row, int, Any], bool], mark: Callable[[Row, str, list[Any], Any], str], by: str, pick: Callable[[list[Any]], list[Any]]) -> Case:
        """Two cells of a column hold what the other one held."""
        rng = self.rng
        path, any_place = self.cells(fits)
        file, (_, c), sheet = self.known["files"][path], where_of(any_place), any_place["at"][0]["sheet"]
        t = tab_of(file, any_place)
        values = [row[c] for row in t["rows"]]
        in_column = [p for p in self.picker.places[path] if p["kind"] == "cell" and p["at"][0]["sheet"] == sheet and where_of(p)[1] == c and where_of(p)[0] <= ROWS]
        good = [p for p in in_column if value_of(file, p) in pick(values)]
        if not good:
            raise Bad("none that stands out")
        place = rng.choice(good)
        value = value_of(file, place)
        other = self.two_rows(path, place)
        there = value_of(file, other)
        if there == value or there == "":
            raise Bad("nothing to swap")
        (r, _), (r2, _) = where_of(place), where_of(other)
        states = [([written(place, a), written(other, b)], with_cells(sheet, {(r, c): a, (r2, c): b}), []) for a, b in ((value, there), (there, value))]
        whole = rng.random() < 0.5
        said = mark(t, t["headings"][c], values, value)
        return self.named_by(kind, by, path, [place, other], states, said, "it is in", whole, ROW if whole else CELL, self.names_in(path, [place, other], said), [r, r2])

    def same_number(self) -> Case:
        words = self.rng.random() < 0.35
        fits = (lambda t, c, v: isinstance(v, str) and 1 < len(v) <= 24 and not v[:1].isdigit()) if words else (lambda t, c, v: isinstance(v, int | float) and v >= 3)
        say = lambda t, head, values, v: SAY["either"]["holds"].format(head=head, tab=t["name"], value=f"“{v}”" if isinstance(v, str) else shown_number(v))
        return self.swapped("same number", fits, say, "word" if words else "number", lambda values: [v for v in values if values.count(v) == 1 and v != ""])

    def most(self) -> Case:
        largest = self.rng.random() < 0.6
        say = lambda t, head, values, v: SAY["either"]["largest" if largest else "smallest"].format(head=head, tab=t["name"])

        def pick(values: list[Any]) -> list[Any]:
            some = sorted((v for v in values if isinstance(v, int | float)), reverse=largest)
            # Nobody sees at a glance which of two is larger that are nearly the same.
            return some[:1] if 5 <= len(some) == len(values) <= ROWS - 4 and abs(some[0] - some[1]) > 0.04 * abs(some[0]) else []

        return self.swapped("most", lambda t, c, v: counted(t, c) and len(t["rows"]) <= ROWS - 4, say, "number", pick)

    def gap(self) -> Case:
        rng = self.rng
        path, place = self.cells(lambda t, c, v: v != "")
        file, (r, c), sheet = self.known["files"][path], where_of(place), place["at"][0]["sheet"]
        t = tab_of(file, place)
        values = [row[c] for row in t["rows"]]
        if "" in values or len(values) > ROWS - 4:
            raise Bad("there is a gap already, or the column is too long")
        other = self.two_rows(path, place)
        (r2, _), one, two = where_of(other), value_of(file, place), value_of(file, other)
        if any(isinstance(v, str) and re.match(r"\d", v) for v in (one, two)):
            raise Bad("a date or a number of another kind")
        states = [([written(place, a), written(other, b)], with_cells(sheet, {(r, c): a, (r2, c): b}), []) for a, b in (("", two), (one, ""))]
        filled = 0 if isinstance(one, int | float) else {"en": rng.choice(("None", "Unknown", "Open")), "zh": rng.choice(("无", "未知", "待定"))}[self.lang]
        value = {"value": filled, "named": "the number 0" if filled == 0 else f"“{filled}”"}
        mark = SAY["either"]["empty"].format(head=t["headings"][c], tab=t["name"])
        case = self.named_by("gap", "empty cell", path, [place, other], states, mark, "it is", rng.random() < 0.35, ROW, self.names_in(path, [place, other], mark), [r, r2])
        if "rows" not in case.halves[0].changes[0]["place"]["at"][0]:
            for half, p in zip(case.halves, (place, other)):
                half.changes = [{"function": "write", "place": p, "value": value}]
            case.notes = SAY["either"]["one"].format(mark=mark, what=SAY["either"]["cell"], then=so("scalc", case.halves[0].changes[0]))
        return case

    def marked(self) -> Case:
        rng = self.rng
        path, place = self.cells(lambda t, c, v: v != "")
        other = self.two_rows(path, place)
        whole = rng.random() < 0.7
        targets = [self.row_of(path, p) for p in (place, other)] if whole else [place, other]
        if targets[0]["kind"] != targets[1]["kind"]:
            raise Bad("only one of them has a name")
        sort, head = "row" if whole else "cell", tab_of(self.known["files"][path], place)["headings"][where_of(place)[1]]
        if rng.random() < 0.6:
            color = rng.choice([*MARKS])
            steps = lambda p: FUNCTIONS["scalc", "FormatCellDialog background"].steps(p["at"][0], color)
            look, taken = MARKS[color], "no FormatCellDialog background"
        else:
            id = rng.choice(("Bold", "Strikeout", "Italic"))
            steps = lambda p: FUNCTIONS["scalc", id].steps(p["at"][0], None)
            look, taken = LOOKS[id][0], f"no {id}"
        within = "" if whole else f", in the column “{head}”"
        mark = SAY["either"]["looks"].format(sort=sort, tab=place["at"][0]["sheet"], look=look, within=within)
        states = [(steps(t), None, [f"The {sort} {re.sub('^(row|cell) ', '', t['says'])} is {look}, and no other one is."]) for t in targets]
        plain = {"function": taken, "place": targets[0], "value": None}
        blend = {"Bold", "Strikeout", "Italic", "UnderlineSingle", "FormatCellDialog color"} if "background" in taken else {taken.removeprefix("no ")}
        first = plain if rng.random() < 0.4 else self.change(path, targets[0], tuple(f for f in (ROW if whole else CELL) if f not in ("FormatCellDialog background", *(blend if "background" not in taken else ())))) if rng.random() < 0.8 or "background" not in taken else {"function": "FormatCellDialog background", "place": targets[0], "value": rng.choice([c for c in ("blue", "purple", "red") if c != color])}
        changes = [first, first | {"place": targets[1]}]
        rows = [where_of(p)[0] for p in (place, other)]
        halves = [Half(f"it is {t['says']}", [c], s, None, looks) for t, c, (s, _, looks) in zip(targets, changes, states)]
        notes = SAY["either"]["one"].format(mark=mark, what=SAY["either"][sort], then=so("scalc", first))
        return Case("marked", "where", "look", "scalc", notes, [SAY["either"]["only_by"]], halves, self.start(path, rows, place["at"][0]["sheet"]), 1 + FUNCTIONS["scalc", first["function"]].clicks, path, targets[0]["at"][0], self.names_in(path, [place, other], mark))

    def marked_text(self) -> Case:
        rng = self.rng
        found: dict[Any, list[Row]] = {}
        for path in self.files_of("docx"):
            seen = self.blocks_in_view(path)
            for p in self.picker.places[path]:
                if p["kind"] in ("paragraph", "lower point") and p["at"][0]["paragraphs"][0] in seen:
                    plain = p | {"kind": "paragraph", "at": [{"paragraphs": p["at"][0]["paragraphs"]}]}
                    found.setdefault((path, p["kind"], p["says"].partition(" in the part ")[2]), []).append(plain)
        some = [(k, v) for k, v in found.items() if len(v) > 1]
        if not some:
            raise Bad("no two paragraphs in view")
        (path, kind, part), places = rng.choice(some)
        targets = rng.sample(places, 2)
        id = rng.choice(("Bold", "Italic", "UnderlineSingle", "Strikeout"))
        look = LOOKS[id][0]
        sort = "point of the list" if kind == "lower point" else "paragraph"
        mark = SAY["either"]["looks"].format(sort=sort, tab=Path(path).stem, look=look, within=f", in the part {part}" if part else "").replace("the tab", "the document")
        first = {"function": f"no {id}", "place": targets[0], "value": None} if rng.random() < 0.45 else self.change(path, targets[0], tuple(f for f in ("Bold", "Italic", "Strikeout", "CommonAlignHorizontalCenter", "CommonAlignRight", "FontDialog color", "FontDialog size") if f != id))
        changes = [first, first | {"place": targets[1]}]
        halves = [Half(f"it is {t['says']}", [c], FUNCTIONS["swriter", id].steps(t["at"][0], None), None, [f"{t['says'][0].upper()}{t['says'][1:]} is {look}, and nothing else is."]) for t, c in zip(targets, changes)]
        notes = SAY["either"]["one"].format(mark=mark, what=SAY["either"]["text"], then=so("swriter", first))
        return Case("marked text", "where", "look", "swriter", notes, [SAY["either"]["only_by"]], halves, self.beside(path, [t["at"][0]["paragraphs"][0] for t in targets]), 1 + FUNCTIONS["swriter", first["function"]].clicks, path, targets[0]["at"][0])

    # What stands there is written down once more.

    def copied(self, kind: str, by: str, app: str, path: str, source: str, values: list[Any], states: list[tuple[list[Row], Callable[[Row], None] | None]], id: str, place: Row, start: Row, spot: Row) -> Case:
        changes = [{"function": id, "place": place, "value": {"value": v, "named": "the same"} if id == "write" else v} for v in values]
        f = FUNCTIONS[app, id]
        then = f"{place['says'].strip()}: {f.does.format(value=SAY['either']['same'].format(source=source), named=SAY['either']['same'].format(source=source)).replace('“', '').replace('”', '') if id != 'write' else 'it holds ' + SAY['either']['same'].format(source=source)}"
        halves = [Half(f"there stands {v}", [c], steps, edit) for v, c, (steps, edit) in zip(values, changes, states)]
        said = [w for v in values for w in ((str(v), spoken.number(v, self.lang), spoken.signs(str(v), self.lang)) if isinstance(v, int) else (str(v), spoken.signs(str(v), self.lang)) if isinstance(v, float) else (str(v),))]
        return Case(kind, "copy", by, app, f"- {then}", [SAY["either"]["not_said"]], halves, start, 1 + f.clicks, path, spot, said)

    def number_again(self) -> Case:
        rng = self.rng
        path, place = self.cells(lambda t, c, v: isinstance(v, int | float) and v >= 3)
        file, (r, c), sheet = self.known["files"][path], where_of(place), place["at"][0]["sheet"]
        value, t = value_of(file, place), tab_of(file, place)
        digits = len(str(value).partition(".")[2]) if isinstance(value, float) else 0
        other = round(value * rng.uniform(0.35, 2.6), digits) if digits else max(3, round(value * rng.uniform(0.35, 2.6)))
        if isinstance(value, int) and 1900 <= value < 2100:
            other = value - rng.randrange(1, 9)
        if other == value or other in [row[c] for row in t["rows"]]:
            raise Bad("no other number")
        if rng.random() < 0.75:
            target = self.two_rows(path, place)
            if value_of(file, target) in (value, other):
                raise Bad("it holds this already")
        else:
            beside = [p for p in self.picker.places[path] if p["kind"] == "beside the table" and p["at"][0]["sheet"] == sheet and where_of(p)[1] < COLUMNS + 2]
            if not beside:
                raise Bad("no room beside the table")
            target = rng.choice(beside)
        states = [([written(place, v)], with_cells(sheet, {(r, c): v})) for v in (value, other)]
        return self.copied("number again", "number", "scalc", path, place["says"], [value, other], states, "write", target, self.start(path, [r, where_of(target)[0]], sheet), place["at"][0])

    def word_again(self) -> Case:
        """A word of a table goes into another row, or the title above it becomes the name of the tab."""
        rng = self.rng
        titled = [(path, p) for path in self.files_of("xlsx") for p in self.picker.places[path] if p["kind"] == "title" and 2 < len(p["holds"]) <= 28 and not re.search(r"[\[\]*?:/\\']", p["holds"])]
        if titled and rng.random() < 0.5:
            path, place = rng.choice(titled)
            sheet = place["at"][0]["sheet"]
            taken = {x["name"].casefold() for x in self.known["files"][path]["tabs"]}
            free = [n for n in (*self.known["short"]["headings"], *self.known["short"]["tabs"]) if n.casefold() not in taken and norm(n) != norm(place["holds"]) and len(n) <= 28 and not re.search(r"[\[\]*?:/\\']", n)]
            if not free or place["holds"].casefold() in taken:
                raise Bad("no other title")

            def edit(title: str) -> Callable[[Row], None]:
                return lambda file: next(t for t in file["tabs"] if t["name"] == sheet).update(title=title)

            values = [place["holds"], rng.choice(free)]
            tab = next(p for p in self.picker.places[path] if p["kind"] == "tab" and p["at"][0]["sheet"] == sheet)
            return self.copied("word again", "word", "scalc", path, place["says"], values, [([written(place, v)], edit(v)) for v in values], "RenameTable", tab, self.start(path, [1], sheet), place["at"][0])
        path, place = self.cells(lambda t, c, v: isinstance(v, str) and 1 < len(v) <= 24 and not v[:1].isdigit())
        file, (r, c), sheet = self.known["files"][path], where_of(place), place["at"][0]["sheet"]
        value, target = value_of(file, place), self.two_rows(path, place)
        others = sorted({row[c] for row in tab_of(file, place)["rows"] if isinstance(row[c], str) and row[c] not in ("", value, value_of(file, target)) and len(row[c]) <= 24})
        if value_of(file, target) == value or not others:
            raise Bad("no other word")
        values = [value, rng.choice(others)]
        states = [([written(place, v)], with_cells(sheet, {(r, c): v})) for v in values]
        return self.copied("word again", "word", "scalc", path, place["says"], values, states, "write", target, self.start(path, [r, where_of(target)[0]], sheet), place["at"][0])

    def title_again(self) -> Case:
        """The title of a document or of a slide comes once more on every page."""
        rng = self.rng
        found = [(path, p) for path in self.files_of("docx", "pptx") for p in self.picker.places[path] if p["kind"] in ("title", "slide title") and 2 < len(p["holds"]) <= 48]
        if not found:
            raise Bad("no title")
        path, place = rng.choice(found)
        app, at = APPS[self.known["files"][path]["kind"]], place["at"][0]
        other = rng.choice([h for h in self.known["short"]["headings"] if norm(h) != norm(place["holds"])])
        values = [place["holds"], other]
        whole = next(p for p in self.picker.places[path] if p["kind"] == ("whole text" if app == "swriter" else "all slides"))

        def edit(title: str) -> Callable[[Row], None]:
            def on(file: Row) -> None:
                if app == "swriter":
                    file["blocks"][at["paragraphs"][0]]["words"] = title
                else:
                    file["slides"][at["slide"]]["title"] = title

            return on

        steps = lambda v: [{"at": at, "name": "words", "args": {"words": v}}]
        id = rng.choice(("InsertPageHeader", "InsertPageFooter")) if app == "swriter" else "HeaderAndFooter footer"
        start = self.beside(path, [at["paragraphs"][0]]) if app == "swriter" else {"open": [{"file": path, "at": {"slide": at["slide"]}}]}
        says = place["says"] if app == "swriter" else f"the title of slide {at['slide'] + 1}"
        return self.copied("title again", "word", app, path, says, values, [(steps(v), edit(v)) for v in values], id, whole, start, at)

    # The settings of the computer.

    def seen_switches(self) -> list[switches.Switch]:
        return [s for s in switches.SWITCHES if s.app == "settings" and s.name in IN_VIEW and s.daily and not s.left_out and not s.behind and s.at != "nautilus" and len(s.options) == 2]

    def set_to(self, case: tuple[str, str, str], picked: list[tuple[switches.Switch, str]], notes: str, rule: str, states: list[tuple[str, list[tuple[switches.Switch, str]], list[tuple[switches.Switch, str]]]]) -> Case:
        halves = [Half(now, [{"function": s.id, "place": s.place, "value": v} for s, v in do], settings=switches.LIGHT | {k: v for s, o in at for k, v in s.options[o].items()}) for now, at, do in states]
        return Case(*case, "settings", notes, [rule], halves, {"panel": picked[0][0].at}, 1)

    def switch(self) -> Case:
        rng = self.rng
        s = rng.choices(some := self.seen_switches(), [x.weight for x in some])[0]
        a, b = s.options
        about = f" ({s.about})" if s.about else ""
        when = [f"{s.place['says']}{about} {s.does(o)}" for o in (a, b)]
        then = [f"it {s.does(o)}" for o in (b, a)]
        doing = [[(s, b)], [(s, a)]]
        # A switch is turned over with the same click, whatever it is, so nobody has to look for that.
        if "on" in s.options or self.one_sided():
            n = rng.randrange(2)
            doing[n], then[n] = [], ""
        cases = [SAY["either"]["case"].format(when=w, then=t) if t else SAY["either"]["nothing"].format(when=w) for w, t in zip(when, then)]
        rng.shuffle(cases)
        states = [(f"it {s.does(o)}", [(s, o)], do) for o, do in zip((a, b), doing)]
        return self.set_to(("switch", "whether" if [] in doing else "what", "switch"), [(s, a)], "\n".join(cases), SAY["either"]["unsure"], states)

    def which_switch(self) -> Case:
        rng = self.rng
        some = [s for s in self.seen_switches() if "on" in s.options]
        pages = [group for group in grouped(some, lambda s: s.at) if len(group) > 1]
        one, other = rng.sample(rng.choice(pages), 2)
        now, then = rng.choice((("off", "on"), ("off", "on"), ("on", "off")))
        notes = SAY["either"]["which"].format(one=one.place["says"] + (f" ({one.about})" if one.about else ""), other=f"“{other.name}” there" + (f" ({other.about})" if other.about else ""), now=now, then=then)
        states = [(f"“{s.name}” is {now}", [(s, now), (o, then)], [(s, then)]) for s, o in ((one, other), (other, one))]
        return self.set_to(("which switch", "where", "switch"), [(one, now)], notes, SAY["either"]["which_rule"], states)

    # The file manager.

    def folder(self, least: int) -> tuple[str, list[str]]:
        """A folder with files in it that all fit on the screen."""
        paths = files.paths(self.known)
        inside: dict[str, list[str]] = {}
        for p in paths:
            inside.setdefault(str(Path(p).parent).replace(".", "", 1) if str(Path(p).parent) == "." else str(Path(p).parent), []).append(p)
        some = [(f, x) for f, x in inside.items() if f and len(x) <= 14 and sum(not files.is_folder(paths, p) for p in x) >= least]
        if not some:
            raise Bad("no folder")
        return self.rng.choice(sorted(some))

    def in_folder(self, case: tuple[str, str, str], folder: str, notes: str, rule: str, halves: list[Half], hidden: list[str], clicks: int) -> Case:
        return Case(*case, "files", notes, [rule, SAY["either"]["folder"].format(folder=folder)], halves, {"folder": folder}, 1 + clicks, hidden=hidden)

    def file_there(self) -> Case:
        """A file with this name is in the folder, or it has another name."""
        rng, paths = self.rng, files.paths(self.known)
        folder, inside = self.folder(2)
        named = [p for p in inside if not files.is_folder(paths, p) and sayable(Path(p).stem) and whole(Path(p).name)]
        if not named:
            raise Bad("no name that somebody would say")
        path = rng.choice(named)
        name, taken = Path(path).stem, {Path(p).stem.casefold() for p in paths}
        free = [n for n in self.known["short"]["names"] if n.casefold() not in taken and whole(n + Path(path).suffix)]
        if not free:
            raise Bad("no other name")
        action = files.BY_ID[rng.choice(("view.move-to-trash", "view.cut", "view.copy"))]
        value = action.value(rng, self.known, path) if action.value else None
        if action.value and value is None:
            raise Bad("no value")
        there = {"function": action.id, "place": {"kind": "file", "path": path, "says": f"the file “{Path(path).name}” in the folder “{folder}”"}, "value": value}
        when = (f"there is a file called “{name}” in the folder “{folder}”", f"there is no file with this name in the folder “{folder}”")
        instead: Row | None = None
        if not self.one_sided() and (new := files.folder_name(rng, self.known, folder)):
            instead = {"function": "view.new-folder", "place": {"kind": "folder", "path": folder, "says": f"the folder “{folder}”"}, "value": new}
        renamed = str(Path(path).with_name(rng.choice(free) + Path(path).suffix))
        halves = [Half("it is there", [there]), Half("it is not there", [instead] if instead else [], names={path: renamed})]
        return self.in_folder(("file there", "what" if instead else "whether", "file"), folder, self.cases(there, instead, when, "files"), SAY["either"]["unsure"], halves, [], action.clicks)

    def which_file(self) -> Case:
        """Two files that are told apart by what stands behind their names, or by what kind they are."""
        rng, paths = self.rng, files.paths(self.known)
        folder, inside = self.folder(2)
        some = [p for p in inside if not files.is_folder(paths, p) and self.known["files"][p]["kind"] in files.SORTS]
        one, other = rng.sample(some, 2) if len(some) > 1 else (None, None)
        if not one:
            raise Bad("no two files")
        a, b = Path(one), Path(other)
        action = files.BY_ID[rng.choice(("view.move-to-trash", "view.cut", "view.copy"))]
        value = action.value(rng, self.known, one) if action.value else None
        if action.value and value is None:
            raise Bad("no value")
        sorts = Counter(Path(p).suffix for p in some)
        gap = "" if self.lang == "zh" else " "
        if sorts[a.suffix] == 1 and rng.random() < 0.5:
            # The two trade names, so the one of this kind is at another place in the list.
            names = [{}, {one: str(a.with_name(b.stem + a.suffix)), other: str(b.with_name(a.stem + b.suffix))}]
            mark = SAY["either"]["sort"].format(sort=files.SORTS[a.suffix[1:]].removesuffix("s"), folder=folder)
            hidden = [a.stem, b.stem]
            now = [one, names[1][one]]
        else:
            x, y = rng.choice(NOTES[self.lang])
            if any(w in p.casefold() for w in (x, y) for p in inside):
                raise Bad("these words are taken")
            if x.isdigit() and not gap and any(p.stem[-1].isdigit() for p in (a, b)):
                raise Bad("the year cannot be told from the other digits")
            put = lambda p, w: str(p.with_name(f"{p.stem}{gap}{w}{p.suffix}"))
            names = [{one: put(a, x), other: put(b, y)}, {one: put(a, y), other: put(b, x)}]
            mark, hidden = SAY["either"]["called"].format(word=x, folder=folder), [a.stem, b.stem]
            now = [names[0][one], names[1][other]]
            if not all(whole(Path(p).name) for n in names for p in n.values()):
                raise Bad("the names are too long to be seen as a whole")
        change = lambda p: {"function": action.id, "place": {"kind": "file", "path": p, "says": f"the file “{Path(p).name}” in the folder “{folder}”"}, "value": value}
        halves = [Half(f"it is “{Path(p).name}”", [change(p)], names=n) for p, n in zip(now, names)]
        notes = SAY["either"]["one"].format(mark=mark, what=SAY["either"]["file"], then=action.does.format(value=value))
        return self.in_folder(("which file", "where", "file"), folder, notes, SAY["either"]["only_by"], halves, hidden, action.clicks)

    def name_of_a_file(self) -> Case:
        """A new folder, or another file, gets the name of a file that stands there."""
        rng, paths = self.rng, files.paths(self.known)
        folder, inside = self.folder(2)
        some = [p for p in inside if not files.is_folder(paths, p) and self.known["files"][p]["kind"] in files.SORTS]
        sorts = Counter(Path(p).suffix for p in some)
        alone = [p for p in some if sorts[Path(p).suffix] == 1 and sayable(Path(p).stem) and whole(Path(p).name)]
        if not alone:
            raise Bad("no file that is alone of its kind")
        path = rng.choice(alone)
        taken = {Path(p).stem.casefold() for p in paths}
        free = [n for n in self.known["short"]["names"] if n.casefold() not in taken and whole(n + Path(path).suffix)]
        if not free:
            raise Bad("no other name")
        source = f"the only {files.SORTS[Path(path).suffix[1:]].removesuffix('s')} in the folder “{folder}”"
        names = [{}, {path: str(Path(path).with_name(rng.choice(free) + Path(path).suffix))}]
        values = [Path(names[n].get(path, path)).stem for n in (0, 1)]
        others = [p for p in some if p != path and Path(p).suffix != Path(path).suffix and sorts[Path(p).suffix] == 1]
        if others and rng.random() < 0.5:
            other = rng.choice(others)
            place, id = {"kind": "file", "path": other, "says": f"the file “{Path(other).name}” in the folder “{folder}”"}, "view.rename"
        else:
            place, id = {"kind": "folder", "path": folder, "says": f"the folder “{folder}”"}, "view.new-folder"
        then = files.BY_ID[id].does.replace("“{value}”", SAY["either"]["name_of"].format(source=source))
        halves = [Half(f"it is called “{v}”", [{"function": id, "place": place, "value": v}], names=n) for v, n in zip(values, names)]
        return self.in_folder(("name of a file", "copy", "file"), folder, f"- {place['says']}: {then}", SAY["either"]["not_said"], halves, values, files.BY_ID[id].clicks)


def counted(tab: Row, column: int) -> bool:
    """Whether the numbers of a column say how much or how many."""
    return column in number_columns(tab)


def whole(name: str) -> bool:
    """Whether the file manager shows all of a name below its icon, where there are three lines as wide as eleven letters."""
    lines, room = 1, 11
    for piece in re.findall(r"[\u2e80-\uffff]|[^\s_.\-\u2e80-\uffff]+[\s_.\-]*|[\s_.\-]+", name):
        wide = 2 if chinese(piece) else len(piece.rstrip())
        if wide > room:
            lines, room = lines + 1 + (wide - 1) // 11, 11 * (1 + (wide - 1) // 11)
        room -= wide
    return lines <= 3


def grouped(some: list[Any], key: Callable[[Any], Any]) -> list[list[Any]]:
    out: dict[Any, list[Any]] = {}
    for x in some:
        out.setdefault(key(x), []).append(x)
    return [*out.values()]


def so(app: str, change: Row) -> str:
    """How something is after a change, without where that is."""
    return files.BY_ID[change["function"]].does.format(value=change["value"]) if app == "files" else does(FUNCTIONS[app, change["function"]], change["value"])


def told(app: str, change: Row) -> str:
    return f"{change['place']['says'].strip().removesuffix(',')}: {so(app, change)}"


# How the two halves are made, what they accept, and how the request is written for both of them at once.


def saved(office: Office, path: Path, steps: list[Row]) -> bytes:
    """The file as LibreOffice writes it after these steps. Both halves go this way, so that nothing but the spot is different."""
    with office.busy:
        office.ask(open=office.put(f"start{path.suffix}", path.read_bytes()), steps=steps, to=f"/files/half{path.suffix}")
        return office.get(f"half{path.suffix}")


def laid_out(picker: Picker, case: Case, half: Half, folder: Path) -> Picker:
    """The contents of this half in a folder of its own, and a Picker that knows them. What is the same as before is only linked."""
    shutil.copytree(picker.folder / "home", folder / "home", copy_function=os.link)
    home, plain, known = folder / "home", json.loads((picker.folder / "files.json").read_text(encoding="utf-8")), deepcopy(picker.known)
    for old in half.names:
        (home / old).rename(home / f"{old}.moved")
    for some in (plain["files"], known["files"]):
        moved = {new: some.pop(old) for old, new in half.names.items()}
        some |= moved
    for old, new in half.names.items():
        (home / f"{old}.moved").rename(home / new)
    mine = copy(picker)
    mine.folder, mine.known, mine.before = folder, known, {}
    if case.path:
        path = home / case.path
        was, content = path.stat(), saved(picker.office, path, half.steps)
        path.unlink()
        path.write_bytes(content)
        os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns))
        for some in (plain["files"], known["files"]):
            if half.edit:
                half.edit(some[case.path])
            some[case.path]["looks"] = half.looks
        mine.before[case.path] = picker.office.after(path, [])
    (folder / "files.json").write_text(json.dumps(plain, ensure_ascii=False), encoding="utf-8")
    return mine


def halves_of(picker: Picker, case: Case, out: Path, id: str) -> tuple[list[Row], list[Picker]]:
    """Both halves as tasks. What is right in one of them is wrong in the other one, and so is doing nothing, unless there is nothing to do."""
    app, office = case.app, case.app in APPS.values()
    picker.rng.shuffle(case.halves)
    names = [f"{id}{x}" for x in "ab"]
    mine = [laid_out(picker, case, half, out / name) for half, name in zip(case.halves, names)]
    differs = None
    if office:
        points = picker.window.apart(*(p.folder / "home" / case.path for p in mine), case.spot)
        if points < SEEN:
            raise Bad("the two halves look the same")
        differs = round(points / SCREEN, 5)
    tasks = []
    for half, own, name, other in zip(case.halves, mine, names, reversed(names)):
        start = case.start | ({"settings": half.settings} if half.settings else {})
        changes = deepcopy(half.changes)
        if office:
            goal, tested = own.judged(app, case.path, changes) if changes else ({"file": case.path, "ways": [[]]}, 0)
        elif app == "files":
            ways = [files.outcome(own.known | {"trash": []}, files.BY_ID[c["function"]], c["place"], c["value"]) for c in changes] or [{}]
            typed = [c["value"] for c in changes if files.BY_ID[c["function"]].typed]
            goal, tested = {"ways": ways} | ({"typed": typed} if typed else {}), 0
        else:
            goal, tested = {"ways": [switches.goal([(switches.BY_ID[app, c["function"]], c["value"]) for c in changes])]}, 0
        look = {"decides": case.decides, "kind": case.kind, "by": case.by, "differs": differs, "here": half.now}
        tasks.append({"id": name, "contents": name, "lang": own.known["lang"], "use": own.use, "same_request": None if name == names[0] else names[0], "pair": other, "recording": id, "sources": SOURCES, "what": "either", "look": look, "nothing": not changes,
                      "app": app, "kept_out": False, "functions": [c["function"] for c in changes], "changes": changes, "goal": goal, "refused": tested, "steps": case.steps if changes else 0, "begins": "shown", "seen": True, "start": start})
    for half, rest, task, other, own in zip(case.halves, reversed(case.halves), tasks, reversed(tasks), mine):
        right, wrong = task["goal"]["ways"], other["goal"]["ways"]
        if office:
            right = [own.after(case.path, way) for way in right]
            wrong = [outcome for way in wrong for outcome in tried(own, case.path, clicked(way))]
        if any(w == r for w in wrong for r in right) or not task["nothing"] and {} in right:
            raise Bad("what is right in the other half passes here too")
        task["refused"] += len(wrong)
        if unseen := without_looking(case, half, rest, task, other["goal"], own):
            task["instead"] = unseen
    return tasks, mine


def without_looking(case: Case, half: Half, other: Half, task: Row, right: Row, own: Picker) -> Row | None:
    """The goal of whoever does here what is right in the other half, or None if that cannot be done here or leaves nothing to see."""
    typed = {"typed": right["typed"]} if "typed" in right else {}
    if case.app in APPS.values():
        ways = [way for way in map(clicked, right["ways"]) if any(tried(own, case.path, way))]
        return {"file": case.path, "ways": ways} | typed if ways else None
    if not other.changes:
        return None
    [c] = other.changes
    if case.app == "files":
        place = c["place"]
        if case.decides == "where":
            # It is one of two files, and here the other one is meant.
            two = {half.names.get(old, old) for old in half.names | other.names}
            place = place | {"path": next(iter(two - {task["changes"][0]["place"]["path"]}))}
        if place["kind"] != "folder" and place["path"] not in own.known["files"]:
            return None
        return {"ways": [files.outcome(own.known | {"trash": []}, files.BY_ID[c["function"]], place, c["value"])]} | typed
    s = switches.BY_ID["settings", c["function"]]
    if s.now(task["start"]["settings"]) != c["value"]:
        return {"ways": [switches.goal([(s, c["value"])])]}
    # A click on a switch that is right already turns it over.
    return {"ways": [switches.goal([(s, next(o for o in s.options if o != c["value"]))])]} if "on" in s.options else None


def clicked(steps: list[Row]) -> list[Row]:
    """Whoever takes a look away clicks on the button that gives it to what lacks it."""
    return [s | {"args": {}} if any(v is False for v in s.get("args", {}).values()) else s for s in steps]


def tried(picker: Picker, path: str, steps: list[Row]) -> list[Row]:
    """What comes out of steps that were made for the other half. Some of them are not possible here."""
    try:
        return [picker.after(path, steps)]
    except Bad:
        return []


def heard_as(task: Row, other: Row, known: Row, request: str, reader: Model) -> list[str]:
    """What keeps somebody who hears the request and sees this half from doing what is right in it."""
    # The reading model gets to see the surroundings of both places.
    both = task | {"changes": [*task["changes"], *other["changes"]], "functions": [*task["functions"], *other["functions"]]}
    listing, one, where = answers(both, known)
    form = record(sounds=SOUNDS, now=text(240), changes=listed(one, 0, 6))
    prompt = SAY["read"].format(contents=computer(known, both), screen=screen(known, task["start"], both["changes"]), changes=listing, request=request, where=f"{where} {SAY['either']['depends']}")
    answer = ask(reader, SAY["reader"], prompt, form, 0.0, 0)
    # The reading model calls most requests with a condition vague, also when it knows exactly what is meant.
    if answer["sounds"] == "vague" and task["look"]["decides"] in ("what", "whether"):
        answer["sounds"] = "clear"
    why = misread(known, task, answer, lambda change, formula: False)
    return [f"{w} (as it is now: {answer['now']})" for w in why]


# What says where something stands, and what is said to be alone without a word about why.
PLACED = r"\b(?:first|last|final|top|bottom|topmost|uppermost)\b|第一|最后|末尾|最上|最下|最前|结尾"
ALONE = r"\bthe only (?:row|line|cell|column|paragraph|sentence|point|item|file)\b(?! (?:(?:with|that|which|whose|where|having)\b|in (?!(?:the|this|that|my)\b)))"
CONDITION = r"\b(if|whether|unless|in case|when|depending|whichever|whatever|as long as|otherwise|else|should)\b|如果|要是|假如|若|的话|是否|有没有|是不是|不然|否则|看看|看一下|就|则"


def tells(case: Case, said: str) -> str:
    """Why a request says what somebody can only know who has looked, or nothing."""
    plain = said.casefold()
    for words in case.hidden:
        if (norm(words) in norm(said)) if chinese(words) or len(norm(words)) > 5 else re.search(rf"(?<![a-z\d]){re.escape(words.casefold())}(?![a-z\d])", plain):
            return f"it says “{words}”, which the person does not know and leaves to the computer to see"
    if case.decides in ("what", "whether") and not re.search(CONDITION, said, re.IGNORECASE):
        return "it does not say on what it depends"
    return stumbles(case.decides, case.notes, said)


def stumbles(decides: str, notes: str, said: str) -> str:
    """Why a request does not fit both halves, or not the names in it."""
    if decides == "where" and (more := [w for w in re.findall(PLACED, said, re.IGNORECASE) if w.casefold() not in notes.casefold()]):
        return f"“{more[0]}” is wrong, because nobody knows where it stands"
    if alone := re.search(ALONE, said, re.IGNORECASE):
        return f"“{alone[0]}” does not say what it is the only one of"
    slides = {int(n) for n in re.findall(r"\bslide (\d+)", notes)}
    if wrong := {n + 1 for n in slides_in(said, "zh" if chinese(said) else "en", 60)} - slides:
        return f"it says slide {min(wrong)}, and it is slide {min(slides, default='?')}"
    if re.search(r"脚注|\bfootnote", said, re.IGNORECASE) and re.search(r"\bfoot(er)?\b", notes):
        return "a footnote is something else than what stands at the foot of every page"
    if twice := [n for n in re.findall("“([^”]+)”", notes) if chinese(n[0]) and n[0] * 2 + n[1:] in said and n[0] * 2 not in notes]:
        return f"the name is “{twice[0]}”"
    return ""


def say(case: Case, tasks: list[Row], mine: list[Picker], writer: Model, reader: Model, rng: random.Random) -> Row:
    """Has the request written until the reading model finds in each half what is right there."""
    known, lang = mine[0].known, mine[0].known["lang"]
    words = [] if case.decides == "copy" else [*dict.fromkeys([t for task in tasks for t in task["goal"].get("typed", [])] + [c["value"]["value"] for task in tasks for c in task["changes"] if c["function"] == "write" and isinstance(c["value"]["value"], str)])]
    rules = [*case.rules, *([SAY["exact"].format(words=", ".join(words))] if words else [])]
    whole = tasks[0] | {"changes": [c for t in tasks for c in t["changes"]]}
    contents = "\n".join(computer(own.known, whole) for own in mine)
    problems, seen, style = [], [], rng.choice(SAY["either"]["styles"])
    for n in range(6):
        told = "".join(f"{r}\n" for r in rules + ([SAY["again"].format(why="; ".join(dict.fromkeys(p.split(" (understood")[0].split(" (as it is now")[0] for p in problems)))] if problems else []))
        prompt = SAY["request"].format(job=known["me"]["job"] or "an office worker", screen=screen(known, case.start, whole["changes"]), notes=case.notes, rules=told, style=style)
        request = ask(writer, SAY["write"].format(language=LANGUAGES[lang]), prompt, record(request=text(400, 4)), 0.8, rng.randrange(1 << 30))["request"]
        request = re.sub("[“”\"]", "", request).strip()
        missing = [w for w in words if norm(w) not in norm(request)]
        problem = f"these words are missing: {', '.join(missing)}" if missing else unspoken(known, contents, words, request) or tells(case, request) or next((why for task, own in zip(tasks, mine) if (why := slip(task, own.known, request))), "")
        why = [problem] if problem else heard_as(tasks[0], tasks[1], mine[0].known, request, reader) or heard_as(tasks[1], tasks[0], mine[1].known, request, reader)
        if not why:
            return {"request": request, "tries": n + 1}
        problems += why
        seen += [f"{request} -> {w}" for w in why]
    raise Bad("nobody understands it:" + "".join(f"\n        {x}" for x in seen))


def wanted(case: Case, task: Row, known: Row, request: str, *models: Model) -> str:
    """Why nobody would want this, if all of the models think so."""
    if any(ask(model, SAY["sense"]["judge"], SAY["sense"]["asks"].format(request=request), record(answer={"enum": ["ask", "tell"]}), 0.0, 1)["answer"] == "tell" for model in models):
        return "it only says how something is"
    prompt = SAY["sense"]["ask"].format(contents=computer(known, task), request=request, notes=case.notes)
    for model in models:
        answer = ask(model, SAY["sense"]["judge"], prompt, record(reason=text(200), sense={"enum": ["yes", "strange", "no"]}), 0.0, 1)
        if answer["sense"] != "no":
            return ""
    return answer["reason"]


def pairs(folder: Path, out: Path, office: Office, window: Window, writer: Model, reader: Model, count: int, seed: int, kept_out: dict[str, set[str]], use: str = "training", shares: dict[str, float] = KINDS) -> tuple[list[Row], list[str]]:
    """Pairs for one person, with the contents of every half in a folder of `out`, and the reasons why others were given up."""
    picker = Picker(folder, office, random.Random(f"either {folder.name} {seed}"), kept_out, use, window)
    maker, rows, lost, known = Maker(picker), [], [], set()
    for n in range(count):
        id = f"{folder.name}-{seed}-{n:03d}"
        for _ in range(40):
            kind = picker.rng.choices([*shares], [*shares.values()])[0]
            try:
                case = getattr(maker, kind.replace(" ", "_"))()
                if (same := json.dumps([kind, case.path, case.spot, case.notes])) in known:
                    raise Bad("this one is there already")
                known.add(same)
                tasks, mine = halves_of(picker, case, out, id)
                said = say(case, tasks, mine, writer, reader, random.Random(id))
                if why := wanted(case, tasks[0] if tasks[0]["changes"] else tasks[1], mine[0].known, said["request"], reader, writer):
                    raise Bad(f"nobody would want it: {why} ({said['request']})")
            except Bad as problem:
                lost.append(f"{id} {kind}: {problem}")
                for x in "ab":
                    shutil.rmtree(out / f"{id}{x}", ignore_errors=True)
                continue
            rows += [task | said for task in tasks]
            break
    return rows, lost


def for_one(folder: Path, *more: Any) -> tuple[list[Row], list[str]]:
    with Office() as office, Window() as window:
        return pairs(folder, more[0], office, window, *more[1:])


def write(homes: Path, out: Path, each: int, seed: int, writer: Model, reader: Model, kept_out: dict[str, set[str]], kept_homes: set[str], use: str, at_once: int) -> None:
    """Pairs for everybody who has a home folder. `out` gets the list, tasks.jsonl, and the contents of every half."""
    (out / "contents").mkdir(parents=True)
    by_person(out / "tasks.jsonl", [(for_one, folder, out / "contents", writer, reader, each, seed, kept_out, use) for folder in folders_of(homes, kept_homes, use)], at_once, "halves of pairs")
