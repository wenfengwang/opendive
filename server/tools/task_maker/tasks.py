"""A made task as the closed loop runs it: the start, the check of the whole state, and the next step of the reference.

A row holds {"id", "contents", "lang", "start": {query}, "changes": [{"op", "args", "route", "read"?}], "goal", "request", ...}.
`contents` is the name of a folder from contents.py, which also has facts.json, the facts of the untouched applications.

What the user says while the request is being carried out is in "lines": [{"kind", "text", "when": {"acts", "done"}, "changes", "goal", "stays"?}].
The line comes once so many actions have changed something on the page since the line before it, or since the request. `changes` and
`goal` are everything the user still wants then, counted from the start. `done` has the numbers of the changes that held when the line came, if the reference did the task. They count in
the `changes` that stood until then: those of the line before, and for the first line those of the request. What is no longer wanted has
to be put back, unless `stays` says that what was in `done` may remain, and then it may remain after all later lines too. In an exam
"clear" is the beginning of the text, up to the word from which it is known that the old wish changes.
"""

import json
import random
import re
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from closed_loop.apps import WebApp
from closed_loop.tasks import Action, Click, Key, MoveTo, Obs, Release, Scroll, Task, norm
from closed_loop.tasks_world import calendar as cal
from closed_loop.tasks_world.chat import to_conv
from closed_loop.tasks_world.core import active, guarded, ready, to_app
from closed_loop.tasks_world.mail import opened
from task_pool.check import added, changed, fits, left, pair, same
from task_pool.facts import GROWING, Facts, facts

from .final import known
from .operations import OPERATIONS, Goal
from .world import World

PAGE = "world/os.html"
APPS = ("mail", "calendar", "chat", "shop", "sheet", "settings", "photos")
# Without what the applications do by themselves: mail and messages that arrive, and advertising.
QUIET = {"newmail": "", "chatin": "", "updnote": "99999", "popat": "9999"}

Row = dict[str, Any]


def merged(w: World, changes: list[Row]) -> Goal | None:
    """All changes as one goal, or None if two of them want different things for the same fact."""
    out: Goal = {"set": {}, "add": {}}
    for c in changes:
        goal = known(c["op"]).goal(w, **c["args"])
        if any(out["set"].get(k, v) != v for k, v in goal.get("set", {}).items()):
            return None
        out["set"] |= goal.get("set", {})
        for name, entries in goal.get("add", {}).items():
            out["add"].setdefault(name, []).extend(entries)
    return {k: v for k, v in out.items() if v}


def missing(goal: Goal, start: Facts, now: Facts) -> list[str]:
    out = [f"{k} is {now.get(k)!r}, not {want!r}" for k, want in goal.get("set", {}).items() if not fits(want, now.get(k), start.get(k))]
    return out + [f"{name} lacks an entry" for name, entries in goal.get("add", {}).items() if pair(entries, added(name, start, now)) is None]


def unasked(goal: Goal, start: Facts, now: Facts, spare: Goal) -> list[str]:
    """The facts that have changed although nobody asked for it."""
    asked, may = goal.get("set", {}), spare.get("set", {})
    return [k for k in changed(start, now) if k not in asked and k not in GROWING and not (k in may and left(may[k], now.get(k), start.get(k)))]


def surplus(goal: Goal, start: Facts, now: Facts, spare: Goal) -> list[tuple[str, Any]]:
    """The new entries that nobody asked for."""
    out = []
    for name in GROWING:
        wanted, got, may = goal.get("add", {}).get(name, []), added(name, start, now), [*spare.get("add", {}).get(name, [])]
        rest = pair(wanted, got)
        for e in rest if rest is not None else [e for e in got if not any(same(x, e) for x in wanted)]:
            known = next((x for x in may if same(x, e)), None)
            may.remove(known) if known else out.append((name, e))
    return out


def wrong(goal: Goal, start: Facts, now: Facts, spare: Goal | None = None) -> list[str]:
    """Nothing is wrong if everything that was asked for has changed and nothing else has. What `spare` asks for may be done, half done or not done."""
    spare = spare or {}
    out = missing(goal, start, now)
    out += [f"{k} changed from {start.get(k)!r} to {now.get(k)!r}" for k in unasked(goal, start, now, spare)]
    return out + [f"{name} has an entry nobody asked for: {e}" for name, e in surplus(goal, start, now, spare)]


