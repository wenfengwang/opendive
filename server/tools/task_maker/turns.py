"""Adds what the user says while a request is still being carried out: a correction, one part less, one more, something else, or nothing of it.

    python -m task_maker turns tasks.jsonl worlds turns.jsonl --played played.jsonl --writer writer.sock --reader reader.sock

A program picks the moment and what is wanted from then on. One model says it. The other one sees the contents and both lines, and has to name
exactly what is wanted at the end and what becomes of the things that are done already. Tasks that have a line get another one, so that
somebody changes their mind twice, once they have been played with the first one.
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
from .tasks import Row, merged, then, world
from .world import World

KINDS = {"switch": 0.3, "correct": 0.3, "drop": 0.2, "cancel": 0.1, "add": 0.1}
# When people change their mind: after something is finished that has to be taken back, before that, or when what is finished may stay.
MOMENTS = {"back": 0.65, "before": 0.27, "stays": 0.08}
# What has happened cannot be taken back, or only in a way that our own practice and test tasks are about, or no check could tell.
FINAL = ("event_new", "photo_album", "chat_answer", "percent", "chat_unread")
# So many more actions may have an effect before the words are understood.
MARGIN = 2
AT_ONCE = 0.15
LONGEST = 34
STOP, EARLY = 0.5, 0.7
# What sounds at first as if the work had to end.
HALT = {"en": r"\W*(\w+\W+)?(stop|no|wait|hold on|never mind|sorry|cancel|forget|don't)\b", "zh": r".{0,3}(停|不对|不是|不要|不用|别|算了|等等|等一下|错了|取消)"}
# What sounds as if all of it had to be done once more, what speaks of taking something back, and what speaks against it.
AGAIN = {"en": r"\b(start(ing)? (it )?(all )?(over|again)|from scratch|redo|(do|doing|try|run)\b.{0,20}\bagain)\b", "zh": r"重来|重新(开始|来|做)|重做|从头|再[来做]一[遍次]"}
BACK = {"en": r"\b(undo|revert|restore|(put|change|take|switch|bring)\b.{0,40}\bback)\b", "zh": r"撤|恢复|还原|[改退变]回"}
KEEP = {"en": r"\b(don't|do not|no need to|never)\b[^.,;]{0,12}\b(restore|undo|revert|(bring|put)\b.{0,24}\bback)\b", "zh": r"(别|不要|不用|无需|不必)[^，。；]{0,4}(恢复|撤|还原|[改放]回)"}
# What tells at all that something wanted before is off, and what sounds as if it were all right.
OFF = {"en": r"\b(stop|no|not|wait|hold|never|sorry|actually|cancel|forget|scratch|\w+n't|leave|skip|drop|instead|undo|revert|restore|back|rather|wrong|mistaken?|meant|changed my mind|ignore)\b", "zh": r"[停不错撤]|(?<![特分性类级区])别|算了|取消|恢复|还原|[改变]回|而是|作废|慢着|打住"}
FINE = {"en": r"\b(is|are|looks?) (just )?(fine|good|okay|ok|perfect|great)\b", "zh": r"[挺很]好|就好|没问题|可以了"}
# What tells that nothing is wanted any more, what asks for something all the same, and what sounds as if the wrong thing had been right.
NONE = {"en": r"\b(stop|cancel|never ?mind|forget|scratch|skip|undo|revert|restore|back|remove|drop|nothing|leave|no need|no longer|\w+n't|not|off|out|delete|wrong|reversed?)\b", "zh": r"停|取消|算了|不用|不要|不必|不想|撤[回销掉了]|恢复|还原|删|去掉|作废|别[弄做搞动解管]|[改放变退移挪]回|错"}
WISH = {"en": r"\b(meant|should have|instead|rather)\b", "zh": r"[改换变]成|改为|而是|往[上下]|然后|再把|接着"}
RIGHT = {"en": r"(?<!not )\b(is|was) (right|correct)\b", "zh": r"(?<!不)是对的|(?<!不)没错"}
# What sounds as if the old wish came after this one.
FIRST = {"en": r"\bfirst,? (open|show|put|move|set|change|add|turn|make)\b", "zh": r"(^|[，。！,.! ])先(把|帮|给|去|打开|看|弄|做|处理|将|来|设|调|换|翻|切|加|改|存|归|回|删)"}
# Words for something that is there already, which a new event is not.
MOVES = {"en": r"\b(move|reschedule|rename|change|push)\b", "zh": "[改移挪推]到"}
LAST = {"en": r"\blast\b", "zh": "最后"}


def stages(run: Row, said: int = 0) -> list[set[int]]:
    """The changes that hold after so many actions that did something, from the start on or since the last of so many lines."""
    out: list[set[int]] = [{*run["lines"][said - 1]["done"]} if said else set()]
    for a in (a for a in run["actions"] if a["heard"] == said):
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


def forgotten(w: World, c: Row, new: list[Row]) -> bool:
    """Whether this cannot be taken back, or only by somebody who still knows what was there before. If the line gives the same thing another value, nobody has to know."""
    if c["op"] in FINAL:
        return True
    names = lambda c: {*OPERATIONS[c["op"]].goal(w, **c["args"]).get("set", {})}
    if names(c) <= {k for n in new for k in names(n)}:
        return False
    return c["op"] in ("cell", "event_title", "event_notes") or c["op"] == "setting" and not is_switch(w, c) or c["op"] == "cart" and c["args"]["product"] in w.cart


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

    def line(self, row: Row, run: Row, kind: str, moment: str, ever: list[Goal]) -> Row | None:
        """What is wanted after the line, and when the line comes. None if this try did not lead to anything. Whoever has met one of the goals so far has not listened."""
        w, rng, old, said = self.w, self.rng, row["changes"], row.get("said", 0)
        out, held = {"kind": kind}, stages(run, said)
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
        if goal is None or goal in ever or (kinds(goal) & self.picker.held.keys()) or ours(w, kind, old, new):
            return None
        # One mail more is no correction, because all of the old wish still holds.
        if kind == "correct" and row["goal"].get("set", {}).items() <= goal.get("set", {}).items() and row["goal"].get("add") == goal.get("add"):
            return None
        # What was only looked at leaves no trace, so nobody could tell whether the line was heard.
        if kind in ("drop", "cancel") and {*touched} <= {*looks}:
            return None
        # Right after the last change the user may still take something back. Anything else said then would be a new request.
        end = next((k for k, done in enumerate(held) if len(done) == len(old)), len(held) - 1)
        off = lambda k: lasting(row, held[k] & {*touched})
        # Nothing that is off gets finished while the words are being understood.
        fits_still = lambda k: all(done & {*touched} <= held[k] for done in held[k : min(k + MARGIN, end) + 1])
        moments = [k for k in range(bool(said), end + (kind != "add")) if fits_still(k)]
        if moment == "stays":
            out["stays"], moments = True, [k for k in moments if kind == "switch" and k < end and off(k)]
        elif moment == "back":
            moments = [k for k in moments if off(k) and not any(forgotten(w, old[i], new) for i in off(k))]
        else:
            moments = [k for k in moments if not off(k)]
        if not moments:
            return None
        k = 0 if moments[0] == 0 and rng.random() < AT_ONCE else rng.choice([k for k in moments if k] or moments)
        return out | {"when": {"acts": k}, "changes": new, "goal": goal, "done": sorted(held[k])}


def far(w: World, row: Row, line: Row) -> str:
    """How far the computer has got when the user speaks again."""
    done = [note(w, row["changes"][i], True) for i in line["done"]]
    gone = SAY[w.lang]["far_gone"].format(notes=w.say("; ", "；").join(row["gone"])) + "\n" if row.get("gone") else ""
    return gone + SAY[w.lang]["far_all" if len(done) == len(row["changes"]) else "far_some" if done else "far_nothing"].format(notes=w.say("; ", "；").join(done))


def now(w: World, row: Row) -> Row:
    """What is wanted after all lines so far, with everything that has been said, and what is off since then."""
    out, said, before = then(w, row, len(row.get("lines", ()))), row["request"], row["changes"]
    gone: list[str] = []
    for line in row.get("lines", ()):
        said = SAY[w.lang]["later"].format(first=said, line=line["text"])
        gone += [note(w, c, True) for c in before if c not in line["changes"]]
        before = line["changes"]
    return out | {"request": said, "gone": gone}


def once_more(w: World, row: Row, line: Row, said: str) -> str:
    """The name of something that has been off since before, if the line speaks of it and it has nothing to do with what is wanted now."""
    names = lambda notes: {x for n in notes for pair in re.findall('"([^"]+)"|“([^”]+)”', n) for x in pair if x}
    here = " ".join(note(w, c, True) for c in [*row["changes"], *line["changes"]])
    return next((x for x in sorted(names(row.get("gone", ()))) if x not in here and mentions(said, x)), "")


def said_again(said: str, before: str) -> str:
    """Words that somebody says once more who has been heard already, or nothing."""
    chinese = lambda x: re.search(r"[\u4e00-\u9fff]", x)
    long = lambda x: len(re.sub(r"\W", "", x)) >= 8 if chinese(x) else len(x.split()) >= 5
    some = lambda words: {re.sub(r"\W", "", x).casefold(): x.strip() for x in re.split(r"[,.;!?，。；！？“”\"]", words) if long(x) and not re.match(r"\s*(in|on|under|from)\b", x, re.I)}
    again = some(said).keys() & some(before).keys()
    return some(said)[min(again)] if again else ""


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
    if kind != "add" and re.search(AGAIN[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["all_again"])
    if kind != "add" and not undone and re.search(BACK[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["nothing_back"])
    if kind == "add" and re.match(HALT[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["like_a_stop"])
    if kind == "switch" and not re.search(OFF[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["one_more"])
    if kind == "switch" and re.search(FIRST[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["only_first"])
    if kind == "cancel" and re.search(FINE[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["all_right"])
    if kind == "cancel" and not re.search(NONE[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["not_off"])
    if kind == "cancel" and re.search(WISH[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["still_wants"])
    if kind != "add" and re.search(RIGHT[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["was_right"])
    if again := said_again(said, row["request"]):
        raise Bad(f"{said!r}: " + say["again_said"].format(words=again))
    if undone and not line.get("stays") and re.search(KEEP[w.lang], said, re.I):
        raise Bad(f"{said!r}: " + say["left_so"])
    if name := once_more(w, row, line, said):
        raise Bad(f"{said!r}: " + say["off_before"].format(name=name))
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


def becomes(w: World, row: Row, line: Row, said: str, *models: Model) -> str | None:
    """What one of the models understands in another way when it is asked about every single thing: whether it holds, and whether what is finished has to be taken back."""
    old, off = row["changes"], [c not in line["changes"] for c in row["changes"]]
    things = "\n".join(f"{i}. {note(w, c, True)} [{'finished' if i - 1 in line['done'] else 'not finished yet'}]" for i, c in enumerate(old, 1))
    prompt = SAY["each_thing"].format(contents=w.text, request=row["request"], things=things, line=said)
    form = record(wants=text(200), **{f"thing_{i}": {"enum": ["stays", "back", "wanted", "off", "other", "unclear"]} for i in range(1, len(old) + 1)})

    def right(i: int) -> set[str]:
        if OPERATIONS[old[i]["op"]].look and i in line["done"]:
            return {"stays", "back", "wanted", "off", "other"}
        if not off[i] or line.get("stays") and i in line["done"]:
            return {"stays", "wanted"}
        return {"back", "off", "other"} if line["kind"] == "correct" else {"back"} if i in line["done"] else {"back", "off"}

    for model in models:
        got = model.ask(SAY["reader"], prompt, form, temperature=0, seed=1, tokens=500)
        for i in range(len(old)):
            if got[f"thing_{i + 1}"] not in right(i):
                return SAY[w.lang]["unclear_thing"].format(thing=note(w, old[i], True))
    return None


def finished(w: World, row: Row, line: Row, said: str) -> Row | None:
    """The whole task with this line after those that it has, or None if the reference would have to type words that nobody has said."""
    changes = by_the_words(w, line["changes"], " ".join([row["request"], *(x["text"] for x in row.get("lines", ())), said]))
    if changes is None:
        return None
    kept = {k: line[k] for k in ("kind", "goal", "stays") if k in line} | {"when": line["when"] | {"done": line["done"]}}
    apps = {*row["apps"], *(OPERATIONS[c["op"]].app for c in changes)}
    return row | {"id": f"{row['id']}-{line['kind']}", "apps": sorted(apps), "kinds": sorted({*row["kinds"], *kinds(line["goal"])}), "lines": [*row.get("lines", ()), {"text": said, **kept, "changes": changes}]}


def finish(w: World, start: Facts, row: Row, line: Row, writer: Model, reader: Model, words: Row | None = None) -> tuple[Row | None, list[str]]:
    tries: list[str] = []
    first, here = first_words(row, line, words), now(w, row)
    for seed in range(TRIES):
        try:
            said = written(w, here, line, writer, seed, tries, first)
            why = becomes(w, here, line, said, writer) or heard(w, start, here, line, said, reader) or becomes(w, here, line, said, reader)
        except (Bad, Unfinished) as problem:
            tries.append(str(problem) or "cut off")
            continue
        if why is None and (task := finished(w, row, line, said)):
            return task, tries
        tries.append(f"{said!r}: {why or SAY[w.lang]['search']}")
    return None, tries


def pick(w: World, rows: list[Row], runs: dict[str, Row], count: int, seed: int) -> list[tuple[Row, Row]]:
    """So many different tasks with one more line for each, of the kinds and at the moments there are too few of so far."""
    turner, out, had = Turner(w, seed), [], Counter[tuple[str, str]]()
    rng = turner.rng
    left = {r["id"]: r for r in rows if r["id"] in runs and not runs[r["id"]]["problem"] and not (r.get("lines") and not r["lines"][-1]["changes"])}

    def rare(what: str, shares: dict[str, float]) -> str:
        so_far = sum(had[what, k] for k in shares)
        return rng.choices([*shares], [max(0.01, share * (so_far + 2) - had[what, k]) for k, share in shares.items()])[0]

    for _ in range(count):
        kind = rare("kind", KINDS)
        moment = "before" if kind == "add" else rare("moment", MOMENTS)
        for row in rng.sample([*left.values()], min(len(left), 60)):
            here = then(w, row, len(row.get("lines", ())))
            if line := turner.line(here, runs[row["id"]], kind, moment, [row["goal"], *(x["goal"] for x in row.get("lines", ()))]):
                had.update([("kind", kind)] if kind == "add" else [("kind", kind), ("moment", moment)])
                out.append((left.pop(row["id"]), line))
                break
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
