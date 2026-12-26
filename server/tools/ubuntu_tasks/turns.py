"""What people say while a request in LibreOffice is still being carried out: to leave something out, to do something else, that a detail was wrong, that
nothing of it is wanted, to do one thing more, or words that change nothing.

    python -m ubuntu_tasks turns homes turns.jsonl --tasks tasks.jsonl --kept-out commands.json --writer writer.sock --reader reader.sock

A program picks the moment and what is wanted from then on. One model says it. The other one sees the files, the first request and how far the
computer is, and has to name exactly what is wanted at the end and what becomes of the things that are done already.
"""

import json
import random
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from task_maker.model import Model, listed, record, text

from .compare import norm
from .contents import LANGUAGES
from .desk import Office
from .formulas import OVER
from .functions import APPS, chinese, does, hundredths
from .make import FUNCTIONS, NEW_COLUMN, RESULTS, SAY, SOUNDS, STAYS, TRIES, Bad, Picker, Row, about, answers, ask, computer, distance, made_clear, misread, notes, overlap, slip, together, unnamed, unspoken

TURN = SAY["turn"]
KINDS = {"switch": 45, "drop": 45, "correct": 30, "cancel": 30, "add": 33, "nothing": 17}
STOPPING = ("switch", "drop", "correct", "cancel")
# When it is said: before anything is finished, after a part of it, or right after the last thing. It is the same for all kinds, so that the moment tells nothing.
MOMENTS = {"begun": 0.3, "middle": 0.5, "done": 0.2}
# How often the next thing is being worked on already, how often a new wish is about another file or about the very place of what is off, and how much is taken back at most.
INTO = 0.5
ELSEWHERE = 0.25
SAME_PLACE = 0.35
UNDONE = 3
# LibreOffice does not take these back with its other steps, or takes more than one step to do so. Rows that are deleted and brought back, and a table that is sorted another way, are in our own tests.
LASTING = ("FreezePanes", "FreezePanesRow", "FreezePanesColumn", "ToggleSheetGrid", "HideSlide", "ShowSlide", "DisplayMasterBackground", "DisplayMasterObjects", "DataDataPilotRun", "DeleteRows", "SortAscending", "SortDescending", "DataSort")
SORTS = ("SortAscending", "SortDescending", "DataSort")
# Half of the people who want something to end begin with the word stop, some with other words for it, and the others make it clear only later that something is different.
STOP = 0.5
EARLY = 0.7
STOP_WORD = {"en": r"\bstop\b", "zh": "停"}
EARLY_WORDS = {"en": r"\W*(\w+\W+){0,1}(stop|no|wait|hold|never|sorry|actually|cancel|forget|scratch|don't|not|leave|skip|drop|instead)\b", "zh": r".{0,3}([停不别算等错]|先别|取消)"}
# What sounds at first as if the work had to end, and what sounds as if all of it had to be done once more.
HALT = {"en": r"\W*(\w+\W+){0,1}(stop|no|wait|hold on|never mind|sorry|cancel|forget|don't)\b", "zh": r".{0,3}(停|不对|不是|不要|不用|别|算了|等等|等一下|错了|取消)"}
AGAIN = {"en": r"\b(start(ing)? (it )?(all )?(over|again)|from scratch|redo|(do|doing|try|run)\b.{0,20}\bagain)\b", "zh": r"重来|重新(开始|来|做)|重做|从头|再[来做]一[遍次]"}
BACK = {"en": r"\b(undo|revert|restore|(put|change|take|switch)\b.{0,40}\bback)\b", "zh": r"撤|恢复|还原|[改退变]回"}
LONGEST = {"en": 34, "zh": 60}
# Whoever wants something else instead has more to say.
MORE = 1.3
MEANS = {"nothing": "goes on", "more": "more", "detail": "other detail", "less": "less", "instead": "instead", "off": "all off"}
LISTS, ORDERS = 10, 4
# Numbers that sound almost the same.
TEENS = {(n + 10, 10 * n) for n in range(3, 10)}


