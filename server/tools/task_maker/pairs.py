"""Makes many tasks that ask for two to four changes in one request, so that changes of every two sorts come together in enough of them.

    python -m task_maker pairs worlds out.jsonl --count 5000 --apart apart.json --writer writer.sock --reader reader.sock

Changes are of one sort if they take the same steps. A model that has practised two sorts one by one may still fail when they come together.
So some pairs of sorts are kept apart: `--apart` names a file with them, which no training task may join, and with `--exam` every task joins
at least one of them. PLACES says how many tasks stay in which application, and how many of these ask for only one thing.
"""

import json
import random
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import cached_property
from itertools import combinations, combinations_with_replacement
from pathlib import Path

from closed_loop.tasks_world import calendar as cal

from .kinds import kinds
from .make import OPS, Picker, finish, understood
from .model import Model, Unfinished
from .operations import OPERATIONS
from .tasks import Row, merged
from .world import World

SORTS = {
    "mail_open": "mail opened", "mail_file": "file of a mail opened", "mail_folder": "mail folder opened", "mail_all": "all mails of a list moved", "mail_next": "next mail opened", "mail_find": "mails searched",
    "event_title": "text of an event", "event_notes": "text of an event", "calendar_shown": "calendar hidden", "calendar_to": "days shown", "event_open": "event opened",
    "chat_open": "conversation opened", "chat_thread": "answers opened", "chat_find": "message found", "chat_unread": "conversation not read", "chat_details": "about a conversation opened",
    "saved_for_later": "list saved for later", "product_open": "product opened", "shop_page": "page of the shop opened", "percent": "column as percentages", "sheet_open": "sheet opened",
    "settings_page": "page of the settings opened", "photo_open": "photo opened", "photo_album": "photo into an album", "album_open": "album opened",
}
TOLD = {"event_new": "event from a message", "cell": "number from a message", "cart": "product from a message"}
# How many of a hundred tasks stay in one application, with one change and with several.
PLACES = {"across": (0, 39), "calendar": (6, 11), "sheet": (4, 13), "chat": (4, 6), "mail": (1, 5), "settings": (2, 5), "shop": (1, 2), "photos": (0, 1)}
SIZES = {False: {2: 45, 3: 32, 4: 23}, True: {2: 10, 3: 35, 4: 55}}
# How much more often some sorts come up: they came up least in the tasks before, and were done worst.
WEIGHTS = {"slider": 30, "days shown": 10, "event added": 6, "whole day added": 5, "calendar hidden": 7, "list of a setting": 3, "several mails moved": 3, "several mails labelled": 3, "all mails of a list moved": 3,
           "mail folder opened": 3, "page of the settings opened": 3, "page of the shop opened": 3, "album opened": 3, "cell": 3, "next mail opened": 6, "product into the cart": 2}
# The same for what is chosen among changes of one sort, and for the way to do them.
CHOICES, WAYS = {"holidays": 10}, {("calendar_to", "small month"): 3, ("event_new", "button"): 2}
LINKED, REFERS, NEAR, LEAST = 0.7, 0.6, 0.4, 8
# How many changes are looked at to find one to a thing that is easily taken for another.
ALIKE = 5
# These are about one thing out of several, which can be taken for another one.
ABOUT = {"mail opened", "next mail opened", "file of a mail opened", "mail moved", "mail back to the inbox", "several mails moved", "mail labelled", "several mails labelled", "text of an event", "event opened",
         "conversation opened", "answers opened", "message found", "conversation not read", "about a conversation opened", "cell", *TOLD.values()}
Pair = tuple[str, str]
Order = tuple[str, bool, str]


def sort(w: World, c: Row) -> str:
    """Changes of one sort take the same steps."""
    op, a = c["op"], c["args"]
    if "read" in c:
        return TOLD[op]
    match op:
        case "mail_move":
            return "mail back to the inbox" if a["to"] == "inbox" else "several mails moved" if len(a["mails"]) > 1 else "mail moved"
        case "mail_label":
            return "several mails labelled" if len(a["mails"]) > 1 else "mail labelled"
        case "event_new":
            return "event added" if a["start"] else "whole day added"
        case "cart":
            return "number in the cart" if a["product"] in w.cart else "product into the cart"
        case "shop_look":
            return "products sorted or filtered" if a["sort"] or a["filter"] or a["brand"] else "products searched"
        case "cell":
            return "total of a column" if a["value"].startswith("=") else "cell"
        case "setting":
            return {"slider": "slider", "menu": "list of a setting"}.get(w.controls[a["name"]].how, "switch")
    return SORTS[op]


