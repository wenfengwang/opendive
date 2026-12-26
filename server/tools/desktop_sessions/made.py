"""The training tasks that task_maker has written into a list."""

import random
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from closed_loop.tasks import Action, Obs, Task
from task_maker.make import FIRST_CONVERSATION, Picker
from task_maker.operations import OPERATIONS
from task_maker.tasks import build, missing, world, wrong
from task_pool.facts import facts

Row = dict[str, Any]
NEAR = 0.45


def from_elsewhere(row: Row, worlds: Path, rng: random.Random) -> Row:
    """The same task from another first screen."""
    old, w = row["start"], world(worlds / row["contents"])[0]
    asked = {change["args"]["conversation"] for change in row["changes"] if change["op"] == "chat_open"}
    while True:
        new = Picker.start(SimpleNamespace(w=w, rng=rng), row["changes"], rng.random() < NEAR)[0] | {"apps": old["apps"]}
        if new["app"] in old["apps"].split(",") and new | {"cookie": ""} != old | {"cookie": ""} and new.get("chatopen", FIRST_CONVERSATION) not in asked:
            return row | {"start": new}


def other_routes(row: Row, worlds: Path) -> list[Row]:
    """The same task with another way to one of its changes. A way that needs words nobody has said is left out."""
    w, rows = world(worlds / row["contents"])[0], []
    for number, change in enumerate(row["changes"]):
        op = OPERATIONS[change["op"]]
        for route in dict.fromkeys(op.routes(w, **change["args"])):
            if route != change["route"] and op.typed(w, route, **change["args"]) is None:
                rows.append(row | {"changes": [*row["changes"][:number], change | {"route": route}, *row["changes"][number + 1:]]})
    return rows


def made_task(row: Row, worlds: Path, any_route: bool) -> Task:
    """With `any_route`, the next steps on all routes are given, the one of the task first."""
    task = build(row, worlds)
    if not any_route:
        return task
    ways = [task, *(build(other, worlds) for other in other_routes(row, worlds))]

    def next_actions(obs: Obs) -> list[Action]:
        return [*dict.fromkeys(action for way in ways for action in way.next_actions(obs))]

    return replace(task, next_actions=next_actions)


def harm(row: Row, worlds: Path, states: Iterable[dict[str, Any]]) -> list[str]:
    """What was changed at any time that nobody had asked for, even if it was changed back."""
    start = world(worlds / row["contents"])[1]
    found: dict[str, None] = {}
    for state in states:
        now = facts(state)
        unmet = missing(row["goal"], start, now)
        found |= dict.fromkeys(line for line in wrong(row["goal"], start, now) if line not in unmet)
    return [*found]
