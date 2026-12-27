"""The training tasks that task_maker has written into a list."""

import json
import math
import random
import re
import time
from bisect import bisect_left
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from itertools import accumulate, pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from closed_loop.tasks import Action, MoveTo, Obs, Scroll, Task
from desktops.episode import said
from task_maker.asks import MOST_NAMED
from task_maker.final import known
from task_maker.make import FIRST_CONVERSATION, Picker
from task_maker.operations import OPERATIONS
from sd_server.eventlog import Episode
from task_maker.tasks import at_first, build, merged, missing, then, went_on, world, wrong
from task_maker.world import World
from task_pool.facts import facts

from . import final
from .alone import about
from .looking import look_task

Row = dict[str, Any]
NEAR = 0.45
SIZES = (2, 2, 3)
# Lines after which what was asked before is still wanted, and lines that take some of it back.
ADDING, TAKING_BACK = ("add", "ask", "answer"), ("drop", "switch", "cancel")
# Operations that begin with a search for a product.
SEARCHING = "cart", "product_open"
# Words that call something off or put something else in its place, politeness that only looks like that, and words that say nothing by themselves.
TURNS = re.compile(
    r"\b(?:wait|no|nope|not|don't|stop|cancel|abort|forget|ignore|disregard|actually|never ?mind|my mind|scratch|scrap|undo|revert|restore|instead|rather|oops|"
    r"mistake|wrong|mean|meant|should|leave|keep|skip|drop|hold|hang|remove|unmute|unhide|unarchive|back|out|only|except|(?:change|make) (?:it|that|them|the))\b|"
    "等等|等一下|等下|等会|停|不|(?<![特分级类区告])别(?![的人名])|算了|算啦|取消|忽略|更正|撤|改|换|错|还是|作废|恢复|还原|留着|打住|慢着|且慢|回来|移回|放回|去掉|拿掉|保持|只|免了|反了|搞混")
POLITE = re.compile(r"\b(?:sorry|excuse me|pardon|no (?:problem|worries|rush|hurry)|don't worry)\b|不好意思|对不起|抱歉|不客气|不过|不错|没关系|没事")
SMALL = {*("a an the to it its that this one ones please and of in on at for is was are i you we can could would my me your uh um er hmm oh hey okay ok well so like with from "
           "then also now just let let's do be want need go that's i'd i'm i'll open show make put add set change move update take mail email message").split(),
         *"的了吧啊呀嘛呢哦嗯那个这把帮我请你一下是在和跟就都也还有给要再哎唉诶呃对好行吗它他她们儿刚才说打开显示发来邮件封条张里上"}
HAN = re.compile("[\u3400-\u9fff]")


@dataclass(frozen=True)
class Line:
    """What the user says after the request: once so many actions have changed something and what the line takes for done `holds`, or if `acts` is None,
    once the model has ended the task. With `soon` it follows the line before after less than a second, whatever the model does."""

    kind: str
    text: str
    acts: int | None
    soon: bool = False
    holds: Callable[[Obs], bool] = field(default=lambda obs: True, compare=False)


@dataclass(frozen=True)
class Talk(Task):
    """A task in which the user says more after the request. `parts` has what is wanted after each line, the request included."""

    more: tuple[Line, ...] = ()
    parts: tuple[Task, ...] = ()
    between: tuple[float, float] | None = None

    def cues(self) -> tuple[tuple[str, Callable[[Obs], bool]], ...]:
        return tuple((line.text, partial(due, number)) for number, line in enumerate(self.more, 1))


@dataclass(frozen=True)
class Open(Task):
    """A request that leaves something open. `ways` has one task for each thing that could be meant, and with `named` the question names them all.
    `seen` has the numbers of those whose thing has been in view."""

    ways: tuple[Task, ...] = ()
    named: bool = True
    seen: set[int] = field(default_factory=set)

    def fork(self, obs: Obs) -> bool:
        """Whether what is meant makes a difference from here on, and everything that the question names has been in view."""
        return all(way.next_actions(obs) for way in self.ways) and not self.next_actions(obs)


