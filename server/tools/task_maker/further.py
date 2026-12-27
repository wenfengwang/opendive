"""Puts what somebody asks for where the computer finds it only at the second, third or fourth place in which it looks.

    python -m task_maker further worlds further.jsonl --tasks tasks.jsonl --count 600 --nowhere 100 --writer writer.sock --reader reader.sock

The requests are finished ones with one change each, so they are written, spoken and checked already. A program makes a copy of the contents for each of
them, in which the thing is somewhere else: a mail is among the spam, an event comes some weeks later, a table is the last of four, and the title of a
product lacks the word that people search for first. The settings are the same everywhere. There, a model that only hears the request names the pages on
which it would look, and the task is taken if the right one is not the first.

`looks` has the places in the order in which the computer goes through them, with the thing in the last one. The first of them is `wrong`: going there
stays in the session, but nobody should learn it. For some requests that take four places there is a second task in which the thing is nowhere. The
computer looks in the same places, and says so after the last one.
"""

import json
import random
import re
import tomllib
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from itertools import permutations
from pathlib import Path
from typing import Any

from closed_loop.tasks_world import calendar as cal
from closed_loop.tasks_world.core import mentions

from . import absent, asks
from .absent import CANNOT, FOLDERS, SEARCHED, WITHOUT, Thing, altered, first_said, page_texts, part, sentence, shared_words, tried
from .contents import HERE
from .details import seen
from .kinds import kinds
from .make import PAGES, Picker
from .model import Model, listed, record
from .operations import OPERATIONS
from .tasks import Row, merged
from .world import World

SAY = tomllib.loads((HERE / "further.toml").read_text(encoding="utf-8"))
Edit = Callable[[dict[str, Any]], None]
Look = tuple[str, ...]
# How often the thing is a mail, a number and so on, if there are enough of each, and at which place it is found.
SHARES = {"mail": 5, "cell": 3, "event": 2, "product": 2, "setting": 2}
FOUND_AT = 2, 3, 4
SORT = {"mail_move": "mail", "mail_label": "mail", "mail_open": "mail", "mail_file": "mail", "cell": "cell", "event_open": "event", "event_title": "event", "event_notes": "event", "cart": "product", "product_open": "product", "setting": "setting"}
# People look into the inbox first and into the archive next, or they search, which goes through both. What is thrown away comes last.
ORDER = {"inbox": 0, "archive": 1, "search": 2, "spam": 3, "trash": 3}
# These say where a thing is, or are no longer true once it is somewhere else.
PLACED = {"en": r"\b(archived|deleted|newest|latest|last|recent|unread|starred|first|top)\b", "zh": "最新|最近|刚|最后|第一|未读|星标|删掉的|归档的"}
WEEKS = {"en": r"\b(this|next|last|coming) (week|month)\b|\bin \w+ (weeks|days)\b", "zh": "[这本上下]个?(周|星期|礼拜|月)|月[初底]"}
TABS = 4
# The calendar ends three weeks after this one.
WEEKS_SHOWN = 4


@dataclass(frozen=True)
class Way:
    """`edit` puts the thing into its new place, `looks` are the places up to this one, and `target` the elements in which it shows there. `thing` is what is taken out if it is to be nowhere,
    unless the places leave out one where it could be."""

    edit: Edit | None
    looks: tuple[Look, ...]
    target: tuple[str, ...]
    thing: Thing | None = None


