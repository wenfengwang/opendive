"""Sets a program up the way it is when the user starts to speak, and says afterwards what is different.

    stage = Stage(desktop, eyes, programs, starts)
    stage.begin(row)         the files and settings of row["start"], the program with its window where row["view"] says
    stage.shuffle(row, rng)  for a recording: other programs in the dock, in another order
    stage.end() -> changes   saves what is open, closes the program and compares everything that has been written down with a program that was only opened

A folder of starts has for each of them the files of the user (`home`, `settings`), how the program is started (`start.json`) and what it writes
down although nobody has done anything (`idle.json`). If a program shows something at every start, such as a tip, `greets` has the steps that close it.
`beside` has the commands of programs without a window that it needs, such as one that takes the letters that are sent.

`row["also"]` is a second window of the program that is open in front of the first one: its command and its place.
"""

import ast
import json
import random
import re
import time
from contextlib import suppress
from pathlib import Path

from desktops import dock
from desktops.desktop import Desktop

from .eyes import Eyes, Row, calm
from .person import Person, Stuck, hurry
from .steps import OPEN, docked, find, front, label

OPENS_SECONDS = 40.0
# How the desktop looks when the request comes: the window is in front, another one lies over it, it is hidden, or the program has not been started.
VIEWS = {"front": 0.7, "covered": 0.12, "hidden": 0.08, "closed": 0.1}
FULL = 0.5
SMALLEST, SCREEN = (900, 640), (70, 27, 1920, 1080)
OTHERS = (["nautilus", "/home/user/Documents"], ["gedit"], ["totem"], ["eog"])
DOCK = "setting org/gnome/shell favorite-apps"


def place(rng: random.Random, full: float = FULL) -> Row:
    """Where a window is: over the whole screen, or anywhere in any size."""
    if rng.random() < full:
        return {"full": True}
    left, top, right, bottom = SCREEN
    wide, high = rng.randint(SMALLEST[0], right - left - 40), rng.randint(SMALLEST[1], bottom - top - 40)
    return {"full": False, "box": [rng.randint(left, right - wide), rng.randint(top, bottom - high), wide, high]}


def differ(before: Row, after: Row, usual: Row = {}) -> Row:
    return {k: [before.get(k, usual.get(k)), after.get(k, usual.get(k))] for k in {**before, **after} if before.get(k) != after.get(k)}


def added(before: list[Row], now: list[Row]) -> list[Row]:
    """The windows that were not there. An old one may have another title or another place by now, and a small one may have closed."""
    left = [w for w in now if w["role"] != "tool tip"]
    for old in before:
        same = next((w for w in left if w["app"] == old["app"] and (w["title"] == old["title"] or w["box"] == old["box"])), None)
        if same:
            left.remove(same)
    return left


