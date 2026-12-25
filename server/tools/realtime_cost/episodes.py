"""Whole tasks on a real desktop. What the application ends up as decides, not what the model says about it."""

import json
import math
import time
from collections.abc import Callable
from hashlib import sha1
from itertools import count
from pathlib import Path
from typing import Any, TextIO

import numpy as np
from closed_loop.tasks import Click as Target
from closed_loop.tasks import Obs, Task, good
from desktops.desktop import Desktop, Screen
from desktops.episode import Session, run
from desktops.voice import Clip
from PIL import Image
from sd_server.eventlog import Recorder
from sd_server.native.format import Click, ScreenTimer, Settings, to_commands, to_result

from .ask import read, seed_for, spell, split_thought, written_actions

SCREEN = (1280, 720)
REACTION_SECONDS = 0.3
STILL_SECONDS = 0.1
SETTLE_LIMIT_SECONDS = 3.0
TRIES = 3
WAIT_SECONDS = 10
LIVE_LIMIT_SECONDS = 600.0

Ask = Callable[..., dict[str, Any]]


def settled(desktop: Desktop) -> tuple[Screen, Obs]:
    """The screen once it has stopped changing after an input, and the state behind it. Some pages never stop."""
    time.sleep(REACTION_SECONDS)
    end = time.monotonic() + SETTLE_LIMIT_SECONDS
    last = desktop.screen()
    while True:
        time.sleep(STILL_SECONDS)
        screen = desktop.screen()
        if np.array_equal(screen.pixels, last.pixels) or time.monotonic() > end:
            return screen, desktop.observe()
        last = screen


def off_by(at: list[int], task: Task, obs: Obs) -> float | None:
    """How many pixels a click is away from the nearest control that would move the task on."""
    boxes = [obs.rects[name] for action in task.next_actions(obs) if isinstance(action, Target) for name in action.names if name in obs.rects]
    return min((round(math.hypot(*(max(box[i] - at[i], 0, at[i] - box[i + 2]) for i in (0, 1))), 1) for box in boxes), default=None)


class Trial:
    """What every condition shares: an answer is read, carried out and written down in the same way."""

    def __init__(self, task: Task, desktop: Desktop, log: Recorder, folder: Path, answers: TextIO):
        self.task, self.desktop, self.log, self.folder, self.answers = task, desktop, log, folder, answers
        self.history: list[str] = []
        self.sent: list[list[str]] = []
        self.result: dict[str, str] | None = None
        self.screen, self.obs = settled(desktop)

    def note(self, **row: Any) -> None:
        self.answers.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.answers.flush()

    def keep(self, screen: Screen) -> None:
        """Saves a picture for people who look at the run later."""
        Image.fromarray(screen.pixels).save(self.folder / f"screen-{screen.id}.png", compress_level=1)

    def take(self, step: int, reply: dict[str, Any], answered: float) -> str:
        """Carries out what the answer says, waits until it shows, and returns the kind of the answer."""
        thought, answer = split_thought(reply["text"], reply.get("cut", False))
        reading = read(answer, reply.get("cut", False))
        row = {"step": step, "kind": reading.kind, "exact": reading.exact, "why": reading.why, "written": len(written_actions(answer)),
               "action": reading.action and spell(reading.action), **reply, "text": answer, "thought": thought}
        if reading.kind == "action":
            commands = to_commands(reading.action, SCREEN)
            row["useful"] = good(commands[0], self.obs, self.task)
            if isinstance(reading.action, Click):
                row["off_by"] = off_by(commands[0]["at"], self.task, self.obs)
            actions = [self.desktop.send(command, requested=answered, step=step) for command in commands]
            result = to_result([action.wait() for action in actions])
            self.result = {"status": result.status} | ({"code": result.code} if result.code else {})
            row["result"] = self.result
            self.history.append(spell(reading.action))
            self.sent.append([action.id for action in actions])
            self.screen, self.obs = settled(self.desktop)
        elif reading.kind == "finish":
            row["useful"] = self.task.done(self.obs)
            self.log.write("model.status", self.log.at(answered), status="finish", step=step)
        self.note(**row)
        return reading.kind


