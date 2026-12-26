"""Where LibreOffice's commands are: in its menus, on its tool bars, in the menus of the right mouse button, and on the keyboard.

Everything comes from its own configuration, which inside.py reads.
"""

import re
from dataclasses import dataclass
from typing import Any

Row = dict[str, Any]
MENU_BAR = "menubar/menubar"
SEPARATOR = 1
# The tool bars that are there by themselves, some of them only while something is selected.
BARS = {"scalc": ("standardbar", "formatobjectbar"), "swriter": ("standardbar", "textobjectbar", "tableobjectbar", "numobjectbar"), "simpress": ("standardbar", "toolbar", "commontaskbar", "textobjectbar", "drawingobjectbar")}
POPUPS = {"scalc": ("cell", "rowheader", "colheader", "sheettab"), "swriter": ("text", "table"), "simpress": ("pagepane", "draw", "drawtext", "textbox")}
# What a menu and a tool bar call by different names although it does the same.
TWINS = {
    "scalc": (("CommonAlignLeft", "AlignLeft"), ("CommonAlignHorizontalCenter", "AlignHorizontalCenter"), ("CommonAlignRight", "AlignRight"), ("CommonAlignJustified", "AlignBlock"), ("CommonAlignTop", "AlignTop"),
              ("CommonAlignVerticalCenter", "AlignVCenter"), ("CommonAlignBottom", "AlignBottom"), ("UnderlineSingle", "Underline"), ("InsertPivotTable", "DataDataPilotRun")),
    "swriter": (("CommonAlignLeft", "LeftPara"), ("CommonAlignHorizontalCenter", "CenterPara"), ("CommonAlignRight", "RightPara"), ("CommonAlignJustified", "JustifyPara"), ("UnderlineSingle", "Underline")),
    "simpress": (("UnderlineSingle", "Underline"),),
}
# The buttons in the side bar whose names tell what they do. Others there are only called Menu, Increase or New.
SIDE = frozenset("""Bold Italic Underline UnderlineSingle Strikeout Shadowed SuperScript SubScript Color BackColor CharBackColor BackgroundColor WrapText MergeCells SplitCell SplitTable DeleteTable SelectTable
AlignLeft AlignHorizontalCenter AlignRight AlignBlock AlignTop AlignVCenter AlignBottom LeftPara CenterPara RightPara JustifyPara CellVertTop CellVertBottom NumberFormatPercent NumberFormatCurrency
CommonAlignLeft CommonAlignHorizontalCenter CommonAlignRight CommonAlignJustified CommonAlignTop CommonAlignBottom DefaultBullet DefaultNumbering RemoveBullets LineSpacing
InsertRowsBefore InsertRowsAfter InsertColumnsBefore InsertColumnsAfter DeleteRows DeleteColumns EntireRow EntireColumn EntireCell""".split())
SIDE_NAMES = {"insert rows above": "InsertRowsBefore", "insert rows below": "InsertRowsAfter", "insert columns before": "InsertColumnsBefore", "insert columns after": "InsertColumnsAfter", "delete rows": "DeleteRows",
              "delete columns": "DeleteColumns", "merge cells": "MergeCells", "split cells": "SplitCell", "split table": "SplitTable", "delete table": "DeleteTable", "select table": "SelectTable", "select row": "EntireRow", "select column": "EntireColumn"}
# A button in the configuration that LibreOffice does not make, so that the ones after it move up.
NEVER_THERE = ".uno:EmojiControl"
LISTS = {".uno:InsertTable", ".uno:CharmapControl"}
NAMED_KEYS = {1024: "down", 1025: "up", 1026: "left", 1027: "right", 1028: "home", 1029: "end", 1030: "pageup", 1031: "pagedown", 1280: "enter", 1281: "escape", 1282: "tab", 1283: "backspace", 1284: "space", 1285: "insert", 1286: "delete"}


@dataclass(frozen=True)
class Route:
    """One way to a command. `path` has the names to click one after the other in a menu, or the name of a tool bar and of its button.

    `hidden` is a button that nobody sees who has not changed the tool bars.
    """

    kind: str
    path: tuple[str, ...]
    index: int = -1
    hidden: bool = False


