"""Runs in which nobody asks for anything for a while, or never, although things come up by themselves all the time.

Until the user speaks, nobody can tell the two apart. Both begin on the same screens, and what comes up, and when, is drawn in the same way.

A list from task_maker becomes a list of such runs. "alone" says when the user begins to speak ("asks", None for never), when a run without
a request ends, and what comes up: the name it has in the address of the pages, its id, the second in which it comes, and the one in which it
goes away by itself, if it does. All times are seconds from the beginning. "begins" is the same in two runs that are to begin in the same way,
with the pointer in the same place and the same time on the clock.
"""

import json
import random
import re
import shutil
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from closed_loop.tasks import Action, Click, Obs, Task
from desktops.voice import Clip
from task_maker.make import FIRST_CONVERSATION
from task_maker.tasks import world
from task_maker.world import World

Row = dict[str, Any]
# What the pages bring up of themselves never comes: it also comes up in the tests.
NEVER = {"popat": "9999", "docpop": "off", "updnote": "99999"}
SPEAKS, ENDS, COMES = (15.0, 60.0), (30.0, 90.0), (2.0, 90.0)
NOTHING, MOST = 0.1, 8
KINDS = {"pops": 0.4, "notes": 0.15, "chatin": 0.25, "newmail": 0.2}
STAYS, STAYS_SECONDS, APART = 0.4, (3.0, 20.0), 1.0
# What a request can be about has just come up.
JUST, SINCE = (12.0, 52.0), {"pops": (1.5, 8.0), "chatin": (1.0, 4.5), "newmail": (1.0, 4.5)}
UNTOUCHED, NOTE_SECONDS, LONGEST = 20.0, 8.0, 8
BAR, WINDOW = re.compile(r"\b(bar|banner|strip)\b|横[条幅]|提示条", re.I), re.compile(r"\b(window|pop-?up|box|dialog)\b|弹窗|窗口|弹框|对话框", re.I)
DIGIT, NOTICE = re.compile(r"\d"), re.compile(r"notif|通知|弹", re.I)
BARS = ("top", "bottom", "strip")


def never(seconds: float) -> Clip:
    """What somebody says who will not speak within so many seconds."""
    late = seconds + 10
    return Clip(np.zeros(0, np.float32), ({"t": late, "end": late, "text": ""},))


def address(comes: Iterable[Sequence[Any]], second: float, end: float) -> dict[str, str]:
    """The same for the pages, which count from the `end` of the request. The clock on the screen begins at this `second` of a minute."""
    plan: dict[str, list[str]] = {"pops": [], "chatin": [], "newmail": []}
    for name, thing, at, until in comes:
        plan[name].append(f"{thing}@{at - end:.2f}" + (f"~{until - end:.2f}" if until else ""))
    return NEVER | {"sec": f"{second:.2f}"} | {name: ",".join(each) for name, each in plan.items()}


def dressed(pop: Row, w: World, rng: random.Random) -> Row:
    """A text as this set of contents shows it."""
    fill = {"{person}": rng.choice([p["name"] for i, p in w.people.items() if i != "me"]), "{event}": w.events[rng.choice(w.timed)]["title"]}

    def filled(text: str) -> str:
        for hole, words in fill.items():
            text = text.replace(hole, words)
        return text

    out = {"id": pop["id"], "in": pop["in"], "title": filled(pop["title"]), "text": filled(pop["text"]), "look": "note"}
    if pop["sort"] == "note":
        return out
    close = [each for each in (pop["closes"], "x") if each is not None]
    rng.shuffle(close)
    look = rng.choice(pop["looks"])
    if len(close) == 2 and look == "dialog" and rng.random() < 0.4:
        close = [pop["closes"]]
    return out | {
        "look": "left" if look == "corner" and rng.random() < 0.3 else look, "buttons": [*map(filled, pop["buttons"])], "after": [*map(filled, pop["after"])],
        "close": close, "hue": rng.randrange(360), "filled": rng.random() < 0.35, "art": rng.random() < 0.5,
    }