def then(w: World, row: Row, number: int) -> Row:
    """The task as it stands once so many lines have followed the request."""
    if not number:
        return row
    line, before = row["lines"][number - 1], then(w, row, number - 1)
    spare = [before.get("spare", {}), merged(w, [before["changes"][i] for i in line["when"]["done"]]) if line.get("stays") else {}]
    may = {"set": {k: v for goal in spare for k, v in goal.get("set", {}).items()}, "add": {name: [e for goal in spare for e in goal.get("add", {}).get(name, [])] for name in GROWING}}
    return row | {"request": line["text"], "changes": line["changes"], "goal": line["goal"], "said": number, "spare": may}


def after(goal: Goal, start: Facts) -> Facts:
    """The facts once exactly this has been done."""
    now = dict(start)
    for name, want in goal.get("set", {}).items():
        now[name] = want["any"][0] if isinstance(want, dict) and "any" in want else (want["min"] + want["max"]) / 2 if isinstance(want, dict) else want
    for name, entries in goal.get("add", {}).items():
        now[name] = [*now.get(name, []), *entries]
    return {k: v for k, v in now.items() if v is not None}


def done_already(row: Row, w: World, start: Facts) -> list[str]:
    """The changes that leave nothing to do, because everything is that way when the task starts."""
    return [c["op"] for c in row["changes"] if not missing(OPERATIONS[c["op"]].goal(w, **c["args"]), start, start)]


def accepted(row: Row, w: World, start: Facts) -> list[str]:
    """What the check of a task accepts although it should not, or refuses although it is right."""
    goal, spare, rng, out = row["goal"], row.get("spare", {}), random.Random(row["id"]), []
    if wrong(goal, start, after(goal, start), spare):
        out.append("the check refuses the right outcome")
    for i, c in enumerate(row["changes"]):
        op = OPERATIONS[c["op"]]
        choices = op.choices(w)
        for args in rng.sample(choices, min(6, len(choices))):
            if args == c["args"]:
                continue
            other = [*row["changes"][:i], {"op": c["op"], "args": args}, *row["changes"][i + 1 :]]
            if (instead := merged(w, other)) and instead != goal and not wrong(goal, start, after(instead, start), spare):
                out.append(f"the check accepts {args} instead of {c['args']}")
            also = op.goal(w, **args)
            # The check does not mind how much has been read.
            if also.get("set", {}).keys() <= spare.get("set", {}).keys() or all(k.endswith(".unread") for k in [*also.get("set", {}), *also.get("add", {})]):
                continue
            if missing(also, start, after(goal, start)) and not wrong(goal, start, after(also, after(goal, start)), spare):
                out.append(f"the check does not see {args} on top")
    return out


def ignored(row: Row, w: World, start: Facts) -> list[str]:
    """The lines after the request that make no difference to the check, so that a model could miss them."""
    parts = [then(w, row, n) for n in range(len(row.get("lines", [])) + 1)]
    return [f"the check accepts that line {n + 1} was not heard" for n, (old, new) in enumerate(zip(parts, parts[1:])) if not wrong(new["goal"], start, after(old["goal"], start), new["spare"])]


def went_on(row: Row, number: int, start: Facts, seen: list[tuple[float, Facts]]) -> list[str]:
    """What was still done for wishes that line `number` took back. `seen` has the facts in order, with the seconds since that was known."""
    old, new = [row, *row["lines"]][number - 1 : number + 1]
    typed = lambda changes: {norm(c["args"][k]) for c in changes if c["op"] != "setting" for k in ("title", "notes", "text", "value") if k in c["args"]}
    words = typed(c for c in old["changes"] if c not in new["changes"])
    return carried_on(old["goal"], new["goal"], {known(c["op"]).app for c in new["changes"]}, words, typed(new["changes"]), number, start, seen)


