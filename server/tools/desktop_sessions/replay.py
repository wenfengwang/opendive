"""Does again, at the pace of the model, what an open vision model has done one still screen at a time (../teacher).

That model thinks for seconds before each action, so the times in its own log are of no use. Here its actions keep the rules of
program.py. An action goes to the same element as before, even if the element is somewhere else now.

A replay ends as soon as the task is done. If an element does not show up again, it gives up and nobody keeps the session.
"""

import json
import random
from collections.abc import Sequence
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any

from closed_loop.tasks import Obs
from desktops.episode import Session, said
from sd_server.native.format import Action, Click, Codec, Drag, Hover, Reply, TypeText, action_from_json, to_grid
from task_pool.facts import facts

from .program import FINISH, SCREEN, SPARE, STUCK, Point, Program, belongs

PATIENCE = 4


def moves(folder: Path) -> list[dict[str, Any]]:
    """The actions of one run, each with the elements it went to and the sentence that came with it."""
    rows = map(json.loads, (folder / "steps.jsonl").read_text(encoding="utf-8").splitlines())
    return [{"action": action, "aims": aims, "about": row["sentence"]} for row in rows if row["kind"] == "action" for action, aims in zip(row["actions"], row["aims"])]


def place(obs: Obs) -> Any:
    """What the screen shows and what the applications hold, without the marks for what has been read."""
    return obs.state["os"]["active"], {name: value for name, value in facts(obs.state).items() if not name.endswith(".unread")}, obs.rects


def detours(places: Sequence[Any], wanted: Sequence[Any], useful: Sequence[bool]) -> list[int]:
    """The steps that brought nothing. They are not the next step of any route, and then either what is left to do is still the same,
    or a later step came back to where they began.

    `places` and `wanted` have where each step began and what was to be done next there, and then the same for the end."""
    out: set[int] = set()
    for first, here in enumerate(places):
        back = next((number for number in range(first + 1, len(places)) if places[number] == here), first)
        out |= {*range(first, max(back - 1, min(back, first + 1)))}
    out |= {step for step, (before, after) in enumerate(pairwise(wanted)) if before == after}
    return sorted(step for step in out if not useful[step])


class Replay(Program):
    """`moves` is what to do. A step that turns out to be a detour gets a mark in `notes`."""

    def __init__(self, *args: Any, moves: Sequence[dict[str, Any]], **options: Any):
        super().__init__(*args, **options)
        self.moves = moves

    def start(self) -> None:
        super().start()
        self.todo, self.steps, self.places, self.wanted, self.useful, self.missed = [*self.moves], [], [], [], [], 0

    def plan(self, obs: Obs) -> list[Reply]:
        task = self.session.task
        if said(obs) == len(task.cues()) and task.done(obs):
            for number in detours([*self.places, place(obs)], [*self.wanted, []], self.useful):
                self.notes[self.steps[number]]["detour"] = True
            return [Reply(action=FINISH)]
        if self.todo and all(aim["target"] is None or aim["target"] in obs.rects for aim in self.todo[0]["aims"]):
            self.missed = 0
            return self.again(self.todo.pop(0), obs)
        if closes := [name for blocker in obs.state["os"]["blockers"] for name in blocker["dismiss"] if name in obs.rects]:
            return self.again({"action": {"CLICK": [0, 0]}, "aims": [{"target": closes[0], "at": [0.5, 0.5]}], "about": ""}, obs)
        self.missed += 1
        return [Reply(action=STUCK)] if self.missed == PATIENCE else []

    def again(self, move: dict[str, Any], obs: Obs) -> list[Reply]:
        wanted = self.pointed(self.session.task.next_actions(obs), obs)
        action = self.moved(action_from_json(move["action"]), [self.find(aim, obs) for aim in move["aims"]])
        self.steps.append(self.unit)
        self.places.append(place(obs))
        self.wanted.append(wanted)
        self.useful.append(belongs(action, wanted, obs, self.pointer))
        self.notes[self.unit] = {"about": move["about"]} | ({"target": move["aims"][0]["target"]} if move["aims"] else {})
        return [Reply(action=piece) for piece in (self.codec.cut_text(action.text, spare=SPARE) if isinstance(action, TypeText) else [action])]

    def find(self, aim: dict[str, Any], obs: Obs) -> tuple[int, int]:
        left, top, right, bottom = obs.rects[aim["target"]] if aim["target"] else (0, 0, *SCREEN)
        x, y = left + aim["at"][0] * (right - left), top + aim["at"][1] * (bottom - top)
        self.pointer, self.placed = (x, y), True
        return to_grid(x, SCREEN[0]), to_grid(y, SCREEN[1])

    @staticmethod
    def moved(action: Action, points: Sequence[tuple[int, int]]) -> Action:
        if isinstance(action, Click | Hover):
            return replace(action, point=points[0])
        return replace(action, start=points[0], end=points[1]) if isinstance(action, Drag) else action
