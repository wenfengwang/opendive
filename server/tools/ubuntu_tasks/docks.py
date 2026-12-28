"""Gives every task a dock of its own. If an icon has the same place in all recordings, a model learns the place and not what the icon looks like."""

import json
import random
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from closed_loop.apps import Ubuntu
from desktops import dock
from desktops.desktop import Desktop

PROGRAMS = {
    "browser": "google-chrome.desktop", "browsing": "google-chrome.desktop", "files": "org.gnome.Nautilus.desktop", "settings": "gnome-control-center.desktop", "terminal": "org.gnome.Terminal.desktop",
    "scalc": "libreoffice-calc.desktop", "simpress": "libreoffice-impress.desktop", "swriter": "libreoffice-writer.desktop",
}
# What the desktop for training has in its dock by itself.
USUAL = ["google-chrome.desktop", "org.gnome.Nautilus.desktop", "libreoffice-calc.desktop", "libreoffice-impress.desktop", "libreoffice-writer.desktop", "gnome-control-center.desktop", "org.gnome.Terminal.desktop"]
Row = dict[str, Any]


def needed(value: Any) -> Iterator[str]:
    """The programs of a task and of everything that is asked for in it."""
    if isinstance(value, dict):
        if value.get("app") in PROGRAMS:
            yield PROGRAMS[value["app"]]
        if "the file manager" in str(value.get("function", "")):
            yield PROGRAMS["files"]
        value = [*value.values()]
    if isinstance(value, list):
        for each in value:
            yield from needed(each)


def with_dock(row: Row, called: Mapping[str, str], seed: int) -> Row:
    """Both tasks of a pair get the same dock, because only the screen of the program may tell them apart. For a task of desktop_programs, `dock` says by what chance its dock is drawn once its program is open."""
    chance = f"{seed}/{min(row['id'], row.get('pair', row['id']))}/dock"
    if "program" in row:
        return row | {"dock": chance}
    rng = random.Random(chance)
    return row | {"start": row["start"] | {"dock": dock.draw(called, rng, sorted({*needed(row)}))}}


def write(tasks: Path, out: Path, seed: int) -> None:
    with Desktop(Ubuntu(for_training=True)) as desktop:
        called = dock.programs(desktop)
    rows = [with_dock(json.loads(line), called, seed) for line in tasks.read_text(encoding="utf-8").splitlines()]
    out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