def one_at_a_time(task: Task, limit: int, condition: str, ask: Ask, request: str | np.ndarray, folder: Path, agent: str) -> dict[str, Any]:
    """The model sees one still screen, answers, and sees the next one only after its action has shown. Nothing moves meanwhile."""
    with Desktop(task.app) as desktop, open(folder / "answers.jsonl", "x", encoding="utf-8") as answers:
        log = desktop.record(folder / f"{folder.name}.jsonl", episode=folder.name, task=task.id, agent=agent, condition=condition)
        trial = Trial(task, desktop, log, folder, answers)
        unusable = 0
        for step in count(1):
            seed = seed_for(task.id, condition, step)
            results = {"results": sum(trial.sent, [])} if trial.sent else {}
            asked = time.monotonic()
            reply = ask(condition=condition, image=trial.screen.pixels, request=request, done=trial.history, seed=seed)
            answered = time.monotonic()
            log.write("model.step", log.at(asked), id=step, end=log.at(answered), screens=[trial.screen.id], **results)
            trial.keep(trial.screen)
            kind = trial.take(step, reply, answered)
            unusable = 0 if kind == "action" else unusable + 1
            if kind == "finish" or unusable == TRIES:
                break
            if len(trial.history) == limit:
                kind = "action limit"
                break
        trial.keep(trial.screen)
        success = task.done(desktop.end("finished" if kind == "finish" else "limit"))
    return {"success": success, "stop": kind, "actions": len(trial.history), "answers": step}


def in_real_time(task: Task, limit: int, ask: Ask, clip: Clip, folder: Path, agent: str) -> dict[str, Any]:
    """The user speaks and the clock runs. If the model is slower than that, it hears the missed seconds one after the other.

    An episode also ends when WAIT_SECONDS of sound brought no action, counted from the end of the request or from the last action.
    """
    about = {}

    def listen(session: Session) -> None:
        desktop, log, zero = session.desktop, session.log, session.voice.zero
        settings = Settings()
        timer, last, since, seen = ScreenTimer(settings), "silent", settings.unit_at(clip.end) + 1, []
        with open(folder / "answers.jsonl", "x", encoding="utf-8") as answers:
            trial = Trial(task, desktop, log, folder, answers)
            for n in count():
                heard = session.voice.hear(zero + n, zero + n + 1)
                if session.over.is_set():
                    last = "time limit"
                    break
                screen, given = desktop.screen(), {}
                if timer.due(n, sha1(screen.pixels).digest()):
                    given["screens"] = [screen.id]
                    seen.append(screen)
                if trial.result:
                    given["results"] = trial.sent[-1]
                asked = time.monotonic()
                reply = ask(audio=heard, image=screen.pixels if "screens" in given else None, result=trial.result,
                            seed=None if n else seed_for(task.id, "live"))
                answered = time.monotonic()
                log.write("model.step", log.at(asked), id=n, end=log.at(answered), audio=[log.at(zero + n), log.at(zero + n + 1)], **given)
                reply["late"] = round(answered - zero - n - 1, 3)
                trial.result = None
                if reply["text"] is None:
                    trial.note(step=n, **reply)
                elif (last := trial.take(n, reply, answered)) == "finish":
                    break
                elif last == "action":
                    last, since = "silent", max(since, n + 1)
                    if len(trial.history) == limit:
                        last = "action limit"
                        break
                if n - since + 1 >= WAIT_SECONDS:
                    break
            for screen in (*seen, trial.screen):
                trial.keep(screen)
        about.update(stop=last, actions=len(trial.history), answers=n + 1)

    listen.__name__ = agent
    success = run(task, listen, folder / f"{folder.name}.jsonl", clips={task.utterance: clip}, limit=LIVE_LIMIT_SECONDS)
    return {"success": success, **about}
