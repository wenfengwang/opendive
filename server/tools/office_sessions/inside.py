"""Runs inside the Ubuntu desktop, for eyes.py: says what LibreOffice shows and where, one line of JSON for each line of JSON.

    {"ask": "look"}                         windows, open menus, tool bars and what is selected, and what stands in the terminal
    {"ask": "place", "at": {...}}           where a cell, a paragraph or a slide is on the screen, and which part of the file is
    {"ask": "files"}                        what the window of the file manager shows
    {"ask": "icons"}                        the files that lie on the desktop itself
    {"ask": "entry", "heading": "", "name": ""}    the cell below this heading in the row that begins with this name
    {"ask": "headed", "title": "", "headings": "Name, City"}    whether these are in the first row of the table in this file, also while a dialog is in front
    {"ask": "taken", "cell": [1, 3], "text": "Off"}    what LibreOffice makes of these letters when they are typed into this cell
    {"ask": "catalog"}                      the menus, tool bars and shortcuts as LibreOffice's own configuration has them
    {"ask": "dress", "box": [...], "zoom": 80, "side": true}    the place and size of the window, the zoom and the side bar, before a recording begins
    {"ask": "choose", "things": ["Image1"]}  selects pictures, shapes or charts by their names or their numbers, before a recording begins
    {"ask": "arrange", "icons": {"guests.xlsx": [900, 400]}}    puts files to other places on the desktop, before a recording begins
    {"ask": "decks"}                        the buttons that open the parts of the side bar
    {"ask": "menus"}                        the names of all entries of the menus
    {"ask": "switches", "commands": [".uno:GridVisible"]}    whether these commands are on
    {"ask": "focus", "title": ...}          gives a window the keyboard back, which saving copies takes away

Positions come from the accessibility interface, all others from UNO. Only `dress`, `choose`, `arrange` and `focus` change anything. LibreOffice crashes when a second process
asks for its accessible parts after a list of colors has closed, so this one stays for as long as the desktop does.
"""

import json
import os
import re
import signal
import subprocess
import sys
import time
import traceback
from contextlib import suppress
from pathlib import Path

import gi
import uno

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

PIPE = "opendive-tasks"
FILE_MANAGER, TERMINAL, ICONS = "org.gnome.Nautilus", "gnome-terminal-server", "gjs"
FAR = -100000
LIMIT_SECONDS = 45
# The desktop counts places without the dock and the bar at the top. How far the middle of an icon can be from any point of its place in the grid. The mark for a line break in front of the ending of a name.
MARGINS, CELL, BREAK = (70, 27), 80, "\u200b"
ARRANGED_SECONDS = 10
STATE_SECONDS = 0.4
TRIES = 3
BY_VALUE = 3
AS_TEXT = 256
KINDS = {"com.sun.star.sheet.SpreadsheetDocument": "scalc", "com.sun.star.text.TextDocument": "swriter", "com.sun.star.presentation.PresentationDocument": "simpress"}
STATES = {"on": Atspi.StateType.ENABLED, "shown": Atspi.StateType.SHOWING, "checked": Atspi.StateType.CHECKED, "selected": Atspi.StateType.SELECTED, "focused": Atspi.StateType.FOCUSED,
          "expanded": Atspi.StateType.EXPANDED, "active": Atspi.StateType.ACTIVE, "modal": Atspi.StateType.MODAL}
WIDGETS = {"push button", "toggle button", "check box", "radio button", "text", "password text", "spin button", "combo box", "page tab", "table cell", "list item", "tree item", "menu item", "check menu item", "radio menu item",
           "icon", "label", "link", "slider", "color chooser", "drawing area", "table column header", "list box", "canvas"}
FIELDS = {"text", "password text", "spin button", "combo box", "toggle button", "push button", "drawing area"}
CLOSED = {"menu bar", "document spreadsheet", "document text", "document presentation", "document frame", "tool bar", "scroll bar", "ruler", "status bar", "table"}


def kids(node, most=400):
    """What is below, without what has just closed."""
    out = []
    try:
        for i in range(min(node.get_child_count(), most)):
            child = node.get_child_at_index(i)
            if child is not None and alive(child):
                out.append(child)
    except GLib.Error:
        pass
    return out


def alive(node):
    try:
        return bool(node.get_role_name()) and node.get_state_set() is not None and node.get_child_count() >= 0
    except GLib.Error:
        return False


def states(node):
    held = node.get_state_set()
    return {name for name, state in STATES.items() if held.contains(state)}


def box(node, down=0):
    r = Atspi.Component.get_extents(node, Atspi.CoordType.SCREEN)
    return None if r.x < FAR or r.width <= 1 or r.height <= 1 else [r.x, r.y + down, r.x + r.width, r.y + r.height + down]


def words(node):
    try:
        return Atspi.Text.get_text(node, 0, Atspi.Text.get_character_count(node))
    except Exception:
        return None


def all_chosen(node):
    """Whether the whole text of a field is selected."""
    try:
        end = Atspi.Text.get_character_count(node)
        some = Atspi.Text.get_selection(node, 0) if end and Atspi.Text.get_n_selections(node) else None
        return bool(some) and sorted((some.start_offset, some.end_offset)) == [0, end]
    except Exception:
        return False


def caret(node):
    """Whether the cursor stands in this line."""
    try:
        return node.get_role_name() == "paragraph" and Atspi.Text.get_caret_offset(node) >= 0
    except GLib.Error:
        return False


def called(node):
    """The words next to a field."""
    if name := node.get_name():
        return name
    try:
        for relation in node.get_relation_set():
            if relation.get_relation_type() == Atspi.RelationType.LABELLED_BY:
                return " ".join(relation.get_target(i).get_name() for i in range(relation.get_n_targets()))
    except Exception:
        pass
    return ""