def mail(w: World, row: Row, at: int, rng: random.Random) -> Way | None:
    """A mail by somebody who has written no other one, in another folder."""
    a, said, change = row["changes"][0]["args"], row["request"], row["changes"][0]
    i, to = a["mails"][0] if "mails" in a else a["mail"], a.get("to")
    who = w.mails[i]["from"]["name"]
    words = first_said(said, who, *([who.split()[0]] if w.lang == "en" else []))
    others = "|".join(x for folder, x in FOLDERS[w.lang].items() if folder != to)
    if (
        len(a.get("mails", [i])) > 1 or not words or i in absent.told(w) or w.mails[i]["folder"] in ("sent", "drafts") or sum(m["from"]["name"] == who for m in part(w.folder, "mail")["messages"]) > 1
        or re.search(PLACED[w.lang], said, re.I) or re.search(rf"\b(in|from|out of|inside) (\w+ )?({others})\b" if w.lang == "en" else f"({others})(夹|文件夹)?(里|中|内|的)|从({others})", said, re.I)
    ):
        return None
    ways = []
    # Nobody looks for a mail in the folder into which it is to go.
    for some in permutations([x for x in ORDER if x != to], at):
        shown = [{*SEARCHED} - {to} if x == "search" else {x} for x in some]
        new, before = shown[-1] - {"inbox"}, set.union(*shown[:-1])
        in_order = [*map(ORDER.get, some)] == sorted(map(ORDER.get, some)) and (some[0] in ("inbox", "search") or to == "inbox")
        if in_order and new and not new & before and (new == {"archive"} or {"archive", to} & before):
            ways.append((some, *new))
    if not ways:
        return None
    some, folder = rng.choice(ways)

    def edit(parts: dict[str, Any]) -> None:
        next(m for m in parts["mail"]["messages"] if m["id"] == i)["folder"] = folder
        parts["facts"][f"mail.{i}.folder"] = folder

    looks = tuple(("mail.search", words) if x == "search" else ("mail.folder", x) for x in some)
    thing = Thing("sender", ("mail", i), change, (), who, w.say(f"a mail from {who}", f"{who}发来的邮件")) if {"search", "spam", "trash"} - {to} <= {*some} else None
    return Way(edit, looks, (f"mail.row_{i}",), thing)


def cell(w: World, row: Row, at: int, rng: random.Random, tables: Sequence[tuple[str, dict[str, str]]]) -> Way | None:
    """A number in a table that comes after all others. If there have to be more of them, they are copied from other contents."""
    a, change = row["changes"][0]["args"], row["changes"][0]
    label = w.sheets[a["sheet"]].get(f"A{a['cell'][1:]}", "")
    known = absent.words_of(label, w.lang)
    if a["value"].startswith("=") or mentions(row["request"], a["sheet"]) or not known or not asks.named(row["request"], known, w.lang):
        return None
    apart = lambda name, cells: name not in w.sheets and not mentions(row["request"], name) and not any(absent.alike(w, label, x) for x in cells.values() if x and not re.fullmatch(r"[-=\d.].*", x))
    others = [(name, cells) for name, cells in w.sheets.items() if name != a["sheet"]]
    if len(others) > at - 1 or not all(apart("", cells) for _, cells in others):
        return None
    for name, cells in rng.sample(tables, len(tables)):
        if len(others) < at - 1 and apart(name, cells) and name not in (x for x, _ in others):
            others.append((name, cells))
    if len(others) < at - 1:
        return None
    order = [*others, (a["sheet"], w.sheets[a["sheet"]])]

    def edit(parts: dict[str, Any]) -> None:
        parts["sheet"]["sheets"] = [{"name": name, "cells": cells} for name, cells in order]
        parts["facts"] |= {"sheet.tabs": [name for name, _ in order]} | {f"sheet.{name}.{ref}": v for name, cells in order for ref, v in World.values(None, cells).items()}

    row_of = Thing("row", ("row", str(len(others)), a["cell"][1:]), change, (), label, w.say(f'a row "{label}"', f"“{label}”这一行"))
    return Way(edit, tuple(("sheet.tab", name) for name, _ in order), (f"sheet.c_{a['cell']}",), row_of if at == TABS else None)


