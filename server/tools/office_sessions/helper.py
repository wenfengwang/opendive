"""Goes on with a task of ubuntu_tasks that somebody else has begun in LibreOffice, from whatever the desktop shows now.

    with Helper(started) as helper:
        helper.next(acted)

`started` is the desktop with the task, and `acted` are all actions so far, no matter whose. The answer is the next action, Status("finish") when the
task is done, or Status("impossible") when it knows no way on from here, with the reason in `problem`. While `acted` are the actions it has given, it goes
on with its plan. Otherwise it closes what is in the way without confirming anything, and looks at the files: what is right stays, no matter in which
order it was done, and what nobody has asked for is taken back. It gives up if that would take too many steps or too much of what is right.

It is best made before anybody begins, because it first works out for some seconds what the files are like after each step.
"""

import random
import re
import time
from base64 import b64decode
from collections.abc import Iterator, Sequence
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sd_server.native.format import Action, Click, Drag, Hover, Status
from ubuntu_tasks.compare import CELL, LINE, differences, heard, same
from ubuntu_tasks.desk import Started, inside, office, otherwise, untouched

from .eyes import Eyes, Row
from .person import Moves, Person, Stuck, corners, settle, split

PLANS = 4
MOST_UNDONE, MOST_LOST = 6, 1


class Lost(RuntimeError):
    """The files are in a state from which there is no way on."""


class Progress:
    """How much of the work on one file is done."""

    def __init__(self, started: Started, part: Row):
        self.started, self.file = started, part["file"]
        self.ways = [steps for way in part["ways"] for steps in otherwise(way)]
        self.states: dict[tuple[int, tuple[int, ...]], Row] = {}

    def state(self, way: int, some: tuple[int, ...]) -> Row:
        """What is different in the file after some of the steps, by name."""
        if (way, some) not in self.states:
            path, words = self.started.home / self.file, self.started.words
            after = office().after(path, [self.ways[way][n] for n in some])
            self.states[way, some] = {k: now for k, (_, now) in differences(heard(untouched(path), words), heard(after, words)).items()}
        return self.states[way, some]

    def prepare(self) -> None:
        """Works out all states of the usual way, which takes some seconds."""
        for size in range(len(self.ways[0]) + 1):
            for some in combinations(range(len(self.ways[0])), size):
                self.state(0, some)

    def judge(self, changed: Row) -> tuple[list[str], list[Row], Row]:
        """What is wrong in the file, by name, the steps that are left, and what is different in the end."""
        own = {name.partition(": ")[2]: both for name, both in changed.items() if name.startswith(f"{self.file}: ")}
        best: tuple[list[str], list[Row], Row] | None = None
        for way, steps in enumerate(self.ways):
            every = tuple(range(len(steps)))
            final = self.state(way, every)
            there = lambda state: all(k in own and same(k, own[k][1], v) for k, v in state.items())
            done = next(some for size in reversed(range(len(steps) + 1)) for some in combinations(every, size) if there(self.state(way, some)))
            left = [step for n, step in enumerate(steps) if n not in done]
            wrong = [k for k, (before, now) in own.items() if k not in self.state(way, done) and not (k in final and self.on_the_way(k, before, now, final, left))]
            if best is None or len(wrong) < len(best[0]):
                best = wrong, left, final
            if not wrong:
                break
        return best

    def hidden(self, left: list[Row], final: Row) -> list[str]:
        """What will come out wrong after the steps that are left, because of something that does not show yet, such as bold in a cell without words."""
        path, words = self.started.home / self.file, self.started.words
        copy = inside(self.started.desktop, "look", copy=[self.file])["copies"].get(self.file)
        if not copy or any(step.get("name") == "picture" for step in left):
            return []
        with TemporaryDirectory() as folder:
            now = Path(folder) / path.name
            now.write_bytes(b64decode(copy["file"]))
            after = office().after(now, left)
        then = {k: v for k, (_, v) in differences(heard(untouched(path), words), heard(after, words)).items()}
        return [k for k in sorted({*then, *final}) if k not in then or k not in final or not same(k, then[k], final[k])]

    @staticmethod
    def on_the_way(name: str, before: Any, now: Any, final: Row, left: list[Row]) -> bool:
        """Whether the right step still makes this right: it is only half done, or something else is in a cell that is written over."""
        if same(name, now, final[name]):
            return True
        if (cell := CELL.match(name)) and cell[3] in (None, "portions"):
            column, row = split(cell[2])
            into = [corners(step["at"]) for step in left if step.get("name") in ("value", "formula") and step["at"]["sheet"] == cell[1].removeprefix("sheet ")]
            return any(a <= column <= c and b <= row <= d for a, b, c, d in into)
        if not name.endswith(".portions"):
            return False
        letters = lambda runs: [(c, look) for kind, words, look in runs or () if kind == "Text" for c in words]
        alike = lambda one, two: [c for c, _ in one] == [c for c, _ in two]
        was, half, end = letters(before), letters(now), letters(final[name])
        return alike(was, half) and all(look in (old, new) for old, look, new in zip(was, half, end if alike(was, end) else was))