def found(node, roles, depth, skip=CLOSED):
    """What is below with one of these roles and on the screen, the nearest things first."""
    level = [node]
    for _ in range(depth):
        below = []
        for one in level:
            for child in kids(one):
                role = child.get_role_name()
                if role in roles and "shown" in states(child) and box(child):
                    yield child
                elif role not in skip:
                    below.append(child)
        level = below


def first(node, roles, depth, skip=CLOSED):
    return next(found(node, roles, depth, skip), None)


class Office:
    def __init__(self):
        Atspi.init()
        self.desktop = Atspi.get_desktop(0)
        self.context = None
        self.last = ""

    def app(self, name="soffice"):
        return next((child for child in kids(self.desktop) if child.get_name() == name), None)

    def window(self, name):
        """The window of a program, the one at the front if there are several."""
        app = self.app(name)
        some = [w for w in kids(app) if w.get_role_name() == "frame" and "shown" in states(w)] if app else []
        return next((w for w in some if "active" in states(w)), some[-1] if some else None)

    def uno(self):
        if self.context is None:
            local = uno.getComponentContext()
            resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
            self.context = resolver.resolve(f"uno:pipe,name={PIPE};urp;StarOffice.ComponentContext")
        return self.context

    def make(self, name):
        return self.uno().ServiceManager.createInstanceWithContext(name, self.uno())

    def docs(self):
        """The files that are open. While a list of colors is open, LibreOffice names none of them as the current one."""
        parts, some = self.make("com.sun.star.frame.Desktop").Components.createEnumeration(), []
        while parts.hasMoreElements():
            part = parts.nextElement()
            # The list of macros counts as a file without any of this.
            try:
                if part.UndoManager is not None and part.CurrentController is not None and isinstance(part.Title, str):
                    some.append(part)
            except Exception:
                continue
        return some

    def doc(self, title=""):
        """The file in the window with this title."""
        some = self.docs()
        return next((part for part in some if title.startswith(part.Title)), some[0] if some else None)

    def fresh(self):
        """Forgets what the accessibility interface has said before."""
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)
        self.desktop.clear_cache()
        for name in ("soffice", FILE_MANAGER, TERMINAL, ICONS):
            if app := self.app(name):
                app.clear_cache()

    def windows(self):
        app = self.app()
        return [w for w in kids(app) if "shown" in states(w)] if app else []

    def frame(self):
        """The window with the file, how far down its contents are drawn from where they say they are, and its contents."""
        # While a list of colors or borders is open, no window is active, so the one that was active before counts.
        frames = [w for w in self.windows() if of_file(w)]
        frame = next((w for w in frames if "active" in states(w)), next((w for w in frames if w.get_name() == self.last), frames[-1] if frames else None))
        if frame is None:
            return None, 0, None
        self.last = frame.get_name()
        for panel in (inner for outer in kids(frame) for inner in kids(outer)):
            for root in kids(panel):
                if root.get_role_name() == "root pane":
                    return frame, box(panel)[1] - box(root)[1], root
        return None, 0, None


def of_file(window):
    """Whether this window shows a file. The one that asks what a chart should be like calls itself a frame too."""
    return window.get_role_name() == "frame" and " - LibreOffice " in window.get_name()


office = None


def menu_items(menu):
    out = []
    for item in kids(menu):
        role = item.get_role_name()
        if role == "separator":
            continue
        held = states(item)
        if "shown" in held and (where := box(item)):
            out.append({"name": item.get_name(), "box": where, "more": role == "menu", **{k: True for k in ("on", "checked", "selected") if k in held}})
    return out


def opened(menu):
    """The menus that are open from this one on, each with its entries."""
    out, now = [], menu
    while now is not None:
        entries = menu_items(now)
        if not entries:
            break
        out.append(entries)
        now = next((item for item in kids(now) if item.get_role_name() == "menu" and "selected" in states(item)), None)
    return out


def menus(windows, frame):
    """The menu bar and all open menus, the outermost first."""
    bar = first(frame, {"menu bar"}, 6, CLOSED - {"menu bar"})
    top, chain = [], []
    if bar is not None:
        for menu in kids(bar):
            held = states(menu)
            top.append({"name": menu.get_name(), "box": box(menu), **({"selected": True} if "selected" in held else {})})
            if "selected" in held and not chain:
                chain = opened(menu)
    for window in windows:
        if window.get_role_name() == "window" and (menu := next((c for c in kids(window) if c.get_role_name() == "menu"), None)):
            chain = opened(menu)
    return top, chain


def widgets(node, down=0, under="", out=None, depth=0, within=None):
    """Everything in a dialog or a pop-up that a person could use or read. `cut` are lines of a list that are only partly in view."""
    out = [] if out is None else out
    for child in kids(node):
        role, held = child.get_role_name(), states(child)
        if "shown" not in held or role in ("separator", "scroll bar"):
            continue
        name = child.get_name()
        if role in WIDGETS and (where := box(child, down)):
            one = {"role": role, "name": called(child) if role in FIELDS else name, "box": where, "about": child.get_description() or "", "under": under, **{k: True for k in ("on", "checked", "selected", "focused", "expanded") if k in held}}
            if role == "table cell" and within and not (within[1] <= where[1] + 2 and where[3] <= within[3] + 2):
                one["cut"] = True
            if role in ("text", "spin button", "password text"):
                one["text"] = words(child)
                if all_chosen(child):
                    one["all"] = True
            if role in FIELDS and not one["name"]:
                one["name"] = beside(out, where)
            out.append(one)
        if role not in ("text", "spin button", "drawing area") and depth < 24:
            widgets(child, down, name if role in ("panel", "page tab", "frame", "table", "tree table", "list") and name else under, out, depth + 1, box(child, down) if role in ("table", "tree table") else within)
    return out