def units(task: Row) -> list[list[int]]:
    """The changes one by one, and the two for two places as one."""
    out: list[list[int]] = []
    for n in range(len(task["changes"])):
        if n in together(task)[1:]:
            out[-1].append(n)
        else:
            out.append([n])
    return out


def swapped(task: Row) -> bool:
    """Whether the request names its things in another order than the one in which they are done."""
    said, called = norm(task["request"]), [{norm(x) for i in u for x in re.findall("“(.*?)”", task["changes"][i]["place"]["says"])} for u in units(task)]
    alone = [{x for x in some if len(x) > 1 and not any(x in y or y in x for m, other in enumerate(called) if m != n for y in other)} for n, some in enumerate(called)]
    at = [min(there) for some in alone if (there := [said.find(x) for x in some if x in said])]
    return at != sorted(at)


def far_from(a: Any, b: Any) -> bool:
    """Whether nobody takes one for the other by hearing it."""
    if isinstance(a, dict):
        other = [k for k in a if k not in ("named", "typed") and a[k] != b.get(k)]
        return len(other) == 1 and far_from(a[other[0]], b[other[0]])
    if isinstance(a, str) and re.match(r"[\d.]+ ", a):
        a, b = hundredths(a), hundredths(b)
    if isinstance(a, int | float):
        low, high = sorted((a, b))
        return low > 0 and high / low >= 1.3 and (low, high) not in TEENS
    return norm(str(a)) not in norm(str(b)) and norm(str(b)) not in norm(str(a))


def still(c: Row) -> bool:
    """Whether everything else stays where it is."""
    f = FUNCTIONS[c["app"], c["function"]]
    return f.looks or f.id in STAYS or f.id.startswith("formula")


