"""Grades the commands of one episode the way LiveWorldBench grades decisions, and extracts the loop and gating statistics.

For a command decided from the frame captured at t_s and applied at t_i, with B(t) the inputs that advance the task at t:

  correct  the command is in B(t_i): it was right when it landed
  late     it is not in B(t_i) but was in B(t_s): the world moved on, or the command was dropped for a stale frame, after
           the model had decided right (reason `duplicate` when it repeats a command already applied, `window_closed` otherwise)
  wrong    it is in neither: a perception or reasoning error that speed would not have fixed
  missed   counted per window, not per command: a span in which B was not empty, after the request ended, in which the
           model issued no graded command at all

A command dropped by the freshness gate is graded with t_i taken as the time it was dropped, so it is `late` when it was right at t_s.
`slow` is a separate flag on correct commands that landed more than `slow_ms` after their frame was captured. `target` is the named
element a pointer command landed on, if any.
"""

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from .tasks import Obs, Task, contains, good, graded, point

SLOW_MS = 1500.0
REPEAT_PIXELS = 12
REPEAT_WINDOW = 6


@dataclass
class Logged:
    command_id: str
    command: dict[str, Any]
    captured: float | None
    received: float
    started: float | None
    finished: float | None
    gate: str | None
    status: str
    code: str | None
    grade: str = ""
    reason: str = ""
    slow: bool = False
    repeat: bool = False
    age_ms: float | None = None
    target: str | None = None


History = list[tuple[float, Obs]]


def obs_at(history: History, wall: float) -> Obs | None:
    found = None
    for t, obs in history:
        if t <= wall:
            found = obs
        else:
            break
    return found


def _state_key(obs: Obs | None) -> str:
    if obs is None:
        return ""
    return json.dumps({k: v for k, v in obs.state.items() if k != "clicks"}, sort_keys=True, default=str)


def _same_action(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["type"] != b["type"]:
        return False
    if a["type"] in ("computer.click", "computer.drag", "computer.move"):
        pa, pb = point(a), point(b)
        return a.get("button") == b.get("button") and pa is not None and pb is not None and abs(pa[0] - pb[0]) <= REPEAT_PIXELS and abs(pa[1] - pb[1]) <= REPEAT_PIXELS
    if a["type"] == "computer.release":
        return True
    if a["type"] in ("computer.text", "computer.type"):
        return a["text"] == b["text"]
    if a["type"] == "computer.press":
        return a.get("key") == b.get("key")
    if a["type"] == "computer.hotkey":
        return a.get("keys") == b.get("keys")
    if a["type"] == "computer.scroll":
        return (a.get("dy", 0) > 0) == (b.get("dy", 0) > 0)
    return False


def _reason(command: dict[str, Any], obs: Obs, task: Task, done: bool) -> str:
    if done:
        return "after_done"
    if not task.next_actions(obs):
        return "no_action_needed"
    kind = command["type"]
    if kind == "computer.click":
        return "off_target"
    if kind in ("computer.text", "computer.type"):
        return "wrong_text"
    if kind in ("computer.press", "computer.hotkey"):
        return "wrong_key"
    if kind == "computer.scroll":
        return "wrong_scroll"
    if kind in ("computer.drag", "computer.move", "computer.release"):
        return "wrong_drag"
    return "other"


def grade(task: Task, commands: list[Logged], history: History, speech_end: float, ended: float, slow_ms: float = SLOW_MS) -> dict[str, Any]:
    executed: list[Logged] = []
    for c in commands:
        if not graded(c.command, task):
            c.grade = "neutral"
            continue
        landed = c.started if c.gate is None else c.received
        obs_i = obs_at(history, landed)
        obs_s = obs_at(history, c.captured) if c.captured is not None else obs_i
        if obs_i is None:
            c.grade = "neutral"
            continue
        done = task.done(obs_i)
        at = point(c.command)
        c.target = None if at is None else next((name for name, box in obs_i.rects.items() if contains(box, at)), None)
        c.age_ms = None if c.captured is None else (landed - c.captured) * 1000
        duplicate = any(_same_action(e.command, c.command) for e in executed[-REPEAT_WINDOW:])
        if c.gate is None and good(c.command, obs_i, task):
            c.grade = "correct"
            c.slow = c.age_ms is not None and c.age_ms > slow_ms
        elif obs_s is not None and good(c.command, obs_s, task) and not (c.gate is None and done):
            c.grade = "late"
            if c.gate == "cancelledByService":
                c.reason = "dropped_cancelled"
            elif c.gate:
                c.reason = "dropped_duplicate" if duplicate else "dropped_stale"
            else:
                c.reason = "duplicate" if duplicate else "window_closed"
        else:
            c.grade = "wrong"
            c.reason = _reason(c.command, obs_i, task, done)
            if duplicate and c.gate is None and c.reason != "after_done":
                c.reason = "duplicate"
        if c.gate is None:
            for earlier in reversed(executed[-REPEAT_WINDOW:]):
                if _same_action(earlier.command, c.command) and _state_key(obs_at(history, earlier.started)) == _state_key(obs_i):
                    c.repeat = True
                    break
            executed.append(c)
    scored = [c for c in commands if c.grade in ("correct", "late", "wrong")]
    return {
        "counts": {k: sum(c.grade == k for c in commands) for k in ("correct", "late", "wrong", "neutral")},
        "slow": sum(c.slow for c in commands),
        "repeats": sum(c.repeat for c in commands),
        "loop": _longest_run(commands) >= 2,
        "missed_windows": missed_windows(task, scored, history, speech_end, ended),
        "reasons": _tally(c.reason for c in commands if c.reason),
    }


def _longest_run(commands: list[Logged]) -> int:
    best = run = 0
    for c in commands:
        if c.gate is None and c.grade in ("correct", "late", "wrong"):
            run = run + 1 if c.repeat else 0
            best = max(best, run)
    return best


def _tally(items) -> dict[str, int]:
    out: dict[str, int] = {}
    for item in items:
        out[item] = out.get(item, 0) + 1
    return out


def windows(task: Task, history: History, speech_end: float, ended: float) -> list[tuple[float, float]]:
    """Maximal spans after the request ended in which B is not empty and the task is not done."""
    spans: list[tuple[float, float]] = []
    start: float | None = None
    marks = [(speech_end, obs_at(history, speech_end))] + [(t, o) for t, o in history if speech_end < t <= ended]
    for t, obs in marks:
        open_ = obs is not None and not task.done(obs) and bool(task.next_actions(obs))
        if open_ and start is None:
            start = t
        elif not open_ and start is not None:
            spans.append((start, t))
            start = None
    if start is not None:
        spans.append((start, ended))
    return spans


def missed_windows(task: Task, scored: list[Logged], history: History, speech_end: float, ended: float) -> int:
    missed = 0
    for start, end in windows(task, history, speech_end, ended):
        if not any(start <= (c.started if c.gate is None else c.received) <= end + 0.5 for c in scored):
            missed += 1
    return missed