def event(w: World, row: Row, at: int, rng: random.Random) -> Way | None:
    """An event some weeks later. The computer goes from week to week, and may search in the end."""
    i, said, change = row["changes"][0]["args"]["event"], row["request"], row["changes"][0]
    e = w.events[i]
    if e["allDay"] or e["repeat"] or not seen(e["start"], e["end"]) or sum(x["title"] == e["title"] for x in w.events.values()) > 1 or any(re.search(p[w.lang], f"{said} {e['title']}", re.I) for p in (asks.SAYS_DAY, WEEKS, PLACED)):
        return None
    words = [x for x in shared_words(w, i, []) if mentions(said, x)]
    by_words = bool(words) and rng.random() < 0.6
    monday = w.today - timedelta(days=w.today.weekday())
    week = monday + timedelta(weeks=at - 1 + (rng.randint(0, WEEKS_SHOWN - at) if by_words else 0))
    clash = lambda day: any(x["date"] == day and x["start"] < e["end"] and e["start"] < x["end"] for k, x in w.events.items() if k != i and not x["allDay"])
    if not (days := [day for n in range(5) if not clash(day := (week + timedelta(days=n)).isoformat())]):
        return None
    day = rng.choice(days)

    def edit(parts: dict[str, Any]) -> None:
        next(x for x in parts["calendar"]["events"] if x["id"] == i)["date"] = day
        parts["facts"][f"calendar.{i}.when"] = f"{day} {e['start']}-{e['end']}"

    weeks = [("calendar.week", (monday + timedelta(weeks=n)).isoformat()) for n in range(at)]
    alone = by_words and absent.words_of(e["title"], w.lang) and not any(absent.alike(w, e["title"], x["title"]) for k, x in w.events.items() if k != i)
    thing = Thing("own event", ("event", i), change, (), e["title"], w.say(f'an event "{e["title"]}"', f"叫“{e['title']}”的日程")) if alone else None
    return Way(edit, (*weeks[:-1], ("calendar.search", words[0]) if by_words else weeks[-1]), (f"calendar.res_{i}", f"calendar.ev_{i}"), thing)


def product(w: World, row: Row, at: int, rng: random.Random) -> Way | None:
    """A product that the shop does not show for the word for its kind, because its title lacks it. The name of the brand finds it."""
    i, said = row["changes"][0]["args"]["product"], row["request"]
    p, kind = w.products[i], w.kind(i)
    brand = p["brand"].lower()
    title = " ".join(re.sub(rf"\b{re.escape(kind)}s?\b" if w.lang == "en" else re.escape(kind), " ", p["title"], flags=re.I).split())
    if i in absent.shown(w) or not mentions(said, brand) or not mentions(said, kind) or asks.size(title, w.lang) < (4 if w.lang == "en" else 7) or brand not in title.lower() or not any(x["cat"] == p["cat"] for k, x in w.products.items() if k != i):
        return None
    words = [kind, w.say(f"{brand} {kind}", brand + kind)]
    known = title.lower()
    if at > len(words) + 1 or any(x in known or all(y in known for y in x.split()) for x in words):
        return None

    def edit(parts: dict[str, Any]) -> None:
        next(x for x in parts["shop"]["products"] if x["id"] == i).update(title=title, keywords=known)

    return Way(edit, tuple(("shop.search", x) for x in (*rng.sample(words, at - 1), brand)), (f"shop.title_{i}",))


def setting(w: World, row: Row, at: int, rng: random.Random, pages: Sequence[str]) -> Way | None:
    """A control on a page on which people would not look first."""
    c = w.controls[row["changes"][0]["args"]["name"]]
    if c.page not in pages[1:]:
        return None
    looks = tuple(("settings.page", x) for x in (*pages[: pages.index(c.page)], c.page)) + (("settings.page", c.page, c.sub),) * bool(c.sub)
    return Way(None, looks, tuple(dict.fromkeys(f"settings.{c.rect.format(value)}" for value in c.values))) if len(looks) == at else None


