"""Does a task of ubuntu_tasks in LibreOffice the way a person does it: with the mouse and the keyboard, one move after the other.

    person = Person(eyes, catalog, rng)
    for move in ...: person.task(row) yields moves and gets back what the screen shows after each of them, see hurry()

It looks again after every move and goes on from there, so it also finds its way back after a wrong one.
"""

import contextlib
import math
import random
import re
import time
from collections.abc import Callable, Generator, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from desktops.desktop import Desktop
from sd_server.native.format import Action, Click, Drag, Hover, Press, Scroll, TypeText, to_commands, to_grid
from task_maker.contents import SURNAMES
from task_maker.spoken import says
from ubuntu_tasks.colors import PALETTE

from .commands import SIDE, SIDE_NAMES, Route, plain, routes
from .eyes import WRITING, Box, Eyes, Row, middle

SIZE = (1920, 1080)
ROWS_PER_TICK, COLUMNS_PER_TICK = 3, 3
EVERYTHING = "A1:AMJ1048576"
WAYS = {"menu": 0.28, "tool": 0.42, "side": 0.42, "popup": 0.25, "keys": 0.12}
HABIT = 0.85
FIRST = ("side", "tool", "popup", "menu", "keys")
MOST_SCROLLS = 12
# So many screens away nobody turns the wheel any more if there is a key.
FAR = 3
# Everybody knows that these rows of a table are at its beginning.
FIRST_ROWS = 5
# So many times somebody goes on to the next place with the same words.
MOST_FOUND = 5
# What the last row of a table is called if it holds a total.
TOTALS = ("total", "sum", "average", "合计", "总计", "小计", "总和", "平均")
# So many rows can be seen at once in any window.
MOST_IN_VIEW = 20
# So many cells further somebody goes with a key for each of them.
MOST_KEYS = 5
# So far apart are two lines with the end of a page between them.
PAGE_END = 100
HALF = (0.4, 0.6)
TICK_PIXELS = {"swriter": 49, "simpress": 65}
NAMES = {value: name for name, value in PALETTE.items()}
# What somebody takes by mistake is never just another shade.
COLORS = {0xFFFF00: "Yellow", 0xFF8000: "Orange", 0xFF0000: "Red", 0x00A933: "Green", 0x2A6099: "Blue", 0x800080: "Purple", 0xFFBF00: "Gold", 0x81D41A: "Lime", 0x158466: "Teal"}
LETTERS = {"Bold", "Italic", "UnderlineSingle", "UnderlineDouble", "UnderlineNone", "Underline", "Strikeout", "SuperScript", "SubScript", "FontHeight", "CharFontName", "Color", "comment",
           "ChangeCaseToUpper", "ChangeCaseToLower", "ChangeCaseToTitleCase", "ChangeCaseToSentenceCase"}
SAME = {"MovePageFirst": "MoveSlideFirst", "MovePageUp": "MoveSlideUp", "MovePageDown": "MoveSlideDown", "MovePageLast": "MoveSlideLast", "duplicate slide": "DuplicateSlide", "delete slide": "DeleteSlide", "UnderlineNone": "Underline"}
VIEWS = {"FreezePanes", "FreezePanesRow", "FreezePanesColumn", "ToggleSheetGrid", "HideSlide", "ShowSlide", "DisplayMasterBackground", "DisplayMasterObjects"}
# A list of colors that is opened right after the name box has been used closes again at once.
PICKED = ("Color", "BackgroundColor")
# How many columns and rows beside the right color somebody can rest first.
MOST_BESIDE = (6, 2)
IN_PARTS = re.compile("ClearContents|Bold|Italic|Underline|Strikeout|Overline|Shadowed|OutlineFont|SuperScript|SubScript|Color|BackgroundColor|FontHeight|CharFontName|WrapText|StyleApply|RowHeight|NumberFormat|CommonAlign|Align|LeftPara|CenterPara|RightPara|JustifyPara|SpacePara|ChangeCaseTo")
WRITTEN_IN = {"RowHeight", "ColumnWidth", "InsertTable", "AssignLayout", "InsertCell", "DeleteCell"}
# What is done to a paragraph is done to all of it, wherever in it the cursor stands.
BY_PARAGRAPH = re.compile("CommonAlign|(Left|Center|Right|Justify)Para$|SpacePara|Paraspace|Default(Bullet|Numbering)$|RemoveBullets|StyleApply|Move(Up|Down)$|(In|De)crement")
# No line of a page has more letters.
IN_A_LINE = 150
# How often a single word that can be seen is clicked on twice, and not searched for.
CLICKED = 0.6
# Nobody can hear how a Chinese name is written, nor whether it is he, she or it. Most first names have one of these.
UNHEARD = re.compile(f"[他她它]|[{SURNAMES}][\u4e00-\u9fff]?[远伟浩敏建国强芳杰志秀静梅明峰英丽兰然琳佳婷刚桂涛舟淑军宇华默雪飞博雅轩云安珍悦欧春宁鹏霞晓思川勇豪亮超磊欣娟震小凯诚洁娜言婉仪念文凡东清岚斌阳泽]")
WHOLE_TEXT = ("page", "replace", "columns", "header", "footer", "page number")
# Commands of which only the last one counts, so that the right one alone puts a wrong one right, and commands that have to be undone.
EITHER = (
    ("CommonAlignLeft", "CommonAlignHorizontalCenter", "CommonAlignRight", "CommonAlignJustified"), ("CommonAlignTop", "CommonAlignVerticalCenter", "CommonAlignBottom"), ("LeftPara", "CenterPara", "RightPara", "JustifyPara"),
    ("SpacePara1", "SpacePara115", "SpacePara15", "SpacePara2"), ("DefaultBullet", "DefaultNumbering"), ("AlignUp", "AlignMiddle", "AlignDown"), ("ObjectAlignLeft", "AlignCenter", "ObjectAlignRight"),
    ("NumberFormatCurrency", "NumberFormatPercent", "NumberFormatDecimal"), ("ChangeCaseToUpper", "ChangeCaseToLower", "ChangeCaseToTitleCase"), ("SuperScript", "SubScript"),
)
BESIDE = (
    ("Bold", "Italic", "UnderlineSingle", "Strikeout"), ("NumberFormatThousands", "NumberFormatPercent", "NumberFormatCurrency"), ("InsertRowsBefore", "InsertRowsAfter"), ("InsertColumnsBefore", "InsertColumnsAfter"), ("DeleteRows", "DeleteColumns"),
    ("SortAscending", "SortDescending"), ("MovePageFirst", "MovePageUp", "MovePageDown", "MovePageLast"), ("MoveUp", "MoveDown"), ("UnderlineDouble", "UnderlineSingle", "Shadowed"),
)
ROWS_SAID = re.compile(r"\b(rows?|lines?)\b|行", re.I)
HEADING = re.compile("(?:columns?|heading) (?:([A-Z]{1,2}) ?(?:to|and)? ?[A-Z]{0,2}, )?(?:from )?“(.+?)”")
# Words that LibreOffice takes for a number, a date or a time when they are typed into a cell, unless the cell is for text. With an apostrophe in front they stay as they are.
REWRITTEN = re.compile(r"[+-]?[\d.,]+%?|[\d.]+e[+-]?\d+|\d+/\d+(/\d+)?|\d{4}-\d+-\d+|\d+:\d+(:\d+)?|true|false|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d+(, \d+)?", re.I)
# The cells of its own sheet that a formula names.
CELLS = re.compile(r"(?<![\w.!'$:])\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?(?![\w(])")
STYLES = ("Title", "Subtitle", "Heading 1", "Heading 2", "Heading 3", "Text Body", "Quotations")
FONTS = ("Liberation Sans", "Liberation Serif", "Liberation Mono", "DejaVu Sans")
TEXTS = ("words", "header", "footer", "footnote", "endnote", "comment")
# What is written into a cell. Whoever says an address has it written into the box beside the formula, everybody else has to be shown the cell.
TYPED = ("value", "formula", "typed")
NUMBERED = ("DefaultBullet", "DefaultNumbering")
# What can simply be done again, over what has come out wrong.
AGAIN = ("Color", "BackgroundColor", "fill", "FontHeight", "CharFontName", "RowHeight", "ColumnWidth", "row height", "StyleApply", "value", "formula", "move sheet", "columns", "optimal width", "table style")
IN_DIALOGS = ("RowHeight", "ColumnWidth", "InsertTable", "InsertCell", "DeleteCell", "delete sheet", "rename sheet", "add sheet", "chart", "picture", "move sheet", "protect sheet", "sort", "table style", "row height", "table", "slide footer", "slide numbers", "columns", "page", "fill", "replace")
# The dialogs that the key for it confirms, whatever has been done in them last.
BY_ENTER = ("RowHeight", "ColumnWidth", "InsertTable", "InsertCell", "DeleteCell", "rename sheet", "add sheet", "move sheet", "protect sheet", "table style", "row height", "table", "columns", "bookmark")
# How many rows too few somebody fills down at most, and how many too many.
MOST_SHORT, MOST_FAR = 3, 2
SLIPS = {"menu": 0.45, "dialog": 0.35, "submenu": 0.15, "ignored": 0.2, "beside": 0.15, "undone": 0.3, "short": 0.6, "field": 0.3}
SLIP_NOW = 0.6
TRIED = {"Format": 4, "Insert": 3, "Tools": 3, "Edit": 2, "View": 2}
WRONG_MENUS = {1: 6, 2: 3, 3: 1}
SLOW_MENUS = ("File", "Help")
TOGETHER = 0.6
# Where the dock ends and how far the label beside it reaches, on the grid of the model.
DOCK_WIDTH, LABEL_END, LABEL_HALF = 37, 110, 16
OWN_MENU = {"scalc": "Sheet", "swriter": "Table", "simpress": "Slide"}
PROGRAMS = {"xlsx": "scalc", "pptx": "simpress", "docx": "swriter"}
OPEN = {"scalc": "OpenFromCalc", "simpress": "Open", "swriter": "OpenFromWriter"}
OPENING, SEARCHING = 20, 8
# How many seconds a window that has opened may be without the keyboard, and how many it may stay behind the others.
UNFOCUSED, BEHIND = 0.8, 2.5
SAME_PLACE = (8, 10)
# How far to the right of a cell the rest of an entry can stand that LibreOffice adds while somebody types.
BESIDE_CELL = 300
# The two buttons at the right end of a field for a number, which make it smaller and larger.
STEP_BUTTONS = 70
Until = Callable[[Row], Any]
Moves = Generator["Move", Row, Any]


class Stuck(RuntimeError):
    """The task cannot be done this way. It is dropped and counted."""


class Unfinished(Exception):
    """A dialog has been left without doing what it was opened for."""


@dataclass(frozen=True)
class Move:
    """`until` tells from a look whether the move has done what it was for. `slip` names what is wrong with a move that nobody should learn.

    `patience` is for how many units at most nobody does anything else before it has done that. With `drawn` it waits until there is something to see at
    its place: a list can say what is in it before it shows that. `box` is all of the thing that is clicked on, or both ends of a drag.
    `caret` tells the place of an empty line in which the picture has to show the cursor before anything else is done. With `named` that is the name of
    the thing under the pointer, which comes after a moment.
    """

    action: Action
    what: str
    until: Until | None = None
    slip: str = ""
    patience: int = 0
    drawn: bool = False
    box: Box | tuple[Box, Box] | None = None
    caret: Callable[[], Box | None] | None = None
    named: bool = False


def grid(x: float, y: float) -> tuple[int, int]:
    return to_grid(x, SIZE[0]), to_grid(y, SIZE[1])


def visible(box: Box | None, page: Box) -> bool:
    """Whether nothing of it is hidden. In a narrow window, the side bar stands in front of the ends of the lines."""
    return bool(box) and page[0] <= box[0] and box[2] <= page[2] and page[1] < box[1] and box[3] < page[3]


def split(name: str) -> tuple[int, int]:
    letters, number = re.fullmatch(r"([A-Z]*)(\d*)", name).groups()
    column = 0
    for c in letters:
        column = column * 26 + ord(c) - 64
    return column - 1, int(number or 0) - 1


def corners(at: Row) -> tuple[int, int, int, int]:
    """First column, first row, last column and last row of a place in a sheet. -1 stands for all of them."""
    if "columns" in at:
        return split(at["columns"][0])[0], -1, split(at["columns"][1])[0], -1
    if "rows" in at:
        return -1, at["rows"][0] - 1, -1, at["rows"][1] - 1
    first, _, last = at["cells"].partition(":")
    return *split(first), *split(last or first)