def weight(name: str) -> float:
    return WEIGHTS.get(name, 1) * (2 if name in ABOUT else 1)


def pair(a: str, b: str) -> Pair:
    return (a, b) if a <= b else (b, a)


def pairs(w: World, changes: Iterable[Row]) -> list[Pair]:
    return [pair(a, b) for a, b in combinations([sort(w, c) for c in changes], 2)]


def place(changes: list[Row]) -> str:
    """The only application that a task needs, or `across`."""
    apps = {a for c in changes for a in (OPERATIONS[c["op"]].app, *([c["read"]["app"]] if "read" in c else []))}
    return apps.pop() if len(apps) == 1 else "across"


def order(row: Row) -> Order:
    return place(row["changes"]), len(row["changes"]) > 1, row["lang"]


def things(w: World, c: Row) -> set[str]:
    """What a change is about, so that another change can come back to it: that mail, that day, that album."""
    a = c["args"]
    out = {*a.get("mails", []), *(a[k] for k in ("mail", "event", "photo", "conversation", "message", "folder", "album", "list") if k in a)}
    if "read" in c:
        out.add(c["read"]["id" if c["read"]["app"] == "mail" else "conv"])
    if "message" in a:
        out.add(w.messages[a["message"]]["conv"])
    if day := w.events[a["event"]]["date"] if "event" in a else a.get("date"):
        out |= {f"{day} day", f"{cal.monday(day)} week"} if c["op"] != "calendar_to" else {f"{day} {a['view']}"}
    match c["op"]:
        case "mail_move":
            out.add(a["to"])
        case "mail_label":
            out.add(f"label:{a['label']}")
        case "cell":
            out |= {f"{a['sheet']} row {a['cell'][1:]}", f"{a['sheet']} column {a['cell'][0]}"}
        case "percent":
            out.add(f"{a['sheet']} column {a['column']}")
        case "cart":
            out.add(w.products[a["product"]]["cat"])
        case "shop_look":
            out.add(a["kind"])
    return out


class Even(Picker):
    """Takes every way to do the same thing about equally often, or by its weight, over all sets of contents."""

    def __init__(self, w: World, seed: int, taken: Counter[tuple[str, str]]):
        super().__init__(w, seed)
        self.taken = taken

    def way(self, op: str, routes: list[str]) -> str:
        route = min(dict.fromkeys(routes), key=lambda r: (self.taken[op, r] / WAYS.get((op, r), 1), self.rng.random()))
        self.taken[op, route] += 1
        return route