def plain(label: str) -> str:
    return re.sub(r"\(~\w\)|~", "", label).replace("…", "...").strip()


def label_of(item: Row, labels: Row, popup: bool = False) -> str:
    known = labels.get(item["command"], {})
    return plain(item["label"] or popup and known.get("PopupLabel") or known.get("Label", ""))


def leaves(items: list[Row], labels: Row, popup: bool = False, above: tuple[str, ...] = ()) -> list[tuple[str, tuple[str, ...]]]:
    out = []
    for item in items:
        if item["type"] == SEPARATOR or not item["command"]:
            continue
        path = (*above, label_of(item, labels, popup))
        out += leaves(item["items"], labels, popup, path) if item.get("items") else [(item["command"], path)]
    return out


def keys_of(code: int, held: int) -> str | None:
    key = chr(code - 512 + 97) if 512 <= code < 538 else chr(code - 256 + 48) if 256 <= code < 266 else f"f{code - 767}" if 768 <= code < 780 else NAMED_KEYS.get(code)
    return "+".join([*(name for bit, name in ((2, "ctrl"), (4, "alt"), (1, "shift")) if held & bit), key]) if key and not held & 8 else None


def routes(catalog: Row, app: str) -> dict[str, list[Route]]:
    known = catalog[app]
    out: dict[str, list[Route]] = {}
    add = lambda command, route: out.setdefault(command, []).append(route) if route not in out.get(command, ()) else None
    for command, path in leaves(known["elements"][MENU_BAR]["items"], known["labels"]):
        add(command, Route("menu", path))
    for bar in BARS[app]:
        element = known["elements"][f"toolbar/{bar}"]
        for index, item in enumerate(i for i in element["items"] if i["command"] != NEVER_THERE):
            if item["command"] and item["command"] not in LISTS:
                add(item["command"], Route("tool", (element["name"], label_of(item, known["labels"])), index, not item["visible"]))
    for popup in POPUPS[app]:
        if f"popupmenu/{popup}" in known["elements"]:
            for command, path in leaves(known["elements"][f"popupmenu/{popup}"]["items"], known["labels"], True):
                add(command, Route("popup", (popup, *path)))
    owner: dict[str, str] = {}
    for code, held, command in known["keys"]:
        if app == "simpress" and command.startswith(".uno:SpacePara"):
            continue
        # The desktop keeps Ctrl+Alt with an arrow for itself. The keys of the program itself come first, and hide those that are the same in all programs.
        if (keys := keys_of(code, held)) and not ("ctrl+alt" in keys and keys.split("+")[-1] in ("up", "down", "left", "right")) and owner.setdefault(keys, command) == command:
            add(command, Route("keys", (keys,)))
    for pair in TWINS[app]:
        both = [f".uno:{name}" for name in pair]
        some = dict.fromkeys(route for command in both for route in out.get(command, ()))
        out |= {command: [*some] for command in both if some}
    return out


def context(app: str, at: Row | None) -> str:
    """The menu that the right button opens on what is selected."""
    if app == "scalc":
        return "" if at is None else "cell" if "cells" in at else "colheader" if "columns" in at else "rowheader" if "rows" in at else "sheettab"
    if app == "swriter":
        return "" if at is None else "table" if "table" in at else "text"
    return "" if at is None else "pagepane" if "shape" not in at else "draw" if at.get("whole") else "drawtext"


def bars(app: str, at: Row | None) -> set[str]:
    """The tool bars that are there while this is selected."""
    more = {"table": "Table", "draw": "Line and Filling", "drawtext": "Text Formatting"}.get(context(app, at))
    return {"Standard", "Formatting"} | ({"Drawing", "Presentation"} if app == "simpress" else set()) | ({more} if more else set())


def at_hand(ways: list[Route], app: str, at: Row | None) -> set[str]:
    """The kinds of ways to a command that somebody has who sees the whole window, with this selected."""
    return {r.kind for r in ways if r.kind in ("menu", "keys") or r.kind == "tool" and not r.hidden and r.path[0] in bars(app, at) or r.kind == "popup" and r.path[0] == context(app, at)}
