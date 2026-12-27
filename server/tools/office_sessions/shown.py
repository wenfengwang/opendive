"""Tasks that are about what LibreOffice shows and not only about the user's files, such as showing the grid or opening the window for the margins.

At the start, the pictures, shapes or charts named in `things` are selected. The goal of a task that changes no file has `"ways": [{}]` and says what LibreOffice has to show at the end:

- `window`: the title of the window that is open
- `switch`: commands that are on or off, for example `{".uno:GridVisible": true}`
- `chosen`: what is selected, for example `{"cells": ["A4:AMJ4"]}`
"""

from pathlib import Path
from typing import Any

from desktops.desktop import Desktop
from ubuntu_tasks.desk import Started, calm

from .eyes import Eyes
from .person import dialogs

Row = dict[str, Any]
SHOWN = {"window", "switch", "chosen"}


def needed(row: Row) -> bool:
    return bool(SHOWN & {*row["goal"]}) or "things" in row["start"]


def missing(goal: Row, look: Row, on: Row) -> list[str]:
    """What LibreOffice does not show yet. `on` says of each command whether it is on."""
    windows = [] if goal.get("window") in (None, *(w["title"] for w in dialogs(look))) else [f"window {goal['window']}"]
    switches = [f"switch {command}" for command, wanted in goal.get("switch", {}).items() if on.get(command) is not wanted]
    return windows + switches + [f"chosen {name}" for name, value in goal.get("chosen", {}).items() if look["chosen"].get(name) != value]


class Shown(Started):
    def __init__(self, desktop: Desktop, row: Row, worlds: str | Path):
        super().__init__(desktop, row, worlds)
        if things := row["start"].get("things"):
            with Eyes(desktop) as eyes:
                eyes.ask("choose", things=things)
            calm(desktop)

    def look(self) -> Row:
        # Reading the files takes the keyboard away from LibreOffice, and then it no longer says what is selected.
        goal = self.row["goal"]
        with Eyes(self.desktop) as eyes:
            now = eyes.look()
            on = eyes.ask("switches", commands=[*goal["switch"]])["on"] if "switch" in goal and now["app"] else {}
        found, left = super().look(), missing(goal, now, on)
        return found | {"done": found["done"] and not left, "missing": found["missing"] + left}
