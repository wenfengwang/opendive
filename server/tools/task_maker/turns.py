"""Adds what the user says while a request is still being carried out: a correction, one part less, one more, something else, or nothing of it.

    python -m task_maker turns tasks.jsonl worlds turns.jsonl --played played.jsonl --writer writer.sock --reader reader.sock

A program picks the moment and what is wanted from then on. One model says it. The other one sees the contents and both lines, and has to name
exactly what is wanted at the end and what becomes of the things that are done already.
"""

import json
import random
import re
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from copy import copy
from datetime import date, timedelta
from itertools import product
from pathlib import Path
from typing import Any

from closed_loop.tasks_world import calendar as cal
from closed_loop.tasks_world.core import mentions, tok
from task_pool.check import fits
from task_pool.facts import Facts

from . import spoken
from .contents import Bad
from .kinds import kinds
from .make import SAY, TRIES, Picker, alike, by_the_words, exact, faithful, note, plain, understood
from .model import Model, Unfinished, listed, record, text
from .operations import OPERATIONS, Goal
from .tasks import Row, merged, world
from .world import World

KINDS = {"correct": 33, "drop": 15, "switch": 18, "add": 18, "cancel": 16}
# What has happened cannot be taken back, or only in a way that our own practice and test tasks are about.
FINAL = ("event_new", "photo_album", "chat_answer")
# So many more actions may have an effect before the words are understood.
MARGIN = 2
AT_ONCE = 0.15
LONGEST = 34
STOP, EARLY = 0.5, 0.7
# Words for something that is there already, which a new event is not.
MOVES = {"en": r"\b(move|reschedule|rename|change|push)\b", "zh": "[改移挪推]到"}
LAST = {"en": r"\blast\b", "zh": "最后"}


def stages(run: Row) -> list[set[int]]:
    """The changes that hold after so many actions that did something, from the start on."""
    out: list[set[int]] = [set()]
    for a in run["actions"]:
        out += [{*out[-1]} for _ in range(a["acts"] + 1 - len(out))]
        out[a["acts"]] = {*a["done"]}
    return out


def slips(w: World, c: Row, rng: random.Random) -> list[Row]:
    """The same change with one detail different, as if the user had misspoken."""
    op, a = OPERATIONS[c["op"]], c["args"]
    if "read" in c or c["op"] in ("event_title", "event_notes", "chat_answer"):
        return []
    if c["op"] == "event_new":
        day = date.fromisoformat(a["date"])
        out = [a | {"date": (day + timedelta(days=n)).isoformat()} for n in (-2, -1, 1, 2, 3, 7) if day + timedelta(days=n) > w.today]
        for later in (-120, -60, -30, 30, 60, 90, 120) if a["start"] else ():
            start, end = (cal.minutes(a[k]) + later for k in ("start", "end"))
            if 7 * 60 <= start and end <= 22 * 60 and (day > w.today or start > 60 * w.now.hour + 90):
                out.append(a | {k: f"{m // 60:02d}:{m % 60:02d}" for k, m in (("start", start), ("end", end))})
        return out
    if c["op"] == "cell":
        cells = w.sheets[a["sheet"]]
        if a["value"].startswith("="):
            return [x for x in op.choices(w) if x["sheet"] == a["sheet"] and x["value"].startswith("=") and x["cell"] != a["cell"]]
        same = lambda ref: ref[0] == a["cell"][0] and ref[1:] != "1" and ref != a["cell"] and cells[ref] != a["value"] and cells[ref].isdigit() == a["value"].isdigit() and not cells[ref].startswith("=")
        others = [r for r in cells if same(r)]
        out = [a | {"cell": ref} for ref in rng.sample(others, min(2, len(others)))]
        if a["value"].isdigit():
            i = rng.randrange(len(a["value"]))
            digits = [d for d in "123456789" if d != a["value"][i]]
            out += [a | {"value": a["value"][:i] + d + a["value"][i + 1 :]} for d in rng.sample(digits, 4)]
        else:
            out += [a | {"value": v} for v in sorted({cells[r] for r in others})]
        return [x for x in out if cells.get(x["cell"]) != x["value"]]
    if c["op"] == "cart":
        p = w.products[a["product"]]
        out = [a | {"count": n} for n in range(1, 5) if n not in (a["count"], w.cart.get(a["product"]))]
        if a["product"] not in w.cart:
            out += [a | {"color": x["name"]} for x in p["colors"] if x["name"] != a["color"]] + [a | {"size": x} for x in p["sizes"] if x != a["size"]]
        return out
    if c["op"] == "photo_album":
        return [a | {"album": x} for x in w.albums if x != a["album"] and x not in w.photos[a["photo"]]["albums"]] + [{"photo": p, "album": x} for p, x in w.loose.items() if x == a["album"] and p != a["photo"]]
    if c["op"] in ("mail_move", "mail_label") and len(a["mails"]) > 1:
        singles = [x["mails"][0] for x in op.choices(w) if len(x["mails"]) == 1 and all(x[k] == a[k] for k in a if k != "mails") and x["mails"][0] not in a["mails"]]
        return [a | {"mails": sorted([*rng.sample(a["mails"], len(a["mails"]) - 1), m])} for m in singles]
    return [x for x in op.choices(w) if sum(x[k] != a[k] for k in a) == 1]