def beside(before, where):
    """The label to the left of a field that has no name."""
    left = [o for o in before if o["role"] == "label" and o["name"] and o["box"][2] <= where[0] + 4 and o["box"][1] < where[3] and where[1] < o["box"][3]]
    return max(left, key=lambda o: o["box"][2])["name"] if left else ""


def tools(root, down):
    """The buttons of all tool bars. `index` counts all buttons of a bar, also those that are not shown."""
    out = []
    panes = [root]
    for _ in range(3):
        panes = [c for p in panes for c in kids(p) if c.get_role_name() in ("panel", "tool bar")]
        for bar in [p for p in panes if p.get_role_name() == "tool bar"]:
            name = bar.get_name()
            for index, item in enumerate(kids(bar)):
                held, where = states(item), box(item, down)
                if where and "shown" in held:
                    one = {"bar": name, "index": index, "name": item.get_name(), "role": item.get_role_name(), "box": where, **{k: True for k in ("on", "checked") if k in held}}
                    if one["role"] == "panel" and (field := first(item, {"text"}, 8, set())):
                        one |= {"text": words(field), "box": box(field), "focused": "focused" in states(field), "all": all_chosen(field)}
                        arrow = first(item, {"toggle button"}, 8, set())
                        one["arrow"] = box(arrow) if arrow else None
                    out.append(one)
        panes = [p for p in panes if p.get_role_name() != "tool bar"]
    return out


