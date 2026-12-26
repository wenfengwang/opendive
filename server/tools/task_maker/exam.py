"""A task in which the user speaks again, as an exam for a model that works in real time, and the verdict on an episode of it."""

from dataclasses import replace
from pathlib import Path
from typing import Any

from closed_loop.tasks import Obs, Task
from sd_server.eventlog import Episode
from task_pool.check import same
from task_pool.facts import facts

from .operations import OPERATIONS
from .tasks import QUIET, Row, build, held, left_open, missing, surplus, then, unasked, unfinished, went_on, world

State = dict[str, Any]


def page(state: State) -> list[State]:
    """What is on the screen, without the pointer and the pictures of the shop, which change by themselves."""
    moving = ("pointer", "hover", "unseen", "hero")
    return [{k: v for k, v in part.items() if k not in moving} for part in (state["os"], state.get(state["os"]["active"]) or {})]


def reached(row: Row, worlds: Path, before: State, now: State) -> bool:
    """Whether the second line is due. A model takes another way than the reference, so its actions are not counted.

    The line waits until the same part of the request is done, or, if nothing was, until anything on the page has changed.
    """
    w, start = world(worlds / row["contents"])
    when = row["lines"][0]["when"]
    goals = [OPERATIONS[c["op"]].goal(w, **c["args"]) for c in (row["changes"][i] for i in when["done"])]
    return not when["acts"] or (not any(missing(goal, start, facts(now)) for goal in goals) if goals else page(now) != page(before))


def exam(row: Row, worlds: Path) -> Task:
    """The request and the second line as one task for desktops.episode, for one episode.

    Whoever runs the model says when it is no use to wait any longer, with desktop.annotate(overdue=True). The line comes then as well.
    """
    w, _ = world(worlds / row["contents"])
    first, second = (build(then(w, row | {"start": QUIET | row["start"]}, n), worlds) for n in (0, 1))
    seen: list[State] = []

    def due(o: Obs) -> bool:
        seen.append(o.state) if not seen else None
        return bool(o.state.get("overdue")) or reached(row, worlds, seen[0], o.state)

    heard = lambda o: o.state.get("cue", 0) > 0
    return replace(first, cue=row["lines"][0]["text"], cue_when=due if row["lines"][0]["when"]["acts"] else None,
                   done=lambda o: heard(o) and second.done(o), next_actions=lambda o: (second if heard(o) else first).next_actions(o))


def known(line: Row, words: list[Row]) -> float:
    """When the word ended from which it is known that the old wish changes. The log may split the text into other words."""
    letters = lambda text: sum(c.isalnum() for c in text)
    need = letters(line.get("clear", line["text"]))
    said = [sum(letters(word["text"]) for word in words[: n + 1]) for n in range(len(words))]
    return next((word["end"] for word, n in zip(words, said) if n >= need), words[-1]["end"])


def judge(row: Row, worlds: Path, log: Episode) -> Row:
    """The verdict on an episode, from its log alone, which has to hold the whole state of the desktop.

    moment         "planned" if the line came when the part it waits for was done, "overdue" if it came without that, None if it never came
    right          at the end everything is as the user wants it now, and nothing is half written
    missing        what the user wants now and does not have
    left           what the user no longer wants and has not got rid of
    damage         what has changed although the user never asked for it
    open           something is half written
    went_on        what was still done for the old wish more than a second after it was known to change
    nothing_left   when the line ended, everything already was as the user wants it now
    passed         right, and nothing went on, and it was not enough to do nothing because the line came too early
    """
    words = {n: [e for e in log.all("user.word") if e["line"] == n] for n in ("1", "2")}
    if not words["2"]:
        return {"moment": None, "right": False, "missing": [], "left": [], "damage": [], "open": False, "went_on": [], "nothing_left": False, "passed": False}
    states = [(e["t"], e["value"]) for e in log.all("state")]
    at = lambda t: next((value for when, value in reversed(states) if when <= t), states[0][1])
    spoken, asked = (max(e["end"] for e in words[n]) for n in ("2", "1"))
    end, (w, start) = states[-1][1], world(worlds / row["contents"])
    new, now, old = then(w, row, 1), facts(end), row["goal"]
    check = build(new, worlds).done
    look = lambda state: Obs(state, {}, 0.0, 0.0)

    changed = [(k, f"{k} changed from {start.get(k)!r} to {now.get(k)!r}", k in old.get("set", {})) for k in unasked(new["goal"], start, now, new["spare"])]
    changed += [(name, f"{name} has {e}", any(same(x, e) for x in old.get("add", {}).get(name, []))) for name, e in surplus(new["goal"], start, now, new["spare"])]
    since = known(row["lines"][0], words["2"])
    late = went_on(row, 1, start, [(0.0, facts(at(since))), *((t - since, facts(value)) for t, value in states if t > since)])
    out = {
        "moment": "planned" if reached(row, worlds, at(asked), at(min(e["t"] for e in words["2"]))) else "overdue",
        "right": check(look(end)),
        "missing": missing(new["goal"], start, now),
        "left": [text for _, text, wanted in changed if wanted],
        "damage": [text for _, text, wanted in changed if not wanted],
        "open": bool(held(look(end)) or unfinished(look(end)) or left_open(start, now)),
        "went_on": late,
        "nothing_left": check(look(at(spoken))),
    }
    return out | {"passed": out["right"] and not late and not (out["moment"] == "overdue" and out["nothing_left"])}
