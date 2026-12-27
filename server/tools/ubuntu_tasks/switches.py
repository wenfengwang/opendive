"""What can be asked for in the settings of the computer and in those of the web browser.

switches.json holds everything there that can be switched or chosen, with the keys that change and what they change to. A program found it by
clicking on all of it (the computer) and by asking the pages themselves (the browser). `daily` names the open models that hold a switch to be
of daily use, and `left_out` says why there are no tasks with it.

A place is {"kind": "switch", "says"}, and a value is one of the options. The goal says for every key what it is afterwards.
"""

import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

Row = dict[str, Any]
ON = {"on": "is on", "off": "is off"}
# These change how the mouse or the screen works, so nothing else can be asked for with them, and nobody begins with them.
LAST = ("Primary Button", "Zoom")
WHERE = {"settings": "in the settings of the computer", "nautilus": "in the file manager", "browser": "in the settings of the web browser"}
# The size of the icons belongs to only one of the two views, and the second of each other pair is grayed out while the first one is off.
APART = ({"Show files as", "Size of the icons"}, {"Search", "Files"}, {"File History", "File History Duration"}, {"Show Volumes and Devices", "Include Unmounted Volumes"}, {"Show Volumes and Devices", "Include Network Volumes"})
SORT = "Sort the folder "


@dataclass(frozen=True)
class Switch:
    app: str
    page: str
    name: str
    options: dict[str, Row]
    at: str
    group: str = ""
    about: str = ""
    behind: str = ""
    default: str = ""
    also: Row = field(default_factory=dict)
    more: int = 0
    daily: tuple[str, ...] = ()
    left_out: str = ""

    @property
    def id(self) -> str:
        return f"{self.page}: {self.name}"

    @property
    def keys(self) -> set[str]:
        return {key for option in self.options.values() for key in option}

    @property
    def weight(self) -> float:
        return 3.0 if len(self.daily) > 1 else 1.0

    @property
    def place(self) -> Row:
        inside = "".join(f", “{part}”" for part in (self.group, self.behind) if part and part != self.name)
        return {"kind": "switch", "says": f"{WHERE.get(self.at) or WHERE[self.app]}, page “{self.page}”{inside}: “{self.name}”"}

    @property
    def clicks(self) -> int:
        """From the page on: to what lies behind a button, a click on a switch or two on a choice, and `more` for what takes several of them."""
        return bool(self.behind) + (1 if "on" in self.options else 2) + self.more

    def does(self, value: str) -> str:
        return ON.get(value) or f"is set to “{value}”"

    def now(self, known: Row) -> str:
        """The option that these settings amount to, or the one that holds when nobody has touched them."""
        return next((name for name, keys in self.options.items() if all(known.get(k) == v for k, v in keys.items())), self.default)


SWITCHES = [Switch(**row | {"daily": tuple(row.get("daily", ()))}) for row in json.loads((Path(__file__).parent / "switches.json").read_text(encoding="utf-8"))]
BY_ID = {(s.app, s.id): s for s in SWITCHES}
# The settings write this down themselves as soon as the page with the looks is opened.
LIGHT = BY_ID["settings", "Appearance: Style"].options["Light"]
# What the web browser goes by as long as it has nothing written down.
UNTOUCHED = {key: value for s in SWITCHES if s.app == "browser" for key, value in s.options[s.default].items()}


def pick(rng: random.Random, app: str, count: int) -> tuple[list[tuple[Switch, str]], Row]:
    """Some switches with what they are to be, and what has to be set at the start for that to be a change."""
    some = [s for s in SWITCHES if s.app == app and s.daily and not s.left_out and (count == 1 or s.name not in LAST)]
    picked: list[tuple[Switch, str]] = []
    start: Row = {}
    while len(picked) < count:
        # Several things are asked for on one page more often than not.
        near = [s for s in some if picked and s.page == picked[-1][0].page]
        among = near if near and rng.random() < 0.6 else some
        s = rng.choices(among, [x.weight for x in among])[0]
        some = [x for x in some if not x.keys & s.keys and {x.name, s.name} not in APART]
        now = rng.choice([o for o in s.options if o != s.default]) if s.name not in LAST and rng.random() < 0.45 else s.default
        if now != s.default:
            start |= s.options[now]
        picked.append((s, rng.choice([o for o in s.options if o != now])))
        if not some:
            break
    return picked, start


def begin(rng: random.Random, picked: list[tuple[Switch, str]], other: Callable[[], str]) -> dict[str, tuple[Row, int, bool]]:
    """All ways to begin, how many steps lead from there to the first switch, and whether it is in sight. `other` names a file to work on in the meantime."""
    s = picked[0][0]
    if s.app == "browser":
        pages = sorted({x.at for x in SWITCHES if x.app == s.app and x.at != s.at})
        return {"shown": ({"browser": s.at}, 0, True), "elsewhere": ({"browser": rng.choice(pages)}, 1, False), "far": ({"browser": "about:blank"}, 3, False), "nothing": ({}, 4, False), "behind": ({"open": [{"file": other(), "at": {}}]}, 4, False)}
    if s.at == "nautilus":
        folder = s.name.removeprefix(SORT) if s.name.startswith(SORT) else ""
        others = [f for f in ("", "Documents", "Downloads", "Pictures") if f != folder]
        # The preferences are behind a menu and have a window of their own.
        more = 2 if s.page.startswith("Preferences") else 0
        away = more + 1 + bool(folder)
        ways = {"shown": ({"folder": folder or rng.choice(["", *others])}, more, not more and not s.behind), "nothing": ({}, away, False), "behind": ({"open": [{"file": other(), "at": {}}]}, away, False)}
        return ways | ({"elsewhere": ({"folder": rng.choice(others)}, away - 1, False)} if folder else {})
    pages = sorted({x.at for x in SWITCHES if x.app == s.app and x.at not in (s.at, "nautilus")})
    return {"shown": ({"panel": s.at}, 0, not s.behind), "elsewhere": ({"panel": rng.choice(pages)}, 1, False), "nothing": ({}, 2, False), "behind": ({"open": [{"file": other(), "at": {}}]}, 2, False)}


def between(picked: list[tuple[Switch, str]]) -> int:
    """How many steps lead from each switch to the next one."""
    return sum(1 + (a.at != b.at) if a.behind or a.at != b.at else 0 for (a, _), (b, _) in zip(picked, picked[1:]))


def goal(picked: list[tuple[Switch, str]]) -> Row:
    return {f"setting {key}": value for s, option in picked for key, value in s.options[option].items()}