def is_switch(w: World, c: Row) -> bool:
    return c["op"] == "setting" and w.controls[c["args"]["name"]].how == "switch"


def ours(w: World, kind: str, old: list[Row], new: list[Row]) -> bool:
    """Whether our own tests have this: what is under way, how the user breaks in, and what is wanted then. Those are kept out of training."""
    gone, come = [c for c in old if c not in new], [c for c in new if c not in old]
    in_a_row = max(sum(c["op"] == "cart" for c in old), sum(is_switch(w, c) for c in old))
    if in_a_row > 1 and kind in ("switch", "drop", "cancel"):
        return True
    for a, b in product(gone, come):
        goods = [c["args"]["product"] for c in (a, b) if c["op"] in ("cart", "saved_for_later")]
        if is_switch(w, a) and is_switch(w, b) or len({*goods}) == 2 or a["op"] == b["op"] == "shop_look" and a["args"]["sort"] != b["args"]["sort"]:
            return True
    return False


def lasting(row: Row, done: Iterable[int]) -> list[int]:
    """Those of the finished changes that leave a trace. Having looked at something need not be undone."""
    return [i for i in done if not OPERATIONS[row["changes"][i]["op"]].look]


def different(goal: Goal, start: Facts) -> Goal:
    """The goal without what has been that way from the start."""
    return {"set": {k: v for k, v in goal.get("set", {}).items() if not fits(v, start.get(k), start.get(k))}, "add": goal.get("add", {})}