def place_of(name: str) -> Row | None:
    """Where something is that is different in a file, as far as its name says that."""
    if m := CELL.match(name):
        return {"sheet": m[1].removeprefix("sheet "), "cells": m[2]}
    if m := LINE.match(name):
        return {"sheet": m[1].removeprefix("sheet ")} | ({"rows": [int(m[2])] * 2} if m[2].isdigit() else {"columns": [m[2]] * 2})
    if m := re.match(r"text\.(\d+)\b", name):
        return {"paragraphs": [int(m[1])] * 2}
    m = re.match(r"slide (\d+)\b", name)
    return {"slide": int(m[1])} if m else None


def bring_into_view(person: Person, wrong: list[str]) -> Moves:
    """Goes to something that is wrong, unless some of it can be seen already."""
    places = [at for name in wrong if (at := place_of(name))]
    try:
        if places and not any(person.in_view(at) for at in places):
            yield from person.show(places[0])
    except (KeyError, Stuck):
        person.last = None


def rest(person: Person, started: Started, parts: list[Progress]) -> Moves:
    """The moves from here to the end of the task."""
    row = started.row
    undone = lost = stuck = 0
    helped = False
    before: int | None = None
    while True:
        yield from person.back()
        title, changed = person.now["title"], started.look()["changed"]
        files = {name.partition(": ")[0] for name in changed if ": " in name}
        if outside := [name for name in changed if ": " not in name]:
            raise Lost(f"something has changed outside of the files: {outside[0]}")
        others = [Progress(started, {"file": file, "ways": [[]]}) for file in sorted(files - {part.file for part in parts})]
        judged = [(part, *part.judge(changed)) for part in (*parts, *others)]
        bad = next(((part.file, wrong) for part, wrong, _, _ in judged if wrong), None)
        if not bad and not helped:
            some = started.trail()["open"]
            bad = next(((part.file, wrong) for part, _, steps, final in judged if steps and some.get(part.file, {}).get("undo") and (wrong := part.hidden(steps, final))), None)
        if title:
            person.eyes.ask("focus", title=title)
            person.now = person.eyes.look()
        left = sum(len(steps) for _, _, steps, _ in judged)
        if before is not None:
            lost += max(0, left - before)
        before = None
        if lost > MOST_LOST:
            raise Lost("too much of what is right would be taken back")
        if bad:
            if helped:
                raise Lost(f"it does not come out right: {bad[1][0]}")
            if undone == MOST_UNDONE:
                raise Lost("too much is different")
            yield from person.front(bad[0])
            yield from person.back()
            yield from bring_into_view(person, bad[1])
            if not (count := person.now["undo"][-1]):
                raise Lost(f"it cannot be taken back: {bad[1][0]}")
            try:
                yield from person.take_back(count - 1)
            except Stuck:
                # An object that has just been put in, such as a chart, is worked on in the same window and takes back nothing itself.
                yield from person.press("escape", "leave what is being worked on")
                yield from person.take_back(count - 1)
            undone, before = undone + 1, left
        elif not left:
            return
        else:
            helped = True
            try:
                yield from person.task(row | {"begins": "helped", "looks": None, "dead": None, "goal": {"parts": [{"file": part.file, "ways": [steps]} for part, _, steps, _ in judged if steps]}})
            except Stuck as problem:
                person.last, stuck = None, stuck + 1
                if stuck == PLANS:
                    raise Lost(f"it does not get done: {problem}") from problem


class Helper:
    def __init__(self, started: Started, seed: int = 0, catalog: Row | None = None, **options: Any):
        self.started, self.rng, self.options = started, random.Random(seed), options
        self.eyes = Eyes(started.desktop)
        self.catalog = catalog or self.eyes.ask("catalog")
        self.parts = [Progress(started, part) for part in started.row["goal"].get("parts", [started.row["goal"]])]
        for part in self.parts:
            part.prepare()
        self.moves: Iterator | None = None
        self.given: tuple[int, Action] | None = None
        self.problem = ""

    def __enter__(self) -> "Helper":
        return self

    def __exit__(self, *_: Any) -> None:
        self.eyes.__exit__()

    def next(self, acted: Sequence[Action]) -> Action | Status:
        try:
            if self.moves and self.given == (len(acted) - 1, acted[-1] if acted else None):
                look = settle(self.eyes, self.move.until)
            else:
                look = None
                person = Person(self.eyes, self.catalog, self.rng, **self.options)
                person.last = acted[-1] if acted else None
                person.pointer = next((a.end if isinstance(a, Drag) else a.point for a in reversed(acted) if isinstance(a, Click | Hover | Drag)), (0, 0))
                self.moves = rest(person, self.started, self.parts)
            self.move = self.moves.send(look)
        except StopIteration:
            return Status("finish")
        except Exception as problem:
            self.problem, self.moves = f"{type(problem).__name__}: {problem}", None
            return Status("impossible")
        self.given = (len(acted), self.move.action)
        return self.move.action
