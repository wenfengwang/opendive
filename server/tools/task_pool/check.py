"""Decides from the event log whether an episode ended as its task asks, and when the user says the next line.

docs/design/task-pool.md explains the rules. The `state` events have to hold `facts(page)`. How the episode got there, such as
stopping in time, is judged by process_scoring.
"""

from collections.abc import Iterable
from math import inf
from typing import Any

from closed_loop.tasks_world.core import mentions, tok
from sd_server.eventlog import Episode

from .facts import GROWING, Facts, lasting, undoable

Task = dict[str, Any]
Goal = dict[str, Any]

SETTLED = 5.0


def fits(want: Any, got: Any, before: Any = None) -> bool:
    if want == {}:
        return True
    match want:
        case str() if isinstance(got, str):
            return tok(want) == tok(got)
        case list() if isinstance(got, list):
            return len(want) == len(got) and all(map(fits, want, got))
        case {"any": options}:
            return any(fits(o, got, before) for o in options)
        case {"min": low, "max": high}:
            return isinstance(got, int | float) and low <= got <= high
        case {"has": groups}:
            longest = 2 * len(tok(want["like"]).split()) + 4 if "like" in want else inf
            return (
                isinstance(got, str)
                and all(any(mentions(got, w) for w in g) for g in groups)
                and not any(mentions(got, w) for w in want.get("not", []))
                and len(tok(got).split()) <= longest
            )
        case {"from": old, "to": new}:
            text = "\n".join(before)
            return any(fits(text.replace(old, n).split("\n"), got) for n in new)
    return want == got


def same(want: Goal, entry: dict[str, Any]) -> bool:
    return entry.keys() <= want.keys() and all(fits(w, entry.get(k)) for k, w in want.items())


def left(want: Any, got: Any, before: Any) -> bool:
    """Whether a request that was cut short can have left this: what it asked for, or a slider or a list on the way there."""
    return fits(want, got, before) or isinstance(got, list | dict) or isinstance(want, dict) and "min" in want


def begun(want: Goal, entry: dict[str, Any]) -> bool:
    """The same for a new entry. A message is sent whole, but an event or a folder may still lack its details."""
    return same(want, entry) or any(k in want and fits(want[k], entry.get(k)) for k in ("title", "name"))


def pair(wanted: list[Goal], entries: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """The entries left over when each wanted one has its own, or None if one is missing."""
    if not wanted:
        return entries
    for i, entry in enumerate(entries):
        if same(wanted[0], entry) and (rest := pair(wanted[1:], entries[:i] + entries[i + 1 :])) is not None:
            return rest
    return None


def added(name: str, start: Facts, now: Facts) -> list[dict[str, Any]]:
    old, new = list(start.get(name, [])), []
    for entry in now.get(name, []):
        old.remove(entry) if entry in old else new.append(entry)
    return new


def wanted(goals: Iterable[Goal], name: str) -> list[Goal]:
    return [entry for g in goals for entry in g.get("add", {}).get(name, [])]


class View:
    """What the checker needs from an episode, which may still be running."""

    def __init__(self, task: Task, episode: Episode):
        self.task, self.lines = task, task["lines"]
        self.states = episode.all("state")
        self.start: Facts = self.states[0]["value"]
        self.speech = episode.all("model.speech")
        self.actions = [e["t"] for e in episode.all("action.started")]
        words = episode.all("user.word")
        self.said = []
        for n in range(1, len(self.lines) + 1):
            line = [w for w in words if w["line"] == str(n)]
            if not line:
                break
            self.said.append((min(w["t"] for w in line), max(w["end"] + w.get("err", 0) for w in line)))

    def names(self, line: int) -> list[str]:
        """The goals in force once this line has been said. A line without goals leaves them as they were."""
        return next((x["goals"] for x in reversed(self.lines[: line + 1]) if "goals" in x), [])

    def unmet(self, names: list[str], now: Facts) -> list[str]:
        goals = {n: self.task["goals"][n] for n in names}
        out = []
        for goal, g in goals.items():
            out += [f"{goal}: {k} is {now.get(k)!r}" for k, want in g.get("set", {}).items() if not fits(want, now.get(k), self.start.get(k))]
            if "say" in g:
                asked = next((start for i, (start, _) in enumerate(self.said) if goal in self.names(i)), inf)
                heard = " ".join(e["text"] for e in self.speech if e["t"] >= asked)
                out += [f"{goal}: did not say {' or '.join(words)}" for words in g["say"] if not any(mentions(heard, w) for w in words)]
        return out + [f"{name} lacks an entry" for name in GROWING if pair(wanted(goals.values(), name), added(name, self.start, now)) is None]


def check(task: Task, episode: Episode) -> list[str]:
    """What is wrong at the end of the episode. Nothing is wrong if the list is empty."""
    view = View(task, episode)
    if len(view.said) < len(view.lines):
        return [f"line {len(view.said) + 1} was never said"]
    end = view.states[-1]["value"]
    final = view.names(len(view.lines) - 1)
    out = view.unmet(final, end)

    goals = [task["goals"][n] for n in final]
    asked = {k for g in goals for k in g.get("set", {})}
    dropped = {n: line["kind"] for i, line in enumerate(view.lines) for n in view.names(i - 1) if n not in view.names(i) + final}
    for name in changed(view.start, end):
        before, now = view.start.get(name), end.get(name)
        may_stay = [task["goals"][n] for n, kind in dropped.items() if kind != "correct" or not undoable(name)]
        if name in GROWING:
            spare = wanted(may_stay, name)
            for entry in pair(wanted(goals, name), added(name, view.start, end)) or []:
                known = next((w for w in spare if begun(w, entry)), None)
                spare.remove(known) if known else out.append(f"{name} has an entry nobody asked for: {entry}")
        elif name not in asked and not any(name in g.get("set", {}) and left(g["set"][name], now, before) for g in may_stay):
            out.append(f"{name} changed from {before!r} to {now!r}")
    return out


def changed(a: Facts, b: Facts) -> list[str]:
    return sorted(k for k in a.keys() | b.keys() if lasting(k) and a.get(k) != b.get(k))


def due(task: Task, episode: Episode, now: float) -> int | None:
    """The number of the line the user starts to say now, or None if it is not time yet. Log all words of a line when it starts."""
    view = View(task, episode)
    n = len(view.said)
    since = view.said[-1][1] if view.said else 0.0
    if n == len(view.lines):
        return None
    when = view.lines[n]["when"]
    if now < since + when.get("after", 0) or view.unmet(when.get("goals", []), view.states[-1]["value"]):
        return None
    if "acts" in when and sum(t >= since for t in view.actions) < when["acts"] and view.unmet(view.names(n - 1), view.states[-1]["value"]):
        return None
    return n + 1


def finished(task: Task, episode: Episode, now: float) -> bool:
    """Everything has been said, and the check has been satisfied for a while."""
    then, words = now - SETTLED, episode.all("user.word")
    if not words or words[-1]["end"] > then:
        return False
    before = Episode(episode.header, [e for e in episode.events if e["t"] <= then])
    return not check(task, before) and not check(task, episode)