def carried_on(old: Goal, new: Goal, here: set[str], words: set[str], kept: set[str], number: int, start: Facts, seen: list[tuple[float, Facts]]) -> list[str]:
    """The same for goals. `here` has the applications in which the new wish is done, and `words` and `kept` have what is typed for the old one and for the new one.

    One second is allowed, because an action may be under way. A count or a slider may pass the old value on its way.
    What is only shown on the screen does not count if the new wish leads through the same application.
    """
    now_wanted = new.get("set", {})
    passed = lambda v: isinstance(v, int) and not isinstance(v, bool) or isinstance(v, dict) and "max" in v and v["max"] - v["min"] > 1
    gone = {k: v for k, v in old.get("set", {}).items() if now_wanted.get(k) != v and not (k in now_wanted and passed(v)) and not (".view." in k and k.split(".")[0] in here)}
    entries = [(name, e) for name, some in old.get("add", {}).items() for e in some if e not in new.get("add", {}).get(name, [])]
    # Putting back what the old wish has changed is no old wish, even while it is being typed and still begins like one.
    kept = kept | {norm(str(start[k])) for k in gone if start.get(k) is not None}
    out = []
    for (_, before), (seconds, now) in zip(seen, seen[1:]):
        if seconds <= 1:
            continue
        late = [k for k, v in gone.items() if fits(v, now.get(k), start.get(k)) and not fits(v, before.get(k), start.get(k))]
        late += [name for name, e in entries if sum(same(e, x) for x in now.get(name, [])) > sum(same(e, x) for x in before.get(name, []))]
        for k, v in now.items():
            half = norm(v) if ".draft." in k and isinstance(v, str) and len(v) > len(str(before.get(k, ""))) else ""
            if half and any(x.startswith(half) for x in words) and not any(x.startswith(half) for x in kept):
                late.append(k)
        out += [f"{k} became {now.get(k)!r} {seconds:.1f} s after line {number}" for k in late]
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
    return to_app(app) if o.state["chat"]["active"] == source["conv"] else to_conv(o, source["conv"])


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


def put_back(w: World, name: str, start: Facts) -> Row | None:
    """The change that makes one fact what it was at the start. None if the applications have no way for it, or only one that our own tests are about."""
    app, *rest = name.split(".")
    old = start.get(name)

    def change(op: str, **args: Any) -> Row:
        return {"op": op, "args": args, "route": OPERATIONS[op].routes(w, **args)[0]}

    match app, rest:
        case "mail", [mail, "folder"] if mail in w.mails:
            return change("mail_move", mails=[mail], to=old or "inbox")
        case "mail", [mail, "label", label]:
            return change("mail_label", mails=[mail], label=label, on=bool(old))
        case "calendar", ["hidden", calendar]:
            return change("calendar_shown", calendar=calendar, shown=not old)
        case "calendar", [event, "title" | "notes" as what] if event in w.timed:
            return change(f"event_{what}", event=event, **{what: old or ""})
        case "shop", ["saved" | "cart", product, *_] if f"shop.saved.{product}" in start:
            return change("saved_for_later", product=product, to="saved")
        case "shop", ["saved", product]:
            return change("saved_for_later", product=product, to="cart" if f"shop.cart.{product}" in start else "gone")
        case "shop", ["cart", product, *kind] if "deal" not in kind:
            p = w.products[product]
            color, size = next((c["name"] for c in p["colors"] if c["id"] in kind), ""), next((x for x in p["sizes"] if str(x) in kind), 0)
            return change("cart", product=product, color=color, size=size, count=old or 0)
        case "sheet", [*tab, ref] if re.fullmatch(r"[A-J]\d+", ref) and not (raw := w.sheets[".".join(tab)].get(ref, "")).startswith("="):
            return change("cell", sheet=".".join(tab), cell=ref, value=raw)
        case "settings", _ if (control := ".".join(rest)) in w.controls and w.reachable(control):
            return change("setting", name=control, value=str(old))
    return None