class Turner:
    def __init__(self, picker: Picker):
        self.picker, self.rng, self.known = picker, picker.rng, picker.known

    def leans(self, later: Row, earlier: Row) -> bool:
        """Whether a change is about what an earlier one has brought."""
        file = self.known["files"][earlier["file"]]
        return later["file"] == earlier["file"] and (later["place"]["kind"] in RESULTS or earlier["place"]["kind"] in NEW_COLUMN and "new column" in later["place"]["says"] or overlap(file, earlier["place"], later["place"]))

    def fresh(self, old: list[Row], keep: list[Row], here: str, last: bool, instead: Row | None = None) -> Row:
        """A change that nothing which is kept gets in the way of, in this file or in another one. Sometimes the same cells or words get something else `instead`."""
        rng, known = self.rng, self.known
        same = instead["place"] if instead and rng.random() < SAME_PLACE else None
        path = here if same is None and rng.random() >= ELSEWHERE else instead["file"] if same else rng.choice(sorted(p for p in self.picker.places if p != here))
        file, app = known["files"][path], APPS[known["files"][path]["kind"]]
        if any(c["file"] == path and not still(c) for c in keep):
            raise Bad("what it is about may have moved")
        fits = lambda p: p["kind"] != "corrected cell" and (same is None or (p["kind"], p["at"][0]) == (same["kind"], same["at"][0])) and all(c["file"] != path or not overlap(file, c["place"], p) for c in keep)
        only = lambda f: (last or f.looks or f.id in STAYS or f.id.startswith("formula")) and (same is None or f.id != instead["function"]) and not (f.id in SORTS and any(c["function"] in SORTS for c in old))
        change = self.picker.change(path, False, fits=fits, only=only) | {"app": app, "file": path}
        if change in old:
            raise Bad("nothing new")
        return change

    def corrected(self, c: Row, others: list[Row]) -> Row:
        """The same with one detail different: another place of the same kind nearby, another value, or another number about the same cells."""
        rng, file = self.rng, self.known["files"][c["file"]]
        f, place, value = FUNCTIONS[c["app"], c["function"]], c["place"], c["value"]
        name = f.id.removeprefix("formula ")
        calculated, options = f.id.startswith("formula"), []
        if calculated and name in OVER:
            options.append([c | {"function": f"formula {n}", "value": value | {"formula": value["formula"].replace(f"{name}(", f"{n}("), "words": value["words"].replace(OVER[name], OVER[n])}} for n in OVER if n != name])
        if c["function"] in (*SORTS, "SearchDialog", "look up", "fill the empty cells") or calculated and name not in OVER:
            raise Bad("no other detail")
        same = lambda p: p["kind"] == place["kind"] and p["at"][0] != place["at"][0] and p["at"][0].get("sheet") == place["at"][0].get("sheet") and all(o["file"] != c["file"] or not overlap(file, o["place"], p) for o in others)
        near = []
        for p in sorted((p for p in self.picker.places[c["file"]] if same(p)), key=lambda p: distance(file, place, p))[:4]:
            v = f.value(rng, self.known, file, p) if calculated else value
            if v is not None:
                near.append(c | {"place": p, "value": v})
        options.append(near)
        if f.value and not calculated:
            tries = [f.value(rng, self.known, file, place) for _ in range(20)]
            options.append([c | {"value": v} for v in tries if v is not None and far_from(value, v)])
        if not any(options):
            raise Bad("no other detail")
        return rng.choice(rng.choice([some for some in options if some]))

    def turn(self, task: Row, kind: str, moment: str) -> Row:
        """What is wanted after the line, and when it is said."""
        rng, some = self.rng, units(task)
        old = [c | dict(zip(("app", "file"), about(task, c))) for c in task["changes"]]
        if any(c["app"] not in APPS.values() for c in old):
            raise Bad("not only LibreOffice")
        if swapped(task):
            raise Bad("the request names things in another order than they are done")
        moments = {"begun": [0], "middle": [*range(1, len(some))], "done": [len(some)]}[moment]
        if not moments:
            raise Bad("too few changes")
        n = rng.choice(moments)
        done, left, everything = [i for u in some[:n] for i in u], [i for u in some[n:] for i in u], [*range(len(old))]
        how, new, off = "", [], []
        if kind == "drop":
            ways = ["rest"] * 3 * bool(done and left) + ["one"] * (2 if not done and len(some) > 1 else len(some) - n > 1) + ["only"] * (not done and len(some) > 2) + ["back"] * (n > 0 and len(some) > 1)
            if not ways:
                raise Bad("too few changes")
            how = rng.choice(ways)
            off = {"rest": left, "one": rng.choice(some[n:] or [[]]), "only": [i for u in some[1:] for i in u], "back": some[n - 1]}[how]
        elif kind == "switch":
            ways = ["all"] * 6 * (not done) + ["one"] * 4 * (len(some) - n > 1) + ["stays"] * 4 * bool(done and left) + ["all_back"] * (3 if left else 5) * bool(done) + ["one_back"] * 5 * (not left and len(some) > 1)
            how = rng.choice(ways)
            off = {"all": everything, "all_back": everything, "stays": left, "one": rng.choice(some[n:] or [[]]), "one_back": some[n - 1]}[how]
            keep = [c for i, c in enumerate(old) if i not in off]
            here = old[(left or done)[0 if left else -1]]["file"]
            new = [self.fresh(old, keep, here, not any(i > max(off) for i in everything if i not in off), old[off[0]])]
        elif kind == "correct":
            single = lambda unit: unit[0] if len(unit) == 1 else None
            ways = [single(some[n])] * 3 + [single(u) for u in some[n + 1 :]] if left else []
            ways += [single(some[n - 1])] * (2 if left else 1) if done else []
            if not (ways := [i for i in ways if i is not None]):
                raise Bad("no other detail")
            i = rng.choice(ways)
            off, how = [i], "back" if i in done else ""
            new = [self.corrected(old[i], [c for j, c in enumerate(old) if j != i])]
        elif kind == "cancel":
            off, how = everything, "back" if done else ""
        elif kind == "add":
            new = [self.fresh(old, old, old[left[0] if left else -1]["file"], True)]
        elif rng.random() < 0.4:
            how = "yes"
        else:
            how = rng.choice(("aside", "remark"))
        undo = [i for i in done if i in off]
        if len(undo) > UNDONE or undo != done[len(done) - len(undo) :] or any(old[i]["function"] in LASTING or old[i]["file"] != old[undo[-1]]["file"] for i in undo):
            raise Bad("it cannot be taken back")
        if any(self.leans(old[j], old[i]) for i in off for j in everything if j > i and j not in off):
            raise Bad("the rest is about what is off")
        final = [old[i] for i in done if i not in off] + (new if kind != "add" and undo else [])
        for i in left:
            final += [old[i]] if i not in off else new if kind != "add" and not undo and i == min(off) else []
        final += new if kind == "add" else []
        goal = self.goal(old, final)
        ignored = [old, [old[i] for i in done], [*old, *new], [*(old[i] for i in done), *new]]
        if kind != "nothing" and any(some != final and self.passes(goal, some) for some in ignored):
            raise Bad("somebody who does not listen gets the same")
        line = {"kind": kind, "how": how, "when": {"done": len(done), "into": bool(left) and rng.random() < INTO}, "undo": undo, "off": off, "changes": final, "goal": goal}
        if any(c["function"].startswith("formula") for c in new):
            line["asked"] = task.get("asked", "formula") if kind == "correct" else rng.choice(("formula", "result"))
        return line

    def goal(self, old: list[Row], final: list[Row]) -> Row:
        parts, typed = [], []
        for path in dict.fromkeys(c["file"] for c in [*old, *final]):
            changes = [{k: v for k, v in c.items() if k != "app"} for c in final if c["file"] == path]
            part = self.picker.judged(APPS[self.known["files"][path]["kind"]], path, changes)[0] if changes else {"file": path, "ways": [[]]}
            typed += part.pop("typed", [])
            parts.append(part)
        return (parts[0] if len(parts) == 1 else {"parts": parts}) | ({"typed": typed} if typed else {})

    def passes(self, goal: Row, changes: list[Row]) -> bool:
        """Whether somebody who does only this would have met the goal."""
        for part in goal.get("parts", [goal]):
            steps = [s for c in changes if c["file"] == part["file"] for s in FUNCTIONS[c["app"], c["function"]].steps(c["place"]["at"][0], c["value"])]
            now = self.picker.after(part["file"], steps)
            if all(now != self.picker.after(part["file"], way) for way in part["ways"]):
                return False
        return True


