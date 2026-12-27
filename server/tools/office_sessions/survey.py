"""Gives every command in the menus of LibreOffice once, to know which ones can be reached by clicking and what each of them does."""

import json
import multiprocessing
import random
import time
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
from closed_loop.apps import Ubuntu
from desktops.desktop import Desktop
from ubuntu_tasks.desk import Started, calm

from .commands import Route, routes
from .eyes import Eyes, Row
from .kept_out import shown_paths
from .person import PROGRAMS, Moves, Person, dialogs, hurry
from .record import take_turns, wait_for_turn

SEEN = 0.0002
OPENS_SECONDS = 0.9
MOST_UNDONE = 5
EACH = 12
# They end LibreOffice, open another window of it, or need the network.
LEAVE = {"Close", "Exit LibreOffice", "Reload", "New Window", "Update", "Email Document...", "Preview in Web Browser", "Send Feedback", "Get Involved", "Donate to LibreOffice", "Edit with External Tool"}


def effect(before: Row, after: Row, changed: float) -> Row | None:
    """What a command has done: a window with a title, something that can be undone, another list, or only another picture."""
    if len(dialogs(after)) > len(dialogs(before)):
        return {"effect": "dialog", "title": dialogs(after)[-1]["title"]}
    if after["undo"] != before["undo"]:
        return {"effect": "undo", "title": None}
    if after["menus"]:
        return {"effect": "menus", "title": None}
    return {"effect": "view", "title": None} if changed > SEEN else None


def tour(person: Person, desktop: Desktop, todo: list[tuple[str, Route]], out: list[Row]) -> Moves:
    """Gives one command after the other, until there is one that cannot be taken back."""
    first = person.now["undo"][-1]
    while todo:
        (command, route), before, picture = todo.pop(0), person.now, desktop.screen().pixels
        if not (yield from person.take(route, lambda s: True, "give the command")):
            yield from person.clear()
            continue
        time.sleep(OPENS_SECONDS)
        person.now = person.eyes.look()
        done = effect(before, person.now, float((desktop.screen().pixels != picture).any(2).mean()))
        if done:
            out.append({"app": before["app"], "command": command, "path": [*route.path]} | done)
        yield from person.clear()
        for _ in range(MOST_UNDONE):
            if person.now["undo"][-1] == first:
                break
            yield from person.press("ctrl+z", "take it back")
        if not done or done["effect"] == "view" or person.now["undo"][-1] != first:
            return


def try_some(todo: list[tuple[str, Route]], row: Row, worlds: Path, catalog: Row) -> list[Row]:
    out: list[Row] = []
    while todo:
        left = len(todo)
        wait_for_turn()
        try:
            with Desktop(Ubuntu(for_training=True)) as desktop:
                Started(desktop, row, worlds)
                with Eyes(desktop) as eyes:
                    person = Person(eyes, catalog, random.Random(0))
                    hurry(desktop, person, tour(person, desktop, todo, out), most=10**6)
        except Exception as problem:
            print(json.dumps({"failed": f"{type(problem).__name__}: {problem}"[:400]}), flush=True)
        if len(todo) == left:
            todo.pop(0)
    return out


def survey(worlds: Path, out: Path, at_once: int) -> None:
    """Writes the catalog, the menus that are on the screen, and one line for each command that does something."""
    who = next(p for p in sorted(worlds.iterdir()) if {*PROGRAMS} <= {f["kind"] for f in json.loads((p / "files.json").read_text(encoding="utf-8"))["files"].values()})
    files = json.loads((who / "files.json").read_text(encoding="utf-8"))["files"]
    catalog: Any = None
    menus, jobs = {}, []
    for kind, app in PROGRAMS.items():
        file = next(path for path, f in files.items() if f["kind"] == kind)
        row = {"id": "survey", "contents": who.name, "app": app, "start": {"open": [{"file": file, "at": {}}]}, "goal": {"file": file, "ways": [[]]}}
        with Desktop(Ubuntu(for_training=True)) as desktop:
            Started(desktop, row, worlds)
            calm(desktop)
            with Eyes(desktop) as eyes:
                catalog = catalog or eyes.ask("catalog")
                menus[app] = eyes.ask("menus")["menus"]
        there = shown_paths(menus[app])
        some = [(command, route) for command, ways in sorted(routes(catalog, app).items()) for route in ways if route.kind == "menu" and route.path in there and route.path[-1] not in LEAVE]
        jobs += [(some[n : n + EACH], row) for n in range(0, len(some), EACH)]
    out.mkdir(parents=True, exist_ok=True)
    (out / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    (out / "menus.json").write_text(json.dumps(menus, ensure_ascii=False), encoding="utf-8")
    # A forked process would share the LibreOffice of `ubuntu_tasks` with this one, and get its answers.
    fresh = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(at_once, fresh, take_turns, (fresh.Value("d", 0.0),)) as pool, open(out / "commands.jsonl", "w", encoding="utf-8") as file:
        for rows in pool.map(partial(try_some, worlds=worlds, catalog=catalog), *zip(*jobs)):
            file.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
