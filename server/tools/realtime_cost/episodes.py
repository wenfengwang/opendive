"""Whole tasks on a real desktop. What the application ends up as decides, not what the model says about it."""

import json
import math
import time
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from hashlib import sha1
from itertools import count
from pathlib import Path
from typing import Any, NamedTuple, TextIO

import numpy as np
import osworld.exam
from closed_loop.tasks import Click as Target
from closed_loop.tasks import Obs, Task, good
from desktop_programs import alone
from desktops.desktop import Desktop, Screen
from desktops.episode import Session, run, said
from desktops.voice import Clip
from native_eval.link import Remote
from native_eval.play import play
from PIL import Image
from sd_server.eventlog import Recorder
from sd_server.native.format import ACTION, Action, Click, Reply, Result, ScreenTimer, Settings, Status, TypeText, to_commands, to_result
from sd_server.native.stream import Step
from unseen_programs import tasks as unseen

from . import apps, office, pages
from .ask import read, seed_for, spell, split_thought, written_actions
from .model import ModelFailed

REACTION_SECONDS = 0.3
STILL_SECONDS = 0.1
SETTLE_LIMIT_SECONDS = 3.0
TRIES = 3

Ask = Callable[..., dict[str, Any]]


class Limits(NamedTuple):
    """What ends a live run. The seconds without an action are seconds of sound, counted from the user's last word or the last action.

    `after` is the number of units that follow once the model has said that the task is over.
    """

    actions: int
    seconds_without_action: float = 10
    seconds: float = 600
    after: int = 0


OSWORLD_LIMITS = Limits(actions=100, seconds_without_action=30, seconds=360)
NOBODY_LIMITS = Limits(actions=24, seconds_without_action=60, seconds=60, after=60)
PAGE_LIMITS = Limits(actions=24, seconds=90, after=90)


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


def judged(action: Action, task: Task, obs: Obs) -> dict[str, Any]:
    """Whether the action moves the task on, and whether the task was already done before it. In real applications and in those that a model wrote, only the end of a run is judged."""
    if not isinstance(task, Task):
        return {"action": spell(action)}
    command = to_commands(action, task.app.size)[0]
    return {"action": spell(action), "useful": good(command, obs, task), "done": task.done(obs)} | ({"off_by": off_by(command["at"], task, obs)} if isinstance(action, Click) else {})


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
            row |= judged(reading.action, self.task, self.obs)
            actions = [self.desktop.send(command, requested=answered, step=step) for command in to_commands(reading.action, self.task.app.size)]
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


def one_at_a_time(task: Task, limit: int, condition: str, ask: Ask, request: str | np.ndarray, folder: Path, agent: str, pointer: bool = False) -> dict[str, Any]:
    """The model sees one still screen, answers, and sees the next one only after its action has shown. Nothing moves meanwhile."""
    with Desktop(task.app, pointer=pointer) as desktop, open(folder / "answers.jsonl", "x", encoding="utf-8") as answers:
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
            if isinstance(task, pages.Task) and task.judged(trial.obs):
                kind = "judged"
                break
            unusable = 0 if kind == "action" else unusable + 1
            if kind == "finish" or unusable == TRIES:
                break
            if len(trial.history) == limit:
                kind = "action limit"
                break
        trial.keep(trial.screen)
        success = task.done(desktop.end("finished" if kind == "finish" else "limit"))
    return {"success": success, "stop": kind, "actions": len(trial.history), "answers": step}


class Ending:
    """Why a live run is over, if it is."""

    def __init__(self, session: Session, limits: Limits, request: Clip, settings: Settings):
        self.session, self.limit, self.wait = session, limits.actions, limits.seconds_without_action / settings.unit_seconds
        self.since, self.unit_seconds = settings.unit_at(request.end) + 1, settings.unit_seconds
        self.units = self.actions = 0
        self.talking = False

    def count(self, kind: str | None) -> None:
        talking, acted = self.session.user.quiet() is None, kind == "action"
        self.units += 1
        self.actions += acted
        if acted or talking or self.talking:
            self.since = max(self.since, self.units)
        self.talking = talking

    @property
    def half_over(self) -> bool:
        return 2 * self.actions >= self.limit or 2 * (self.units - self.since) >= self.wait

    @property
    def reason(self) -> str | None:
        if self.session.over.is_set():
            return "time limit"
        if self.actions == self.limit:
            return "action limit"
        return "silent" if self.units - self.since >= self.wait else None


class Judged(Ending):
    """A live run on a page that judges itself goes on until it has, whatever the model says or does."""

    @property
    def reason(self) -> str | None:
        return "time limit" if self.session.over.is_set() else "judged" if self.session.task.judged(self.session.desktop.observe()) else None


