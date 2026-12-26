"""The teacher does whole tasks. It sees one still screen, thinks as long as it likes and makes one action, then sees the next.

What the application ends up as decides whether a task is done, not what the teacher says about it.
"""

import json
import time
from collections.abc import Sequence
from dataclasses import replace
from itertools import count
from pathlib import Path
from typing import Any

import numpy as np
from closed_loop.tasks import Obs, Task, contains, good
from desktops.desktop import Desktop, Screen
from desktops.episode import opened
from PIL import Image
from sd_server.native.format import Action, Click, Drag, Hover, Result, Status, action_to_json, to_commands, to_pixel, to_result

from .ask import Move, Talk, Teacher, Unusable, move, png

SCREEN = (1280, 720)
REACTION_SECONDS = 0.3
STILL_SECONDS = 0.5
SETTLE_LIMIT_SECONDS = 4.0
LOOK_SECONDS = 0.05
WAIT_SECONDS = 2.0
WAKE_SECONDS = 0.1
AWAY_SECONDS = 3600.0
TRIES = 3


class Pages:
    """The clock of the pages. It stands still while the teacher thinks, so nothing arrives or runs out in that time."""

    def __init__(self, desktop: Desktop):
        self.desktop, self.passed, self.since = desktop, 0.0, 0.0

    def go(self) -> None:
        self.since = time.monotonic()
        self.desktop.start_clock(self.since - self.passed)
        time.sleep(WAKE_SECONDS)

    def hold(self) -> None:
        now = time.monotonic()
        self.passed += now - self.since
        self.desktop.start_clock(now + AWAY_SECONDS)


def settled(desktop: Desktop) -> tuple[Screen, Obs]:
    """The screen once nothing has moved on it for a while, and the state behind it. Some pages never stand still."""
    time.sleep(REACTION_SECONDS)
    last = desktop.screen()
    still, end = last.t, last.t + SETTLE_LIMIT_SECONDS
    while True:
        time.sleep(LOOK_SECONDS)
        screen = desktop.screen()
        if not np.array_equal(screen.pixels, last.pixels):
            still = screen.t
        last = screen
        if screen.t >= min(still + STILL_SECONDS, end):
            return screen, desktop.observe()


def aims(action: Action, obs: Obs) -> list[dict[str, Any]]:
    """The smallest element under each point of an action, and where in it the point is, from 0 to 1. A replay finds the element again if it has moved."""
    points = [action.point] if isinstance(action, Click | Hover) else [action.start, action.end] if isinstance(action, Drag) else []
    out = []
    for x, y in ((to_pixel(value, side) for value, side in zip(point, SCREEN)) for point in points):
        under = {name: box for name, box in obs.rects.items() if contains(box, (x, y))}
        name = min(under, key=lambda name: (under[name][2] - under[name][0]) * (under[name][3] - under[name][1]), default=None)
        left, top, right, bottom = under[name] if name else (0, 0, *SCREEN)
        out.append({"target": name, "at": [round((x - left) / (right - left), 4), round((y - top) / (bottom - top), 4)]})
    return out


def ends_at(action: Action, pointer: tuple[int, int] | None) -> tuple[int, int] | None:
    return action.point if isinstance(action, Click | Hover) else action.end if isinstance(action, Drag) else pointer


def carry_out(desktop: Desktop, action: Action, step: int, asked: float) -> Result:
    sent = [desktop.send(command, requested=asked, step=step) for command in to_commands(action, SCREEN)]
    return to_result([Result(done.status, done.code) for done in (each.wait() for each in sent)])


