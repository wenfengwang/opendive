"""A made task as the closed loop runs it: the start, the check of the whole state, and the next step of the reference.

A row holds {"id", "contents", "lang", "start": {query}, "changes": [{"op", "args", "route", "read"?}], "goal", "request", ...}.
`contents` is the name of a folder from contents.py, which also has facts.json, the facts of the untouched applications.
"""

import json
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from closed_loop.apps import WebApp
from closed_loop.tasks import Action, Click, Obs, Task
from closed_loop.tasks_world.core import active, guarded, to_app
from closed_loop.tasks_world.mail import opened
from task_pool.check import added, changed, fits, pair
from task_pool.facts import GROWING, Facts, facts

from .operations import OPERATIONS, Goal
from .world import World

PAGE = "world/os.html"
APPS = ("mail", "calendar", "chat", "shop", "sheet", "settings")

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


def step(w: World, row: Row, start: Facts, o: Obs) -> list[Action]:
    now = facts(o.state)
    for c in row["changes"]:
        op = OPERATIONS[c["op"]]
        if missing(op.goal(w, **c["args"]), start, now):
            looked = read_first(o, c["read"], op.app) if "read" in c else None
            return looked if looked is not None else op.step(w, o, c["route"], **c["args"]) if active(o) == op.app else to_app(op.app)
    return []


@cache
def world(folder: Path) -> tuple[World, Facts]:
    known = folder / "facts.json"
    return World(folder), json.loads(known.read_text(encoding="utf-8")) if known.exists() else {}


def build(row: Row, worlds: Path) -> Task:
    folder = worlds / row["contents"]
    w, start = world(folder)
    app = WebApp(PAGE, urlencode({"lang": row["lang"], "apps": ",".join(APPS), "now": w.now.strftime("%Y-%m-%dT%H:%M"), "newmail": "", "chatin": "", "updnote": "99999", "dealend": "0", **row["start"]}), str(folder))
    return Task(row["id"], "+".join(c["op"] for c in row["changes"]), row["lang"], "made", row.get("request", ""), app,
                lambda o: not wrong(row["goal"], start, facts(o.state)), guarded(lambda o: step(w, row, start, o)))