def pages_for(w: World, request: str, writer: Model, rng: random.Random) -> list[str]:
    """The pages on which somebody would look who only hears the request, the most likely one first."""
    say, names = SAY[w.lang], {page_texts(w.lang)[x]: x for x in PAGES}
    shape = record(pages=listed({"enum": [*names]}, 4))
    got = writer.ask(say["write_pages"], say["pages"].format(pages="\n".join(f"- {x}" for x in rng.sample([*names], len(names))), request=request), shape, temperature=0.8, seed=rng.randrange(2**31), tokens=100)
    return [names[x] for x in dict.fromkeys(got["pages"])]


def simple(row: Row) -> bool:
    return len(row["changes"]) == 1 and "asks" not in row and not row.get("lines") and row["changes"][0]["op"] in SORT


def first_screen(w: World, way: Way, change: Row, picker: Picker) -> Row:
    """A first screen without the thing. If the application is open already, it is where people start to look."""
    start = picker.start([change | {"route": ""}], False)[0]
    name, first = way.looks[0]
    if start["app"] == "sheet" and name == "sheet.tab":
        start["sheettab"] = 0
    if start["app"] == "settings" and name == "settings.page":
        start["setpage"] = first
    return start


def places(way: Way) -> Row:
    return {"places": [[*x] for x in way.looks], "target": [*way.target], "wrong": 1}


def moved(folder: Path, row: Row, way: Way, name: str, seed: int) -> Row:
    """The task with the thing at the last of the places."""
    w, change, rng = World(folder), row["changes"][0], random.Random(name)
    if way.edit:
        w = World(altered(folder, f"and-{name}", lambda parts: (way.edit(parts), parts["world"].update(also=name))[-1]))
    changes = [{"op": change["op"], "args": change["args"], "route": rng.choice(OPERATIONS[change["op"]].routes(w, **change["args"]))}]
    start, goal = first_screen(w, way, change, Picker(w, f"{seed} {name}")), merged(w, changes)
    return {"id": name, "contents": w.name, "lang": w.lang, "apps": sorted({start["app"], OPERATIONS[change["op"]].app}), "kinds": sorted(kinds(goal)), "start": start, "changes": changes, "goal": goal, "request": row["request"],
            "sort": SORT[change["op"]], "looks": places(way)}


def nowhere(folder: Path, found: Row, way: Way, writer: Model, reader: Model) -> Row:
    """The same request in contents in which the thing is nowhere, and what the computer says then. Only the reasons if no sentence was good."""
    name, tries, thing = found["id"], [], way.thing

    def change(parts: dict[str, Any]) -> None:
        way.edit(parts)
        WITHOUT[thing.gone[0]](parts, *thing.gone[1:])
        parts["world"] |= {"lacks": [*thing.gone]}

    left = asks.contents(altered(folder, f"no-{name}", change))
    row = {"id": f"{name}-nowhere", "contents": left.name, "lang": left.lang, "sort": thing.sort, "start": found["start"], "twin": name}
    said = tried(partial(sentence, left, thing, found["request"], [[*x] for x in way.looks], writer, reader, random.Random(name)), tries)
    if said is None:
        return row | {"tries": tries, "change": thing.change}
    return row | {"apps": found["apps"], "kinds": found["kinds"], "changes": [], "goal": {}, "request": found["request"], "lines": [], "looks": places(way) | {"target": []}, "tries": tries,
                  "asks": {"what": CANNOT, "names": "", "apart": [], "places": [], "others": [], "broken off": False, "question": said}}


def candidates(folder: Path, rows: list[Row], tables: dict[str, list[tuple[str, str, dict[str, str]]]], writer: Model, seed: int) -> Iterator[tuple[int, Path, Row, Way]]:
    """All ways to put what these requests are about further away."""
    w = World(folder)
    others = [(name, cells) for home, name, cells in tables[w.lang] if home != w.name]
    for row in rows:
        rng, sort = random.Random(f"further {seed} {row['id']}"), SORT[row["changes"][0]["op"]]
        more: tuple[Any, ...] = (others,) if sort == "cell" else (pages_for(w, row["request"], writer, rng),) if sort == "setting" else ()
        for at in FOUND_AT:
            if way := globals()[sort](w, row, at, rng, *more):
                yield at, folder, row, way