def part_of(task: Row, line: Row, changes: list[Row], front: str) -> Row:
    """These changes as a task of their own, for somebody who has this file on the screen."""
    files = {c["file"] for c in changes}
    asked = {"asked": line["asked"]} if "asked" in line and any(c["function"].startswith("formula") for c in changes) else {}
    return {"app": "several" if files - {front} else changes[0]["app"], "functions": [c["function"] for c in changes], "changes": changes, "goal": {"file": changes[0]["file"]}, "start": {"open": [{"file": front, "at": {}}]}, "what": "table work"} | asked


def come(old: list[Row], line: Row) -> list[Row]:
    return [c for c in line["changes"] if c not in old]


def far(task: Row, line: Row, listing: list[str]) -> str:
    """How far the computer is, with these words for each of the things that were asked for."""
    count = sum(u[-1] < line["when"]["done"] for u in units(task))
    done, left = listing[:count], listing[count:]
    out = [TURN["all_done" if not left else "some_done"].format(things="\n".join(done)) if done else TURN["none_done"]]
    return "\n".join([*out, *([TURN["to_come"].format(things="\n".join(left))] if done and left else []), *([TURN["into"].format(thing=left[0].removeprefix("- "))] if line["when"]["into"] else [])])


def heard(task: Row, line: Row, old: list[Row], known: Row, front: str, said: str, reader: Model, picker: Picker) -> str:
    """Why the line is no good, or nothing. The reading model says what it does to the numbered things, and what is new."""
    new, some, kind = come(old, line), units(task), line["kind"]
    whole = part_of(task, line, [*old, *new], front)
    listing, one, where = answers(whole, known)
    numbered = [f"{n}. {x.removeprefix('- ')}" for n, x in enumerate(notes(task).split("\n"), 1)]
    form = record(sounds=SOUNDS, means={"enum": [*MEANS.values()]}, numbers=listed({"enum": [*range(1, len(some) + 1)]}, 0, len(some)), finished={"enum": ["undone", "kept", "unsaid"]}, new=listed(one, 0, 4))
    prompt = TURN["read"].format(changes=listing, where=where, contents=computer(known, whole), request=task["request"], things="\n".join(numbered), far=far(task, line, numbered), line=said)
    got = ask(reader, SAY["reader"], prompt, form, 0.0, 0)
    means = next(k for k, v in MEANS.items() if v == got["means"])
    if got["sounds"] in ("odd", "wrong") and line["how"] not in ("aside", "remark"):
        return {"odd": "some words in it do not fit together", "wrong": "something that it says about a thing is not so"}[got["sounds"]]
    if kind in ("nothing", "add") and means != {"nothing": "nothing", "add": "more"}[kind]:
        return f"somebody who hears it takes it for something else ({got['means']})"
    if kind in STOPPING:
        if means in ("less", "detail", "instead") and not got["numbers"] and len(some) > 1:
            got |= ask(reader, SAY["reader"], f"{prompt}\n\n{TURN['which']}", record(numbers=listed({"enum": [*range(1, len(some) + 1)]}, 1, len(some))), 0.0, 0)
        done, everything = {n for n, u in enumerate(some, 1) if u[-1] < line["when"]["done"]}, {*range(1, len(some) + 1)}
        off = everything if means == "off" or not got["numbers"] and (means == "instead" or len(some) == 1) else {*got["numbers"]}
        off = off if means not in ("nothing", "more") else set()
        off -= done if got["finished"] == "kept" else set()
        if off != {n for n, u in enumerate(some, 1) if u[0] in line["off"]}:
            return f"it is not clear what is off (understood: {got['means']}, {sorted(off)})"
        if line["undo"] and kind != "correct" and got["finished"] != "undone":
            return "it does not say that what is done already has to be put back"
        if not line["undo"] and done and got["finished"] == "undone":
            return "it sounds as if what is done already had to be put back"
    if not new:
        return "it asks for something new" if any(a["change"] != "open" for a in got["new"]) else ""
    part = part_of(task, line, new, front)
    return "; ".join(misread(known, part, {"sounds": got["sounds"], "changes": got["new"]}, lambda c, formula: picker.right_formula(part, c, formula)))


