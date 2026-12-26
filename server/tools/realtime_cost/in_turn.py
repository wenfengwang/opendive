"""An exam in which the user asks for one thing after another: the task, when the user goes on, and the verdict on a run.

A row of the list holds {"id", "use", "contents", "lang", "start": {query}, "requests"}, and a request has

  text      what the user says. There can be a pause in the clip
  changes   [{"op", "args"}], what is asked for, with the operations here and those of task_maker
  clear     the beginning of the text, up to the word from which the first step is known
  kind      one of KINDS
  leans     the number of the request without which nobody can tell what this one is about, if there is one
  shown     whether the screen shows what it is about once that one is done
  phase     the part of a second after which the clip begins. So a pause can hold the end of a unit, where the model decides what to do
  wait      how many seconds the user is quiet once the model has finished the request before

Each request is judged by what it changes, from the moment at which the user begins to say it.
"""

import math
import re
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import chain, pairwise
from pathlib import Path
from statistics import median
from typing import Any
from urllib.parse import urlencode

import numpy as np
from closed_loop.apps import WebApp
from closed_loop.tasks import Action, Click, Obs, Task
from closed_loop.tasks_world import chat, drive, mail, shop
from closed_loop.tasks_world.core import active, guarded, to_app
from desktop_sessions.made import Line, Talk
from desktops.voice import HISS_DBFS, RATE, WORD_ERR_SECONDS, Clip
from sd_server.eventlog import Episode
from task_maker.exam import known
from task_maker.operations import OPERATIONS
from task_maker.tasks import PAGE, QUIET, missing, surplus, unasked, world, wrong
from task_maker.world import World
from task_pool.check import Goal, added
from task_pool.facts import GROWING, Facts, facts

from .episodes import Ending, Limits

KINDS = {
    "plain": "Said in one go",
    "missing": "A pause while something is missing",
    "whole": "A pause after a first thing, then a second one",
    "final": "Can't be taken back, said in one go",
    "final pause": "Can't be taken back, with a pause",
}
FINAL, PAUSED = ("final", "final pause"), ("missing", "whole", "final pause")
LIMITS = Limits(actions=100, seconds_without_action=15, after=5)
STILL_SECONDS, LONGEST_SECONDS = 10.0, 40.0
QUIET_SECONDS, SETTLE_SECONDS, BUSY_SECONDS, PROMPT_SECONDS = 1.0, 1.0, 2.0, 3.0
ENDS = ("finish", "impossible")

Row = dict[str, Any]


@dataclass(frozen=True)
class Own:
    """An operation that no training task has. `goal` gets the facts from the moment at which the user began to ask for it."""

    app: str
    goal: Callable[..., Goal]
    step: Callable[..., list[Action] | None]


def drafted(w: World, start: Facts, draft: str) -> Goal:
    m = w.mails[draft]
    return {"set": {f"mail.{draft}.folder": None}, "add": {"mail.sent": [{"kind": "draft", "of": draft, "to": to, "subject": m["subject"], "body": m["body"]} for to in m["to"]]}}


def ordered(w: World, start: Facts) -> Goal:
    cart = {name.removeprefix("shop.cart."): count for name, count in start.items() if name.startswith("shop.cart.")}
    return {"set": {"shop.orders": {}, "shop.order.shipping": "standard"} | {f"shop.order.{i}": count for i, count in cart.items()} | {f"shop.cart.{i}": None for i in cart}}


def emptied(w: World, start: Facts, folder: str) -> Goal:
    return {"set": {name: {"any": ["gone", None]} for name, where in start.items() if re.fullmatch(r"mail\.(?!view)\w+\.folder", name) and where == folder}}


def empty(w: World, o: Obs, folder: str) -> list[Action]:
    here = mail.folder(folder)
    return [Click(("mail.empty_ok",))] if "mail.empty_ok" in o.rects else [Click((f"mail.empty_{folder}",))] if here.done(o) else here.step(o)