def pick(pool: list[tuple[int, Path, Row, Way]], count: int, rng: random.Random, shares: dict[str, float]) -> list[tuple[int, Path, Row, Way]]:
    """So many of them, as many at each place, of every sort its share, and as many in each language. A request comes only once."""
    out, used, taken = [], Counter[Any](), set()
    left = rng.sample(pool, len(pool))
    while len(out) < count and (left := [x for x in left if x[2]["request"] not in taken]):
        # What is furthest behind comes next: the place, then the sort, then the language, then the contents.
        def turn(x: tuple[int, Path, Row, Way]) -> tuple[float, ...]:
            sort = SORT[x[2]["changes"][0]["op"]]
            return used[x[0]], used[x[0], sort] / shares[sort], used[x[0], x[2]["lang"]], used[x[1]]

        best = min(left, key=turn)
        at, folder, row, _ = best
        out.append(best)
        taken.add(row["request"])
        used.update([at, (at, SORT[row["changes"][0]["op"]]), (at, row["lang"]), folder])
    return out


def make(worlds: Path, tasks: list[Path], out: Path, count: int, none: int, writer: Model, reader: Model, at_once: int, seed: int, shares: dict[str, float]) -> None:
    exam, rng = asks.left_out(worlds), random.Random(f"further {seed}")
    folders = {p.parent.name: p.parent for p in sorted(worlds.glob("*/world.json")) if p.parent.name not in exam}
    rows: dict[str, list[Row]] = {}
    for path in tasks:
        for line in path.open(encoding="utf-8"):
            if simple(row := json.loads(line)) and row["contents"] in folders:
                rows.setdefault(row["contents"], []).append(row)
    tables: dict[str, list[tuple[str, str, dict[str, str]]]] = {"en": [], "zh": []}
    for folder in folders.values():
        w = World(folder)
        tables[w.lang] += [(w.name, name, cells) for name, cells in w.sheets.items()]
    with ThreadPoolExecutor(at_once) as pool:
        ways = [x for some in pool.map(lambda name: [*candidates(folders[name], rows[name], tables, writer, seed)], rows) for x in some]
        print("can be moved", dict(sorted(Counter((SORT[row["changes"][0]["op"]], at) for at, _, row, _ in ways).items())))
        picked = pick(ways, count, rng, SHARES | shares)
        found = [moved(folder, row, way, f"further-{folder.name}-{seed}-{n:04d}", seed) for n, (_, folder, row, way) in enumerate(picked)]
        last, most = [], Counter(r["sort"] for r, (at, *_) in zip(found, picked) if at == max(FOUND_AT))
        for r, (_, folder, _, way) in zip(found, picked):
            # Of every sort, the thing is found at the last place at least twice as often as it is nowhere.
            if way.thing and len(r["looks"]["places"]) == max(FOUND_AT) and 2 * sum(x["sort"] == r["sort"] for _, x, _ in last) + 2 <= most[r["sort"]] and len(last) < none:
                last.append((folder, r, way))
        missing = [*pool.map(lambda x: nowhere(*x, writer, reader), last)]
    with out.open("w", encoding="utf-8") as f, out.with_suffix(".dropped.jsonl").open("w", encoding="utf-8") as g:
        for row in [*found, *missing]:
            (f if "request" in row else g).write(json.dumps(row | {"use": "training", "sources": asks.sources(row)}, ensure_ascii=False) + "\n")
    print("found at", dict(sorted(Counter(len(r["looks"]["places"]) for r in found).items())), dict(Counter(r["sort"] for r in found)), dict(Counter(r["lang"] for r in found)))
    print("nowhere", sum("request" in r for r in missing), "dropped", sum("request" not in r for r in missing), dict(Counter(r["sort"] for r in missing if "request" in r)))