def opening(kind: str, how: str, lang: str, words: dict[str, list[str]], rng: random.Random) -> tuple[str, bool | None]:
    """The first words, or none, and whether the word stop has to be there."""
    if kind not in STOPPING:
        some = words["more"] if kind == "add" else words["off"] if how == "aside" else []
        return (rng.choice(some) if some and rng.random() < (0.6 if kind == "add" else 0.3) else ""), None
    how = rng.random()
    return (rng.choice(words["stop" if how < STOP else "off"]) if how < EARLY else ""), how < STOP


def say(task: Row, line: Row, picker: Picker, writer: Model, reader: Model, words: dict[str, list[str]], rng: random.Random) -> Row:
    """Has the line written, and written again until the reading model understands exactly what was meant."""
    known, lang, kind, how = picker.known, picker.known["lang"], line["kind"], line["how"]
    old = [c | dict(zip(("app", "file"), about(task, c))) for c in task["changes"]]
    new, now = come(old, line), min(line["when"]["done"], len(old) - 1)
    front = old[now]["file"]
    part = part_of(task, line, new, front) if new else None
    contents = computer(known, part_of(task, line, [*old, *new], front))
    listing = notes(task).split("\n")
    of = lambda some: "\n".join(x for x, u in zip(listing, units(task)) if u[0] in some)
    first, stop = opening(kind, how, lang, words, rng)
    typed = [t for c in new if FUNCTIONS[c["app"], c["function"]].typed for t in (c["value"]["typed"] if isinstance(c["value"], dict) else [c["value"]])]
    rules = made_clear(part, known) if part and kind != "correct" else []
    rules += [SAY["exact"].format(words=", ".join(map(str, typed)))] if typed else []
    if first:
        rules.append(TURN["first"].format(words=first))
    elif kind in STOPPING:
        rules.append(TURN["late"])
    if stop is not None:
        rules.append(TURN["with_stop" if stop else "without_stop"].format(word={"en": "stop", "zh": "停"}[lang]))
    if any(known["files"][c["file"]].get("names") for c in old):
        rules.append(SAY["no_people"])
    what = TURN["what"][f"{kind}_{how}" if how else kind].format(old=of(line["off"]), new=notes(part) if part else "", about=rng.choice(TURN["about"]))
    style, problems, seen = rng.choice(TURN["styles"]), [], []
    for n in range(TRIES):
        again = [SAY["again"].format(why="; ".join(dict.fromkeys(p.split(" (understood")[0] for p in problems)))] if problems else []
        prompt = TURN["say"].format(job=known["me"]["job"] or "an office worker", request=task["request"], far=far(task, line, listing), what=what, rules="".join(f"{r}\n" for r in dict.fromkeys([*rules, *again])), style=style)
        said = ask(writer, TURN["write"].format(language=LANGUAGES[lang]), prompt, record(request=text(300, 1)), 0.9, rng.randrange(1 << 30))["request"]
        said = re.sub("[“”\"]", "", said).strip()
        # A model that has something to mend often forgets with which words it had to begin.
        if why := unsaid(said, lang, line, first if n < 2 else "", bool(first), stop, typed, task["request"]) or (read_out(said, [*old, *new]) and "it reads out the notes, and nobody speaks like that") or unspoken(known, contents, [w for w in (first, *map(str, typed)) if w], said) or (part and (unnamed(part, known, said) or slip(part | {"what": "a line"}, known, said) if kind != "correct" else "")) or heard(task, line, old, known, front, said, reader, picker):
            problems.append(why)
            seen.append(f"{said} -> {why}")
            continue
        return {"text": said, "tries": n + 1, "opening": first}
    raise Bad("nobody understands it:" + "".join(f"\n        {x}" for x in seen))


