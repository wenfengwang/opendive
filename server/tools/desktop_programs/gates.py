"""Shows whether a program can judge a task, before a model spends time on it. None of this needs a model.

    again      the way there that the task has is gone twice, each time from the same beginning. Both times the task has to be done, and both times the same has to be different.
    nothing    the program is opened and closed, and nobody does anything in it. The task must not count as done.
    beside     the function next to the right one is used instead. The task must not count as done, and neither may it after any other function of the program.

A model that looks for a function also opens other programs and pages of settings. Many programs write down all of their settings when they are opened for the first time, or when such a page is closed. So all of this is opened and closed once for each program, too.
"""

import ast
import json
import random
import re
import time
import traceback
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import suppress
from functools import partial
from itertools import chain
from multiprocessing import Value
from pathlib import Path
from typing import Any

from closed_loop.apps import Ubuntu
from desktops.desktop import Desktop
from PIL import Image

from .eyes import Eyes, Row
from .judge import ANY, Usual, by_itself, judge, plain
from .person import Person, Stuck, hurry
from .stage import Stage

TIMES = 2
# How many times a desktop is set up for the next task before there is a new one, how many seconds lie between two starts, and how often a task is begun if its desktop breaks down.
EACH, APART, TRIES = 15, 2.2, 2
BLOCK = 120
# A tick in a box can take half a second to be drawn, and is too small for `calm` to wait for.
TICKED = 1.0
# What is different after so many tasks or functions that have nothing to do with each other comes from the program itself. If it has so many values, it may have any.
SEVERAL = 3
# The user's own files. Nothing in them may change unless the task says so.
OWN = re.compile(r"(file |folder )?(Desktop|Documents|Downloads|Music|Pictures|Projects|Public|Templates|Videos)\b")
NOTHING, AROUND, PAGE = "nothing", "around", "page"
DOCK = "setting org/gnome/shell favorite-apps"
# What something is set with on a page of settings, what may also be the tab of another page, and what the buttons that close it are called.
CONTROLS, TABS = {"combo box", "spin button", "slider", "text", "entry"}, {"check box", "radio button", "toggle button"}
CLOSE = {"ok", "okay", "close", "apply", "done", "save"}
BROKEN = "the desktop broke down"


def told(row: Row) -> Row:
    """The task without the detours that are there to be learned from."""
    return {name: value for name, value in row.items() if name not in ("astray", "dead", "then")}


def go(stage: Stage, row: Row, name: str) -> tuple[Row, Image.Image, Image.Image]:
    begin = time.monotonic()
    stage.begin(row)
    before, problem = stage.desktop.screen().pixels, None
    what = name.rpartition("--")[2]
    if what == AROUND:
        for program in ast.literal_eval(stage.usual[DOCK]):
            with suppress(TimeoutError):
                stage.open(["gio", "launch", f"/usr/share/applications/{program}"])
            stage.eyes.ask("close", seconds=4)
    elif what != NOTHING:
        person = Person(stage.eyes, random.Random(name))
        try:
            hurry(stage.desktop, person, person.task(told(row)))
        except Stuck as stuck:
            problem = str(stuck)
    time.sleep(TICKED)
    after = stage.desktop.screen().pixels
    changed = stage.end()
    return {"changed": changed, "problem": problem, "left": stage.left, "seconds": round(time.monotonic() - begin, 1)}, Image.fromarray(before), Image.fromarray(after)


def some(jobs: Sequence[tuple[Row, str]], starts: Path, out: Path) -> None:
    """One desktop after the other until all of these are done. The result of `ID--1` is in a file of that name."""
    left = [(row, name, 0) for row, name in jobs if not (out / f"{name}.json").exists()]
    while left:
        with turn.get_lock():
            turn.value = begin = max(time.time(), turn.value + APART)
        time.sleep(max(0.0, begin - time.time()))
        row, name, tried = left[0]
        try:
            with Desktop(Ubuntu(image=row["image"], folders=((str(starts.resolve()), "/starts"),))) as desktop, Eyes(desktop) as eyes:
                stage = Stage(desktop, eyes, starts)
                while left:
                    row, name, tried = left[0]
                    result, before, after = go(stage, row, name)
                    for picture, when in ((before, "before"), (after, "after")):
                        picture.save(out / f"{name}.{when}.webp", quality=80, method=2)
                    write(out / f"{name}.json", result)
                    left.pop(0)
        except Exception:
            left[0] = row, name, tried + 1
            if tried + 1 == TRIES:
                write(out / f"{name}.json", {"changed": {}, "problem": f"{BROKEN}: {traceback.format_exc()[-1500:]}", "left": None, "seconds": None})
                left.pop(0)


def write(path: Path, row: Row) -> None:
    path.with_suffix(".part").write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
    path.with_suffix(".part").rename(path)


def share(value) -> None:
    global turn
    turn = value


