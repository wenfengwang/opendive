"""Runs a task from the first spoken word to the final check. The user speaks in real time and never waits for the agent."""

import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np
from closed_loop.apps import App, WebApp
from closed_loop.tasks import Action, Click, Drag, Key, MoveTo, Obs, Release, Say, Scroll, Task, Type
from sd_server.eventlog import Recorder

from .desktop import Desktop
from .voice import SILENT, WORD_ERR_SECONDS, Clip, Voice

LOOK_SECONDS = 0.05
PAUSE_SECONDS = 0.5
SHOW_SECONDS = 0.4
SETTLE_SECONDS = 0.5
LIMIT_SECONDS = 120.0


def lines(task: Task) -> list[str]:
    """Everything the user says, the request first."""
    return [task.utterance, *(line for line, _ in task.cues())]


def said(obs: Obs) -> int:
    """How many lines the user has said after the request."""
    return obs.state.get("cue", 0)


def due(task: Task, obs: Obs) -> bool:
    """Whether the user says the next line now."""
    condition = [when for _, when in task.cues()][said(obs):][:1]
    return any(when is None or when(obs) for when in condition)


class User:
    """Says the request, and each further line as soon as the state calls for it, even in the middle of an action."""

    def __init__(self, task: Task, desktop: Desktop, voice: Voice, clips: Mapping[str, Clip] | None, log: Recorder, over: threading.Event):
        self.task, self.desktop, self.voice, self.clips, self.log, self.over = task, desktop, voice, clips, log, over
        self._lock = threading.Lock()
        self._speaking = True
        self._times: list[tuple[float, float]] = []
        self._ends: list[float] = []
        self.quiet_since = 0.0

    def talk(self) -> None:
        request, *more = lines(self.task)
        self._say(0, request)
        self.over.wait(self.task.cue_delay)
        for number, line in enumerate(more, 1):
            while not self._begins() and not self.over.wait(LOOK_SECONDS):
                pass
            self._say(number, line)

    def quiet(self) -> Obs | None:
        """The state of the desktop, or None while the user speaks or is about to."""
        with self._lock:
            obs = self.desktop.observe()
            return None if self._speaking or due(self.task, obs) else obs

    def heard(self, until: float) -> int | None:
        """How many lines somebody has heard to the end who knows the sound up to this monotonic time, or None in the middle of one."""
        ends = [end for begin, end in [*self._times] if begin + WORD_ERR_SECONDS <= until]
        return None if ends and ends[-1] > until else len(ends)

    def complete(self, until: float) -> int:
        """How many lines the same person has heard to the end, also in the middle of the next one."""
        return sum(end <= until for _, end in [*self._times])

    def last(self) -> tuple[int, float]:
        """How many lines have begun, and when the last word of the last one is over."""
        return len(self._times), self._ends[-1] if self._ends else 0.0

    def words(self, until: float) -> int:
        """How many words of the last line the same person has heard to the end."""
        return sum(end + WORD_ERR_SECONDS <= until for end in self._ends)

    def _begins(self) -> bool:
        with self._lock:
            self._speaking = due(self.task, self.desktop.observe())
            return self._speaking

    def _say(self, number: int, line: str) -> None:
        if self.over.is_set():
            return
        clip = SILENT if self.clips is None else self.clips[line]
        start = self.voice.say(clip)
        self._ends = [start + word["end"] for word in clip.words]
        self._times.append((start + (clip.words[0]["t"] if clip.words else 0.0), start + clip.asked))
        if number == 0:
            self.desktop.start_clock(start + clip.end)
        for word in clip.words:
            t, end = start + word["t"], start + word["end"]
            # A word goes into the log once it has been said, so the log has no words that the end of the episode cut off.
            if self.over.wait(max(0.0, end - time.monotonic())):
                return
            self.log.write("user.word", self.log.at(t), end=self.log.at(end), text=word["text"], line=str(number + 1), err=WORD_ERR_SECONDS)
        with self._lock:
            if number:
                self.desktop.annotate(cue=number)
            self._speaking, self.quiet_since = False, time.monotonic()


@dataclass(frozen=True)
class Session:
    """What an agent works with. It returns when it is done, and soon after `over` is set.

    A model hears `voice`, looks at screenshots, sends commands, sees their results and logs its steps in `log`.
    The task, the user and `desktop.observe` are for reference solutions only.
    """

    task: Task
    desktop: Desktop
    voice: Voice
    user: User
    log: Recorder
    over: threading.Event


Agent = Callable[[Session], None]