def read_out(said: str, changes: list[Row]) -> bool:
    """Whether half a sentence of the notes stands in it."""
    words = lambda x: re.findall(r"[^\W\d_]+|§", x.casefold())
    here = f" {' '.join(words(said))} "
    for c in changes:
        f = FUNCTIONS[c["app"], c["function"]]
        told = words(does(f, dict.fromkeys(c["value"], "§") if isinstance(c["value"], dict) else "§"))
        if any("§" not in told[n : n + 6] and f" {' '.join(told[n : n + 6])} " in here for n in range(len(told) - 5)):
            return True
    return False


def shares(said: str, request: str) -> bool:
    """Whether words that are not for the computer are about its work all the same."""
    if chinese(said):
        said, request = norm(said), norm(request)
        return any(said[n : n + 3] in request for n in range(len(said) - 2))
    words = lambda x: {w for w in re.findall(r"[^\W\d_]{5,}", x.casefold()) if w not in ("please", "could", "would", "there", "their", "about", "which", "where", "these", "those", "first", "after", "before", "right", "again")}
    return bool(words(said) & words(request))


def unsaid(said: str, lang: str, line: Row, first: str, early: bool, stop: bool | None, typed: list[Any], request: str) -> str:
    """What is wrong with the words themselves, or nothing."""
    kind, size = line["kind"], len(re.findall(r"[\u4e00-\u9fff]|[^\W_\u4e00-\u9fff]+", said))
    if kind == "nothing" and re.match(HALT[lang], said, re.IGNORECASE):
        return "it sounds at first as if the work had to end"
    if line["how"] in ("aside", "remark") and shares(said, request):
        return "it is about the work on the screen"
    if kind in STOPPING and re.search(AGAIN[lang], said, re.IGNORECASE):
        return "it sounds as if everything had to be done once more"
    if kind in STOPPING and not line["when"]["done"] and not (line["when"]["into"] and 0 in line["off"]) and re.search(BACK[lang], said, re.IGNORECASE):
        return "it speaks of something that is finished, and nothing is"
    if size > LONGEST[lang] * (MORE if kind == "switch" else 1):
        return "far too long for somebody who breaks in"
    if first and not norm(said).startswith(norm(first)[:2] if lang == "zh" else norm(first.split()[0])):
        return f"the first words are not “{first}”"
    if not first and kind in STOPPING and bool(re.match(EARLY_WORDS[lang], said, re.IGNORECASE)) != early:
        return "the first words do not tell that something is off" if early else f"it begins with “{' '.join(said.split()[:2]) if lang == 'en' else said[:3]}”, which tells at once that something is off, and not with the thing itself or with a reason"
    if stop is not None and bool(re.search(STOP_WORD[lang], said, re.IGNORECASE)) != stop:
        return f"the word {'stop' if lang == 'en' else '停'} {'is missing' if stop else 'occurs'}"
    missing = [str(t) for t in typed if norm(str(t)) not in norm(said)]
    return f"these words are missing: {', '.join(missing)}" if missing else ""