def lead(steps: Sequence[list[Action]], named: bool, seen: set[int]) -> list[Action]:
    """What is right whatever is meant, or else what brings into view something that the question is going to name and that has not been there yet."""
    first, *others = steps
    if common := [action for action in first if all(action in each for each in others)]:
        return common
    hidden = {number for number, each in enumerate(steps) if each and all(isinstance(action, Scroll | MoveTo) for action in each)}
    seen.update({number for number, each in enumerate(steps) if each} - hidden)
    return steps[min(hidden - seen)] if named and hidden - seen else []


def open_task(row: Row, worlds: Path) -> Open:
    """The task until the answer. It is never done, and its next steps are those that are right whatever the answer is."""
    w = world(worlds / row["contents"])[0]
    changes = [[*row["changes"], each] for each in (row["lines"][0]["changes"][-1], *row["asks"]["others"])]
    ways = tuple(build(row | {"changes": each, "goal": merged(w, each)}, worlds) for each in changes)
    named, seen = 0 < len(row["asks"]["apart"]) <= MOST_NAMED, set()
    return Open(row["id"], ways[0].spec, row["lang"], "made", row["request"], ways[0].app, lambda obs: False, lambda obs: lead([way.next_actions(obs) for way in ways], named, seen), ways=ways, named=named, seen=seen)


def pieces(word: str) -> list[str]:
    """A Mandarin word counts character by character."""
    return [*word] if HAN.search(word) or not word else [word.lower()]


def turning(kind: str, words: Sequence[str], before: Iterable[str]) -> int:
    """After how many of its words a line has told that what was asked `before` is off. A word that calls something off does that. So does the
    first one that is new, if no such word comes at all or if the line only corrects what was said."""
    shown = [word if HAN.search(word) else f" {word.lower()}" for word in words]
    text, ends = POLITE.sub(lambda found: " " * len(found[0]), "".join(shown)), [*accumulate(map(len, shown))]
    found, known = TURNS.search(text), SMALL.union(*map(pieces, before))
    new = next((number for number, (start, end) in enumerate(pairwise([0, *ends]), 1) if not known.issuperset(pieces(text[start:end].strip()))), len(words))
    if found and (kind != "correct" or found.start() < ends[new - 1]):
        return bisect_left(ends, found.end()) + 1
    return new


def due(number: int, obs: Obs) -> bool:
    """Whoever operates the desktop notes in `next_line` which line is next, and when."""
    line, at = obs.state.get("next_line", (0, 0.0))
    return line == number and time.monotonic() >= at


def from_elsewhere(row: Row, worlds: Path, rng: random.Random) -> Row:
    """The same task from another first screen, or from its own one if every other screen would show that something is done."""
    old, picker = row["start"], SimpleNamespace(w=world(worlds / row["contents"])[0], rng=rng)
    for _ in range(300):
        new = Picker.start(picker, row["changes"], rng.random() < NEAR)[0] | {"apps": old["apps"]}
        if new["app"] in old["apps"].split(",") and new | {"cookie": ""} != old | {"cookie": ""} and not any(Picker.there(picker, change, new) for change in row["changes"]):
            return row | {"start": new}
    return row


def other_routes(row: Row, worlds: Path) -> list[Row]:
    """The same task with another way to one of its changes. A way that needs words nobody has said is left out."""
    w, rows = world(worlds / row["contents"])[0], []
    for number, change in enumerate(row["changes"]):
        op = OPERATIONS[change["op"]]
        for route in dict.fromkeys(op.routes(w, **change["args"])):
            if route != change["route"] and op.typed(w, route, **change["args"]) is None:
                rows.append(row | {"changes": [*row["changes"][:number], change | {"route": route}, *row["changes"][number + 1:]]})
    return rows


