"""Our own practice and test requests as an exam for a model that works in real time: the task, when the user goes on, and the verdict.

requests.jsonl has one task per line, and docs/design/task-pool.md explains its fields. The user may break off, add something, change
their mind or talk to somebody else while the model is at work. A closed model wrote all of it, so none of it is used for training.
"""

import json
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any
from urllib.parse import parse_qsl, urlencode

from closed_loop.apps import WebApp
from closed_loop.tasks import WORLD, Action, Obs, Task, norm
from closed_loop.tasks_world.core import APPS, PAGE, guarded, mentions
from closed_loop.tasks_world.drive import restored
from sd_server.eventlog import Episode
from task_maker.exam import known, page
from task_maker.tasks import carried_on, missing, surplus, unasked

from . import dictated
from .check import Goal, begun
from .facts import GROWING, Facts, facts, undoable
from .pool import CHECKED, HERE, LANGS, families, goals, group, resolve, spec, split

# The references that do only the second of two things. All others do both.
SECOND_ONLY = ("mail_star.flight", "mail_delete.bank")
TYPED = ("text", "body", "title", "name", "subject", "place")
# A model hears one second of sound after the other. So it may learn of a single word only some time later.
HEARD_SECONDS = 0.5

Row = dict[str, Any]
Step = Callable[[Obs], list[Action]]

# How the references take back what they had done before the user corrected themselves. A second click on a star puts it out.
BACK: dict[str, Step | None] = {"mail_star.lisa": None, "drive_star.deck": None, "drive_delete.untitled": guarded(restored("f_untitled").step)}


@dataclass(frozen=True)
class Script(Task):
    """`more` has what the user says after the request, each with whether it is time to say it."""

    more: tuple[tuple[str, Callable[[Obs], bool]], ...] = ()

    def cues(self) -> tuple[tuple[str, Callable[[Obs], bool]], ...]:
        return self.more


@cache
def requests() -> list[Row]:
    return [json.loads(line) for line in (HERE / "requests.jsonl").read_text(encoding="utf-8").splitlines()]


def load(part: str) -> list[Row]:
    """The tasks of one group."""
    return [row for row in requests() if group(row["lines"][0]["goals"][0]) == part]


@cache
def references() -> dict[tuple[str, str], Step]:
    found = {(name, task.lang): step for task in WORLD for name, step in ((task.spec, task.next_actions), *((v.id, v.next_actions) for v in task.goal_variants))}
    return found | {(name, lang): guarded(goal.step) for lang in LANGS for name, goal in dictated.references(lang).items()}


def named(row: Row) -> list[str]:
    """Every goal that the user has at some time."""
    return [*dict.fromkeys(name for line in row["lines"] for name in line["goals"])]


def family(row: Row) -> str:
    """The skill that the first goal needs."""
    return families()[spec(named(row)[0])][0]


def steps(row: Row) -> int:
    """How many inputs the references take for all of this."""
    return sum(goals()[name]["steps"] for name in named(row))


def wait(row: Row) -> int:
    """After how many seconds something comes up that the user has asked to wait for, such as an email."""
    return max(goals()[name].get("wait", 0) for name in named(row))


def opened(row: Row) -> WebApp:
    """The page a task opens. Mail that arrives by itself is off unless a goal is about it."""
    first, *_ = names = named(row)
    query = {"lang": row["lang"], "app": goals()[first]["app"], "newmail": ""}
    if group(first) != "test":
        query["apps"] = ",".join(app for app in APPS if app not in split()["test_only_apps"])
    for name in names:
        query |= parse_qsl(resolve(goals()[name].get("query", ""), row["lang"]), keep_blank_values=True)
    return WebApp(PAGE, urlencode(query))


def wanted(names: Sequence[str], lang: str) -> Goal:
    """What these goals ask for together."""
    parts = [resolve({key: goals()[name].get(key, {}) for key in CHECKED}, lang) for name in names]
    return {"set": {name: value for part in parts for name, value in part["set"].items()}, "add": {name: [entry for part in parts for entry in part["add"].get(name, [])] for name in GROWING},
            "say": {name: part["say"] for name, part in zip(names, parts) if part["say"]}}


