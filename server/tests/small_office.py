"""A spreadsheet and a text program that are as small as possible, with the same answers as office_sessions/eyes.py gives about LibreOffice."""

import copy
import re
from types import SimpleNamespace
from zlib import crc32

import numpy as np

from office_sessions.person import corners, letter

WIDE, HIGH, COLUMNS, ROWS = 100, 20, 12, 30
GRID = [100, 200, 100 + COLUMNS * WIDE, 200 + ROWS * HIGH]
LAST = (1023, 1048575)
SWITCHES = ("Bold", "Italic", "Strikeout", "WrapText")
WINDOWS = {"FormatCellDialog": "Format Cells", "DataSort": "Sort", "SearchDialog": "Find & Replace", "RowHeight": "Row Height", "RenameTable": "Rename Sheet"}
MENUS = {
    "Edit": ["Undo", "SearchDialog"], "View": ["Zoom", "FreezePanes", "FreezePanesRow"], "Insert": ["InsertTable"], "Format": [("Text", ["Bold", "Italic", "Strikeout"]), "WrapText", "FormatCellDialog", ("Rows", ["RowHeight"])],
    "Sheet": ["DeleteRows", "FillDown", "RenameTable"], "Data": ["DataSort"], "Window": [],
}
LABELS = {"FormatCellDialog": "C~ells...", "DataSort": "~Sort...", "SearchDialog": "Find and Rep~lace...", "WrapText": "Wrap Text", "RowHeight": "~Height...", "InsertTable": "~Table...", "DeleteRows": "Delete Rows", "FillDown": "Fill ~Down", "RenameTable": "~Rename Sheet..."}
BARS = {"standardbar": ("Standard", ["Undo"]), "formatobjectbar": ("Formatting", ["Bold", "Italic", "WrapText", "BackgroundColor"])}
PALETTE = ("Yellow", "Gold", "Orange", "Brick", "Red", "Magenta", "Purple", "Indigo", "Blue", "Teal", "Green", "Lime")
POPUP = ["Bold", "FormatCellDialog"]
DECKS = ("Properties", "Styles")
PAGE, LETTER, LINE, IN_LINE = [300, 200, 1300, 920], 10, 24, 60


def label(command):
    return LABELS.get(command, f"~{command}")


def shown(command):
    return label(command).replace("~", "")


def items(some):
    return [{"type": 0, "command": f".uno:{one[0]}Menu", "label": one[0], "visible": True, "items": items(one[1])} if isinstance(one, tuple) else {"type": 0, "command": f".uno:{one}", "label": "", "visible": True} for one in some]


def catalog():
    elements = {"menubar/menubar": {"items": items(MENUS.items())}, "popupmenu/cell": {"items": items(POPUP)}, "popupmenu/text": {"items": items(POPUP)}} | {f"toolbar/{bar}": {"name": name, "items": items(some)} for bar, (name, some) in BARS.items()}
    commands = {*SWITCHES, *WINDOWS, "Undo", "Zoom", "FreezePanes", "FreezePanesRow", "InsertTable", "DeleteRows", "FillDown", "BackgroundColor"}
    both = {"labels": {f".uno:{c}": {"Label": label(c)} for c in commands}, "elements": elements, "keys": [[513, 2, ".uno:Bold"], [537, 2, ".uno:Undo"]]}
    more = {"textobjectbar": elements["toolbar/formatobjectbar"]} | {bar: {"name": bar, "items": []} for bar in ("tableobjectbar", "numobjectbar")}
    return {"scalc": both, "swriter": both | {"elements": elements | {f"toolbar/{bar}": some for bar, some in more.items()}}}