def solve(task: Task, teacher: Teacher, folder: Path, limit: int, seed: int) -> dict[str, Any]:
    """Does one task. The folder gets the desktop's log, every screen the teacher was shown and one line per answer in steps.jsonl."""
    folder.mkdir(parents=True)
    pointer, kind = None, ""
    taken = unusable = tokens = 0
    thinking = 0.0
    started = time.monotonic()
    with Desktop(opened(task)) as desktop, open(folder / "steps.jsonl", "x", encoding="utf-8") as out:
        log = desktop.record(folder / "log.jsonl", episode=folder.name, task=task.id, agent=teacher.name)
        pages, talk = Pages(desktop), Talk(task.utterance)
        pages.go()
        screen, obs = settled(desktop)
        for step in count(1):
            pages.hold()
            picture = png(Image.fromarray(screen.pixels))
            (folder / f"{step}.png").write_bytes(picture)
            talk.show(picture)
            asked = time.monotonic()
            answer = teacher.ask(talk, seed + step)
            answered = time.monotonic()
            log.write("model.step", log.at(asked), id=step, end=log.at(answered), screens=[screen.id])
            tokens, thinking = tokens + answer.tokens, thinking + answer.seconds
            row = {"step": step, "tool": answer.name, "args": answer.args, "calls": answer.calls, "thought": answer.thought,
                   "wrote": answer.message["content"], "tokens": answer.tokens, "seconds": round(answer.seconds, 2)}
            try:
                if answer.name is None:
                    raise Unusable("your answer was too long" if answer.cut else "call exactly one tool")
                wanted: Move = move(answer.name, answer.args, pointer)
                kind = "wait" if not wanted.actions else "finish" if wanted.actions == (Status("finish"),) else "action"
                unusable = 0
            except Unusable as error:
                wanted, kind, unusable = Move(()), "unusable", unusable + 1
                row["problem"] = str(error)
            row |= {"kind": kind, "sentence": wanted.sentence, "element": wanted.element, "say": wanted.say, "actions": [action_to_json(a) for a in wanted.actions]}
            said = row.get("problem", "")
            if kind == "finish":
                desktop.annotate(said=[wanted.say])
                obs = replace(obs, state={**obs.state, "said": [wanted.say]})
                row["useful"] = [task.done(obs)]
                log.write("model.status", log.at(answered), status="finish", step=step)
            elif kind == "wait":
                pages.go()
                time.sleep(WAIT_SECONDS)
                screen, obs = settled(desktop)
                said = f"waited {WAIT_SECONDS:g} seconds"
            elif kind == "action":
                pages.go()
                row["useful"], row["results"], row["aims"] = [], [], []
                for action in wanted.actions:
                    row["aims"].append(aims(action, obs))
                    row["useful"].append(good(to_commands(action, SCREEN)[0], obs, task))
                    result = carry_out(desktop, action, step, answered)
                    row["results"].append(result.status)
                    pointer = ends_at(action, pointer)
                    screen, obs = settled(desktop)
                    taken += 1
                    said = f"{result.status} {result.code or ''}".strip()
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if kind == "finish" or unusable == TRIES:
                break
            if taken >= limit or step >= 2 * limit:
                kind = "limit"
                break
            talk.took(answer, said)
        Image.fromarray(desktop.screen().pixels).save(folder / "end.png", compress_level=1)
        done = task.done(desktop.end("finished" if kind == "finish" else "limit"))
    return {"task": task.id, "teacher": teacher.name, "done": done, "ended": kind, "actions": taken, "answers": step, "tokens": tokens,
            "thinking": round(thinking, 1), "seconds": round(time.monotonic() - started, 1)}


def most_actions(reference: int) -> int:
    return min(max(3 * reference, 6), 24)


def summary(rows: Sequence[dict[str, Any]]) -> str:
    from closed_loop.report import wilson

    lines = []
    for name, part in (("all", rows), *((group, [row for row in rows if length(row["reference"]) == group]) for group in ("1 action", "2 or 3 actions", "4 or more actions"))):
        if part:
            good, (low, high) = sum(row.get("done", False) for row in part), wilson(sum(row.get("done", False) for row in part), len(part))
            lines.append(f"{name}: {good} of {len(part)}, {good / len(part):.0%} ({low:.0%} to {high:.0%}), "
                         f"actions {np.mean([row.get('actions', 0) for row in part]):.1f}, seconds {np.median([row.get('seconds', 0) for row in part]):.0f}, "
                         f"tokens {np.mean([row.get('tokens', 0) for row in part]):.0f}")
    return "\n".join(lines)


def length(reference: int) -> str:
    return "1 action" if reference == 1 else "2 or 3 actions" if reference <= 3 else "4 or more actions"
