"""Makes tasks that ask for two to four changes in one request, so that changes of every two sorts come together about equally often.

    python -m task_maker pairs worlds out.jsonl --count 3500 --apart apart.json --writer writer.sock --reader reader.sock

Changes are of one sort if they take the same steps. A model that has practised two sorts one by one may still fail when they come together.
So some pairs of sorts are kept apart: `--apart` names a file with them, which no training task may join, and with `--exam` every task joins
at least one of them. `--single` makes tasks with one change of each of the named sorts instead.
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
    "mail_open": "mail opened", "mail_file": "file of a mail opened", "mail_folder": "mail folder opened", "event_new": "event added", "event_title": "title of an event", "event_notes": "notes of an event",
    "calendar_shown": "calendar hidden", "event_open": "event opened", "chat_open": "conversation opened", "saved_for_later": "list saved for later", "product_open": "product opened", "sheet_open": "sheet opened",
    "settings_page": "page of the settings opened", "photo_open": "photo opened", "photo_album": "photo into an album", "album_open": "album opened",
}
TOLD = {"event_new": "event from a message", "cell": "number from a message", "cart": "product from a message"}
SIZES = {2: 45, 3: 32, 4: 23}
LINKED, REFERS, NEAR = 0.7, 0.6, 0.4
Pair = tuple[str, str]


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
        case "calendar_to":
            return "another week shown" if a["view"] == "week" else "day or month shown"
        case "cart":
            return "number in the cart" if a["product"] in w.cart else "product into the cart"
        case "shop_look":
            return "products sorted or filtered" if a["sort"] or a["filter"] or a["brand"] else "products searched"
        case "cell":
            return "total of a column" if a["value"].startswith("=") else "cell"
        case "setting":
            return {"slider": "slider", "menu": "list of a setting", "switch": "switch"}.get(w.controls[a["name"]].how, "button of a setting")
    return SORTS[op]


def pair(a: str, b: str) -> Pair:
    return (a, b) if a <= b else (b, a)


def pairs(w: World, changes: Iterable[Row]) -> list[Pair]:
    return [pair(a, b) for a, b in combinations([sort(w, c) for c in changes], 2)]


def things(w: World, c: Row) -> set[str]:
    """What a change is about, so that another change can come back to it: that mail, that day, that album."""
    a = c["args"]
    out = {*a.get("mails", []), *(a[k] for k in ("mail", "event", "photo", "conversation", "folder", "album") if k in a)}
    if "read" in c:
        out.add(c["read"]["id" if c["read"]["app"] == "mail" else "conv"])
    if day := w.events[a["event"]]["date"] if "event" in a else a.get("date"):
        out |= {f"{day} day", f"{cal.monday(day)} week"} if c["op"] != "calendar_to" else {f"{day} {a['view']}"}
    match c["op"]:
        case "mail_move":
            out.add(a["to"])
        case "mail_label":
            out.add(f"label:{a['label']}")
        case "cell":
            out.add(f"{a['sheet']} row {a['cell'][1:]}")
        case "cart":
            out.add(w.products[a["product"]]["cat"])
        case "shop_look":
            out.add(a["kind"])
    return out


class Stock:
    """The changes of every sort that one set of contents has."""

    def __init__(self, w: World, seed: int):
        self.w, self.picker, self.made = w, Picker(w, seed), 0
        self.rng = self.picker.rng

    @cached_property
    def by(self) -> dict[str, dict[str, list[Row]]]:
        """{sort: {group: changes}}. A setting is a group, so that one with many values is not picked more often."""
        out: dict[str, dict[str, list[Row]]] = {}
        changes = [{"op": name, "args": args} for name in OPS for args in self.picker.choices[name]] + self.picker.told()
        for c in changes:
            if not kinds(OPERATIONS[c["op"]].goal(self.w, **c["args"])) & self.picker.held.keys():
                group = c["args"]["name"] if c["op"] == "setting" else json.dumps(c, sort_keys=True)
                out.setdefault(sort(self.w, c), {}).setdefault(group, []).append(c)
        return out

    def app(self, name: str) -> str:
        return OPERATIONS[next(iter(self.by[name].values()))[0]["op"]].app

    def look(self, name: str) -> bool:
        return OPERATIONS[next(iter(self.by[name].values()))[0]["op"]].look

    def related(self, name: str, other: Row) -> list[Row]:
        """The changes of this sort to the same thing. Several mails that are moved can also be labelled."""
        some = [c for group in self.by[name].values() for c in group]
        mails = other["args"].get("mails", [])
        if len(mails) > 1 and any(len(c["args"].get("mails", [])) > 1 for c in some):
            bare = lambda c: c["op"] != "mail_label" or not any(c["args"]["label"] in self.w.mails[m]["labels"] for m in mails)
            return [c | {"args": c["args"] | {"mails": mails}} for c in some if len(c["args"]["mails"]) > 1 and c["op"] != other["op"] and bare(c)]
        return [c for c in some if things(self.w, c) & things(self.w, other)]

    def pick(self, name: str, others: list[Row], linked: bool = False) -> Row | None:
        """A change of this sort that goes together with the others."""
        near = [c for other in others for c in self.related(name, other)] if linked else []
        for _ in range(8):
            c = self.rng.choice(near or self.by[name][self.rng.choice([*self.by[name]])])
            if self.picker.agree(others, c) and merged(self.w, [*others, c]) is not None:
                return self.picker.routed(c)
        return None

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
            fits.sort(key=lambda n: (sum(have[pair(n, t)] for t in there) / len(there) + 4 * rng.random()))
            more = next((c for n in fits[:4] if (c := self.pick(n, changes, rng.random() < LINKED))), None)
            if more is None:
                return None
            changes.append(more)
        order = {app: rng.random() for app in apps}
        return sorted(changes, key=lambda c: (OPERATIONS[c["op"]].look, order[OPERATIONS[c["op"]].app]))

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
            linked = any(things(w, a) & things(w, b) for a, b in combinations(changes, 2))
            row["way"] = "refers" if linked and rng.random() < REFERS else rng.choice(["whole", "later"])
        return row


def inside(stock: Stock, p: Pair) -> bool:
    """Whether both changes are made in one application."""
    return stock.app(p[0]) == stock.app(p[1]) and not {*p} & {*TOLD.values()}


def possible(stocks: list[Stock]) -> dict[Pair, bool]:
    """Every two sorts that some set of contents can join, and whether that stays in one application. At the end only one thing can be looked at."""
    out: dict[Pair, bool] = {}
    names = sorted({n for s in stocks for n in s.by})
    for p in combinations_with_replacement(names, 2):
        for s in stocks:
            if {*p} <= s.by.keys() and not (s.look(p[0]) and s.look(p[1])) and s.joined(p, 2, lambda _: True, Counter()):
                out[p] = inside(s, p)
                break
    return out


def plan(stocks: list[Stock], count: int, wanted: dict[Pair, bool], free: Callable[[Pair], bool], have: Counter[Pair], seed: int) -> list[Row]:
    """So many tasks, half of them within one application, half of them in each language, always for the pair that is rarest so far."""
    rng, rows, have = random.Random(seed), [], have.copy()
    turns = [(lang, here) for lang in sorted({s.w.lang for s in stocks}) for here in sorted({*wanted.values()})]
    for n in range(count):
        lang, here = turns[n % len(turns)]
        some = sorted((s for s in stocks if s.w.lang == lang), key=lambda s: (s.made, rng.random()))
        size = rng.choices([*SIZES], [*SIZES.values()])[0]
        for p in sorted((p for p, inner in wanted.items() if inner == here), key=lambda p: (have[p], rng.random()))[:30]:
            row = next((r for s in some[:12] if (changes := s.joined(p, size, free, have)) and (r := s.task(changes, seed))), None)
            if row:
                have.update(pairs(next(s.w for s in some if s.w.name == row["contents"]), row["changes"]))
                rows.append(row)
                break
    return rows


def singles(stocks: list[Stock], names: list[str], each: int, seed: int) -> list[Row]:
    """So many tasks with one change of each sort, half of them in each language."""
    rng, rows, langs = random.Random(seed), [], sorted({s.w.lang for s in stocks})
    for name in names:
        for n in range(each):
            some = sorted((s for s in stocks if s.w.lang == langs[n % len(langs)] and name in s.by), key=lambda s: (s.made, rng.random()))
            if row := next((r for s in some for _ in range(4) if (r := s.task([s.pick(name, [])], seed))), None):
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


def make(folder: Path, out: Path, count: int, rounds: int, only: list[str], apart: set[Pair], exam: bool, single: list[str], used: list[Path], writer: Model, reader: Model, at_once: int, seed: int) -> None:
    worlds = {p.parent.name: World(p.parent) for p in sorted(folder.glob("*/world.json")) if not only or p.parent.name in only}
    stocks = [Stock(w, seed) for w in worlds.values()]
    by = {s.w.name: s for s in stocks}
    for row in (json.loads(line) for p in used for line in p.read_text(encoding="utf-8").splitlines()):
        if row["contents"] in by:
            by[row["contents"]].picker.used.add(json.dumps(row["goal"], sort_keys=True))
    if single:
        ask(singles(stocks, single, count, seed), worlds, writer, reader, at_once, out)
        return
    wanted = {p: here for p, here in possible(stocks).items() if (p in apart) == exam}
    free = lambda p: exam or p not in apart
    have, done = Counter[Pair](), 0
    for number in range(rounds):
        # What is not understood is made up for in the next round.
        rows = plan(stocks, round((count - done) * (1 if number == 0 else 1.5)), wanted, free, have, seed + number)
        for row in ask(rows, worlds, writer, reader, at_once, out):
            have.update(pairs(worlds[row["contents"]], row["changes"]))
            done += 1
        rare = sum(have[p] < 8 for p in wanted)
        print(f"round {number + 1}: {done} tasks, {len(wanted)} pairs, {rare} of them in fewer than eight tasks", flush=True)
        if done >= count:
            break
