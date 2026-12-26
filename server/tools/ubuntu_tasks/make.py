"""Makes tasks for real programs: a program picks what is asked for and how the screen looks at the start, one model says it, another has to understand it."""

import json
import random
import re
import tomllib
import zipfile
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path
from typing import Any

from task_maker import model as models
from task_maker import spoken
from task_maker.model import Model, Unfinished, listed, record, text

from . import home as files
from . import switches
from .compare import differences, norm, settled
from .contents import LANGUAGES
from .desk import Office
from .files import letter
from .formulas import FORMULAS, OVER
from .functions import APPS, CALC, FAR_DOWN, FONTS, IMPRESS, LONG, NOTHING, PLACES, SMALL_WORDS, WRITER, chinese, cut, does, hundredths

SAY = tomllib.loads((Path(__file__).parent / "requests.toml").read_text(encoding="utf-8"))
# The share of the tasks with up to so many steps.
SHARES = [(1, 0.15), (3, 0.35), (8, 0.4), (99, 0.1)]
FUNCTIONS = {(f.app, f.id): f for f in (*CALC, *FORMULAS, *WRITER, *IMPRESS)}
# How often a task is about which program, and how often about two of them.
PROGRAMS = {"files": 0.18, "scalc": 0.3, "swriter": 0.13, "simpress": 0.12, "settings": 0.08, "browser": 0.07, "several": 0.12}
# The programs in which something is switched or chosen.
SWITCHED = ("settings", "browser")
# In which program the second of two changes is, after which first one.
AFTER = {"scalc": ("swriter", "simpress", "simpress", "files", "files"), "swriter": ("scalc", "simpress", "files"), "simpress": ("scalc", "swriter", "files")}
LISTS = {"bullets": "bullets", "numbers": "numbers"}
ROWS_SHOWN = 44
LINES_SHOWN = 32
SLIDES_SHOWN = 7
TRIES = 5
SOUNDS = {"enum": ["clear", "vague", "wrong", "odd"]}
# What of a file has to be selected at once, and how often.
RANGES = {"two places": 0.35, "block": 0.35, "long column": 0.2, "empty cells": 0.1}
RANGED = {"two places": ("row", "column", "cell", "words", "paragraph", "heading"), "block": ("some rows", "some paragraphs", "cells below each other", "block", "block of numbers", "some columns", "some columns with numbers"),
          "long column": ("column", "numbers", "large numbers", "fractions", "rest of a column", "rest of the numbers"), "empty cells": ("empty cells",)}
# What the work with a table is made of, and how often it begins with which of them.
WORK = {"formula for a column": 0.26, "formula for a cell": 0.15, "long column": 0.15, "block": 0.12, "two places": 0.12, "empty cells": 0.1, "from another file": 0.1}
# How often it takes up to three steps, up to eight, or more, but never more than LONGEST.
WORK_LENGTHS = {1: 0.15, 2: 0.5, 3: 0.35}
LONGEST = 15
# Functions that leave everything else where it is, besides formulas and those for the looks.
STAYS = ("look up", "fill the empty cells", "InsertAnnotation", "ColumnWidth", "RowHeight")
# Of two functions in the same row, the second one takes back the first.
SAME_KIND = (("CommonAlign",), ("NumberFormat",), ("Bold", "Heading"), ("Delete",))
# About how many tokens of a file the reading model gets, and what is left of a longer table then: the first rows, the ones before and after a place, and three other stretches.
TOKENS_READ = 9_000
LEFT = ((10_000, 0, 0), (25, 4, 8), (8, 2, 3))
NEW_COLUMN = ("new column", "new column from the second row on")
# How many changes there are in the first and in the second of two files.
SPREAD = ((1, 1), (2, 1), (1, 2), (2, 2))
# In tasks about ranges, formulas and two files, no file comes up more often.
EACH_FILE = 5
# What somebody could take for a place of which a file may have only one.
ALIKE = {"numbers": "column", "large numbers": "column", "fractions": "column", "headings and above": "cell", "results": "column", "results that are numbers": "column", "results that are shares": "column", "rest of a column": "column", "rest of the numbers": "column"}
RESULTS = ("results", "results that are numbers", "results that are shares")
# The formulas for a column that give something to add up, and those that give a part of one.
AMOUNTS = ("row sum", "row average", "row largest", "plus percent", "minus percent", "product", "difference")
PARTS_OF_ONE = ("share", "growth")
# What people write in front of the last row, where the sums are.
TOTAL = re.compile(r"\s*(((grand|sub|overall)[ -]?)?totals?\W*(\w+\W*)?|sum|average|mean|合计.*|总计.*|小计.*|总和|平均值?)\s*", re.IGNORECASE)
DIALOGS = {"scalc": (["ctrl", "1"], ["ctrl", "h"], ["ctrl", "k"], ["ctrl", "f3"]), "swriter": (["ctrl", "h"], ["ctrl", "k"], ["ctrl", "f3"]), "simpress": (["ctrl", "h"], ["ctrl", "k"])}
# The ways to begin, with how often they are tried. What each of them costs is in `begin`.
BEGINNINGS = {"selected": 2.0, "shown": 1.5, "elsewhere": 2.5, "far": 2.5, "dialog": 1.0, "closed": 2.5, "deeper": 1.5, "behind": 1.2, "nothing": 1.5}
# Where everything in a task comes from.
SOURCES = {part: f"{m['name']} {m['version'][:12]}" for part, m in (("contents", models.WRITER), ("request", models.WRITER), ("understood", models.READER))} | {"task": "a program", "license": "Apache-2.0"}
Row = dict[str, Any]


# Clearer names for the reading model, which goes by the name more than by the explanation.
CALLED = {"view.cut": "move to another folder", "view.copy": "copy to another folder", "view.compress": "compress", "view.rename": "rename file", "view.rename folder": "rename folder", "view.new-folder": "new folder", "view.move-to-trash": "move to trash",
          "view.restore-from-trash": "restore from trash", "view.delete-from-trash": "delete from trash", "win.empty-trash": "empty the trash", "view.delete-permanently-menu-item": "delete for good without the trash", "view.extract-to": "take everything out of a zip file into another folder", "view.extract-here": "take everything out of a zip file", "win.bookmark-current-location": "add bookmark", "Delete": "clear cells", "Add": "add tab", "Remove": "delete tab", "RenameTable": "rename tab", "Hide": "hide tab",
          "SearchDialog": "find and replace", "InsertAnnotation": "comment", "AssignLayout": "slide layout", "FormatArea": "fill box", "PageDialog": "page settings", "look up": "number from another file", "Move": "move tab", "Protect": "protect tab",
          "DataSort": "sort by two columns", "DeleteCell": "take out a cell, the ones below move up", "InsertCell": "put in a cell, the ones below move down", "DefinePrintArea": "print only this", "DecrementLevel": "make a point part of the one before it",
          "FormatColumns": "text in columns", "HeadingRowsRepeat": "repeat the headings on every page", "AutoFormat": "table style", "TextBodyParaStyle": "ordinary text", "PreformattedParaStyle": "preformatted text", "FillShadow": "shadow",
          "ObjectAlignLeft": "box to the left edge of the slide", "ObjectAlignRight": "box to the right edge of the slide", "AlignUp": "box to the upper edge of the slide", "AlignMiddle": "box up or down to the middle of the slide",
          "SlideSetup": "slide background", "HeaderAndFooter number": "slide numbers", "HeaderAndFooter footer": "footer on all slides",
          "FillDown": "copy the uppermost cell into the ones below", "fill the empty cells": "write the same into all empty cells of a column", "InsertObjectChart": "insert chart", "DataDataPilotRun": "pivot table", "InsertGraphic": "insert picture"}


class Bad(Exception):
    pass


def called(id: str) -> str:
    return "formula" if id.startswith("formula") else CALLED.get(id) or CALLED.get(id.removesuffix(" folder")) or id


def bucket(steps: int) -> int:
    return next(i for i, (most, _) in enumerate(SHARES) if steps <= most)


# Where something is in a file, and whether it can be seen.