class Stock:
    """The changes of every sort that one set of contents has."""

    def __init__(self, w: World, seed: int, taken: Counter[tuple[str, str]] | None = None):
        self.w, self.picker, self.made = w, Even(w, seed, Counter() if taken is None else taken), 0
        self.rng = self.picker.rng

    @cached_property
    def by(self) -> dict[str, dict[str, list[Row]]]:
        """{sort: {group: changes}}. A setting or a calendar is a group, so that one with many values is not picked more often."""
        out: dict[str, dict[str, list[Row]]] = {}
        changes = [{"op": name, "args": args} for name in OPS for args in self.picker.choices[name]] + self.picker.told()
        for c in changes:
            if not kinds(OPERATIONS[c["op"]].goal(self.w, **c["args"])) & self.picker.held.keys():
                group = c["args"].get({"setting": "name", "calendar_shown": "calendar"}.get(c["op"], "")) or json.dumps(c, sort_keys=True)
                out.setdefault(sort(self.w, c), {}).setdefault(group, []).append(c)
        return out

    def first(self, name: str) -> Row:
        return next(iter(self.by[name].values()))[0]

    def app(self, name: str) -> str:
        return OPERATIONS[self.first(name)["op"]].app

    def look(self, name: str) -> bool:
        return OPERATIONS[self.first(name)["op"]].look

    def related(self, name: str, other: Row) -> list[Row]:
        """The changes of this sort to the same thing. Several mails that are moved can also be labelled."""
        some = [c for group in self.by[name].values() for c in group]
        mails = other["args"].get("mails", [])
        if len(mails) > 1 and any(len(c["args"].get("mails", [])) > 1 for c in some):
            bare = lambda c: c["op"] != "mail_label" or not any(c["args"]["label"] in self.w.mails[m]["labels"] for m in mails)
            return [c | {"args": c["args"] | {"mails": mails}} for c in some if len(c["args"]["mails"]) > 1 and c["op"] != other["op"] and bare(c)]
        return [c for c in some if things(self.w, c) & things(self.w, other)]

    def pick(self, name: str, others: list[Row], linked: bool = False) -> Row | None:
        """A change of this sort that goes together with the others, rather one to a thing that is easily taken for another one."""
        near, simple, groups = [c for other in others for c in self.related(name, other)] if linked else [], [], [*self.by[name]]
        for _ in range(8):
            c = self.rng.choice(near or self.by[name][self.rng.choices(groups, [CHOICES.get(g, 1) for g in groups])[0]])
            if self.picker.agree(others, c) and merged(self.w, [*others, c]) is not None and (c := self.picker.routed(c)):
                simple.append(c)
                if "like" in c or len(simple) == ALIKE:
                    break
        return next((c for c in simple if "like" in c), simple[0] if simple else None)

    def joined(self, wanted: Pair, size: int, free: Callable[[Pair], bool], have: Counter[Pair]) -> list[Row] | None:
        """Changes of these two sorts and more in the same applications, first of all pairs that are still rare."""
        w, rng = self.w, self.rng
        if not {*wanted} <= self.by.keys():
            return None
        names = sorted(rng.sample(wanted, 2), key=self.look)
        first = self.pick(names[0], [])
        second = first and self.pick(names[1], [first], rng.random() < LINKED)
        if not second:
            return None
        changes, apps = [first, second], {self.app(n) for n in names}
        while len(changes) < size:
            there = [sort(w, c) for c in changes]
            fits = [n for n in self.by if self.app(n) in apps and not (self.look(n) and any(map(self.look, there))) and n not in TOLD.values() and all(free(pair(n, t)) for t in there)]
            fits.sort(key=lambda n: (-sum(have[pair(n, t)] < LEAST for t in there), (sum(have[pair(n, t)] for t in there) + rng.random()) / weight(n)))
            more = next((c for n in fits[:4] if (c := self.pick(n, changes, rng.random() < LINKED))), None)
            if more is None:
                return None
            changes.append(more)
        turn = {app: rng.random() for app in apps}
        return sorted(changes, key=lambda c: (OPERATIONS[c["op"]].look, turn[OPERATIONS[c["op"]].app]))

    def task(self, changes: list[Row], seed: int) -> Row | None:
        """The changes as a task with a first screen, or None if there was one like it."""
        w, rng, goal = self.w, self.rng, merged(self.w, changes)
        start, _ = self.picker.start(changes, rng.random() < NEAR)
        if (key := json.dumps(goal, sort_keys=True)) in self.picker.used or any(self.picker.there(c, start) for c in changes):
            return None
        self.picker.used.add(key)
        self.made += 1
        row = {"id": f"{w.name}-{seed}-{self.made:03d}", "contents": w.name, "lang": w.lang}
        apps = {start["app"], *(OPERATIONS[c["op"]].app for c in changes), *(c["read"]["app"] for c in changes if "read" in c)}
        row |= {"apps": sorted(apps), "start": start, "changes": changes, "goal": goal, "kinds": sorted(kinds(goal))}
        if len(changes) > 1:
            # Nobody comes back with "it" to a week or to a kind of product.
            linked = any(x not in w.kinds and not x.endswith(" week") for a, b in combinations(changes, 2) for x in things(w, a) & things(w, b))
            row["way"] = "refers" if linked and rng.random() < REFERS else rng.choice(["whole", "later"])
        return row


def possible(stocks: list[Stock]) -> dict[Pair, str]:
    """Every two sorts that some set of contents can join, and where that happens. At the end only one thing can be looked at."""
    out: dict[Pair, str] = {}
    names = sorted({n for s in stocks for n in s.by})
    for p in combinations_with_replacement(names, 2):
        for s in stocks[:40]:
            if {*p} <= s.by.keys() and not (s.look(p[0]) and s.look(p[1])) and (changes := s.joined(p, 2, lambda _: True, Counter())):
                out[p] = place(changes)
                break
    return out


def orders(count: int, langs: list[str]) -> Counter[Order]:
    """How many tasks of which place, with one or more changes, are made in each language."""
    return Counter({(where, many, lang): round(count * PLACES[where][many] / 100 / len(langs)) for many in (True, False) for where in PLACES for lang in langs})