class Turner:
    def __init__(self, w: World, seed: int):
        self.w, self.rng, self.picker = w, random.Random(f"{w.name} {seed} turns"), Picker(w, seed)

    def fresh(self, row: Row, size: int, look: bool) -> list[Row] | None:
        """New changes in the applications that the task has, in half of the cases in the one that is in use."""
        apps, out = tuple(row["start"]["apps"].split(",")), []
        for n in range(size):
            here = OPERATIONS[row["changes"][-1]["op"]].app
            change = self.picker.change((here,) if self.rng.random() < 0.5 else apps, look and n == size - 1)
            if change is None or not self.picker.agree(out, change):
                return None
            out.append(change)
        return out

    def line(self, row: Row, run: Row, kind: str) -> Row | None:
        """What is wanted after the line, and when the line comes. None if this try did not lead to anything."""
        w, rng, old, held = self.w, self.rng, row["changes"], stages(run)
        out: Row = {"kind": kind}
        looks = [i for i, c in enumerate(old) if OPERATIONS[c["op"]].look]
        i = rng.randrange(len(old))
        if kind == "correct":
            choices = slips(w, old[i], rng)
            if not choices:
                return None
            args = rng.choice(choices)
            right = {"op": old[i]["op"], "args": args, "route": rng.choice(OPERATIONS[old[i]["op"]].routes(w, **args))}
            if not all(self.picker.agree([c], right) for j, c in enumerate(old) if j != i):
                return None
            new, touched = [*old[:i], right, *old[i + 1 :]], [i]
        elif kind == "drop":
            new, touched = [*old[:i], *old[i + 1 :]], [i]
            if not new:
                return None
        elif kind == "add":
            more = None if looks else self.fresh(row, 1, rng.random() < 0.3)
            new, touched = [*old, *(more or [])], []
            if more is None or not all(self.picker.agree([c], more[0]) for c in old):
                return None
        else:
            new, touched = (self.fresh(row, 1 if rng.random() < 0.8 else 2, True) if kind == "switch" else []), [*range(len(old))]
            if new is None or new and not all(self.picker.agree([c], n) for c in old for n in new):
                return None
        goal = merged(w, new)
        if goal is None or goal == row["goal"] or (kinds(goal) & self.picker.held.keys()) or ours(w, kind, old, new):
            return None
        # One mail more is no correction, because all of the old wish still holds.
        if kind == "correct" and row["goal"].get("set", {}).items() <= goal.get("set", {}).items() and row["goal"].get("add") == goal.get("add"):
            return None
        # What was only looked at leaves no trace, so nobody could tell whether the line was heard.
        if kind in ("drop", "cancel") and {*touched} <= {*looks}:
            return None
        # Right after the last change the user may still take something back. Anything else said then would be a new request.
        end = next((k for k, done in enumerate(held) if len(done) == len(old)), len(held) - 1)
        moments = range(end + (kind in ("correct", "switch", "cancel")))
        safe = [k for k in moments if all(i not in done for i in touched if old[i]["op"] in FINAL for done in held[k : k + MARGIN + 1])]
        stays = [k for k in moments if lasting(row, held[k]) and k < end] if kind == "switch" else []
        after = [k for k in safe if held[k] & {*touched}]
        if kind == "switch" and stays and rng.random() < 0.5:
            out["stays"], safe = True, stays
        elif after and rng.random() < (0.8 if kind == "drop" else 0.5):
            safe = after
        if not safe:
            return None
        k = 0 if safe[0] == 0 and rng.random() < AT_ONCE else rng.choice([k for k in safe if k] or safe)
        return out | {"when": {"acts": k}, "changes": new, "goal": goal, "done": sorted(held[k])}


def far(w: World, row: Row, line: Row) -> str:
    """How far the computer has got when the user speaks again."""
    done = [note(w, row["changes"][i], True) for i in line["done"]]
    return SAY[w.lang]["far_all" if len(done) == len(row["changes"]) else "far_some" if done else "far_nothing"].format(notes=w.say("; ", "；").join(done))


def parts(row: Row, line: Row) -> tuple[list[Row], list[Row]]:
    """What the line takes away and what it brings."""
    return [c for c in row["changes"] if c not in line["changes"]], [c for c in line["changes"] if c not in row["changes"]]


def first_words(row: Row, line: Row, words: Row | None) -> str:
    """How a line begins that takes something back. Half of them have the word stop in it, some another word that makes somebody stop, and the others are free."""
    rng = random.Random(f"{row['id']} {line['kind']} begins")
    how = rng.random()
    some = [] if not words or line["kind"] == "add" else words[row["lang"]]["stop"] if how < STOP else words[row["lang"]]["off"] if how < EARLY else []
    return rng.choice(some) if some else ""


