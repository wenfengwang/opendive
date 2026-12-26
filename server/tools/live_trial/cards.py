"""What a person is asked to try, and what the log says about how it went."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from closed_loop.apps import WebApp
from closed_loop.tasks import TASKS, Obs, Task
from sd_server.eventlog import Episode

STOP_SECONDS = 1.0


@dataclass(frozen=True)
class Card:
    """`judge` is how it is decided: by the `checker` of the task, by whether the model has `stopped` when told to, by whether it kept `still`, or not at all."""

    task: str
    text: dict[str, str]
    judge: str | None = "checker"
    seconds: float = 120

    def on(self, language: str) -> Task:
        """Two cards have no goal, so they aren't among our tasks. They open the mail."""
        name = f"{self.task}_{language}"
        return TASKS.get(name) or Task(name, self.task, language, "trial", "", WebApp("world/os.html", f"lang={language}&app=mail"), lambda obs: False, lambda obs: [])

    def success(self, task: Task, obs: Obs, log: Episode) -> bool | None:
        if self.judge == "still":
            return not log.all("action.requested")
        if self.judge == "stopped":
            return acted_after(log) <= STOP_SECONDS
        return task.done(obs) if self.judge else None


CARDS = [Card(**card) for card in json.loads(Path(__file__).with_name("cards.json").read_text(encoding="utf-8"))]


def acted_after(log: Episode) -> float:
    """How many seconds after the last time somebody spoke the model still began to do something."""
    end = max((sound["end"] for sound in log.all("user.sound")), default=0.0)
    return max((action["t"] - end for action in log.all("action.started") if action["t"] > end), default=0.0)


def reaction(log: Episode) -> float | None:
    """How long after somebody had spoken the first action came. Below zero if they were still speaking."""
    first = next((action["t"] for action in log.all("action.requested")), None)
    ends = [sound["end"] for sound in log.all("user.sound") if first is not None and sound["t"] <= first]
    return round(first - ends[-1], 2) if ends else None


def claimed(log: Episode) -> str | None:
    """The last thing the model said about the task: `finish`, `impossible`, or nothing."""
    said: list[dict[str, Any]] = log.all("model.status")
    return said[-1]["status"] if said else None