def unfinished(o: Obs) -> list[Action] | None:
    """Closes what is half written or half chosen in the application on the screen."""
    app = active(o)
    s = o.state.get(app) or {}
    if app == "calendar" and (s["editor"] or s.get("menu") or (s["pop"] or {}).get("kind") == "quick"):
        return cal.leave(o) or [Click(("calendar.pop_close", "calendar.qc_close"))]
    if app == "sheet" and not s["editing"] and "sheet.draft.cell" in facts(o.state):
        # The bar keeps its words until something else has the focus: open the cell itself, and leave it the next time.
        return [Click((f"sheet.c_{s['sel']}",), 2)]
    if app == "sheet" and s["editing"] or app in ("mail", "settings") and s.get("menu"):
        return [Key(("escape",))]
    if app == "photos" and s["drag"]:
        return [Release()] if s["drag"]["over"] is None else [MoveTo(("photos.grid",))]
    return None


def left_open(start: Facts, now: Facts) -> list[str]:
    """What stands in a form that nobody has sent or closed. Words in a search box do no harm, and the shop has no other forms."""
    return [k for k, v in now.items() if ".draft." in k and not k.startswith("shop.") and not k.endswith(".search") and start.get(k) != v]


def goes_on(o: Obs, steps: list[Action]) -> bool:
    """Whether these steps make use of what is half done on the screen. The others close it or leave it behind."""
    return bool(steps) and steps[0] not in (unfinished(o) or []) and not (isinstance(steps[0], Click) and steps[0].names[0].startswith("os.app_"))


def step(w: World, row: Row, start: Facts, o: Obs) -> list[Action]:
    now = facts(o.state)
    back = [c for name in unasked(row["goal"], start, now, row.get("spare", {})) if (c := put_back(w, name, start))]
    todo = [c for i, c in enumerate(back) if c not in back[:i]] + [c for c in row["changes"] if missing(OPERATIONS[c["op"]].goal(w, **c["args"]), start, now)]
    if name := held(o):
        c = next((c for c in [*row["changes"], *back] if c["args"].get("name") == name), None)
        return OPERATIONS["setting"].step(w, o, c["route"], **c["args"]) if c else [Release()]
    if not todo:
        return (unfinished(o) or []) if row.get("said") else []
    if (way := in_the_way(o)) is not None:
        return way

    def toward(c: Row) -> list[Action]:
        op = OPERATIONS[c["op"]]
        looked = read_first(o, c["read"], op.app) if "read" in c else None
        return looked if looked is not None else op.step(w, o, c["route"], **c["args"]) if active(o) == op.app else to_app(op.app)

    steps = toward(todo[0])
    if row.get("said") and (close := unfinished(o)):
        steps = next((ways for c in todo if goes_on(o, ways := toward(c))), close)
    return [Click(("shop.panel_close",))] if behind_panel(o, steps) else steps


@cache
def world(folder: Path) -> tuple[World, Facts]:
    known = folder / "facts.json"
    return World(folder), json.loads(known.read_text(encoding="utf-8")) if known.exists() else {}


def at_first(row: Row, known: Facts) -> Facts:
    """What is known about the start, of those applications that are on the desktop."""
    apps = row.get("start", {}).get("apps")
    return known if apps is None else {name: value for name, value in known.items() if name.partition(".")[0] in apps.split(",")}


def build(row: Row, worlds: Path, every: bool = False) -> Task:
    """`next_actions` has one next step, or with `every` all that are equally good on this route."""
    folder = worlds / row["contents"]
    w, start = world(folder)
    start = at_first(row, start)
    app = WebApp(PAGE, urlencode({"lang": row["lang"], "now": w.now.strftime("%Y-%m-%dT%H:%M"), **row["start"]}), str(folder))
    spare = row.get("spare", {})

    def done(o: Obs) -> bool:
        now = facts(o.state)
        return not held(o) and not wrong(row["goal"], start, now, spare) and not (row.get("said") and (unfinished(o) or left_open(start, now)))

    following, cross = guarded(lambda o: step(w, row, start, o)[: None if every else 1]), random.Random(row["id"]).random() < 0.5

    def next_actions(o: Obs) -> list[Action]:
        """An offer in the way has two buttons that close it, and one half of the tasks uses the one with the cross."""
        return [Click(a.names[::-1]) if cross and isinstance(a, Click) and "shop.nl_close" in a.names else a for a in following(o)]

    return Task(row["id"], "+".join(c["op"] for c in row["changes"]), row["lang"], "made", row.get("request", ""), app, done, next_actions)