def lines(block: Row, wide: int) -> float:
    if "table" in block:
        return 1.35 * len(block["table"])
    return {"Title": 3.0}.get(block.get("style", ""), 2.4) if "style" in block else 0.2 + -(-len(block["words"]) // wide)


def depth(file: Row, index: int) -> float:
    """How many lines of a text come before a block."""
    wide = 42 if chinese(next((b["words"] for b in file["blocks"] if b.get("words")), "")) else 92
    return sum(lines(b, wide) for b in file["blocks"][:index])


def spot(file: Row, at: Row) -> Any:
    """What of the file has to be on the screen: a sheet with a row, a slide, or the line of a text."""
    if file["kind"] == "xlsx":
        first = re.search(r"\d+", at.get("cells", ""))
        return at["sheet"], at["rows"][0] if "rows" in at else int(first[0]) if first and "columns" not in at else 1
    if file["kind"] == "pptx":
        return at["slide"]
    if "table" in at:
        return next(i for i, b in enumerate(file["blocks"]) if "table" in b)
    return 0 if at["paragraphs"] == "all" else at["paragraphs"][0]


def selection(at: Row) -> Row | None:
    """How inside.py selects this place, if a person can have selected it."""
    if "sheet" in at:
        cells = at.get("cells") or ("rows" in at and f"A{at['rows'][0]}:AMJ{at['rows'][1]}") or ("columns" in at and f"{at['columns'][0]}1:{at['columns'][1]}1048576")
        return {"sheet": at["sheet"], "cells": cells} if cells else None
    if "slide" in at:
        return at
    return at | {"select": True} if at.get("paragraphs", "all") != "all" and "cursor" not in at else None


def shown(rng: random.Random, file: Row, at: Row, near: bool) -> Row | None:
    """A view of the file in which nothing that matters is selected: with the place on the screen, or on the same sheet or in the same text but out of sight."""
    where = spot(file, at)
    if file["kind"] == "xlsx":
        sheet, row = where
        t = next(t for t in file["tabs"] if t["name"] == sheet)
        last = t["top"] + len(t["rows"])
        whole = "rows" not in at and "cells" not in at and "columns" not in at
        if near:
            top = 0 if row <= ROWS_SHOWN else rng.randint(row - ROWS_SHOWN + 4, min(row - 3, last - 12))
            seen = [r for r in range(max(top + 1, t["top"] + 1), min(top + ROWS_SHOWN, last) + 1) if r != row]
            return {"sheet": sheet, "cells": f"{letter(rng.randrange(len(t['headings'])))}{rng.choice(seen)}", "row": top} if seen else None
        if whole:
            return None
        if row > ROWS_SHOWN + 2:
            return {"sheet": sheet, "cells": f"A{t['top'] + rng.randint(1, 9)}", "row": 0}
        if last > ROWS_SHOWN + 6 and row < 12:
            top = rng.randint(row + 6, last - 30)
            return {"sheet": sheet, "cells": f"A{rng.randint(top + 3, last)}", "row": top}
        return None
    if file["kind"] == "pptx":
        others = [n for n in range(len(file["slides"])) if n != where and (abs(n - where) < SLIDES_SHOWN) == near]
        return {"slide": rng.choice(others)} if others else None
    here = depth(file, where)
    others = [n for n, b in enumerate(file["blocks"]) if "words" in b and n != where and (abs(depth(file, n) - here) < LINES_SHOWN / 3 if near else depth(file, n) - here > LINES_SHOWN + 6 or here - depth(file, n) > LINES_SHOWN + 6)]
    return {"paragraphs": [rng.choice(others)] * 2} if others else None


def elsewhere(rng: random.Random, file: Row, at: Row) -> Row | None:
    """Another tab."""
    others = [t for t in file["tabs"] if t["name"] != at["sheet"]] if file["kind"] == "xlsx" else []
    if not others:
        return None
    t = rng.choice(others)
    return {"sheet": t["name"], "cells": f"{letter(rng.randrange(len(t['headings'])))}{t['top'] + rng.randint(1, len(t['rows']))}"}


def begin(rng: random.Random, known: Row, path: str, changes: list[Row], how: str) -> tuple[Row, int, bool] | None:
    """The start, how many steps lead from there to where the change can be made, and whether the place is in sight at the start."""
    file, at = known["files"][path], changes[0]["place"]["at"][0]
    kind = changes[0]["place"]["kind"]
    select = 0 if kind in ("tab", "tabs", "list", "whole text", "all slides", "slide", "later slide") else 1
    parent = str(Path(path).parent)
    first = {"xlsx": {"sheet": file["tabs"][0]["name"]} if file["kind"] == "xlsx" else {}, "docx": {}, "pptx": {}}[file["kind"]]
    if how == "selected":
        there = at if kind == "whole table" else selection(at)
        return ({"open": [{"file": path, "at": there | ({"row": max(0, spot(file, at)[1] - 20)} if file["kind"] == "xlsx" else {})}], "selected": True}, 0, True) if there and len(changes) == 1 else None
    if how in ("shown", "dialog"):
        there = shown(rng, file, at, near=True)
        if not there:
            return None
        start = {"open": [{"file": path, "at": there}]}
        return (start | {"keys": [rng.choice(DIALOGS[APPS[file["kind"]]])]}, select + 1, False) if how == "dialog" else (start, select + (kind in ("slide", "later slide")), True)
    if how == "elsewhere":
        there = elsewhere(rng, file, at)
        return ({"open": [{"file": path, "at": there}]}, select + 1 + (spot(file, at)[1] > ROWS_SHOWN), False) if there else None
    if how == "nothing":
        return None
    if how == "far":
        there = shown(rng, file, at, near=False)
        return ({"open": [{"file": path, "at": there}]}, select + 1 + (kind in ("slide", "later slide")), False) if there else None
    away = first and at.get("sheet") != first["sheet"] or bool(shown(rng, file, at, near=False)) and (depth(file, spot(file, at)) > LINES_SHOWN if file["kind"] == "docx" else spot(file, at) > 0 if file["kind"] == "pptx" else spot(file, at)[1] > ROWS_SHOWN)
    others = [p for p, f in known["files"].items() if f["kind"] in APPS and p != path]
    if how == "behind":
        other = rng.choice(others)
        return {"open": [{"file": path, "at": shown(rng, file, at, near=True) or {}}, {"file": other, "at": {}}]}, select + 2, False
    folder = parent if how == "closed" else str(Path(parent).parent)
    if folder == "." and how == "deeper" and parent in files.STANDARD:
        folder = ""
    return {"folder": folder}, select + (1 if how == "closed" else 2) + bool(away), False


def begin_files(rng: random.Random, known: Row, action: files.Action, place: Row) -> dict[str, tuple[Row, int, bool]]:
    """The same for the file manager, for all beginnings that there are."""
    path = place["path"]
    if action.what in ("in the trash", "whole trash"):
        select = action.what == "in the trash"
        return {"shown": ({"folder": "trash:///"}, select, True), "elsewhere": ({"folder": rng.choice(["", "Documents"])}, select + 1, False), "nothing": ({}, select + 1, False)}
    several = action.what == "several files"
    inside = several or action.id in ("view.new-folder", "win.bookmark-current-location")
    parent = path if inside else str(Path(path).parent)
    parent, select = "" if parent == "." else parent, len(place["paths"]) if several else 0 if inside else 1
    out = {"shown": ({"folder": parent}, select, True), "nothing": ({}, select + 1 + bool(parent) + ("/" in parent), False)}
    out["behind"] = {"folder": parent, "open": [{"file": rng.choice([p for p, f in known["files"].items() if f["kind"] in APPS]), "at": {}}]}, select + 1, False
    if not inside:
        out["selected"] = {"folder": parent, "chosen": path, "selected": True}, 0, True
    if parent:
        above = str(Path(parent).parent)
        out["closed"] = {"folder": "" if above == "." else above}, select + 1, False
        out["elsewhere"] = {"folder": rng.choice([p for p in ("Downloads", "Pictures", "Desktop", "Documents") if p != parent and not parent.startswith(f"{p}/")])}, select + (1 if parent in files.STANDARD else 2), False
    return out


def screen(known: Row, start: Row, changes: list[Row]) -> str:
    """What the start looks like, in words."""
    say, out = SAY["screen"], []
    for n, one in enumerate(reversed(start.get("open", ()))):
        file, at = known["files"][one["file"]], one["at"]
        name = Path(one["file"]).stem
        if n:
            out.append(say["also"].format(name=name))
            continue
        detail = say["tab"].format(tab=at["sheet"]) if "sheet" in at else say["slide"].format(n=at["slide"] + 1, title=file["slides"][at["slide"]]["title"]) if "slide" in at else ""
        out.append(say["file"].format(program=SAY["programs"][file["kind"]], name=name, at=detail))
        if start.get("keys"):
            out.append(say["dialog"])
    if "folder" in start:
        shown = say["trash"] if start["folder"] == "trash:///" else say["folder"].format(folder=start["folder"] or "Home")
        out = [*out, shown] if not out else [*out, say["behind"].format(folder=start["folder"] or "Home")]
    page = lambda app, at: next(s.page for s in switches.SWITCHES if s.app == app and s.at == at)
    if "panel" in start:
        out.append(say["settings"].format(page=page("settings", start["panel"])))
    if "browser" in start:
        out.append(say["empty page"] if start["browser"] == "about:blank" else say["browser"].format(page=page("browser", start["browser"])))
    if start.get("selected"):
        out.append(say["selected"].format(what=changes[0]["place"]["says"][0].upper() + changes[0]["place"]["says"][1:]))
    return " ".join(out) or say["nothing"]


# What is asked for.


class Picker:
    """Picks tasks for the computer of one person. `kept_out` names, for each program, the functions that are only for testing. No task for training needs one of them, and half of the tasks of an exam do."""

    def __init__(self, folder: Path, office: Office, rng: random.Random, kept_out: dict[str, set[str]], use: str = "training"):
        self.folder, self.office, self.rng, self.kept_out, self.use = folder, office, rng, kept_out, use
        self.tried: Counter[tuple[str, str]] = Counter()
        self.done: Counter[str | int] = Counter()
        self.used: Counter[str] = Counter()
        self.known = json.loads((folder / "files.json").read_text(encoding="utf-8"))
        for path, file in self.known["files"].items():
            if file["kind"] == "zip":
                with zipfile.ZipFile(folder / "home" / path) as z:
                    file["inside"] = z.namelist()
            for t in file.get("tabs", ()) if "source" in file else ():
                # Such a file only says whether there is anything below the table.
                t["below"] = []
                while len(t["rows"]) > 3 and any(TOTAL.fullmatch(str(v)) for v in t["rows"][-1][:2]):
                    t["below"].insert(0, t["rows"].pop())
        self.places: dict[str, list[Row]] = {}
        self.before: dict[str, Row] = {}
        for path, file in self.known["files"].items():
            if file["kind"] in PLACES:
                try:
                    self.before[path] = office.after(folder / "home" / path, [])
                except ValueError:
                    # LibreOffice takes too long for some files from elsewhere.
                    continue
                self.places[path] = PLACES[file["kind"]](file)

    def after(self, path: str, steps: list[Row]) -> Row:
        try:
            return differences(self.before[path], self.office.after(self.folder / "home" / path, steps))
        except ValueError as problem:
            raise Bad(f"LibreOffice: {problem}") from problem

    def change(self, path: str, kept_out: bool, looks: bool = False, but: tuple[str, ...] = (), fits: Callable[[Row], bool] | None = None, only: Callable[[Any], bool] = lambda f: True) -> Row:
        """With `fits`, only these places are possible, and the function is the one that was tried least so far."""
        rng, file = self.rng, self.known["files"][path]
        some = [f for (app, id), f in FUNCTIONS.items() if app == APPS[file["kind"]] and (f.looks or not looks) and only(f) and (id in self.kept_out.get(app, ())) == kept_out]
        if fits:
            there = {p["kind"] for p in self.places[path] if fits(p) and p["says"] not in but}
            some = [f for f in some if there & {*f.places}]
            least = min((self.tried[f.app, f.id] for f in some), default=0)
            some = [f for f in some if self.tried[f.app, f.id] == least]
        if not some:
            raise Bad("no place")
        f = rng.choices(some, [x.weight for x in some])[0]
        self.tried[f.app, f.id] += 1
        places = [p for p in self.places[path] if p["kind"] in f.places and p["says"] not in but and (not fits or fits(p))]
        if not places:
            raise Bad("no place")
        kind = rng.choice(sorted({p["kind"] for p in places}))
        place = rng.choice([p for p in places if p["kind"] == kind])
        value = f.value(rng, self.known, file, place) if f.value else None
        if f.value and value is None:
            raise Bad("no value")
        return {"function": f.id, "place": place, "value": value}

    def ways(self, path: str, changes: list[Row]) -> list[list[Row]]:
        """All ways to do it that lead to different files, which is where only the first of several places matters."""
        app = APPS[self.known["files"][path]["kind"]]
        options, before, last = [], [], {}
        for c in changes:
            found: list[tuple[Row, list[Row]]] = []
            for at, v in product(c["place"]["at"], alike(c["function"], c["value"])):
                steps = FUNCTIONS[app, c["function"]].steps(at, v)
                outcome = self.after(path, [*before, *steps])
                if outcome == last:
                    if not found:
                        raise Bad("nothing changes")
                    continue
                if all(outcome != o for o, _ in found):
                    found.append((outcome, steps))
            if c["function"].startswith("formula") and gives_nothing(found[0][0]):
                raise Bad("a formula that gives nothing")
            options.append([steps for _, steps in found])
            last, before = found[0][0], [*before, *found[0][1]]
        return [[s for steps in way for s in steps] for way in product(*options)]

    def wrong(self, path: str, changes: list[Row], ways: list[list[Row]]) -> int:
        """Makes plausible mistakes and sees that none of them would pass: the same in another place, another value, and something else in the same place."""
        file = self.known["files"][path]
        app = APPS[file["kind"]]
        c = changes[0]
        f = FUNCTIONS[app, c["function"]]
        good = [self.after(path, steps) for steps in ways]
        rest = [s for x in changes[1:] for s in FUNCTIONS[app, x["function"]].steps(x["place"]["at"][0], x["value"])]
        tries: list[list[Row]] = []
        at, kind = c["place"]["at"][0], c["place"]["kind"]
        others = [p for p in self.places[path] if p["kind"] == kind and p["at"][0] != at]
        if instead := others or [p for p in self.places[path] if p["kind"] == ALIKE.get(kind) and p["at"][0] != at]:
            other = self.rng.choice(instead)
            tries.append(f.steps(other["at"][0], c["value"] | {"cells": other["empty"]} if "empty" in other else c["value"]))
        if f.value:
            for _ in range(8):
                if (value := f.value(self.rng, self.known, file, c["place"])) not in (None, c["value"]):
                    tries.append(f.steps(c["place"]["at"][0], value))
                    break
        if c["function"].startswith("formula"):
            at, formula = c["place"]["at"][0], c["value"]["formula"]
            last = re.findall(r"[A-Z]\$?(\d+)\b", formula)[-1]
            if not re.search("VLOOKUP|COUNTBLANK", formula):
                tries.append(f.steps(at, c["value"] | {"formula": re.sub(rf"(?<=[A-Z$]){last}\b", str(int(last) - 1), formula)}))
            tries.append([*f.steps(at, c["value"])[:-1], {"at": at, "name": "value", "args": {"value": 1234}}])
        if c["function"] == "look up":
            tries += [f.steps(at, p["corrected"]) for p in others[:3] if p["corrected"]["value"] != c["value"]["value"]]
        if c["function"] == "fill the empty cells":
            tries.append(f.steps(at, c["value"] | {"cells": c["value"]["cells"][1:]}))
        elif f.looks or kind in RANGED["block"]:
            tries += [f.steps(near, c["value"]) for near in almost(file, at)]
        near = [g for (a, _), g in FUNCTIONS.items() if a == app and g.id != f.id and kind in g.places]
        for g in sorted(self.rng.sample(near, len(near)), key=lambda g: bool(g.value)):
            value = g.value(self.rng, self.known, file, c["place"]) if g.value else None
            if value is not None or not g.value:
                tries.append(g.steps(at, value))
                break
        whole = [FUNCTIONS[app, x["function"]].steps(x["place"]["at"][0], x["value"]) for x in changes]
        instead_of = lambda i, other: [s for j, steps in enumerate(whole) for s in (other if j == i else steps)]
        tries = [[*steps, *rest] for steps in tries] + [instead_of(i, []) for i in range(len(whole)) if len(whole) > 1]
        for i, x in enumerate(changes[1:], 1):
            if (g := FUNCTIONS[app, x["function"]]).looks:
                tries += [instead_of(i, g.steps(near, x["value"])) for near in almost(file, x["place"]["at"][0])[:1]]
        tested = 0
        for steps in tries:
            try:
                outcome = self.after(path, steps)
            except Bad:
                continue
            if outcome in good:
                raise Bad(f"a wrong solution leads to the same: {c['function']}, {json.dumps(steps[-1], ensure_ascii=False)[:120]}")
            tested += 1
        if not tested:
            raise Bad("no wrong solution could be made")
        return tested

    def right_formula(self, task: Row, change: Row, formula: str) -> bool:
        """Whether this formula gives the same as the one that was picked, in all the cells and with other numbers too."""
        f, path = FUNCTIONS["scalc", change["function"]], about(task, change)[1]
        # It may be about cells that an earlier formula has filled.
        earlier = [s for c in task["changes"][: task["changes"].index(change)] if about(task, c)[1] == path for s in FUNCTIONS["scalc", c["function"]].steps(c["place"]["at"][0], c["value"])]
        steps = lambda v: [*earlier, *f.steps(change["place"]["at"][0], change["value"] | {"formula": v})]
        try:
            return any(self.after(path, steps(formula)) == self.after(path, steps(v["formula"])) for v in alike(change["function"], change["value"]))
        except Bad:
            return False

    def free(self, *apps: str) -> list[str]:
        """The files of these programs that have not come up too often."""
        return sorted(p for p in self.places if APPS[self.known["files"][p]["kind"]] in apps and self.used[p] < EACH_FILE)

    def range_task(self, wanted: int) -> Row:
        """A change of something that takes more than one click to select."""
        rng, which = self.rng, self.rng.choices([*RANGES], [*RANGES.values()])[0]

        def fits(path: str) -> Callable[[Row], bool]:
            long = {t["name"] for t in self.known["files"][path].get("tabs", ()) if len(t["rows"]) > LONG}
            return lambda p: p["kind"] in RANGED[which] and (which != "long column" or p["at"][0]["sheet"] in long)

        paths = [p for p in self.free("scalc", "swriter") if any(map(fits(p), self.places[p]))]
        if not paths:
            raise Bad(f"no {which}")
        path = rng.choice(paths)
        file, changes = self.known["files"][path], [self.change(path, False, looks=which == "two places", fits=fits(path))]
        if which == "two places":
            others = [p for p in self.places[path] if p["kind"] == changes[0]["place"]["kind"] and distance(file, changes[0]["place"], p) > 1]
            if not others:
                raise Bad("no second place")
            changes.append(changes[0] | {"place": rng.choice(others)})
            changes.sort(key=lambda c: json.dumps(c["place"]["at"][0]))
        app = APPS[file["kind"]]
        task = {"what": "range", "range": which, "app": app, "kept_out": False, "functions": [c["function"] for c in changes], "changes": changes, "goal": {"file": path}} | ({"together": True} if which == "two places" else {})
        task = self.started(task, wanted, ("selected",))
        goal, tested = self.judged(app, path, changes)
        return task | {"goal": goal, "refused": tested}

    def formula_task(self, wanted: int) -> Row:
        """A formula, for a whole new column more often than for one cell. Half of the people ask for a formula, and the others only for what they want to see."""
        rng, column = self.rng, self.rng.random() < 0.65
        paths = self.free("scalc")
        if not paths:
            raise Bad("no spreadsheet left")
        path = rng.choice(paths)
        changes = [self.change(path, False, fits=lambda p: p["kind"] in (NEW_COLUMN if column else ("under a column", "beside the table")))]
        task = self.started({"what": "formula", "asked": rng.choice(("formula", "result")), "app": "scalc", "kept_out": False, "functions": [changes[0]["function"]], "changes": changes, "goal": {"file": path}}, wanted)
        goal, tested = self.judged("scalc", path, changes)
        return task | {"goal": goal, "refused": tested}

    def spread_task(self, wanted: int) -> Row:
        """Changes in two files, in parts of them that are not on the screen together. In every file, the one that moves other things comes last."""
        rng, known = self.rng, self.known
        paths = self.free("scalc", "swriter", "simpress")
        if len(paths) < 2:
            raise Bad("no two files left")
        parts: list[tuple[str, str, list[Row]]] = []
        for path, many in zip(rng.sample(paths, 2), rng.choice(SPREAD)):
            file, app, some = known["files"][path], APPS[known["files"][path]["kind"]], []
            for n in range(many):
                away = lambda p: p["kind"] != "corrected cell" and all(distance(file, c["place"], p) > 9 for c in some)
                some.append(self.change(path, False, looks=n < many - 1, fits=away) | {"app": app, "file": path})
            parts.append((app, path, some))
        behind = rng.random() < 0.4
        clicks = sum(FUNCTIONS[a, c["function"]].clicks + 2 for a, _, some in parts for c in some) - 2 + (1 if behind else 3)
        changes = [c for _, _, some in parts for c in some]
        return {"what": "two files", "app": "several", "kept_out": False, "functions": [c["function"] for c in changes], "changes": changes} | self.opened(changes, clicks, wanted, behind, lambda how, seen: not seen) | self.all_judged(parts) | {"seen": False}

    def opened(self, changes: list[Row], clicks: int, wanted: int, behind: bool, fits: Callable[[str, bool], bool]) -> Row:
        """The start of a task with changes in more than one file. With `behind`, the second file is open behind the first one."""
        path, others = changes[0]["file"], [p for c in changes if (p := c.get("file")) and p != changes[0]["file"]]
        options = {how: found for how in BEGINNINGS if (found := begin(self.rng, self.known, path, changes[:1], how)) and fits(how, found[2])}
        some = sorted(how for how, (start, more, _) in options.items() if bucket(more + clicks) == wanted and not any(one["file"] in others for one in start.get("open", ())))
        if not some:
            raise Bad("no beginning with this many steps")
        how = self.rng.choices(some, [BEGINNINGS[h] for h in some])[0]
        start, more, seen = options[how]
        if behind and "open" in start:
            start = start | {"open": [{"file": others[0], "at": {}}, *start["open"]]}
        elif behind:
            clicks += 2
        return {"steps": more + clicks, "begins": how, "seen": seen, "start": start}

    def all_judged(self, parts: list[tuple[str, str, list[Row]]]) -> Row:
        """The goal of changes in several files. The words that are typed belong to the task as a whole."""
        goals = [self.judged(*part) for part in parts]
        typed = [t for goal, _ in goals for t in goal.pop("typed", ())]
        return {"goal": {"parts": [goal for goal, _ in goals]} | ({"typed": typed} if typed else {}), "refused": sum(n for _, n in goals)}

    def work(self, kind: str, path: str, fits: Callable[[Row], bool] = lambda p: True, last: bool = True) -> list[Row]:
        """One thing of this kind in a file, which is one change, two for two places, and up to three numbers from the same other file. Only the last thing in a file may move others."""
        rng, file = self.rng, self.known["files"][path]
        app, places = APPS[file["kind"]], {"formula for a column": NEW_COLUMN, "formula for a cell": ("under a column", "beside the table"), "from another file": ("corrected cell",)}.get(kind) or RANGED[kind]
        long = {t["name"] for t in file.get("tabs", ()) if len(t["rows"]) > LONG}
        good = lambda p: p["kind"] in places and (kind != "long column" or p["at"][0]["sheet"] in long) and fits(p)
        first = self.change(path, False, looks=kind == "two places", fits=good, only=lambda f: last or f.looks or f.id in STAYS or f.id.startswith("formula"))
        out = [first]
        if kind == "two places":
            others = [p for p in self.places[path] if p["kind"] == first["place"]["kind"] and fits(p) and distance(file, first["place"], p) > 1]
            if not others:
                raise Bad("no second place")
            out = sorted([first, first | {"place": rng.choice(others)}], key=lambda c: json.dumps(c["place"]["at"][0]))
        if kind == "from another file":
            others = [p for p in self.places[path] if p["kind"] == "corrected cell" and p["at"] != first["place"]["at"] and p["corrected"]["path"] == first["value"]["path"]]
            out += [first | {"place": p, "value": p["corrected"]} for p in rng.sample(others, min(len(others), rng.choice((0, 0, 1, 2))))]
        return [c | {"app": app, "file": path} for c in out]

    def more_of(self, last: Row) -> list[Row]:
        """One more thing with the same cells, or with what stands there now."""
        rng, value, place, name = self.rng, last["value"], last["place"], last["function"].removeprefix("formula ")
        file, sheet = self.known["files"][last["file"]], place["at"][0].get("sheet")
        if last["app"] != "scalc":
            return []
        t = next(t for t in file["tabs"] if t["name"] == sheet)
        kind = place["kind"]
        if kind in NEW_COLUMN:
            cells = place["at"][0]["cells"]
            col, end, tab = re.match("[A-Z]+", cells)[0], t["top"] + len(t["rows"]), f"the new column “{value['heading']}” in the tab “{sheet}”"
            if name in AMOUNTS and rng.random() < 0.5 and (some := [f for n in OVER if (f := FUNCTIONS.get(("scalc", f"formula {n}")))]):
                f, cell = rng.choice(some), f"{col}{end + 1}"
                where = f"the empty cell in the row “{t['below'][0][0]}” at the end of the table, under {tab}" if t.get("below") else f"the empty cell right under {tab}"
                total = {"formula": f"={f.id.removeprefix('formula ')}({cells})", "words": f"{OVER[f.id.removeprefix('formula ')]} of this new column", "typed": []}
                # With a total under it, the row for the totals no longer is one of those that may have the formula of the column.
                place["at"] = place["at"][:1]
                return [{"function": f.id, "place": {"kind": "under a column", "at": [{"sheet": sheet, "cells": cell}], "says": where, "holds": ""}, "value": total}]
            if name in PARTS_OF_ONE:
                value.pop("hundred", None)
            kinds = ("results", *(("results that are numbers",) if name in AMOUNTS else ("results that are shares",) * 2 if name in PARTS_OF_ONE else ()))
            place = {"kind": rng.choice(kinds), "at": [{"sheet": sheet, "cells": cells}, {"sheet": sheet, "columns": [col, col]}], "says": f"the cells with the new results in {tab}", "holds": ""}
        elif kind in ("under a column", "beside the table", "corrected cell"):
            place = place | {"kind": "results", "says": "the same cell" if kind != "corrected cell" else place["says"]}
        elif kind == "empty cells":
            col = re.match("[A-Z]+", place["at"][0]["cells"])[0]
            under = [p for p in self.places[last["file"]] if p["kind"] == "under a column" and p["at"][0]["sheet"] == sheet and re.match("[A-Z]+", p["at"][0]["cells"])[0] == col]
            return [self.change(last["file"], False, fits=lambda p: p in under)] if under else []
        elif not FUNCTIONS["scalc", last["function"]].looks:
            return []
        row_of = lambda id: next((n for n, some in enumerate(SAME_KIND) if id.startswith(some)), id)
        some = [f for (app, id), f in FUNCTIONS.items() if app == "scalc" and f.looks and place["kind"] in f.places and row_of(id) != row_of(last["function"]) and id not in self.kept_out.get("scalc", ())]
        if not some:
            return []
        f = rng.choices(some, [x.weight for x in some])[0]
        return [{"function": f.id, "place": place, "value": f.value(rng, self.known, file, place) if f.value else None}]

    def work_task(self, wanted: int) -> Row:
        """One to three things with a table, one after the other. Half of those after the first one are about the same cells, the others are out of sight: in another tab, far up or down, or in another file."""
        rng, known = self.rng, self.known
        # What fails often must not become rare, so whatever there are too few of so far comes first.
        rare = lambda shares: rng.choices([*shares], [max(0.01, share * (self.done["work"] + 2) - self.done[k]) for k, share in shares.items()])[0]
        kind, wanted = rare(WORK), rare(WORK_LENGTHS)
        worth = lambda p: any(len(t["rows"]) >= 10 for t in known["files"][p].get("tabs", ()))
        paths = [p for p in self.free(*(("scalc", "swriter") if kind == "from another file" else ("scalc",))) if kind == "from another file" or worth(p)]
        if not paths:
            raise Bad("no file left")
        path, first = rng.choice(paths), kind
        count = rng.choice({1: (1,), 2: (1, 2) if kind == "formula for a column" else (2, 2, 3), 3: (2, 3)}[wanted])
        changes, kinds, clicks, behind = self.work(kind, path, last=count == 1), [kind], 0, False
        together = [0, 1] if kind == "two places" else []
        for n in range(1, count):
            last, more = n == count - 1, []
            if rng.random() < 0.5 and not (kinds[-1] == "two places" or kinds[-1] == "the same cells"):
                more = [c | {"app": "scalc", "file": changes[-1]["file"]} for c in self.more_of(changes[-1])]
                kinds += ["the same cells"] * bool(more)
            if not more:
                other = [p for p in self.free("scalc", "swriter", "simpress") if p not in {c["file"] for c in changes}] if len({c["file"] for c in changes}) < 2 and rng.random() < 0.4 else []
                there = rng.choice(other) if other else changes[-1]["file"]
                away = lambda p: all(c["file"] != there or distance(known["files"][there], c["place"], p) > ROWS_SHOWN for c in changes)
                if known["files"][there]["kind"] == "xlsx":
                    # There is only one pair of places in a task, because `together` has room for one.
                    kind = rng.choices(some := [k for k in WORK if k != "two places" or not together], [WORK[k] for k in some])[0]
                    more = self.work(kind, there, away, last)
                    if kind == "two places":
                        together = [len(changes), len(changes) + 1]
                else:
                    kind, more = "something else", [self.change(there, False, looks=not last, fits=lambda p: p["kind"] != "corrected cell" and away(p)) | {"app": APPS[known["files"][there]["kind"]], "file": there}]
                kinds.append(kind)
                clicks += 3 if other else 1
            changes += more
        files_of = [*dict.fromkeys(c["file"] for c in changes)]
        if any(a["file"] == b["file"] and a["place"]["at"][0] != b["place"]["at"][0] and "results" not in b["place"]["kind"] and overlap(known["files"][a["file"]], a["place"], b["place"]) for i, b in enumerate(changes) for a in changes[:i]):
            raise Bad("two changes in the same place")
        clicks += sum(FUNCTIONS[c["app"], c["function"]].clicks + 2 for n, c in enumerate(changes) if n not in together[1:]) - 2 + bool(together)
        clicks -= 4 * (sum(c["function"] == "look up" for c in changes) - ("from another file" in kinds))
        several = len(files_of) > 1
        if not several:
            changes = [{k: v for k, v in c.items() if k not in ("app", "file")} for c in changes]
        formulas = {"asked": rng.choice(("formula", "result"))} if any(c["function"].startswith("formula") for c in changes) else {}
        task = {"what": "table work", "kinds": kinds, "app": "several" if several else APPS[known["files"][path]["kind"]], "kept_out": False, "functions": [c["function"] for c in changes], "changes": changes} | formulas
        if together:
            task["together"] = True if len(changes) == 2 else together
        task = task | self.opened(changes, clicks, wanted, rng.random() < 0.4, lambda how, seen: how != "selected") if several else self.started(task | {"goal": {"file": path}}, wanted, ("selected",), clicks)
        if task["steps"] > LONGEST:
            raise Bad("too long")
        if several:
            task |= self.all_judged([(APPS[known["files"][p]["kind"]], p, [c for c in changes if c["file"] == p]) for p in files_of])
        else:
            goal, tested = self.judged(task["app"], path, changes)
            task |= {"goal": goal, "refused": tested}
        self.done.update(("work", first, wanted))
        return task

    def some_file(self, app: str) -> str:
        return self.rng.choice(sorted(p for p in self.places if APPS[self.known["files"][p]["kind"]] == app))

    def judged(self, app: str, path: str, changes: list[Row]) -> tuple[Row, int]:
        """The goal of changes in one file, and how many wrong solutions it refuses."""
        ways = self.ways(path, changes)
        tested = self.wrong(path, changes, ways)
        typed = [str(t) for c in changes if FUNCTIONS[app, c["function"]].typed for t in (c["value"]["typed"] if isinstance(c["value"], dict) else [c["value"]])]
        return {"file": path, "ways": ways} | ({"typed": typed} if typed else {}), tested

    def office_task(self, app: str, wanted: int, kept_out: bool = False) -> Row:
        rng = self.rng
        path = self.some_file(app)
        changes = [self.change(path, kept_out)]
        if changes[0]["function"] == "look up":
            # More numbers from the same file make it longer.
            others = [p for p in self.places[path] if p["kind"] == "corrected cell" and p["at"] != changes[0]["place"]["at"]]
            changes += [{"function": "look up", "place": p, "value": p["corrected"]} for p in rng.sample(others, min(len(others), (0, 0, rng.choice((0, 1)), rng.choice((2, 3)))[wanted]))]
        elif wanted == len(SHARES) - 1:
            changes = [self.change(path, kept_out, looks=True)]
            for _ in range(rng.choice((1, 2))):
                changes.append(self.change(path, kept_out, looks=True, but=tuple(c["place"]["says"] for c in changes)))
            if any(overlap(self.known["files"][path], a["place"], b["place"]) for i, a in enumerate(changes) for b in changes[:i]):
                raise Bad("two changes in the same place")
        task = self.started({"app": app, "functions": [c["function"] for c in changes], "kept_out": kept_out, "changes": changes, "goal": {"file": path}}, wanted)
        goal, tested = self.judged(app, path, changes)
        return task | {"goal": goal, "refused": tested}

    def several_task(self, wanted: int) -> Row:
        """Two changes, each in another program. The second one is among the files, or in a file that is still closed or open behind the first one."""
        rng, known = self.rng, self.known
        app = rng.choices([*AFTER], [PROGRAMS[a] for a in AFTER])[0]
        path = self.some_file(app)
        first = self.change(path, False) | {"app": app, "file": path}
        other = rng.choice(AFTER[app])
        if other == "files":
            path_b, behind = "", False
            second = self.among_files(first)
            action = files.BY_ID[second["function"]]
            clicks = 1 + second["place"]["path"].count("/") + (len(files.meant(second["place"])) if action.what != "folder" else 0) + action.clicks
        else:
            path_b, behind = self.some_file(other), rng.random() < 0.4
            second = self.change(path_b, False) | {"app": other, "file": path_b}
            clicks = (1 if behind else 3) + 1 + FUNCTIONS[other, second["function"]].clicks
        changes = [first, second]
        clicks += FUNCTIONS[app, first["function"]].clicks
        start = self.opened(changes, clicks, wanted, behind, lambda how, seen: how != "selected")
        goals = [self.judged(app, path, [first])]
        goals.append(self.judged(other, path_b, [second]) if path_b else ({"ways": [files.outcome(known, files.BY_ID[second["function"]], second["place"], second["value"])]} | ({"typed": [second["value"]]} if files.BY_ID[second["function"]].typed else {}), 1))
        typed = [t for goal, _ in goals for t in goal.pop("typed", ())]
        return {"app": "several", "functions": [c["function"] for c in changes], "kept_out": False, "changes": changes, "goal": {"parts": [goal for goal, _ in goals]} | ({"typed": typed} if typed else {}), "refused": sum(n for _, n in goals)} | start | {"seen": False}

    def among_files(self, first: Row) -> Row:
        """What happens to a file or a folder that the first change has nothing to do with. The note in which a number was looked up is not needed any more."""
        rng, known = self.rng, self.known
        note = first["value"]["path"] if first["function"] == "look up" and first["value"]["which"] == "new" else ""
        action = rng.choices(some := [a for a in files.ACTIONS if a.what == "file" or not note and "trash" not in a.what], [a.weight for a in some])[0]
        needed = {first["file"], *(first["value"][k] for k in ("path",) if isinstance(first["value"], dict) and k in first["value"])}
        places = [p for p in files.places(known) if p["kind"] == action.what and (p["path"] == note if note else not any(n == q or n.startswith(f"{q}/") for n in needed for q in files.meant(p)))]
        if not places:
            raise Bad("no place")
        place = rng.choice(places)
        value = action.value(rng, known, files.meant(place)[0]) if action.value else None
        if action.value and value is None:
            raise Bad("no value")
        return {"function": action.id, "place": place, "value": value, "app": "files"}

    def at_home(self, known: Row, action: files.Action, but: tuple[str, ...] = ()) -> Row:
        """A change with a file or a folder that has nothing to do with these paths."""
        some = [p for p in files.places(known) if p["kind"] == action.what and not any(a == b or a.startswith(f"{b}/") or b.startswith(f"{a}/") for a in files.meant(p) for b in but)]
        if not some:
            raise Bad("no place")
        place = self.rng.choice(some)
        value = action.value(self.rng, known, files.meant(place)[0]) if action.value else None
        if action.value and value is None:
            raise Bad("no value")
        if action.given.startswith("the path") and any(value == b or value.startswith(f"{b}/") for b in but):
            raise Bad("the changes get in each other's way")
        return {"function": action.id, "place": place, "value": value}

    def home_task(self, wanted: int) -> Row:
        """One thing in the file manager, two with the same file or folder, or several with different ones."""
        rng, known = self.rng, self.known | {"trash": []}
        some_action = lambda among: rng.choices(among, [a.weight for a in among])[0]
        count, action = rng.choice(((1,), (1,), (1, 2, 2, 2), (2, 2, 3))[wanted]), some_action(files.ACTIONS)
        if "trash" in action.what:
            known["trash"] = rng.sample([p for p, f in known["files"].items() if f["kind"] not in APPS], 3)
        changes = [self.at_home(known, action)]
        belong = count == 2 and action.id in files.NEXT and rng.random() < 0.7
        if belong and action.id == "view.new-folder":
            folder = f"{changes[0]['place']['path']}/{changes[0]['value']}"
            changes.append(self.at_home(known, files.BY_ID["view.cut"]) | {"value": folder})
        elif belong:
            second = files.BY_ID[rng.choice(files.NEXT[action.id])]
            place = files.next_place(changes[0], second)
            value = second.value(rng, known, place["path"]) if second.value else None
            if second.value and (value is None or second.typed and value == changes[0]["value"]):
                raise Bad("no value")
            changes.append({"function": second.id, "place": place, "value": value})
        while len(changes) < count:
            touched = tuple(p for c in changes for p in (*files.meant(c["place"]), *([c["value"]] if files.BY_ID[c["function"]].given.startswith("the path") else [])))
            changes.append(self.at_home(known, some_action([a for a in files.ACTIONS if "trash" not in a.what or known["trash"] and a.what == "in the trash"]), touched))
        goal, typed = files.after_all(known, changes), [c["value"] for c in changes if files.BY_ID[c["function"]].typed]
        if goal is None or len({*typed}) < len(typed):
            raise Bad("the changes get in each other's way")
        ways = [goal]
        if belong and action.id == "view.rename":
            # It may just as well be moved first.
            ways = [goal | {f"files {changes[1]['value']}/{Path(changes[0]['place']['path']).name}": None}]
        task = {"app": "files", "functions": [c["function"] for c in changes], "changes": changes, "goal": {"ways": ways} | ({"typed": typed} if typed else {}), "refused": 1, "trash": known["trash"]}
        return self.started(task, wanted, () if belong or count == 1 else ("selected",))

    def switch_task(self, app: str, wanted: int) -> Row:
        picked, start = switches.pick(self.rng, app, self.rng.choice(((1,), (1,), (1, 2, 2), (3, 4))[wanted]))
        changes = [{"function": s.id, "place": s.place, "value": value} for s, value in picked]
        kept = {"settings": switches.LIGHT | start} if app == "settings" else {"preferences": start} if start else {}
        return self.started({"app": app, "asked": self.rng.choice(("name", "state")), "functions": [s.id for s, _ in picked], "changes": changes, "goal": {"ways": [switches.goal(picked)]}, "refused": 1, "start": kept}, wanted)

    def started(self, task: Row, wanted: int, but: tuple[str, ...] = (), clicks: int | None = None) -> Row:
        """The task with a beginning from which it takes as many steps as wanted. `clicks` is how many it takes from where the first change can be made, if that is known."""
        changes, trash = task["changes"], task.pop("trash", None) or task.get("start", {}).get("trash", [])
        kept = {k: v for k, v in task.get("start", {}).items() if k in ("settings", "preferences")} | ({"trash": trash} if trash else {})
        if task["app"] in SWITCHED:
            picked = [(switches.BY_ID[task["app"], c["function"]], c["value"]) for c in changes]
            clicks = sum(s.clicks for s, _ in picked) + switches.between(picked)
            options = switches.begin(self.rng, picked, lambda: self.rng.choice(sorted(self.places)))
        elif task["app"] == "files":
            action = files.BY_ID[changes[0]["function"]]
            clicks, options = action.clicks + files.further(changes), begin_files(self.rng, self.known, action, changes[0]["place"])
        else:
            if clicks is None:
                clicks = sum(FUNCTIONS[task["app"], c["function"]].clicks for c in changes) + (2 if changes[0]["function"] != "look up" else -2) * (len(changes) - 1)
                if task.get("together"):
                    clicks = FUNCTIONS[task["app"], changes[0]["function"]].clicks + 1
            options = {how: found for how in BEGINNINGS if (found := begin(self.rng, self.known, task["goal"]["file"], changes, how))}
        some = sorted(how for how, (_, more, _) in options.items() if how not in but and bucket(more + clicks) == wanted)
        if not some:
            raise Bad("no beginning with this many steps")
        how = self.rng.choices(some, [BEGINNINGS[h] for h in some])[0]
        start, more, seen = options[how]
        return task | {"steps": more + clicks, "begins": how, "seen": seen, "start": start | kept}

    def again(self, task: Row, wanted: int) -> Row:
        """The same request from another beginning, if it makes sense there: what names no file needs the file in front."""
        if task["app"] == "several":
            raise Bad("one beginning is enough")
        if task["app"] in SWITCHED:
            return self.started(task, wanted, (task["begins"],)) | {"id": f"{task['id']}-again", "same_request": task["id"]}
        in_front = {"files": ("shown", "selected")}.get(task["app"], ("shown", "elsewhere", "far", "dialog", "selected"))
        if task["begins"] == "selected" or task["app"] == "files" and task["begins"] == "shown":
            raise Bad("it only makes sense there")
        but = [how for how in BEGINNINGS if how not in in_front] if task["begins"] in in_front else []
        return self.started(task, wanted, ("selected", task["begins"], *but)) | {"id": f"{task['id']}-again", "same_request": task["id"]}


def alike(function: str, value: Any) -> list[Any]:
    """The value, and others that nobody could tell from it: capitals of a word that is only heard, standing bars where only bars are asked for, five percent as 0.05 or as 5, and a picture that has a line of its own or not."""
    if function == "SearchDialog":
        return [value, *(value | {"replace": v} for v in {value["replace"].lower(), value["replace"].capitalize()} - {value["replace"]})]
    if function == "InsertObjectChart" and value["type"] == "bar":
        return [value, value | {"type": "column"}]
    if function == "formula growth" and "hundred" in value:
        return [value, value | {"formula": value["hundred"]}]
    return [value, value | {"below": True}] if function == "InsertGraphic" else [value]


def gives_nothing(outcome: Row) -> bool:
    """Whether a new formula gives an error or an empty cell with the numbers and words that stand there."""
    return any(isinstance(now, dict) and "formula" in now and not isinstance(was, dict) and (now["formula"][0] == "" or str(now["formula"][0]).startswith("error ")) for was, now in outcome.values())


def cells_of(file: Row, at: Row) -> set[tuple[int, int]] | None:
    """The cells of a sheet that a place covers, without anything beyond the table."""
    t = next(t for t in file["tabs"] if t["name"] == at["sheet"])
    last, wide = t["top"] + len(t["rows"]), len(t["headings"])
    if "rows" in at:
        return {(r, c) for r in range(at["rows"][0], at["rows"][1] + 1) for c in range(wide)}
    if "columns" in at:
        return {(r, c) for r in range(1, last + 1) for c in range(column(at["columns"][0]), column(at["columns"][1]) + 1)}
    if "cells" not in at:
        return None
    a, _, b = at["cells"].partition(":")
    (ca, ra), (cb, rb) = (re.fullmatch(r"([A-Z]+)(\d+)", x).groups() for x in (a, b or a))
    return {(r, c) for r in range(int(ra), min(int(rb), last) + 1) for c in range(column(ca), min(column(cb), wide - 1) + 1)}


def almost(file: Row, at: Row) -> list[Row]:
    """What somebody selects who stops too early or goes too far: one row or paragraph less or more, or only the part of a long column that is on the screen."""
    for key in ("rows", "paragraphs"):
        if key in at and at[key] != "all" and at[key][0] < at[key][1]:
            a, b = at[key]
            return [at | {key: [a, b - 1]}] + ([at | {key: [a, b + 1]}] if key == "rows" or b + 1 < len(file["blocks"]) and "words" in file["blocks"][b + 1] else [])
    if "sheet" not in at:
        return []
    out, t = [], next(t for t in file["tabs"] if t["name"] == at["sheet"])
    if "columns" in at:
        a, b = at["columns"]
        out += [at | {"columns": [a, letter(column(b) - 1)]}] if a != b else []
        return out + ([{"sheet": at["sheet"], "cells": f"{a}{t['top']}:{b}{ROWS_SHOWN - 5}"}] if len(t["rows"]) > LONG else [])
    if m := re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", at.get("cells", "")):
        a, first, b, last = m[1], int(m[2]), m[3], int(m[4])
        out += [at | {"cells": f"{a}{first}:{b}{n}"} for n in (last - 1, *([min(last - 2, first + ROWS_SHOWN)] if last - first > LONG else [])) if n > first]
        out += [at | {"cells": f"{a}{first}:{letter(column(b) - 1)}{last}"}] if a != b else []
    return out


def column(letters: str) -> int:
    return sum((ord(x) - 64) * 26**i for i, x in enumerate(reversed(letters))) - 1


def distance(file: Row, a: Row, b: Row) -> float:
    """How far two places are from each other: in rows and columns, in slides that count for ten each, or in lines of a text."""
    x, y = a["at"][0], b["at"][0]
    if file["kind"] == "xlsx":
        if x["sheet"] != y["sheet"]:
            return 99
        one, other = cells_of(file, x), cells_of(file, y)
        if not one or not other:
            return 0
        apart = lambda i: max(min(p[i] for p in other) - max(p[i] for p in one), min(p[i] for p in one) - max(p[i] for p in other))
        return max(apart(0), apart(1))
    if file["kind"] == "pptx":
        return 10 * abs(x["slide"] - y["slide"]) if a["kind"] != "all slides" != b["kind"] else 0
    if "table" in x or "table" in y or "all" in (x["paragraphs"], y["paragraphs"]):
        return 0
    return max(y["paragraphs"][0] - x["paragraphs"][1], x["paragraphs"][0] - y["paragraphs"][1])


def overlap(file: Row, a: Row, b: Row) -> bool:
    """Whether two changes of the looks would get in each other's way."""
    x, y = a["at"][0], b["at"][0]
    if file["kind"] == "xlsx":
        return x["sheet"] == y["sheet"] and bool((cells_of(file, x) or set()) & (cells_of(file, y) or set()))
    if file["kind"] == "pptx" or "table" in x or "table" in y:
        return x == y
    return "all" in (x["paragraphs"], y["paragraphs"]) or x["paragraphs"][0] <= y["paragraphs"][1] and y["paragraphs"][0] <= x["paragraphs"][1]


# How it is said and understood.


def about(task: Row, change: Row) -> tuple[str, str | None]:
    """The program and the file that a change is about. In a task with several of them, the change says it."""
    return change.get("app", task["app"]), change.get("file", task["goal"].get("file"))


def together(task: Row) -> list[int]:
    """Which two of the changes are one and the same for two places. In a task that is about nothing else, `together` is only true."""
    pair = task.get("together")
    return [0, 1] if pair is True else pair or []


def notes(task: Row) -> str:
    """Every change as what is so afterwards."""
    out, changes = [], [*task["changes"]]
    if pair := together(task):
        one, other = (changes[n]["place"]["says"].strip() for n in pair)
        changes[pair[0]] = changes[pair[0]] | {"place": {"says": SAY["together"].format(one=one, other=other)}}
        changes.pop(pair[1])
    for c in changes:
        app, path = about(task, c)
        if app in SWITCHED:
            s = switches.BY_ID[app, c["function"]]
            out.append(f"- {c['place']['says']} {s.does(c['value'])}{f' ({s.about})' if s.about else ''}")
            continue
        f = files.BY_ID[c["function"]] if app == "files" else FUNCTIONS[app, c["function"]]
        where = SAY["in_file"].format(name=Path(path).stem) if task["app"] == "several" and path else ""
        so = f.does.format(value=c["value"]) if app == "files" else SAY["result"]["column" if "heading" in c["value"] else "cell"].format(**c["value"]) if task.get("asked") == "result" and c["function"].startswith("formula") else does(f, c["value"])
        out.append(f"- {where}{c['place']['says'].strip()}: {so}")
    return "\n".join(out)


def table(t: Row, places: list[Row], brief: int) -> str:
    top, last, (first, near, other) = t["top"], t["top"] + len(t["rows"]), LEFT[brief]
    rows = {n: row for n, row in enumerate(t["rows"], top + 1)}
    here = [at for at in places if at.get("sheet") == t["name"]]
    if len(rows) > first + 30:
        ends = [int(n) for at in here if "columns" not in at for n in (at.get("rows") or re.findall(r"(?<=[A-Z])\d+", at.get("cells", "")))]
        some = random.Random(t["name"]).sample(range(top + first, last - 10), 3)
        seen = {*range(top + 1, top + first + 1), *(m for n in ends for m in range(n - near, n + near + 1)), *(m for n in some for m in range(n, n + other)), last - 2, last - 1, last}
        rows = {n: rows[n] for n in sorted(seen) if n in rows}
    if brief == 2 and not here:
        rows = {}
    # The letters stand at the headings, because a model loses count of the columns.
    out, before = [f"1 | {t['title']}"] if t["title"] else [], top
    for n, row in {top: [f"{letter(c)}: {h}" for c, h in enumerate(t["headings"])], **rows}.items():
        out += ["..."] * (n > before + 1) + [f"{n} | {' | '.join(f'{v:.6g}' if isinstance(v, float) else cut(v, 40) for v in row)}"]
        before = n
    more = [f"{n} | {' | '.join(map(str, row))}" for n, row in enumerate(t.get("below", ()), last + 1)]
    return "\n".join([*out, *["..."] * (before < last), *more, f"{last + 1 + len(more)} | empty from here on"])


def paragraphs(file: Row, places: list[Row], brief: int) -> list[str]:
    """Of a long text only the parts with the places are there in full, and of a very long one only what is next to them."""
    out, nth, point, part, parts = [], 0, 0, 0, []
    for n, b in enumerate(file["blocks"]):
        part += "style" in b
        parts.append(part)
        if "table" in b:
            out.append(f"{n}: a table\n" + "\n".join(f"row {r}: {' | '.join(map(str, row))}" for r, row in enumerate(b["table"], 1)))
            continue
        nth, point = (0, 0) if "style" in b else (nth, point + 1) if "list" in b else (nth + 1, 0)
        out.append(f"{n} ({b['style'].lower() if 'style' in b else f'point {point} of a list with {LISTS[b['list']]}' if 'list' in b else f'paragraph {nth} of this part'}): {b['words']}")
    ends = [at["paragraphs"] for at in places if isinstance(at.get("paragraphs"), list)]
    full = lambda n: "style" in file["blocks"][n] or any(a - 2 <= n <= b + 2 or brief == 1 and parts[n] in parts[a : b + 1] for a, b in ends)
    return [x if not brief or full(n) else cut(x, 60) for n, x in enumerate(out)]


def shows(path: str, file: Row, places: list[Row]) -> str:
    """The contents of a file with the numbers by which the reading model names a place, shortened as far as it takes."""
    if file["kind"] == "pptx":
        return f"The presentation “{path}”:\n" + "\n".join(f"{n} title: {s['title']}\n{n} text: {' / '.join(s.get('points') or [s.get('subtitle', '')])}" for n, s in enumerate(file["slides"], 1))
    for brief in range(len(LEFT)):
        extent = lambda t: f"headings in row {t['top']}, entries in rows {t['top'] + 1} to {t['top'] + len(t['rows'])}{', and the row for the totals below them' if t.get('below') else ''}"
        out = "\n\n".join(f"The spreadsheet “{path}”, tab “{t['name']}”, {extent(t)}:\n{table(t, places, brief)}" for t in file["tabs"]) if file["kind"] == "xlsx" else "\n".join([f"The document “{path}”:", *paragraphs(file, places, brief)])
        # Models cut words into pieces of a few letters, but take digits and Chinese characters one by one.
        if sum(0.3 if c.isalpha() and c < "\u2e80" or c == " " else 1 for c in out) < TOKENS_READ:
            break
    return out


def pages(app: str, start: Row) -> str:
    """All pages of the settings with what is on them and how it is at the start."""
    now, out = {k: v for kind in ("settings", "preferences") for k, v in start.get(kind, {}).items()}, []
    for page in dict.fromkeys(s.page for s in switches.SWITCHES if s.app == app):
        out.append(f"{switches.WHERE[app].removeprefix('in ')}, page “{page}”:")
        out += [f"- “{s.name}”{f', {s.group}' if s.group else ''}{f' ({s.about})' if s.about else ''}: {s.now(now)} (choices: {', '.join(s.options)})" for s in switches.SWITCHES if (s.app, s.page) == (app, page)]
    return "\n".join(out)


def computer(known: Row, task: Row) -> str:
    if task["app"] in SWITCHED:
        return pages(task["app"], task["start"])
    listing = "Files and folders on the computer:\n" + "\n".join(files.paths(known | {"trash": task["start"].get("trash", [])}))
    if task["app"] == "files":
        return listing + ("\n\nIn the trash:\n" + "\n".join(task["start"]["trash"]) if task["start"].get("trash") else "")
    paths = [p for c in task["changes"] for p in (about(task, c)[1], c["value"]["path"] if c["function"] == "look up" else None) if p]
    places = lambda path: [c["place"]["at"][0] for c in task["changes"] if about(task, c)[1] == path and "at" in c["place"]]
    return "\n\n".join([listing, *(shows(path, known["files"][path], places(path)) for path in dict.fromkeys(paths))])


def named(file: Row, place: Row) -> tuple[str, set[str]]:
    """The tab, and the ways in which the reading model may name this place."""
    at, kind = place["at"][0], place["kind"]
    if file["kind"] == "xlsx":
        t = next(t for t in file["tabs"] if t["name"] == at["sheet"])
        if kind in (*NEW_COLUMN, "under a column"):
            col, row = re.match(r"([A-Z]+)(\d+)", at["cells"]).groups()
            # Nothing else is in this column, or below it.
            return at["sheet"], {col, *(f"{col}{n}" for n in (range(1, int(row) + 1) if kind in NEW_COLUMN else (int(row), int(row) + 1)))}
        if kind == "empty cells":
            return at["sheet"], {re.match("[A-Z]+", at["cells"])[0]}
        first, last = t["top"] + 1, t["top"] + len(t["rows"])
        if kind in RESULTS:
            (a, _, b), col = at["cells"].partition(":"), re.match("[A-Z]+", at["cells"])[0]
            return at["sheet"], {col, at["cells"], f"{col}{first - 1}:{b}"} if b else {a}
        if kind.startswith("rest of"):
            a, b = at["cells"].split(":")
            return at["sheet"], {at["cells"], f"{a}:{b.rstrip('0123456789')}"}
        if kind.startswith("some columns"):
            a, b = at["columns"]
            return at["sheet"], {f"{a}:{b}", *(f"{a}{x}:{b}{y}" for x in (1, first - 1, first) for y in (last, last + len(t.get("below", ()))))}
        if kind in ("tab", "tabs", "table", "list", "headings and above", "pivot source"):
            return "" if kind == "tabs" else at["sheet"], {"*"}
        if "columns" in at or kind in ("sorted column", "notes"):
            col = at["columns"][0] if "columns" in at else re.match("[A-Z]+", at["cells"])[0]
            return at["sheet"], {col}
        if "rows" in at or kind in ("header", "title row"):
            a, b = at.get("rows") or [int(re.search(r"\d+", at["cells"])[0])] * 2
            return at["sheet"], {str(a)} if a == b else {f"{a}:{b}"}
        if kind == "chart columns":
            (a, top), (b, last) = (re.fullmatch(r"([A-Z]+)(\d+)", x).groups() for x in at["cells"].split(":"))
            return at["sheet"], {at["cells"], f"{a}:{b}", f"{a}{int(top) + 1}:{b}{last}", f"{a},{b}"}
        return at["sheet"], {at["cells"]} | ({"1", f"A1:{letter(len(t['headings']) - 1)}1"} if kind == "title" else set())
    if file["kind"] == "pptx":
        n = at["slide"] + 1
        return "", {"*"} if kind == "all slides" else {f"{n} title"} if kind.startswith("slide title") else {f"{n} text"} if kind.startswith("slide body") else {str(n)}
    if at.get("paragraphs") == "all":
        return "", {"*"}
    if "table" in at:
        i = next(i for i, b in enumerate(file["blocks"]) if "table" in b)
        letters, row = re.match(r"([A-Z]+)(\d+)", at["cells"]).groups()
        return "", {"table", str(i)} if kind == "whole table" else {f"row {row}, column {ord(letters) - 64}"} if kind == "corrected cell" else {f"row {row}"} if kind == "table row" else {f"row {row}, cells 1-2"} if kind == "cells of a table" else {f"column {ord(letters) - 64}"}
    a, b = at["paragraphs"]
    return "", {f"{a} {norm(at['words'])}"} if "words" in at else {str(a)} if a == b else {f"{a}-{b}"}


def understood(file: Row, place: Row, where: str) -> str:
    """The place as the reading model wrote it, in the form of `named`."""
    kind = place["kind"]
    # The reading model copies these two words from what it was told.
    where = re.sub(r"^(\d+)\W+some words\b\W*", r"\1 ", where.strip()).strip()
    if kind in ("slide", "later slide") and (m := re.fullmatch(r"(?:slide )?(\d+)\W+(?:title|text)", where.lower())):
        return m[1]
    if kind == "table column" and (m := re.search(r"(?:column|cell) (\d+)", where)):
        return f"column {m[1]}"
    if kind == "corrected cell" and file["kind"] == "docx" and (m := re.search(r"row (\d+)\W+(?:column|cell) (\d+)", where)):
        return f"row {m[1]}, column {m[2]}"
    if kind == "cells of a table" and (m := re.search(r"row (\d+)\W+cells? 1\D+2\b", where)):
        return f"row {m[1]}, cells 1-2"
    if file["kind"] == "xlsx":
        cells = where.upper().replace("$", "").replace("-", ":")
        if kind in ("cells below each other", "chart columns") or kind.startswith(("block", "some columns")):
            return re.sub(r"\s*(,|&|AND)\s*", ",", cells)
        if (m := re.fullmatch(r"([A-Z]+)(\d+):\1(\d*)", cells)) and (kind.startswith("rest of") or int(m[2]) > next(t for t in file["tabs"] if t["name"] == place["at"][0]["sheet"])["top"] + 1 and kind not in NEW_COLUMN):
            return cells
        if kind == "empty cells" and len(columns := {*re.findall(r"[A-Z]+(?=\d|\W|$)", cells)}) == 1:
            return columns.pop()
        if kind in ("two rows", "some rows") and (m := re.fullmatch(r"[A-Z]*(\d+):[A-Z]*(\d+)", cells)) and m[1] != m[2]:
            return f"{m[1]}:{m[2]}"
        if m := re.fullmatch(r"([A-Z]+)(?:\d+)?:\1(?:\d+)?", cells):
            return m[1]
        if m := re.fullmatch(r"[A-Z]+(\d+):[A-Z]+\1|(\d+):\2", cells):
            return m[1] or m[2]
        return cells
    if file["kind"] == "docx" and (m := re.fullmatch(r"(\d+)[:.,]?\s+(\D.*)", where)):
        return f"{m[1]} {norm(m[2])}"
    return where.lower().replace("slide ", "").strip()


def same_value(f: Any, wanted: Any, got: str) -> bool:
    if wanted is None:
        return True
    if f.id.startswith("formula"):
        return bool(re.search("=.+", got))
    if f.id == "fill the empty cells":
        return norm(got) in ({"0", "zero", "零"} if wanted["value"] == 0 else {norm(wanted["value"])})
    if f.id == "look up" and isinstance(wanted["value"], str):
        return norm(wanted["value"]) in norm(got)
    if f.id == "look up":
        numbers = re.findall(r"-?\d[\d,]*(?:\.\d+)?", got)
        return bool(numbers) and float(numbers[-1].replace(",", "")) == wanted["value"]
    if f.id == "InsertTable":
        sizes = {k: re.search(rf"(\d+)\W*{k[:3]}|{k[:3]}\w*\W*(\d+)", got.casefold()) for k in wanted}
        return all(m and int(m[1] or m[2]) == wanted[k] for k, m in sizes.items())
    if f.id == "SearchDialog":
        find, by = norm(got).find(norm(wanted["find"])), norm(got).rfind(norm(wanted["replace"]))
        return -1 < find < by
    if f.id == "InsertObjectChart":
        kinds = {"column": ("column",), "bar": ("bar", "column"), "line": ("line",), "pie": ("pie",)}[wanted["type"]]
        return any(k in got.casefold() for k in kinds) and norm(wanted["title"]) in norm(got)
    if f.id == "DataDataPilotRun":
        words = norm(got)
        return norm(wanted["rows"]) in words and norm(wanted["data"]) in words and (wanted["how"] in words or wanted["how"] == "sum" and not re.search("average|count|min|max", words))
    if f.id == "InsertGraphic":
        return norm(wanted["name"]) in norm(got)
    if f.id == "DataSort":
        return -1 < norm(got).find(norm(wanted["first"])) < norm(got).rfind(norm(wanted["second"]))
    if f.id in ("RowHeight", "ColumnWidth", "SetRowHeight"):
        m = re.search(r"([\d.]+)\s*(cm|in|厘米|英寸|\"|centi)", got)
        return bool(m) and hundredths(wanted) == hundredths(f"{m[1]} {'cm' if m[2] in ('cm', '厘米', 'centi') else 'in'}")
    if isinstance(wanted, int):
        return bool(m := re.search(r"\d+", got)) and int(m[0]) == wanted
    return norm(got) in {norm(str(wanted)), *([norm(wanted.rsplit("/", 1)[-1])] if f.given == files.BY_ID["view.cut"].given else [])}


def formula_in(got: str) -> str:
    """The formula in an answer. In JSON models write texts in single quotes, or in the ones of their language."""
    formula = re.search("=.+", re.sub("[“”„‘’]", "'", got))[0]
    return re.sub(r"'([^'!]*)'(?!!)", r'"\1"', formula)


def joined(answers: list[Row]) -> list[Row]:
    """One change for each place: a list of places is several, and rows, columns or paragraphs that follow each other are one."""
    out: list[Row] = []
    lists = lambda where: re.split(r"\s*(?:,|&|\band\b)\s*", where) if re.fullmatch(r"[A-Z]*\d*(\s*(,|&|and)\s*[A-Z]*\d*)+", where) else [where]
    span = lambda a: [int(n) for n in a["where"].replace("-", ":").split(":")] if re.fullmatch(r"\d+([:-]\d+)?", a["where"]) else []
    wide = lambda a: [column(n) for n in re.split("[:-]", a["where"])] if a["tab"] and re.fullmatch(r"[A-Z]+([:-][A-Z]+)?", a["where"]) else []
    for a in (a | {"where": where} for a in answers for where in lists(a["where"].strip())):
        last = out[-1] if out else a
        if last is not a and a["change"] == last["change"] and (a["file"], a["tab"], a["value"]) == (last["file"], last["tab"], last["value"]) and span(a) and span(last) and span(a)[0] == span(last)[-1] + 1:
            out[-1] = last | {"where": f"{span(last)[0]}{':' if a['tab'] else '-'}{span(a)[-1]}"}
        elif last is not a and a["change"] == last["change"] and (a["file"], a["tab"], a["value"]) == (last["file"], last["tab"], last["value"]) and wide(a) and wide(last) and wide(a)[0] == wide(last)[-1] + 1:
            out[-1] = last | {"where": f"{letter(wide(last)[0])}:{letter(wide(a)[-1])}"}
        else:
            out.append(a)
    return out


def misread(known: Row, task: Row, answer: Row, check: Callable[[Row, str], bool]) -> list[str]:
    """Why what the reading model understood is not what was meant. `check` says whether a formula it wrote gives the right thing."""
    # The reading model calls many requests for a formula or for several rows vague, also when it knows exactly what is meant.
    if answer["sounds"] not in ("clear", "vague" if task.get("what") in ("range", "table work") or any(f.startswith(("formula", "look up")) for f in task["functions"]) else ""):
        return [f"it sounds {answer['sounds']}"]
    left = [a for a in answer["changes"] if a["change"] != "open" and not (a["change"] == "other" and re.match(r"(please )?close (that|the|this) |关掉|关闭|把.{0,8}关", a["value"].strip().lower()))]
    if any(c["place"]["kind"] in NEW_COLUMN for c in task["changes"]):
        # Whether the heading is said is checked with all the other words that are typed.
        headings = {norm(c["value"]["heading"]) for c in task["changes"] if c["place"]["kind"] in NEW_COLUMN}
        left = [a for a in left if norm(a["value"]) not in headings]
        # An empty column behind the last one is there already.
        ends = {(t["name"], letter(len(t["headings"]) + n)) for c in task["changes"] if (path := about(task, c)[1]) for t in known["files"][path].get("tabs", ()) for n in (-1, 0)}
        left = [a for a in left if a["change"] != "InsertColumnsAfter" or (a["tab"], re.sub(r"\d.*", "", a["where"].strip().upper())) not in ends]
    if task.get("together") or any(c["place"]["kind"] in ("two rows", *RANGED["block"]) for c in task["changes"]):
        left = joined(left)
    if any(about(task, c)[0] == "files" for c in task["changes"]):
        there = {*files.paths(known)}
        left = [a | {"file": f} for a in left for some in [re.split(r"\s*[,;]\s*|\s+and\s+", a["file"])] for f in (some if len(some) > 1 and {f.strip("/ ") for f in some} <= there else [a["file"]])]
    problems = []
    for c in (x for c in task["changes"] for x in (files.apart(c) if about(task, c)[0] == "files" else [c])):
        app, path = about(task, c)
        f = files.BY_ID[c["function"]] if app == "files" else switches.BY_ID[app, c["function"]] if app in SWITCHED else FUNCTIONS[app, c["function"]]

        def fits(a: Row) -> str:
            looked_up = c["function"] == "look up"
            # A number that is put into one cell may also be understood as =205 or as 73 -> 205.
            if a["change"] != called(c["function"]) and not (looked_up and a["change"] in ("formula", called("SearchDialog"))):
                return f"somebody who hears it does something else ({a['change']})"
            if app in SWITCHED:
                return "" if norm(a["value"]) == norm(c["value"]) else f"it does not say this clearly: {c['place']['says']} {f.does(c['value'])}"
            if app == "files":
                if a["file"].strip("/ ") not in (c["place"]["path"], *c["place"].get("also", ())) and c["place"]["kind"] != "whole trash":
                    return f"it is not clear that this is meant: {c['place']['says']}"
            else:
                file = known["files"][path]
                tab, wheres = named(file, c["place"])
                got = understood(file, c["place"], a["where"])
                if a["file"] != path or tab and a["tab"] != tab or not {"*", got, f"{got} {norm(a['value'])}"} & wheres:
                    return f"it is not clear that this is meant: {c['place']['says']}"
            # Which number it is follows from the cell and the file where it stands.
            right = looked_up and a["source"] == c["value"]["path"] or same_value(f, c["value"], a["value"]) and (not c["function"].startswith("formula") or check(c, formula_in(a["value"])))
            return "" if right else f"it does not say this clearly: {does(f, c['value']) if app != 'files' else c['value']}"

        answers = [fits(a) for a in left]
        if "" in answers:
            left.pop(answers.index(""))
        else:
            problems.append(f"{answers[0]} (understood: {json.dumps(left[0], ensure_ascii=False)})" if answers else "it leaves something out")
    return problems + [f"it asks for something else as well ({a['change']})" for a in left if not problems]


def unspoken(known: Row, contents: str, typed: list[str], said: str) -> str:
    """What is wrong with a request that nobody would say out loud like this, or nothing. Words that stand in the files may be said as they stand there."""
    rest = said
    for words in typed:
        rest = rest.replace(words, " ")
    if (known["lang"] == "zh") != chinese(said) or re.search(r"[\[\]{}<>*#_/\\\n]", rest):
        return f"only plain {LANGUAGES[known['lang']]}: nobody says signs such as _ or /, and a name on the screen is said without them"
    for m in re.finditer(r"(?<![A-Za-z\d])\d[\d.,:]*(?![A-Za-z\d])", rest):
        # The more digits, the less it takes to see that it is a name from the screen.
        more = 1 if len(m[0]) > 2 else 2
        if not any(len(near) >= len(m[0]) + more and near in contents for near in (rest[max(0, m.start() - more) : m.end()], rest[m.start() : m.end() + more])):
            return "the numbers are written with digits and not as words"
    if re.search(r"\.(xlsx|docx|pptx|pdf|png|txt|zip|csv)(?![A-Za-z])", rest, re.IGNORECASE):
        return "nobody says the ending of a file"
    if hit := next((n for f in known.get("files", {}).values() for n in f.get("names", ()) if (n in said if chinese(n) else re.search(rf"\b{re.escape(n)}\b", said, re.IGNORECASE))), None):
        return f"it says the name of a person, {hit}"
    me = known["me"]["name"]
    if me and any(name.casefold() in said.casefold() and name.casefold() not in contents.casefold() for name in ([me, *(me[0] + title for title in ("老师", "经理", "总", "工", "哥", "姐", "先生", "女士", "医生", "主管"))] if chinese(me) else [me, me.split()[0]])):
        return "it says the name of the person who is speaking"
    foreign = [w for w in re.findall(r"[A-Za-z]{2,}", rest) if w.casefold() not in f"{contents} {FONTS} pdf ppt excel word".casefold()] if known["lang"] == "zh" else []
    return f"these words are not {LANGUAGES[known['lang']]}: {', '.join(foreign)}" if foreign else ""


def slip(task: Row, known: Row, said: str) -> str:
    """What the reading model lets pass although it is not so, or nothing."""
    if m := re.search(r"[A-Z]{9,}|\d(\.\d+)?E[-+]?\d+|\d+x\d+", said):
        return f"nobody can say “{m[0]}” out loud"
    if (m := re.search(r"\b(active|current|open|selected|visible) (tab|sheet)\b", said, re.IGNORECASE)) and any(norm(t["name"]) == m[1].casefold() for f in known.get("files", {}).values() for t in f.get("tabs", ())):
        return f"“{m[0]}” sounds like the one that is open, and not like one with the name “{m[1]}”"
    if any(len(name) >= (16 if chinese(name) else 59) and norm(name) in norm(said) for path in known.get("files", {}) if (name := Path(path).stem)):
        return "the name of the file is cut off at its end, and too long to be said as a whole"
    if part := next((x for path, f in known.get("files", {}).items() if (x := cut_off(path, f)) and re.search(rf"\b{x}\b", said, re.IGNORECASE)), ""):
        return f"the name of the file is cut off at its end, and “{part}” is no word"
    if re.search(r"语气|口语|随口|\bcasual|\btone\b", said):
        return "it says how it is meant to sound"
    if re.search(r"(中文|汉字|大写)数字|数字.{0,6}(写成|用|以).{0,4}(大写|汉字|中文)|(用|写成|换成)汉字|阿拉伯数字|\bin words\b|\bspell(ed)?\b.{0,12}\bout\b", said, re.IGNORECASE):
        return "it says how numbers are to be written, which nobody asked for"
    if len(re.findall(r"[\u4e00-\u9fff]|[^\W_\u4e00-\u9fff]+", said)) < (5 if chinese(said) else 3):
        return "it is too short to say what is to be done"
    if task.get("asked") in ("formula", "result") and bool(re.search("formula|function|公式|函数", said, re.IGNORECASE)) != (task["asked"] == "formula"):
        return "it does not ask for a formula" if task["asked"] == "formula" else "it speaks of a formula, which this person does not know about"
    if task.get("asked") == "state" and (names := [s.name for c in task["changes"] if " " in (s := switches.BY_ID[task["app"], c["function"]]).name and norm(s.name) in norm(said)]):
        return f"it says “{names[0]}”, and this person does not know that it is called that"
    if any(c["place"]["kind"] in NEW_COLUMN for c in task["changes"]) and not re.search(r"\b(each|every|all|whole|entire|down|throughout|rows|per|for the rest)\b|[每都全整各逐]|所有|往下", said, re.IGNORECASE):
        return "it does not say that every row of the table gets one"
    if any(not spoken.says(said, r, known["lang"]) and not re.search(rf"(?<!\d){r}(?!\d)", said) for r in far_down(task, known)):
        return "it does not say the number of the row, which is far down in the table"
    for c in task["changes"]:
        place = c["place"]
        if place["kind"] == "under a column" and not re.search(r"\b(under|below|beneath|bottom|end|foot|last|empty|blank|total\w*|row|cell|here|[A-Z]{1,2}\d+)\b|下|底|末|最后|空|[合总]计|行|格|这里|[A-Z]\d", said, re.IGNORECASE):
            return "it does not say where the result is to stand"
        if place["kind"].startswith("slide body") and re.search(r"[这那]行字|\bth(is|at) line\b", said):
            return "the text under a title is more than one line"
        if c["function"] == "InsertObjectChart" and chinese(said) and re.search({"column": "条形", "bar": "柱"}.get(c["value"]["type"], "柱|条形"), said):
            return "columns that stand are 柱状图, and bars that lie are 条形图"
        if c["function"] == "InsertGraphic" and re.search(r"换成|替换|\b(replace|swap)", said):
            return "there is no picture yet that a new one could replace"
        if c["function"] == "AlignMiddle" and not re.search(r"上下|垂直|竖直|往[上下]|向[上下]|\b(up|down|vertical\w*|height)\b", said, re.IGNORECASE):
            return "it does not say that the box only goes up or down"
        if c["function"] == "InsertTable" and re.search(r"[这那该新]个?表|\b(this|that|the new) table\b", said, re.IGNORECASE) and any("table" in o["place"]["says"] for o in task["changes"] if o is not c):
            return "it is not clear which of the two tables is meant, the new one or the one that is there"
        if c["function"].startswith("MoveSlide") and re.search(r"文字|\btexts?\b", said, re.IGNORECASE):
            return "the whole slide moves, and not only what is written on it"
        if c["function"] in ("MoveSlideUp", "MoveSlideDown"):
            titles, here = [norm(s["title"]) for s in known["files"][about(task, c)[1]]["slides"]], place["at"][0]["slide"]
            if any(t in norm(said) and t not in titles[here] for t in titles):
                return "it names another slide than the one that moves"
            if slides_in(said, known["lang"], len(titles)) - {here, here + (-1 if c["function"] == "MoveSlideUp" else 1)} or re.search(r"\b(before|after|above|below) (the current|this) slide|当前[这那]?一?[张页]幻?灯?片?的?[前后上下]", said, re.IGNORECASE):
                return "the slide only moves by one place, and not to where this says"
    return ""


def cut_off(path: str, file: Row) -> str:
    """The rest of a word at the end of the name of a file from elsewhere, or nothing."""
    words = lambda x: re.findall(r"[^\W\d_]+", x.casefold())
    last, title = words(Path(path).stem)[-1:], words(file.get("title_of_source", ""))
    return last[0] if last and not chinese(last[0]) and last[0] not in title and any(w.startswith(last[0]) for w in title) else ""


def far_down(task: Row, known: Row) -> list[int]:
    """The first rows of the places that nobody finds without a number."""
    some = [(known["files"][path], c["place"]) for c in task["changes"] if (path := about(task, c)[1]) and path.endswith(".xlsx") and c["place"]["kind"] != "under a column"]
    return [row for file, place in some if (cells := cells_of(file, place["at"][0])) and (row := min(r for r, _ in cells)) > FAR_DOWN]


def slides_in(said: str, lang: str, count: int) -> set[int]:
    """The slides that are named by their number, counted from 0."""
    if lang == "zh":
        return {n for n in range(count) if re.search(rf"第({spoken.number(n + 1, lang)}|{n + 1})[张页]", said)}
    out = set()
    for n in range(count):
        *tens, last = spoken.number(n + 1, lang).split("-")
        nth = "[- ]".join([*tens, spoken.ORDINAL.get(last, last + "th")])
        if re.search(rf"\bslides? (number )?({'[- ]'.join([*tens, last])}|{n + 1})(?![- ]?({'|'.join(spoken.SMALL[1:10])}))\b|\b{nth} (slide|one)\b", said, re.IGNORECASE):
            out.add(n)
    return out


def recognized(known: Row, path: str, said: str) -> bool:
    """Whether enough of the name of this file is said to find it: two words, or four Chinese characters in a row, and not only what other files of its kind have as well."""
    def pieces(p: str) -> set[str]:
        name = Path(p).stem.casefold()
        if chinese(name):
            name = norm(name)
            return {name[i : i + 4] for i in range(max(1, len(name) - 3))}
        return {w for w in re.findall(r"[^\W_]{3,}", name) if w not in SMALL_WORDS}

    mine, others = pieces(path), [pieces(p) for p, f in known["files"].items() if p != path and f["kind"] == known["files"][path]["kind"]]
    found = {x for x in mine if (x in norm(said) if chinese(x) else re.search(rf"(?<![a-z]){re.escape(x)}", said.casefold()))}
    return len(found) >= (1 if chinese(Path(path).stem) else min(2, len(mine))) and not any(found <= x for x in others)


def hidden(task: Row) -> list[str]:
    """The files that a request has to name, because the screen does not show them: the one that is changed, and the one in which a number is looked up."""
    front = [one["file"] for one in task["start"].get("open", ())][-1:]
    paths = [path for c in task["changes"] if (path := about(task, c)[1])]
    return [*dict.fromkeys([p for p in paths if front != [p]] + [c["value"]["path"] for c in task["changes"] if c["function"] == "look up"])]


def ask(model: Model, system: str, prompt: str, form: Row, temperature: float, seed: int) -> Row:
    for n in range(3):
        try:
            return model.ask(system, prompt, form, temperature=temperature, seed=seed + n, tokens=1200)
        except Unfinished:
            continue
    raise Bad("no answer")


def listen(task: Row, known: Row, request: str, reader: Model, check: Callable[[Row, str], bool]) -> list[str]:
    """What keeps somebody who hears this request and sees the screen from doing what was meant. The reading model says what it takes the request for."""
    app = task["app"]
    if why := unnamed(task, known, request):
        return [why]
    if app in SWITCHED:
        names = [s.id for s in switches.SWITCHES if s.app == app]
        form = record(sounds=SOUNDS, changes=listed(record(change={"enum": [*names, "open", "other"]}, value=text(80)), 0, 5))
        prompt = SAY["read"].format(contents=computer(known, task), screen=screen(known, task["start"], task["changes"]), changes="\n".join([SAY["switch"], SAY["open"], SAY["other"]]), request=request, where=SAY["where"]["switched"])
        return misread(known, task, ask(reader, SAY["reader"], prompt, form, 0.0, 0), check)
    listing, one, where = answers(task, known)
    prompt = SAY["read"].format(contents=computer(known, task), screen=screen(known, task["start"], task["changes"]), changes=listing, request=request, where=where)
    return misread(known, task, ask(reader, SAY["reader"], prompt, record(sounds=SOUNDS, changes=listed(one, 0, 6)), 0.0, 0), check)


def unnamed(task: Row, known: Row, said: str) -> str:
    return next((f"nobody can tell that the file “{Path(p).stem}” is meant" for p in hidden(task) if not recognized(known, p, said)), "")


def answers(task: Row, known: Row) -> tuple[str, Row, str]:
    """What can be done in the programs that a task is about, the form in which the reading model names one change, and how it names the place."""
    apps = [*dict.fromkeys(about(task, c)[0] for c in task["changes"])]
    options = {called(f.id): f for app in reversed(apps) for f in ([f for f in files.ACTIONS if f.what != "several files" and not f.id.endswith(" folder") or f.id == "view.rename folder"] if app == "files" else [f for (a, _), f in FUNCTIONS.items() if a == app and not f.id.startswith("formula")])}
    listing = "\n".join([SAY["lookup"] if f.id == "look up" else f"{name} = {f.does}" + (f" (value: {f.given})" if f.given else "") for name, f in options.items()] + ([SAY["formula"]] if "scalc" in apps else []) + [SAY["open"], SAY["other"]])
    names = [*options, *(["formula"] if "scalc" in apps else []), "open", "other"]
    office = [p for p, f in known["files"].items() if f["kind"] in APPS]
    tabs = [t["name"] for p in office for t in known["files"][p].get("tabs", ())]
    source = {"source": {"enum": ["", *office]}} if "look up" in task["functions"] else {}
    one = record(change={"enum": names}, **source, file=text(200) if "files" in apps else {"enum": office}, tab={"enum": ["", *dict.fromkeys(tabs)]}, where=text(120), value=text(200))
    return listing, one, " ".join(SAY["where"][app] for app in apps)


def made_clear(task: Row, known: Row) -> list[str]:
    """What the words have to make clear, so that somebody who does not see these notes finds the file and the place."""
    changes = task["changes"]
    looked_up = [c["value"]["path"] for c in changes if c["function"] == "look up"]
    rules = [SAY["looked_up" if p in looked_up else "file_said"].format(name=Path(p).stem) for p in hidden(task)]
    for place in (c["place"] for c in changes if c["function"].startswith("formula")):
        rules.append((SAY["asked"][task["asked"]] if "asked" in task else SAY["formula_said"]) + (SAY["here"] if task["start"].get("selected") else SAY["cell_said"].format(cell=place["at"][0]["cells"]) if place["kind"] == "beside the table" else SAY["every_row"] if place["kind"] in NEW_COLUMN else ""))
    if any(known["files"][path].get("names") for c in changes if (path := about(task, c)[1])):
        rules.append(SAY["no_people"])
    return [*dict.fromkeys([*rules, *(SAY["far_down"].format(row=r) for r in far_down(task, known))])]


def say(task: Row, known: Row, writer: Model, reader: Model, rng: random.Random, check: Callable[[Row, str], bool]) -> Row:
    """Has the request written, and written again until the reading model understands exactly what was meant."""
    app, changes = task["app"], task["changes"]
    where, contents = screen(known, task["start"], changes), computer(known, task)
    rules = [SAY["switch_said"][task["asked"]] if app in SWITCHED else SAY["chosen"] if task["start"].get("selected") else SAY["not_chosen"], *made_clear(task, known)]
    if typed := task["goal"].get("typed", []):
        rules.append(SAY["exact"].format(words=", ".join(typed)))
    problems: list[str] = []
    seen: list[str] = []
    style = rng.choice(SAY["styles"])
    for n in range(TRIES):
        told = "".join(f"{r}\n" for r in rules + ([SAY["again"].format(why="; ".join(dict.fromkeys(p.split(" (understood")[0] for p in problems)))] if problems else []))
        prompt = SAY["request"].format(job=known["me"]["job"] or "an office worker", screen=where, notes=notes(task), rules=told, style=style)
        request = ask(writer, SAY["write"].format(language=LANGUAGES[known["lang"]]), prompt, record(request=text(400, 4)), 0.8, rng.randrange(1 << 30))["request"]
        request = re.sub("[“”\"]", "", request).strip()
        missing = [w for w in typed if norm(w) not in norm(request)]
        problem = f"these words are missing: {', '.join(missing)}" if missing else unspoken(known, contents, typed, request) or slip(task, known, request)
        why = [problem] if problem else listen(task, known, request, reader, check)
        if not why:
            return {"request": request, "tries": n + 1}
        problems += why
        seen += [f"{request} -> {w}" for w in why]
    raise Bad("nobody understands it:" + "".join(f"\n        {x}" for x in seen))


def pointless(task: Row, known: Row, *models: Model) -> str:
    """Why new words have nothing to do with their file, or why the result of a formula means nothing."""
    for c in task["changes"]:
        app, path = about(task, c)
        f = FUNCTIONS.get((app, c["function"]))
        formula = bool(f) and f.id.startswith("formula")
        if not f or not (formula or f.typed or f.id == "SearchDialog") or f.id == "fill the empty cells" and c["value"]["value"] in (0, *NOTHING[known["lang"]]):
            continue
        alone = {"app": app, "changes": [c], "goal": {"file": path}, "start": {"open": []}}
        prompt = SAY["sense"]["result" if formula else "words"].format(contents=computer(known, alone), name=Path(path).stem, note=notes(alone))
        form = record(stand_for=text(200), called=text(80), judged={"enum": ["useful", "odd", "meaningless"]}) if formula else record(file=text(160), words=text(160), judged={"enum": ["fit", "loose", "unrelated"]})
        judged = [ask(model, SAY["sense"]["judge"], prompt, form, 0.0, 1)["judged"] for model in models]
        if {"meaningless", "unrelated"} & {*judged} or not {"useful", "fit"} & {*judged} and f.id != "fill the empty cells":
            return f"{notes(alone).removeprefix('- ')[:200]} ({', '.join(judged)})"
    return ""


def senseless(task: Row, known: Row, *models: Model) -> str:
    """Why nobody would want this with such files, if all of the models think so, or that nothing is asked for."""
    if any(ask(model, SAY["sense"]["judge"], SAY["sense"]["asks"].format(request=task["request"]), record(answer={"enum": ["ask", "tell"]}), 0.0, 1)["answer"] == "tell" for model in models):
        return "it only says how something is"
    prompt = SAY["sense"]["ask"].format(contents=computer(known, task), request=task["request"], notes=notes(task))
    for model in models:
        answer = ask(model, SAY["sense"]["judge"], prompt, record(reason=text(200), sense={"enum": ["yes", "strange", "no"]}), 0.0, 1)
        if answer["sense"] != "no":
            return ""
    return answer["reason"]


def pick(picker: Picker, count: int, seed: int, what: tuple[str, ...] = ()) -> tuple[list[Row], Counter]:
    """Tasks for one person, with as many of every length as SHARES says, and why others were given up. With `what`, only tasks of these KINDS, in turn."""
    rng, out, given_up = picker.rng, [], Counter()
    some_length = lambda: rng.choices(range(len(SHARES)), [share for _, share in SHARES])[0]
    for n in range(count):
        wanted = some_length()
        # Only the programs of LibreOffice have functions that are kept for testing.
        apps = [a for a in PROGRAMS if a in APPS.values() or picker.use == "training" and (wanted > 0 if a in SWITCHED else wanted > 1 if a == "several" else True)]
        app = rng.choices(apps, [PROGRAMS[a] for a in apps])[0]
        for _ in range(60):
            try:
                task = KINDS[what[n % len(what)]](picker, some_length()) if what else picker.several_task(wanted) if app == "several" else picker.home_task(wanted) if app == "files" else picker.switch_task(app, wanted) if app in SWITCHED else picker.office_task(app, wanted, picker.use == "exam" and rng.random() < 0.5)
            except Bad as problem:
                given_up[str(problem)[:200]] += 1
                continue
            if all(task["changes"] != t["changes"] for t in out):
                touched = {path for c in task["changes"] if (path := about(task, c)[1])}
                picker.used.update(touched)
                # Files from elsewhere bring along where they are from.
                files_from = {path: {k: f[k] for k in ("title_of_source", "source", "version", "license")} for path in sorted(touched) if "source" in (f := picker.known["files"][path])}
                out.append({"id": f"{picker.folder.name}-{seed}-{n:03d}", "contents": picker.folder.name, "lang": picker.known["lang"], "use": picker.use, "same_request": None, "sources": SOURCES | ({"files": files_from} if files_from else {})} | task)
                break
    return out, given_up


# What only some lists are made of.
KINDS = {"ranges": Picker.range_task, "formulas": Picker.formula_task, "two-files": Picker.spread_task, "table-work": Picker.work_task}


def tasks(folder: Path, office: Office, writer: Model, reader: Model, count: int, seed: int, kept_out: dict[str, set[str]], use: str = "training", what: tuple[str, ...] = (), at_once: int = 4) -> tuple[list[Row], list[str]]:
    """Tasks for one person with their requests, and the reasons why others have none."""
    picker = Picker(folder, office, random.Random(f"{folder.name} {seed}"), kept_out, use)
    picked, given_up = pick(picker, count, seed, what)

    def one(task: Row) -> Row | str:
        known = picker.known | {"trash": task["start"].get("trash", [])}
        try:
            if why := pointless(task, known, reader, writer):
                raise Bad(f"it is good for nothing: {why}")
            said = task | say(task, known, writer, reader, random.Random(task["id"]), lambda change, formula: picker.right_formula(task, change, formula))
            if why := senseless(said, known, reader, writer):
                raise Bad(f"nobody would want it: {why}")
            return said
        except Bad as problem:
            return f"{task['id']} {', '.join(task['functions'])}: {problem}"

    def once_more(task: Row) -> Row | None:
        """The same request may be unclear from another beginning."""
        try:
            other = picker.again(task, random.Random(task["id"]).choices(range(len(SHARES)), [share for _, share in SHARES])[0])
            return None if listen(other, picker.known, other["request"], reader, lambda change, formula: picker.right_formula(other, change, formula)) else other
        except Bad:
            return None

    with ThreadPoolExecutor(at_once) as pool:
        done = [*pool.map(one, picked)]
        good = [t for t in done if isinstance(t, dict)]
        good += [t for t in pool.map(once_more, good) if t]
    return good, [t for t in done if isinstance(t, str)] + [f"{n} times: {why}" for why, n in given_up.most_common()]


def for_one(folder: Path, *more: Any) -> tuple[list[Row], list[str]]:
    with Office() as office:
        return tasks(folder, office, *more)


def write(homes: Path, out: Path, each: int, seed: int, writer: Model, reader: Model, kept_out: dict[str, set[str]], use: str, at_once: int, what: tuple[str, ...] = ()) -> None:
    """Tasks for everybody who has a home folder, written down as soon as one person has theirs."""
    folders, count = sorted(p.parent for p in homes.glob("*/files.json")), 0
    with ProcessPoolExecutor(at_once) as pool, out.open("w", encoding="utf-8") as file:
        for job in as_completed([pool.submit(for_one, folder, writer, reader, each, seed, kept_out, use, what) for folder in folders]):
            made, lost = job.result()
            count += len(made)
            file.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in made)
            file.flush()
            print("\n".join([f"{made[0]['contents'] if made else 'nobody'}: {len(made)} tasks", *(f"  {why}" for why in lost)]), flush=True)
    print(f"{count} tasks for {len(folders)} people")