def letter(column: int) -> str:
    return (letter(column // 26 - 1) if column >= 26 else "") + chr(65 + column % 26)


def covers(chosen: Row, at: Row) -> bool:
    """Whether these cells are selected and no others. With `more` another part is selected too."""
    if chosen["sheet"] != at["sheet"] or len(chosen["cells"]) != 1 + ("more" in at):
        return False
    a, b, c, d = corners(at)
    same = lambda now: all(want == is_ for want, is_ in zip((a, b, c, d), now) if want >= 0) and (a >= 0 or now[2] > 1000) and (b >= 0 or now[3] > 100000)
    return any(same(corners({"cells": own})) for own in chosen["cells"])


def touched(before: Row, after: Row) -> list[str]:
    """What tells that something has been done, or that something else is selected. Only the cursor may stand somewhere else in its paragraph."""
    place = lambda s: {k: v for k, v in s["chosen"].items() if k not in ("from", "to")} | {k: (s["chosen"].get(k) or [None])[0] for k in ("from", "to")} | {"nothing": s["chosen"].get("from") == s["chosen"].get("to")}
    one, two = place(before), place(after)
    return [k for k in one | two if one.get(k) != two.get(k)] + [k for k in ("title", "undo") if before[k] != after[k]] + [k for k in ("menus", "windows") if len(before[k]) != len(after[k])]


def shortened(text: str, rng: random.Random) -> str:
    """The same words without the end."""
    words = text.split(" ")
    if len(words) > 2:
        return " ".join(words[: rng.randint(len(words) // 3, len(words) * 2 // 3) or 1])
    return text[: rng.randint(len(text) // 3, len(text) * 2 // 3) or 1]


def mistyped(value: Any, rng: random.Random) -> Any:
    """A number with a digit too few, too many or changed, or words without their end."""
    text = f"{value:.10g}" if isinstance(value, float) else str(value)
    places = [i for i, c in enumerate(text) if c.isdigit()]
    if len(places) < len(text) / 2:
        return shortened(text, rng)
    i = rng.choice(places[:-1] or places)
    other = rng.choice([d for d in "123456789" if d != text[i]])
    # 00 is still 0.
    some = [text[:i] + other + text[i + 1 :], *([text[: i + 1] + text[i:]] if text[i] != "0" else []), *([text[:i] + text[i + 1 :]] if len(places) > 2 and text[i] != "0" else [])]
    return rng.choice(some)


def misspelled(formula: str, rng: random.Random) -> str:
    """A formula that LibreOffice does not understand: with a letter too few in the name of its function, or without the sign that it begins with."""
    name = re.match(r"=([A-Z]{3,})\(", formula)
    if not name or rng.random() < 0.3:
        return formula[1:]
    letter = rng.randint(2, len(name[1]) - 1) + 1
    return formula[:letter] + formula[letter + 1 :]


def can_fail(step: Row, ways: Iterable[str] = ()) -> dict[str, tuple[str, ...]]:
    """In which ways a step can fail, and how each of them can be put right, see Person.fail. `ways` are the kinds of ways that there are to its command."""
    name, at, out = step.get("command") or step["name"], step["at"] or {}, {}
    either, beside = (any(name in group for group in groups) for groups in (EITHER, BESIDE))
    if "slide" in at:
        # What is done to a text on a slide cannot be undone while somebody writes in it.
        beside = False
    several = "also" not in at and at.get("cells") != EVERYTHING and ("sheet" in at and bool({"cells", "rows", "columns"} & {*at}) or at.get("paragraphs", "all") != "all" and (at.keys() == {"paragraphs"} or at.keys() == {"paragraphs", "words"}))
    if name in TEXTS:
        out["value"] = ("at once", "undo")
    elif either or name in AGAIN:
        out["value"] = ("at once", "another way") if "slide" in at else ("at once", "undo", "another way")
    elif beside or name in ("sort", "add sheet", "rename sheet") or name == "picture" and "slide" not in at:
        out["value"] = ("undo", "another way")
    if IN_PARTS.match(name) and name not in ("CharFontName", "FontHeight") and several:
        out["range"] = ("at once", "undo", "another way")
    elif name in ("MergeCells", "DeleteRows", "DeleteColumns", "DefinePrintArea", "FillDown", "InsertRowsBefore") and several:
        out["range"] = ("undo", "another way")
    elif name == "formula" and 1 < corners(at)[3] - corners(at)[1] < MOST_IN_VIEW:
        out["range"] = ("at once", "undo", "another way")
    if name in IN_DIALOGS:
        out["dialog"] = ("at once", "another way")
    if name in ("slide footer", "add sheet") or name == "comment" and "paragraphs" in at:
        out["empty"] = ("at once",)
    if name in ("value", "formula") and corners(at)[1] == corners(at)[3]:
        out["elsewhere"] = ("undo",)
    if name == "formula" and corners(at)[3] - corners(at)[1] > MOST_SHORT:
        out["fill"] = ("at once", "undo")
    if name in BY_ENTER:
        out["edge"] = ("at once",)
    elif button := {"tool", "side"} & {*ways}:
        out["edge"] = tuple(then for then, way in (("at once", "keys"), ("another way", "menu")) if way in ways)
    if "keys" in ways and (button := {"tool", "side"} & {*ways} or "menu" in ways):
        out["focus"] = tuple(then for then, there in (("at once", {"tool", "side"} & {*ways}), ("another way", "menu" in ways)) if there)
    return {how: then for how, then in out.items() if then}


def moves_others(step: Row) -> bool:
    """Whether other things have another number after this step, or the thing itself is gone."""
    return bool(re.match("(?i)insert|delete|remove|hide|move|sort|merge|split|duplicate|add|picture|table$|header|footer", step.get("command") or step["name"])) or not {"sheet", "paragraphs", "slide"} & {*step["at"]}


def way_of(part: Row) -> list[Row]:
    """The steps that a person takes. A picture in a text gets a line of its own, so whatever comes after it is counted from there."""
    own_line = lambda step: step.get("name") != "picture" or "paragraphs" not in step["at"] or step["args"].get("below")
    return next((way for way in part["ways"] if all(map(own_line, way))), part["ways"][0])


def steps_in(goal: Row) -> list[tuple[str, Row]]:
    """All steps to a goal, each with its file."""
    return [(part["file"], step) for part in goal.get("parts", [goal]) for step in way_of(part)]


def colors_in(look: Row) -> list[Row]:
    """What stands in a list that is open."""
    return [i for w in look["windows"] if w["role"] not in ("frame", "dialog") for i in w.get("items", ())]


def on_the_way(rng: random.Random, to: Row, squares: list[Row], count: int) -> list[Row]:
    """So many squares on which somebody rests before the right one, the farthest first. How far the pointer goes from one to the next is drawn alike for the last two steps, so that only the
    name tells whether it has arrived. These two never go down, as the name lies over the squares below."""
    left, top = to["box"][:2]
    wide = min(abs(i["box"][0] - left) for i in squares if i is not to and abs(i["box"][1] - top) < 4)
    high = min((abs(i["box"][1] - top) for i in squares if i is not to and abs(i["box"][0] - left) < 4), default=1)
    at = {(round((i["box"][0] - left) / wide), round((i["box"][1] - top) / high)): i for i in squares}
    around = {place for place in at if place != (0, 0) and abs(place[0]) <= MOST_BESIDE[0] and abs(place[1]) <= MOST_BESIDE[1]}
    near = far = (0, 0)
    while near not in around or far not in around:
        aside, steps = rng.choice((-1, 1)), []
        for _ in range(2):
            column = rng.choice((0, 1, 1, 2, 2, 3, 4, 5))
            steps.append((aside * column, rng.choice((1, 2)) if not column or rng.random() < 0.2 else 0))
        near, far = steps[0], tuple(map(sum, zip(*steps)))
    away = lambda place: max(map(abs, place))
    farther = sorted(place for place in around - {near, far} if away(place) >= away(far))
    more = rng.sample(farther, min(len(farther), max(0, count - 2)))
    return [at[place] for place in (*sorted(more, key=away, reverse=True), far, near)[max(0, 2 - count) :]] if count else []


def alike(one: tuple[str, Row], other: tuple[str, Row]) -> bool:
    """Whether two steps set the same thing at the same place, perhaps to different values."""
    what = lambda file, step: (file, step["at"], step.get("command") or step["name"])
    return what(*one) == what(*other)


def dialogs(look: Row) -> list[Row]:
    return [w for w in look["windows"] if w["role"] not in ("frame", "window")]


def label(entry: Row) -> Box:
    """Where the words of a menu entry are. Its box is as wide as the menu."""
    left, top, right, bottom = entry["box"]
    return [left + 10, top, min(right - 10, left + 40 + 7 * len(entry["name"])), bottom]


def item(window: Row, *names: str, roles: Iterable[str] = ()) -> Row | None:
    """What has one of these names in a dialog, or begins with it."""
    bare = lambda text: text.replace("_", "").strip().rstrip(":").casefold()
    fits = [i for i in window["items"] if not roles or i["role"] in roles]
    return next((i for name in names for i in fits if bare(i["name"]) == bare(name)), None)


class Person:
    """`slips` are the kinds of mistakes to make on the way, see SLIPS. `out` has the commands that must not be used, not even by mistake."""

    def __init__(self, eyes: Eyes, catalog: Row, rng: random.Random, ways: dict[str, float] = WAYS, slips: Iterable[str] = (), out: Iterable[str] = ()):
        self.eyes, self.rng, self.ways, self.planned, self.out = eyes, rng, ways, [*slips], {*out}
        self.catalog, self.routes = catalog, {app: routes(catalog, app) for app in catalog}
        self.now = eyes.look()
        self.pointer = (0, 0)
        self.target: Box | None = None
        self.context = ""
        self.last: Action | None = None
        self.ignored, self.final = False, True
        self.raised: Action | None = None
        self.request = ""
        self.holds: dict[str, str] = {}
        # What has to be read in another file first.
        self.elsewhere: dict[str, Row] = {}
        self.named: list[str] = []
        self.others: list[int] = []
        # The names of the rows in which numbers from other files are needed, if somebody could read them there.
        self.read: set[str] = set()
        # The columns of other files whose headings have been in view while a number was looked up, by window, sheet and column.
        self.headed: set[tuple[str, str, int]] = set()
        self.passed: int | None = None
        # The headings by which columns are called, by sheet and column, as long as nobody has looked at them.
        self.headings: dict[tuple[str, int], str] = {}
        self.habit = HABIT
        self.given = False
        self.looking: Iterable[Row] = ()
        self.trying: Row | None = None
        # Whether the pointer rests on the entry of a menu before the click, so that one can see which line it is on.
        self.rests = False
        self.fails, self.then, self.shun = "", "", ""
        self.used: Route | None = None
        self.stays: Row | None = None
        # The columns and the last rows that somebody has looked at before writing a formula about them.
        self.columns: set[tuple[str, int]] = set()
        self.ends: set[tuple[str, int]] = set()
        self.coming: Row | None = None
        # What is still to be done, what is done, and what has just been begun, each with its file. With the last two is how much there was to undo before.
        self.todo: list[tuple[str, Row]] = []
        self.past: list[tuple[str, Row, int]] = []
        self.begun: tuple[str, Row, int] | None = None
        self.since = 0
        # What is written over an earlier value is taken back together with it.
        self.before: dict[tuple[str, str], int] = {}
        self.renamed: dict[tuple[str, str], str] = {}
        self.by_hand: list[tuple[str, Row]] = []
        # Whether a dialog is still open in which another value is to be set now.
        self.still = False
        # The file, the tab or the dialog that the next move is about, as long as it does nothing else, and how many steps of a task are done.
        self.stage, self.done = "", 0

    def do(self, action: Action, what: str, until: Until | None = None, slip: str = "", patience: int = 0, drawn: bool = False, box: Box | tuple[Box, Box] | None = None, caret: Callable[[], Box | None] | None = None, named: bool = False) -> Moves:
        if self.repeats(action):
            raise Stuck(f"a second click at the same place to {what}")
        self.last, self.since = action, self.since + 1
        self.now = yield Move(action, what, until, slip, patience, drawn, box, caret, named)
        if isinstance(action, Click | Hover):
            self.pointer = action.point
        elif isinstance(action, Drag):
            self.pointer = action.end
        return until is None or bool(until(self.now))

    def button(self, program: str) -> Box:
        if not (box := self.eyes.button(program)):
            raise Stuck(f"{program} is not in the dock")
        return box

    def repeats(self, action: Action) -> bool:
        return isinstance(action, Click) and isinstance(self.last, Click) and action.button == self.last.button and all(abs(a - b) < near for a, b, near in zip(action.point, self.last.point, SAME_PLACE))

    def under_label(self, box: Box) -> bool:
        """Whether the dock shows the name of a program over this. As long as the pointer stays on the dock, the label takes every click."""
        x, y = self.pointer
        (left, top), (_, bottom) = grid(*box[:2]), grid(*box[2:])
        return x < DOCK_WIDTH <= left < LABEL_END and top < y + LABEL_HALF and y - LABEL_HALF < bottom

    def click(self, box: Box, what: str, until: Until | None = None, near: float = 0.25, slip: str = "", patience: int = 0, drawn: bool = False, whole: Box | None = None, **more: Any) -> Moves:
        """Clicks somewhere around the middle of a box, but not where the last click has just been. `whole` is the thing itself if the box is only a part of it."""
        shift = lambda a, b: (a + b) / 2 + self.rng.uniform(-near, near) * (b - a)
        if self.under_label(box):
            yield from self.do(Hover(grid((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)), "point at it, so that the label goes away")
        for _ in range(8):
            action = Click(grid(shift(box[0], box[2]), shift(box[1], box[3])), **more)
            if not self.repeats(action):
                break
        return (yield from self.do(action, what, until, slip, patience, drawn, whole or box))

    def press(self, keys: str, what: str, until: Until | None = None, patience: int = 0) -> Moves:
        return (yield from self.do(Press(keys), what, until, patience=patience))

    def write(self, text: str, what: str, until: Until | None = None, slip: str = "", patience: int = 0) -> Moves:
        return (yield from self.do(TypeText(text), what, until, slip, patience))

    def slips(self, *kinds: str) -> str:
        """Whether something is to go wrong here, and what. Each planned slip happens once."""
        kind = next((k for k in self.planned if k in kinds), "")
        if kind and (self.final or self.rng.random() < SLIP_NOW):
            self.planned.remove(kind)
            return kind
        return ""

    def scroll(self, over: Box, ticks: int, what: str, axis: str = "y", until: Until | None = None) -> Moves:
        """Turns the wheel with the pointer above a box. Positive is up, or to the right."""
        left, top = grid(*over[:2])
        right, bottom = grid(*over[2:])
        if not (left < self.pointer[0] < right and top < self.pointer[1] < bottom):
            somewhere = lambda a, b: (a + b) / 2 + self.rng.uniform(-0.4, 0.4) * (b - a)
            yield from self.do(Hover(grid(somewhere(over[0], over[2]), somewhere(over[1], over[3]))), "point at what has to move")
        yield from self.do(Scroll(axis, ticks), what, until)

    def document(self) -> Box | None:
        """Where the document is on the screen, if LibreOffice is in front."""
        if not self.eyes.look()["front"]:
            return None
        there = self.eyes.place()
        return there.get("grid") or there.get("page") or there["slide"]

    def half(self, ticks: float) -> int:
        """About half of what so many ticks would move away."""
        return max(1, round(ticks * self.rng.uniform(*HALF)))

    def during(self, stage: str, moves: Moves) -> Moves:
        before, self.stage = self.stage, self.stage or stage
        out = yield from moves
        self.stage = before
        return out

    def clear(self) -> Moves:
        yield from self.during("close", self.close_all())

    def close_all(self) -> Moves:
        """Closes the menus and dialogs that are in the way, and confirms nothing. A message that only has one button is read and closed with it."""
        tried = ""
        for _ in range(6):
            if self.now["menus"]:
                yield from self.press("escape", "close the menu", lambda s, count=len(self.now["menus"]): len(s["menus"]) < count)
            elif some := dialogs(self.now):
                last, count = some[-1], len(some)
                buttons = [i for i in last["items"] if i["role"] == "push button" and i["name"] not in ("", "Help")]
                button = item(last, "Close", "Cancel", "No", *(["OK"] if len(buttons) == 1 else []), roles=("push button",))
                gone = lambda s, count=count: len(dialogs(s)) < count
                if last["title"].startswith("Presenting: "):
                    yield from self.press("escape", "end the presentation", gone)
                elif last["title"] == tried or not button and not last["modal"]:
                    _, top, right, _ = last["box"]
                    yield from self.click([right - 28, top + 8, right - 8, top + 28], "close the window at its corner", gone)
                else:
                    yield from self.click(button["box"], "close the dialog", gone) if button else self.press("escape", "close the dialog", gone)
                tried = last["title"]
            else:
                return
        raise Stuck("a dialog does not close")

    def back(self) -> Moves:
        """Leaves whatever somebody else has begun: another program, menus, dialogs, a cell or a box that is being written in, a tool for drawing."""
        away = not self.now["front"] and not (self.now["manager"] and self.now["manager"]["front"] and not dialogs(self.now))
        if away and self.now["open"]:
            yield from self.click(self.button(self.now["app"] or PROGRAMS[self.now["open"][-1].rpartition(".")[2]]), "go back to LibreOffice", lambda s: s["front"], patience=OPENING)
        lists = lambda s: [w for w in s["windows"] if w["role"] == "window" and w["items"]]
        if lists(self.now):
            yield from self.press("escape", "close the list", lambda s: not lists(s))
        yield from self.clear()
        for _ in range(3):
            # A chart that is being worked on brings its own menus and its own steps to take back.
            if not self.now["app"] or not self.now["bar"] or any(m["name"] == OWN_MENU[self.now["app"]] for m in self.now["bar"]):
                break
            yield from self.press("escape", "leave the chart")
        if self.now.get("busy") or self.now["app"] == "simpress" and self.now["chosen"]["writing"]:
            yield from self.press("escape", "stop writing or drawing", lambda s: not s.get("busy"))

    def reach(self, at: Row, name: str) -> Moves:
        yield from (self.reach_thing if {"thing", "shapes"} & {*at} else {"scalc": self.reach_cells, "swriter": self.reach_text, "simpress": self.reach_slide}[self.now["app"]])(at, name)

    def reach_thing(self, at: Row, name: str) -> Moves:
        """Clicks on a picture, a shape or a chart. `at` also says in which cell, paragraph or slide it is, and what the menu of the right button on it is called."""
        app, own = self.now["app"], at.get("thing")
        if "shapes" in at:
            # Nobody can hold a key while clicking, so several things are selected already or not at all.
            if sorted(self.now["chosen"]["shapes" if app == "simpress" else "things"]) != sorted(at["shapes"]):
                raise Stuck("the shapes are not selected")
            self.context, self.target = at["menu"], self.eyes.place()["shapes"][at["shapes"][0]]["box"] if app == "simpress" else self.eyes.place(thing=at["shapes"][0])["thing"]
            return
        right = lambda s: s["chosen"]["shapes"] == [at["shape"]] and not s["chosen"]["writing"] if app == "simpress" else s["chosen"]["things"] == [own]
        if app == "scalc" and self.now["chosen"]["sheet"] != at["sheet"]:
            yield from self.reach_cells({"sheet": at["sheet"]}, name)
        if app == "simpress":
            yield from self.reach_slide({"slide": at["slide"]}, name)
        for _ in range(2 * MOST_SCROLLS):
            place = self.eyes.place() if app == "simpress" else self.eyes.place(thing=own)
            box, view = (place["shapes"][at["shape"]] or {}).get("box") if app == "simpress" else place["thing"], place["grid" if app == "scalc" else "page"]
            middle = (box[1] + box[3]) / 2 if box else None
            if box and view[1] + 30 < middle < view[3] - 30 and view[0] + 10 < (box[0] + box[2]) / 2 < view[2] - 10:
                break
            if app == "scalc" and not box:
                yield from self.bring(corners(at))
                if self.eyes.place(thing=own)["thing"]:
                    continue
                raise Stuck("the picture is not there")
            if box and view[1] + 30 < middle < view[3] - 30:
                yield from self.scroll(view, -3 if box[0] < view[0] else 3, "scroll to the picture", "x")
                continue
            shown = sorted(map(int, place["shown"])) if app == "swriter" else []
            up = middle <= view[1] + 30 if box else bool(shown) and at["paragraphs"][0] < shown[0]
            most = self.half((view[3] - view[1]) / TICK_PIXELS.get(app, 49))
            far = round(abs(middle - (view[1] + view[3]) / 2) / TICK_PIXELS.get(app, 49)) if box else most
            yield from self.scroll(view, (1 if up else -1) * max(1, min(most, far)), "scroll to the picture")
        else:
            raise Stuck("the picture does not come up")
        self.context, self.target = at["menu"], [max(box[0], view[0]), max(box[1], view[1]), min(box[2], view[2]), min(box[3], view[3])]
        if right(self.now):
            return
        if app == "swriter" and at["menu"] == "draw":
            # A click inside of a shape puts the cursor into its words.
            self.target = [self.target[0] - 1, middle - 9, self.target[0] + 1, middle + 9]
        if not (yield from self.click(self.target, "click on it", right, near=0.15)):
            raise Stuck(f"it is not selected: {self.now['chosen']}")

    def reach_comment(self, at: Row) -> Moves:
        """Clicks into a comment at the side of a text."""
        n = at["paragraphs"][0]
        yield from self.turn_to(n, n, "", "")
        box = self.eyes.place(block=n, comment=at["comment"]).get("comment")
        if not box:
            raise Stuck("the comment is not in view")
        self.context, self.target = "annotation", [box[0], box[1], box[2], box[1] + min(60, box[3] - box[1])]
        if not (yield from self.click(self.target, "click into the comment", lambda s: s["chosen"]["page"] is None)):
            raise Stuck("the cursor is not in the comment")

    def to_tab(self, sheet: str) -> Moves:
        for _ in range(3):
            if self.now["chosen"]["sheet"] == sheet:
                return
            tab = self.eyes.place()["tabs"].get(sheet)
            if not tab:
                raise Stuck("the tab is not on the screen")
            if others := [b for name, b in self.eyes.place()["tabs"].items() if name != sheet and name != self.now["chosen"]["sheet"]] if self.slips("beside") else []:
                yield from self.click(self.rng.choice(others), "go to the wrong tab", slip="beside")
            yield from self.during(sheet, self.click(tab, "go to the tab", lambda s: s["chosen"]["sheet"] == sheet))

    def reach_cells(self, at: Row, name: str) -> Moves:
        yield from self.to_tab(at["sheet"])
        self.target = self.eyes.place()["tabs"].get(at["sheet"])
        self.context = "sheettab"
        if not {"cells", "columns", "rows"} & {*at}:
            return
        if covers(self.now["chosen"], at):
            self.point_at(at)
            return
        if name in TYPED and corners(at)[:2] == corners(at)[2:] and self.addressed(at) and "beside" not in self.planned and not (self.last and self.last is self.raised) and (yield from self.name(at, lambda s: covers(s["chosen"], at))):
            self.point_at(at)
            return
        yield from self.read_heading(at["sheet"], corners(at)[0])

        def at_once(named: bool = False) -> Moves:
            done = (yield from self.jump(at, named)) and covers(self.now["chosen"], at)
            if done:
                self.point_at(at)
            return done

        for attempt in range(3):
            if not attempt:
                if (yield from at_once(name not in (*PICKED, *TYPED))):
                    return
                yield from self.come_near(*corners(at)[:2])
                yield from self.go_along(*corners(at)[:2])
                if covers(self.now["chosen"], at):
                    self.point_at(at)
                    return
                if self.far(at) and (yield from at_once()):
                    return
            a, b, _, d = corners(at)
            yield from self.bring((a, b, a, b) if not attempt and d - b > MOST_KEYS and self.goes_down(at) else corners(at), True)
            if not attempt and not self.goes_down(at) and self.slips("beside"):
                yield from self.select(at, 0, self.rng.choice((-1, 1)))
                yield from self.one_further(*corners(at)[:2])
                self.point_at(at)
            elif not attempt and self.far(at) and (yield from at_once()):
                return
            if not attempt and self.goes_down(at):
                yield from self.go_down(at)
            elif not covers(self.now["chosen"], at):
                yield from self.select(at, attempt)
            if covers(self.now["chosen"], at):
                self.target = self.target or self.cell(max(corners(at)[0], 0), max(corners(at)[1], 0))
                return
        raise Stuck("the cells are not selected")

    def goes_down(self, at: Row) -> bool:
        """Whether these are several cells of one column, or several rows. They are selected from the first one down, see go_down."""
        a, b, c, d = corners(at)
        return a == c and 0 <= b < d and (a < 0 or self.shown(self.eyes.place(), c, d) or not self.addressed(at))

    def stands(self) -> tuple[int, int] | None:
        """The column and the row of the cell that is selected, if it is only one."""
        some = [corners({"cells": cells}) for cells in self.now["chosen"]["cells"]]
        return some[0][:2] if len(some) == 1 and some[0][:2] == some[0][2:] else None

    def go_along(self, column: int, row: int) -> Moves:
        """Goes along a row with keys to the right cell, if a search has just led to another one in it."""
        here = self.stands()
        if self.last != Press("escape") or not here or here[1] != row or column < 0 or not 0 < abs(column - here[0]) <= MOST_KEYS:
            return
        step = 1 if column > here[0] else -1
        for k in range(here[0] + step, column + step, step):
            yield from self.press("right" if step > 0 else "left", "go on to the next cell in the row", lambda s, k=k: covers(s["chosen"], {"sheet": s["chosen"]["sheet"], "cells": f"{letter(k)}{row + 1}"}))

    def one_further(self, column: int, row: int) -> Moves:
        """Goes with a key to a cell that a click has missed by one row."""
        if self.stands() in ((column, row - 1), (column, row + 1)):
            key = "down" if self.stands()[1] < row else "up"
            yield from self.press(key, f"go one row {key}", lambda s: covers(s["chosen"], {"sheet": s["chosen"]["sheet"], "cells": f"{letter(column)}{row + 1}"}))

    def go_down(self, at: Row) -> Moves:
        """Selects some cells of a column, or some rows, from the first one down. The first cell can be clicked on anywhere in its row, a key goes on to each of the others, and another key takes the whole rows.

        The heads of the rows are too low to be hit for sure. If there are many rows, F8 stands for the key that is held while the last cell is clicked on. One row too many or too few shows at the numbers of the rows, and a key puts it right.
        """
        a, b, _, d = corners(at)
        place, column = self.eyes.place(find=self.named), a
        if a < 0:
            said = [c for some in place.get("found", {}).values() for c, r in some if r == b and self.shown(place, c, b)]
            here = self.stands()
            column = here[0] if here and here[1] == b and self.shown(place, *here) else said[0] if said else 0 if place["fixed"][0] else place["seen"][0]
        upto = lambda last: lambda s: covers(s["chosen"], {"sheet": at["sheet"], "cells": f"{letter(column)}{b + 1}:{letter(column)}{last + 1}"})
        wrong = self.rng.choice(("first", "last")) if self.slips("beside") else ""
        if not upto(b)(self.now):
            if wrong == "first" and (beside := [r for r in (b - 1, b + 1) if r >= 0 and self.shown(place, column, r)]):
                yield from self.click(self.cell(column, self.rng.choice(beside)), "click on the cell above or below", slip="beside")
                yield from self.one_further(column, b)
            else:
                yield from self.click(self.cell(column, b), "click on the first cell", upto(b))
        if d - b <= MOST_KEYS:
            for last in range(b + 1, d + 1):
                yield from self.press("shift+down", "take one more row", upto(last))
            if wrong == "last":
                yield from self.do(Press("shift+down"), "take one row too many", upto(d + 1), slip="beside")
                yield from self.press("shift+up", "leave out the last row", upto(d))
        else:
            off = self.rng.choice((-1, 1)) if wrong == "last" else 0
            yield from self.press("f8", "begin to select up to the next click")
            yield from self.bring((column, d, column, d), True)
            off = off if self.shown(self.eyes.place(), column, d + off) else 0
            yield from self.click(self.cell(column, d + off), "click on the cell above or below the last one" if off else "click on the last cell", upto(d + off), slip="beside" if off else "")
            yield from self.press("f8", "end the selection")
            if off:
                yield from self.press("shift+up" if off > 0 else "shift+down", "leave out the last row" if off > 0 else "take one more row", upto(d))
        self.context, self.target = "cell", self.cell(column, d) or self.cell(column, b)
        if a < 0:
            yield from self.press("shift+space", "take all of these rows", lambda s: covers(s["chosen"], at))

    def read_heading(self, sheet: str, column: int) -> Moves:
        """Turns to the heading of a column that is called by its name, if it is not on the screen. Nobody can tell from what stands far below it which column that is."""
        if name := self.headings.pop((sheet, column), ""):
            yield from self.turn_to_heading(column, name)

    def turn_to_heading(self, column: int, name: str) -> Moves:
        place = self.eyes.place(heading=[column, name])
        row = place["heading"]
        if row is not None and not self.shown(place, column, row):
            yield from self.bring((column, row, column, row), True)

    def jump(self, at: Row, named: bool = True) -> Moves:
        """Selects cells without going there with the wheel: all of them at the corner, the last one with a key, others by their name. Says whether it did."""
        a, b, c, d = corners(at)
        place = self.eyes.place(run=[a, b, d]) if a >= 0 and 0 <= b < d else self.eyes.place()
        done = lambda s: covers(s["chosen"], at)
        self.context, self.target = "cell", None
        whole = self.shown(place, a, b) and self.shown(place, c, d)
        if at.get("cells") == EVERYTHING:
            if self.rng.random() < 0.4:
                return (yield from self.press("ctrl+a", "select all cells", done)) or True
            corner = [place["numbers"][0], place["heads"][0], place["numbers"][1], place["heads"][1]]
            return (yield from self.click(corner, "select all cells at the corner", done, near=0.15)) or True
        far = self.far(at)
        if min(a, b) < 0 or not far and ("beside" in self.planned or self.rng.random() > (0.25 if whole else 0.55)):
            return False
        if (a, b) == (c, d) == tuple(place["used"]) and whole and self.rng.random() < 0.8:
            return (yield from self.press("ctrl+end", "go to the last cell", done)) or True
        if (a, b) == (c, d) == (0, 0):
            return (yield from self.press("ctrl+home", "go to the first cell", done)) or True
        if not whole and b > place["used"][1]:
            yield from self.press("ctrl+end", "go to the last cell")
            return False
        over = place.get("beyond") if place.get("filled") == d - b + 1 else None
        if far and (over == 1 or over == 0 and a < c) and self.shown(place, a, b) and self.shown(place, c, b):
            first = {"sheet": at["sheet"], "cells": f"{letter(a)}{b + 1}" + (f":{letter(c)}{b + 1}" if a < c else "")}
            if a < c:
                yield from self.drag(self.cell(a, b), self.cell(c, b), "drag across the first cells", lambda s: covers(s["chosen"], first))
            else:
                yield from self.click(self.cell(a, b), "click on the first cell", lambda s: covers(s["chosen"], first))
            yield from self.press("ctrl+shift+down", "select down to the last cell", lambda s: covers(s["chosen"], {"sheet": at["sheet"], "cells": f"{letter(a)}{b + 1}:{letter(c)}{d + 1 + over}"}))
            if over:
                yield from self.press("shift+up", "leave out the row with the total", done)
            return True
        if (a, b) != (c, d) and self.shown(place, a, b) and (a == c and place.get("run") or (c, d) == tuple(place["used"])) and (not whole or self.rng.random() < 0.6):
            yield from self.click(self.cell(a, b), "click on the first cell", lambda s: covers(s["chosen"], {"sheet": at["sheet"], "cells": f"{letter(a)}{b + 1}"}))
            return (yield from self.press("ctrl+shift+down" if a == c and place.get("run") else "ctrl+shift+end", "select down to the last cell", done)) or True
        # What is written into a field right after the window has come up ends in the sheet.
        if not named or self.last and self.last is self.raised or not self.addressed(at):
            return False
        yield from self.name(at, done)
        return True

    def far(self, at: Row) -> bool:
        """Whether the last of these cells is many screens further down."""
        _, top, _, bottom = self.eyes.place()["seen"]
        return corners(at)[3] > bottom + FAR * (bottom - top)

    def shown(self, place: Row, column: int, row: int) -> bool:
        """Whether a cell can be seen. -1 is any column or any row."""
        (left, top, right, bottom), (columns, rows) = place["seen"], place["fixed"]
        return (column < columns or left <= column < right) and (row < rows or top <= row < bottom)

    def addressed(self, at: Row) -> bool:
        """Whether somebody has called these cells by their letters and numbers."""
        a, b, c, d = corners(at)
        return all(re.search(rf"(?<![a-z\d]){letter(column)} ?{row + 1}(?!\d)", self.request, re.I) for column, row in ((a, b), (c, d)))

    def point_at(self, at: Row) -> None:
        """Remembers where the cells are that are selected, for the menu of the right button."""
        place, (a, b, _, _) = self.eyes.place(), corners(at)
        left, top, right, bottom = place["seen"]
        box = self.cell(left if a < 0 else a, top if b < 0 else b)
        self.context = "colheader" if b < 0 else "rowheader" if a < 0 else "cell"
        self.target = box and ([box[0], place["heads"][0], box[2], place["heads"][1]] if b < 0 else [place["numbers"][0], box[1], place["numbers"][1], box[3]] if a < 0 else box)

    def name(self, at: Row, done: Until) -> Moves:
        """Goes to cells by writing their name into the box beside the formula."""
        field = next((t for t in self.now["tools"] if t.get("text") is not None and re.fullmatch(r"[A-Z]+\d+(:[A-Z]+\d+)?|\d+ . \d+.*", t["text"])), None)
        if not field:
            raise Stuck("no name box")
        yield from self.over(field["box"], at["cells"])
        return (yield from self.press("enter", "go there", done))

    def cell(self, column: int, row: int) -> Box | None:
        name = f"{letter(column)}{row + 1}"
        return self.eyes.place(cells=[name])["cells"][name]

    def bring(self, want: tuple[int, int, int, int], free: bool = False) -> Moves:
        """Turns the wheel until the first of the cells is on the screen, and the last one too if that is possible. `free` says that what is selected does not matter, so that a key can go to one of the ends of a long table."""
        def arrived(side: int, ticks: int, step: int) -> Until:
            first = max(place["seen"][side] - ticks * step, place["fixed"][side])
            return lambda s: (s["chosen"]["seen"][side] - first) * ticks <= 0

        for _ in range(MOST_SCROLLS):
            place = self.eyes.place()
            (left, top, right, bottom), (columns, rows) = place["seen"], place["fixed"]
            high = bottom - top
            if free and want[1] > bottom + FAR * high and place["used"][1] - want[1] < high:
                yield from self.press("ctrl+end", "go to the end of the table", lambda s: s["chosen"]["seen"][3] > want[1])
            elif free and rows <= want[1] < high and top > want[1] + FAR * high:
                yield from self.press("ctrl+home", "go to the beginning of the table", lambda s: s["chosen"]["seen"][1] <= want[1])
            elif ticks := self.ticks(want[1], want[3], top, bottom, rows, ROWS_PER_TICK):
                yield from self.scroll(place["grid"], ticks, "scroll to the row", until=arrived(1, ticks, ROWS_PER_TICK))
            elif ticks := self.ticks(want[0], want[2], left, right, columns, COLUMNS_PER_TICK):
                yield from self.scroll(place["grid"], -ticks, "scroll to the column", "x", until=arrived(0, ticks, COLUMNS_PER_TICK))
            else:
                return
        raise Stuck("the cells do not come up")

    def come_near(self, column: int, row: int) -> Moves:
        """Goes to rows that are many screens away, and sometimes to those that are a few screens away: by their number or by a name, if somebody has said it.

        Nothing on the screen says that a row is further up, so a name that stands there is searched for, however near it is.
        """
        place = self.eyes.place()
        left, top, right, bottom = place["seen"]
        away = max(top - row, row - bottom, 0) / (bottom - top)
        by_number = ROWS_SAID.search(self.request) and any(says(self.request, row + 1, lang) for lang in ("en", "zh"))
        by_name = re.search(rf"(?<![a-z\d]){letter(column)} ?{row + 1}(?!\d)", self.request, re.I)
        if FIRST_ROWS <= row < top and not (by_number or by_name):
            yield from self.look_for_row(row)
        elif row < bottom - top or not (away > FAR or away > 1 and self.rng.random() < 0.5):
            return
        elif (by_number or by_name) and not (self.last and self.last is self.raised):
            at = {"sheet": self.now["chosen"]["sheet"], "cells": f"{letter(column if left <= column < right else left)}{row + 1}"}
            yield from self.name(at, lambda s: covers(s["chosen"], at))
        else:
            yield from self.look_for_row(row)

    def ticks(self, first: int, last: int, begin: int, end: int, fixed: int, step: int) -> int:
        """How far the wheel has to go for these rows or columns. Positive is towards the beginning."""
        if first < fixed <= last < begin:
            first = last
        if first < fixed or first >= begin and (last <= end - 1 or first <= begin + step):
            return 0
        if first >= end or first < begin and last < begin:
            return self.half((end - begin) / step) * (1 if first < begin else -1)
        return (begin - first + step - 1) // step if first < begin else -((min(last - end + 1, first - begin) + step - 1) // step) or -1

    def point(self, point: Row) -> Moves:
        """Selects what one sentence asks for, which is on the screen already. With `first`, something beside it is taken before that."""
        place = self.eyes.place()
        left, top, right, bottom = place["seen"]
        for at, slip in ((point.get("first"), "beside"), (point["at"], "")):
            if not at:
                continue
            a, b, c, d = corners(at)
            if not all(self.shown(place, column if column >= 0 else left, row if row >= 0 else top) for column, row in ((a, b), (c, d))):
                raise Stuck("what is asked for is not on the screen")
            yield from self.select(at, 0, slip=slip)
            if not covers(self.now["chosen"], at):
                raise Stuck("the cells are not selected")

    def select(self, at: Row, attempt: int, beside: int = 0, slip: str = "") -> Moves:
        """With `beside`, the rows or the columns next to the right ones are taken."""
        place = self.eyes.place()
        a, b, c, d = corners(at)
        if beside:
            a, c = (a + beside, c + beside) if b < 0 and a + beside >= 0 else (a, c)
            b, d = (b + beside, d + beside) if b >= 0 and b + beside >= 0 else (b, d)
            if (a, b, c, d) == corners(at):
                return
        slip = slip or ("beside" if beside else "")
        done = lambda s: covers(s["chosen"], at)
        left, top, right, bottom = place["seen"]
        one = lambda column, row: self.cell(left if column < 0 else column, top if row < 0 else row)
        begin, end = one(a, b), one(c, d) if self.shown(place, c, d) else None
        self.context = "cell"
        if b < 0 or a < 0:
            across, down = (lambda box: [box[0], place["heads"][0], box[2], place["heads"][1]]), (lambda box: [place["numbers"][0], box[1], place["numbers"][1], box[3]])
            head = across if b < 0 else down
            self.context = "colheader" if b < 0 else "rowheader"
            self.target = head(begin)
            if (a, b) == (c, d):
                yield from self.click(self.target, "select it at its head", done, slip=slip)
            elif end:
                yield from self.drag(self.target, head(end), "select them at their heads", done, slip)
            else:
                yield from self.reach_cells({"sheet": at["sheet"], "cells": f"A{b + 1}:A{d + 1}" if a < 0 else f"{letter(a)}1:{letter(c)}1"}, "")
                yield from self.press("shift+space" if a < 0 else "ctrl+space", "take all of these rows" if a < 0 else "take all of these columns", done)
                self.context, self.target = "cell", next((box for box in (self.cell(max(a, 0), row) for row in (d, b) if row >= 0) if box), None)
        elif (a, b) == (c, d):
            self.target = begin
            yield from self.click(begin, "click on the cell", done, slip=slip)
        elif end and end[3] <= place["grid"][3] and not attempt:
            self.target = begin
            if any(left <= a <= right and top <= b <= bottom and (left, top) != (right, bottom) for left, top, right, bottom in (corners({"cells": own}) for own in self.now["chosen"]["cells"])):
                # Dragging from inside of what is selected would move it.
                yield from self.click(begin, "click on the first cell", slip=slip)
            yield from self.drag(begin, end, "drag across the cells", done, slip)
        elif attempt > 1 or self.addressed(at):
            yield from self.name(at, done)
            self.target = self.cell(a, b)
        else:
            # F8 stands for the key that is held while the last cell is clicked on. It can be scrolled to before.
            yield from self.click(begin, "click on the first cell", lambda s: covers(s["chosen"], {"sheet": at["sheet"], "cells": f"{letter(a)}{b + 1}"}))
            yield from self.press("f8", "begin to select up to the next click")
            yield from self.bring((c, d, c, d), True)
            yield from self.click(self.cell(c, d), "click on the last cell", done)
            yield from self.press("f8", "end the selection")
            self.target = self.cell(c, d)

    def drag(self, begin: Box, end: Box, what: str, until: Until | None = None, slip: str = "") -> Moves:
        return (yield from self.do(Drag(grid(*middle(begin)), grid(*middle(end))), what, until, slip, box=(begin, end)))

    def reach_text(self, at: Row, name: str) -> Moves:
        if "comment" in at:
            yield from self.reach_comment(at)
            return
        place = self.eyes.place()
        page = place["page"]
        if at.get("paragraphs") == "all":
            self.target, self.context = None, "text"
            if name in WHOLE_TEXT or self.now["chosen"]["from"] == [0, 0] and self.now["chosen"]["to"] and self.now["chosen"]["to"][0] == place["count"] - 1:
                return
            where = next([max(box[0], page[0]), box[1], min(box[2], page[2]), box[3]] for box in place["shown"].values() if box[1] > page[1] and box[3] < page[3])
            yield from self.click(where, "click into the text")
            yield from self.press("ctrl+a", "select everything", lambda s: s["chosen"]["from"] != s["chosen"]["to"])
            self.target = where
            return
        n, m = [place["tables"][at["table"]]] * 2 if "table" in at else at["paragraphs"]
        if "words" in at:
            yield from self.reach_words(n, at["words"])
            return
        if BY_PARAGRAPH.match(name):
            at = {k: v for k, v in at.items() if k != "cursor"}
        inside = (self.now["chosen"]["from"] or [None])[0] in range(n, m + 1)
        if "table" not in at and not inside and not (at.get("cursor") == "end" and n == place["count"] - 1):
            self.passed = None
            yield from self.turn_to(n, n, marks=(0,) if self.eyes.place(block=n)["text"] else ())
            yield from self.see_part(n)
        if at.get("cursor") == "start":
            yield from self.reach_first_line(n)
            return
        if at.get("cursor") == "end" and n == place["count"] - 1 and self.rng.random() < 0.7:
            self.target, self.context = None, "text"
            if (yield from self.press("ctrl+end", "go to the end of the text", lambda s: s["chosen"]["from"] and s["chosen"]["from"][0] == n)):
                return
        if at.get("cursor") == "end":
            yield from self.reach_end(n)
            return
        begin, _, end = at.get("cells", "").partition(":")
        text = "" if "table" in at else self.eyes.place(block=n)["text"] or ""
        place, first, last = yield from self.turn_to(n, m, begin, end, (at["cursor"],) if text and "cursor" in at else ())
        if begin:
            self.target, self.context = first, "table"
            if end:
                whole = lambda s: {*s["chosen"]["cells"].split(":")} == {begin, end}
                if whole(self.now):
                    return
                if self.now["chosen"]["cells"] or self.now["chosen"]["words"]:
                    # Dragging from inside of what is selected would move it.
                    yield from self.click(first, "click into the table", lambda s: not s["chosen"]["cells"] and not s["chosen"]["words"])
                yield from self.drag(first, last, "drag across the cells", whole)
            else:
                yield from self.click(first, "click into the table", lambda s: s["chosen"]["from"] and s["chosen"]["from"][1] == begin)
            return
        self.context = "text"
        text = place["text"]
        place = self.eyes.place(block=n, letters=[0])
        self.target = place["letters"][0]
        there = lambda s: s["chosen"]["from"] and s["chosen"]["to"] and [s["chosen"]["from"][0], s["chosen"]["to"][0]] == [n, m]
        if at.get("cursor") is None and name not in LETTERS and there(self.now):
            return
        if at.get("cursor") is not None or n == m and name not in LETTERS:
            within = at.get("cursor")
            if within is not None and not (a := self.eyes.place(block=n, letters=[within - 1 if at.get("exact") else within])["letters"][0]):
                raise Stuck("the place in the paragraph is not there")
            if at.get("exact"):
                # A click on the mark of a note goes to the note.
                a = [round(a[0] + 0.75 * (a[2] - a[0])), a[1], a[2], a[3]]
            if within is None:
                few = [*(self.rng.randrange(min(len(text), 40)) for _ in range(4)), *(self.rng.randrange(len(text)) for _ in range(20))]
                spot = next((box for box in self.eyes.place(block=n, letters=few)["letters"] if visible(box, page)), None)
            else:
                spot = [a[0] - 1, a[1], a[0] + 2, a[3]]
            if not spot:
                raise Stuck("the place in the paragraph is not on the screen")
            self.target = spot
            right = lambda s: s["chosen"]["from"] and s["chosen"]["from"][0] == n and (within is None or abs(s["chosen"]["from"][1] - within) <= (0 if at.get("exact") else 2))
            yield from self.click_beside(n, "click into the wrong paragraph")
            for _ in range(3):
                if (yield from self.click(spot, "click into the paragraph", lambda s: right(s) and s["chosen"]["from"] == s["chosen"]["to"], near=0.1)):
                    return
            raise Stuck("the cursor does not stand there")
        yield from self.select_paragraphs(n, m)

    def reach_words(self, n: int, words: str) -> Moves:
        """Selects some words of a paragraph. They are searched for, as nobody can be sure to hit the edge of a letter. A word can also be clicked on twice, and a sentence three times."""
        text = self.eyes.place(block=n)["text"]
        begin, self.context = text.index(words), "text"
        end = begin + len(words)
        # Three clicks also take the space behind the sentence.
        chosen = lambda s: s["chosen"]["from"] == [n, begin] and (s["chosen"]["to"] == [n, end] or s["chosen"]["to"] == [n, end + 1] and text[end] == " ")
        if not chosen(self.now):
            sentence = re.search(r"[.!?。！？]$", words)
            alone = re.fullmatch("[A-Za-z]+", words) and not re.search(r"[\w'’-]", text[max(0, begin - 1) : begin] + text[end : end + 1])
            click = sentence or alone and (not self.heard(words) or self.can_be_seen(n, begin, end - 1)) and self.rng.random() < CLICKED
            several = self.eyes.place(find=[words])["found"][words] != [n] or text.casefold().count(words.casefold()) > 1
            missed = not click and not several and self.slips("beside")
            if click or missed or not self.heard(words):
                for mark in (begin, end - 1):
                    yield from self.turn_to(n, n, marks=(mark,))
                if several:
                    yield from self.see_part(n, begin, now=True)
            if click:
                yield from self.click_beside(n, "select a word in the wrong paragraph", count=2)
                self.target = next(iter(self.some_letters(n, begin + 1, end - 1).values())) if sentence else self.eyes.place(block=n, letters=[(begin + end) // 2])["letters"][0]
                yield from self.click(self.target, "select the sentence" if sentence else "select the word", chosen, near=0.1, count=3 if sentence else 2)
            elif missed:
                yield from self.drag_past(n, begin, end)
            if not chosen(self.now):
                yield from self.search(words, lambda s: s["chosen"]["from"] if s["chosen"]["words"].casefold() == words.casefold() else None, lambda place: place == [n, begin], several)
            if not chosen(self.now):
                raise Stuck(f"the words are not selected: {self.now['chosen']}")
        self.target = next(iter(self.some_letters(n, begin, end).values()), None)

    def heard(self, words: str) -> bool:
        """Whether the request tells how some words are written: it has them, and no numbers, names or marks are among them."""
        return words in self.request and bool(re.fullmatch("[a-z]+( [a-z]+)*|[\u4e00-\u9fff]+", words)) and not UNHEARD.search(words)

    def can_be_seen(self, n: int, *letters: int) -> bool:
        place = self.eyes.place(block=n, letters=[*letters])
        return all(visible(box, place["page"]) for box in place.get("letters", [None]))

    def some_letters(self, n: int, begin: int, end: int) -> dict[int, Box]:
        """Up to a dozen letters from a part of a paragraph, in any order, without those that are hidden."""
        some = self.rng.sample(range(begin, end), min(12, end - begin))
        place = self.eyes.place(block=n, letters=some)
        return {k: box for k, box in zip(some, place.get("letters", ())) if visible(box, place["page"])}

    def drag_past(self, n: int, begin: int, end: int) -> Moves:
        """Drags across some words, but not from the first letter to the last one."""
        first = max(0, begin - 9)
        place = self.eyes.place(block=n, letters=[*range(first, end + 6)])
        seen = {k: box for k, box in enumerate(place["letters"], first) if visible(box, place["page"])}
        some = [(seen[x], seen[y]) for x in seen for y in seen if x < y and x < begin + 4 and y > end - 5 and abs(x - begin) + abs(y - end + 1) > 2]
        if not some or self.now["chosen"]["words"]:
            return
        a, b = self.rng.choice(some)
        yield from self.do(Drag(grid(a[0] + 0.5, (a[1] + a[3]) / 2), grid(b[2] - 0.5, (b[1] + b[3]) / 2)), "drag across the words, but not to the right letters", slip="beside")

    def neighbors(self, n: int) -> dict[int, Box]:
        """The paragraphs before and after one of them whose lines can all be seen, without what is hidden at the sides."""
        place = self.eyes.place()
        left, top, right, bottom = place["page"]
        some = {k: [max(box[0], left), box[1], min(box[2], right), box[3]] for k in (n - 1, n + 1) if k not in place["tables"] and (box := place["shown"].get(str(k))) and top < box[1] and box[3] < bottom}
        return {k: box for k, box in some.items() if box[2] - box[0] > 60 and self.eyes.place(block=k)["text"]}

    def click_beside(self, n: int, what: str, count: int = 1) -> Moves:
        """Clicks into the paragraph before or after the right one, if that is to go wrong."""
        if "beside" in self.planned and (others := self.neighbors(n)) and self.slips("beside"):
            left, top, right, bottom = self.rng.choice([*others.values()])
            yield from self.click([left, top + 6, min(right, left + 300), bottom], what, near=0.1, slip="beside", count=count)

    def one_line(self, n: int) -> bool:
        """Whether a paragraph has only one line."""
        text = self.eyes.place(block=n)["text"]
        first, last = self.eyes.place(block=n, letters=[0, len(text) - 1])["letters"]
        return bool(first and last) and abs(first[1] - last[1]) < 4

    def reach_first_line(self, n: int) -> Moves:
        """Puts the cursor in front of the first letter of a paragraph, by a click into its first line and the key for the beginning of a line."""
        self.context = "text"
        place, _, _ = yield from self.turn_to(n, n, marks=(0,))
        boxes = self.eyes.place(block=n, letters=[*range(min(len(place["text"]), IN_A_LINE))])["letters"]
        line = [box for box in boxes if box and abs(box[1] - boxes[0][1]) < 4]
        # In front of the first letter of a point in a list, the key goes on to its number.
        some = [box for box in line[2:] or line[-1:] if visible(box, place["page"])]
        if not some:
            raise Stuck("no letter of the line can be seen")
        yield from self.click_beside(n, "click into the wrong paragraph")
        self.target = self.rng.choice(some)
        stands = lambda s: s["chosen"]["from"] and s["chosen"]["from"] == s["chosen"]["to"] and s["chosen"]["from"][0] == n
        if not (yield from self.click(self.target, "click into the first line of the paragraph", stands, near=0.1)) or not (yield from self.press("home", "go to the beginning of the line", lambda s: stands(s) and s["chosen"]["from"][1] == 0)):
            raise Stuck("the cursor does not stand in front of the paragraph")

    def reach_beginning(self, n: int) -> Moves:
        """Puts the cursor in front of the first letter of a paragraph, by a click anywhere into it and the key for the beginning of a paragraph."""
        self.context = "text"
        yield from self.turn_to(n, n)
        text = self.eyes.place(block=n)["text"]
        # From in front of its first letter, the key leads to the paragraph before.
        some = sorted((box for k, box in self.some_letters(n, 0, len(text)).items() if k > 4 or k == len(text) - 1), key=lambda box: box[1])
        if not some:
            raise Stuck("no letter of the paragraph can be seen")
        # If it goes on on the next page, what is between its lines there does not belong to it.
        cut = max(range(1, len(some)), key=lambda k: some[k][1] - some[k - 1][1], default=0)
        if cut and some[cut][1] - some[cut - 1][1] > PAGE_END:
            some = max(some[:cut], some[cut:], key=len)
        left, _, right, _ = self.rng.choice(some)
        self.target = [left, some[0][1], right, some[-1][3]]
        inside = lambda s: s["chosen"]["from"] == s["chosen"]["to"] and s["chosen"]["from"] and s["chosen"]["from"][0] == n and s["chosen"]["from"][1] > 0
        if not (yield from self.click(self.target, "click anywhere into the paragraph", inside)) or not (yield from self.press("ctrl+up", "go to the beginning of the paragraph", lambda s: s["chosen"]["from"] == s["chosen"]["to"] == [n, 0])):
            raise Stuck("the cursor does not stand in front of the paragraph")

    def select_paragraphs(self, n: int, m: int) -> Moves:
        """Selects whole paragraphs with keys. Only if it is a single one with one line, that line is what is selected. The paragraph beside it, or one too many, can be seen by its color, and keys put it right."""
        text = self.eyes.place(block=m)["text"]
        whole = lambda s: [s["chosen"]["from"], s["chosen"]["to"]] == [[n, 0], [m, len(text)]]
        before = lambda k: lambda s: s["chosen"]["from"] == s["chosen"]["to"] == [k, 0]
        if not whole(self.now):
            yield from self.turn_to(n, n, marks=(0,))
            others = [*self.neighbors(n), *(k for k in self.neighbors(m) if k > m > n)] if "beside" in self.planned else []
            other = self.rng.choice(others) if others and self.slips("beside") else None
            too_many = other is not None and other > m > n
            if other is not None and not too_many:
                yield from self.wrongly(self.select_paragraphs(other, other), "beside")
                if other > n:
                    yield from self.press("ctrl+up", "go to the beginning of the paragraph", before(other))
                yield from self.press("ctrl+up" if other > n else "ctrl+down", f"go one paragraph {'up' if other > n else 'down'}", before(n))
            elif n == m and self.one_line(n):
                yield from self.reach_first_line(n)
                yield from self.press("shift+end", "select to the end of the line", whole)
            else:
                yield from self.reach_beginning(n)
            for _ in range(2 * (m - n + 1)):
                if whole(self.now):
                    break
                last = self.now["chosen"]["to"]
                yield from self.press("ctrl+shift+down", "select down to the end of the paragraph", lambda s, last=last: s["chosen"]["to"] != last)
            if too_many:
                yield from self.do(Press("ctrl+shift+down"), "take one paragraph too many", lambda s: s["chosen"]["to"] and s["chosen"]["to"][0] == other, slip="beside")
                yield from self.press("ctrl+shift+up", "go back over the last paragraph", lambda s: s["chosen"]["to"] == [other, 0])
                yield from self.press("shift+left", "leave out the last paragraph", whole)
            if not whole(self.now):
                raise Stuck(f"the paragraphs are not selected: {self.now['chosen']}")
            if str(m) not in self.eyes.place()["shown"]:
                raise Stuck("the last paragraph cannot be found on the screen")
        self.target = next((box for k in range(m, n - 1, -1) for box in self.some_letters(k, 0, len(self.eyes.place(block=k)["text"])).values()), None)

    def reach_end(self, n: int) -> Moves:
        """Puts the cursor behind the last letter of a paragraph. Before that the whole paragraph is selected, so that its color shows that it is the right one."""
        text = self.eyes.place(block=n)["text"]
        yield from self.select_paragraphs(n, n)
        if not (yield from self.press("end", "go to the end of the paragraph", lambda s: s["chosen"]["from"] == s["chosen"]["to"] == [n, len(text)])):
            raise Stuck("the cursor does not stand behind the paragraph")

    def turn_to(self, n: int, m: int, begin: str = "", end: str = "", marks: Sequence[int] = ()) -> Moves:
        """Turns the wheel until some paragraphs, some cells of a table, or these letters of a paragraph are on the screen. Gives back what is there, and the boxes of the first and the last of them.
        Of paragraphs that are too long for the screen it is the beginning, and nothing for the last one."""
        searched, up, turns = False, None, 0
        for _ in range(25):
            place = self.eyes.place(block=n, **({"cells": [begin, end]} if begin else {}), **({"letters": [*marks]} if marks else {}))
            page = place["page"]
            first, last = (place.get("cells", {}).get(name) for name in (begin, end or begin)) if begin else (place["shown"].get(str(n)), place["shown"].get(str(m)))
            within = lambda box: page[1] < box[1] and box[3] < page[3]
            heading = place.get("heading")
            if heading is not None and within(place["shown"].get(str(heading), [0, 0, 0, 0])):
                self.passed = heading
            if first and marks and (some := place.get("letters")) and all(some):
                first, last = some[0], some[-1]
            if first and last and within([0, first[1], 0, last[3]]):
                side = next((side for box in (first, last) if (side := (box[2] > page[2]) - (box[0] < page[0]))), 0) if marks or begin else 0
                if not side:
                    return place, first, last
                yield from self.scroll(page, 3 * side, "scroll to the side", "x")
                continue
            if first and not marks and not begin and (first[1] <= page[1] and last and last[3] >= page[3] if n == m else page[1] < first[1] < page[1] + (page[3] - page[1]) / 4 and first[3] < page[3]):
                return place, first, first if n == m else None
            shown = sorted(map(int, place["shown"]))
            if not first and shown and not searched and min(abs(n - k) for k in shown) > FAR * len(shown):
                searched = True
                yield from self.look_for(n, 2 * len(shown))
                continue
            # Between two pages no paragraph can be seen, and the way that has been taken is still the right one. A note stands below the text.
            before, up = up, first[1] <= page[1] if first else n < shown[0] if shown else not self.now["chosen"]["from"] if up is None else up
            turns += before is not None and up != before
            ticks = self.rng.randint(2, 3) if first else self.half((page[3] - page[1]) / TICK_PIXELS["swriter"])
            yield from self.scroll(page, (1 if up else -1) * max(1, ticks // (1 + turns)), "scroll to the paragraph")
        raise Stuck("the paragraph does not come up")

    def see_part(self, n: int, letter: int = 0, now: bool = False) -> Moves:
        """Scrolls up to the heading above a paragraph, as long as this letter stays in view. Without it, nobody can tell which part of the text the paragraph is in.

        It is enough to have passed the heading on the way, unless it has to be seen `now`, as after a jump.
        """
        for _ in range(8):
            place = self.eyes.place(block=n, letters=[letter])
            page, heading, box = place["page"], place.get("heading"), next(iter(place.get("letters", ())), None)
            where = place["shown"].get(str(heading))
            if heading is None or not box or where and page[1] < where[1] or not now and heading == self.passed:
                return
            ticks = min(self.rng.randint(2, 4), int((page[3] - box[3]) // TICK_PIXELS["swriter"]))
            if ticks < 1:
                return
            yield from self.scroll(page, ticks, "scroll up to the heading")

    def look_for(self, n: int, close: int) -> Moves:
        """Goes far away in a long text by searching for words that somebody has said, if they stand there or a little above it."""
        found = {name: [k for k in some if n - close <= k <= n] for name, some in self.eyes.place(find=self.named)["found"].items()}
        name = max((name for name in found if found[name]), key=lambda name: found[name][-1], default=None)
        if not name:
            return
        yield from self.search(name, lambda s: s["chosen"]["from"] if s["chosen"]["words"].casefold() == name.casefold() else None, lambda place: place[0] == found[name][-1])

    def look_for_row(self, row: int) -> Moves:
        """Goes far away in a table by searching for a name that somebody has said and that stands in this row."""
        found = {name: some for name, some in self.eyes.place(find=self.named).get("found", {}).items() if len(some) <= MOST_FOUND and any(n == row for _, n in some)}
        if found:
            yield from self.search(min(found, key=lambda name: len(found[name])), lambda s: s["chosen"]["cells"], lambda cells: corners({"cells": cells[0]})[1] == row)

    def search(self, name: str, place: Callable[[Row], Any], right: Callable[[Any], bool], several: bool = False) -> Moves:
        """Goes from one place with these words to the next one until it is the right one. `place` says from a look where the words are selected now.

        If they stand in `several` places and something is to go wrong, it stops at a wrong one, or goes on after the right one.
        """
        field = lambda s: next((t.get("text") for t in s["tools"] if t["name"] == "Find Values"), None)

        def begin() -> Moves:
            yield from self.press("ctrl+f", "open the search", lambda s: field(s) is not None)
            # LibreOffice writes there what is selected.
            if field(self.now).casefold() != name.casefold():
                yield from self.write(name, "write what to look for", lambda s: field(s) == name)

        yield from begin()
        stops = several and self.rng.random() < 0.5
        for _ in range(MOST_FOUND):
            before = place(self.now)
            yield from self.press("enter", "look for it", lambda s, before=before: place(s) not in (None, before))
            now = place(self.now)
            # In a table it is the name of the table.
            if several and now and isinstance(now[0], int):
                yield from self.see_part(*now, now=True)
            if now and right(now):
                if several and self.slips("beside"):
                    yield from self.do(Press("enter"), "go on after the right place", lambda s: place(s) not in (None, now), slip="beside")
                    yield from self.press("shift+enter", "go back to the place before", lambda s: right(place(s)))
                break
            if now and stops and self.slips("beside"):
                yield from self.do(Press("escape"), "close the search at the wrong place", lambda s: field(s) is None, slip="beside")
                yield from begin()
        yield from self.press("escape", "close the search", lambda s: field(s) is None)

    def reach_slide(self, at: Row, name: str) -> Moves:
        n = at["slide"]
        self.context = "pagepane"
        if name == "replace":
            return
        for _ in range(20):
            place = self.eyes.place()
            where, panel = place["slides"].get(str(n)), place["panel"]
            if where and panel[1] + 20 < (where[1] + where[3]) / 2 < panel[3] - 20:
                break
            shown = sorted(map(int, place["slides"]))
            up = n <= shown[0]
            yield from self.scroll(panel, (1 if up else -1) * (1 if where else self.half((panel[3] - panel[1]) / TICK_PIXELS["simpress"])), "scroll to the slide")
        else:
            raise Stuck("the slide does not come up")
        self.target = where
        if self.now["chosen"]["slide"] != n:
            others = [box for number, box in place["slides"].items() if abs(int(number) - n) == 1 and int(number) != self.now["chosen"]["slide"] and panel[1] < box[1] and box[3] < panel[3]]
            if others and self.slips("beside"):
                yield from self.click(self.rng.choice(others), "click on the wrong slide", slip="beside")
            yield from self.click(where, "click on the slide", lambda s: s["chosen"]["slide"] == n)
        if "shape" not in at:
            return
        for _ in range(8):
            place = self.eyes.place(**({"shape": at["shape"], "line": at["line"], "words": at["words"]} if "words" in at else {}))
            if len(place["shapes"]) > at["shape"] and place["shapes"][at["shape"]]:
                break
            time.sleep(0.2)
        else:
            raise Stuck("the box is not there")
        shape = place["shapes"][at["shape"]]
        if "cell" in at:
            yield from self.reach_slide_cell(at)
            return
        lines = [line for line in shape["lines"] if line["text"].strip()]
        spot = self.rng.choice([line for line in lines if self.eyes.written(line["box"])] or lines[:1])["box"] if lines else shape["box"]
        whole = at.get("whole") or name == "fill"
        page = place["page"]
        for _ in range(6):
            up, down = spot[1] < page[1], spot[3] > page[3]
            if up == down:
                break
            yield from self.scroll(page, 3 if up else -3, "scroll to the box")
            place = self.eyes.place(**({"shape": at["shape"], "line": at["line"], "words": at["words"]} if "words" in at else {}))
            shape = place["shapes"][at["shape"]]
            lines = [line for line in shape["lines"] if line["text"].strip()]
            spot = lines[0]["box"] if lines else shape["box"]
        self.target, self.context = spot, "drawtext"
        if "line" in at and "words" not in at:
            self.target = lines[at["line"]]["box"]
            writing = self.now["chosen"]["writing"] and self.now["chosen"]["shapes"] == [at["shape"]]
            if not (yield from self.click(self.target, "click into the point", lambda s: s["chosen"]["writing"], near=0.15, count=1 if writing else 2)):
                raise Stuck("the cursor is not in the text")
            return
        chosen = lambda s: not s["chosen"]["writing"] and s["chosen"]["shapes"] == [at["shape"]]
        # What is done to a whole box happens to all of its text, but not to the look of Chinese letters, and large letters do not become small ones.
        if chosen(self.now) and (whole or "words" not in at and self.offers(name) and not (name.startswith("ChangeCase") or name in LETTERS and any(ord(c) > 0x2E80 for line in lines for c in line["text"]))):
            self.context = "draw"
            return
        # The edge of a box cannot be seen before the box is selected, so the way goes through its text.
        writing = self.now["chosen"]["writing"]
        if not writing or self.now["chosen"]["shapes"] != [at["shape"]]:
            left, top, right, bottom = spot
            # Right after something was written on another slide, this only selects the box.
            for part in (spot, self.rng.choice(([left, top, left + (right - left) * 0.2, bottom], [right - (right - left) * 0.2, top, right, bottom]))):
                if (yield from self.click(part, "click into the text", lambda s: s["chosen"]["writing"], count=2)):
                    break
            else:
                raise Stuck("the cursor is not in the text")
        if whole:
            self.context = "draw"
            yield from self.press("escape", "select the whole box", chosen)
        elif "words" in at:
            self.target = place["letters"]
            if self.now["chosen"]["inside"] != at["words"]:
                yield from self.click(self.target, "select the word", lambda s: s["chosen"]["inside"] == at["words"], near=0.15, count=2)
        else:
            yield from self.press("ctrl+a", "select all of the text", lambda s: s["chosen"]["inside"])

    def reach_slide_cell(self, at: Row) -> Moves:
        """Puts the cursor into a cell of a table on the slide."""
        number = at["cell"][0] * at["columns"] + at["cell"][1]
        self.context = "table"
        self.target = self.eyes.place(shape=at["shape"], cell=at["cell"])["cell"]
        if self.now["chosen"]["cell"] == number:
            return
        # One click only selects the table when nobody is writing in it yet. After two, LibreOffice is busy until the tool bar for tables is there, and a click before that is lost.
        first = self.now["chosen"]["cell"] is None
        ready = lambda s: s["chosen"]["cell"] == number and (not first or any(t["bar"] == "Table" for t in s["tools"]))
        yield from self.click(self.target, "click into the cell", ready, count=2 if first else 1, patience=4 if first else 0)
        if self.now["chosen"]["cell"] != number:
            raise Stuck("the cursor is not in the cell")

    def together(self, steps: list[Row]) -> Row | None:
        """What two steps are about, if they do the same to two parts of one sheet or text and it can be done to both of them at once."""
        if len(steps) < 2 or not steps[0].get("command") or moves_others(steps[0]) or any(steps[0].get(k) != steps[1].get(k) for k in ("command", "args")):
            return None
        one, two = (step["at"] for step in steps[:2])
        for kind in ("columns", "rows"):
            if one.get("sheet") == two.get("sheet") and {*one} == {*two} == {"sheet", kind}:
                (a, b), (c, d) = sorted((min(ends), max(ends)) for ends in ((split(end)[0] if kind == "columns" else end for end in at[kind]) for at in (one, two)) for ends in [[*ends]])
                if c == b + 1:
                    return one | {kind: [letter(a), letter(d)] if kind == "columns" else [a, d]}
        if "sheet" in one and one["sheet"] == two.get("sheet") and ({*one} == {*two} and {*one} & {"columns", "rows"} or {*one} == {*two} == {"sheet", "cells"} and EVERYTHING not in (one["cells"], two["cells"])):
            if "cells" in one:
                rows = lambda at: corners(at)[3] - corners(at)[1]
                _, top, _, bottom = self.eyes.place()["seen"]
                if rows(two) > max(rows(one), bottom - top - 3):
                    one, two = two, one
                # F8, which selects as far as somebody scrolls, lets go of what was selected before. Nothing but the wheel leads from one part to the other.
                if rows(two) > bottom - top - 3 or abs(corners(two)[1] - corners(one)[3]) > MOST_SCROLLS / 3 * (bottom - top):
                    return None
            return one | {"also": two}
        return None

    def also(self, at: Row) -> Moves:
        """Selects another part together with what is selected. Shift and F8 stand for the key that is held while somebody clicks there."""
        at, planned, self.planned = at | {"more": True}, self.planned, []
        yield from self.press("shift+f8", "begin to select more")
        yield from self.bring(corners(at))
        yield from self.select(at, 0)
        if not covers(self.now["chosen"], at):
            raise Stuck(f"the two parts are not selected: {self.now['chosen']}")
        yield from self.press("shift+f8", "end the selection")
        self.planned = planned

    def ways_to(self, command: str) -> list[Route]:
        """The ways that are there now. What can be seen decides most of the time, see HABIT, and otherwise the more usual ones tend to come first."""
        known = self.routes[self.now["app"]].get(command, [])
        shown = {(t["bar"], t["index"]) for t in self.now["tools"] if t.get("on")}
        usable = [r for r in known if r.kind == "menu" or r.kind == "tool" and (r.path[0], r.index) in shown or r.kind == "popup" and self.target and r.path[0] == self.context or r.kind == "keys"]
        if self.beside(command):
            usable.append(Route("side", (command,)))
        self.fit(command, usable)
        want = {"menu": ("menu",), "dialog": ("menu",), "submenu": ("menu",), "ignored": ("tool", "side")}.get(next(iter(self.planned), ""), ())
        usual = self.rng.random() < self.habit
        place = lambda r: -FIRST.index("keys" if r.kind == "popup" and self.last else r.kind) if usual else 0
        some = sorted(usable, key=lambda r: (r.kind != self.shun, place(r), self.rng.random() ** (1 / self.ways[r.kind])), reverse=True)
        return sorted(some, key=lambda r: r.kind in want, reverse=True) if some and (some[0].kind in want or not usual) else some

    def fit(self, command: str, usable: list[Route]) -> None:
        """Not every slip can happen with every command. One that has no place at the last command does not happen."""
        menus = [r for r in usable if r.kind == "menu"]
        button = len(usable) > 1 and any(r.kind in ("tool", "side") for r in usable)
        never = {kind for kind, can in (("menu", menus), ("dialog", menus), ("submenu", any(len(r.path) > 2 for r in menus)), ("ignored", button)) if not can} if self.final else ()
        self.planned = [kind for kind in self.planned if kind not in never]

    def beside(self, command: str) -> Row | None:
        """The button of a command in the side bar, which only has names."""
        if command.removeprefix(".uno:") not in SIDE:
            return None
        names = {name for name, own in SIDE_NAMES.items() if f".uno:{own}" == command} or {plain(label).casefold() for label in self.catalog[self.now["app"]]["labels"].get(command, {}).values()}
        return next((i for i in self.now["side"] if i["role"] in ("push button", "toggle button") and i.get("on") and i["name"] and i["name"].casefold() in names), None)

    def take(self, route: Route, until: Until, what: str) -> Moves:
        """Goes one way to a command. Says whether it did something."""
        if route.kind == "keys":
            return (yield from self.press(route.path[0], what, until))
        slip = "ignored" if self.ignored else ""
        if slip:
            until = lambda s: False
        if route.kind == "side":
            return (yield from self.click(self.beside(route.path[0])["box"], what, until, slip=slip))
        if route.kind == "tool":
            button = next(t for t in self.now["tools"] if (t["bar"], t["index"]) == (route.path[0], route.index))
            left, top, right, bottom = button["box"]
            return (yield from self.click([left, top, min(right, left + 26), bottom], what, until, slip=slip))
        if route.kind == "popup":
            yield from self.click(self.target, "open the menu of the right button", lambda s: s["menus"], near=0.1, button="right")
        else:
            open_now = lambda s: s["menus"] and any(m["name"] == route.path[0] and m.get("selected") for m in s["bar"])
            if not open_now(self.now):
                yield from self.astray(route.path[0])
            at = next(i for i, m in enumerate(self.now["bar"]) if m["name"] == route.path[0])
            for _ in range(2):
                if open_now(self.now) or (yield from self.click(self.now["bar"][at]["box"], f"open the menu {route.path[0]}", open_now)):
                    break
        names = route.path[1:]
        for depth, name in enumerate(names):
            if len(self.now["menus"]) <= depth:
                return False
            entry = next((e for e in self.now["menus"][depth] if e["name"].replace("…", "...") == name), None)
            if entry is None or not entry.get("on"):
                return False
            if depth == len(names) - 1:
                if self.trying:
                    entries, trying, self.trying = self.now["menus"][depth], self.trying, None
                    far = lambda e: abs(entries.index(e) - entries.index(entry))
                    barred = {r.path for command in self.out for r in self.routes[self.now["app"]].get(command, ())}
                    gray = sorted((e for e in entries if e["name"] and not e.get("on") and far(e) < 3 and (*route.path[: depth + 1], e["name"].replace("…", "...")) not in barred), key=far)
                    if not gray:
                        raise Stuck("nothing gray is next to it")
                    yield from self.in_vain(label(gray[0]), f"click on {gray[0]['name']} beside it, which is gray", trying["times"])
                if self.rests:
                    self.rests = False
                    yield from self.rest(entry, next(e for e in self.now["menus"][depth] if e["name"] and e is not entry))
                return (yield from self.click(label(entry), what, until, whole=entry["box"]))
            below = lambda s, depth=depth: len(s["menus"]) > depth + 1 and any(e["name"].replace("…", "...") == names[depth + 1] for e in s["menus"][depth + 1])
            if below(self.now):
                continue
            others = [e for e in self.now["menus"][depth] if e is not entry and e.get("on") and e.get("more")]
            if route.kind == "menu" and others and self.slips("submenu"):
                other = self.rng.choice(others)
                yield from self.click(label(other), f"open {other['name']}", lambda s, depth=depth: len(s["menus"]) > depth + 1, slip="submenu", whole=other["box"])
            yield from self.click(label(entry), f"open {name}", below, whole=entry["box"])
        return False

    def rest(self, entry: Row, other: Row) -> Moves:
        """Goes to an entry of the open menu without a click, and sees that this line and no other one is raised."""
        left, top, right, bottom = label(entry)
        spot = [self.rng.uniform(a + (b - a) / 3, b - (b - a) / 3) for a, b in ((left, right), (top, bottom))]
        if not (yield from self.do(Hover(grid(*spot)), f"rest on {entry['name'].rstrip('.…')}", lambda s: self.eyes.raised(entry["box"], other["box"]), box=entry["box"])):
            raise Stuck(f"{entry['name']} is not raised")

    def astray(self, right: str) -> Moves:
        """Looks for a command in other menus before the right one, as somebody does who has not found it yet. No menu is opened twice."""
        slip = self.slips("menu", "dialog")
        if not slip:
            return
        others = sorted((m for m in self.now["bar"] if m["name"] not in (right, "Window") and not (slip == "dialog" and m["name"] in SLOW_MENUS)), key=lambda m: self.rng.random() ** (1 / TRIED.get(m["name"], 1)), reverse=True)
        for menu in others[: self.rng.choices([*WRONG_MENUS], [*WRONG_MENUS.values()])[0]]:
            yield from self.click(menu["box"], f"open the menu {menu['name']}", lambda s: s["menus"], slip=slip)
            if slip == "dialog" and (some := self.leading()):
                count, other = len(dialogs(self.now)), self.rng.choice(some)
                yield from self.click(label(other), f"open the wrong dialog {other['name']}", lambda s: len(dialogs(s)) > count, slip=slip, whole=other["box"])
                yield from self.clear()
                return

    def look_in(self, place: Row, wanted: Iterable[str] = ()) -> Moves:
        """Opens a menu, a dialog or a part of the side bar where the command is not, sees that, and leaves it again. No place is opened twice, and nothing is changed there."""
        before = self.now["undo"]
        if "deck" in place:
            decks = lambda: self.eyes.ask("decks")["decks"]
            there = decks()
            here = next((name for name, deck in there.items() if deck["on"]), None)
            if not here or here == place["deck"] or place["deck"] not in there:
                raise Stuck("the side bar is not open")
            yield from self.click(there[place["deck"]]["box"], f"look in the side bar {place['deck']}", lambda s: decks()[place["deck"]]["on"], slip="elsewhere")
            yield from self.click(there[here]["box"], f"go back to the side bar {here}", lambda s: decks()[here]["on"])
            return
        path = place.get("path", ())
        count, last = len(dialogs(self.now)), len(path) - 1
        if "popup" in place:
            if not self.target:
                raise Stuck("there is nothing to click on with the right button")
            yield from self.click(self.target, "look in the menu of the right button", lambda s: s["menus"], near=0.1, slip="elsewhere", button="right")
        else:
            yield from self.click(next(m["box"] for m in self.now["bar"] if m["name"] == path[0]), f"look in the menu {path[0]}", lambda s: s["menus"], slip="elsewhere")
        for depth, name in enumerate(path[1:], 1):
            entry = next((e for e in self.now["menus"][depth - 1] if e["name"].replace("…", "...") == name and e.get("on")), None) if len(self.now["menus"]) >= depth else None
            if not entry:
                raise Stuck(f"{name} is not there to look in")
            opens = place["dialog"] and depth == last
            yield from self.click(label(entry), f"look in {name.rstrip('.')}", lambda s, depth=depth, opens=opens: len(dialogs(s)) > count if opens else len(s["menus"]) > depth, slip="elsewhere", whole=entry["box"])
        while some := self.now["menus"]:
            if not (yield from self.press("escape", "close the menu, it is not there", lambda s, n=len(some): len(s["menus"]) < n)):
                raise Stuck("the menu does not close")
        if some := dialogs(self.now)[count:]:
            names = lambda s: {plain(i["name"]).casefold() for i in dialogs(s)[-1]["items"]}
            held = first = names(self.now)
            if place.get("page"):
                yield from self.click(item(some[-1], place["page"], roles=("page tab",))["box"], f"look at the page {place['page']}", lambda s: names(s) != first, slip="elsewhere")
                some, held = dialogs(self.now), first | names(self.now)
            if held & {*wanted}:
                raise Stuck("it could have been done there")
            button = item(some[-1], "Close", "Cancel", roles=("push button",))
            gone = lambda s: len(dialogs(s)) <= count
            # A window that people can keep open while they go on does not close with Escape.
            if not (yield from self.click(button["box"], "close the dialog, it is not there", gone) if button and (plain(button["name"]) == "Close" or self.rng.random() < 0.6) else self.press("escape", "close the dialog, it is not there", gone)):
                raise Stuck("the dialog does not close")
        if self.now["undo"] != before:
            raise Stuck("something has been changed on the way")

    def in_vain(self, box: Box, what: str, times: int, beside: Iterable[str] = ()) -> Moves:
        """Clicks several times at the same place although nothing is done there. At most something small looks different then. `beside` says what does not count."""
        spot, before = Click(grid((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)), self.now
        for _ in range(times):
            self.last = None
            yield from self.do(spot, what, slip="dead")
        if some := {*touched(before, self.now)} - {*beside}:
            raise Stuck(f"it did something to {what}: {some}")

    def once_more(self, how: str, times: int) -> Moves:
        """Clicks on something that is open or selected already."""
        chosen = self.now["chosen"]
        if how == "dock":
            if sum(PROGRAMS.get(name.rpartition(".")[2]) == self.now["app"] for name in self.now["open"]) != 1:
                raise Stuck("the program has several windows")
            yield from self.in_vain(self.button(self.now["app"]), "go to the program, which is open already", times)
        elif how == "tab":
            yield from self.in_vain(self.eyes.place()["tabs"][chosen["sheet"]], "go to the tab, which is open already", times)
        else:
            box = self.target
            if self.now["app"] == "swriter":
                if not chosen["from"] or chosen["from"] != chosen["to"]:
                    raise Stuck("a click would end the selection")
                place = self.eyes.place(block=chosen["from"][0], letters=[self.rng.randrange(20) for _ in range(6)])
                box = next((b for b in place.get("letters", ()) if visible(b, place["page"]) and abs(b[0] - self.target[0]) > 20), None)
            if not box:
                raise Stuck("there is nothing to click on again")
            yield from self.in_vain(box, "click on it, although it is selected already", times)

    def words_beside(self, command: str) -> Row | None:
        """The words in the side bar that say what a field or a button next to them is for, if they are about this command."""
        stems = lambda text: {word.rstrip("s") for word in re.findall(r"[a-z]{5,}", text.casefold())}
        own = set().union(*(stems(plain(label)) for label in self.catalog[self.now["app"]]["labels"].get(command, {}).values()))
        return next((i for i in self.now["side"] if i["role"] == "label" and stems(i["name"]) and stems(i["name"]) <= own), None)

    def gap(self, button: Row) -> Box:
        """A place right beside a button where a click does nothing: the line between it and the next group, or the edge of the tool bar below it."""
        left, top, right, bottom = button["box"]
        others = [t["box"] for t in self.now["tools"] if t["bar"] == button["bar"] and t is not button and t["name"]]
        lines = [[right + 2, top + 8, a - 2, bottom - 8] for a, *_ in others if 6 <= a - right <= 10] + [[c + 2, top + 8, left - 2, bottom - 8] for _, _, c, _ in others if 6 <= left - c <= 10]
        return self.rng.choice(lines) if lines and self.rng.random() < 0.7 else [left, bottom + 1, min(right, left + 26), bottom + 3]

    def too_early(self, command: str, times: int) -> Moves:
        """Gives a command before the thing is selected that it is for. It is gray and nothing happens, or it only changes what will be written next."""
        name = command.removeprefix(".uno:")
        button = self.tool(name)
        if button and button.get("on") and name in LETTERS and self.now["app"] == "swriter" and self.now["chosen"]["from"] == self.now["chosen"]["to"]:
            left, top, right, bottom = button["box"]
            # It only changes how the next letters would look, but it can be undone all the same.
            yield from self.in_vain([left, top, min(right, left + 26), bottom], "click on the button while no words are selected", times, ("undo",))
            return
        if button and not button.get("on"):
            left, top, right, bottom = button["box"]
            yield from self.in_vain([left, top, min(right, left + 26), bottom], "click on the gray button", times)
            return
        path = next((r.path for r in self.routes[self.now["app"]].get(command, []) if r.kind == "menu"), ("",))
        if not (menu := next((m for m in self.now["bar"] if m["name"] == path[0]), None)):
            raise Stuck("nothing is gray")
        yield from self.click(menu["box"], f"open the menu {path[0]}", lambda s: s["menus"], slip="early")
        for depth, name in enumerate(path[1:]):
            entry = next((e for e in self.now["menus"][depth] if e["name"].replace("…", "...") == name), None) if len(self.now["menus"]) > depth else None
            if entry and not entry.get("on"):
                yield from self.in_vain(label(entry), f"click on {name}, which is gray", times)
                yield from self.clear()
                return
            if not entry or depth == len(path) - 2:
                break
            yield from self.click(label(entry), f"open {name}", lambda s, depth=depth: len(s["menus"]) > depth + 1, slip="early", whole=entry["box"])
        raise Stuck(f"{path[-1]} is not gray")

    def leading(self) -> list[Row]:
        """The entries of the open menu that open a dialog and do nothing else. The one for the spelling selects other words."""
        out = {plain(label) for command in (*self.out, ".uno:SpellingAndGrammarDialog") for label in self.catalog[self.now["app"]]["labels"].get(command, {}).values()}
        return [e for e in (self.now["menus"][0] if self.now["menus"] else ()) if e.get("on") and not e.get("more") and e["name"].endswith(("...", "…")) and e["name"].replace("…", "...") not in out]

    def in_open_menu(self, command: str) -> Row | None:
        """The entry of a command, if the menu that it is in is open already."""
        above = next((m["name"] for m in self.now["bar"] if m.get("selected")), None)
        names = {r.path[-1] for r in self.routes[self.now["app"]].get(command, []) if r.kind == "menu" and r.path[0] == above and len(r.path) == len(self.now["menus"]) + 1}
        return next((e for e in self.now["menus"][-1] if e["name"].replace("…", "...") in names and e.get("on")), None) if names else None

    def through_open_menus(self, command: str) -> list[Route]:
        """The ways to a command that begin with the menus that are open already."""
        above = next((m["name"] for m in self.now["bar"] if m.get("selected")), None)
        shown = [{e["name"].replace("…", "...") for e in menu} for menu in self.now["menus"]]
        return [r for r in self.routes[self.now["app"]].get(command, []) if shown and r.kind == "menu" and r.path[0] == above and len(r.path) > len(shown) and all(name in names for name, names in zip(r.path[1:], shown))]

    def command(self, command: str, until: Until | None = None, kinds: Iterable[str] = ()) -> Moves:
        """Runs a command by one of the ways to it, and by another one if nothing has happened."""
        command = command if ":" in command else f".uno:{command}"
        places, self.looking = self.looking, ()
        if places and not self.tool(command.removeprefix(".uno:")) and not self.beside(command):
            here = any(r.kind == "popup" and r.path[0] == self.context for r in self.routes[self.now["app"]].get(command, []))
            for place in [place for place in places if "popup" not in place or self.target and not here]:
                yield from self.look_in(place, {plain(label).casefold() for label in self.catalog[self.now["app"]]["labels"].get(command, {}).values()})
            kinds = kinds or [r.kind for r in self.ways_to(command) if r.kind != "keys"]
        if self.trying and self.trying["how"] in ("beside", "words"):
            trying, self.trying = self.trying, None
            button = self.tool(command.removeprefix(".uno:")) if trying["how"] == "beside" else self.words_beside(command)
            if not button or trying["how"] == "beside" and not button.get("on"):
                raise Stuck("there is nothing beside which somebody could click")
            yield from self.in_vain(self.gap(button) if trying["how"] == "beside" else button["box"], "click beside the button" if trying["how"] == "beside" else f"click on the words {button['name']}", trying["times"])
            kinds = (trying["then"],) if trying.get("then") else [r.kind for r in self.ways_to(command) if r.kind != "keys"]
        elif self.trying:
            kinds = ("menu",)
        before = (self.now["undo"], len(dialogs(self.now)))
        # Impress says nothing about a list that is made while somebody writes in its text, not even that it can be undone.
        silent = self.now["app"] == "simpress" and command.removeprefix(".uno:") in NUMBERED
        until = until or (lambda s: not s["menus"] and (silent or (s["undo"], len(dialogs(s))) != before))
        if entry := self.in_open_menu(command):
            if (yield from self.click(label(entry), f"menu: {entry['name']}", until, whole=entry["box"])) or not self.now["menus"]:
                return
            yield from self.clear()
        some = self.through_open_menus(command) or [r for r in self.ways_to(command) if not kinds or r.kind in kinds]
        if not some:
            raise Stuck(f"no way to {command}")
        for number, route in enumerate(some[:3], 1):
            self.ignored = route.kind in ("tool", "side") and number < len(some[:3]) and bool(self.slips("ignored"))
            if (yield from self.take(route, until, f"{route.kind}: {' > '.join(route.path)}")):
                self.used = route
                return
            if self.now["menus"]:
                yield from self.clear()
            elif not self.ignored:
                break
        self.quiet = command

    def tool(self, command: str) -> Row | None:
        """The button or field of a command on a tool bar."""
        places = {(r.path[0], r.index) for r in self.routes[self.now["app"]].get(f".uno:{command}", []) if r.kind == "tool"}
        return next((t for t in self.now["tools"] if (t["bar"], t["index"]) in places), None)

    def over(self, box: Box, text: str) -> Moves:
        """Writes something into a field, over what stands there."""
        fields = lambda s: [i for i in (*(i for w in dialogs(s) for i in w["items"]), *s["side"], *s["tools"]) if i.get("text") is not None]
        held = lambda s: next((i["text"] for i in fields(s) if i["box"][:2] == box[:2]), None)
        # A field that has just been written into can keep the keyboard when the next one is clicked on.
        elsewhere = lambda: any(i.get("focused") for i in fields(self.now) if i["box"][:2] != box[:2])
        here = [i for i in fields(self.now) if i["box"][:2] == box[:2]]
        left, top, right, bottom = box
        if any(i["role"] == "spin button" for i in here):
            right -= STEP_BUTTONS
        # The first field of a window that has just opened is often selected already, so that one can write at once. A click into the box beside the formula selects all of it.
        chosen = lambda: any(i.get("focused") and i.get("all") for i in fields(self.now) if i["box"][:2] == box[:2]) and self.eyes.marked(box)
        ready = chosen()

        def enter(select: bool = False) -> Moves:
            yield from self.click([left, top, right, bottom], "click into the field", near=0.15, whole=box)
            if elsewhere():
                yield from self.click([left, top, left + (right - left) * 0.4, bottom], "click into the field again", near=0.1, whole=box)
            if select and not chosen():
                yield from self.press("ctrl+a", "select what stands in the field")

        for attempt in range(3):
            if not attempt and ready:
                pass
            elif not attempt and held(self.now) == "":
                yield from enter()
            elif not attempt and held(self.now) and self.slips("field"):
                yield from enter()
                if not chosen():
                    yield from self.write(text, "write without selecting", lambda s: held(s) == text, slip="field")
                    yield from self.press("ctrl+a", "select what stands in the field")
            elif attempt or self.rng.random() < 0.5:
                yield from enter(select=True)
            else:
                yield from self.click([left, top, right, bottom], "select what stands in the field", count=3, near=0.15, whole=box)
                if elsewhere():
                    yield from self.click([left, top, left + (right - left) * 0.4, bottom], "click into the field again", near=0.1, whole=box)
                    yield from self.press("ctrl+a", "select what stands in the field")
            if (yield from self.write(text, "write the new value", lambda s: held(s) == text)):
                return
        raise Stuck(f"the field has {held(self.now)!r} instead of {text!r}")

    def offers(self, name: str) -> bool:
        """Whether the fields and colors for letters are on the screen. In Impress they come with the cursor in a text, or with the side bar."""
        return name not in ("Color", "FontHeight", "CharFontName") or bool(self.now["side"]) or any(t["bar"] in ("Formatting", "Text Formatting") for t in self.now["tools"])

    def in_field(self, command: str, text: str) -> Moves:
        """Writes a value into a field of a tool bar or of the side bar."""
        before = self.now["undo"]
        fields = [i for i in self.now["side"] if i["role"] == "text"]
        # The name of the font stands before its size. A field for styles can stand before both.
        size = next((i for i, f in enumerate(fields) if f["text"].endswith(" pt")), None)
        field = fields[size if command == "FontHeight" else size - 1] if size else self.tool(command)
        if not field:
            raise Stuck(f"{command} is on no tool bar")
        yield from self.over(field["box"], text)
        yield from self.press("enter", "take it", lambda s: s["undo"] != before)

    def color(self, command: str, value: int) -> Moves:
        """Picks a color, or none: at the arrow beside a button, or in the window that sets everything about cells or letters."""
        letters = command in ("Color", "FontColor")
        name = NAMES.get(value) or ("Automatic" if letters else "No Fill")
        before = self.now["undo"]
        if self.listed_color(name)(self.now):
            yield from self.from_list(None, name, "", lambda s: s["undo"] != before)
            return
        if self.still or (letters or self.now["app"] == "scalc") and self.rng.random() >= self.habit and self.rng.random() * sum(self.ways.values()) < sum(self.ways[kind] for kind in ("menu", "popup", "keys")):
            yield from self.color_in_window("Font Effects" if letters else "Background", name)
            return
        # In the side bar the arrow is a button of its own, on a tool bar it is the right end of the button.
        beside = self.beside(f".uno:{command}")
        tool = self.tool(command)
        beside = beside if beside and beside["box"][2] + 16 < self.now["edge"] and (not tool or self.shun != "side" and (self.shun == "tool" or self.rng.random() < 0.7)) else None
        if not (beside or tool):
            raise Stuck(f"{command} is on no tool bar")
        self.used = Route("side" if beside else "tool", (command,))
        _, top, right, bottom = (beside or tool)["box"]
        arrow = [right + 4, top, right + 14, bottom] if beside else [right - 10, top, right - 4, bottom]
        yield from self.from_list(arrow, name, "open the colors in the side bar" if beside else "open the colors", lambda s: s["undo"] != before)

    def color_in_window(self, page: str, name: str) -> Moves:
        window = yield from self.dialog("FormatCellDialog" if self.now["app"] == "scalc" else "FontDialog")
        tab = lambda s: item(dialogs(s)[-1], page, roles=("page tab",))
        if not tab(self.now).get("selected"):
            yield from self.click(tab(self.now)["box"], f"open the part {page}", lambda s: tab(s) and tab(s).get("selected"))
        window = dialogs(self.now)[-1]
        if page == "Background" and name in PALETTE:
            yield from self.pick(name)
            return
        if page == "Background":
            yield from self.click(item(window, "None", roles=("toggle button", "push button"))["box"], "choose no color", lambda s: item(dialogs(s)[-1], "None", roles=("toggle button", "push button")).get("checked"))
        else:
            yield from self.from_list(next(i for i in window["items"] if i["role"] == "toggle button" and i["under"] == "Font Color")["box"], name, "open the colors in the window")
        yield from self.confirm()

    def listed_color(self, name: str) -> Callable[[Row], Row | None]:
        return lambda s: next((i for i in colors_in(s) if i["name"] == name and i["role"] != "label"), None)

    def from_list(self, arrow: Box | None, name: str, what: str, until: Until | None = None) -> Moves:
        """Opens a list of colors, or takes the one that is open, and picks one."""
        there = self.listed_color(name)
        if arrow:
            yield from self.click(arrow, what, there)
        if not (entry := there(self.now)):
            raise Stuck("the colors do not open")
        if entry["role"] == "list item":
            yield from self.read_names(entry, colors_in(self.now))
        yield from self.click(entry["box"], f"pick {name}", until or (lambda s: not there(s)))

    def read_names(self, entry: Row, listed: list[Row]) -> Moves:
        """Rests on the square of a color until the screen shows its name, as nobody can tell so small a square from the ones beside it.

        Before that it rests on up to four others, so that nothing but the name says when to click. Which ones depends on the words alone, so that all else stays the same if a session is
        made again. A task can say in `others` how many come before each of its colors.
        """
        rng = random.Random(f"{self.request} {entry['name']}")
        spot = lambda i: grid(*(rng.uniform(a + (b - a) / 3, b - (b - a) / 3) for a, b in ((i["box"][0], i["box"][2]), (i["box"][1], i["box"][3]))))
        count = self.others.pop(0) if self.others else rng.randrange(5)
        for wrong in on_the_way(rng, entry, [i for i in listed if i["role"] == "list item"], count):
            yield from self.do(Hover(spot(wrong)), f"rest on {wrong['name']}, on the way to {entry['name']}", slip="color", box=wrong["box"], named=True)
        yield from self.do(Hover(spot(entry)), f"rest on {entry['name']}", box=entry["box"], named=True)

    def fill(self, name: str) -> Moves:
        """A box without a filling stays empty when a color is picked on the tool bar, so this takes the dialog."""
        yield from self.dialog("FormatArea")
        yield from self.pick(name)

    def pick(self, name: str) -> Moves:
        """Chooses a plain color in a dialog that fills something."""
        window = dialogs(self.now)[-1]
        there = lambda s: item(dialogs(s)[-1], name, roles=("list item",))
        if not there(self.now):
            yield from self.click(item(window, "Color", roles=("toggle button", "push button"))["box"], "choose a plain color", there)
        if not (entry := there(self.now)):
            raise Stuck(f"no colors: {[(i['role'], i['name']) for i in dialogs(self.now)[-1]['items']][:40]}")
        yield from self.read_names(entry, dialogs(self.now)[-1]["items"])
        yield from self.click(entry["box"], f"pick {name}")
        yield from self.confirm()

    def fill_in(self, window: Row, values: dict[str, str]) -> Moves:
        """Writes into the fields of a dialog with these names, and looks at the end whether all of it stands there."""
        roles = ("text", "spin button", "combo box")
        fields = {name: item(window, name, roles=roles) for name in values}
        if not all(fields.values()):
            raise Stuck(f"no field {[n for n, f in fields.items() if not f]}: {[(i['role'], i['name']) for i in window['items']]}")
        for name, text in values.items():
            yield from self.over(fields[name]["box"], text)
        for name, text in values.items():
            now = item(dialogs(self.now)[-1], name, roles=roles)["text"]
            if now != text and name != [*values][-1] and re.sub(r"[^\d]", "", now) != re.sub(r"[^\d]", "", text) and re.fullmatch(r"\d+", text):
                yield from self.over(fields[name]["box"], text)

    def confirm(self, *names: str) -> Moves:
        some = dialogs(self.now)
        button = item(some[-1], *(names or ("OK",)), roles=("push button",)) if some else None
        if not button:
            raise Stuck(f"no button {names}")
        if self.fails == "dialog" and len(some) == 1:
            yield from self.leave(some[-1])
        yield from self.click(button["box"], f"press {button['name']}", lambda s: len(dialogs(s)) < len(some))

    def leave(self, window: Row) -> Moves:
        """Closes a dialog as if that were enough, sees that nothing has come of it, and has to begin again."""
        self.fails = ""
        button = item(window, "Cancel", "Close", "No", roles=("push button",))
        gone = lambda s: not dialogs(s)
        _, top, right, _ = window["box"]
        way = self.rng.random()
        if button and way < 0.5:
            yield from self.click(button["box"], "close the dialog without confirming it", gone, slip="failed")
        elif way < 0.8 or item(window, "Preview", "Version:"):
            # The dialog for files has its buttons where others have the cross.
            yield from self.do(Press("escape"), "close the dialog without confirming it", gone, "failed")
        else:
            yield from self.click([right - 28, top + 8, right - 8, top + 28], "close the dialog without confirming it", gone, slip="failed")
        if dialogs(self.now):
            raise Stuck("the dialog does not close")
        raise Unfinished

    def content(self, text: str, what: str) -> Moves:
        """Writes some words. If that is what fails, the end of them is missing first."""
        if self.fails != "value":
            yield from self.write(text, what)
            return
        self.fails, count = "", self.now["undo"][-1]
        less = shortened(text, self.rng)
        if less == text:
            raise Stuck("there is no end that could be missing")
        yield from self.write(less, what, slip="failed")
        if self.then == "undo":
            yield from self.take_back(count)
            yield from self.write(text, what)
        else:
            yield from self.write(text[len(less) :], "write the rest")

    def dialog(self, command: str) -> Moves:
        still, self.still = self.still, False
        if not still:
            yield from self.command(command, lambda s: dialogs(s))
        if not dialogs(self.now):
            raise Stuck(f"no dialog for {command}")
        return dialogs(self.now)[-1]

    def length(self, hundredths: int) -> str:
        # LibreOffice shows inches with two digits, and an earlier length is written as it was shown.
        inches = round(hundredths / 2540, 2)
        inches = inches if abs(inches * 2540 - hundredths) <= 1 else hundredths / 2540
        return f"{hundredths / 1000:g} cm" if hundredths % 2540 and not hundredths % 100 else f"{inches:.4g}\""

    def wrongly(self, moves: Moves, slip: str) -> Moves:
        """Makes moves that nobody should learn, on the shortest ways and with nothing else going wrong."""
        planned, ways, self.planned, self.ways = self.planned, self.ways, [], self.ways | {"menu": 0.01}
        look = None
        while True:
            try:
                move = moves.send(look)
            except StopIteration:
                break
            look = yield replace(move, slip=slip)
        self.planned, self.ways = planned, ways

    def fail(self, step: Row, how: str, then: str) -> Moves:
        """Does the last thing that was asked for so that something changes, but not what was wanted. Sees that, and puts it right: at once, after undoing it, or in another way."""
        yield from self.clear()
        count, self.used, self.then = self.now["undo"][-1], None, then
        name, todo = step.get("command") or step["name"], step
        if how in ("dialog", "empty") or name in TEXTS or how == "range" and name == "formula":
            self.fails = how
            with contextlib.suppress(Unfinished):
                yield from self.step(step)
                if self.fails:
                    raise Stuck(f"{name} cannot fail like this: {how}")
                return
        else:
            wrong, rest = self.partial(step) if how == "range" else (self.another(step), None)
            if not wrong:
                raise Stuck(f"{name} cannot fail like this: {how}")
            if how == "value" and wrong["at"] == step["at"] and name not in ("optimal width", "picture", "formula"):
                yield from self.reach(step["at"], name)
            yield from self.wrongly(self.step(wrong), "failed")
            if step["at"] and not moves_others({"name": ""} | step) and not self.in_view(step["at"]):
                raise Stuck("nobody can see that it has failed")
            if then == "undo" or not rest and (how == "range" or wrong["at"] != step["at"] or name not in AGAIN and not any(name in group for group in EITHER)):
                yield from self.take_back(count)
            elif rest:
                todo = step | {"at": rest}
        self.shun = self.used.kind if self.used and then == "another way" else ""
        yield from self.step(todo | {"again": then == "another way"})

    def partial(self, step: Row) -> tuple[Row | None, Row | None]:
        """The same step for a part of what it is for, and that part which is missing then if it can be done alone, or for a little more."""
        name, at = step.get("command") or step["name"], step["at"]
        less = self.lacking(at) if "also" not in at else None
        if less and (IN_PARTS.match(name) or name in ("MergeCells", "DeleteRows", "DefinePrintArea", "FillDown")) and self.rng.random() < 0.85:
            rest = less[1] if IN_PARTS.match(name) else None
            return step | {"at": less[0]}, rest
        more = self.exceeding(at)
        return more and step | {"at": more}, None

    def filled(self, column: int, first: int, last: int) -> int:
        """How many of these cells have something in them."""
        return self.eyes.place(run=[column, first, last]).get("filled", 0)

    def exceeding(self, at: Row) -> Row | None:
        """A place with one more row, column, line or paragraph than was asked for."""
        if at.keys() == {"sheet", "columns"}:
            first, last = (split(name)[0] for name in at["columns"])
            return at | {"columns": [letter(first), letter(last + 1)]} if self.filled(last + 1, 0, self.eyes.place()["used"][1]) else None
        if "sheet" in at and at.get("cells") != EVERYTHING and {"cells", "rows"} & {*at}:
            a, b, c, d = corners(at)
            if not any(self.filled(column, d + 1, d + 1) for column in (range(a, c + 1) if a >= 0 else range(3))):
                return None
            return {"sheet": at["sheet"]} | ({"rows": [b + 1, d + 2]} if a < 0 else {"cells": f"{letter(a)}{b + 1}:{letter(c)}{d + 2}"})
        if at.keys() == {"paragraphs", "words"}:
            text = self.eyes.place(block=at["paragraphs"][0])["text"]
            after = text[text.index(at["words"]) + len(at["words"]) :] if at["words"] in text else ""
            more = re.match(r"\s*[A-Za-z0-9'-]+|.{1,3}", after)
            return at | {"words": at["words"] + more[0]} if more else None
        if at.keys() == {"paragraphs"} and at["paragraphs"] != "all":
            n, m = at["paragraphs"]
            place = self.eyes.place()
            return {"paragraphs": [n, m + 1]} if m + 1 < place["count"] and m + 1 not in place["tables"] and self.eyes.place(block=m + 1)["text"] else None
        return None

    def another(self, step: Row) -> Row | None:
        """The same step with another value, or with the command beside the right one."""
        name, args = step.get("command") or step["name"], step["args"]
        known = self.routes[self.now["app"]]
        others = [c for group in (*EITHER, *BESIDE) if name in group for c in group if c != name and known.get(f".uno:{c}") and not {c, f".uno:{c}"} & self.out]
        if others:
            return step | ({"command": self.rng.choice(others)} if step.get("command") else {"name": self.rng.choice(others)})
        first = next(iter(args), None)
        if name in ("Color", "BackgroundColor"):
            return step | {"args": {first: self.rng.choice([c for c in COLORS if c != args[first]])}}
        if name == "fill":
            return step | {"args": {"color": self.rng.choice([c for c in COLORS if c != args["color"]])}}
        if name == "FontHeight":
            return step | {"args": {first: max(6, args[first] + self.rng.choice((-4, -2, 2, 4, 6)))}}
        if name == "CharFontName":
            return step | {"args": {first: self.rng.choice([f for f in FONTS if f != args[first]])}}
        if name in ("RowHeight", "ColumnWidth", "row height"):
            return step | {"args": {first: round(args[first] * self.rng.choice((0.5, 0.6, 1.5, 1.8)))}}
        if name == "StyleApply":
            return step | {"args": args | {"Style": self.rng.choice([s for s in STYLES if s != args["Style"]])}} if args["Style"] in STYLES else None
        if name == "value":
            other = self.mistaken(step["at"]) if self.rng.random() < 0.6 else None
            return step | ({"at": other} if other else {"args": {"value": mistyped(args["value"], self.rng)}})
        if name == "formula":
            return step | {"args": {"formula": misspelled(args["formula"], self.rng)}}
        if name == "move sheet":
            return step | {"args": args | {"to": "last" if args["to"] == "first" else "first"}}
        if name in ("add sheet", "rename sheet"):
            return step | {"args": args | {"to": shortened(args["to"], self.rng)}}
        if name == "columns":
            return step | {"args": args | {"count": args["count"] + 1}}
        if name in ("optimal width", "picture", "table style", "sort"):
            return step | {"beside": True}
        return None

    def undone(self, step: Row) -> Moves:
        """Changes something else than what was asked for, sees that, and takes it back."""
        yield from self.clear()
        yield from self.show(step["at"])
        # A table is sorted in the same way from every cell of one column.
        if not (other := self.mistaken(step["at"], across=self.command_of(step).startswith(".uno:Sort"))):
            return
        count = self.now["undo"][-1]
        yield from self.wrongly(self.step(step | {"at": other}), "undone")
        yield from self.take_back(count)

    def partly(self, step: Row) -> Moves:
        """Does it to nearly all of what was asked for, and sees what is missing. Gives back what is still to be done."""
        less, rest = self.lacking(step["at"])
        yield from self.clear()
        count = self.now["undo"][-1]
        yield from self.wrongly(self.step(step | {"at": less}), "short")
        if rest and self.rng.random() < 0.6:
            return step | {"at": rest}
        yield from self.take_back(count)
        return step

    def lacking(self, at: Row) -> tuple[Row, Row | None] | None:
        """A place without its last row, line or word, and that part if it can be done alone."""
        if "sheet" in at and {"cells", "rows"} & {*at} and at.get("cells") != EVERYTHING and corners(at)[3] > corners(at)[1]:
            a, b, c, d = corners(at)
            rows = lambda first, last: {"sheet": at["sheet"]} | ({"rows": [first + 1, last + 1]} if a < 0 else {"cells": f"{letter(a)}{first + 1}" + (f":{letter(c)}{last + 1}" if (a, first) != (c, last) else "")})
            return rows(b, d - 1), rows(d, d)
        if at.keys() == {"paragraphs"} and at["paragraphs"] != "all" and at["paragraphs"][0] < at["paragraphs"][1]:
            n, m = at["paragraphs"]
            return {"paragraphs": [n, m - 1]}, {"paragraphs": [m, m]}
        if at.keys() == {"paragraphs", "words"}:
            words = at["words"]
            less = words.rpartition(" ")[0] if " " in words else words[:-1] if len(words) > 3 and ord(words[-1]) > 0x2E80 else ""
            return (at | {"words": less}, None) if less else None
        return None

    def take_back(self, count: int) -> Moves:
        """Undoes everything that came after so many changes."""
        for attempt in range(4):
            if (left := self.now["undo"][-1]) <= count:
                return
            less = lambda s, left=left: s["undo"][-1] < left
            button = self.tool("Undo")
            left_end = button and [*button["box"][:2], button["box"][0] + 26, button["box"][3]]
            # LibreOffice takes a moment until the button is no longer gray.
            if button and button.get("on") and not attempt and self.rng.random() < 0.5 and not self.repeats(Click(grid(*middle(left_end)))):
                yield from self.click(left_end, "take it back", less)
            else:
                yield from self.press("ctrl+z", "take it back", less)
        raise Stuck("it cannot be taken back")

    def show(self, at: Row) -> Moves:
        """Goes to a place without selecting anything there."""
        if self.in_view(at):
            return
        if self.now["app"] == "scalc":
            if self.now["chosen"]["sheet"] != at["sheet"]:
                yield from self.reach_cells({"sheet": at["sheet"]}, "")
            if {"cells", "columns", "rows"} & {*at}:
                yield from self.bring(corners(at))
        elif "paragraphs" in at:
            yield from self.turn_to(*at["paragraphs"])
        elif "slide" in at:
            yield from self.reach_slide({"slide": at["slide"]}, "")

    def mistaken(self, at: Row, across: bool = False) -> Row | None:
        """What stands beside something and could be taken for it. The words can leave open whether a column is meant with its heading, but not which column. `across` asks for another column."""
        if "sheet" in at and {"cells", "columns", "rows"} & {*at} and at.get("cells") != EVERYTHING:
            a, b, c, d = corners(at)
            by = self.rng.choice((-1, 1))
            if beside := [n for n in (-1, 1) if a + n >= 0 and self.filled(a - 1 if n < 0 else c + 1, b, d) > (d - b) / 2] if a >= 0 and (d > b or across) else []:
                by = self.rng.choice(beside)
                a, c = a + by, c + by
            elif across:
                return None
            elif b < 0:
                a, c = (a + by, c + by) if a + by >= 0 else (a + 1, c + 1)
            else:
                b, d = (b + by, d + by) if b + by >= 1 else (b + 1, d + 1)
            return {"sheet": at["sheet"]} | ({"columns": [letter(a), letter(c)]} if b < 0 else {"rows": [b + 1, d + 1]} if a < 0 else {"cells": f"{letter(a)}{b + 1}" + (f":{letter(c)}{d + 1}" if (a, b) != (c, d) else "")})
        if at.keys() == {"paragraphs"} and at["paragraphs"] != "all":
            n, m = at["paragraphs"]
            some = [k for k in (n - 1, m + 1) if 0 <= k < self.eyes.place()["count"] and self.eyes.place(block=k)["text"]]
            return {"paragraphs": [self.rng.choice(some)] * 2} if some else None
        if at.keys() == {"slide"}:
            return {"slide": self.rng.choice([k for k in (at["slide"] - 1, at["slide"] + 1) if 0 <= k < self.eyes.place()["count"]])}
        return None

    def command_of(self, step: Row) -> str:
        """What LibreOffice calls the command of a step. Each style has one of its own."""
        name = step.get("command") or step["name"]
        style = {step["args"]["Style"].casefold(), f"{step['args']['Style']} list style".casefold()} if name == "StyleApply" else set()
        return next((c for c, some in self.routes[self.now["app"]].items() if any(r.kind == "menu" and r.path[-1].casefold() in style for r in some)), f".uno:{SAME.get(name, name)}")

    def step(self, step: Row) -> Moves:
        name, args, at = step.get("command") or step["name"], step["args"], step["at"]
        wanted = self.command_of(step)
        many = name == "formula" and ":" in at.get("cells", "")
        below = name == "picture" and "paragraphs" in at
        if below:
            # Writer draws a picture above the paragraph that it belongs to, so it gets a line of its own.
            after = at["paragraphs"][1] + 1
            at = {"paragraphs": [after - 1, after - 1], "cursor": "end"}
        elif name in ("FreezePanesRow", "FreezePanesColumn"):
            at = {"sheet": at["sheet"]}
        elif name == "FreezePanes" and corners(at)[0] == 0 < corners(at)[1]:
            # The upper edge of a whole row shows which rows will stay in place, a single cell does not.
            at = {"sheet": at["sheet"], "rows": [corners(at)[1] + 1] * 2}
        if self.trying and self.trying["how"] in ("early", "dock", "tab"):
            dead, self.trying = self.trying, None
            yield from self.clear()
            yield from self.too_early(wanted, dead["times"]) if dead["how"] == "early" else self.once_more(dead["how"], dead["times"])
        given, self.given = self.given, False
        if name == "formula":
            yield from self.look_over(step, at, given)
        elif name == "value" and (after := self.coming) and after.get("name") == "formula" and corners(after["at"])[0] == corners(at)[0] and corners(after["at"])[1] - corners(at)[1] in (1, 2):
            # The heading of a new column. Once it stands there, the formula can be written right away.
            yield from self.look_over(after, at, given)
        if (step.get("command") and name not in VIEWS and name not in WRITTEN_IN or name == "value") and not given and self.slips("undone"):
            yield from self.undone(step)
        if IN_PARTS.match(name) and "also" not in at and not given and self.lacking(at) and self.slips("short"):
            step = yield from self.partly(step)
            at = step["at"]
        stays, self.stays = self.stays == self.now["chosen"], None
        if not self.in_open_menu(wanted) and not stays:
            yield from self.clear()
            # A new tab at the end does not depend on the one at the front.
            if name != "add sheet":
                yield from self.reach(at | {"cells": at["cells"].partition(":")[0]} if many else at, name)
            if "also" in at:
                yield from self.also(at["also"])
        if self.trying and self.trying["how"] == "again":
            dead, self.trying = self.trying, None
            yield from self.once_more("again", dead["times"])
        if below and not stays:
            yield from self.do(Press("enter"), "start a new line", lambda s: s["chosen"]["from"] == [after, 0], caret=lambda: self.eyes.place()["shown"].get(str(after)))
        if self.fails == "dialog":
            self.stays = self.now["chosen"]
        if name in ("FontHeight", "CharFontName"):
            value = next(iter(args.values()))
            yield from self.in_field(name, f"{value:g}" if isinstance(value, float | int) else value)
        elif name in PICKED:
            yield from self.color(name, next(iter(args.values())))
        elif name == "fill":
            yield from self.fill(NAMES[args["color"]])
        elif name in ("RowHeight", "ColumnWidth"):
            window = yield from self.dialog(name)
            yield from self.fill_in(window, {"Height" if name == "RowHeight" else "Width": self.length(args[name])})
            yield from self.confirm()
        elif name == "InsertTable":
            window = yield from self.dialog(name)
            yield from self.fill_in(window, {field: str(args[field]) for field in ("Columns", "Rows")})
            yield from self.confirm("Insert", "OK")
        elif name == "AssignLayout":
            yield from self.command(f".uno:AssignLayout?WhatLayout:long={args['WhatLayout']}")
        elif name == "comment":
            yield from self.command("InsertAnnotation", lambda s: not s["menus"])
            if self.fails == "empty":
                self.fails = ""
                yield from self.do(Press("escape"), "leave the comment without having written anything", slip="failed")
                yield from self.reach_comment(at | {"comment": 0})
            yield from self.content(args["words"], "write the comment")
            yield from self.press("escape", "leave the comment")
        elif name == "delete sheet":
            yield from self.dialog("Remove")
            yield from self.confirm("Yes", "OK")
        elif name in ("rename sheet", "add sheet"):
            window = yield from self.dialog("RenameTable" if name == "rename sheet" else "Add")
            if self.fails == "empty":
                self.fails, old = "", self.now["chosen"]["sheet"]
                yield from self.click(item(window, "OK", roles=("push button",))["box"], "take the name that stands there", lambda s: not dialogs(s), slip="failed")
                if self.now["chosen"]["sheet"] == old:
                    raise Stuck("there is no new sheet")
                window = yield from self.dialog("RenameTable")
            yield from self.fill_in(window, {"Name": args["to"]})
            yield from self.confirm()
        elif name == "chart":
            yield from self.chart(**args)
        elif name == "pivot":
            yield from self.pivot(**args)
        elif name == "picture":
            yield from self.picture(args["path"], step.get("beside", False))
        elif name == "move sheet":
            window = yield from self.dialog("Move")
            entries = [i for i in window["items"] if i["role"] == "table cell"]
            yield from self.click((entries[0] if args["to"] == "first" else entries[-1])["box"], "choose the new place", near=0.15)
            yield from self.confirm()
        elif name in ("InsertCell", "DeleteCell"):
            window = yield from self.dialog(name)
            way = item(window, "Shift cells down" if name == "InsertCell" else "Shift cells up", roles=("radio button",))
            if not way.get("checked"):
                yield from self.click([way["box"][0], way["box"][1], way["box"][0] + 24, way["box"][3]], f"choose {way['name']}", lambda s: item(dialogs(s)[-1], way["name"]).get("checked"))
            yield from self.confirm()
        elif name == "protect sheet":
            yield from self.dialog("Protect")
            yield from self.confirm()
        elif name == "optimal width":
            edge = self.target[2]
            before = self.now["undo"]
            if step.get("beside"):
                to = edge + self.rng.choice((-1, 1)) * self.rng.randint(18, 45)
                to = max(to, self.target[0] + 20)
                yield from self.drag([edge - 1, self.target[1], edge + 1, self.target[3]], [to - 1, self.target[1], to + 1, self.target[3]], "drag the edge of the column", lambda s: s["undo"] != before)
                yield from self.clear()
                return
            yield from self.click([edge - 1, self.target[1], edge + 1, self.target[3]], "click twice on the edge of the column", lambda s: s["undo"] != before, near=0.1, count=2)
        elif name == "sort":
            yield from self.sort(args["columns"], step.get("beside", False))
        elif name in ("footnote", "endnote"):
            before = self.now["undo"]
            yield from self.command("InsertFootnote" if name == "footnote" else "InsertEndnote", lambda s: not s["menus"] and s["undo"] != before)
            yield from self.content(args["words"], "write the note")
        elif name in ("header", "footer", "page number"):
            yield from self.edge_of_page("InsertPageHeader" if name == "header" else "InsertPageFooter")
            if name == "page number":
                yield from self.command("InsertPageNumberField")
            else:
                yield from self.content(args["words"], f"write into the {name}")
        elif name == "bookmark":
            window = yield from self.dialog("InsertBookmark")
            yield from self.fill_in(window, {"Name": args["to"]})
            yield from self.confirm("Insert")
        elif name == "table style":
            window = yield from self.dialog("AutoFormat")
            yield from self.choose(window, args["to"], step.get("beside", False))
            yield from self.confirm()
        elif name == "row height":
            window = yield from self.dialog("SetRowHeight")
            field = next(i for i in window["items"] if i["role"] == "spin button")
            yield from self.over(field["box"], self.length(args["height"]))
            yield from self.confirm()
        elif name == "table":
            window = yield from self.dialog("InsertTable")
            yield from self.fill_in(window, {f"Number of {field}:": str(args[field]) for field in ("columns", "rows")})
            yield from self.confirm()
        elif name in ("slide footer", "slide numbers"):
            window = yield from self.dialog("HeaderAndFooter")
            if not item(window, "Footer" if name == "slide footer" else "Slide number", roles=("check box",)).get("checked"):
                yield from self.tick(window, "Footer" if name == "slide footer" else "Slide number")
            if self.fails == "empty":
                self.fails = ""
                yield from self.click(item(window, "Apply to All", roles=("push button",))["box"], "confirm it without having written anything", lambda s: not dialogs(s), slip="failed")
                raise Unfinished
            if item(window, "Do not show on the first slide").get("checked"):
                yield from self.tick(window, "Do not show on the first slide", False)
            if name == "slide footer":
                yield from self.fill_in(window, {"Footer text:": args["words"]})
            yield from self.confirm("Apply to All")
        elif name == "columns":
            window = yield from self.dialog("FormatColumns")
            yield from self.fill_in(window, {"Columns": str(args["count"])})
            yield from self.confirm()
        elif name == "background":
            window = yield from self.dialog("SlideSetup")
            yield from self.click(item(window, "Background", roles=("page tab",))["box"], "open the part Background", lambda s: item(dialogs(s)[-1], "Color", roles=("toggle button", "push button")))
            yield from self.pick(NAMES[args["color"]])
        elif name == "replace":
            window = yield from self.dialog("SearchDialog")
            only = item(window, "Current selection only")
            if only and only.get("checked"):
                yield from self.click([only["box"][0], only["box"][1], only["box"][0] + 24, only["box"][3]], "search everywhere", lambda s: not item(dialogs(s)[-1], "Current selection only").get("checked"))
            yield from self.fill_in(window, {"Find": args["find"], "Replace": args["replace"]})
            if self.fails == "dialog":
                yield from self.leave(window)
            before = self.now["undo"]
            yield from self.click(item(window, "Replace All")["box"], "replace all", lambda s: s["undo"] != before)
        elif name == "page":
            window = yield from self.dialog("PageDialog")
            yield from self.page(window, args)
        elif name == "words":
            yield from self.content(args["words"], "write into the cell")
        elif name in ("value", "formula", "typed"):
            value = args["words" if name == "typed" else name]
            if step.get("again"):
                yield from self.press("f2", "change what stands in the cell")
                yield from self.press("ctrl+a", "select what stands in the cell")
            typed = f"{value:.10g}" if isinstance(value, float) else str(value)
            taken = self.eyes.ask("taken", cell=corners(at)[:2], text=typed) if name == "value" else {"as it is": True}
            yield from self.write("'" * (isinstance(value, str) and not taken.get("as it is") and bool(REWRITTEN.fullmatch(value))) + typed, "write into the cell")
            if taken.get("more") and self.added(at):
                yield from self.press("delete", "take away what LibreOffice has added")
            yield from self.press("enter", "take it")
            if many:
                yield from self.fill_down(at)
        else:
            # What is written in a slide cannot be taken back in the same way as the rest.
            silent = name in VIEWS or name.startswith("ChangeCase") and self.now["app"] == "simpress"
            title = self.now["title"]
            yield from self.command(wanted, (lambda s: not s["menus"]) if silent else None)
            if name == "DataFilterAutoFilter" and (some := dialogs(self.now)) and item(some[-1], "Yes", roles=("push button",)):
                # It asks whether the first row holds the headings.
                if not self.eyes.ask("headed", title=title, headings=self.holds.get(str(step["at"]), ""))["headed"]:
                    raise Stuck("the first row does not hold the headings")
                yield from self.confirm("Yes")
        yield from self.clear()

    def added(self, at: Row) -> bool:
        """Whether the screen shows more in the cell than was typed: the rest of an entry above or below it, selected."""
        box = self.cell(*corners(at)[:2])
        return not box or self.eyes.marked([box[0], box[1], box[2] + BESIDE_CELL, box[3]], WRITING)

    def look_over(self, step: Row, at: Row, given: bool) -> Moves:
        """Looks at the last row and at the first one of the cells that a formula is about. Before that nobody can know where they begin and end.
        One that is copied into all rows needs the last one too, to know how far.

        A key goes to the end of the table, even if that can be seen already: only then the number of the last row stands beside the formula. `given` says
        that the place `at`, where somebody writes next, has been selected from the start. Then it only turns the wheel, unless the last row is many
        screens away.
        """
        parts = [corners({"cells": f"{a}{b}:{c or a}{d or b}"}) for a, b, c, d in CELLS.findall(re.sub('"[^"]*"', "", step["args"]["formula"]))]
        if not parts:
            return
        sheet, first = at["sheet"], {}
        for a, b, _, _ in parts:
            first[a] = min(b, first.get(a, b))
        column, begin, _, low = max(parts, key=lambda part: part[3])
        if (into := corners(step["at"]))[1] < into[3]:
            low = max(low, into[3])
        new = {a: b for a, b in first.items() if (sheet, a) not in self.columns}
        ends = begin < low and (sheet, low) not in self.ends
        if not new and not ends:
            return
        self.columns |= {(sheet, a) for a in new}
        yield from self.clear()
        if self.now["chosen"]["sheet"] != sheet:
            yield from self.reach_cells({"sheet": sheet}, "")
        place = self.eyes.place()
        unseen = {a: b for a, b in new.items() if not all(self.shown(place, a, row) for row in (max(b - 1, 0), b))}
        free = not given or self.far({"cells": f"{letter(column)}{low + 1}"})
        if ends:
            self.ends.add((sheet, low))
            if not (free and (yield from self.go_to_end(sheet, column, begin, low))) and not all(self.shown(place, column, row) for row in (low, low + 1)):
                yield from self.bring((column, low, column, low + 1), free)
        for a, b in unseen.items():
            yield from self.bring((a, max(b - 1, 0), a, b), free)
        for a in new:
            self.headings.pop((sheet, a), None)
        if not free:
            yield from self.bring(corners(at))

    def go_to_end(self, sheet: str, column: int, begin: int, low: int) -> Moves:
        """Goes to the last row of a table with keys: to the last cell of the sheet, and up from there if a row with a total or some notes follow. Says whether it did.

        It has to show on the screen that the table ends there: the next cell of the column is empty, or its row is called a total.
        """
        place = self.eyes.place(run=[column, begin, low], find=TOTALS)
        right, last = place["used"]
        total = any(row == low + 1 for some in place["found"].values() for _, row in some)
        if not low <= last <= low + MOST_KEYS or place["beyond"] != 0 and not total:
            return False
        stands = lambda row: lambda s: s["chosen"]["sheet"] == sheet and any(corners({"cells": cells})[1] <= row <= corners({"cells": cells})[3] for cells in s["chosen"]["cells"])
        yield from self.press("ctrl+end", "go to the last row", lambda s: covers(s["chosen"], {"sheet": sheet, "cells": f"{letter(right)}{last + 1}"}))
        if not self.shown(self.eyes.place(), 0, last):
            yield from self.press("home", "go to the beginning of the row, where its name is", lambda s: s["chosen"]["seen"][0] == 0)
        for row in range(last - 1, low - 1, -1):
            yield from self.press("up", "go up to the last row of the table", stands(row))
        if not stands(low)(self.now):
            raise Stuck("the keys do not go to the last row of the table")
        return True

    def fill_down(self, at: Row) -> Moves:
        """Copies the uppermost cell into the others: at the small square in its corner, or with the command for it."""
        a, b, _, d = corners(at)
        first = {"sheet": at["sheet"], "cells": f"{letter(a)}{b + 1}"}
        done = lambda s: covers(s["chosen"], at)
        yield from self.bring((a, b, a, b))
        ends_there = a > 0 and self.eyes.place(run=[a - 1, b, d]).get("run")
        whole = self.shown(self.eyes.place(), a, d)
        way = self.rng.choices(("twice", "drag", "command"), (0.45 if ends_there else 0, 0.35 if whole else 0, 0.2))[0]

        def corner(row: int) -> Box:
            if not (box := self.eyes.square(self.cell(a, row))):
                raise Stuck("the small square cannot be seen")
            return box

        def draw(begin: int, end: int, what: str, until: Until | None = None, slip: str = "") -> Moves:
            """The last row only counts once the pointer is in its lower half."""
            (left, _, right, _), low = corner(begin), self.cell(a, end)[3]
            return (yield from self.drag(corner(begin), [left, low - 5, right, low], what, until, slip))

        if self.fails == "range":
            yield from self.fill_unevenly(at, draw)
            return
        if way == "command":
            yield from self.reach(at, "FillDown")
            yield from self.command("FillDown")
            return
        yield from self.reach(first, "value")
        if way == "twice" and (yield from self.click(corner(b), "click twice on the small square", done, near=0.1, count=2)):
            return
        if way == "drag" and d > b + 1 and self.slips("short"):
            yield from draw(b, d - 1, "drag the small square too short", slip="short")
            yield from draw(d - 1, d, "drag the small square on", done)
            return
        if not whole or not (yield from draw(b, d, "drag the small square down", done)):
            yield from self.reach(at, "FillDown")
            yield from self.command("FillDown")

    def fill_unevenly(self, at: Row, draw: Callable[..., Moves]) -> Moves:
        """Fills down one row too few or too many first. The formula itself is right and stays."""
        self.fails, count = "", self.now["undo"][-1]
        a, b, _, d = corners(at)
        cells = lambda last: {"sheet": at["sheet"], "cells": f"{letter(a)}{b + 1}" + (f":{letter(a)}{last + 1}" if last > b else "")}
        done = lambda s: covers(s["chosen"], at)
        end = d - 1 if self.then == "at once" or self.rng.random() < 0.7 else d + 1
        by_hand = self.rng.random() < 0.6
        if by_hand:
            yield from self.reach(cells(b), "value")
            yield from draw(b, end, "drag the small square too short" if end < d else "drag the small square too far", slip="failed")
        else:
            yield from self.wrongly(self.reach(cells(end), "FillDown"), "failed")
            yield from self.wrongly(self.command("FillDown"), "failed")
        if self.now["undo"][-1] == count or not self.shown(self.eyes.place(), a, d):
            raise Stuck("nobody can see that it has failed")
        if self.then == "at once" and by_hand:
            yield from draw(end, d, "drag the small square on", done)
            return
        if self.then == "undo" or end > d:
            yield from self.take_back(count)
        if by_hand == (self.then == "another way"):
            yield from self.reach(at, "FillDown")
            yield from self.command("FillDown")
        else:
            yield from self.reach(cells(b), "value")
            yield from draw(b, d, "drag the small square down", done)

    def chart(self, kind: str, title: str = "") -> Moves:
        window = yield from self.dialog("InsertObjectChart")
        chosen = lambda name, role: lambda s: item(dialogs(s)[-1], name, roles=(role,)).get("selected")
        if kind != "column":
            yield from self.click(item(window, kind, roles=("table cell",))["box"], f"choose {kind}", chosen(kind, "table cell"), near=0.1)
        if kind == "line":
            yield from self.click(item(dialogs(self.now)[-1], "Points and Lines", roles=("list item",))["box"], "choose points and lines", chosen("Points and Lines", "list item"))
        if title:
            left, top, _, _ = window["box"]
            field = lambda s: next((i for i in dialogs(s)[-1]["items"] if i["about"].startswith("Enter a title for your chart")), None)
            yield from self.click([left + 18, top + 136, left + 119, top + 156], "go to Chart Elements", field)
            yield from self.over(field(self.now)["box"], title)
        yield from self.confirm("Finish")

    def pivot(self, rows: str, data: str, how: str) -> Moves:
        """Takes the table that is selected, and drags the two headings to where they belong."""
        yield from self.dialog("InsertPivotTable")
        yield from self.click(item(dialogs(self.now)[-1], "OK", roles=("push button",))["box"], "take what is selected", lambda s: dialogs(s) and dialogs(s)[-1]["title"].startswith("Pivot"))
        yield from self.put(rows, "Row Fields:")
        entry = yield from self.put(data, "Data Fields:")
        if how == "AVERAGE":
            yield from self.click(entry["box"], f"open {entry['name']}", lambda s: len(dialogs(s)) > 1, near=0.15, count=2)
            yield from self.choose(dialogs(self.now)[-1], "Average")
            yield from self.confirm()
        yield from self.confirm()

    def put(self, name: str, part: str) -> Moves:
        """Drags a heading to one of the lists of a pivot table, and gives back what then stands there."""
        window = dialogs(self.now)[-1]
        left, _, right, top = item(window, part, roles=("label",))["box"]
        free = item(window, "Available Fields:", roles=("label",))["box"][0]
        cells = lambda s: [i for i in dialogs(s)[-1]["items"] if i["role"] == "table cell" and name in i["name"]]
        field = next((i for i in cells(self.now) if i["box"][0] > free and i["name"] == name), None)
        if not field:
            raise Stuck(f"no heading {name}")
        there = lambda s: next((i for i in cells(s) if left <= i["box"][0] < right and i["box"][1] > top), None)
        for _ in range(2):
            if (yield from self.drag(field["box"], [left + 20, top + 20, right - 40, top + 80], f"drag {name} to the {part.lower().rstrip(':')}", there)):
                return there(self.now)
        raise Stuck(f"{name} does not arrive: {[(i['role'], i['name'], i['box']) for i in dialogs(self.now)[-1]['items']]}")

    def picture(self, path: str, beside: bool = False) -> Moves:
        """Chooses a file in the dialog that opens files, or the one next to it."""
        window = yield from self.dialog("InsertGraphic")
        place, *folders, name = path.split("/")
        inside = lambda folder: lambda s: any(i["role"] == "toggle button" and i["name"] == folder and i.get("checked") for w in dialogs(s) for i in w["items"])
        if not inside(place)(self.now):
            yield from self.click(item(window, place, roles=("label",))["box"], f"go to {place}", inside(place))
        for folder in folders:
            yield from self.in_list(folder, inside(folder))
        if self.fails == "dialog":
            yield from self.leave(dialogs(self.now)[-1])
        yield from self.in_list(name, lambda s: not dialogs(s), beside=beside)
        if self.now["app"] == "swriter" and (own := self.now["chosen"]["things"]):
            # Where there is no room for it, it stands on the next page.
            yield from self.reach_thing({"thing": own[0], "paragraphs": [max(map(int, self.eyes.place()["shown"]), default=0) + 1] * 2, "menu": "graphic"}, "")

    def in_list(self, name: str, until: Until, patience: int = 0, beside: bool = False) -> Moves:
        """Opens a file or a folder in the list of a dialog, which may go on further down, or the file next to it."""
        for _ in range(12):
            window = dialogs(self.now)[-1]
            some = [i for i in window["items"] if i["role"] == "table cell" and i["name"]]
            entry = next((i for i in some if i["name"] == name), None)
            bottom = next(i for i in window["items"] if i["name"] in ("Preview", "Version:"))["box"][1] - 10
            if entry and entry["box"][3] < bottom:
                if beside:
                    names = [i for i in some if i["name"].rpartition(".")[2] == name.rpartition(".")[2] and i["name"] != name and i["box"][3] < bottom]
                    if not names:
                        raise Stuck("there is no other file")
                    entry = min(names, key=lambda i: (abs(i["box"][1] - entry["box"][1]), self.rng.random()))
                left, top, _, low = entry["box"]
                yield from self.click([left, top, left + 8 * len(entry["name"]), low], f"open {entry['name']}", until, patience=patience, drawn=True, count=2)
                return
            yield from self.scroll([some[0]["box"][0], some[0]["box"][1], some[0]["box"][2], bottom], -self.rng.randint(3, 5), "scroll in the list")
        raise Stuck(f"{name} is not in the list")

    def tick(self, window: Row, name: str, on: bool = True) -> Moves:
        """Sets or takes away the mark in a box of a dialog."""
        left, top, _, bottom = item(window, name, roles=("check box",))["box"]
        yield from self.click([left, top, left + 24, bottom], f"{'set' if on else 'take away'} the mark at {name}", lambda s: bool(item(dialogs(s)[-1], name, roles=("check box",)).get("checked")) == on)

    def choose(self, window: Row, name: str, beside: bool = False) -> Moves:
        """Chooses an entry of a list in a dialog, which may be further down, or the one next to it."""
        for _ in range(8):
            some = [i for i in dialogs(self.now)[-1]["items"] if i["role"] == "table cell" and not i.get("cut")]
            entry = next((i for i in some if i["name"] == name), None)
            if entry and beside:
                n = some.index(entry)
                entry = self.rng.choice([some[k] for k in (n - 1, n + 1) if 0 <= k < len(some)])
            if entry:
                yield from self.click(entry["box"], f"choose {entry['name']}", near=0.15)
                return
            yield from self.scroll([some[0]["box"][0], some[0]["box"][1], some[-1]["box"][2], some[-1]["box"][3]], -2, "scroll in the list")
        raise Stuck(f"{name} is not in the list")

    def edge_of_page(self, command: str) -> Moves:
        """Turns on the header or the footer in the menu that names the styles of the pages, and leaves the cursor in it."""
        route = next(r for r in self.routes["swriter"][f".uno:{command}"] if r.kind == "menu")
        yield from self.take(route, lambda s: len(s["menus"]) >= len(route.path), f"open {route.path[-1]}")
        before = self.now["undo"]
        yield from self.click(label(self.now["menus"][-1][-1]), f"menu: {' > '.join(route.path)}", lambda s: not s["menus"] and s["undo"] != before)

    def sort(self, columns: list[int], beside: bool = False) -> Moves:
        """Sorts by one column after the other in the dialog, where each one is chosen from a list of headings. With `beside` the last one is the wrong one."""
        yield from self.dialog("DataSort")
        listed = lambda s: next((w["items"] for w in s["windows"] if w["role"] == "window" and any(i["role"] == "table cell" for i in w["items"])), [])
        for key, column in enumerate(columns):
            field = [i for i in dialogs(self.now)[-1]["items"] if i["role"] in ("toggle button", "combo box")][key]
            yield from self.click(field["box"], "open the list of headings", listed)
            entries = [i for i in listed(self.now) if i["role"] == "table cell"]
            # The first entry stands for no column.
            entry = entries[column + 1]
            if beside and key == len(columns) - 1:
                entry = self.rng.choice([e for n, e in enumerate(entries[1:]) if n not in columns])
            yield from self.click(entry["box"], f"choose {entry['name']}", lambda s: not listed(s), near=0.15)
        yield from self.confirm()

    def page(self, window: Row, args: Row) -> Moves:
        tab = item(window, "Page", roles=("page tab",))
        if not tab.get("selected"):
            yield from self.click(tab["box"], "open the part Page", lambda s: item(dialogs(s)[-1], "Landscape"))
            window = dialogs(self.now)[-1]
        if args.get("landscape"):
            yield from self.click(item(window, "Landscape")["box"], "choose Landscape", lambda s: item(dialogs(s)[-1], "Landscape").get("checked"))
        if "margins" in args:
            yield from self.fill_in(window, {name: self.length(args["margins"]) for name in ("Left", "Right", "Top", "Bottom")})
        if "width" in args:
            yield from self.fill_in(window, {name: self.length(args[name.lower()]) for name in ("Width", "Height")})
        yield from self.confirm()

    def front(self, file: str) -> Moves:
        yield from self.during(file, self.to_window(file))

    def to_window(self, file: str) -> Moves:
        """Brings the window of a file to the front, or opens the file if nobody has done that yet."""
        title = file.rpartition("/")[2]
        behind = self.now["manager"] and self.now["manager"]["front"]
        if self.now["title"].startswith(title) and not behind:
            return
        if title not in self.now["open"]:
            yield from self.open(file)
            return
        yield from self.clear()
        kind = title.rpartition(".")[2]
        if behind or [t for t in self.now["open"] if t.endswith(kind)] == [title] and self.rng.random() < 0.35:
            yield from self.click(self.button(PROGRAMS[kind]), "go to the window of the program", lambda s: s["front"], patience=OPENING)
            self.raised = self.last
            if self.now["title"].startswith(title):
                return
        top = next(m for m in self.now["bar"] if m["name"] == "Window")
        yield from self.click(top["box"], "open the menu Window", lambda s: s["menus"])
        entry = next((e for e in self.now["menus"][0] if title in e["name"]), None) if self.now["menus"] else None
        if not entry:
            raise Stuck("the file is not open")
        yield from self.click(label(entry), "go to the other file", lambda s: s["title"].startswith(title), whole=entry["box"])
        if not self.now["title"].startswith(title):
            raise Stuck("the other file does not come up")

    def listed(self, name: str) -> Row | None:
        """A file or a folder that the file manager shows. Once the files have been indexed, some of their words follow the name."""
        shown = self.eyes.ask("files")
        return next((i for i in shown["items"] if i["role"] in ("canvas", "table cell") and re.match(rf"{re.escape(name)}(\s|$)", i["name"]) and i["box"][3] < shown["box"][3] - 30), None)

    def uncovered(self, file: str) -> Box | None:
        """The icon of a file that lies on the desktop, if no window covers any of it or of the name below it."""
        folder, _, title = file.rpartition("/")
        if folder != "Desktop" or not (icon := self.eyes.ask("icons").get(title)):
            return None
        windows = [self.now.get("frame"), (self.now.get("terminal") or {}).get("box"), self.eyes.ask("files")["box"], *(w["box"] for w in self.now["windows"])]
        return None if any(w and left < w[2] and w[0] < right and top < w[3] and w[1] < bottom for w in windows for left, top, right, bottom in icon.values()) else icon["picture"]

    def open(self, file: str) -> Moves:
        """Opens a file. The request does not say where it is. One that is not in view, neither in the file manager nor on the desktop, is searched for by its name."""
        folder, _, title = file.rpartition("/")
        shown = loaded = math.inf

        def there(s: Row) -> bool:
            """Its window does not always get the keyboard. Then another one still counts as the one in front."""
            nonlocal shown, loaded
            own = s["title"].startswith(title)
            shown = min(shown, s["t"] if own or any(w["role"] == "frame" and w["title"].startswith(title) for w in s["windows"]) else math.inf)
            loaded = min(loaded, s["t"] if title in s["open"] else math.inf)
            return own and s["front"] or not s["front"] and s["t"] - shown > UNFOCUSED or s["t"] - loaded > BEHIND

        front = self.now["manager"] and self.now["manager"]["front"]
        if not (front and self.listed(title)) and (icon := self.uncovered(file)):
            yield from self.clear()
            # A window takes clicks up to 10 pixels beside it, to change its size. This one lands at least 16 pixels inside the picture.
            yield from self.click(icon, "open the file on the desktop", there, near=0.25, patience=OPENING, drawn=True, count=2)
            yield from self.opened(file)
            return
        if not front:
            yield from self.clear()
            if folder == "Documents" and self.now["app"] and self.rng.random() < 0.5:
                yield from self.dialog(OPEN[self.now["app"]])
                yield from self.in_list(title, there, OPENING)
                yield from self.awake(title)
                return
            yield from self.click(self.button("files"), "open the file manager", lambda s: s["manager"] and s["manager"]["front"], patience=OPENING)
        if not self.listed(title):
            if self.now["manager"]["title"] != "Home":
                home = next(i for i in self.eyes.ask("files")["items"] if i["role"] == "label" and i["name"] == "Home")
                yield from self.click(home["box"], "go to the home folder", lambda s: s["manager"] and s["manager"]["title"] == "Home", patience=SEARCHING)
            if self.rng.random() < 0.3:
                glass = [i for i in self.eyes.ask("files")["items"] if i["role"] == "toggle button" and not i["name"]]
                yield from self.click(glass[0]["box"], "open the search", lambda s: any(i["role"] == "text" for i in self.eyes.ask("files")["items"]), patience=SEARCHING)
            yield from self.write(title.rpartition(".")[0], "search for the file", lambda s: self.listed(title), patience=SEARCHING)
        if not (entry := self.listed(title)):
            raise Stuck("the file does not come up")
        left, top, right, bottom = entry["box"]
        spot = [left, top, right, bottom] if entry["role"] == "canvas" else [left, top, min(right, left + 7 * len(title)), bottom]
        yield from self.click(spot, "open the file", there, near=0.15, patience=OPENING, drawn=True, count=2)
        yield from self.opened(file)

    def opened(self, file: str) -> Moves:
        """The window of a file that has just been opened can also come up behind the file manager."""
        title = file.rpartition("/")[2]
        yield from self.awake(title)
        if title in self.now["open"] and self.now["manager"] and self.now["manager"]["front"]:
            yield from self.front(file)

    def awake(self, title: str) -> Moves:
        """A window that has just opened does not always get the keyboard. Then somebody clicks on its title.

        LibreOffice can still say where it came up although it fills the screen by now. With its size it would stick out there.
        """
        if not self.now["front"] and self.now["title"]:
            # As long as no window has the keyboard, the one that had it last counts as the one in front.
            left, top, right, bottom = next((w["box"] for w in self.now["windows"] if w["role"] == "frame" and w["title"].startswith(title)), self.now["frame"])
            left, top = left - max(0, right - SIZE[0]), top - max(0, bottom - SIZE[1])
            yield from self.click([left + 200, top + 12, left + 700, top + 28], "click on the window", lambda s: s["front"])
            self.raised = self.last

    def look_up(self, value: Row, says: str) -> Moves:
        """Selects a number in the file at the front that another file needs, so that it can be told from all the others. Says where it is.

        Somebody who knows the name of its row always searches for it, even if it can be seen already.
        """
        heading, name = re.findall("“(.*?)”", says)[:2]
        known = name.casefold() in self.request.casefold() or name in self.read
        if "line" in value:
            n, words = value["line"], str(value["value"])
            text, taken = self.eyes.place(block=n)["text"], lambda s: s["chosen"]["words"].strip() == words
            begin = text.rindex(words)
            if known and name.casefold() in text.casefold():
                found = lambda s: s["chosen"]["from"] if s["chosen"]["words"].casefold() == name.casefold() else None
                yield from self.search(name, found, lambda place: place[0] == n)
                if (found(self.now) or [None])[0] != n:
                    raise Stuck("the search does not lead to the line")
            yield from self.turn_to(n, n, marks=(begin, begin + len(words) - 1))
            left, top, right, bottom = self.eyes.place(block=n, letters=[begin + (len(words) - 1) // 2])["letters"][0]
            if taken(self.now):
                pass
            elif re.fullmatch(r"\d+|[A-Za-z]+", words) and (not text.endswith(words) or self.rng.random() < 0.6):
                # Behind the middle of the last letter of a line there is no word any more.
                yield from self.click([left, top, left + 0.6 * (right - left), bottom], "select the number" if value["what"] == "number" else "select the word", taken, near=0.1, count=2)
            else:
                # LibreOffice takes only a part of 12.5 or of several words for one word.
                left, top, _, bottom = self.eyes.place(block=n, letters=[begin])["letters"][0]
                yield from self.click([left - 1, top, left + 2, bottom], "click in front of it", lambda s: s["chosen"]["from"] == s["chosen"]["to"] == [n, begin], near=0.1)
                yield from self.press("shift+end", "select up to the end of the line", taken)
            if not taken(self.now):
                raise Stuck(f"it is not selected: {self.now['chosen']}")
            return {"paragraphs": [n, n]}
        at = self.eyes.ask("entry", heading=heading, name=name)
        if at.get("holds") != value["words"]:
            raise Stuck(f"the number is not there: {at}")
        if self.now["chosen"]["sheet"] != at["sheet"]:
            yield from self.reach_cells({"sheet": at["sheet"]}, "")
        if (self.now["title"], at["sheet"], corners(at)[0]) not in self.headed:
            yield from self.turn_to_heading(corners(at)[0], heading)
            left, _, right, _ = self.eyes.place()["seen"]
            self.headed |= {(self.now["title"], at["sheet"], column) for column in range(left, right)}
        if known:
            here = lambda cells: corners({"cells": cells[0]})[1] == corners(at)[1]
            yield from self.search(name, lambda s: s["chosen"]["cells"], here)
            if not here(self.now["chosen"]["cells"]):
                raise Stuck("the search does not lead to the row")
        else:
            yield from self.come_near(*corners(at)[:2])
        yield from self.bring(corners(at), True)
        there = lambda s: covers(s["chosen"], at)
        if not there(self.now) and not (yield from self.click(self.cell(*corners(at)[:2]), "click on the number" if value["what"] == "number" else "click on what stands there", there)):
            raise Stuck("the cell is not selected")
        return at

    def read_name(self, change: Row, file: str) -> None:
        """Remembers what the row is called in which a number is needed, if that can be read now."""
        name, at = re.findall("“(.*?)”", change["place"]["says"])[1], change["place"]["at"][0]
        if self.now["app"] == "scalc" and self.now["title"].startswith(file.rpartition("/")[2]) and self.now["chosen"]["sheet"] == at["sheet"]:
            place = self.eyes.place(find=[name])
            if any(row == corners(at)[1] and self.shown(place, column, row) for column, row in place["found"][name]):
                self.read.add(name)

    def in_view(self, at: Row) -> bool:
        """Whether this part of the file at the front can be read now."""
        place = self.eyes.place()
        if "sheet" in at:
            if at["sheet"] != self.now["chosen"]["sheet"] or not {"cells", "columns", "rows"} & {*at}:
                return at["sheet"] == self.now["chosen"]["sheet"]
            a, b, c, d = corners(at)
            return self.shown(place, a, b) or self.shown(place, c, d)
        if "paragraphs" in at:
            if at["paragraphs"] == "all":
                return True
            boxes = [place["shown"].get(str(n)) for n in at["paragraphs"]]
            return any(box and box[1] > place["page"][1] and box[3] < place["page"][3] for box in boxes)
        return at.get("slide", place.get("now")) == place.get("now")

    def find(self, row: Row) -> Moves:
        """Selects what a short task of finds.py is about, if it is not selected yet, and gives the command."""
        self.request = row["request"]
        yield from self.front(row["goal"]["file"])
        step = {"command": row["command"].removeprefix(".uno:"), "args": {}, "at": row["place"] and row["place"]["at"][0]}
        dead = row.get("dead", {"how": None})
        self.rests = bool(row.get("rests"))
        if dead["how"] == "early":
            yield from self.too_early(row["command"], dead["times"])
        elif dead["how"] in ("dock", "tab"):
            yield from self.once_more(dead["how"], dead["times"])
        if row["place"] and (row["begins"] != "selected" or dead["how"] == "again"):
            if row["effect"] == "undo" and self.slips("undone"):
                yield from self.undone(step)
                yield from self.clear()
            if row["effect"] == "undo" and IN_PARTS.match(step["command"]) and self.lacking(step["at"]) and self.slips("short"):
                step = yield from self.partly(step)
                yield from self.clear()
            yield from self.reach(step["at"], "")
        if dead["how"] == "again":
            yield from self.once_more("again", dead["times"])
        self.looking, self.trying = row.get("looks", ()), dead if dead["how"] in ("beside", "words", "entry") else None
        count, before = len(dialogs(self.now)), self.now["undo"]
        until = {
            "dialog": lambda s: len(dialogs(s)) > count,
            "menus": lambda s: len(s["menus"]) >= len(row["path"]) - 1 and not dialogs(s),
            # What is done to the letters of a box while somebody is writing in it cannot be taken back one by one.
            "undo": lambda s: not s["menus"] and (s["undo"] != before or s["app"] == "simpress" and s["chosen"].get("writing")),
            "view": lambda s: not s["menus"],
        }[row["effect"]]
        # A button that shows a list only does so at its arrow, which has no name.
        yield from self.command(row["command"], until, ("menu",) if row["effect"] == "menus" else ("side", "tool", "menu", "keys") if dead["how"] == "again" else ())
        if not until(self.now):
            raise Stuck("the command has done nothing")
        if row["effect"] == "undo" and row["place"] and self.now["app"] and not self.now["menus"] and not dialogs(self.now):
            yield from self.check_on(step)

    def task(self, row: Row) -> Moves:
        self.request, self.given, self.others = row["request"], row["begins"] == "selected", [*row.get("others", ())]
        parts = row["goal"].get("parts", [row["goal"]])
        self.know(row["changes"])
        wanted = self.elsewhere
        every = [step for part in parts for step in way_of(part)]
        left = len(every)
        sought, hard = every[row["looks_at"]] if row.get("looks") else None, every[row["dead_at"]] if row.get("dead") else None
        early = {name for part in row.get("first", ()) for name in part["asks"]}
        if "close" in early:
            yield from self.clear()
        for part in parts:
            todo = [*way_of(part)]
            while todo:
                known = todo
                if first := wanted.get(str(todo[0]["at"])):
                    if part["file"] in early or self.now["manager"] and self.now["manager"]["front"] and self.listed(part["file"].rpartition("/")[2]) and not self.listed(first["value"]["path"].rpartition("/")[2]):
                        yield from self.front(part["file"])
                        if (sheet := todo[0]["at"].get("sheet")) in early:
                            yield from self.to_tab(sheet)
                    for one in wanted.values():
                        self.read_name(one, part["file"])
                    yield from self.front(first["value"]["path"])
                    yield from self.look_up(first["value"], first["place"]["says"])
                    known = [step for step in todo if (one := wanted.get(str(step["at"]))) and self.readable(one)]
                    for at in dict.fromkeys(str(step["at"]) for step in known):
                        if (other := wanted[at]) is not first:
                            yield from self.look_up(other["value"], other["place"]["says"])
                yield from self.front(part["file"])
                todo = [step for step in todo if step not in known]
                while known:
                    again = hard is known[0] and row["dead"]["how"] == "again"
                    both = self.together(known) if self.rng.random() < TOGETHER and not row.get("fails") and not again else None
                    one = known[0]
                    now, known = (one | {"at": both}, known[2:]) if both else (one, known[1:])
                    left -= 2 if both else 1
                    self.coming = known[0] if known else None
                    self.final, self.looking, self.trying = not left, row["looks"] if sought and one is sought else (), row["dead"] if hard and one is hard else None
                    if self.final and (fails := row.get("fails")):
                        yield from self.fail(now, fails["how"], fails["then"])
                    else:
                        yield from self.step(now)
                    self.done += 2 if both else 1
        if len(parts) == 1 and not wanted and every:
            yield from self.check_on(every[-1])

    def know(self, changes: Iterable[Row]) -> None:
        """What is said about the places: what stands there, and the names that somebody has used for them."""
        for change in changes:
            place = change["place"]
            self.holds[str(place["at"][0])] = place.get("holds", "")
            if change["function"] == "look up":
                self.elsewhere[str(place["at"][0])] = change
            self.named += [name for name in re.findall("“(.+?)”", place["says"]) if name.casefold() in self.request.casefold() and name not in self.named]
            if (called := HEADING.search(place["says"])) and "sheet" in place["at"][0]:
                column = corners(place["at"][0])[0]
                if column >= 0 and not re.search(rf"(?i)columns? {letter(column)}\b|(?<![a-z]){letter(column)} ?(列|栏|\d)|列 ?{letter(column)}(?![a-z])", self.request):
                    self.headings.setdefault((place["at"][0]["sheet"], column), called[2])

    def talk(self, row: Row) -> Moves:
        """A task in the middle of which somebody may say more, see `turn`."""
        self.request, self.given = row["request"], row["begins"] == "selected"
        self.know(row["changes"])
        self.todo = steps_in(row["goal"])
        yield from self.work()

    def work(self) -> Moves:
        while self.todo:
            file, step = self.todo[0]
            if source := self.elsewhere.get(at := str(step["at"])):
                self.read_name(source, file)
                yield from self.front(source["value"]["path"])
                yield from self.look_up(source["value"], source["place"]["says"])
                del self.elsewhere[at]
            yield from self.front(file)
            self.begun, self.final = (file, step, self.before.pop((file, at), self.now["undo"][-1])), len(self.todo) == 1
            self.coming = next((after for other, after in self.todo[1:2] if other == file), None)
            yield from self.step(self.called_now(file, step))
            self.rename(file, step)
            self.past.append(self.begun)
            self.begun, self.since = None, 0
            self.todo.pop(0)
        if len({file for file, *_ in self.past}) == 1 and self.now["title"].startswith((file := self.past[-1][0]).rpartition("/")[2]):
            # The file manager still stands in front of it if the next file is no longer wanted.
            yield from self.front(file)
            yield from self.check_on(self.called_now(*self.past[-1][:2]))

    def called_now(self, file: str, step: Row) -> Row:
        """The step with the name that its tab has by now. A task calls every tab what it was called at the beginning."""
        at = step["at"]
        return step | {"at": at | {"sheet": self.renamed.get((file, at["sheet"]), at["sheet"])}} if "sheet" in at else step

    def rename(self, file: str, step: Row) -> None:
        if step.get("name") == "rename sheet":
            self.renamed[file, step["at"]["sheet"]] = step["args"]["to"]
            self.renamed.pop((file, step["args"]["to"]), None)

    def turn(self, line: Row, over: bool) -> Moves | None:
        """After somebody has said that they want something else, or more. Gives back what to do instead of what was going on, or nothing if that simply goes on."""
        self.request += f" {line['text']}"
        self.know(line["changes"])
        self.by_hand += line["by_hand"]
        wanted, now = [*self.by_hand, *steps_in(line["goal"])], self.todo[0] if self.todo else None
        # The same command given again takes back what it did, so both steps can look the same.
        self.past = [one for one in self.past if one[:2] not in line["undone"]]
        done = [(file, step) for file, step, _ in self.past]
        self.todo = sorted((one for one in wanted if one not in done), key=lambda one: (one not in self.by_hand, one != now))
        self.before |= {(file, str(step["at"])): before for file, step, before in self.past if (file, step) in line["over"]}
        if over or now not in self.todo or line["by_hand"] or any(one not in [*wanted, *line["over"]] for one in done):
            return self.instead(wanted, line["over"])
        self.past = [one for one in self.past if one[:2] in wanted]
        return None

    def instead(self, wanted: Sequence[tuple[str, Row]], over: Sequence[tuple[str, Row]]) -> Moves:
        """Leaves what is open, takes back what nobody wants any more, and goes on with the rest. What is written `over` is not taken back with a key."""
        self.now, self.given, self.stays, self.since = self.eyes.look(), False, None, 0
        off: dict[str, int] = {}
        gone = [(file, step) for file, step, _ in self.past if (file, step) not in [*wanted, *over]]
        for file, step, before in self.past:
            if (file, step) in gone:
                off.setdefault(file, before)
        for file, step in gone:
            if step.get("name") == "rename sheet":
                self.renamed.pop((file, step["at"]["sheet"]), None)
        again = bool(self.begun and self.todo and self.begun[1] != self.todo[0][1] and alike(self.begun[:2], self.todo[0]))
        if again:
            self.before[self.begun[0], str(self.begun[1]["at"])] = self.begun[2]
            if self.now["undo"][-1] > self.begun[2]:
                self.rename(*self.begun[:2])
        elif self.begun and self.now["title"].startswith(self.begun[0].rpartition("/")[2]) and (more := self.now["undo"][-1] - self.begun[2]) > 0:
            file, step, before = self.begun
            if (file, step) in wanted and file not in off and more == 1 and IN_PARTS.match(step.get("command", "")):
                # It has just been done, and stays.
                self.past.append(self.begun)
                self.todo.remove((file, step))
            else:
                off[file] = min(before, off.get(file, before))
        opened, menus = bool(dialogs(self.now) or colors_in(self.now)), bool(self.now["menus"])
        selected = not self.begun and self.past and self.todo and "command" in self.todo[0][1] and alike(self.past[-1][:2], self.todo[0])
        leads = again and menus and self.through_open_menus(self.command_of(self.todo[0][1]))
        self.past, self.begun = [one for one in self.past if one[:2] in wanted], None
        if any(before >= off.get(file, before + 1) for file, _, before in self.past):
            raise Stuck("something that stays would be taken back too")
        if not off and (again and opened or leads or selected and not opened and not menus):
            self.still, self.stays = again and bool(dialogs(self.now)), self.now["chosen"]
        else:
            yield from self.back()
        for file in sorted(off, key=lambda file: not self.now["title"].startswith(file.rpartition("/")[2])):
            yield from self.front(file)
            yield from self.take_back(off[file])
            for other, step in gone:
                if other == file:
                    yield from self.check_on(self.called_now(file, step))
        yield from self.work()

    def check_on(self, step: Row) -> Moves:
        """Goes to what has been changed last if it is not in view, to see that it is as it was asked for."""
        if step.get("name") != "rename sheet" and not moves_others({"name": ""} | step):
            yield from self.show(step["at"])

    def readable(self, wanted: Row) -> bool:
        """Whether a number that is looked up is on the screen now."""
        value = wanted["value"]
        heading, name = re.findall("“(.*?)”", wanted["place"]["says"])[:2]
        return self.in_view({"paragraphs": [value["line"]] * 2} if "line" in value else self.eyes.ask("entry", heading=heading, name=name))


def settle(eyes: Eyes, until: Until | None, limit: float = 3.0) -> Row:
    """What can be seen once a move has done what it was for, or after a while."""
    end = time.monotonic() + limit
    while True:
        # LibreOffice crashes when it is asked about a list of colors that is just closing.
        time.sleep(0.4)
        look = eyes.look()
        if until is None or until(look) or time.monotonic() > end:
            return look


def hurry(desktop: Desktop, person: Person, moves: Moves, most: int = 80, seen: Callable[[Move, Row, bool], None] | None = None, stop: int | None = None) -> int:
    """Makes the moves as fast as LibreOffice follows, for trying things out, and only the first ones with `stop`. Says how many there were."""
    look, count = None, 0
    while count != stop:
        try:
            move = moves.send(look)
        except StopIteration:
            break
        count += 1
        if count > most:
            raise Stuck("too many moves")
        # A click that does nothing never reaches LibreOffice.
        for command in to_commands(Hover(person.pointer) if move.slip == "ignored" else move.action, SIZE):
            desktop.act(command)
        look = settle(person.eyes, move.until, 3.0 + move.patience)
        if seen:
            seen(move, look, move.until is None or bool(move.until(look)))
    return count