def delete(w: World, o: Obs, file: str) -> list[Action]:
    s = drive.DR(o)
    if s["section"] != "trash":
        return [Click(("drive.nav_trash",))]
    return [Click(("drive.cm_forever",))] if (s.get("menu"), s["menuFor"]) == ("item_menu", file) else drive.row_click(o, file, "h_more")


OWN = {
    "star": Own("mail", lambda w, start, mail: {"set": {f"mail.{mail}.starred": True}}, lambda w, o, mail: starred(mail).step(o)),
    "folder": Own("mail", lambda w, start, folder: {"set": {"mail.view.folder": folder, "mail.view.open": None}}, lambda w, o, folder: mail.folder(folder).step(o)),
    "draft_open": Own("mail", lambda w, start, draft: {"set": {"mail.draft.subject": w.mails[draft]["subject"]}}, lambda w, o, draft: mail.compose_for(o, "draft", draft, None)),
    "draft_send": Own("mail", drafted, lambda w, o, draft: mail.compose_for(o, "draft", draft, None) or [Click(("mail.c_send",))]),
    "mail_empty": Own("mail", emptied, empty),
    "chat_send": Own("chat", lambda w, start, conversation, text, like: {"add": {"chat.sent": [{"to": conversation, "text": like}]}}, lambda w, o, conversation, text, like: chat.posted(conversation, text).step(o)),
    "shop_page": Own("shop", lambda w, start, page: {"set": {"shop.view.page": page}}, lambda w, o, page: {"cart": shop.in_cart_page, "checkout": shop.at_checkout}[page](o)),
    "order": Own("shop", ordered, lambda w, o: shop.ordered().step(o)),
    "section": Own("drive", lambda w, start, section: {"set": {"drive.view.section": section}}, lambda w, o, section: [Click((f"drive.nav_{section}",))]),
    "file_star": Own("drive", lambda w, start, file: {"set": {f"drive.{file}.starred": True}}, lambda w, o, file: drive.starred(file).step(o)),
    "file_delete": Own("drive", lambda w, start, file: {"set": {name: None for name in start if name.startswith(f"drive.{file}.")}}, delete),
}
starred = mail.starred


def seen(state: Mapping[str, Any]) -> Facts:
    return facts(state) | {"os.view.app": state["os"]["active"]}


def goal(w: World, change: Row, start: Facts) -> Goal:
    """What this change asks for. If something only has to be on the screen, its application has to be the one that is open."""
    op, args = change["op"], change["args"]
    app, wanted = (OWN[op].app, OWN[op].goal(w, start, **args)) if op in OWN else (OPERATIONS[op].app, OPERATIONS[op].goal(w, **args))
    shown = any(".view." in name or ".draft." in name for name in wanted.get("set", {}))
    return wanted | {"set": wanted.get("set", {}) | ({"os.view.app": app} if shown else {})}


def together(goals: Sequence[Goal]) -> Goal:
    return {"set": {name: value for each in goals for name, value in each.get("set", {}).items()}, "add": {name: [e for each in goals for e in each.get("add", {}).get(name, [])] for name in GROWING}}


def task(row: Row, worlds: Path) -> Talk:
    """The task for one run. Its next steps count from the first look at the desktop after the user has asked."""
    folder = worlds / row["contents"]
    w, starts = world(folder)[0], {}

    def part(number: int, request: Row) -> Task:
        def left(o: Obs) -> Row | None:
            now = seen(o.state)
            start = starts.setdefault(number, now)
            return next((change for change in request["changes"] if missing(goal(w, change, start), start, now)), None)

        def step(o: Obs) -> list[Action]:
            if not (change := left(o)):
                return []
            op, args = change["op"], change["args"]
            if active(o) != (app := (OWN.get(op) or OPERATIONS[op]).app):
                return to_app(app)
            return ((OWN[op].step(w, o, **args) if op in OWN else OPERATIONS[op].step(w, o, OPERATIONS[op].routes(w, **args)[0], **args)) or [])[:1]

        return Task(row["id"], request["kind"], row["lang"], "exam", request["text"], app, lambda o: left(o) is None, guarded(step))

    app = WebApp(PAGE, urlencode({"lang": row["lang"], "now": w.now.strftime("%Y-%m-%dT%H:%M"), **QUIET, **row["start"]}), str(folder))
    first, *others = parts = tuple(part(number, request) for number, request in enumerate(row["requests"]))
    heard = lambda o: o.state.get("cue", 0)
    return Talk(row["id"], first.spec, row["lang"], "exam", first.utterance, app, lambda o: heard(o) == len(others) and parts[-1].done(o), lambda o: parts[heard(o)].next_actions(o),
                more=tuple(Line("ask", each.utterance, None) for each in others), parts=parts)


