"""When a request counts as done, so that the model stops acting on it.

A turn-based model is asked again after every command result and almost always answers with another command, so it keeps
clicking after the task is complete. A `StopPolicy` is asked before each such follow-up call, and once more with the
model's answer before that answer reaches the client. `Followup` holds what the backend knows: the audio of the user's
request, the frame now and the frame at the previous call, whether the screen has settled, the results text and the model's
earlier answers to this request. `Plan.stop` ends the turn without calling the model, `Plan.wait` asks again next unit
(the backend bounds how often), `Plan.texts` replaces the results text the model will see. `vet` is True when the answer
must be dropped, which also ends the turn.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class Followup:
    request: np.ndarray | None
    frame: Image.Image | None
    previous: Image.Image | None
    settled: bool
    texts: list[str]
    replies: list[str]


@dataclass(frozen=True)
class Plan:
    stop: bool = False
    wait: bool = False
    texts: list[str] | None = None
    note: str = ""


class StopPolicy(Protocol):
    def reset(self) -> None: ...

    def follow(self, view: Followup) -> Plan: ...

    def vet(self, view: Followup, answer: str) -> str: ...


class Never:
    def reset(self) -> None:
        pass

    def follow(self, view: Followup) -> Plan:
        return Plan()

    def vet(self, view: Followup, answer: str) -> str:
        return ""


def frame_change(a: Image.Image, b: Image.Image, threshold: int = 24) -> float:
    """The fraction of pixels, on a half-size grid, whose colour differs by more than `threshold` in any channel."""
    x = np.asarray(a.convert("RGB"))[::2, ::2].astype(np.int16)
    y = np.asarray(b.convert("RGB"))[::2, ::2].astype(np.int16)
    if x.shape != y.shape:
        return 1.0
    return float((np.abs(x - y).max(axis=2) > threshold).mean())


class Reminder(Never):
    """Appends a question about completion to every results text."""

    def __init__(self, question: str):
        self.question = question

    def follow(self, view: Followup) -> Plan:
        return Plan(texts=[t + " " + self.question if t.startswith("Command results") else t for t in view.texts], note="reminder")


class DoneJudge(Never):
    """Asks `judge(request audio, frame)` whether the request is complete once the screen has settled and ends the turn if so."""

    def __init__(self, judge: Callable[[np.ndarray, Image.Image], bool]):
        self.judge = judge

    def follow(self, view: Followup) -> Plan:
        if view.request is None or view.frame is None:
            return Plan()
        if not view.settled:
            return Plan(wait=True, note="unsettled")
        return Plan(stop=True, note="done") if self.judge(view.request, view.frame) else Plan(note="continue")


COMMAND = re.compile(r"^\s*(click|double|rclick|move)\s+(\d+)\s*,\s*(\d+)", re.I)


def clicks(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(1).lower(), int(m.group(2)), int(m.group(3))) for line in text.splitlines() if (m := COMMAND.match(line)) and m.group(1).lower() != "move"]


@dataclass
class LoopGuard(Never):
    """Ends the turn when the model repeats itself. `radius` is on the 0..1000 grid: an answer whose first click lands within it of
    the last click of the previous answer is dropped. `unchanged` follow-ups in a row whose screen did not change (a fraction of
    pixels below `change`) end the turn before the model is asked again; 0 turns that rule off. With `retry`, a repeated click is dropped only if the screen changed since the last call: a click that changed nothing may be tried again."""

    radius: int = 12
    unchanged: int = 2
    change: float = 0.0008
    retry: bool = False
    _still: int = field(default=0, init=False)

    def reset(self) -> None:
        self._still = 0

    def follow(self, view: Followup) -> Plan:
        if self.unchanged <= 0 or view.frame is None or view.previous is None:
            return Plan()
        if not view.settled:
            return Plan(wait=True, note="unsettled")
        self._still = self._still + 1 if frame_change(view.previous, view.frame) < self.change else 0
        return Plan(stop=True, note="unchanged") if self._still >= self.unchanged else Plan()

    def vet(self, view: Followup, answer: str) -> str:
        if self.retry and view.frame is not None and view.previous is not None and frame_change(view.previous, view.frame) < self.change:
            return ""
        before = next((clicks(r) for r in reversed(view.replies) if clicks(r)), [])
        now = clicks(answer)
        if before and now and now[0][0] == before[-1][0] and abs(now[0][1] - before[-1][1]) <= self.radius and abs(now[0][2] - before[-1][2]) <= self.radius:
            return "repeat"
        return ""


class Chain(Never):
    """The first policy that stops or drops decides; reminders and the others' texts are applied in order."""

    def __init__(self, *policies: StopPolicy):
        self.policies = policies

    def reset(self) -> None:
        for policy in self.policies:
            policy.reset()

    def follow(self, view: Followup) -> Plan:
        notes = []
        texts = view.texts
        for policy in self.policies:
            plan = policy.follow(Followup(view.request, view.frame, view.previous, view.settled, texts, view.replies))
            notes.append(plan.note)
            if plan.stop or plan.wait:
                return Plan(plan.stop, plan.wait, note="+".join(n for n in notes if n))
            texts = plan.texts if plan.texts is not None else texts
        return Plan(texts=texts, note="+".join(n for n in notes if n))

    def vet(self, view: Followup, answer: str) -> str:
        return next((reason for policy in self.policies if (reason := policy.vet(view, answer))), "")


class Confirm(Never):
    """Lets `inner` suspect that the request is done and ends the turn only if `judge(request audio, frame)` agrees."""

    def __init__(self, inner: StopPolicy, judge: Callable[[np.ndarray, Image.Image], bool]):
        self.inner = inner
        self.judge = judge

    def reset(self) -> None:
        self.inner.reset()

    def follow(self, view: Followup) -> Plan:
        plan = self.inner.follow(view)
        if plan.stop and not self._done(view):
            return Plan(note=plan.note + "/not done")
        return plan

    def vet(self, view: Followup, answer: str) -> str:
        reason = self.inner.vet(view, answer)
        return reason if reason and self._done(view) else ""

    def _done(self, view: Followup) -> bool:
        return view.request is not None and view.frame is not None and self.judge(view.request, view.frame)


class Scripted(Never):
    """A fake for tests: `follows` and `vets` give the next plan or reason for each call, then everything goes through."""

    def __init__(self, follows: list[Plan] | None = None, vets: list[str] | None = None):
        self.follows = list(follows or [])
        self.vets = list(vets or [])
        self.seen: list[Followup] = []

    def follow(self, view: Followup) -> Plan:
        self.seen.append(view)
        return self.follows.pop(0) if self.follows else Plan()

    def vet(self, view: Followup, answer: str) -> str:
        return self.vets.pop(0) if self.vets else ""
