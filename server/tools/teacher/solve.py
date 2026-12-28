"""The teacher does whole tasks. It sees one still screen, thinks as long as it likes and makes one action, then sees the next.

What the application ends up as decides whether a task is done, not what the teacher says about it.

If the user says more while a task is being done, nobody knows beforehand after which step that is. So the teacher first goes on as if nobody
would say anything, until the moment for the line is over. On another desktop the steps until then are made again, and there it hears the line.
"""

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from itertools import count
from pathlib import Path
from typing import Any

import numpy as np
from closed_loop.apps import App, Ubuntu
from closed_loop.tasks import Obs, Task, contains, good
from desktop_sessions import midway
from desktop_sessions.real import judge
from desktops.desktop import Desktop, Screen
from desktops.episode import opened
from PIL import Image
from sd_server.native.format import Action, Click, Drag, Hover, Result, Status, action_to_json, to_commands, to_pixel, to_result
from ubuntu_tasks import desk, home, switches

from .ask import Answer, Move, Talk, Teacher, Unusable, move, png

REACTION_SECONDS = 0.3
STILL_SECONDS = 0.5
SETTLE_LIMIT_SECONDS = 4.0
LOOK_SECONDS = 0.05
WAIT_SECONDS = 2.0
WAKE_SECONDS = 0.1
AWAY_SECONDS = 3600.0
# The file manager shows a notification with a button to undo the last step for less than this.
NOTICE_SECONDS = 8.0
TRIES = 3
# What the teacher gets wrong if nobody tells it, by the function that a task is about.
HINTS = {
    "win.bookmark-current-location": "open the folder with a double click, then press ctrl+d. Do not use the star, and do not drag the folder.",
    "view.rename": "type the new name exactly as it is written above, character by character, and keep the ending of the file's name, such as .pdf.",
    "view.rename folder": "type the new name exactly as it is written above, character by character.",
    "view.new-folder": "type the name exactly as it is written above, character by character.",
}
FILES = (
    "Never hold a key while you click, because ctrl+click and shift+click only arrive as a plain click. If several files are concerned, do one after the other. "
    "After something has gone to the trash, wait until the notification is gone, and then look again where the files are, because the others have moved."
)
SORTING = "To sort a folder, click the small arrow beside the button that changes the view, and choose there. Do not change the view itself unless the user asks for that."
UNDO = (
    "In the file manager ctrl+z takes back only the very last thing that was done, and pressing it once more does nothing. Before you press it, close a menu or a dialog that is still open, "
    "but not the window. Do not use the Undo button of the notification, because it is soon gone. If it asks whether something may be deleted for good then, click Delete. "
    "What was done before the last thing has to be put back by hand: open Trash, select the file there and click Restore, or move the file back to where it was. "
    "See that everything is back before you go on, and do not do again what has been taken back."
)
BY_HAND = (
    "Do not press ctrl+z and do not use the Undo button of the notification, because that would take back what was done last, and that has to stay. Put this back by hand: {back}. "
    "What is in the trash comes back if you open Trash, select it there and click Restore. See that it is back before you go on."
)


class OnPages:
    """A task in our own applications. Their clock stands still while the teacher thinks, so nothing arrives or runs out in that time."""

    cursor, hint, further, enough = 0, "", False, False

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

    def looked(self) -> dict[str, Any]:
        return {}

    def later(self) -> bool:
        return False

    def end(self, obs: Obs) -> dict[str, Any]:
        return {"done": self.task.done(obs)}


class OnUbuntu:
    """A task in real software (../ubuntu_tasks). What has changed there is only looked up at the end, because a look takes the keyboard away from the box that the teacher is typing in."""

    cursor, further, enough = 300, False, False

    def __init__(self, row: dict[str, Any], worlds: Path):
        self.row, self.worlds, self.id, self.request = row, worlds, row["id"], row["request"]
        files = "files" in {row["app"], *(change.get("app") for change in row.get("changes", ()))}
        self.hint = " ".join(filter(None, [FILES if files else "", hint(row["functions"])]))
        self.app: App = Ubuntu(for_training=True)

    def begin(self, desktop: Desktop) -> None:
        self.started = desk.Started(desktop, self.row, self.worlds)

    def go(self) -> None:
        pass

    def hold(self) -> None:
        pass

    def useful(self, action: Action, obs: Obs) -> None:
        return None

    def looked(self) -> dict[str, Any]:
        """What else is to be known about the step that has just been made."""
        return {}

    def later(self) -> bool:
        """Whether time has passed since the last step, so that the screen may look different by now."""
        return False

    def end(self, obs: Obs) -> dict[str, Any]:
        return judge(self.started, self.folder)