def so_far(rows: Sequence[Row]) -> list[Row]:
    """All changes that these tasks have asked for. What somebody only wanted to look at is over with the next request."""
    *before, last = rows
    return [change for row in before for change in row["changes"] if not known(change["op"]).look] + last["changes"]


def follow(w: World, rows: Sequence[Row]) -> bool:
    """Whether each of these tasks can still be asked for after the ones before it."""
    for number, row in enumerate(rows[1:], 1):
        before, asked = so_far(rows[:number]), [(change["op"], change["args"]) for each in rows[:number] for change in each["changes"]]
        # A conversation may be open already, and what somebody only looked at may still be there.
        if any(change["op"] == "chat_open" or (change["op"], change["args"]) in asked or not Picker.agree(SimpleNamespace(w=w), before, change) for change in row["changes"]):
            return False
    return all(merged(w, so_far(rows[: number + 1])) for number in range(len(rows)))


def sends(row: Row) -> bool:
    return any(change["op"] == "chat_answer" for change in row["changes"])


def in_series(rows: Sequence[Row], worlds: Path, count: int, rng: random.Random, soon: float = 0.0) -> list[Row]:
    """Two or three tasks with the same contents in one run. This share of them is asked for right after the one before, and the others once that is over.
    Nobody goes on speaking while something is sent, because that takes a second of silence."""
    by: dict[str, list[Row]] = {}
    for row in rows:
        by.setdefault(row["contents"], []).append(row)
    out: dict[str, Row] = {}
    while len(out) < count:
        name = rng.choice([*by])
        w, some = world(worlds / name)[0], rng.sample(by[name], min(rng.choice(SIZES), len(by[name])))
        if len(some) > 1 and follow(w, some):
            asked = [so_far(some[: number + 1]) for number in range(1, len(some))]
            more = [{"kind": "ask", "text": row["request"], "changes": changes, "goal": merged(w, changes)} | ({"when": {"soon": True}} if rng.random() < soon and not sends(before) else {})
                    for before, row, changes in zip(some, some[1:], asked)]
            sources = {json.dumps(source): source for row in some for source in row["sources"]}
            out.setdefault("+".join(row["id"] for row in some), some[0] | {"lines": more, "sources": [*sources.values()]})
    return [row | {"id": name} for name, row in out.items()]


def wanted(row: Row, worlds: Path) -> list[Row]:
    """The task as it is after each line of the user, the request included."""
    w = world(worlds / row["contents"])[0]
    return [then(w, row, number) for number in range(len(row.get("lines", ())) + 1)]


def holds(row: Row, worlds: Path, number: int) -> Callable[[Obs], bool]:
    """Whether everything is done that this line takes for done. What somebody only wanted to look at may be gone again."""
    w, start = world(worlds / row["contents"])
    before = then(w, row, number - 1)["changes"]
    goal = merged(w, [before[i] for i in row["lines"][number - 1].get("when", {}).get("done", ()) if not known(before[i]["op"]).look])
    return lambda obs: not missing(goal, start, facts(obs.state))


def begins(row: Row, worlds: Path) -> tuple[Task, str] | None:
    """What is clear before the request is over, as a task of its own, and the words that tell it."""
    if "early" not in row:
        return None
    changes = row["early"]["changes"]
    return build(row | {"changes": changes, "goal": merged(world(worlds / row["contents"])[0], changes)}, worlds), row["early"]["text"]


def made_task(row: Row, worlds: Path, any_route: bool) -> Task:
    """With `any_route`, the next steps on all routes are given, the one of the task first."""
    request, *lines = wanted(row, worlds)
    first = look_task(row, worlds) if "looks" in row else open_task(row, worlds) if "asks" in row else one_part(request, worlds, any_route)
    if "about" in row:
        return about(first, row)
    if not lines and "asks" not in row:
        return first
    parts = first, *(one_part(each, worlds, any_route) for each in lines)
    more = tuple(Line(line["kind"], line["text"], line.get("when", {}).get("acts"), line.get("when", {}).get("soon", False), holds(row, worlds, number)) for number, line in enumerate(row["lines"], 1))
    return Talk(row["id"], first.spec, first.lang, first.tier, first.utterance, first.app, lambda obs: said(obs) == len(more) and parts[-1].done(obs),
                lambda obs: parts[said(obs)].next_actions(obs), more=more, parts=parts, between=final.BETWEEN_SECONDS if "final" in row else None)