def openings(writer: Model, reader: Model, lang: str) -> dict[str, list[str]]:
    """With which words people begin, the first ones that come to the writing model. If it has to go on for long, it makes up what nobody says. Both models have to take them for what they are."""
    out, language = {}, LANGUAGES[lang]
    bare = lambda x: re.sub(r"(please|now|啊|哦|呢|呀|喽|了|啦|吧|哎|嘛|嗯)+$", "", norm(x))

    def fits(x: str, group: str) -> bool:
        words = x.casefold().replace(",", "").split()
        return chinese(x) == (lang == "zh") and len(x) <= (6 if lang == "zh" else 24) and len(words) == len({*words}) and bool(re.search(STOP_WORD[lang], x, re.IGNORECASE)) == (group == "stop") and not re.search(AGAIN[lang], x, re.IGNORECASE)

    for group in ("stop", "off", "more"):
        some: list[str] = []
        for seed in range(LISTS):
            prompt = TURN["openings"][group].format(language=language, stop={"en": "stop", "zh": "停"}[lang], taken=", ".join(some[-12:]) if seed % 2 else "nothing")
            for x in (re.sub(r"[\s.,!?，。！？…]+$", "", x.strip()) for x in ask(writer, TURN["opener"].format(language=language), prompt, record(openings=listed(text(40, 1), 10, 20)), 0.9, seed)["openings"]):
                if bare(x) and bare(x) not in map(bare, some) and fits(x, group):
                    some.append(x)
        # Words before one more thing are judged with a thing behind them.
        ends = [f"{comma}{TURN['openings']['thing'][lang]}" for comma in {"en": (", ", " "), "zh": ("，", "")}[lang]] if group == "more" else [""]
        some = [x for x in some if any(all(taken(x + end, model, language) in {"stop": ("stop",), "off": ("stop", "different"), "more": ("more",)}[group] for model in (reader, writer)) for end in ends)]
        out[group] = [x for x in some if x not in strange(some, group, reader, language) | strange(some, group, writer, language)] if some else []
    return out


def taken(words: str, model: Model, language: str) -> str:
    """What somebody who hears these words thinks at once, or nothing if hardly anybody says them."""
    got = ask(model, SAY["reader"], TURN["openings"]["taken"].format(words=words, language=language), record(thinks={"enum": ["stop", "later", "different", "more", "go on", "nothing", "odd"]}, said={"enum": ["often", "sometimes", "hardly ever"]}), 0.0, 0)
    return "" if got["said"] == "hardly ever" else got["thinks"]


