"""One card, from the first sound a person makes to the end. A model hears it in real time and works on an isolated desktop."""

import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from desktops.desktop import Desktop
from desktops.episode import SETTLE_SECONDS, Session
from desktops.voice import SILENT
from native_eval.link import Remote
from native_eval.play import play
from PIL import Image
from realtime_cost.episodes import Ending, Limits, Watched
from realtime_cost.model import ModelFailed
from sd_server import eventlog
from sd_server.native.format import Action, Result
from sd_server.native.stream import Step

from .cards import Card, claimed
from .person import CHUNK_SECONDS, Microphone, Person, spoken

CONDITION = "live-trained"
MOST_ACTIONS = 100
SOUND_ERR_SECONDS = 0.1
LATE_SECONDS = 0.5
STOPPED, TIME, LOST, FULL = "stopped by the person", "time limit", "connection lost", "context full"
REASONS = {STOPPED: "finished", LOST: "error"}


class Trial:
    """Any thread may call `stop`, and no action leaves after it has returned. `microphone` needs its first sound before `run`."""

    def __init__(self, card: Card, language: str, desktop: Desktop, engine: Remote, folder: Path, keep: bool = False):
        self.card, self.task, self.desktop, self.engine, self.folder = card, card.on(language), desktop, engine, folder
        self.over = threading.Event()
        self.reason = ""
        self.microphone = Microphone(self.over, keep)
        self.path = folder / f"{folder.name}.jsonl"
        self._lock = threading.Lock()
        self._log = desktop.record(self.path, episode=folder.name, task=self.task.id, agent=engine.name)

    def stop(self, reason: str) -> None:
        with self._lock:
            if not self.over.is_set():
                self.reason = reason
                self.over.set()
                self.desktop.cancel()

    def run(self) -> dict[str, Any]:
        """Returns what is known about the card before the person has judged it."""
        session = Session(self.task, self.desktop, self.microphone, Person(), self._log, self.over)
        ending = Ending(session, Limits(MOST_ACTIONS), SILENT, self.engine.settings)
        pictures: dict[int, Image.Image] = {}
        clock = threading.Timer(self.card.seconds, self.stop, [TIME])
        clock.start()
        try:
            with open(self.folder / "answers.jsonl", "x", encoding="utf-8") as answers:
                watched = Watched(Door(self), session, ending, answers)
                stop = play(watched, replace(session, over=watched), pictures)
            self.stop(FULL if stop == FULL else ending.reason)
        except ConnectionError as error:
            raise ModelFailed("the model process is gone") from error
        finally:
            clock.cancel()
            self.stop("error")
        time.sleep(SETTLE_SECONDS)
        last = self.desktop.screen()
        for screen, picture in {**pictures, last.id: Image.fromarray(last.pixels)}.items():
            picture.save(self.folder / f"screen-{screen}.png", compress_level=1)
        for start, end in spoken(self.microphone.levels):
            self._log.write("user.sound", self._log.at(self.microphone.zero + start), end=self._log.at(self.microphone.zero + end), err=SOUND_ERR_SECONDS)
        obs = self.desktop.end(REASONS.get(self.reason, "limit"))
        log = eventlog.load(self.path)
        return {
            "task": self.task.id, "condition": CONDITION, "agent": self.engine.name, "success": self.card.success(self.task, obs, log), "stop": claimed(log) or self.reason,
            "ended": self.reason, "actions": ending.actions, "answers": ending.units, "sound": round(CHUNK_SECONDS * len(self.microphone.levels), 2),
            "breaks": sum(wait > LATE_SECONDS for wait in self.microphone.waits), "latest": round(max(self.microphone.waits, default=0.0), 2),
        }


class Door:
    """The engine, behind a door for its actions that closes when the card is over."""

    def __init__(self, trial: Trial):
        self.trial, self.settings = trial, trial.engine.settings

    def start(self) -> None:
        self.trial.engine.start()

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool], only_listen: bool = False) -> Step:
        def through(action: Action) -> bool:
            with self.trial._lock:
                return not self.trial.over.is_set() and send(action)

        return self.trial.engine.step(sound, screen, result, through, only_listen)
