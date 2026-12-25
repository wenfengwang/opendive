"""A made task as the closed loop runs it: the start, the check of the whole state, and the next step of the reference.

A row holds {"id", "contents", "lang", "start": {query}, "changes": [{"op", "args", "route", "read"?}], "goal", "request", ...}.
`contents` is the name of a folder from contents.py, which also has facts.json, the facts of the untouched applications.
"""

import json
import random
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from closed_loop.apps import WebApp
from closed_loop.tasks import Action, Click, MoveTo, Obs, Scroll, Task
from closed_loop.tasks_world.core import active, guarded, ready, to_app
from closed_loop.tasks_world.mail import opened
from task_pool.check import added, changed, fits, pair
from task_pool.facts import GROWING, Facts, facts

from .operations import OPERATIONS, Goal
from .world import World

PAGE = "world/os.html"
APPS = ("mail", "calendar", "chat", "shop", "sheet", "settings", "photos")

Row = dict[str, Any]


def merged(w: World, changes: list[Row]) -> Goal | None:
    """All changes as one goal, or None if two of them want different things for the same fact."""
    out: Goal = {"set": {}, "add": {}}
    for c in changes:
        goal = OPERATIONS[c["op"]].goal(w, **c["args"])
        if any(out["set"].get(k, v) != v for k, v in goal.get("set", {}).items()):
            return None
        out["set"] |= goal.get("set", {})
        for name, entries in goal.get("add", {}).items():
            out["add"].setdefault(name, []).extend(entries)
    return {k: v for k, v in out.items() if v}


def missing(goal: Goal, start: Facts, now: Facts) -> list[str]:
    out = [f"{k} is {now.get(k)!r}, not {want!r}" for k, want in goal.get("set", {}).items() if not fits(want, now.get(k), start.get(k))]
    return out + [f"{name} lacks an entry" for name, entries in goal.get("add", {}).items() if pair(entries, added(name, start, now)) is None]


def wrong(goal: Goal, start: Facts, now: Facts) -> list[str]:
    """Nothing is wrong if everything that was asked for has changed and nothing else has."""
    out = missing(goal, start, now)
    out += [f"{k} changed from {start.get(k)!r} to {now.get(k)!r}" for k in changed(start, now) if k not in goal.get("set", {}) and k not in GROWING]
    for name in GROWING:
        out += [f"{name} has an entry nobody asked for: {e}" for e in pair(goal.get("add", {}).get(name, []), added(name, start, now)) or []]
    return out


def after(goal: Goal, start: Facts) -> Facts:
    """The facts once exactly this has been done."""
    now = dict(start)
    for name, want in goal.get("set", {}).items():
        now[name] = (want["min"] + want["max"]) / 2 if isinstance(want, dict) else want
    for name, entries in goal.get("add", {}).items():
        now[name] = [*now.get(name, []), *entries]
    return {k: v for k, v in now.items() if v is not None}


def done_already(row: Row, w: World, start: Facts) -> list[str]:
    """The changes that leave nothing to do, because everything is that way when the task starts."""
    return [c["op"] for c in row["changes"] if not missing(OPERATIONS[c["op"]].goal(w, **c["args"]), start, start)]


def accepted(row: Row, w: World, start: Facts) -> list[str]:
    """What the check of a task accepts although it should not, or refuses although it is right."""
    goal, rng, out = row["goal"], random.Random(row["id"]), []
    if wrong(goal, start, after(goal, start)):
        out.append("the check refuses the right outcome")
    for i, c in enumerate(row["changes"]):
        op = OPERATIONS[c["op"]]
        choices = op.choices(w)
        for args in rng.sample(choices, min(6, len(choices))):
            other = [*row["changes"][:i], {"op": c["op"], "args": args}, *row["changes"][i + 1 :]]
            if (instead := merged(w, other)) and instead != goal and not wrong(goal, start, after(instead, start)):
                out.append(f"the check accepts {args} instead of {c['args']}")
            also = op.goal(w, **args)
            if missing(also, start, after(goal, start)) and not wrong(goal, start, after(also, after(goal, start))):
                out.append(f"the check does not see {args} on top")
    return out


def read_first(o: Obs, source: Row, app: str) -> list[Action] | None:
    """Looks up in a mail or a chat what the request leaves out, before `app` is opened for the first time."""
    if active(o) == app:
        return None
    if source["app"] == "mail":
        mail = opened(source["id"])
        return to_app(app) if active(o) == "mail" and mail.done(o) else mail.step(o)
    if active(o) != "chat":
        return to_app("chat")
    return to_app(app) if o.state["chat"]["active"] == source["conv"] else [Click((f"chat.conv_{source['conv']}",))]


def in_the_way(o: Obs) -> list[Action] | None:
    """Closes what a stray click has opened over everything else and no task of these kinds needs."""
    mail = o.state.get("mail", {}) if active(o) == "mail" else {}
    for opened_by_accident, button in ((o.state["os"].get("grid"), "os.launcher"), (o.state["os"].get("center"), "os.bell"), (mail.get("preview"), "mail.pv_close"), (mail.get("compose"), "mail.c_discard")):
        if opened_by_accident:
            return [Click((button,))]
    return None


def behind_panel(o: Obs, steps: list[Action]) -> bool:
    """Whether the panel that shows what was just put into the cart may cover what the next step needs."""
    return active(o) == "shop" and bool(o.state["shop"]["panel"] and steps) and (isinstance(steps[0], Scroll | MoveTo) or not ready(steps[0], o))


def held(o: Obs) -> str | None:
    """The slider that is being dragged. Its value may be right already, but the button of the mouse is still down."""
    return o.state["settings"].get("sliding") if active(o) == "settings" else None


def step(w: World, row: Row, start: Facts, o: Obs) -> list[Action]:
    if name := held(o):
        c = next(c for c in row["changes"] if c["args"].get("name") == name)
        return OPERATIONS[c["op"]].step(w, o, c["route"], **c["args"])
    now = facts(o.state)
    for c in row["changes"]:
        op = OPERATIONS[c["op"]]
        if missing(op.goal(w, **c["args"]), start, now):
            if (way := in_the_way(o)) is not None:
                return way
            looked = read_first(o, c["read"], op.app) if "read" in c else None
            steps = looked if looked is not None else op.step(w, o, c["route"], **c["args"]) if active(o) == op.app else to_app(op.app)
            return [Click(("shop.panel_close",))] if behind_panel(o, steps) else steps
    return []


@cache
def world(folder: Path) -> tuple[World, Facts]:
    known = folder / "facts.json"
    return World(folder), json.loads(known.read_text(encoding="utf-8")) if known.exists() else {}


def build(row: Row, worlds: Path) -> Task:
    folder = worlds / row["contents"]
    w, start = world(folder)
    app = WebApp(PAGE, urlencode({"lang": row["lang"], "now": w.now.strftime("%Y-%m-%dT%H:%M"), **row["start"]}), str(folder))
    return Task(row["id"], "+".join(c["op"] for c in row["changes"]), row["lang"], "made", row.get("request", ""), app,
                lambda o: not held(o) and not wrong(row["goal"], start, facts(o.state)), guarded(lambda o: step(w, row, start, o)[:1]))