class InParts(OnUbuntu):
    """A task in which the user says more while it is being done (../desktop_sessions/midway.py). It goes on until the moment for the next line is over, and after the last one to the end.
    `cuts` has where the lines came so far, and `before` what was finished after each step until then, the last time."""

    further = True

    def __init__(self, row: dict[str, Any], worlds: Path, cuts: Sequence[midway.Cut], before: Sequence[Any]):
        super().__init__(midway.at_last(row), worlds)
        self.part, self.cuts, self.before = len(cuts), cuts, before
        self.last = self.part == len(row["lines"])
        self.cut: midway.Cut | None = None
        self.passed = ""

    def begin(self, desktop: Desktop) -> None:
        super().begin(desktop)
        self.progress = midway.Finished(self.started, self.row, self.worlds)
        self.finished = [self.progress.counts(self.started.begun)[: self.part + 1]]

    def looked(self) -> dict[str, Any]:
        now = desk.inside(self.started.desktop, "look", copy=[], **self.started.also)
        self.finished.append(self.progress.counts(now)[: self.part + 1])
        return {"finished": self.finished[-1]}

    def later(self) -> bool:
        """If the user waits until everything is done to say more, the notification about the last step is gone by then."""
        if not any(cut.over and cut.ends == len(self.finished) - 1 for cut in self.cuts):
            return False
        time.sleep(NOTICE_SECONDS)
        return True

    @property
    def enough(self) -> bool:
        """Whether the next line is due, or can't come any more."""
        step = len(self.finished) - 1
        if step < len(self.before) and self.finished[step][: self.part] != self.before[step]:
            self.passed = "the steps before did not do again what they did"
        elif not self.last:
            done, since = [counts[self.part] for counts in self.finished], self.cuts[-1].ends if self.cuts else 0
            self.cut = midway.cut(done, self.row["lines"][self.part], len(midway.wanted(self.row)[self.part]["changes"]), since, midway.meanwhile(self.row, self.part))
        return bool(self.cut or self.passed)

    def end(self, obs: Obs) -> dict[str, Any]:
        if self.passed or not self.last:
            return {"done": False}
        return judge(self.started, self.folder, self.progress.all)


class Repeats:
    """A teacher that first gives the same answers as before and then goes on by itself. `lines` has what the user says after so many of them, each with a hint."""

    def __init__(self, teacher: Teacher, answers: Sequence[Answer], lines: Mapping[int, tuple[str, str]]):
        self.teacher, self.name, self.answers, self.lines, self.given = teacher, teacher.name, answers, lines, []

    def ask(self, talk: Talk, seed: int) -> Answer:
        step = len(self.given)
        if step in self.lines:
            talk.hear(*self.lines[step])
        self.given.append(self.answers[step] if step < len(self.answers) else self.teacher.ask(talk, seed))
        return self.given[-1]


def hint(functions: Sequence[str]) -> str:
    return " ".join([*(HINTS[name] for name in functions if name in HINTS), *([SORTING] if any(switches.SORT in name for name in functions) else [])])


def heard(row: dict[str, Any], number: int) -> tuple[str, str]:
    """What the user says and what the teacher has to know about it, which nobody can tell it before."""
    line, before = row["lines"][number], [change["function"] for change in midway.wanted(row)[number]["changes"]]
    if row["app"] == "settings":
        back = [f"“{switch.name}” {switch.does(change['value'])}" for change in line.get("back", ()) for switch in [switches.BY_ID["settings", change["function"]]]]
        undo = [f"There is no undo in the settings. Before you changed anything, this held: {'; '.join(back)}."] if back else []
    else:
        back = [f"{change['place']['says']}: {home.BY_ID[change['function']].does.format(value=change['value'])}" for change in line.get("back", ())]
        undo = [BY_HAND.format(back="; ".join(back)) if back else UNDO] if line["undo"] else []
    return line["text"], " ".join([*undo, *filter(None, [hint([change["function"] for change in line["changes"] if change["function"] not in before])])])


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
        log, talk = desktop.record(folder / "log.jsonl", episode=folder.name, task=task.id, agent=teacher.name), Talk(task.request, task.hint, task.further)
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
            out.write(json.dumps(row | task.looked(), ensure_ascii=False) + "\n")
            out.flush()
            if kind == "finish" or unusable == TRIES or task.enough:
                break
            if taken >= limit or step >= 2 * limit:
                kind = "limit"
                break
            talk.took(answer, said)
            if task.later():
                screen, obs = settled(desktop, task.cursor)
        Image.fromarray(desktop.screen().pixels).save(folder / "end.png", compress_level=1)
        ended = task.end(desktop.end("finished" if kind == "finish" else "limit"))
    return {"task": task.id, "teacher": teacher.name, **ended, "ended": kind, "actions": taken, "answers": step, "tokens": tokens,
            "thinking": round(thinking, 1), "seconds": round(time.monotonic() - started, 1)}


def solve_in_parts(row: dict[str, Any], worlds: Path, teacher: Teacher, folder: Path, limit: int, seed: int) -> dict[str, Any]:
    """Does a task in which the user says more. Each part has a folder of its own, and the last one has everything from the start."""
    cuts: list[midway.Cut] = []
    answers: list[Answer] = []
    before: list[Any] = []
    for part in range(len(row["lines"]) + 1):
        task, one = InParts(row, worlds, cuts, before), Repeats(teacher, answers, {cut.ends: heard(row, number) for number, cut in enumerate(cuts)})
        out = solve(task, one, folder / str(part), limit + len(answers), seed + part)
        if task.last or not task.cut:
            return out | {"ended": task.passed or out["ended"], "part": part, "cuts": [asdict(cut) for cut in cuts]}
        cuts, answers, before = [*cuts, task.cut], one.given[: task.cut.ends], task.finished[: task.cut.ends + 1]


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