def plan(stocks: list[Stock], left: Counter[Order], wanted: dict[Pair, str], free: Callable[[Pair], bool], have: Counter[Pair], seed: int) -> list[Row]:
    """The tasks that are left to make, always for the pair, or for the sort, that has come up least so far."""
    rng, rows, have, seen = random.Random(seed), [], have.copy(), Counter[str]()
    by = {s.w.name: s.w for s in stocks}
    # The weights count once every pair is in enough tasks.
    rare = lambda p: (min(have[p], LEAST) + max(0, have[p] - LEAST) / (weight(p[0]) + weight(p[1])), rng.random())
    seldom = lambda n: (seen[n] + rng.random()) / weight(n)
    todo = [o for o, n in left.items() for _ in range(n)]
    rng.shuffle(todo)
    for where, many, lang in sorted(todo, key=lambda o: not o[1]):
        some = sorted((s for s in stocks if s.w.lang == lang), key=lambda s: s.made + rng.random())[:12]
        row = None
        if many:
            sizes = SIZES[where == "across"]
            size = rng.choices([*sizes], [*sizes.values()])[0]
            for p in sorted((p for p, there in wanted.items() if there == where), key=rare)[:30]:
                if row := next((r for s in some if (changes := s.joined(p, size, free, have)) and place(changes) == where and (r := s.task(changes, seed))), None):
                    break
        else:
            names = {n for s in some for n in s.by if n not in TOLD.values() and s.app(n) == where}
            for name in sorted(names, key=seldom):
                if row := next((r for s in some if name in s.by for _ in range(3) if (c := s.pick(name, [])) and (r := s.task([c], seed))), None):
                    break
        if row:
            have.update(pairs(by[row["contents"]], row["changes"]))
            seen.update(sort(by[row["contents"]], c) for c in row["changes"])
            rows.append(row)
    return rows


def ask(rows: list[Row], worlds: dict[str, World], writer: Model, reader: Model, at_once: int, out: Path) -> list[Row]:
    """Writes down the tasks whose request was understood."""
    by: dict[str, list[Row]] = {}
    for row in rows:
        by.setdefault(row["contents"], []).append(row)

    def one(name: str) -> list[Row]:
        # The server keeps the contents that it has read once, but only if the first question about them is asked alone.
        with suppress(Unfinished):
            understood(worlds[name], "", reader)
        with ThreadPoolExecutor(8) as pool:
            return [*pool.map(lambda r: finish(worlds[name], r, writer, reader), by[name])]

    done: list[Row] = []
    with ThreadPoolExecutor(max(1, at_once // 8)) as pool, out.open("a", encoding="utf-8") as f, out.with_suffix(".dropped.jsonl").open("a", encoding="utf-8") as g:
        for some in pool.map(one, by):
            for row in some:
                (f if "request" in row else g).write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            done += [row for row in some if "request" in row]
            print(f"{len(done)} requests were understood", flush=True)
    return done


def read_pairs(path: Path | None) -> set[Pair]:
    return {pair(*p) for p in json.loads(path.read_text(encoding="utf-8"))} if path else set()


def make(folder: Path, out: Path, count: int, rounds: int, only: list[str], apart: set[Pair], exam: bool, used: list[Path], writer: Model, reader: Model, at_once: int, seed: int) -> None:
    worlds = {p.parent.name: World(p.parent) for p in sorted(folder.glob("*/world.json"))}
    taken, have, got = Counter[tuple[str, str]](), Counter[Pair](), Counter[Order]()
    stocks = [Stock(w, seed, taken) for w in worlds.values() if not only or w.name in only]
    by = {s.w.name: s for s in stocks}
    for row in (json.loads(line) for p in used for line in p.read_text(encoding="utf-8").splitlines()):
        if row["contents"] in worlds:
            have.update(pairs(worlds[row["contents"]], row["changes"]))
        if row["contents"] in by:
            by[row["contents"]].picker.used.add(json.dumps(row["goal"], sort_keys=True))
    random.Random(seed).shuffle(stocks)
    wanted = {p: here for p, here in possible(stocks).items() if (p in apart) == exam}
    langs = sorted({s.w.lang for s in stocks})
    target = Counter({(here, True, lang): n for (here, lang), n in Counter((here, lang) for here in wanted.values() for lang in langs).items()}) if exam else orders(count, langs)
    for number in range(rounds):
        # What is not understood is made up for in the next round.
        left = Counter({o: round((n - got[o]) * (1 if number == 0 else 1.5)) for o, n in target.items()})
        for row in ask(plan(stocks, +left, wanted, lambda p: exam or p not in apart, have, seed + number), worlds, writer, reader, at_once, out):
            have.update(pairs(worlds[row["contents"]], row["changes"]))
            got[order(row)] += 1
        rare = sum(have[p] < LEAST for p in wanted)
        print(f"round {number + 1}: {got.total()} tasks, {len(wanted)} pairs, {rare} of them in fewer than {LEAST} tasks", flush=True)
        if not +(target - got):
            break