def written(w: World, row: Row, line: Row, writer: Model, seed: int, tries: list[str], first: str = "") -> str:
    rng, kind = random.Random(f"{row['id']} {line['kind']} {seed}"), line["kind"]
    gone, come = parts(row, line)
    known_numbers = [row["request"], far(w, row, line), *(note(w, c, True) for c in [*gone, *come]), str(len(row["changes"])), *(spoken.time(c["args"][k][:3] + "00", w.lang) for c in [*gone, *come] for k in ("start", "end") if c["args"].get(k))]
    say, w = SAY[w.lang], copy(w)
    w.brief, w.called = rng, {}
    notes = lambda changes: w.say("; ", "；").join(note(w, c) for c in changes)
    known = [x for c in gone for x in exact(w, c)] if kind == "correct" else []
    words = [x for c in come for x in exact(w, c) if x not in known]
    undone = [i for i in lasting(row, line["done"]) if row["changes"][i] in gone]
    how = "_stays" if line.get("stays") else "_back" if undone and kind != "correct" else ""
    what = say["after"][kind + how].format(old=notes(gone), new=notes(come), me=w.people["me"]["name"])
    styles = [s for s in say["styles_after"] + (say["styles_wrong"] if kind != "add" else []) if not first or not s.startswith(("starting", "先"))]
    prompt = say["line"].format(
        me=w.people["me"]["name"], job=w.about["life"]["job"], today=spoken.date(w.today.isoformat(), w.lang), request=row["request"], far=far(w, row, line), what=what, style=rng.choice(styles),
        rules="".join(["\n" + say["first"].format(words=first) if first else "", "\n" + say["exact"].format(words=" / ".join(words)) if words else "", "\n" + say["again"].format(why="; ".join(tries)) if tries else ""]))
    said = plain(w, writer.ask(say["write"], prompt, record(request=text(300, 1)), temperature=0.9, seed=rng.randrange(2**31), tokens=300)["request"].strip())
    if len(tok(said).split()) > (LONGEST if w.lang == "en" else 2 * LONGEST):
        raise Bad(f"{said!r}: " + say["too_long"])
    bare = lambda x: re.sub(r"\W+", "", x).casefold()
    if first and not bare(said).startswith(bare(first)):
        raise Bad(f"{said!r}: " + say["not_first"].format(words=first))
    if unknown := spoken.numbers(said, w.lang) - spoken.numbers(" . ".join(known_numbers), w.lang):
        raise Bad(f"{said!r}: " + say["unknown"].format(numbers=" / ".join(unknown)))
    if kind == "cancel" and len(row["changes"]) > 1 and re.search(LAST[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["only_last"])
    if kind in ("switch", "add"):
        faithful(w, come, said, alone=False)
        if {c["op"] for c in come} == {"event_new"} and re.search(MOVES[w.lang], said, re.I):
            raise Bad(f"{said!r}: " + say["moved"])
    elif lost := [x for x in words if not mentions(said, x)]:
        raise Bad(f"{said!r}: lacks the words {lost}")
    elif kind == "correct" and come[0]["op"] == "cell" and (v := come[0]["args"]["value"]).isdigit() and v != gone[0]["args"]["value"] and not spoken.says(said, int(v), w.lang):
        raise Bad(f"{said!r}: does not say {spoken.number(int(v), w.lang)}")
    return said if w.lang == "zh" else re.sub(r"\bi\b", "I", said[0].upper() + said[1:])


def heard(w: World, start: Facts, row: Row, line: Row, said: str, reader: Model) -> str | None:
    """Why the line is no good, or None if it means what it has to mean."""
    say, old = SAY[w.lang], row["changes"]
    options = [record(op={"const": name}, **op.fields(w)) for name, op in OPERATIONS.items()]
    fields = record(sounds={"enum": ["clear", "odd", "no request"]}, means={"enum": ["detail", "part", "more", "instead", "nothing"]}, numbers=listed({"enum": [*range(1, len(old) + 1)]}, 0, len(old)),
                    finished={"enum": ["undone", "kept", "unsaid"]}, new=listed({"anyOf": options}, 0, 4))
    numbered = "\n".join(f"{i + 1}. {json.dumps({'op': c['op']} | c['args'], ensure_ascii=False)}" for i, c in enumerate(old))
    prompt = SAY["read_line"].format(contents=w.text, operations="\n".join(f"{n}: {SAY['operations'][n]}" for n in OPERATIONS), request=row["request"], changes=numbered, far=far(w, row, line), line=said)
    got = reader.ask(SAY["reader"], prompt, fields, temperature=0, seed=1, tokens=700)
    if got["sounds"] == "odd":
        return say["odd"]
    new = [{"op": c["op"], "args": {k: v for k, v in c.items() if k != "op"}} for c in got["new"]]
    off = {*got["numbers"], *(i + 1 for i in line["done"] if line.get("stays"))} or {1} & {len(old)}
    holds = [] if got["means"] in ("instead", "nothing") else [c for i, c in enumerate(old) if got["means"] == "more" or i + 1 not in off]
    try:
        holds = [c for c in holds if merged(w, [c, *new])]
        goal = merged(w, [*holds, *new])
    except (KeyError, ValueError, AttributeError, TypeError, RecursionError):
        goal = None
    if goal is None or not alike(different(goal, start), different(line["goal"], start)):
        return "was understood as " + json.dumps([{"op": c["op"]} | c["args"] for c in [*holds, *new]], ensure_ascii=False)
    # What becomes of the things that are done has to be said if all of the first request is called off.
    wanted = "kept" if line.get("stays") else "undone"
    return say["after"][f"not_{wanted}"] if line["kind"] in ("switch", "cancel") and lasting(row, line["done"]) and got["finished"] != wanted else None


def finished(w: World, row: Row, line: Row, said: str) -> Row | None:
    """The whole task with this line, or None if the reference would have to type words that nobody has said."""
    changes = by_the_words(w, line["changes"], f"{row['request']} {said}")
    if changes is None:
        return None
    kept = {k: line[k] for k in ("kind", "goal", "stays") if k in line} | {"when": line["when"] | {"done": line["done"]}}
    apps = {*row["apps"], *(OPERATIONS[c["op"]].app for c in changes)}
    return row | {"id": f"{row['id']}-{line['kind']}", "apps": sorted(apps), "kinds": sorted({*row["kinds"], *kinds(line["goal"])}), "lines": [{"text": said, **kept, "changes": changes}]}


def finish(w: World, start: Facts, row: Row, line: Row, writer: Model, reader: Model, words: Row | None = None) -> tuple[Row | None, list[str]]:
    tries: list[str] = []
    first = first_words(row, line, words)
    for seed in range(TRIES):
        try:
            said = written(w, row, line, writer, seed, tries, first)
            why = heard(w, start, row, line, said, reader)
        except (Bad, Unfinished) as problem:
            tries.append(str(problem) or "cut off")
            continue
        if why is None and (task := finished(w, row, line, said)):
            return task, tries
        tries.append(f"{said!r}: {why or SAY[w.lang]['search']}")
    return None, tries


def pick(w: World, rows: list[Row], runs: dict[str, Row], count: int, seed: int) -> list[tuple[Row, Row]]:
    """So many tasks with a line for each, all different."""
    turner, out, used = Turner(w, seed), [], set()
    left = Counter(turner.rng.choices([*KINDS], [*KINDS.values()], k=count))
    rows = [r for r in rows if r["id"] in runs and not runs[r["id"]]["problem"]]
    for _ in range(300 * count if rows else 0):
        if not +left:
            break
        kind, row = turner.rng.choice([*+left]), turner.rng.choice(rows)
        if (row["id"], kind) not in used and (line := turner.line(row, runs[row["id"]], kind)):
            used.add((row["id"], kind))
            left[kind] -= 1
            out.append((row, line))
    return out


def make(tasks: Path, worlds: Path, out: Path, played: Path, each: int, writer: Model, reader: Model, at_once: int, seed: int, words: Row | None = None) -> None:
    read = lambda p: [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()]
    runs, sets = {r["id"]: r for r in read(played)}, {}
    for row in read(tasks):
        sets.setdefault(row["contents"], []).append(row)
    count = Counter[str]()
    with ThreadPoolExecutor(at_once) as pool, out.open("w", encoding="utf-8") as f, out.with_suffix(".dropped.jsonl").open("w", encoding="utf-8") as g:
        for name, rows in sorted(sets.items()):
            w, start = world(worlds / name)
            with suppress(Unfinished):
                understood(w, "", reader)
            picked = pick(w, rows, runs, each, seed)
            for (row, line), (task, tries) in zip(picked, pool.map(lambda x: finish(w, start, *x, writer, reader, words), picked)):
                (f if task else g).write(json.dumps(task or row | {"lines": [line], "tries": tries}, ensure_ascii=False) + "\n")
                count[line["kind"] if task else "not understood"] += 1
    print(dict(count))