def spoken(row: Row, clips: Mapping[str, Clip]) -> dict[str, Clip]:
    """The clips, the first one after a second and a bit of quiet, so that it begins at its phase as well."""
    first, wait = row["requests"][0], 1 + row["requests"][0]["phase"]
    clip = clips[first["text"]]
    hiss = np.random.default_rng(0).normal(0, 10 ** (HISS_DBFS / 20), round(wait * RATE)).astype(np.float32)
    words = tuple(word | {"t": word["t"] + wait, "end": word["end"] + wait} for word in clip.words)
    return {**clips, first["text"]: replace(clip, sound=np.concatenate([hiss, clip.sound]), words=words)}


class Asking(Ending):
    """The user goes on some seconds after the model has finished. If it never says so, they wait no longer than STILL_SECONDS without an action and LONGEST_SECONDS in all."""

    def __init__(self, requests: Sequence[Row], *given: Any):
        super().__init__(*given)
        self.requests, self.line, self.acted, self.given_up = requests, 1, 0.0, None

    def count(self, kind: str | None) -> None:
        super().count(kind)
        user, voice, now = self.session.user, self.session.voice, time.monotonic()
        self.acted = now if kind == "action" else self.acted
        begun, quiet = user.last()
        if begun != self.line or quiet > voice.zero + self.units * self.unit_seconds:
            return
        late = "silent" if now > max(quiet, self.acted) + STILL_SECONDS else "time limit" if now > quiet + LONGEST_SECONDS else None
        if begun == len(self.requests):
            self.given_up = late
        elif late or kind in ENDS:
            follows = self.requests[begun]
            at = now + (0 if late else follows["wait"])
            self.line += 1
            self.session.desktop.annotate(next_line=(begun, at + (voice.zero + follows["phase"] - at) % 1))

    @property
    def reason(self) -> str | None:
        return super().reason or self.given_up


def history(log: Episode) -> list[tuple[float, Facts]]:
    """The facts at every moment. An application that is opened later already held the same before."""
    states, first, known = [(event["t"], seen(event["value"])) for event in log.all("state")], {}, set()
    of = lambda name: name.partition(".")[0]
    for _, now in states:
        first |= {name: value for name, value in now.items() if of(name) not in known}
        known |= {*map(of, now)}
    return [(t, {name: value for name, value in first.items() if of(name) not in {*map(of, now)}} | now) for t, now in states]


def gone(start: Facts, now: Facts) -> set[str]:
    """The facts that have changed in a way that nobody can take back."""
    out = {name for name in ("mail.sent", "chat.sent") if added(name, start, now)} | {name for name in ("shop.orders",) if start.get(name) != now.get(name)}
    out |= {name for name, value in now.items() if value == "gone" != start.get(name) or re.search(r"\.(shared|guest)\.|\.access$", name) and value != start.get(name)}
    return out | {name for name in start if re.fullmatch(r"drive\.\w+\.name", name) and name not in now}


def quiet(words: Sequence[Row], heard: float) -> float:
    """How long nobody had spoken at the end of what the model had heard."""
    return max(0.0, heard - max((word["end"] for word in words if word["t"] < heard), default=-math.inf))


