"""The assistant under test (the blue team), built the way `closed_loop.worker` builds it, plus stand-ins that need no GPU.

`scripted`: `closed_loop`'s turn backend over a policy that reads the goal in force from the application state and plays its B(t)
(it never hears anything, so it checks the harness and the judges, nothing else). `fake`: the Qwen3-Omni turn path against a local
chat endpoint that answers like that policy. `cascade-fake`: the real cascade code (recognition, text judge, executor, reflex)
against a local endpoint whose recognizer returns the words red is saying and whose executor answers like that policy.
`cascade` and `qwen`: the real backends, as in eval1.
"""

import os
import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from closed_loop.policy import cascade_prompt, command_line, make_backend, prompt_text
from closed_loop.session import Config
from closed_loop.tasks import Obs
from sd_server.model.qwen_turn import PATIENCE

from .goals import GOAL_KEY, Goal, lookup


class GoalPolicy:
    """Answers with the next step of the goal in force; a task with a fixed `plan` (editor and file-manager tasks) plays it in order;
    `timed` are the goals of time-window tasks, for which it waits until the target shows."""

    def __init__(self, goals: dict[str, Goal], plans: dict[str, tuple], observe: Callable[[], Obs | None], *, latency: float = 0.3, timed: set[str] = frozenset(), seed: int = 0):
        self.goals, self.plans, self.observe, self.latency, self.timed = goals, plans, observe, latency, timed
        self.steps: dict[str, int] = {}
        self.rng = random.Random(seed)

    def line(self) -> str:
        obs = self.observe()
        if obs is None:
            return "none"
        gid = obs.state.get(GOAL_KEY)
        goal = lookup(self.goals, gid)
        if goal.done(obs):
            return "none"
        if gid in self.plans:
            step = self.steps.get(gid, 0)
            if step >= len(self.plans[gid]):
                return "none"
            line = command_line(self.plans[gid][step], obs, self.rng, 0.0)
            if line is not None:
                self.steps[gid] = step + 1
            return line or self.idle(gid)
        for action in goal.next_actions(obs):
            line = command_line(action, obs, self.rng, 0.0)
            if line is not None:
                return line
        return self.idle(gid)

    def idle(self, gid: str | None) -> str:
        """Waiting only makes sense for a goal whose target has yet to appear; otherwise the turn ends."""
        return "wait 100" if gid in self.timed else "none"

    def __call__(self, system: str, frame: object, audio: object, texts: list[str], history: list[dict]):
        time.sleep(self.latency)
        yield self.line()


@dataclass
class BlueConfig:
    backend: str = "scripted"
    cascade: dict = field(default_factory=dict)
    latency: float = 0.3
    temperature: float = 0.2
    turn_seconds: float = 0.25
    turn_patience: float | None = PATIENCE
    unit_seconds: float = 0.25
    gate: str = "boundary"

    def describe(self) -> dict:
        out = {"backend": self.backend, "unit_seconds": self.unit_seconds, "turn_seconds": self.turn_seconds, "turn_patience": self.turn_patience, "gate": self.gate}
        if self.backend == "cascade":
            out["cascade"] = self.cascade
        elif self.backend in ("scripted", "fake", "cascade-fake"):
            out["latency"] = self.latency
        else:
            out["temperature"] = self.temperature
        return out


class Fakes:
    """The local endpoints of the stand-in backends; `heard` returns the words the fake recognizer reports."""

    def __init__(self):
        self.servers: list[Any] = []

    def close(self) -> None:
        for s in self.servers:
            s.close()
        self.servers.clear()


def build(cfg: BlueConfig, goals: dict[str, Goal], plans: dict[str, tuple], timed: set[str], observe: Callable[[], Obs | None], heard: Callable[[float], str],
          fakes: Fakes, seed: int) -> tuple[Any, Config]:
    """The backend and the `closed_loop` config (prompt, turn-taking) for one episode."""
    policy = GoalPolicy(goals, plans, observe, latency=cfg.latency if cfg.backend == "scripted" else 0.0, timed=timed, seed=seed)
    loop = Config(backend=cfg.backend, unit_seconds=cfg.unit_seconds, temperature=cfg.temperature, turn_seconds=cfg.turn_seconds, turn_patience=cfg.turn_patience, gate=cfg.gate)
    pause = resume = lambda: None
    if cfg.backend == "scripted":
        from sd_server.model.turn import TurnBackend

        return TurnBackend(policy, silence_units=loop.silence_units), loop
    if cfg.backend == "fake":
        from bench.fake_vllm import FakeChat

        fake = FakeChat(lambda body: policy.line())
        fakes.servers.append(fake)
        os.environ["SD_OPENAI_URL"] = fake.url
        return make_backend("qwen", silence_units=loop.silence_units, temperature=cfg.temperature, pause=pause, resume=resume, freeze=False), loop
    if cfg.backend == "cascade-fake":
        from sd_server.cascade.fake import FakeOpenAI, Reply

        def chat(body: dict) -> Reply:
            if body.get("max_tokens") == 3:
                return Reply(["complete"])
            time.sleep(cfg.latency)
            return Reply([policy.line() + "\n"])

        fake = FakeOpenAI(chat, transcribe=heard)
        fakes.servers.append(fake)
        options = {"chat_url": fake.url, "chat_model": "fake", "asr_url": fake.url, "asr_model": "fake"}
        loop.backend, loop.turn, loop.prompt, loop.cascade = "cascade", "draft", "cascade:4", options
        return make_backend("cascade", silence_units=loop.silence_units, temperature=0.0, pause=pause, resume=resume, freeze=False,
                            turn_seconds=cfg.turn_seconds, turn_patience=cfg.turn_patience, cascade=options), loop
    if cfg.backend == "cascade":
        loop.turn, loop.prompt, loop.cascade = "draft", cascade_prompt(cfg.cascade), cfg.cascade
        return make_backend("cascade", silence_units=loop.silence_units, temperature=0.0, pause=pause, resume=resume, freeze=False,
                            turn_seconds=cfg.turn_seconds, turn_patience=cfg.turn_patience, cascade=cfg.cascade), loop
    if cfg.backend == "qwen":
        loop.turn, loop.prompt = "draft", "turn"
        return make_backend("qwen", silence_units=loop.silence_units, temperature=cfg.temperature, pause=pause, resume=resume, freeze=False, turn="draft",
                            turn_seconds=cfg.turn_seconds, turn_patience=cfg.turn_patience), loop
    raise ValueError(cfg.backend)


def system_prompt(loop: Config) -> str:
    from sd_server.model.prompt import SYSTEM_PROMPT

    return (prompt_text(loop.prompt) if loop.prompt else SYSTEM_PROMPT) + loop.prompt_extra


def commit() -> str:
    version = os.environ.get("SD_VERSION")
    if version:
        return version
    import subprocess
    from pathlib import Path

    out = subprocess.run(["git", "-C", str(Path(__file__).parent), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True)
    dirty = subprocess.run(["git", "-C", str(Path(__file__).parent), "status", "--porcelain", "--", "../../src"], capture_output=True, text=True).stdout.strip()
    return (out.stdout.strip() or "unknown") + ("-dirty" if dirty else "")