def column(i):
    return (column(i // 26 - 1) if i >= 26 else "") + chr(65 + i % 26)


def range_name(a):
    return f"{column(a.StartColumn)}{a.StartRow + 1}:{column(a.EndColumn)}{a.EndRow + 1}"


def blocks(doc):
    return [b for b in doc.Text]


def spot(doc, at):
    """Where a position of the text is, as [number of the paragraph, letters before it]. In a table it is [name of the table, cell]."""
    if at.TextTable is not None and at.Cell is not None:
        return [at.TextTable.Name, at.Cell.CellName]
    text = doc.Text
    for n, block in enumerate(blocks(doc)):
        if not block.supportsService("com.sun.star.text.Paragraph"):
            continue
        try:
            if text.compareRegionStarts(block.Start, at) >= 0 and text.compareRegionStarts(at, block.End) >= 0:
                cursor = text.createTextCursorByRange(block.Start)
                cursor.gotoRange(at.Start, True)
                return [n, len(cursor.String)]
        except Exception:
            return None
    return None


def drawn(now):
    """The names of the pictures, shapes and charts that are selected."""
    if now is None:
        return []
    if hasattr(now, "getByIndex") and "Shape" in getattr(now, "ImplementationName", ""):
        return [now.getByIndex(i).Name for i in range(now.Count)]
    return [now.Name] if getattr(now, "ImplementationName", "") in ("SwXTextGraphicObject", "SwXTextFrame", "SwXTextEmbeddedObject") else []


def chosen(doc, kind):
    """What is selected, in the words of ubuntu_tasks."""
    view = doc.CurrentController
    if kind == "scalc" and not hasattr(view, "ActiveSheet"):
        # Nothing can be selected in the picture of the printed pages.
        return {"sheet": None, "cells": [], "seen": [0, 0, 0, 0], "editing": False, "things": []}
    if kind == "scalc":
        sheet, now = view.ActiveSheet, doc.CurrentSelection
        ranges = [range_name(a) for a in now.RangeAddresses] if hasattr(now, "RangeAddresses") else [range_name(now.RangeAddress)] if hasattr(now, "RangeAddress") else []
        # Its last column and its last row can be seen as a whole. `seen` ends with the first ones that cannot.
        seen = view.VisibleRange
        return {"sheet": sheet.Name, "cells": ranges, "seen": [seen.StartColumn, seen.StartRow, seen.EndColumn + 1, seen.EndRow + 1], "editing": False, "things": drawn(now)}
    if kind == "swriter":
        cursor = getattr(view, "ViewCursor", None)
        now = doc.CurrentSelection
        if things := drawn(now):
            return {"from": None, "to": None, "words": "", "page": None, "cells": "", "things": things}
        parts = [now.getByIndex(i) for i in range(now.Count)] if now is not None and hasattr(now, "getByIndex") else []
        parts = [part for part in parts if hasattr(part, "String")]
        words = parts[0].String if parts else ""
        try:
            return {"from": spot(doc, cursor.Start), "to": spot(doc, cursor.End), "words": words, "page": cursor.getPage(), "cells": now.getRangeName() if hasattr(now, "getRangeName") else "", "things": []}
        except Exception:
            return {"from": None, "to": None, "words": words, "page": None, "cells": "", "things": []}
    now = doc.CurrentSelection
    try:
        page = view.CurrentPage
    except Exception:
        page = None
    pages = [doc.DrawPages[i] for i in range(doc.DrawPages.Count)]
    shapes, inside = [], None
    if page is not None and now is not None and hasattr(now, "Count") and hasattr(now, "getByIndex") and hasattr(now, "ImplementationName") and "Shape" in now.ImplementationName:
        shapes = [next((k for k in range(page.Count) if page[k] == now.getByIndex(i)), None) for i in range(now.Count)]
    elif now is not None and hasattr(now, "String"):
        inside = now.String
    return {"slide": next((n for n, p in enumerate(pages) if p == page), None), "slides": len(pages), "shapes": shapes, "inside": inside}


def reader():
    """The program that gets what is typed into the terminal. While the shell waits for a command, there is none."""
    known = {}
    for path in Path("/proc").glob("[0-9]*/stat"):
        with suppress(OSError):
            name, _, rest = path.read_text().partition("(")[2].rpartition(") ")
            parent, _, _, _, reads = map(int, rest.split()[1:6])
            known[int(path.parent.name)] = (name, parent, reads)
    shell, reads = next(((pid, reads) for pid, (_, parent, reads) in known.items() if known.get(parent, ("",))[0] == TERMINAL[:15]), (0, -1))
    return "" if reads == shell else known.get(reads, ("something",))[0]


def look(ask):
    folder, terminal = office.window(FILE_MANAGER), office.window(TERMINAL)
    windows = office.windows()
    frame, down, root = office.frame()
    out = {"windows": [], "menus": [], "bar": [], "tools": [], "side": [], "title": "", "app": None, "chosen": {}, "undo": [], "edge": 0, "front": False, "open": [], "t": time.monotonic()}
    out["manager"] = {"title": folder.get_name(), "front": "active" in states(folder)} if folder else None
    out["terminal"] = {"front": "active" in states(terminal), "box": box(terminal), "text": words(first(terminal, {"terminal"}, 10)) or "", "reader": reader()} if terminal else None
    if frame is None:
        if any(of_file(w) for w in windows):
            raise RuntimeError("the window is just being drawn")
        return out
    docs = office.docs()
    out["open"] = [doc.Title for doc in docs]
    out["bar"], out["menus"] = menus(windows, frame)
    for window in windows:
        role = window.get_role_name()
        if window == frame or role == "window" and any(c.get_role_name() == "menu" for c in kids(window)):
            continue
        if of_file(window):
            out["windows"].append({"role": "frame", "title": window.get_name(), "box": box(window)})
            continue
        out["windows"].append({"role": "dialog" if role == "frame" else role, "title": window.get_name(), "box": box(window), "modal": "modal" in states(window), "items": widgets(window)})
    out["title"], out["frame"] = frame.get_name(), box(frame)
    out["front"] = bool(out["menus"]) or any("active" in states(w) for w in windows)
    if folder and out["manager"]["front"]:
        if out["front"]:
            raise RuntimeError("another window is just coming to the front")
        return out
    if ask.get("tools", True):
        out["tools"] = tools(root, down)
        deck = first(root, {"viewport"}, 14, CLOSED - {"tool bar"} | {"document presentation"}) if ask.get("side", True) else None
        # The side bar can be narrower than what is in it, and then another part of the window covers the rest.
        edge = box(deck)[2] if deck else 0
        out["side"] = [i for i in widgets(deck) if i["box"][2] <= edge] if deck else []
        out["edge"] = edge
    doc = next((doc for doc in docs if out["title"].startswith(doc.Title)), docs[0])
    kind = next(name for service, name in KINDS.items() if doc.supportsService(service))
    out["app"] = kind
    out["chosen"] = chosen(doc, kind)
    if kind == "simpress":
        page = first(root, {"document presentation"}, 8, CLOSED - {"document presentation"})
        out["chosen"]["writing"] = page is not None and any(caret(line) for shape in kids(page) for line in kids(shape))
        out["chosen"]["cell"] = next((n for shape in (kids(page) if page is not None else ()) if shape.get_role_name() == "table" for n, cell in enumerate(kids(shape)) if any(caret(line) for line in kids(cell))), None)
    # In a cell that is being written in, two buttons take the place of others. A shape that is being drawn has its own button pressed.
    out["busy"] = any(t["name"] in ("Accept", "Cancel") and t.get("on") or t["bar"] == "Drawing" and t.get("checked") and t["name"] != "Select" for t in out["tools"])
    undo = doc.UndoManager
    out["undo"] = list(undo.getAllUndoActionTitles())[:3] + [len(undo.getAllUndoActionTitles())]
    return out


def tabs(root, down):
    """The names of the sheets on their tabs."""
    strip = first(root, {"page tab list"}, 7)
    return {tab.get_name(): box(tab, down) for tab in kids(strip) if "shown" in states(tab)} if strip else {}


def cell_box(table, row, col, down):
    cell = Atspi.Table.get_accessible_at(table, row, col)
    return box(cell, down) if cell else None


def split(name):
    letters, number = re.fullmatch(r"([A-Z]*)(\d*)", name).groups()
    col = 0
    for c in letters:
        col = col * 26 + ord(c) - 64
    return col - 1, int(number or 0) - 1


ANCHOR = "\ufffc"
NUMBERS = 8
TEXT = {"paragraph", "heading", "table", "list item", "header", "footer", "footnote", "endnote", "comment", "link", "text"}


def thing(parts, name, down):
    """Where the picture, the shape or the chart with this name is, if it is on the screen. In a text it is inside of its paragraph most of the time."""
    some = (one for part in parts for one in (part, *(kids(part) if part.get_role_name() in ("paragraph", "heading", "list item") else ())))
    return next((where for one in some if one.get_role_name() not in TEXT and one.get_name() == name and (where := box(one, down))), None)


LOWEST_HEADING = 40


def in_sheet(at, doc, root, down):
    """Where cells are. Rows and columns that always stay in view, `fixed` says how many, have panes of their own. Only the last pane moves with the wheel."""
    view = doc.CurrentController
    sheet = view.ActiveSheet
    shown = sorted([r.StartColumn, r.StartRow, r.EndColumn, r.EndRow] for r in (view.getByIndex(i).VisibleRange for i in range(view.Count)))
    # SplitColumn and SplitRow are wrong once the wheel has been turned.
    fixed = [shown[0][k + 2] + 1 if view.hasFrozenPanes() and len({r[k] for r in shown}) > 1 else 0 for k in (0, 1)]
    out = {"tabs": tabs(root, down), "names": list(doc.Sheets.ElementNames), "active": sheet.Name, "fixed": fixed}
    panes = sorted(((box(p, down), kids(p)[0]) for p in found(root, {"document spreadsheet"}, 6, CLOSED - {"document spreadsheet"})), key=lambda p: p[0][:2])
    out["seen"], out["grid"] = [*shown[-1][:2], shown[-1][2] + 1, shown[-1][3] + 1], panes[-1][0]
    left, top = panes[0][0][:2]
    size = lambda lines, n, side: int(getattr(lines.getByIndex(n), side) * 96 / 2540 * view.ZoomValue / 100) * lines.getByIndex(n).IsVisible
    if new := len(panes) < len(shown):
        # The interface for screen readers knows nothing about panes that have been frozen since the file was opened. There is a line of one point between them.
        left, top = (edge - sum(size(lines, n, side) for n in range(count)) - bool(count) for edge, lines, side, count in ((left, sheet.Columns, "Width", fixed[0]), (top, sheet.Rows, "Height", fixed[1])))
    out["heads"] = [top - 18, top - 4]
    out["numbers"] = [left - 24, left - 6]
    end = sheet.createCursor()
    end.gotoEndOfUsedArea(False)
    out["used"] = [end.RangeAddress.EndColumn, end.RangeAddress.EndRow]
    if "run" in at:
        # Whether a key that goes on to the last full cell stops at the end of these.
        col, begin, stop = at["run"]
        values = [v[0] != "" for v in sheet.getCellRangeByPosition(col, begin, col, stop + 1).getDataArray()] if stop <= end.RangeAddress.EndRow else [False]
        out["run"] = all(values[:-1]) and len(values) > 1 and not values[-1]
        out["filled"] = sum(values[: stop - begin + 1])
        # How many full cells follow, such as one with the total.
        after = [v[0] != "" for v in sheet.getCellRangeByPosition(col, stop + 1, col, stop + 3).getDataArray()]
        out["beyond"] = after.index(False) if False in after else None
    if "find" in at:
        rows = sheet.getCellRangeByPosition(0, 0, *out["used"]).getDataArray()
        out["found"] = {name: [[c, r] for r, row in enumerate(rows) for c, value in enumerate(row) if name.casefold() in str(value).casefold()][:20] for name in at["find"]}
    if "thing" in at:
        out["thing"] = thing([part for pane in found(root, {"document spreadsheet"}, 6, CLOSED - {"document spreadsheet"}) for part in kids(pane)[1:]], at["thing"], down)
    if "heading" in at:
        col, name = at["heading"]
        held = sheet.getCellRangeByPosition(col, 0, col, min(end.RangeAddress.EndRow, LOWEST_HEADING)).getDataArray()
        out["heading"] = next((n for n, (value,) in enumerate(held) if str(value).strip() == name.strip()), None)
    for name in at.get("cells", ()):
        col, row = split(name)
        table = next((table for (a, b, c, d), (_, table) in zip(shown[-len(panes) :], panes) if a <= col <= c and b <= row <= d), None)
        where = cell_box(table, row, col, down) if table else None
        if new and not where and (col < fixed[0] or shown[-1][0] <= col <= shown[-1][2]) and (row < fixed[1] or shown[-1][1] <= row <= shown[-1][3]):
            where = cell_box(panes[-1][1], max(row, shown[-1][1]), max(col, shown[-1][0]), down)
            for n, begin, k, lines, side in ((col, left, 0, sheet.Columns, "Width"), (row, top, 1, sheet.Rows, "Height")):
                if n < fixed[k]:
                    where[k] = begin + sum(size(lines, i, side) for i in range(n))
                    where[k + 2] = where[k] + size(lines, n, side)
        out.setdefault("cells", {})[name] = where
    return out


def letters_box(paragraph, start, end, down):
    r = Atspi.Text.get_range_extents(paragraph, start, end, Atspi.CoordType.SCREEN)
    return [r.x, r.y + down, r.x + r.width, r.y + r.height + down]


def first_row(paragraph, down):
    """Where the letters of the first row of a paragraph on a slide are. The box of the paragraph begins at the left edge of its frame, also when the text is centered."""
    if not (said := words(paragraph) or "").strip():
        return box(paragraph, down)
    lead = len(said) - len(said.lstrip())
    where = lambda i: letters_box(paragraph, i, i + 1, down)
    begin, low, high = where(lead), lead, len(said.rstrip()) - 1
    while low < high:
        half = (low + high + 1) // 2
        low, high = (half, high) if abs(where(half)[1] - begin[1]) < (begin[3] - begin[1]) / 2 else (low, half - 1)
    end = where(low)
    return [min(begin[0], end[0]), begin[1], max(begin[2], end[2]), begin[3]]


def in_text(at, doc, root, down):
    """The paragraphs and tables of the text that are on the screen, by their number. `letters` asks for places inside one of them."""
    pane = first(root, {"document text"}, 6, CLOSED - {"document text"})
    page, parts, every = box(pane, down), [], [*blocks(doc)]
    texts = [b.String if b.supportsService("com.sun.star.text.Paragraph") else None for b in every]
    whole, tables = [text for text in texts if text], any(a is None and b is None for a, b in zip(texts, texts[1:]))
    ends = lambda said, least, most: any(least <= len(said) - len(text) <= most and said.endswith(text) for text in whole)
    for part in kids(pane):
        role = part.get_role_name()
        if role not in ("paragraph", "heading", "table", "list item"):
            continue
        # A comment or a picture between the letters counts as a letter only here.
        said = None if role == "table" else (words(part) or "").replace(ANCHOR, "")
        before = parts[-1][1] if parts else ""
        # What goes on on the next page is there twice, each time with its own words or rows. A number in front is no part of the paragraph.
        if parts and (said is None and before is None and not tables or said and before and not ends(before, 0, NUMBERS) and ends(before + said, 0, min(NUMBERS, len(before) - 1))):
            parts[-1][0].append(part)
            parts[-1][1] = before and before + said
        else:
            parts.append([[part], said])
    fits = lambda i, k: (texts[k + i] is None) == (parts[i][1] is None) and (texts[k + i] is None or parts[i][1].endswith(texts[k + i]) or texts[k + i].endswith(parts[i][1]) or texts[k + i].startswith(parts[i][1]))
    best = max(range(max(1, len(texts) - len(parts) + 1)), key=lambda k: sum(fits(i, k) for i in range(min(len(parts), len(texts) - k))))
    shown = {}
    for i, (some, said) in enumerate(parts):
        if best + i < len(texts) and fits(i, best) and (boxes := [where for part in some if (where := box(part, down))]):
            where = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
            if said and len(said) < len(texts[best + i]):
                # The rest of it is on a page that is not in view.
                where[1:4:2] = (min(where[1], page[1] - 1), where[3]) if texts[best + i].endswith(said) else (where[1], max(where[3], page[3] + 1))
            shown[best + i] = (some, said, where)
    out = {"page": page, "count": len(texts), "shown": {n: where for n, (_, _, where) in shown.items()}, "tables": [n for n, text in enumerate(texts) if text is None]}
    if "thing" in at:
        out["thing"] = thing(kids(pane), at["thing"], down)
    if "comment" in at and at["block"] in shown:
        # Its words are nowhere, so the first one of a paragraph is taken.
        out["comment"] = next((where for part in shown[at["block"]][0] for one in kids(part) if one.get_role_name() == "comment" and (where := box(one, down))), None)
    n = at.get("block")
    if n is not None:
        out["text"] = texts[n]
        out["heading"] = next((k for k in range(n, -1, -1) if texts[k] and every[k].OutlineLevel), None)
    if "find" in at:
        out["found"] = {name: [n for n, text in enumerate(texts) if text and name.casefold() in text.casefold()] for name in at["find"]}
    if n in shown and shown[n][1] is not None:
        some, said, _ = shown[n]
        lead = len(said) - len(texts[n]) if said.endswith(texts[n]) or texts[n].endswith(said) else 0
        marks = at.get("letters", [0, len(texts[n])])
        there = [(part, i) for part in some for i, letter in enumerate(words(part) or "") if letter != ANCHOR]
        letter = lambda i: letters_box(there[lead + i][0], there[lead + i][1], there[lead + i][1] + 1, down) if 0 <= lead + i < len(there) else None
        out["letters"] = [letter(i) if i < len(texts[n]) else None for i in marks]
        out["last"] = letter(len(texts[n]) - 1) if texts[n] else None
        out["lead"] = lead
    if "cells" in at and n in shown:
        out["cells"] = {cell.get_name(): box(cell, down) for part in shown[n][0] for cell in kids(part) if cell.get_name() in at["cells"]}
    return out


def in_slides(at, doc, root, down):
    page = doc.CurrentController.CurrentPage
    out = {"now": page.Number - 1, "count": doc.DrawPages.Count, "slides": {}, "shapes": []}
    panel = first(root, {"document frame"}, 8, CLOSED - {"document frame"})
    if panel is not None:
        out["panel"] = box(panel, down)
        # Only the slides that can be seen are there, each with its name, or with its number if it has none.
        some = kids(panel)
        names = [{doc.DrawPages[i].Name.strip(), f"Slide {i + 1}"} for i in range(out["count"])]
        fit = lambda k: sum(slide.get_name().strip() in names[k + i] for i, slide in enumerate(some)) + sum(100 for i, slide in enumerate(some) if k + i == out["now"] and "selected" in states(slide))
        first_one = max(range(max(1, out["count"] - len(some) + 1)), key=fit)
        for n, slide in enumerate(some, first_one):
            if "shown" in states(slide):
                out["slides"][n] = box(slide, down)
    pane = first(root, {"document presentation"}, 8, CLOSED - {"document presentation"})
    if pane is not None:
        out["page"] = box(pane, down)
        there = [(shape, [line for line in kids(shape) if line.get_role_name() == "paragraph"]) for shape in kids(pane)[1:]]
        if len(there) != page.Count:
            # What lies beside the slide is missing here, so only the boxes with a text can be told apart.
            said = lambda text: " ".join((text or "").split())
            holds = [said(getattr(page[k], "String", "")) for k in range(page.Count)]
            written = [(said(" ".join(words(line) or "" for line in lines)), shape, lines) for shape, lines in there]
            alike = [[(shape, lines) for text, shape, lines in written if text == own] if own else [] for own in holds]
            there = [some[n] if (n := holds[:k].count(holds[k])) < len(some) else None for k, some in enumerate(alike)]
        for number, one in enumerate(there):
            if one is None:
                out["shapes"].append(None)
                continue
            shape, lines = one
            if at.get("cell") and at["shape"] == number:
                out["cell"] = box(kids(shape)[at["cell"][0] * page[number].Model.ColumnCount + at["cell"][1]], down)
            out["shapes"].append({"name": shape.get_name(), "box": box(shape, down), "lines": [{"box": first_row(line, down), "text": words(line)} for line in lines]})
            if at.get("words") and at["shape"] == number:
                full = [line for line in lines if (words(line) or "").strip()][at["line"]]
                begin = words(full).index(at["words"])
                (left, top, _, _), (_, _, right, bottom) = (letters_box(full, i, i + 1, down) for i in (begin, begin + len(at["words"]) - 1))
                out["letters"] = [left, top, right, bottom]
    return out


def place(ask):
    frame, down, root = office.frame()
    doc = office.doc(frame.get_name())
    kind = next(name for service, name in KINDS.items() if doc.supportsService(service))
    return {"scalc": in_sheet, "swriter": in_text, "simpress": in_slides}[kind](ask.get("at", {}), doc, root, down)


def files(ask):
    window = office.window(FILE_MANAGER)
    return {"items": widgets(window), "box": box(window)} if window else {"items": [], "box": None}


def icons(ask):
    window, out, picture = office.window(ICONS), {}, None
    for one in widgets(window) if window else []:
        if one["role"] == "icon":
            picture = one["box"]
        elif one["role"] == "label" and picture:
            out[one["name"].replace(BREAK, "")], picture = {"picture": picture, "name": one["box"]}, None
    return out


def arrange(ask):
    """Each file gets the place in the grid of the desktop that has this point in it. The desktop asks for the places again once something happens to a file."""
    paths = {name: Path("/home/user/Desktop") / name for name in ask["icons"]}
    for name, (x, y) in ask["icons"].items():
        subprocess.run(["gio", "set", "-t", "string", paths[name], "metadata::nautilus-icon-position", f"{x - MARGINS[0]},{y - MARGINS[1]}"], check=True, stdout=subprocess.DEVNULL)
    end = time.monotonic() + ARRANGED_SECONDS
    while True:
        for path in paths.values():
            os.utime(path)
        for _ in range(10):
            time.sleep(0.1)
            office.fresh()
            now = icons(ask)
            if all(name in now and max(abs(sum(now[name]["picture"][side::2]) / 2 - at[side]) for side in (0, 1)) < CELL for name, at in ask["icons"].items()):
                return {}
        if time.monotonic() > end:
            raise RuntimeError(f"the icons do not go to their places: {now}")


def entry(ask):
    for sheet in office.doc(office.frame()[0].get_name()).Sheets:
        end = sheet.createCursor()
        end.gotoEndOfUsedArea(False)
        rows = sheet.getCellRangeByPosition(0, 0, end.RangeAddress.EndColumn, end.RangeAddress.EndRow).getDataArray()
        top = next((n for n, row in enumerate(rows) if ask["heading"] in row), len(rows))
        for n, row in enumerate(rows[top + 1 :], top + 1):
            if row[0] == ask["name"] or isinstance(row[0], float) and sheet.getCellByPosition(0, n).String == ask["name"]:
                col = rows[top].index(ask["heading"])
                return {"sheet": sheet.Name, "cells": f"{column(col)}{n + 1}", "holds": sheet.getCellByPosition(col, n).String}
    return {}


def taken(ask):
    """What LibreOffice makes of some words that are typed into a cell: it leaves them as they are in a cell for text, and adds the rest of another entry of the column that begins with them."""
    doc = office.doc(office.frame()[0].get_name())
    sheet, (column, row) = doc.CurrentController.ActiveSheet, ask["cell"]
    end = sheet.createCursor()
    end.gotoEndOfUsedArea(False)
    held = [value for value, in sheet.getCellRangeByPosition(column, 0, column, end.RangeAddress.EndRow).getDataArray()]
    return {
        "as it is": bool(doc.NumberFormats.getByKey(sheet.getCellByPosition(column, row).NumberFormat).Type & AS_TEXT),
        "more": next((x[len(ask["text"]) :] for x in held if isinstance(x, str) and len(x) > len(ask["text"]) and x.casefold().startswith(ask["text"].casefold())), ""),
    }


def headed(ask):
    """Whether these headings are in the first row of what is selected, or of the table around it."""
    doc = office.doc(ask["title"])
    sheet, area = doc.CurrentController.ActiveSheet, doc.CurrentSelection
    area = sheet.createCursorByRange(area.getByIndex(0) if area.supportsService("com.sun.star.sheet.SheetCellRanges") else area)
    if area.Rows.Count == 1 or area.Rows.Count == sheet.Rows.Count:
        area.collapseToCurrentRegion()
    first = [str(x) for x in area.getDataArray()[0]]
    return {"headed": ", ".join(first) == ask["headings"]}


def dress(ask):
    doc = office.doc(office.frame()[0].get_name())
    view = doc.CurrentController
    if ask.get("box"):
        window = view.Frame.ContainerWindow
        window.IsMaximized = False
        time.sleep(0.5)
        window.setPosSize(*ask["box"], 15)
    if ask.get("side") is not None:
        side = view.Sidebar
        side.setVisible(ask["side"])
        if ask["side"] and not any(side.Decks.getByName(name).isActive() for name in side.Decks.ElementNames):
            side.showDecks(True)
    if ask.get("zoom"):
        settings = view.ViewSettings if hasattr(view, "ViewSettings") else view
        settings.ZoomType = BY_VALUE
        settings.ZoomValue = ask["zoom"]
    return {}


def choose(ask):
    """Selects pictures, shapes or charts by their names, on the sheet or the slide that is shown."""
    doc = office.doc(office.frame()[0].get_name())
    view = doc.CurrentController
    for held in (getattr(doc, name, None) for name in ("GraphicObjects", "TextFrames", "EmbeddedObjects")):
        if held is not None and len(ask["things"]) == 1 and held.hasByName(ask["things"][0]):
            return {"done": view.select(held.getByName(ask["things"][0]))}
    page = view.ActiveSheet.DrawPage if hasattr(view, "ActiveSheet") else view.CurrentPage if hasattr(view, "CurrentPage") else doc.DrawPage
    some = office.make("com.sun.star.drawing.ShapeCollection")
    for i in range(page.Count):
        if page.getByIndex(i).Name in ask["things"] or i in ask["things"]:
            some.add(page.getByIndex(i))
    return {"done": view.select(some), "count": some.Count}


def decks(ask):
    """The buttons at the edge of the side bar, which open its parts. Each is alone on a tool bar with its name."""
    root = office.frame()[2]
    out = {}
    for bar in found(root, {"tool bar"}, 14, CLOSED - {"tool bar"} | {"document presentation"}):
        below = kids(bar)
        if len(below) == 1 and below[0].get_description() == bar.get_name() and (button := first(below[0], {"toggle button"}, 2, set())):
            out[bar.get_name()] = {"box": box(button), "on": bool({"checked", "pressed"} & states(button))}
    return {"decks": out}


def focus(ask):
    office.doc(ask["title"]).CurrentController.Frame.ComponentWindow.setFocus()
    return {}


def props(some):
    return {p.Name: p.Value for p in some}


def entries(container):
    out = []
    for i in range(container.getCount()):
        p = props(container.getByIndex(i))
        one = {"command": p.get("CommandURL") or "", "label": p.get("Label") or "", "type": p.get("Type", 0), "visible": p.get("IsVisible", True)}
        if p.get("ItemDescriptorContainer") is not None:
            one["items"] = entries(p["ItemDescriptorContainer"])
        out.append(one)
    return out


def commands(items):
    return [c for item in items for c in (item["command"], *commands(item.get("items", ())))]


def catalog(ask):
    supplier = office.make("com.sun.star.ui.ModuleUIConfigurationManagerSupplier")
    described = office.make("com.sun.star.frame.UICommandDescription")
    states = office.make("com.sun.star.ui.WindowStateConfiguration")
    out = {}
    for service, app in KINDS.items():
        manager = supplier.getUIConfigurationManager(service)
        elements = {}
        for kind in (1, 2, 3):
            for info in manager.getUIElementsInfo(kind):
                url = props(info)["ResourceURL"]
                try:
                    state = props(states.getByName(service).getByName(url)) if kind == 3 else {}
                    elements[url.removeprefix("private:resource/")] = {"name": state.get("UIName", ""), "shown": state.get("Visible", False), "items": entries(manager.getSettings(url, False))}
                except Exception:
                    continue
        names, labels = described.getByName(service), {}
        for command in {*names.getElementNames(), *(c for element in elements.values() for c in commands(element["items"]))}:
            try:
                labels[command] = {k: v for k, v in props(names.getByName(command)).items() if k in ("Label", "PopupLabel", "TooltipLabel") and v}
            except Exception:
                continue
        keys = []
        for shortcuts in (manager.getShortCutManager(), office.make("com.sun.star.ui.GlobalAcceleratorConfiguration")):
            keys += [[k.KeyCode, k.Modifiers, shortcuts.getCommandByKeyEvent(k)] for k in shortcuts.getAllKeyEvents()]
        out[app] = {"elements": elements, "labels": labels, "keys": keys}
    return out


def entries_shown(ask):
    """The names of all entries of the menus, also of those that have not been opened yet."""
    tree = lambda menu: [[item.get_name(), tree(item)] if item.get_role_name() == "menu" else [item.get_name()] for item in kids(menu) if item.get_role_name() != "separator"]
    return {"menus": tree(first(office.frame()[0], {"menu bar"}, 6, CLOSED - {"menu bar"}))}


def switches(ask):
    """Whether each of these commands is on: true, false, or null for one that is no switch or has nothing to work on."""
    import unohelper
    from com.sun.star.frame import XStatusListener

    heard, out, urls = [], {}, office.make("com.sun.star.util.URLTransformer")

    class Ear(unohelper.Base, XStatusListener):
        def statusChanged(self, event):
            heard.append(event.State)

        def disposing(self, _):
            pass

    for command in ask["commands"]:
        _, url = urls.parseStrict(uno.createUnoStruct("com.sun.star.util.URL", Complete=command))
        way, ear = office.doc().CurrentController.Frame.queryDispatch(url, "", 0), Ear()
        heard.clear()
        if way:
            way.addStatusListener(ear, url)
            end = time.monotonic() + STATE_SECONDS
            while not heard and time.monotonic() < end:
                time.sleep(0.02)
            way.removeStatusListener(ear, url)
        out[command] = heard[-1] if heard and isinstance(heard[-1], bool) else None
    return {"on": out}


def answer(ask):
    # What has just closed ends the first try.
    for left in reversed(range(TRIES)):
        try:
            office.fresh()
            return {"look": look, "place": place, "files": files, "icons": icons, "arrange": arrange, "entry": entry, "headed": headed, "taken": taken, "catalog": catalog, "dress": dress, "choose": choose, "decks": decks, "focus": focus, "menus": entries_shown, "switches": switches}[ask["ask"]](ask)
        except Exception as problem:
            if not left:
                return {"error": f"{type(problem).__name__}: {problem}", "trace": traceback.format_exc()[-1500:]}
            time.sleep(0.15)


def main():
    global office
    office = Office()
    for line in sys.stdin:
        signal.alarm(LIMIT_SECONDS)
        print(json.dumps(answer(json.loads(line)), ensure_ascii=False), flush=True)
        signal.alarm(0)


if __name__ == "__main__":
    main()
