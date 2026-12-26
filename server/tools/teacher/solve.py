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
from closed_loop.apps import App, Ubuntu
from closed_loop.tasks import Obs, Task, contains, good
from desktop_sessions.real import judge
from desktops.desktop import Desktop, Screen
from desktops.episode import opened
from PIL import Image
from sd_server.native.format import Action, Click, Drag, Hover, Result, Status, action_to_json, to_commands, to_pixel, to_result
from ubuntu_tasks.desk import Started

from .ask import Move, Talk, Teacher, Unusable, move, png

REACTION_SECONDS = 0.3
STILL_SECONDS = 0.5
SETTLE_LIMIT_SECONDS = 4.0
LOOK_SECONDS = 0.05
WAIT_SECONDS = 2.0
WAKE_SECONDS = 0.1
AWAY_SECONDS = 3600.0
TRIES = 3
# What the teacher gets wrong if nobody tells it, by the function that a task is about.
HINTS = {
    "win.bookmark-current-location": "open the folder with a double click, then press ctrl+d. Do not use the star, and do not drag the folder.",
    "view.rename": "type the new name exactly as it is written above, character by character, and keep the ending of the file's name, such as .pdf.",
    "view.rename folder": "type the new name exactly as it is written above, character by character.",
    "view.new-folder": "type the name exactly as it is written above, character by character.",
}


class OnPages:
    """A task in our own applications. Their clock stands still while the teacher thinks, so nothing arrives or runs out in that time."""

    cursor, hint = 0, ""

    def __init__(self, task: Task):
        self.task, self.id, self.request = task, task.id, task.utterance
        self.app: App = opened(task)

    def begin(self, desktop: Desktop) -> None:
        self.desktop, self.passed = desktop, 0.0
        self.go()

    def go(self) -> None:
        self.since = time.monotonic()
        self.desktop.start_clock(self.since - self.passed)
        time.sleep(WAKE_SECONDS)

    def hold(self) -> None:
        now = time.monotonic()
        self.passed += now - self.since
        self.desktop.start_clock(now + AWAY_SECONDS)

    def useful(self, action: Action, obs: Obs) -> bool:
        return good(to_commands(action, self.app.size)[0], obs, self.task) if to_commands(action, self.app.size) else self.task.done(obs)

    def end(self, obs: Obs) -> dict[str, Any]:
        return {"done": self.task.done(obs)}


class OnUbuntu:
    """A task in real software (../ubuntu_tasks). What has changed there is only looked up at the end, because a look takes the keyboard away from the box that the teacher is typing in."""

    cursor = 300

    def __init__(self, row: dict[str, Any], worlds: Path):
        self.row, self.worlds, self.id, self.request = row, worlds, row["id"], row["request"]
        self.hint = " ".join(HINTS[name] for name in row["functions"] if name in HINTS)
        self.app: App = Ubuntu(for_training=True)

    def begin(self, desktop: Desktop) -> None:
        self.started = Started(desktop, self.row, self.worlds)

    def go(self) -> None:
        pass

    def hold(self) -> None:
        pass

    def useful(self, action: Action, obs: Obs) -> None:
        return None

    def end(self, obs: Obs) -> dict[str, Any]:
        return judge(self.started, self.folder)


def settled(desktop: Desktop, cursor: int = 0) -> tuple[Screen, Obs]:
    """The screen once nothing has moved on it for a while but a cursor of so many pixels, and the state behind it. Some pages never stand still."""
    time.sleep(REACTION_SECONDS)
    last = desktop.screen()
    still, end = last.t, last.t + SETTLE_LIMIT_SECONDS
    while True:
        time.sleep(LOOK_SECONDS)
        screen = desktop.screen()
        if np.count_nonzero((screen.pixels != last.pixels).any(axis=2)) > cursor:
            still = screen.t
        last = screen
        if screen.t >= min(still + STILL_SECONDS, end):
            return screen, desktop.observe()


def aims(action: Action, obs: Obs, size: tuple[int, int]) -> list[dict[str, Any]]:
    """The smallest element under each point of an action, and where in it the point is, from 0 to 1. A replay finds the element again if it has moved."""
    points = [action.point] if isinstance(action, Click | Hover) else [action.start, action.end] if isinstance(action, Drag) else []
    out = []
    for x, y in ((to_pixel(value, side) for value, side in zip(point, size)) for point in points):
        under = {name: box for name, box in obs.rects.items() if contains(box, (x, y))}
        name = min(under, key=lambda name: (under[name][2] - under[name][0]) * (under[name][3] - under[name][1]), default=None)
        left, top, right, bottom = under[name] if name else (0, 0, *size)
        out.append({"target": name, "at": [round((x - left) / (right - left), 4), round((y - top) / (bottom - top), 4)]})
    return out


def ends_at(action: Action, pointer: tuple[int, int] | None) -> tuple[int, int] | None:
    return action.point if isinstance(action, Click | Hover) else action.end if isinstance(action, Drag) else pointer


def carry_out(desktop: Desktop, action: Action, step: int, asked: float) -> Result:
    sent = [desktop.send(command, requested=asked, step=step) for command in to_commands(action, desktop.app.size)]
    return to_result([Result(done.status, done.code) for done in (each.wait() for each in sent)])


def solve(task: OnPages | OnUbuntu, teacher: Teacher, folder: Path, limit: int, seed: int) -> dict[str, Any]:
    """Does one task. The folder gets the desktop's log, every screen the teacher was shown and one line per answer in steps.jsonl."""
    folder.mkdir(parents=True)
    task.folder = folder
    pointer, kind = None, ""
    taken = unusable = tokens = 0
    thinking = 0.0
    started = time.monotonic()
    with Desktop(task.app) as desktop, open(folder / "steps.jsonl", "x", encoding="utf-8") as out:
        task.begin(desktop)
        log, talk = desktop.record(folder / "log.jsonl", episode=folder.name, task=task.id, agent=teacher.name), Talk(task.request, task.hint)
        screen, obs = settled(desktop, task.cursor)
        for step in count(1):
            task.hold()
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
                row["useful"] = [task.useful(Status("finish"), obs)]
                log.write("model.status", log.at(answered), status="finish", step=step)
            elif kind == "wait":
                task.go()
                time.sleep(WAIT_SECONDS)
                screen, obs = settled(desktop, task.cursor)
                said = f"waited {WAIT_SECONDS:g} seconds"
            elif kind == "action":
                task.go()
                row["useful"], row["results"], row["aims"] = [], [], []
                for action in wanted.actions:
                    row["aims"].append(aims(action, obs, task.app.size))
                    row["useful"].append(task.useful(action, obs))
                    result = carry_out(desktop, action, step, answered)
                    row["results"].append(result.status)
                    pointer = ends_at(action, pointer)
                    screen, obs = settled(desktop, task.cursor)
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
        ended = task.end(desktop.end("finished" if kind == "finish" else "limit"))
    return {"task": task.id, "teacher": teacher.name, **ended, "ended": kind, "actions": taken, "answers": step, "tokens": tokens,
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