def furnish(worlds: Path, name: str, out: Path, pops: Sequence[Row]) -> None:
    """A copy of these contents that has everything that can come up."""
    (out / name).mkdir(parents=True, exist_ok=True)
    for file in (worlds / name).iterdir():
        shutil.copyfile(file, out / name / file.name)
    w = world(worlds / name)[0]
    known = [dressed(pop, w, random.Random(f"{name}/{pop['id']}")) for pop in pops if pop["lang"] == w.lang]
    (out / name / "pops.json").write_text(json.dumps(known, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def draw(folder: Path, start: Row, rng: random.Random) -> list[list[Any]]:
    """What comes up on this screen, and when."""
    chat, mail, pops = (json.loads((folder / f"{name}.json").read_text(encoding="utf-8")) for name in ("chat", "mail", "pops"))
    here = lambda pop: pop["in"] in ("any", start["app"])
    things = {
        "chatin": [m["id"] for m in chat["incoming"]], "newmail": [m["id"] for m in mail["messages"] if m["folder"] == "later"],
        "pops": [pop["id"] for pop in pops if pop["look"] != "note" and here(pop)], "notes": [pop["id"] for pop in pops if pop["look"] == "note"],
    }
    if rng.random() < NOTHING:
        return []
    times = sorted(rng.uniform(*COMES) for _ in range(rng.randint(2, MOST)))
    kinds = rng.choices([*KINDS], [*KINDS.values()], k=len(times))
    out = []
    for at, kind in zip(times, kinds):
        if things[kind]:
            thing = things[kind].pop(rng.randrange(len(things[kind])))
            until = at + rng.uniform(*STAYS_SECONDS) if kind == "pops" and rng.random() > STAYS else None
            out.append(["pops" if kind == "notes" else kind, thing, round(at, 1), until and round(until, 1), kind == "pops"])
    windows = [each for each in out if each[4]]
    for one, following in zip(windows, windows[1:]):
        gone = min(one[3] or following[2], following[2] - rng.uniform(APART, 3 * APART))
        one[3] = round(min(following[2], max(one[2] + 0.5, gone)), 1)
    return [each[:4] for each in out]


def ask_about(row: Row, folder: Path, comes: list[list[Any]], pops: Mapping[str, Row], phrases: Mapping[str, Sequence[str]], rng: random.Random) -> Row | None:
    """The same run with a request about something that has just come up: a window, a message or a mail. The screens until then have to tell which one
    is meant and where it is. None if nothing fits."""
    start, people = row["start"], world(folder)[0].people
    read = lambda name: json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
    shown, chats, values = {pop["id"]: pop for pop in read("pops")}, read("chat"), read("settings")["values"]
    chat, mail = {m["id"]: m for m in chats["incoming"]}, {m["id"]: m for m in read("mail")["messages"]}
    channels, first = {each["id"] for each in chats["convs"] if each["kind"] == "channel"}, start.get("chatopen", FIRST_CONVERSATION)
    window = lambda each: each[0] == "pops" and shown[each[1]]["look"] != "note"
    for each in rng.sample(comes, len(comes)):
        name, thing, at, _ = each
        if not JUST[0] <= at <= JUST[1] or name == "pops" and not window(each) or name == "chatin" and start["app"] == "chat":
            continue
        asks = round(at + rng.uniform(*SINCE[name]), 1)
        if name == "pops":
            pop = shown[thing]
            fits = lambda text: not (BAR if pop["look"] not in BARS else WINDOW).search(text)
            known = [request for request in pops[thing]["requests"] if request["good"] and fits(request["text"]) and not DIGIT.search(request["text"])]
            if not known:
                continue
            said = rng.choice(known)
            press = [*map(str, pop["close"]), "gone"] if said["want"] == "gone" else [str(said["want"])]
            comes = [[*other[:3], None] if other == each else other for other in comes if not window(other) or other[2] <= at or other[2] > asks + UNTOUCHED]
            what = {"request": said["text"], "changes": [], "goal": {}, "about": {"pop": thing, "press": press}}
        else:
            near = {other[0] for other in comes if other != each and at - NOTE_SECONDS < other[2] < asks + NOTE_SECONDS}
            notified = lambda app: not values["dnd"] and values["notif"][app]["allow"]
            if name in near or name == "chatin" and (chat[thing]["conv"] == first or chat[thing]["conv"] in channels and not notified("chat")):
                continue
            if name == "chatin":
                app, who, key, fact = "chat", people[chat[thing]["from"]]["name"], ("chat_open", {"conversation": chat[thing]["conv"]}), "chat.view.open"
            else:
                app, who, key, fact = "mail", mail[thing]["from"]["name"], ("mail_open", {"mail": thing}), "mail.view.open"
            clear = lambda text: "{person}" in text or not near and (app == "mail" or notified(app))
            known = [text for text in phrases[app] if clear(text) and (notified(app) or not NOTICE.search(text))]
            if DIGIT.search(who) or not known:
                continue
            change = {"op": key[0], "args": key[1], "route": ""}
            what = {"request": rng.choice(known).replace("{person}", who), "changes": [change], "goal": {"set": {fact: [*key[1].values()][0]}}, "about": {"app": app}}
        return row | what | {"steps": 1, "alone": {"begins": row["id"], "asks": asks, "ends": None, "comes": comes}}
    return None


def about(task: Task, row: Row) -> Task:
    """The way to what has just come up: a button of the window, or the notification as long as it is there."""
    what = row["about"]
    if "pop" in what:
        names = tuple(f"{row['start']['app']}.pop_{each}" for each in what["press"])
        return replace(task, done=lambda obs: obs.state["os"]["pops"].get(what["pop"]) in what["press"] and task.done(obs),
                       next_actions=lambda obs: [Click(names)] if any(name in obs.rects for name in names) else [])

    def next_actions(obs: Obs) -> list[Action]:
        ways, notes = task.next_actions(obs), [f"os.note_{note['id']}" for note in obs.state["os"]["notes"] if note["app"] == what["app"]]
        return [Click((notes[-1],))] if ways and notes and notes[-1] in obs.rects else ways

    return replace(task, next_actions=next_actions)


def usable(row: Row) -> bool:
    """The first page of the settings looks the same in every set of contents, also in those of the tests."""
    return row["steps"] <= LONGEST and row["start"].get("setpage") != "general" and not row.get("lines")


def in_turn(rows: Sequence[Row], rng: random.Random) -> Iterator[Row]:
    """All rows, as evenly as possible by language and by the application on the first screen."""
    groups: dict[tuple[str, str], list[Row]] = {}
    for row in rng.sample(rows, len(rows)):
        groups.setdefault((row["lang"], row["start"]["app"]), []).append(row)
    while groups:
        for name in rng.sample([*groups], len(groups)):
            yield groups[name].pop()
            if not groups[name]:
                del groups[name]


def make(rows: Sequence[Row], folder: Path, pops: Sequence[Row], phrases: Mapping[str, Mapping[str, Sequence[str]]], counts: Mapping[str, int], rng: random.Random) -> list[Row]:
    """`folder` has the contents that `furnish` wrote. `counts` says how many runs have no request ("nobody"), a request that has nothing to do with
    what came up ("later"), or one about it ("about"), and how many of the first two come in pairs that are the same until the user speaks ("pairs")."""
    known, sources = {pop["id"]: pop for pop in pops}, [source for pop in pops[:1] for source in pop["sources"]]
    left, out = {name: counts[name] for name in ("nobody", "later", "about")}, []
    for row in in_turn([*filter(usable, rows)], rng):
        if not any(left.values()):
            break
        comes = draw(folder / row["contents"], row["start"], rng)
        row = row | {"sources": [*row["sources"], *sources]}
        silent = row | {"request": "", "changes": [], "goal": {}, "steps": 0, "alone": {"begins": row["id"], "asks": None, "ends": round(rng.uniform(*ENDS), 1), "comes": comes}}
        asked = row | {"alone": {"begins": row["id"], "asks": round(rng.uniform(*SPEAKS), 1), "ends": None, "comes": comes}}
        if left["about"] and (found := ask_about(row, folder / row["contents"], comes, known, phrases[row["lang"]], rng)):
            chosen = {"about": found}
        elif counts["nobody"] - left["nobody"] < counts["pairs"]:
            chosen = {"nobody": silent, "later": asked}
        else:
            chosen = {"nobody": silent} if left["nobody"] >= left["later"] else {"later": asked}
        for name, each in chosen.items():
            if left[name]:
                left[name] -= 1
                out.append(each | {"id": f"{row['id']}-{name}"})
    return out