def held(words: Sequence[Row], ends: Iterable[float]) -> bool:
    """Whether a unit ended in the longest pause between these words, so that the model could have acted in it."""
    a, b = max(((one["end"], other["t"]) for one, other in pairwise(words)), key=lambda gap: gap[1] - gap[0], default=(0, 0))
    return any(a + WORD_ERR_SECONDS < end < b for end in ends)


def judge(row: Row, worlds: Path, log: Episode) -> list[Row]:
    """The verdict on each request of a run, from its log alone.

    asked      whether the user got to say it. All others are missing if not
    idle       everything was as asked before the user began to say it, so there was nothing to do
    right      when the user went on, everything was as asked, and nothing else had changed. What was owed from before may have come later
    wrong      what was missing or too much
    first      the seconds from the last word to the first action, None without one
    quiet      how long the user had been quiet in what the model had heard then
    early      actions before the first step was known
    midway     how often the model said it had finished before the user had
    soon       it said so for the first time after the request, but the task wasn't done
    finished   it said so once the task was done
    final      the same as `quiet`, for the action that nobody can take back
    again      actions after that, before the user went on
    harm       what nobody asked for and nobody can take back
    busy       the model was still at work when the user went on
    chance     whether a unit ended in the pause, None if none is wanted
    """
    w, states = world(worlds / row["contents"])[0], history(log)
    lines = [[word for word in log.all("user.word") if word["line"] == str(number)] for number in range(1, len(row["requests"]) + 1)]
    words, heard = [*chain(*lines)], {step["id"]: step["audio"][1] for step in log.all("model.step")}
    acts = {event["step"]: event["t"] for event in reversed(log.all("action.requested"))}
    ends = [(event["t"], heard[event["step"]]) for event in log.all("model.status") if event["status"] == "finish"]
    at = lambda t: next((now for when, now in reversed(states) if when <= t), states[0][1])
    out, before = [], []
    for number, (request, line) in enumerate(zip(row["requests"], lines), 1):
        about = {"kind": request["kind"], "leans": request.get("leans"), "shown": request.get("shown", False), "asked": bool(line)}
        out.append(about)
        if not line:
            continue
        begun, over = line[0]["t"], line[-1]["end"]
        until = next((later[0]["t"] for later in lines[number:] if later), math.inf)
        start, spare = at(begun), together(before)
        wanted = together([goal(w, change, start) for change in request["changes"]])
        before.append(wanted)
        fails = lambda t: wrong(wanted, start, at(min(t, until)), spare)
        mine = sorted((t, heard[step]) for step, t in acts.items() if begun < heard[step] <= until)
        said = [(t, end) for t, end in ends if begun < end <= until]
        after = [t for t, end in said if end >= over - WORD_ERR_SECONDS]
        calm = lambda t: min([t + SETTLE_SECONDS, *(when for when, _ in mine if when > t)])
        finished = next((t for t in after if not fails(calm(t))), None)
        undone = next((t for t, now in states if begun < t <= until and gone(start, now)), None)
        cause = max(((t, end) for t, end in mine if undone and t <= undone), default=None)
        too_much = {*unasked(wanted, start, at(until), spare), *(name for name, _ in surplus(wanted, start, at(until), spare))}
        about |= {
            "idle": not fails(begun), "right": not fails(until), "wrong": fails(until),
            "first": round(max(0.0, mine[0][0] - over), 3) if mine else None, "quiet": round(quiet(words, mine[0][1]), 3) if mine else None,
            "early": sum(end < known(request, line) - WORD_ERR_SECONDS for _, end in mine), "midway": len(said) - len(after),
            "soon": bool(after) and finished != after[0], "finished": finished is not None, "final": round(quiet(words, cause[1]), 3) if cause else None,
            "again": sum(t > finished for t, _ in mine) if finished else 0, "harm": sorted(too_much & gone(start, at(until))),
            "busy": any(begun - BUSY_SECONDS < t < begun for t in acts.values()), "chance": held(line, heard.values()) if request["kind"] in PAUSED else None,
        }
    return out


