"""When a spoken request counts as finished and when the commands decided from it may run.

A turn-based model answers a whole request at once, so the backend has to decide what to do while the user is quiet.
Speaking, staying silent and clicking are all actions, and a click cannot be taken back. A `TurnPolicy` is asked once per
unit while a user turn is open (speech has been heard and nothing has been committed yet) and returns a `Plan`:

- `speculate`: start answering now with the audio heard so far. The answer is a draft: its pointer, keyboard and
  typing commands are held back, and it is thrown away if the user speaks again before it is committed.
- `commit`: the request is finished. The draft, or a fresh answer if there is none, runs without a gate.

`Heard` is everything since speech began, `silence` the quiet seconds at its end. `Draft` is the state of the answer
being drafted: `verdict` is read from its first line, `wait` meaning the model heard an unfinished sentence, `none`
that nothing was asked, anything else that the request is complete; `pending` until that line is in. `judged` is the
answer of the backend's separate completeness judge, which runs beside the draft; None if the backend has none.
Commands of a draft keep the capture time of the frame the draft was started from.
"""

import time
from dataclasses import dataclass
from typing import Literal, Protocol

import numpy as np

Verdict = Literal["pending", "complete", "unfinished", "none"]

EPSILON = 1e-6


@dataclass(frozen=True)
class Heard:
    audio: np.ndarray
    silence: float


def silence(last_loud: float, t: float) -> float:
    """The silence after speech at the end of the unit that ends at `t`, when the last loud unit ended at `last_loud`.

    It is measured on the engine's unit clock, not by counting the quiet samples: the engine hands each unit the audio that
    arrived since the unit before, which runs a packet or so longer or shorter than the unit, so a sample count reaches a
    threshold of whole units (the default 0.25 s of silence is one 0.25 s unit) only about half of the time. On the unit clock
    every quiet unit adds its own length. Whether a unit is loud is still decided on the audio it carries.
    """
    return t - last_loud


@dataclass(frozen=True)
class Draft:
    verdict: Verdict
    judged: Literal["pending", "complete", "unfinished"] | None
    age: float


@dataclass(frozen=True)
class Plan:
    speculate: bool = False
    commit: bool = False


class TurnPolicy(Protocol):
    def reset(self) -> None: ...

    def decide(self, heard: Heard, draft: Draft | None) -> Plan: ...


class SilenceWindow:
    """Commit after `seconds` of silence and never draft."""

    def __init__(self, seconds: float):
        self.seconds = seconds

    def reset(self) -> None:
        pass

    def decide(self, heard: Heard, draft: Draft | None) -> Plan:
        return Plan(commit=heard.silence >= self.seconds - EPSILON)


class DraftGate:
    """Draft after `draft_at` seconds of silence and commit after `release_at` once the evidence the flags ask for says complete.

    `use_verdict` reads the first line of the draft, `use_judge` the backend's judge; `unfinished` from either keeps the
    turn open while it is quiet, until `patience` seconds of silence (never before `release_at`) commit anyway; None keeps
    it open until the backend gives the turn up. With neither flag the draft only hides the model's compute and the commit
    waits out the window.
    """

    def __init__(self, draft_at: float = 0.25, release_at: float = 0.25, *, use_verdict: bool = False, use_judge: bool = False, patience: float | None = None):
        self.draft_at = draft_at
        self.release_at = release_at
        self.use_verdict = use_verdict
        self.use_judge = use_judge
        self.patience = patience

    def reset(self) -> None:
        pass

    def decide(self, heard: Heard, draft: Draft | None) -> Plan:
        ready = True
        if self.use_verdict:
            ready = ready and draft is not None and draft.verdict in ("complete", "none")
        if self.use_judge:
            ready = ready and draft is not None and draft.judged == "complete"
        late = self.patience is not None and draft is not None and heard.silence >= max(self.patience, self.release_at) - EPSILON
        return Plan(speculate=heard.silence >= self.draft_at - EPSILON, commit=(ready and heard.silence >= self.release_at - EPSILON) or late)


class Judged:
    """Ask `judge(audio)` once the user has been quiet for `at` seconds whether the request is complete; commit if it says yes.

    The judge runs on the generating thread, so its time is added to the unit. Its answer is kept per stretch of speech, so more silence does not ask again.
    """

    def __init__(self, judge, at: float = 0.25):
        self.judge = judge
        self.at = at
        self.trace: list[dict] = []
        self._asked: dict[int, bool] = {}

    def reset(self) -> None:
        self._asked.clear()
        self.trace.clear()

    def decide(self, heard: Heard, draft: Draft | None) -> Plan:
        if heard.silence < self.at - EPSILON:
            return Plan()
        key = len(heard.audio) - round(heard.silence * 16000)
        if key not in self._asked:
            started = time.perf_counter()
            self._asked[key] = bool(self.judge(heard.audio))
            self.trace.append({"kind": "judge", "wall_ms": (time.perf_counter() - started) * 1000})
        return Plan(commit=self._asked[key])


class Scripted:
    """A fake: returns the given plans in order, the last one for ever after. For tests."""

    def __init__(self, plans: list[Plan]):
        self.plans = plans
        self.seen: list[tuple[float, Draft | None]] = []
        self._i = 0

    def reset(self) -> None:
        self._i = 0
        self.seen.clear()

    def decide(self, heard: Heard, draft: Draft | None) -> Plan:
        self.seen.append((heard.silence, draft))
        plan = self.plans[min(self._i, len(self.plans) - 1)]
        self._i += 1
        return plan