def opened(task: Task) -> App:
    """The task's application. Every task starts at a second of its own, so the minute on the web desktop can change at any point of an episode."""
    app = task.app
    if isinstance(app, WebApp) and app.page.startswith("world/"):
        app = replace(app, query=f"{app.query}&sec={int(sha256(task.id.encode()).hexdigest(), 16) % 60}")
    return app


def nothing(session: Session) -> None:
    session.over.wait()


def reference(session: Session) -> None:
    """Shows that a task can be done. It reads the state, but it waits until the user has clearly finished before it acts on a line."""
    task, desktop, user, over = session.task, session.desktop, session.user, session.over
    plan = [*task.plan]
    while not over.wait(LOOK_SECONDS):
        obs = user.quiet()
        if obs is None or time.monotonic() < user.quiet_since + PAUSE_SECONDS:
            continue
        if said(obs) == len(task.cues()) and task.done(obs):
            return
        wanted = (plan if task.plan else task.next_actions(obs))[:1]
        if not wanted:
            continue
        if isinstance(wanted[0], Say):
            now = session.log.at(time.monotonic())
            session.log.write("model.speech", now, end=now, text=wanted[0].text)
            desktop.annotate(said=[*obs.state.get("said", ()), wanted[0].text])
        elif command := to_command(wanted[0], obs):
            action = desktop.send(command)
            while action.open and not over.wait(LOOK_SECONDS):
                now = user.quiet()
                if now and said(now) > said(obs) and wanted[0] not in task.next_actions(now):
                    desktop.cancel()
            plan = plan[1:]
            over.wait(SHOW_SECONDS)


def to_command(action: Action, obs: Obs) -> dict[str, Any] | None:
    """None if the element the action is about is not on the screen."""
    if isinstance(action, Click | Drag | MoveTo):
        box = next((obs.rects[name] for name in action.names if name in obs.rects), None)
        if box is None:
            return None
        x, y = round((box[0] + box[2]) / 2), round((box[1] + box[3]) / 2)
        if isinstance(action, Click):
            return {"type": "computer.click", "at": [x, y], "button": "left", "count": action.count}
        axes = {"x": {"absolute": x}, "y": {"absolute": y}}
        return {"type": "computer.drag", "button": "left", **axes} if isinstance(action, Drag) else {"type": "computer.move", **axes}
    if isinstance(action, Type):
        return {"type": "computer.text", "text": action.text}
    if isinstance(action, Key):
        return {"type": "computer.hotkey", "keys": action.keys[0].split("+")}
    if isinstance(action, Scroll):
        return {"type": "computer.scroll", "dx": 0, "dy": action.sign * action.pixels}
    if isinstance(action, Release):
        return {"type": "computer.release"}
    raise ValueError(f"no command for {action}")


def run(task: Task, agent: Agent, path: str | Path, *, clips: Mapping[str, Clip] | None = None, limit: float = LIMIT_SECONDS,
        facts: Callable[[dict[str, Any]], dict[str, Any]] = dict, pointer: bool = False, background: np.ndarray | None = None,
        prepare: Callable[[Desktop], None] | None = None) -> bool:
    """Runs one episode, logs it in `path` and returns whether the task was done at the end. Without `clips` the user makes no sound.

    `facts` and `pointer` are as for a desktop, `background` is as for a voice. `prepare` gets the desktop before the episode begins.
    """
    with Desktop(opened(task), facts, pointer=pointer) as desktop:
        if prepare:
            prepare(desktop)
        return task.done(play(task, desktop, agent, path, clips=clips, limit=limit, background=background))


def play(task: Task, desktop: Desktop, agent: Agent, path: str | Path, *, clips: Mapping[str, Clip] | None = None, limit: float = LIMIT_SECONDS,
         background: np.ndarray | None = None) -> Obs:
    """The same on a desktop that is already open. Returns the state it ends with."""
    over = threading.Event()
    with ThreadPoolExecutor(2) as pool:
        log = desktop.record(path, episode=Path(path).stem, task=task.id, agent=agent.__name__)
        voice = Voice(background)
        user = User(task, desktop, voice, clips, log, over)
        talking = pool.submit(user.talk)
        talking.add_done_callback(lambda ended: ended.exception() and over.set())
        working = pool.submit(agent, Session(task, desktop, voice, user, log, over))
        try:
            finished = working in wait([working], limit).done
        finally:
            over.set()
        talking.result()
        working.result()
        desktop.cancel()
        time.sleep(SETTLE_SECONDS)
        return desktop.end("finished" if finished else "limit")
