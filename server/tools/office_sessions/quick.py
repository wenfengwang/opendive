"""Does one task as fast as LibreOffice follows, to see whether it can be done, and whether helper.py can go on after somebody has done a step wrong."""

import random
import time
from pathlib import Path
from typing import Any

from closed_loop.apps import Ubuntu
from desktops.desktop import Desktop
from sd_server.native.format import Status, to_commands
from ubuntu_tasks.desk import Started, calm

from .eyes import Eyes, Row
from .helper import Helper
from .person import COLORS, SIZE, Moves, Person, Stuck, dialogs, hurry, label
from .typist import somebody

MOST = 120
ASTRAY = {"another place": 3, "something else": 2, "another value": 3, "beside the button": 2, "window left open": 3, "typed elsewhere": 2, "only half": 3}
CUT = 0.35
OTHERS = {"scalc": ("Bold", "Italic", "Strikeout", "WrapText", "NumberFormatPercent", "CommonAlignRight"), "swriter": ("Bold", "Italic", "Strikeout", "RightPara", "DefaultBullet"), "simpress": ("Bold", "Italic", "Strikeout", "RightPara")}


def do(row: Row, worlds: Path, catalog: Row, seed: int = 1, **options: Any) -> Row:
    out: Row = {"task": row["id"], "missed": [], "problem": ""}
    with Desktop(Ubuntu(for_training=True)) as desktop:
        started = Started(desktop, row, worlds)
        with Eyes(desktop) as eyes:
            person = somebody(row, eyes, catalog, random.Random(f"{seed}/{row['id']}"), **options)
            try:
                out["moves"] = hurry(desktop, person, (person.find if "effect" in row else person.task)(row), seen=lambda move, look, right: right or out["missed"].append(move.what))
            except Exception as problem:
                out["problem"] = f"{type(problem).__name__}: {problem}"[:600]
        calm(desktop)
        return out | started.look()


def another(args: Row, rng: random.Random) -> Row:
    """Values that are not the ones that were asked for."""
    out = {}
    for name, value in args.items():
        if name.casefold().endswith("color"):
            value = rng.choice([c for c in COLORS if c != value])
        elif name == "formula":
            value = value.replace("(", f"({rng.randint(2, 9)}*", 1)
        elif name in ("value", "to", "words", "replace") and isinstance(value, str):
            value = value[:-1] or "x"
        elif isinstance(value, int | float):
            value += rng.choice((1, 2)) * (200 if value > 300 else 2)
        out[name] = value
    return out


def astray(person: Person, step: Row, kind: str, rng: random.Random) -> Moves:
    """A few moves of the kind that a model makes when it does not do a step right. Nothing in the end tells it that."""
    name, at, app = step.get("command") or step["name"], step["at"], person.now["app"]
    yield from person.show(at)
    other = person.mistaken(at, name)
    if kind == "another place" and other:
        yield from person.step(step | {"at": other})
    elif kind == "another value" and (args := another(step["args"], rng)) != step["args"]:
        yield from person.step(step | {"args": args})
    elif kind == "typed elsewhere" and other and app != "simpress":
        yield from person.reach(other, "value")
        yield from person.write(rng.choice(("12", "ok", "2027")), "write something there")
        if rng.random() < 0.5:
            yield from person.press("enter", "end the line")
    elif kind == "window left open":
        yield from person.click(rng.choice([m for m in person.now["bar"] if m["name"] not in ("File", "Help", "Window")])["box"], "open a menu", lambda s: s["menus"])
        if (some := person.leading()) and rng.random() < 0.7:
            yield from person.click(label(rng.choice(some)), "open a dialog", dialogs)
            marks = [i for w in dialogs(person.now) for i in w["items"] if i["role"] in ("check box", "radio button", "list item", "table cell") and i.get("on", True)]
            if marks and rng.random() < 0.6:
                left, top, right, bottom = rng.choice(marks)["box"]
                yield from person.click([left, top, min(right, left + 24), bottom], "change something in it")
    elif kind == "only half" and (some := person.lacking(at)):
        yield from person.step(step | {"at": some[0]})
    elif kind == "beside the button":
        yield from person.reach(at, name)
        near = [t for t in person.now["tools"] if t.get("on") and t["role"] in ("push button", "toggle button") and t["name"]]
        near = [t for t in near if t["bar"] in ("Formatting", "Text Formatting", "Table")] or near
        yield from person.click(rng.choice(near)["box"], "click on another button")
    elif kind in ("something else", "another place", "another value", "typed elsewhere"):
        yield from person.step({"at": at, "command": rng.choice([c for c in OTHERS[app] if c != name]), "args": {}})
    else:
        yield from person.reach(at, name)


def only(moves: Moves, count: int) -> Moves:
    """The first few of the moves."""
    look = None
    for _ in range(count):
        try:
            look = yield moves.send(look)
        except StopIteration:
            return


def mislead(row: Row, worlds: Path, catalog: Row, seed: int = 1, **options: Any) -> Row:
    """Does some of the steps right, one of them wrong, and perhaps the next one right or wrong as well. Sometimes it stops in the middle of that. The helper does the rest."""
    rng = random.Random(f"mislead/{seed}/{row['id']}")
    parts = row["goal"].get("parts", [row["goal"]])
    every = [(part["file"], step) for part in parts for step in part["ways"][0]]
    at, onward = rng.randrange(len(every)), rng.choice(("", "", "right", "wrong"))
    begun = every[: at + 1 + bool(onward)]
    onward = onward if len(begun) > at + 1 else ""
    kinds = {at + n: rng.choices([*ASTRAY], [*ASTRAY.values()])[0] for n in range(1 + (onward == "wrong"))}
    cut = rng.randint(1, 4) if rng.random() < CUT else 0
    out: Row = {"task": row["id"], "steps": len(every), "wrong step": at, "kind": " + ".join(kinds.values()), "onward": onward, "cut": cut, "before": [], "helped": [], "problem": ""}
    with Desktop(Ubuntu(for_training=True)) as desktop:
        started, acted = Started(desktop, row, worlds), []

        def model(person: Person) -> Moves:
            for number, (file, step) in enumerate(begun):
                yield from person.clear()
                yield from person.front(file)
                moves = astray(person, step, kinds[number], rng) if number in kinds else person.step(step)
                yield from only(moves, cut) if cut and number == len(begun) - 1 else moves

        def seen(move: Any, look: Row, right: bool) -> None:
            acted.append(move.action)
            out["before"].append(move.what)

        with Eyes(desktop) as eyes:
            person = Person(eyes, catalog, random.Random(f"{seed}/{row['id']}"), **options)
            person.request = row["request"]
            try:
                hurry(desktop, person, model(person), seen=seen)
            except Stuck as problem:
                out["ended early"] = str(problem)[:200]
        times = []
        with Helper(started, seed, catalog, **options) as helper:
            while len(out["helped"]) < MOST:
                begin = time.monotonic()
                action = helper.next(acted)
                times.append(round(time.monotonic() - begin, 1))
                if isinstance(action, Status):
                    break
                out["helped"].append(helper.move.what)
                for command in to_commands(action, SIZE):
                    desktop.act(command)
                acted.append(action)
            out |= {"said": action.value if isinstance(action, Status) else "", "problem": helper.problem, "times": times}
        calm(desktop)
        return out | started.look()