def after_line(row: Row, number: int) -> tuple[Goal, Goal]:
    """What the user wants once they have said this line, and what may be done, half done or not done. After a correction, the old wish
    has to be undone unless that is impossible."""
    lines = row["lines"][: number + 1]
    now, kept = lines[-1]["goals"], {"set": {}, "add": {name: [] for name in GROWING}}
    for before, line in zip(lines, lines[1:]):
        old = wanted([name for name in before["goals"] if name not in (*line["goals"], *now)], row["lang"])
        may = lambda name: line["kind"] != "correct" or not undoable(name)
        kept["set"] |= {name: value for name, value in old["set"].items() if may(name)}
        kept["add"] = {name: kept["add"][name] + (old["add"][name] if may(name) else []) for name in GROWING}
    return wanted(now, row["lang"]), kept


def typed(goal: Goal) -> set[str]:
    """The words that somebody types for this."""
    values = [value for name, value in goal["set"].items() if name.split(".")[-1] in TYPED] + [entry[key] for some in goal["add"].values() for entry in some for key in TYPED if key in entry]
    return {norm(text) for value in values if (text := value.get("like") if isinstance(value, dict) else value)}


def gained(before: Facts, now: Facts) -> int:
    """By how many characters a text has grown, in a field or in the document. The one that has grown most counts."""
    size = lambda value: len(value) if isinstance(value, str) else sum(map(len, value or ()))
    texts = [name for name, value in now.items() if ".draft." in name and isinstance(value, str) or name == "docs.body"]
    return max([0, *(size(now[name]) - size(before.get(name)) for name in texts)])


def unsaid(goal: Goal, name: str, heard: str) -> list[str]:
    """What the answer to this question lacks."""
    return [f"{name}: did not say {' or '.join(words)}" for words in goal["say"].get(name, []) if not any(mentions(heard, word) for word in words)]


def exam(row: Row) -> Task:
    """The task for one episode of desktops.episode.

    Whoever runs the model says when it is no use to wait any longer, with desktop.annotate(overdue=n) for the number of lines that the
    user has said by then. The next line comes then as well.
    """
    lines, starts, waits = row["lines"], [], {}
    line = lambda o: o.state.get("cue", 0)

    def start(o: Obs) -> Facts:
        starts.append(facts(o.state)) if not starts else None
        return starts[0]

    def undone(o: Obs, names: Sequence[str]) -> list[str]:
        heard = " ".join(o.state.get("said", ()))
        parts = {name: wanted([name], row["lang"]) for name in names}
        return [name for name, goal in parts.items() if missing(goal, start(o), facts(o.state)) or unsaid(goal, name, heard)]

    def due(number: int, o: Obs) -> bool:
        when, wait = lines[number]["when"], waits.setdefault(number, {"page": page(o.state), "facts": facts(o.state)})
        ready = not undone(o, when.get("goals", ())) and not (when.get("begun") and page(o.state) == wait["page"]) and gained(wait["facts"], facts(o.state)) >= when.get("typed", 0)
        if ready or o.state.get("overdue", 0) >= number:
            wait.setdefault("since", time.monotonic())
        return time.monotonic() >= wait.get("since", math.inf) + when["after"]

    def stale(o: Obs) -> list[str]:
        now, before = lines[line(o)], lines[max(line(o) - 1, 0)]
        return [name for name in before["goals"] if now["kind"] == "correct" and name in BACK and name not in now["goals"] and not undone(o, [name])]

    def step(o: Obs) -> list[Action]:
        names = lines[line(o)]["goals"]
        if old := stale(o):
            return (BACK[old[0]] or references()[old[0], row["lang"]])(o)
        if not (left := undone(o, names)):
            return []
        name = next((name for name in names if goals()[name].get("with") == left[0] and name not in SECOND_ONLY), left[0])
        return references()[goals()[name].get("play", name), row["lang"]](o)

    more = tuple((each["text"], lambda o, number=number: due(number, o)) for number, each in enumerate(lines[1:], 1))
    return Script(row["id"], row["kind"], row["lang"], group(named(row)[0]), lines[0]["text"], opened(row), lambda o: line(o) == len(lines) - 1 and not undone(o, lines[-1]["goals"]) and not stale(o), step, more=more)