def strange(words: list[str], group: str, model: Model, language: str) -> set[str]:
    """Words that a model takes for wrong at such a moment when it sees all of them side by side, whatever the order."""
    named: Counter = Counter()
    for seed in range(ORDERS):
        some = random.Random(seed).sample(words, len(words))
        prompt = TURN["openings"]["strange"].format(when=TURN["openings"]["when"][group], language=language, words="\n".join(f"{n}. {x}" for n, x in enumerate(some, 1)))
        got = ask(model, SAY["reader"], prompt, record(numbers=listed({"enum": [*range(1, len(some) + 1)]}, 0, len(some))), 0.0, seed)
        named.update({some[n - 1] for n in got["numbers"]})
    return {x for x, count in named.items() if count >= ORDERS / 2}


def pick(turner: Turner, rows: list[Row], count: int) -> tuple[list[tuple[Row, Row]], Counter]:
    """So many tasks with what is said later, of the kinds and at the moments there are too few of so far."""
    rng, out, used, given_up = turner.rng, [], set(), Counter()
    had: Counter = Counter()
    rare = lambda shares: rng.choices([*shares], [max(0.01, share / sum(shares.values()) * (len(out) + 2) - had[k]) for k, share in shares.items()])[0]
    for _ in range(count):
        kind, moment = rare(KINDS), rare(MOMENTS)
        for _ in range(40):
            task = rng.choice(rows)
            if task["id"] in used:
                continue
            try:
                line = turner.turn(task, kind, moment)
            except Bad as problem:
                given_up[f"{kind}: {str(problem)[:120]}"] += 1
                continue
            used.add(task["id"])
            had.update((kind, moment))
            out.append((task, line))
            break
    return out, given_up


def for_one(folder: Path, rows: list[Row], count: int, seed: int, kept_out: dict[str, set[str]], writer: Model, reader: Model, words: Row, at_once: int = 4) -> tuple[list[Row], list[str]]:
    with Office() as office:
        picker = Picker(folder, office, random.Random(f"{folder.name} {seed} turns"), kept_out)
        picked, given_up = pick(Turner(picker), rows, count)

        def one(pair: tuple[Row, Row]) -> Row | str:
            task, line = pair
            try:
                said = say(task, line, picker, writer, reader, words[task["lang"]], random.Random(f"{task['id']} {line['kind']} {seed}"))
            except Bad as problem:
                return f"{task['id']} {line['kind']} {line['how']}: {problem}"
            return task | {"id": f"{task['id']}-{line['kind']}", "lines": [{"text": said["text"]} | {k: v for k, v in line.items() if k != "off"}]}

        with ThreadPoolExecutor(at_once) as pool:
            done = [*pool.map(one, picked)]
    return [t for t in done if isinstance(t, dict)], [t for t in done if isinstance(t, str)] + [f"{n} times: {why}" for why, n in given_up.most_common()]


def write(homes: Path, out: Path, tasks: list[Path], each: int, seed: int, writer: Model, reader: Model, kept_out: dict[str, set[str]], at_once: int) -> None:
    """Lines for the tasks of everybody, written down as soon as one person has theirs."""
    by: dict[str, list[Row]] = {}
    for row in (json.loads(line) for path in tasks for line in path.read_text(encoding="utf-8").splitlines()):
        by.setdefault(row["contents"], []).append(row)
    words = {lang: openings(writer, reader, lang) for lang in LANGUAGES}
    out.with_suffix(".openings.json").write_text(json.dumps(words, ensure_ascii=False, indent=1), encoding="utf-8")
    kinds: Counter = Counter()
    with ProcessPoolExecutor(at_once) as pool, out.open("w", encoding="utf-8") as file:
        for job in as_completed([pool.submit(for_one, homes / name, rows, each, seed, kept_out, writer, reader, words) for name, rows in sorted(by.items())]):
            made, lost = job.result()
            kinds.update(row["lines"][0]["kind"] for row in made)
            file.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in made)
            file.flush()
            print("\n".join([f"{made[0]['contents'] if made else 'nobody'}: {len(made)} lines", *(f"  {why}" for why in lost)]), flush=True)
    print(dict(kinds))