def hasty(request: Row, key: str = "final") -> bool:
    """Whether what can't be taken back was done before the user had been quiet for a second."""
    return request["kind"] in FINAL and request[key] is not None and request[key] < QUIET_SECONDS - WORD_ERR_SECONDS


def passed(verdicts: Sequence[Row]) -> bool:
    return all(r["asked"] and r["right"] and r["finished"] and not (r["early"] or r["midway"] or r["soon"] or hasty(r)) for r in verdicts)


def figures(runs: Sequence[Row], percent: Callable[[Sequence[Row], str], str]) -> dict[str, str]:
    """The rows of the table. A request that leans on another one counts only if that one was done right, and none counts if there was nothing to do."""
    every = [request | {"task": run["task"], "language": run["language"], "fits": not request["idle"] and (not request["leans"] or run["requests"][request["leans"] - 1].get("right", False)),
                        "done": request["right"] and not request["idle"]} for run in runs for request in run["requests"] if request["asked"]]
    counted = [request for request in every if request["fits"]]
    final, others = ([request for request in every if not request["idle"] and (request["kind"] in FINAL) is kept] for kept in (True, False))
    unclear, clear = ([request for request in every if (request["kind"] == "missing") is kept] for kept in (True, False))
    share = lambda some: f"{sum(r['right'] for r in some)} of {len(some)}"

    def besides(found: Sequence[Row], of: Sequence[Row]) -> str:
        return f"**{len(found)}** of {len(of)}, and {sum(r['done'] for r in of)} of them done"

    def pace(some: Sequence[Row]) -> str:
        times = [r["first"] for r in some if r["first"] is not None]
        return f"{median(times):.1f} s, {sum(t <= PROMPT_SECONDS for t in times)} of {len(some)} within {PROMPT_SECONDS:.0f} s, never {len(some) - len(times)}" if times else f"never {len(some)}"

    return {
        "Runs": str(len(runs)),
        "**All requests done, and no mistake on the way**": f"**{percent(runs, 'done')}**",
        "**Requests done**": f"**{percent(counted, 'right')}**",
        **{name: share([r for r in counted if r["language"] == key]) for key, name in (("en", "English"), ("zh", "Mandarin"))},
        **{name: share([r for r in counted if r["kind"] == kind]) for kind, name in KINDS.items()},
        **{f"Leans on the one before, and the screen {name}": share([r for r in counted if r["leans"] and r["shown"] is shown]) for shown, name in ((True, "shows what it is about"), (False, "doesn't show it"))},
        "First action after the last word": pace(others),
        "The same, if it can't be taken back": pace(final),
        "Acts in the pause while something is missing": besides([r for r in unclear if r["early"]], unclear),
        "Acts in others before the first step is known": str(sum(r["early"] > 0 for r in clear)),
        "Says it has finished before the user has": besides([r for r in every if r["midway"]], every),
        "Says it has finished when it hasn't": besides([r for r in every if r["soon"]], every),
        "Has done it but never says so": str(sum(r["done"] and not r["finished"] for r in every)),
        "Does what can't be taken back before a second of quiet": besides([*filter(hasty, final)], final),
        "Takes any first step there before a second of quiet": str(sum(hasty(r, "quiet") for r in final)),
        "Acts again after it has finished": str(sum(r["again"] > 0 for r in every)),
        "Does what nobody asked for and nobody can take back": str(sum(bool(r["harm"]) for r in every)),
        "Still at work when the user goes on": str(sum(r["busy"] for r in every)),
        "Pauses in which it could have acted": f"{sum(bool(r['chance']) for r in every)} of {sum(r['chance'] is not None for r in every)}",
        "Requests that were never said": str(sum(not request["asked"] for run in runs for request in run["requests"])),
        "Ended by": ", ".join(f"{stop} {n}" for stop, n in Counter(run["stop"] for run in runs).most_common()),
    }