def in_real_time(task: Task, limits: Limits, ask: Ask, clips: Mapping[str, Clip], folder: Path, agent: str, pointer: bool = False) -> dict[str, Any]:
    """The user speaks and the clock runs. If the model is slower than that, it hears the missed seconds one after the other."""
    about = {}

    def listen(session: Session) -> None:
        desktop, log, zero = session.desktop, session.log, session.voice.zero
        settings = Settings()
        timer, ending, last, seen = ScreenTimer(settings), Ending(session, limits, clips[task.utterance], settings), "silent", []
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
                trial.result = kind = None
                if reply["text"] is None:
                    trial.note(step=n, **reply)
                else:
                    last = kind = trial.take(n, reply, answered)
                if kind == "finish" and said(desktop.observe()) == len(task.cues()):
                    break
                if kind == "action":
                    last = "silent"
                ending.count(kind)
                if ending.reason:
                    last = last if ending.reason == "silent" else ending.reason
                    break
            for screen in (*seen, trial.screen):
                trial.keep(screen)
        about.update(stop=last, actions=len(trial.history), answers=n + 1)

    listen.__name__ = agent
    success = run(task, listen, folder / f"{folder.name}.jsonl", clips=clips, limit=limits.seconds, pointer=pointer)
    return {"success": success, **about}


class Watched:
    """A trained model's engine. Each action is judged at the moment it is sent, which the model never learns.

    For the loop in native_eval it is also what says that the run is over. With `waits` the model can only listen until the user has finished.
    """

    def __init__(self, engine: Remote, session: Session, ending: Ending, answers: TextIO, waits: bool = False):
        self.engine, self.settings, self.waits = engine, engine.settings, waits
        self.session, self.ending, self.answers = session, ending, answers

    def start(self) -> None:
        self.engine.start()

    def is_set(self) -> bool:
        return self.ending.reason is not None

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool]) -> Step:
        task, desktop, seen = self.session.task, self.session.desktop, {}

        def watch(action: Action) -> bool:
            obs = desktop.observe()
            if isinstance(action, Status):
                seen.update(kind=action.value, action=spell(action), **({"useful": task.done(obs)} if action.value == "finish" and isinstance(task, Task) else {}))
            else:
                seen.update(kind="action", **judged(action, task, obs))
                desktop.annotate(acts=self.ending.actions + 1, typed=len(action.text) if isinstance(action, TypeText) else 0)
            return send(action)

        unit = self.ending.units
        end = self.session.voice.zero + (unit + 1) * self.settings.unit_seconds
        waits = self.waits and not self.session.user.heard(end)
        try:
            done = self.engine.step(sound, screen, result, watch, waits)
        except (EOFError, ConnectionError) as error:
            raise ModelFailed("the model process is gone") from error
        if waits and done.reply != Reply():
            raise SystemExit("the model did something although it could only listen, so its side doesn't know --wait yet")
        if not (seen or waits) and (done.reply.speech_ends or ACTION in done.wrote):
            seen["kind"] = "talk" if done.reply.speech_ends else "unreadable"
        row = {"step": unit, **seen, "written": int("action" in seen), "exact": True, "wrote": done.wrote, "problem": done.problem, "late": round(time.monotonic() - end, 3)}
        self.answers.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.ending.count(seen.get("kind"))
        if seen.get("kind") in ("finish", "impossible") or self.ending.half_over:
            # Some users wait with what they want to add until a part is done. If that takes too long, they say it anyway. The number tells after which line.
            desktop.annotate(overdue=self.session.user.last()[0])
        return done


def trained(task: Task | osworld.tasks.Task | office.Task | unseen.Task | apps.Task | alone.Task | pages.Task, limits: Limits, engine: Remote, clips: Mapping[str, Clip], folder: Path, agent: str, pointer: bool = False,
            background: np.ndarray | None = None, waits: bool = False, ends: Callable[..., Ending] = Ending, turn: AbstractContextManager = nullcontext()) -> dict[str, Any]:
    """A trained model in the format and the loop that all trained models use, under the same rules as in_real_time. `ends` says when the run is over, and `turn` is for office.run and alone.run."""
    about = {}

    def act(session: Session) -> None:
        pictures: dict[int, Image.Image] = {}
        ending = ends(session, limits, clips[task.utterance], engine.settings)
        with open(folder / "answers.jsonl", "x", encoding="utf-8") as answers:
            watched = Watched(engine, session, ending, answers, waits)
            stop = play(watched, replace(session, over=watched), pictures, limits.after)
        last = session.desktop.screen()
        for screen, picture in {**pictures, last.id: Image.fromarray(last.pixels)}.items():
            picture.save(folder / f"screen-{screen}.png", compress_level=1)
        about.update(stop=ending.reason if stop == "limit" else stop, actions=ending.actions, answers=ending.units)

    act.__name__ = agent
    path = folder / f"{folder.name}.jsonl"
    if isinstance(task, Task | pages.Task):
        result = {"success": run(task, act, path, clips=clips, limit=limits.seconds, pointer=pointer, background=background)}
    elif isinstance(task, office.Task):
        result = office.run(task, act, path, clips=clips, limit=limits.seconds, pointer=pointer, turn=turn)
    elif isinstance(task, alone.Task):
        result = alone.run(task, act, path, clips=clips, limit=limits.seconds, pointer=pointer, turn=turn)
    elif isinstance(task, unseen.Task):
        result = unseen.run(task, act, path, clips=clips, limit=limits.seconds, pointer=pointer)
    elif isinstance(task, apps.Task):
        result = apps.run(task, act, path, clips=clips, limit=limits.seconds, pointer=pointer)
    else:
        score = osworld.exam.run(task, act, path, clips=clips, limit=limits.seconds, pointer=pointer)
        result = {"success": score == 1, "score": score}
    return {**result, **about}
