"""The dock of the Ubuntu desktop: which programs have a place there, in which order, and where each icon is now.

    order = dock.shuffle(desktop, rng, keep=["org.gnome.Nautilus.desktop"])    once, before the recording begins
    dock.icons(desktop)["org.gnome.Nautilus.desktop"].box                      before each click

If an icon has the same place in all recordings, a model learns the place and not what the icon looks like. The desktops for testing keep the dock that they come with.

A program goes by the name of its desktop file.
"""

import json
import random
import subprocess
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .desktop import Desktop, in_time, podman

SOURCE = (Path(__file__).parent / "dock_inside.py").read_text(encoding="utf-8")
# How many programs get a place at least, and how many icons fit on the screen.
FEWEST, MOST = 6, 14


@dataclass(frozen=True)
class Icon:
    """`box` is left, top, right and bottom in pixels. A program that is only there because it is open has no place of its `own`."""

    box: list[int]
    own: bool


def ask(desktop: Desktop, *command: str) -> Any:
    run = podman("exec", desktop.name, "python3", "-I", "-W", "ignore", "-c", SOURCE, *command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    with in_time(run):
        out, err = run.communicate()
    if run.returncode:
        raise RuntimeError(f"dock {command[0]}: {err[-1500:]}")
    return json.loads(out)


def programs(desktop: Desktop) -> dict[str, str]:
    """All programs that the desktop has, each with what it is called."""
    return ask(desktop, "programs")


def icons(desktop: Desktop) -> dict[str, Icon]:
    """What can be clicked in the dock now, from the top to the bottom. What is open without a place of its own comes after the others, and goes by what the dock calls it if it has no desktop file."""
    return {program: Icon(box, own) for program, box, own in ask(desktop, "icons")}


def put(desktop: Desktop, order: Sequence[str]) -> None:
    """Gives the dock these programs and no others, and waits until it shows them."""
    ask(desktop, "put", json.dumps(order))


def draw(called: Mapping[str, str], rng: random.Random, keep: Collection[str] = (), among: Collection[str] | None = None, room: int = 1) -> list[str]:
    if lost := {*keep} - {*called}:
        raise ValueError(f"the desktop does not have {', '.join(sorted(lost))}")
    names, others = {called[program] for program in keep}, []
    for program in rng.sample(sorted(called), len(called)):
        # Nobody could tell two programs with the same name apart.
        if called[program] not in names and (among is None or program in among):
            names.add(called[program])
            others.append(program)
    most = min(MOST - room, len(keep) + len(others))
    order = [*keep, *others[: max(0, rng.randint(min(FEWEST, most), most) - len(keep))]]
    rng.shuffle(order)
    return order


def shuffle(desktop: Desktop, rng: random.Random, keep: Collection[str] = (), among: Collection[str] | None = None, room: int = 1) -> list[str]:
    """Gives the dock any number of programs in any order, and returns them from the top to the bottom.

    `keep` has those that are needed there. The others come from all programs of the desktop, or from those in `among`. There is always `room` for so many that are open without a place of their own.
    """
    order = draw(programs(desktop), rng, keep, among, room)
    put(desktop, order)
    return order