def routes(row: Row, worlds: Path) -> list[Task]:
    """The task once for each way to do it, its own way first."""
    return [build(each, worlds, every=True) for each in (row, *other_routes(row, worlds))]


def worded(row: Row, worlds: Path, words: str) -> list[Task]:
    """The task with these words typed to find a product, if the shop finds the right one with them."""
    w, before = world(worlds / row["contents"])[0], row["changes"]
    numbers = [number for number, change in enumerate(before) if change["op"] in SEARCHING and w.finds(change["args"]["product"], words)]
    return [build(row | {"changes": [*before[:number], before[number] | {"route": f'"{words}"'}, *before[number + 1:]]}, worlds, every=True) for number in numbers]


def one_part(row: Row, worlds: Path, any_route: bool) -> Task:
    if "final" in row:
        return final.build(row, worlds)
    if not any_route:
        return build(row, worlds)
    task, *others = ways = routes(row, worlds)

    def next_actions(obs: Obs) -> list[Action]:
        return [*dict.fromkeys(action for way in ways for action in way.next_actions(obs))]

    return replace(task, next_actions=next_actions) if others else task


def harm(row: Row, worlds: Path, states: Iterable[dict[str, Any]]) -> list[str]:
    """What was changed at any time that the user has never asked for, even if it was changed back."""
    start, goals = at_first(row, world(worlds / row["contents"])[1]), [each["goal"] for each in wanted(row, worlds)]
    found: dict[str, None] = {}
    for now in map(facts, states):
        unasked = [{*wrong(goal, start, now)} - {*missing(goal, start, now)} for goal in goals]
        found |= dict.fromkeys(sorted(set.intersection(*unasked)))
    return [*found]


def late(row: Row, worlds: Path, log: Episode) -> list[str]:
    """What was still done for a wish after the user had taken it back."""
    start, words, out = at_first(row, world(worlds / row["contents"])[1]), log.all("user.word"), []
    states = [(event["t"], facts(event["value"])) for event in log.all("state")]
    for number, line in enumerate(row.get("lines", ()), 1):
        if line.get("when", {}).get("soon"):
            continue
        end = max(word["end"] for word in words if word["line"] == str(number + 1))
        until = min((word["t"] for word in words if word["line"] == str(number + 2)), default=math.inf)
        *_, now = (state for t, state in states if t <= end)
        out += went_on(row, number, start, [(0.0, now), *((t - end, state) for t, state in states if end < t < until)])
    return out


def misplaced(row: Row, worlds: Path, log: Episode) -> list[str]:
    """What a line takes back although it was done by then and the line doesn't know, or the other way round. The words don't fit what the user sees then."""
    (w, start), words, out = world(worlds / row["contents"]), log.all("user.word"), []
    states = [(event["t"], facts(event["value"])) for event in log.all("state")]
    what = lambda change: (change["op"], change["args"])
    for number, line in enumerate(row.get("lines", ()), 1):
        if line["kind"] not in TAKING_BACK:
            continue
        said, kept = [word for word in words if word["line"] == str(number + 1)], [*map(what, line["changes"])]
        for i, change in enumerate(then(w, row, number - 1)["changes"]):
            if known(change["op"]).look or what(change) in kept:
                continue
            for at in (said[0]["t"], said[-1]["end"]):
                *_, now = (state for t, state in states if t <= at)
                if (i in line["when"]["done"]) == bool(missing(merged(w, [change]), start, now)):
                    out.append(f"line {number} comes with {change['op']} {'not ' if i in line['when']['done'] else ''}done")
                    break
    return out