class Stage:
    def __init__(self, desktop: Desktop, eyes: Eyes, starts: Path, within: str = "/starts"):
        self.desktop, self.eyes, self.starts, self.within = desktop, eyes, starts, within
        self.usual = eyes.ask("usual")["usual"]

    def windows(self) -> list[Row]:
        return self.eyes.look()["windows"]

    def open(self, command: list[str]) -> None:
        before = self.windows()
        self.eyes.ask("launch", command=command)
        end = time.monotonic() + OPENS_SECONDS
        while not added(before, self.windows()):
            if time.monotonic() > end:
                raise TimeoutError(f"{command[0]} has opened no window")
            time.sleep(0.1)
        calm(self.desktop, 0.6, 12.0)

    def put(self, where: Row) -> None:
        self.eyes.ask("fill") if where["full"] else self.eyes.ask("put", box=where["box"])
        calm(self.desktop, 0.4)

    def begin(self, row: Row) -> None:
        self.start = json.loads((self.starts / row["start"] / "start.json").read_text(encoding="utf-8"))
        self.eyes.ask("again", at=f"{self.within}/{row['start']}")
        self.order: list[str] = []
        self.cover, self.saves = row["cover"]["command"][0] if "cover" in row else None, row.get("saves", self.start.get("saves", ()))
        for command in self.start.get("beside", ()):
            self.eyes.ask("launch", command=command)
        view, where = row.get("view", "front"), row.get("place", {"full": False})
        if view == "closed":
            calm(self.desktop, 0.4)
            return
        self.open(row.get("command") or self.start["command"])
        if greets := self.start.get("greets"):
            person = Person(self.eyes, random.Random(row["start"]))
            with suppress(Stuck):
                hurry(self.desktop, person, person.task({"steps": greets}))
        if where["full"] or "box" in where:
            self.put(where)
        if "also" in row:
            self.open(row["also"]["command"])
            self.put(row["also"]["place"])
        if view == "hidden":
            self.eyes.ask("hide")
        elif view == "covered":
            self.open([*row["cover"]["command"]])
            self.put(row["cover"]["place"])
        calm(self.desktop, 0.5)

    def shuffle(self, row: Row, rng: random.Random) -> None:
        """What the steps click on keeps a place in the dock. A program that is open without one gets none, and one that is still closed is only to be found in the list of all programs. So then nothing comes into the dock that is not usually there, as `meant` has asked about no other."""
        running = [program for program, icon in dock.icons(self.desktop).items() if not icon.own]
        among = ast.literal_eval(self.usual[DOCK]) if row.get("view") == "closed" else {*dock.programs(self.desktop)} - {*running}
        # The row's own `dock` is what the order is drawn from, and no program.
        needed = docked([*row.values()]) - {OPEN}
        self.order = dock.shuffle(self.desktop, rng, needed, among, max(1, len(running)))

    def save(self) -> None:
        """What is open is written down by the one who checks, with the keys of the program."""
        for keys in self.saves:
            self.desktop.act({"type": "computer.text", "text": keys[5:]} if keys.startswith("text:") else {"type": "computer.hotkey", "keys": keys.split("+")})
            calm(self.desktop, 0.4, 5.0)

    def stands(self, look: Row) -> bool:
        """Whether a setting stands in the program itself as it should. `look` has the steps that lead to it (`path`), the thing that it is set with (`control`) and how that has to be (`want`): `ticked`, what it `says`, or its `value`."""
        person, path, control, want = Person(self.eyes, random.Random(0)), look["path"], look["control"], look["want"]
        found = lambda now: next((i for i in front(now)[1] if i["role"] == control["role"] and "says" in want and want["says"] in (label(i), i.get("text"))), None) or find(now, control)
        item, opened = found(person.now), 0
        try:
            for one, then in zip(path, [*path[1:], control]) if item is None else ():
                hurry(self.desktop, person, person.step(one, then))
                opened += 1
        except Stuck:
            return False
        calm(self.desktop, 0.3, 3.0)
        item = found(self.eyes.look())
        for _ in range(opened):
            hurry(self.desktop, person, person.step({"keys": "escape"}))
        got = {"ticked": bool(item.get("checked") or item.get("pressed")), "says": (label(item), item.get("text")), "value": item.get("value")} if item else {}
        return bool(item) and all(value in got[name] if name == "says" else got[name] == value for name, value in want.items())

    def end(self) -> Row:
        self.save()
        self.left = self.eyes.ask("close", seconds=self.start.get("closes", 4))["left"]
        kept = self.eyes.ask("keep")["kept"]
        if self.order and kept.get(DOCK) == str(self.order):
            del kept[DOCK]
        idle = json.loads((self.starts / self.start["name"] / "idle.json").read_text(encoding="utf-8"))
        changed = {k: v for k, v in differ(idle["kept"], kept, self.usual).items() if k not in idle["moving"]}
        for name in self.eyes.ask("noise", names=[*changed])["noise"]:
            del changed[name]
        return {k: v for k, v in changed.items() if not (self.cover and re.search(rf"\b{self.cover}\b", k))}


def idle(stage: Stage, name: str, rows: list[Row]) -> Row:
    """What is written down when the program is only opened and closed again, in each of these views, and which of that is another one each time."""
    kept = []
    for row in rows:
        stage.begin(row | {"start": name})
        stage.save()
        stage.eyes.ask("close", seconds=stage.start.get("closes", 4))
        kept.append(stage.eyes.ask("keep")["kept"])
    return {"kept": kept[0], "moving": sorted({k for other in kept[1:] for k in differ(kept[0], other)})}