class SmallOffice:
    """`gray` are the commands that cannot be given now, and `side` those with a button in the side bar. A window that opens `ready` has selected what stands in its field, and what it `adds` to an entry that begins like another one can be seen in the cell."""

    def __init__(self, used=(3, 9), gray=(), side=(), ready=False, adds=True):
        self.desktop, self.gray, self.side, self.ready, self.adds = self, gray, side, ready, adds
        self.words = {("One", c, r): f"{letter(c)}{r + 1}" for c in range(used[0] + 1) for r in range(used[1] + 1)}
        self.looks, self.undo, self.given = {}, [], []
        self.tabs, self.sheet, self.chosen, self.top, self.left = ("One", "Two"), "One", [(0, 0, 0, 0)], 0, 0
        self.menus, self.window, self.deck, self.typed, self.field, self.sought, self.more, self.sticky = [], None, "Properties", "", None, None, False, False
        self.pointer, self.commands, self.height, self.name, self.colors, self.whole = (0, 0), [], "0.45 cm", "One", [], False

    def screen(self):
        seen = [self.sheet, self.chosen, self.top, self.left, self.menus, self.window, self.deck, self.typed, self.height, self.name, self.tabs, sorted(self.looks.items()), self.words]
        pixels = np.zeros((270, 480, 3), np.uint8)
        pixels[75:175, 75:225] = [*crc32(str(seen).encode()).to_bytes(4, "big")[:3]]
        return SimpleNamespace(pixels=pixels)

    def look(self, **_):
        names = [f"{letter(a)}{b + 1}:{letter(c)}{d + 1}" for a, b, c, d in self.chosen]
        bar = [{"name": name, "box": [80 + 90 * n, 66, 150 + 90 * n, 86], "selected": bool(self.menus) and self.menus[0][0] == name} for n, name in enumerate(MENUS)]
        menus = [[{"name": name, "box": box, "on": name not in map(shown, self.gray), "more": bool(more)} for name, box, _, more in self.entries(depth)] for depth in range(len(self.menus))]
        tools = [{"bar": bar, "index": n, "name": shown(c), "role": "push button", "on": c not in self.gray, "box": [80 + 60 * n, 100 + 30 * line, 104 + 60 * n, 124 + 30 * line]} for line, (bar, some) in enumerate(BARS.values()) for n, c in enumerate(some)]
        tools.append({"bar": "Formula", "index": 0, "name": "", "role": "text", "on": True, "box": [80, 164, 160, 180], "text": self.field if self.field is not None else names[0].partition(":")[0] if len({*names[0].split(":")}) == 1 else names[0], "focused": self.field is not None, "all": self.whole})
        tools += [{"bar": "Find", "index": 0, "name": "Find Values", "role": "text", "on": True, "box": [80, 1000, 300, 1020], "text": self.sought}] if self.sought is not None else []
        side = [{"role": "toggle button", "name": shown(c), "on": True, "box": [1700, 200 + 40 * n, 1724, 224 + 40 * n]} for n, c in enumerate(self.side)]
        items = [{"role": "push button", "name": name, "box": [700 + 100 * n, 700, 780 + 100 * n, 724], "on": True} for n, name in enumerate(("OK", "Cancel"))]
        items += [{"role": "spin button" if name == "Height" else "text", "name": name, "box": [700, 500, 900, 524], "on": True, "text": text, "focused": self.ready, "all": self.ready} for window, name, text in (("Row Height", "Height", self.height), ("Rename Sheet", "Name", self.name)) if window == self.window]
        windows = [{"role": "dialog", "title": self.window, "box": [600, 300, 1200, 760], "modal": True, "items": items}] if self.window else []
        return {
            "windows": windows + ([{"role": "window", "title": "", "box": [250, 160, 540, 360], "modal": False, "items": self.colors}] if self.colors else []), "menus": menus, "bar": bar, "tools": tools, "side": side, "edge": 1880,
            "title": "Table.xlsx - LibreOffice Calc", "app": "scalc", "front": True, "open": ["Table.xlsx"], "manager": None, "busy": False, "undo": [self.undo[-1][0], len(self.undo)] if self.undo else [0],
            "chosen": {"sheet": self.sheet, "cells": names, "seen": [self.left, self.top, self.left + COLUMNS, self.top + ROWS], "editing": bool(self.typed), "things": []},
        }

    def ask(self, what, **more):
        if what == "taken":
            column, row = more["cell"]
            return {"as it is": (self.sheet, column, row, "text") in self.looks, "more": next((text[len(more["text"]) :] for (_, c, _), text in self.words.items() if c == column and text != more["text"] and text.startswith(more["text"])), "")}
        return {"decks": {name: {"box": [1880, 200 + 40 * n, 1904, 224 + 40 * n], "on": name == self.deck} for n, name in enumerate(DECKS)}} if what == "decks" else {}

    def place(self, run=None, cells=(), find=(), heading=None, **_):
        own = [(c, r) for sheet, c, r in self.words if sheet == self.sheet]
        box = lambda c, r: [GRID[0] + (c - self.left) * WIDE, GRID[1] + (r - self.top) * HIGH, GRID[0] + (c - self.left + 1) * WIDE, GRID[1] + (r - self.top + 1) * HIGH] if self.left <= c < self.left + COLUMNS and self.top <= r < self.top + ROWS else None
        out = {"seen": [self.left, self.top, self.left + COLUMNS, self.top + ROWS], "fixed": [0, 0], "grid": GRID, "heads": [184, 200], "numbers": [70, 100], "tabs": {name: [100 + 80 * n, 1000, 170 + 80 * n, 1020] for n, name in enumerate(self.tabs)}}
        out |= {"used": [max(c for c, _ in own), max(r for _, r in own)] if own else [0, 0], "cells": {name: box(*corners({"cells": name})[:2]) for name in cells}, "found": {name: self.holding(name) for name in find}, "heading": next((r for (sheet, c, r), text in self.words.items() if (sheet, c, text) == (self.sheet, *heading)), None) if heading else None}
        return out | ({"run": all((run[0], r) in own for r in range(run[1], run[2] + 1)) and (run[0], run[2] + 1) not in own, "filled": sum((run[0], r) in own for r in range(run[1], run[2] + 1)), "beyond": next(n for n in range(1000) if (run[0], run[2] + 1 + n) not in own)} if run else {})

    def holding(self, name):
        return [[c, r] for r, c, text in sorted((r, c, text) for (sheet, c, r), text in self.words.items() if sheet == self.sheet) if name.casefold() in text.casefold()]

    def button(self, program):
        return [12, 112, 58, 156] if program == "files" else [12, 180, 58, 224]

    def square(self, box):
        return [box[2] - 4, box[3] - 4, box[2] + 1, box[3] + 1]

    def marked(self, *_):
        return self.ready if self.window else self.adds

    def raised(self, box, _):
        return box[0] <= self.pointer[0] <= box[2] and box[1] <= self.pointer[1] <= box[3]

    def entries(self, depth):
        """What an open menu shows: names, boxes, commands and what opens beside them."""
        path = self.menus[depth]
        some = POPUP if path == ("cell",) else MENUS[path[0]]
        for name in path[1:]:
            some = next(one[1] for one in some if isinstance(one, tuple) and one[0] == name)
        left = 300 + 260 * depth
        return [(one[0] if isinstance(one, tuple) else shown(one), [left, 90 + 24 * n, left + 250, 112 + 24 * n], None if isinstance(one, tuple) else one, one[1] if isinstance(one, tuple) else None) for n, one in enumerate(some)]

    def cells(self):
        return [(self.sheet, c, r) for a, b, d, e in self.chosen for c in range(a, min(d, 20) + 1) for r in range(b, min(e, 999) + 1)]

    def change(self, title):
        self.undo.append((title, copy.deepcopy((self.words, self.looks, self.sheet, self.tabs))))

    def run(self, command):
        self.given.append(command)
        if command == "Undo":
            if self.undo:
                self.words, self.looks, self.sheet, self.tabs = self.undo.pop()[1]
        elif command in WINDOWS:
            self.window, self.name = WINDOWS[command], self.sheet
        elif command == "FillDown":
            self.change("Fill")
            for a, b, c, d in self.chosen:
                self.words |= {(self.sheet, column, row): self.words[self.sheet, column, b] for column in range(a, c + 1) for row in range(b, d + 1)}
        elif command in SWITCHES:
            self.change("Attributes")
            on = all((*cell, command) in self.looks for cell in self.cells())
            for cell in self.cells():
                self.looks.pop((*cell, command), None) if on else self.looks.setdefault((*cell, command), True)

    def act(self, command):
        self.commands.append(command)
        kind = command["type"].removeprefix("computer.")
        {"click": self.click, "drag": self.drag, "move": self.move, "scroll": self.scroll, "text": self.write, "press": lambda c: self.press(c["key"]), "hotkey": lambda c: self.press("+".join(c["keys"])), "release": self.release}[kind](command)

    def click(self, command):
        (x, y), look = command["at"], self.look()
        self.pointer = (x, y)
        inside = lambda box: box[0] <= x <= box[2] and box[1] <= y <= box[3]
        if self.colors:
            if color := next((i["name"] for i in self.colors if inside(i["box"])), None):
                self.change("Attributes")
                self.looks |= {(*cell, "BackgroundColor"): color for cell in self.cells()}
            self.colors = []
            return
        if self.window:
            button = next((i["name"] for i in look["windows"][0]["items"] if i["role"] == "push button" and inside(i["box"])), "Cancel" if x > 1160 and y < 330 else None)
            if button == "OK" and self.window == "Row Height":
                self.change("Row Height")
                self.looks |= {(*cell, "RowHeight"): self.height for cell in self.cells()}
            if button == "OK" and self.window == "Rename Sheet":
                self.change("Rename Sheet")
                called = {self.sheet: self.name}
                self.words, self.looks = ({(called.get(sheet, sheet), *rest): held for (sheet, *rest), held in some.items()} for some in (self.words, self.looks))
                self.tabs, self.sheet = tuple(called.get(sheet, sheet) for sheet in self.tabs), self.name
            self.window = None if button else self.window
            return
        for depth in reversed(range(len(self.menus))):
            for name, box, own, more in self.entries(depth):
                if inside(box):
                    if more:
                        self.menus = [*self.menus[: depth + 1], (*self.menus[depth], name)]
                    elif own not in self.gray:
                        self.menus = []
                        self.run(own)
                    return
        self.menus = []
        if head := next((m["name"] for m in look["bar"] if inside(m["box"])), None):
            self.menus = [(head,)]
        elif tool := next((t for t in (*look["tools"], *look["side"]) if inside(t["box"])), None):
            if tool.get("text") is not None:
                self.field, self.whole = tool["text"], tool["bar"] == "Formula"
            elif tool["name"] == "BackgroundColor":
                self.colors = [{"role": "list item", "name": name.format(color), "box": [270 + 20 * n, 200 + 40 * line, 288 + 20 * n, 218 + 40 * line]} for line, name in enumerate(("{}", "Light {} 4", "Light {} 3")) for n, color in enumerate(PALETTE)]
            elif tool["on"]:
                self.run(next(c for c in (*SWITCHES, "Undo") if shown(c) == tool["name"]))
        elif deck := next((name for name, d in self.ask("decks")["decks"].items() if inside(d["box"])), None):
            self.deck = deck
        elif tab := next((name for name, box in self.place()["tabs"].items() if inside(box)), None):
            self.sheet, self.chosen = tab, [(0, 0, 0, 0)]
        elif (spot := self.spot(x, y)) and command["button"] == "right":
            if not any(min(spot) < 0 or a <= spot[0] <= c and b <= spot[1] <= d for a, b, c, d in self.chosen):
                self.choose(spot)
            self.menus = [("cell",)]
        elif spot:
            self.choose(spot)

    def spot(self, x, y):
        """The cells at a point: one, or all of a row or a column. -1 stands for all."""
        column, row = self.left + (x - GRID[0]) // WIDE if x >= GRID[0] else -1, self.top + (y - GRID[1]) // HIGH if y >= GRID[1] else -1
        return (column, row) if 70 <= x < GRID[2] and 184 <= y < GRID[3] and max(column, row) >= 0 else None

    def choose(self, begin, end=None):
        (a, b), (c, d) = begin, end or begin
        if self.sticky:
            (a, b), (c, d) = self.chosen[-1][:2], begin
        new = (max(min(a, c), 0), max(min(b, d), 0), LAST[0] if a < 0 else max(a, c), LAST[1] if b < 0 else max(b, d))
        self.chosen = [*self.chosen, new] if self.more and not self.sticky else [new]

    def drag(self, command):
        self.begin = (command["x"]["absolute"], command["y"]["absolute"])
        self.pointer = self.begin

    def move(self, command):
        self.pointer = (command["x"]["absolute"], command["y"]["absolute"])

    def release(self, _):
        begin, end = self.spot(*self.begin), self.spot(*self.pointer)
        a, b, c, d = self.chosen[0]
        box = self.place(cells=[f"{letter(c)}{d + 1}"])["cells"][f"{letter(c)}{d + 1}"] if len(self.chosen) == 1 and d < 1000 else None
        if box and abs(self.begin[0] - box[2]) < 6 and abs(self.begin[1] - box[3]) < 6:
            self.chosen = [(a, b, c, end[1])]
            self.run("FillDown")
        elif begin and end:
            self.choose(begin, end)

    def scroll(self, command):
        self.top, self.left = max(0, self.top + round(command["dy"] / 50) * 3), max(0, self.left + round(command["dx"] / 50) * 3)

    def write(self, command):
        if self.window == "Rename Sheet":
            self.name = command["text"]
        elif self.window:
            self.height = command["text"]
        elif self.field is not None:
            self.field, self.whole = command["text"], False
        elif self.sought is not None:
            self.sought = command["text"]
        else:
            self.typed = command["text"]

    def press(self, keys):
        if keys == "ctrl+f":
            self.sought = ""
        elif self.sought is not None and keys in ("enter", "escape"):
            if keys == "enter" and (some := self.holding(self.sought)):
                a, b, _, _ = self.chosen[0]
                c, r = next(((c, r) for c, r in some if (r, c) > (b, a)), some[0])
                self.chosen, self.top = [(c, r, c, r)], max(0, r - ROWS // 2)
            self.sought = self.sought if keys == "enter" else None
        elif keys == "escape":
            self.menus, self.window, self.typed = self.menus[:-1], None if not self.menus else self.window, ""
        elif keys == "enter" and self.field is not None:
            named = re.fullmatch(r"[A-Z]+\d+(:[A-Z]+\d+)?", self.field)
            self.chosen, self.field = [corners({"cells": self.field})] if named else self.chosen, None
            self.top, self.left = max(0, self.chosen[0][1] - 5), max(0, self.chosen[0][0] - 5)
        elif keys == "enter" and self.typed:
            self.change("Input")
            a, b, _, _ = self.chosen[0]
            self.words[self.sheet, a, b], self.typed, self.chosen = self.typed.removeprefix("'"), "", [(a, b + 1, a, b + 1)]
        elif keys == "ctrl+a":
            self.chosen = [(0, 0, *LAST)] if self.field is None and not self.window else self.chosen
        elif keys in ("ctrl+end", "ctrl+home", "ctrl+down", "ctrl+shift+end", "ctrl+shift+down"):
            c, r = (0, 0) if keys == "ctrl+home" else self.place()["used"]
            a, b, wide, _ = self.chosen[0]
            c = {"ctrl+down": a, "ctrl+shift+down": wide}.get(keys, c)
            self.chosen = [(a, b, c, r) if "shift" in keys else (c, r, c, r)]
            self.top = max(0, r - ROWS + 5) if r > ROWS else 0
        elif keys in ("shift+up", "shift+down"):
            a, b, c, d = self.chosen[0]
            self.chosen = [(a, b, c, d + (1 if keys == "shift+down" else -1))]
        elif keys == "shift+space":
            self.chosen = [(0, b, LAST[0], d) for _, b, _, d in self.chosen]
        elif keys in ("up", "down", "left", "right"):
            a, b, _, _ = self.chosen[0]
            across, down = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[keys]
            self.chosen = [(max(0, a + across), max(0, b + down)) * 2]
        elif keys == "f8":
            self.sticky = not self.sticky
        elif keys == "shift+f8":
            self.more = not self.more
        elif keys in ("ctrl+z", "ctrl+b"):
            self.run({"ctrl+z": "Undo", "ctrl+b": "Bold"}[keys])


class SmallWriter(SmallOffice):
    """A text in lines of 60 letters, all of which are as wide. `ends` are the two ends of what is selected: a paragraph, and the letters before that place. With a narrow `page`, the lines go on behind the side bar. `headings` are the numbers of the paragraphs that are headings."""

    page, headings = PAGE, ()

    def __init__(self, *paragraphs):
        super().__init__()
        self.text, self.ends, self.sought, self.last_sought = paragraphs, [[0, 0], [0, 0]], None, ""
        self.lines = [(n, first) for n, text in enumerate(paragraphs) for first in range(0, max(1, len(text)), IN_LINE)]

    def bold(self):
        """The bold letters of each paragraph that has some."""
        return {n: "".join(text[i] for i in range(len(text)) if (n, i, "Bold") in self.looks) for n, text in enumerate(self.text) if any(where[0] == n for where in self.looks)}

    def between(self):
        (n, i), (m, k) = sorted(self.ends)
        return [(p, j) for p in range(n, m + 1) for j in range(i if p == n else 0, k if p == m else len(self.text[p]))]

    def box(self, n, i):
        left, top = PAGE[0] + 20 + (i % IN_LINE - self.left) * LETTER, PAGE[1] + 10 + (self.lines.index((n, i - i % IN_LINE)) - self.top) * LINE
        return [left, top, left + LETTER, top + LINE - 4]

    def look(self, **_):
        out, (begin, end) = super().look(), sorted(self.ends)
        if self.sought is not None:
            out["tools"].append({"bar": "Find", "index": 0, "name": "Find Values", "role": "text", "on": True, "box": [80, 1000, 300, 1020], "text": self.sought})
        words = "".join(self.text[n][i] for n, i in self.between())
        return out | {"title": "Text.docx - LibreOffice Writer", "app": "swriter", "open": ["Text.docx"], "chosen": {"from": begin, "to": end, "words": words, "page": 1, "cells": "", "things": []}}

    def place(self, block=None, letters=(), find=(), **_):
        boxes = {str(n): [*self.box(n, 0)[:2], self.box(n, 0)[0] + min(IN_LINE, len(text)) * LETTER, self.box(n, max(0, len(text) - 1))[3]] for n, text in enumerate(self.text)}
        out = {"page": self.page, "count": len(self.text), "tables": [], "shown": {n: box for n, box in boxes.items() if box[3] > PAGE[1] and box[1] < PAGE[3]}}
        out["found"] = {name: [n for n, text in enumerate(self.text) if name.casefold() in text.casefold()] for name in find}
        return out | ({"text": self.text[block], "heading": max((n for n in self.headings if n <= block), default=None), "letters": [self.box(block, i) if 0 <= i < len(self.text[block]) else None for i in letters]} if block is not None else {})

    def click(self, command):
        (x, y), count = command["at"], command.get("count", 1)
        if self.menus or not (PAGE[0] < x < PAGE[2] and PAGE[1] < y < PAGE[3]):
            super().click(command)
        elif command["button"] == "right":
            self.menus = [("cell",)]
        else:
            n, i = self.nearest(x, y)
            some = re.finditer({1: "", 2: r"\w+", 3: r"[^.!?]+[.!?]*\s*"}[count], self.text[n])
            begin, end = (i, i) if count == 1 else next((m.span() for m in some if m.start() <= i <= m.end()), (i, i))
            self.ends = [[n, begin], [n, end]]

    def nearest(self, x, y):
        assert self.page[0] < x < self.page[2], "this is behind the side bar"
        n, first = self.lines[min(max(0, (y - PAGE[1] - 10) // LINE + self.top), len(self.lines) - 1)]
        return [n, min(max(first, first + self.left + round((x - PAGE[0] - 20) / LETTER)), first + IN_LINE, len(self.text[n]))]

    def release(self, _):
        begin = self.nearest(*self.begin)
        assert self.ends[0] == self.ends[1] or not min(self.ends) <= begin <= max(self.ends), "this would move the words"
        self.ends = [begin, self.nearest(*self.pointer)]

    def write(self, command):
        assert self.sought is not None, "this would replace the words"
        self.sought = command["text"]

    def press(self, keys):
        n, i = self.ends[1]
        if keys == "ctrl+f":
            self.sought = "".join(self.text[p][j] for p, j in self.between()) or self.last_sought
        elif self.sought is not None and keys in ("enter", "shift+enter"):
            found = [[p, m.start()] for p, text in enumerate(self.text) for m in re.finditer(re.escape(self.sought.casefold()), text.casefold())]
            if found:
                p, first = next((where for where in found if where >= max(self.ends)), found[0]) if keys == "enter" else next((where for where in found[::-1] if where < min(self.ends)), found[-1])
                line = self.lines.index((p, first - first % IN_LINE))
                self.ends, self.top = [[p, first], [p, first + len(self.sought)]], self.top if self.top <= line < self.top + 29 else max(0, line - 9)
                if not self.page[0] < self.box(p, first)[0] < self.page[2] - len(self.sought) * LETTER:
                    self.left = max(0, first % IN_LINE - 20)
        elif self.sought is not None and keys == "escape":
            self.last_sought, self.sought = self.sought, None
        elif keys == "home":
            self.ends = [[n, i - i % IN_LINE]] * 2
        elif keys == "ctrl+up":
            self.ends = [[n if i else max(0, n - 1), 0]] * 2
        elif keys == "ctrl+down":
            self.ends = [[min(n + 1, len(self.text) - 1), 0]] * 2
        elif keys == "ctrl+end":
            self.ends = [[len(self.text) - 1, len(self.text[-1])]] * 2
        elif keys in ("end", "shift+end"):
            end = [n, min(i - i % IN_LINE + IN_LINE, len(self.text[n]))]
            self.ends = [self.ends[0] if keys == "shift+end" else end, end]
        elif keys == "ctrl+shift+down":
            n += i == len(self.text[n])
            self.ends = [self.ends[0], [n, len(self.text[n])]]
        elif keys == "ctrl+shift+up":
            self.ends = [self.ends[0], [n if i else max(0, n - 1), 0]]
        elif keys == "shift+left":
            self.ends = [self.ends[0], [n, i - 1] if i else [n - 1, len(self.text[n - 1])]]
        else:
            super().press(keys)

    def cells(self):
        return self.between()


class SmallTerminal:
    """A shell in a window that can be `hidden` or not open yet. Each command takes as many looks as `slow` says, and the editor knows only one file."""

    def __init__(self, hidden=False, there=True, slow=0):
        self.desktop, self.there, self.front, self.slow = self, there, there and not hidden, slow
        self.shown, self.typed, self.commands, self.lines, self.reader, self.busy = ["$ "], "", [], ["milk"], "", 0

    def screen(self):
        pixels = np.zeros((270, 480, 3), np.uint8)
        pixels[75:175, 75:225] = [*crc32(str([self.front, self.shown, self.typed, self.lines, self.reader]).encode()).to_bytes(4, "big")[:3]]
        return SimpleNamespace(pixels=pixels)

    def button(self, program):
        return [12, 450, 58, 494]

    def look(self, **_):
        self.busy = max(0, self.busy - 1)
        text = "\n".join(self.lines + self.shown[-1:] if self.reader else self.shown) + self.typed
        there = {"front": self.front, "box": [230, 30, 1020, 560], "text": text, "reader": self.reader or ("unzip" if self.busy else "")}
        return {"windows": [], "menus": [], "bar": [], "tools": [], "side": [], "title": "", "app": None, "chosen": {}, "undo": [], "front": False, "open": [], "manager": None, "terminal": there if self.there else None}

    def act(self, command):
        kind = command["type"]
        if kind == "computer.click" and command["at"][0] < 70 and 440 < command["at"][1] < 500 or command.get("keys") == ["ctrl", "alt", "t"]:
            self.there = self.front = True
        elif kind == "computer.text":
            assert self.front and not self.busy, "nobody reads this"
            self.typed += command["text"]
        elif kind in ("computer.press", "computer.hotkey"):
            getattr(self, "edit" if self.reader else "run")(command.get("key") or "+".join(command["keys"]))

    def run(self, key):
        assert key == "enter" and not self.busy
        self.commands.append(self.typed)
        self.shown, self.reader, self.busy = [*self.shown[:-1], f"$ {self.typed}", "$ "], "nano" if self.typed.startswith("nano ") else "", self.slow
        self.typed = ""

    def edit(self, key):
        if key == "enter" and self.shown[-1] == "File Name to Write: list.txt":
            self.shown[-1] = f"[ Wrote {len(self.lines)} lines ]"
        elif key == "enter":
            self.lines, self.typed = [self.typed, *self.lines], ""
        elif key == "ctrl+o":
            self.shown[-1] = "File Name to Write: list.txt"
        elif key == "ctrl+x":
            self.shown[-1], self.reader = "$ ", ""
