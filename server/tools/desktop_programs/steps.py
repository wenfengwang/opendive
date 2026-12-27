"""What one step of a task needs on the screen, and where that is now.

A step is a row such as {"do": "click", "role": "menu item", "name": "Delete"}. These say which thing it is about, and all that are given have to fit:

    role    its kind, or a list of kinds
    name    its whole name
    has     words that are in its name, or a list of them
    like    a pattern for its name
    under   words in the name of something that it is in, or a list of them
    window  words in the title of its window. Without this it is on the window in front.
    popup   nothing but a place on the open menu, in pixels from its left and upper edge, for a menu that nothing can be read from
    dialog  the same on the small window in front, or in pixels from its right and lower edge if they are negative
    n       which one, if several fit. -1 is the last one.

And these say what is done with it:

    do      click (the usual one), double, triple, right, write, press, point, drag or select, which draws over all of `words`
    words   words in the text of the thing. The click goes on the first of them, or with "after": true right behind the last one.
    write   the text. With "over": true it takes the place of what is there.
    keys    what is pressed, such as "ctrl+s"
    at      where on the thing, in pixels from its left and upper edge, or from the right and lower edge if they are negative
    off     the same, always from its left and upper edge, so that it can lie beside the thing
    of      the kind of the thing around it that `at` is about, such as the card that has a name on it
    to      another step. The thing is dragged to the thing of that one.
    among   the kind of the rows of a long list that has it further down, where it cannot be found before
    unless  another step. If the thing of that one can be seen already, this step is left out.
    dock    a program that is opened from the dock, by the name of its desktop file, or "running" for the one that is open and has no place of its own there
    gone    the step is over when the window is no longer there, nor any other whose title fits this pattern
    undo    with false the step cannot be taken back, such as a click that sends a letter
    what    how the thing is called in the notes, if its own name says too little
"""

import re
from collections.abc import Iterable
from typing import Any

from .eyes import Box, Row

# Less of a thing than this cannot be hit.
SMALLEST = 6
OPEN = "running"
# These lie above their windows and take the clicks.
POPUPS = ("popup menu", "menu", "window", "list", "list box", "unknown")
MENU = ("menu", "menu item", "check menu item", "radio menu item", "separator")


def docked(row: Any) -> set[str]:
    """What all steps in here click on in the dock."""
    parts = row.values() if isinstance(row, dict) else row if isinstance(row, list | tuple) else ()
    return {row["dock"]}.union(*map(docked, parts)) if isinstance(row, dict) and "dock" in row else set().union(*map(docked, parts))


def front(look: Row) -> tuple[Row | None, list[Row]]:
    """The window that takes the clicks now, and what can be used on it. An open menu or bubble comes before the window it belongs to."""
    windows = [w for w in look["windows"] if w["role"] != "tool tip"]
    if not windows:
        return None, []
    popups = [w for w in windows if w["role"] in POPUPS and w["items"]]
    window = popups[-1] if popups else next((w for w in reversed(windows) if w["active"]), windows[-1])
    top = max((i["layer"] for i in window["items"]), default=0)
    return window, [i for i in window["items"] if i["layer"] == top]


def seen(item: Row) -> Box | None:
    """The part of a thing that is in view, if that is enough to click on it."""
    part, whole = item.get("seen", item["box"]), item["box"]
    if not part or min(part[2] - part[0], part[3] - part[1]) < SMALLEST:
        return None
    share = (part[2] - part[0]) * (part[3] - part[1]) / ((whole[2] - whole[0]) * (whole[3] - whole[1]))
    return part if share > 0.6 or min(part[2] - part[0], part[3] - part[1]) > 24 else None


def label(item: Row) -> str:
    return item["name"] or item.get("about", "") or item.get("near", "")


def some(value: str | Iterable[str] | None) -> list[str]:
    return [] if value is None else [value] if isinstance(value, str) else [*value]


def fits(step: Row, window: Row, item: Row) -> bool:
    name = label(item)
    return (
        ("role" not in step or item["role"] in some(step["role"]))
        and ("name" not in step or name == step["name"])
        and all(words in name for words in some(step.get("has")))
        and ("like" not in step or bool(re.search(step["like"], name)))
        and all(any(words in above for above in item["under"]) for words in some(step.get("under")))
    )


def above(look: Row, words: str) -> tuple[Row | None, list[Row]]:
    """The last window with these words in its title, and what can be used on it."""
    window = next((w for w in reversed(look["windows"]) if words in w["title"]), None)
    top = max((i["layer"] for i in window["items"]), default=0) if window else 0
    return window, [i for i in window["items"] if i["layer"] == top] if window else []


def find(look: Row, step: Row) -> Row | None:
    """The thing that a step is about, in view or not."""
    if "popup" in step:
        x, y = step["popup"]
        return next(({"role": "menu item", "name": step.get("what", ""), "box": [b[0] + x - 30, b[1] + y - 8, b[0] + x + 30, b[1] + y + 8], "under": [], "layer": 1, "on": True} for b in reversed(look.get("popups", ())) if b[0] + x < b[2] and b[1] + y < b[3]), None)
    if "dialog" in step:
        x, y = step["dialog"]
        return next(({"role": "push button", "name": step.get("what", ""), "box": [(b[0] if x >= 0 else b[2]) + x - 22, (b[1] if y >= 0 else b[3]) + y - 8, (b[0] if x >= 0 else b[2]) + x + 22, (b[1] if y >= 0 else b[3]) + y + 8], "under": [], "layer": 1, "on": True} for b in reversed(look.get("dialogs", ()))), None)
    window, items = above(look, step["window"]) if "window" in step else front(look)
    good = [i for i in items if fits(step, window, i)] if window else []
    while window and not good and items and all(i["role"] in MENU for i in items):
        # A menu stays open below the one that belongs to one of its entries.
        items = [i for i in window["items"] if i["layer"] == max((o["layer"] for o in window["items"] if o["layer"] < items[0]["layer"]), default=None)]
        good = [i for i in items if i["role"] in MENU and fits(step, window, i)]
    n = step.get("n", 0)
    item = good[n] if -len(good) <= n < len(good) else None
    if item and "of" in step:
        left, top, right, bottom = item["box"]
        round_it = [i for i in items if i["role"] == step["of"] and i["box"][0] <= left and i["box"][1] <= top and i["box"][2] >= right and i["box"][3] >= bottom]
        return round_it[-1] | {"name": label(item)} if round_it else None
    return item


def spot(item: Row, step: Row) -> Box:
    """Where to click on a thing."""
    left, top, right, bottom = seen(item) or item["box"]
    if "at" not in step and "off" not in step:
        return [left, top, right, bottom]
    whole, (x, y) = item["box"], step.get("at") or step["off"]
    x, y = whole[0] + x if x >= 0 or "off" in step else whole[2] + x, whole[1] + y if y >= 0 or "off" in step else whole[3] + y
    return [x - 2, y - 2, x + 2, y + 2]
