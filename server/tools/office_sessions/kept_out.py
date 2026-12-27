"""Draws the commands that stay out of the training sessions, so that a test can tell practiced commands from new ones.

Several commands can do the same thing, such as "Centered" in the menu and "Align Center" on the tool bar. LibreOffice gives those the same
picture, or the same name of two words or more. They are drawn together, and a command that is out is out in all three programs.
"""

import hashlib
import json
import random
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .commands import Route, plain, routes

Row = dict[str, Any]
SHARE = 0.15
CHECKED = 7
# Other tasks need these as a step on the way, so they always stay in.
NEEDED = (".uno:SelectAll", ".uno:Undo", ".uno:Save")
PICTURE = "cmd/lc_"


def bare(command: str) -> str:
    return command.removeprefix(".uno:").partition("?")[0].casefold()


def pictures(links: str) -> dict[str, str]:
    """The picture that each command has, if it borrows the one of another command."""
    out = {}
    for line in links.splitlines():
        ends = line.split()
        if len(ends) == 2 and all(end.startswith(PICTURE) and end.endswith(".png") for end in ends):
            out[ends[0].removeprefix(PICTURE).removesuffix(".png")] = ends[1].removeprefix(PICTURE).removesuffix(".png")
    return out


def drawable(app_routes: dict[str, list[Route]], shown: set[tuple[str, ...]]) -> dict[str, list[Route]]:
    """The commands that somebody can click on. The menus of the configuration also have some that never appear."""
    kept = {command: [r for r in some if r.kind != "keys" and (r.kind != "menu" or r.path in shown)] for command, some in app_routes.items()}
    return {command: some for command, some in kept.items() if some}


def groups(apps: dict[str, dict[str, list[Route]]], links: str, catalog: Row) -> list[list[str]]:
    """Commands that belong together."""
    picture, marks = pictures(links), {}
    for app, some in apps.items():
        for command in some:
            # A style or another argument makes a command of its own.
            name = bare(command)
            marks.setdefault(command, set()).add(command if "?" in command else picture.get(name, name))
            labels = {plain(label).rstrip(".").casefold() for label in catalog[app]["labels"].get(command, {}).values()}
            marks[command] |= {f"called {label}" for label in labels if len(label.split()) > 1}
    out: list[tuple[set[str], list[str]]] = []
    for command, some in sorted(marks.items()):
        near = [group for group in out if group[0] & some]
        out = [group for group in out if group not in near] + [(some.union(*(g[0] for g in near)), sorted([command, *(c for g in near for c in g[1])]))]
    return sorted(commands for _, commands in out)


def draw(apps: dict[str, dict[str, list[Route]]], links: str, catalog: Row, practiced: Iterable[str], checked: dict[str, set[str]], seed: str) -> list[str]:
    """Takes groups in a random order as long as none of the programs loses more than its share.

    `practiced` has the commands in recordings that a model has already learned from, and nothing that belongs to one of them can be out.
    `checked` has those whose result a program can check. They come first, up to CHECKED in each program."""
    left = {app: round(SHARE * len(some)) for app, some in apps.items()}
    order = [group for group in groups(apps, links, catalog) if not {*group} & {*NEEDED, *practiced}]
    random.Random(seed).shuffle(order)
    out: list[str] = []

    def take(commands: list[str]) -> None:
        cost = {app: sum(c in some for c in commands) for app, some in apps.items()}
        if not {*commands} & {*out} and all(cost[app] <= left[app] for app in apps):
            out.extend(commands)
            left.update({app: left[app] - cost[app] for app in apps})

    for app, some in checked.items():
        for commands in order:
            if {*commands} & some and len({*out} & some) < CHECKED:
                take(commands)
    for commands in order:
        take(commands)
    return sorted(out)


def shown_paths(tree: list[Any], above: tuple[str, ...] = ()) -> set[tuple[str, ...]]:
    """All ways through the menus that are on the screen, from [name, entries] and [name]."""
    out: set[tuple[str, ...]] = set()
    for name, *below in tree:
        path = (*above, plain(name))
        out |= shown_paths(below[0], path) if below and below[0] else {path}
    return out


def write(survey: Path, links: Path, out: Path, seed: str, practiced: Path | None, checked: Path | None) -> str:
    """Writes the list for all three programs and gives back its SHA-256, without which record.py does not read it."""
    catalog, menus = (json.loads((survey / name).read_text(encoding="utf-8")) for name in ("catalog.json", "menus.json"))
    apps = {app: drawable(routes(catalog, app), shown_paths(tree)) for app, tree in menus.items()}
    known = json.loads(practiced.read_text(encoding="utf-8")) if practiced else []
    drawn = draw(apps, links.read_text(encoding="utf-8"), catalog, known, {app: {*some} for app, some in json.loads(checked.read_text(encoding="utf-8")).items()} if checked else {}, seed)
    text = json.dumps({"share": SHARE, "drawn_from": {app: len(some) for app, some in apps.items()}, "commands": {app: [c for c in drawn if c in some] for app, some in apps.items()}}, indent=1) + "\n"
    out.write_text(text, encoding="utf-8")
    return hashlib.sha256(text.encode()).hexdigest()


def read(path: Path | None, digest: str | None) -> frozenset[str]:
    """The commands that no session may use."""
    if path is None:
        print("no command is left out", flush=True)
        return frozenset()
    text = path.read_bytes()
    if (got := hashlib.sha256(text).hexdigest()) != digest:
        raise SystemExit(f"{path} has the SHA-256 {got} and not {digest}")
    return frozenset(command for some in json.loads(text)["commands"].values() for command in some)


def asks_for(row: Row) -> set[str]:
    """The commands without which a task cannot be done. One in the terminal needs none of LibreOffice."""
    if "commands" in row:
        return set()
    if "effect" in row:
        return {row["command"]}
    goals = [row["goal"], *(line["goal"] for line in row.get("lines", ()) if "goal" in line)]
    steps = [step for goal in goals for part in goal.get("parts", [goal]) for way in part["ways"] for step in way]
    return {f".uno:{name}" for name in (*(f.split()[0] for f in row["functions"]), *(step.get("command", "") for step in steps)) if name}