def pages(functions: Sequence[Row]) -> list[Row]:
    """The ways to the pages of settings of a program and out again, without the step that sets something. Where the user's own files change, it is another kind of dialog."""
    ways: dict[str, list[Row]] = {}
    leads = Counter(tuple(way[: n + 1]) for way in {tuple(spelled(each)) for each in functions} for n in range(len(way)))
    for each in functions:
        steps, way = each["steps"], spelled(each)
        sets = lambda n: isinstance(role := steps[n].get("role"), str) and (role in CONTROLS or role in TABS and leads[tuple(way[: n + 1])] < SEVERAL)
        at = next((n for n in range(len(steps)) if sets(n)), 0)
        if at and str(steps[-1].get("name")).casefold() in CLOSE and each["kind"].startswith("set-") and each["changed"] and not any(OWN.match(name) for name in each["changed"]):
            ways["".join(way[:at] + way[-1:])] = [*steps[:at], steps[-1]]
    return [{"steps": way} for way in ways.values()]


def replay(rows: Sequence[Row], functions: Mapping[str, Sequence[Row]], starts: Path, out: Path, at_once: int) -> None:
    """Goes the way of every task twice. Once it opens and closes the program of every start, and for every program all programs of the dock and its own pages of settings. The same command goes on where it was stopped. The first tasks of the list are through first."""
    (out / "replays").mkdir(parents=True, exist_ok=True)
    known, parts = set(), []
    for at in range(0, len(rows), BLOCK):
        block, jobs = rows[at : at + BLOCK], []
        for row in block:
            looks = {f"{row['start']}--{NOTHING}": {}, f"{row['program']}--{AROUND}": {}}
            if f"{row['program']}--{AROUND}" not in known:
                looks |= {f"{row['program']}--{PAGE}{n}": page for n, page in enumerate(pages(functions[row["program"]]))}
            jobs += [({"image": row["image"], "start": row["start"], "place": {"full": True}} | look, name) for name, look in looks.items() if name not in known]
            known |= {*looks}
        jobs += [(row, f"{row['id']}--{number}") for number in range(1, TIMES + 1) for row in block]
        for image in sorted({row["image"] for row in block}):
            mine = [job for job in jobs if job[0]["image"] == image]
            parts += [mine[n : n + EACH] for n in range(0, len(mine), EACH)]
    with ProcessPoolExecutor(at_once, initializer=share, initargs=(Value("d", 0.0),)) as pool:
        for _ in pool.map(partial(some, starts=starts, out=out / "replays"), parts):
            pass


def about(rows: Sequence[Row], replays: Mapping[str, Sequence[Row]]) -> list[Row]:
    """The tasks without what comes with several other functions of the program as well, such as a file that is written whenever its settings are closed. That isn't what a task is about."""
    with_it: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    spell = lambda row, name, value: (row["program"], plain(name), json.dumps(value, ensure_ascii=False))
    for row in rows:
        for name, (_, value) in chain.from_iterable(each["changed"].items() for each in replays[row["id"]]):
            with_it[spell(row, name, value)].add(called(row))
    out = []
    for row in rows:
        own = {name: some for name, some in row["changed"].items() if not by_itself(name, some[1], {}) and len(with_it[spell(row, name, some[1])] - {called(row)}) < SEVERAL}
        out.append(row | {"changed": own or row["changed"]})
    return out