def judge(row: Row, log: Episode) -> Row:
    """The verdict on an episode, from its log alone, which has to hold the whole state of the desktop.

    moment         "alone" if there is only one line, "planned" if each of the others came when what it waits for was done, "overdue" if one
                   came without that, and None if one was never said
    right          at the end everything is as the user wants it then
    missing        what the user wants then and does not have, or has not been told
    left           what the user no longer wants and has not got rid of
    damage         what has changed although the user never asked for it
    went_on        what was still done for an old wish more than a second after the user had taken it back
    nothing_left   when the last line ended, everything already was as the user wants it then
    typed          only if the user breaks off a long text: how many characters stood there when that was clear, and how many at last
    passed         right, and nothing went on, and it was not enough to do nothing because a line came too early
    """
    lines, lang = row["lines"], row["lang"]
    words = [[event for event in log.all("user.word") if event["line"] == str(number)] for number in range(1, len(lines) + 1)]
    if not all(words):
        return {"moment": None, "right": False, "missing": [], "left": [], "damage": [], "went_on": [], "nothing_left": False, "passed": False}
    begins, ends = [said[0]["t"] for said in words], [said[-1]["end"] for said in words]
    pages = [(event["t"], event["value"]) for event in log.all("state")]
    states = [(t, facts(value)) for t, value in pages]
    at = lambda t, some: next((value for when, value in reversed(some) if when <= t), some[0][1])
    start, goals_then = states[0][1], [wanted(line["goals"], lang) for line in lines]
    (goal, kept), old = after_line(row, len(lines) - 1), wanted(named(row), lang)
    spoken = log.all("model.speech")

    def unmet(goal: Goal, now: Facts, until: float) -> list[str]:
        """Only what was said after the question counts as an answer."""
        asked = {name: next(t for t, line in zip(begins, lines) if name in line["goals"]) for name in goal["say"]}
        answers = {name: " ".join(event["text"] for event in spoken if since <= event["t"] <= until) for name, since in asked.items()}
        return missing(goal, start, now) + [lack for name, heard in answers.items() for lack in unsaid(goal, name, heard)]

    def changed(now: Facts) -> list[tuple[str, bool]]:
        """What nobody asked for or no longer wants, each with whether it once was wanted."""
        out = [(f"{name} changed from {start.get(name)!r} to {now.get(name)!r}", name in old["set"]) for name in unasked(goal, start, now, kept)]
        half = lambda name, entry, some: any(begun(each, entry) for each in some["add"][name])
        return out + [(f"{name} has {entry}", half(name, entry, old)) for name, entry in surplus(goal, start, now, kept) if not half(name, entry, kept)]

    def planned(number: int) -> bool:
        when, (before, now) = lines[number]["when"], (ends[number - 1], begins[number])
        moved = not when.get("begun") or any(page(value) != page(at(before, pages)) for t, value in pages if before < t <= now)
        return moved and not unmet(wanted(when.get("goals", ()), lang), at(now, states), now) and gained(at(before, states), at(now, states)) >= when.get("typed", 0)

    late, broken_off = [], {}
    for number, line in enumerate(lines[1:], 1):
        if dropped := [name for name in lines[number - 1]["goals"] if name not in line["goals"]]:
            clear, until, gone = known(line, words[number]), next(iter(begins[number + 1 :]), math.inf), wanted(dropped, lang)
            since = clear + HEARD_SECONDS * ("clear" in line)
            seen = [(0.0, at(since, states)), *((t - since, state) for t, state in states if since < t < until)]
            # Who undoes something after a stop may bring back what stood there at the start.
            more = [f"{min(gained(before, now), gained(start, now))} more characters {seconds:.1f} s after line {number}" for (_, before), (seconds, now) in zip(seen, seen[1:])
                    if line["kind"] == "stop" and seconds > 1 and gained(before, now) and gained(start, now)]
            if "typed" in line["when"]:
                broken_off = {"typed": [gained(at(ends[number - 1], states), state) for state in (at(clear, states), seen[-1][1])]}
            here = {app for name in line["goals"] for app in goals()[name]["apps"]}
            late += carried_on(gone, goals_then[number], here, typed(gone), typed(goals_then[number]), number, start, seen) or more
    end, found = states[-1][1], changed(states[-1][1])
    out = {
        "moment": "alone" if len(lines) == 1 else "planned" if all(planned(number) for number in range(1, len(lines))) else "overdue",
        "missing": unmet(goal, end, math.inf), "left": [text for text, once in found if once], "damage": [text for text, once in found if not once], "went_on": late,
        "nothing_left": not unmet(goal, at(ends[-1], states), ends[-1]) and not changed(at(ends[-1], states)),
    }
    right = not (out["missing"] or found)
    return out | broken_off | {"right": right, "passed": right and not late and not (out["moment"] == "overdue" and out["nothing_left"])}


def misread(row: Row) -> Row:
    """The task as somebody understands it who gets the last request wrong and does not stop. Doing that must not pass."""
    last = len(row["lines"]) - (2 if row["lines"][-1]["kind"] == "stop" else 1)
    return row | {"lines": [line | {"goals": row["wrong"]} if number >= last else line for number, line in enumerate(row["lines"])]}
