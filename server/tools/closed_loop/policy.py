"""Backends for the closed loop: the Qwen3-Omni turn backend, and a scripted policy that stands in for a model.

The scripted policy reads the task's own state (so it is a perfect perceiver) and writes the next step, with a configurable
latency, aim error and slip rate. It checks the harness, the gate, the pause control and the grading; it says nothing about any model.
"""

import json
import os
import random
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from sd_server.model.openai_chat import OpenAIChat
from sd_server.model.prompt import TURN_PROMPT
from sd_server.model.qwen_turn import PATIENCE, qwen_backend
from sd_server.model.turn import TurnBackend

from .tasks import Click, Drag, Key, MoveTo, Obs, Release, Say, Scroll, Task, Type

PROMPTS = [Path(__file__).parent, Path(__file__).parents[1] / "explore_d"]


def with_pause(respond: Callable[..., Iterator[str]], pause: Callable[[], None], resume: Callable[[], None]) -> Callable[..., Iterator[str]]:
    def wrapped(*args: object) -> Iterator[str]:
        pause()
        try:
            yield from respond(*args)
        finally:
            resume()

    return wrapped


REMINDER = " Look at the screen now. If the request is done, answer none."


def qwen_respond(temperature: float, reminder: bool = False) -> Callable[..., Iterator[str]]:
    chat = OpenAIChat(os.environ.get("SD_OPENAI_URL", "http://127.0.0.1:8000/v1"), os.environ.get("SD_OPENAI_MODEL", "qwen3omni"),
                      temperature=temperature, extra=json.loads(os.environ.get("SD_OPENAI_EXTRA", "{}")))
    if not reminder:
        return chat

    def respond(system: str, frame: object, audio: object, texts: list[str], history: list[dict]) -> Iterator[str]:
        return chat(system, frame, audio, [t + REMINDER if t.startswith("Command results") else t for t in texts], history)

    return respond


def command_line(action: object, obs: Obs, rng: random.Random, aim_sigma: float) -> str | None:
    if isinstance(action, (Click, Drag, MoveTo)):
        name = next((n for n in action.names if n in obs.rects), None)
        if name is None:
            return None
        x1, y1, x2, y2 = obs.rects[name]
        x = (x1 + x2) / 2 + rng.gauss(0, aim_sigma)
        y = (y1 + y2) / 2 + rng.gauss(0, aim_sigma)
        verb = ("double" if action.count == 2 else "click") if isinstance(action, Click) else "drag" if isinstance(action, Drag) else "move"
        return f"{verb} {min(max(x, 0), 1279) / 1280 * 1000:.0f},{min(max(y, 0), 719) / 720 * 1000:.0f}"
    if isinstance(action, Release):
        return "release"
    if isinstance(action, Type):
        return 'type "' + action.text.replace('"', '\\"') + '"'
    if isinstance(action, Say):
        return 'say "' + action.text.replace('"', '\\"') + '"'
    if isinstance(action, Key):
        key = action.keys[0]
        return f"hotkey {key}" if "+" in key else f"press {key}"
    if isinstance(action, Scroll):
        return f"scroll {action.pixels * action.sign}"
    return None


class ScriptedPolicy:
    """`idle` is the answer when nothing can be done yet but the task is not done; `none` ends the turn."""

    def __init__(self, task: Task, observe: Callable[[], Obs | None], *, latency: float = 0.4, jitter: float = 0.1, aim_sigma: float = 0.0, slip: float = 0.0, seed: int = 0, idle: str = "none"):
        self.task, self.observe, self.latency, self.jitter, self.aim_sigma, self.slip, self.idle = task, observe, latency, jitter, aim_sigma, slip, idle
        self.rng = random.Random(seed)
        self.step = 0

    def _actions(self, obs: Obs | None) -> list[object]:
        if obs is None or self.task.done(obs):
            return []
        if self.task.plan:
            return [self.task.plan[self.step]] if self.step < len(self.task.plan) else []
        return self.task.next_actions(obs)

    def __call__(self, system: str, frame: object, audio: object, texts: list[str], history: list[dict]) -> Iterator[str]:
        obs = self.observe()
        time.sleep(max(0.0, self.rng.gauss(self.latency, self.jitter)))
        actions = self._actions(obs)
        line = command_line(actions[0], obs, self.rng, self.aim_sigma) if actions else None
        if line is not None and self.task.plan:
            self.step += 1
        if line is None:
            yield "none" if obs is None or self.task.done(obs) else self.idle
        elif self.rng.random() < self.slip:
            yield f"click {self.rng.randint(0, 1000)},{self.rng.randint(0, 1000)}"
        else:
            yield line


def cascade_from(options: dict, turn_seconds: float, turn_patience: float | None):
    from sd_server.cascade.backend import cascade_backend

    given = dict(options)
    given.pop("guide", None)
    return cascade_backend(given.pop("chat_url"), given.pop("chat_model"), given.pop("asr_url", "http://127.0.0.1:30001/v1"), given.pop("asr_model", "Qwen/Qwen3-ASR-1.7B"),
                           seconds=turn_seconds, patience=turn_patience, **given)


def make_backend(kind: str, *, silence_units: int, temperature: float, pause: Callable[[], None], resume: Callable[[], None], freeze: bool, reminder: bool = False,
                 task: Task | None = None, observe: Callable[[], Obs | None] | None = None, turn: str = "silence", stop: str = "none", turn_seconds: float = 0.25, turn_patience: float | None = PATIENCE,
                 cascade: dict | None = None, **scripted: float):
    if kind == "cascade":
        assert not freeze and not reminder and stop == "none" and cascade
        return cascade_from(cascade, turn_seconds, turn_patience)
    if kind == "qwen" and turn == "draft":
        assert not freeze and not reminder
        return qwen_backend(os.environ.get("SD_OPENAI_URL", "http://127.0.0.1:8000/v1"), os.environ.get("SD_OPENAI_MODEL", "qwen3omni"), "draft", turn_seconds, stop, temperature, turn_patience)
    if kind == "qwen":
        respond: Callable[..., Iterator[str]] = qwen_respond(temperature, reminder)
    elif kind == "scripted":
        assert task is not None and observe is not None
        respond = ScriptedPolicy(task, observe, **scripted)
    else:
        raise ValueError(kind)
    if freeze:
        respond = with_pause(respond, pause, resume)
    return TurnBackend(respond, silence_units=silence_units)


def cascade_prompt(options: dict) -> str:
    """The prompt name of the cascade with `options`: `cascade:LINES`, or `cascade:LINES:guide` when `guide` is set."""
    return f"cascade:{options.get('lines', 4)}" + (":guide" if options.get("guide") else "")


def prompt_text(name: str) -> str:
    if name == "turn":
        return TURN_PROMPT
    if name.startswith("cascade"):
        from sd_server.cascade.prompt import executor_prompt

        lines, _, guide = name.partition(":")[2].partition(":")
        return executor_prompt(int(lines or 4), guide=guide == "guide")
    return next(d / name for d in PROMPTS if (d / name).exists()).read_text()