def usual(rows: Iterable[Row], replays: Mapping[str, Sequence[Row]], idle: Mapping[str, Row], looks: Mapping[str, Sequence[Row]], functions: Mapping[str, Sequence[Row]]) -> dict[str, dict[str, list[Any]]]:
    """What each program writes down by itself, and which values: what is different although nobody did anything, what is different whatever is done, and what is different after somebody has only looked. Only the last may be something that one of the tasks is about, because there it has the value that it had before."""
    values: dict[str, dict[str, dict[str, set[str]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    out: dict[str, dict[str, list[Any]]] = defaultdict(dict)
    wanted = defaultdict(set)
    for row in rows:
        program = row["program"]
        wanted[program] |= {plain(name) for name in row["changed"]}
        for name in idle[row["start"]]["changed"]:
            out[program][plain(name)] = [ANY]
        for each in replays[row["id"]]:
            for name, (_, value) in each["changed"].items():
                if name not in row["changed"]:
                    values[program][plain(name)][json.dumps(value, ensure_ascii=False)].add(json.dumps(row["changed"], sort_keys=True))
    for program, names in values.items():
        for name, found in names.items():
            if len(set().union(*found.values())) >= SEVERAL:
                out[program].setdefault(name, [ANY] if len(found) >= SEVERAL else [json.loads(value) for value in found])
    for program in wanted:
        known: dict[tuple[str, str], set[str]] = defaultdict(set)
        for each in functions[program]:
            for name, (_, value) in each["changed"].items():
                if not OWN.match(name):
                    known[plain(name), json.dumps(value, ensure_ascii=False)].add(called(each))
        for (name, value), some in known.items():
            if len(some) >= SEVERAL and ANY not in out[program].get(name, ()):
                out[program].setdefault(name, []).append(json.loads(value))
    kept = {program: {name: some for name, some in out[program].items() if name not in wanted[program]} for program in wanted}
    seen: dict[str, set[str]] = defaultdict(set)
    for each in chain.from_iterable(looks.values()):
        for name, (_, value) in each["changed"].items():
            seen[plain(name)].add(json.dumps(value, ensure_ascii=False))
    for program, mine in kept.items():
        for name in {plain(name) for each in looks.get(program, ()) for name in each["changed"]}:
            if ANY not in mine.get(name, ()):
                own = name in wanted[program] or OWN.match(name)
                mine[name] = [ANY] if len(seen[name]) >= SEVERAL and not own else [*mine.get(name, ()), *map(json.loads, sorted(seen[name]))]
    return {program: dict(sorted(mine.items())) for program, mine in kept.items()}


def spelled(row: Row) -> list[str]:
    return [json.dumps(step, sort_keys=True, ensure_ascii=False) for step in row["steps"]]


def called(row: Row) -> str:
    return (row.get("call") or row["kind"]).casefold().strip("“”….: ")


def alike(row: Row, other: Row, usual: Usual) -> bool:
    """Whether this is only another way to the same: the same function, or one that sets exactly the same."""
    left = {name: value for name, (_, value) in other["changed"].items() if not by_itself(name, value, usual)}
    return called(row) == called(other) or left == {name: value for name, (_, value) in row["changed"].items()}


def shared(one: Sequence[str], other: Sequence[str]) -> int:
    return next((n for n, (a, b) in enumerate(zip(one, other)) if a != b), min(len(one), len(other)))


def others(row: Row, functions: Mapping[str, Sequence[Row]]) -> list[Row]:
    """The functions of the program that change something, the one that is next to the right one first: from the same beginning, with the most steps in common, and close to it in the list."""
    mine, listed = spelled(row), functions[row["program"]]
    here = next((n for n, each in enumerate(listed) if each["start"] == row["start"] and spelled(each) == mine), 0)
    near = [(each["start"] != row["start"], -shared(mine, spelled(each)), abs(n - here), n) for n, each in enumerate(listed) if each["changed"]]
    return [listed[n] for *_, n in sorted(near)]


def besides(row: Row, replays: Sequence[Row], usual: Usual) -> Row:
    """What the right way changes as well, with the new value, or `*` if that is another one each time. Of a dialog that is closed, many programs write down every setting."""
    more = [{name: value for name, (_, value) in each["changed"].items() if name not in row["changed"] and not by_itself(name, value, usual)} for each in replays]
    return {name: value if all(name in each and each[name] == value for each in more) else ANY for each in more for name, value in each.items()}


def verdict(row: Row, replays: Sequence[Row], nothing: Row, functions: Mapping[str, Sequence[Row]], usual: Usual) -> tuple[str, str]:
    """Which gate the task doesn't pass, and why. Nothing if it passes all of them. The row has its `besides` already."""
    if problem := next((each["problem"] for each in replays if each["problem"]), None):
        return "again", BROKEN if problem.startswith(BROKEN) else "the way there can't be gone"
    if any(judge(row, each["changed"], usual)["missing"] for each in replays):
        return "again", "something is not different that should be"
    if any(name not in each["changed"] for each in replays for name in row["besides"]):
        return "again", "not the same both times"
    if any(OWN.match(name) for name in row["besides"]) and not any(OWN.match(name) for name in row["changed"]):
        return "again", "the user's own files change, too, and nobody has asked for that"
    if judge(row, nothing["changed"], usual)["done"]:
        return "nothing", "done although nobody did anything"
    more = [(each, done) for each in others(row, functions) for done in [judge(row, each["changed"], usual)["done"]] if not (done and alike(row, each, usual))]
    if not more:
        return "beside", "no other function is known"
    if more[0][1]:
        return "beside", "done after the function next to it"
    if any(done for _, done in more):
        return "beside", "done after another function"
    return "", ""


def load(rows: Iterable[Row], out: Path) -> tuple[dict[str, list[Row]], dict[str, Row], dict[str, list[Row]]]:
    """What came of going the ways, of doing nothing from each start, and of only looking, for all tasks that have been through."""
    read = lambda name: json.loads((out / "replays" / f"{name}.json").read_text(encoding="utf-8"))
    rows = [row for row in rows if all((out / "replays" / f"{name}.json").exists() for name in (f"{row['start']}--{NOTHING}", *(f"{row['id']}--{number}" for number in range(1, TIMES + 1))))]
    fine = lambda name, each: not each["problem"] and (name.endswith(AROUND) or not any(OWN.match(changed) for changed in each["changed"]))
    looks = {program: [each for what in (AROUND, f"{PAGE}[0-9]*") for path in sorted((out / "replays").glob(f"{program}--{what}.json")) for each in [read(path.stem)] if fine(path.stem, each)] for program in {row["program"] for row in rows}}
    return {row["id"]: [read(f"{row['id']}--{number}") for number in range(1, TIMES + 1)] for row in rows}, {row["start"]: read(f"{row['start']}--{NOTHING}") for row in rows}, looks


def table(verdicts: Mapping[str, tuple[str, str]]) -> str:
    counted = Counter(verdicts.values())
    return "\n".join(["| Gate | Reason | Tasks |", "| --- | --- | --- |", *(f"| {gate or 'passed all'} | {why} | {count} |" for (gate, why), count in counted.most_common())])
