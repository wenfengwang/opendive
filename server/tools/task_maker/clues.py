"""Which words tell one thing from all others of its kind: an event by its title, day and hour, a mail by its sender and what it is about.

`ways` finds what somebody can say so that no other thing fits, without anything it does not take. `unclear` goes the other way and finds
the other things that the words of a finished request fit as well.
"""

import re
from datetime import date
from typing import Any

from closed_loop.tasks_world import calendar as cal
from closed_loop.tasks_world.core import mentions, tok

from . import spoken
from .contents import says_time
from .world import World

Row = dict[str, Any]
Thing = tuple[str, str]

SETS = {"event": [("title",), ("title", "day"), ("title", "hour"), ("day", "hour"), ("title", "day", "hour")], "mail": [("from",), ("about",), ("from", "about")],
        "conversation": [("name",)], "row": [("row",), ("row", "sheet")], "message": [("from", "where"), ("from", "where", "about")]}
LITTLE = {*"a an and are at be by for from in is it its me my of on or our re the this that to up was we with you your".split()}
# Two meetings this many minutes apart are taken for each other easily.
CLOSE = 90
ORDINALS = {spoken.date(f"2026-01-{d:02d}", "en").split(" ", 2)[2].replace("-", " "): d for d in range(1, 32)}


def things(c: Row) -> list[Thing]:
    """What a change is made to, as far as a request has to say which one of several is meant."""
    a = c["args"]
    out = [("mail", m) for m in a.get("mails", [])] + [(k, a[k]) for k in ("mail", "event", "conversation", "message") if k in a]
    return [*out, ("row", f"{a['sheet']}!{a['cell'][1:]}")] if c["op"] == "cell" and not a["value"].startswith("=") else out


def values(w: World, kind: str, i: str) -> dict[str, str]:
    match kind:
        case "event":
            e = w.events[i]
            return {"title": e["title"], "day": e["date"], "hour": e["start"]}
        case "mail":
            return {"from": w.mails[i]["from"]["name"], "about": w.mails[i]["subject"]}
        case "conversation":
            c = w.convs[i]
            return {"name": c["name"] if c["kind"] == "channel" else w.people[c["name"]]["name"]}
        case "message":
            m = w.messages[i]
            return {"from": w.people[m["from"]]["name"], "where": values(w, "conversation", m["conv"])["name"], "about": m["text"]}
    sheet, _, row = i.rpartition("!")
    return {"row": w.sheets[sheet].get(f"A{row}", ""), "sheet": sheet}


def of_kind(w: World, kind: str) -> list[str]:
    same = {"event": w.events, "mail": w.mails, "conversation": w.convs, "message": w.messages}
    return [*same[kind]] if kind in same else [f"{name}!{ref[1:]}" for name, cells in w.sheets.items() for ref in cells if ref[0] == "A" and ref != "A1"]


def words(value: str, lang: str) -> set[str]:
    """English words, or every two Chinese characters that follow each other. Digits are said in too many ways to look for them."""
    some = tok(value).split()
    parts = [*map("".join, zip(some, some[1:]))] or some if lang == "zh" else [x for x in some if x not in LITTLE] or some
    return {x for x in parts if not re.search(r"\d", x)} or {*parts}


def covers(p: str, mine: Row, other: Row, lang: str) -> bool:
    """Whether this clue fits another thing as well: the same day, or a name that has all words of this one."""
    return mine[p] == other[p] if p in ("day", "hour") else words(mine[p], lang) <= words(other[p], lang)


def near(a: str, b: str, lang: str) -> bool:
    """Whether two names differ in one word, or two people share their surname."""
    if a.casefold() == b.casefold():
        return True
    if lang == "en":
        x, y = tok(a).split(), tok(b).split()
        return len({*x} & {*y}) > 0 and max(len({*x} - {*y}), len({*y} - {*x})) == 1
    first = next((n for n, (p, q) in enumerate(zip(a, b)) if p != q), min(len(a), len(b)))
    last = next((n for n, (p, q) in enumerate(zip(a[first:][::-1], b[first:][::-1])) if p != q), min(len(a), len(b)) - first)
    return max(len(a), len(b)) - first - last <= 2 and first + last >= (1 if max(len(a), len(b)) < 4 else 2)


def alike(w: World, kind: str, by: tuple[str, ...], mine: Row, other: Row) -> bool:
    """Whether somebody who gets one of these clues only roughly right lands at the other thing."""
    if kind == "event" and "title" not in by:
        apart = abs(cal.minutes(mine["hour"]) - cal.minutes(other["hour"])) if mine["hour"] and other["hour"] else 24 * 60
        return mine["day"] == other["day"] and apart <= CLOSE
    if kind == "mail" and "about" in by:
        a, b = (words(x["about"], w.lang) for x in (mine, other))
        return near(mine["about"], other["about"], w.lang) or 2 * len(a & b) > min(len(a), len(b))
    if kind == "message":
        return (mine["from"], mine["where"]) == (other["from"], other["where"]) or mine["where"] == other["where"] and near(mine["from"], other["from"], w.lang)
    return near(mine[by[0]], other[by[0]], w.lang)


def ways(w: World, kind: str, i: str) -> list[tuple[tuple[str, ...], list[str]]]:
    """The smallest sets of clues that fit no other thing, each with the things that are easily taken for this one."""
    mine, others = values(w, kind, i), {j: values(w, kind, j) for j in of_kind(w, kind) if j != i}
    out: list[tuple[tuple[str, ...], list[str]]] = []
    for by in SETS[kind]:
        if not any({*known} < {*by} for known, _ in out) and not any(all(covers(p, mine, o, w.lang) for p in by) for o in others.values()):
            out.append((by, [j for j, o in others.items() if alike(w, kind, by, mine, o)]))
    return out


def says_day(w: World, said: str, day: str) -> bool:
    """Whether the words fit this day. A weekday alone fits every week."""
    d = date.fromisoformat(day)
    away, week = (d - w.today).days, (date.fromisoformat(cal.monday(day)) - date.fromisoformat(cal.monday(w.today.isoformat()))).days // 7
    flat = tok(said)
    if any(away == n and mentions(said, x) for n, x in ((0, "today"), (0, "tonight"), (1, "tomorrow"), (-1, "yesterday"), (0, "今天"), (0, "今晚"), (1, "明天"), (1, "明晚"), (2, "后天"), (-1, "昨天"))):
        return True
    if w.lang == "zh":
        if numbers := re.findall(r"([一二三四五六七八九十]+)[号日](?!历|程)", said):
            return spoken.number(d.day, "zh") in numbers
        found = re.findall(rf"(下下|下|上|这|本)?个?(?:周|星期|礼拜){'天日' if d.weekday() == 6 else '一二三四五六'[d.weekday()]}".replace("天日", "[天日]"), said)
        return any({"下下": 2, "下": 1, "上": -1}.get(x, week) == week for x in found)
    if numbers := [d for name, d in ORDINALS.items() if f" {name} " in re.sub(r"\b(twenty|thirty) (?=\w+(st|nd|rd|th)\b)", r"\1 ", flat)] + [int(n) for n in re.findall(r"\b(\d+)(?:st|nd|rd|th)\b", said)]:
        return d.day in numbers
    return f" {spoken.DAYS['en'][d.weekday()].casefold()} " in flat or f" {spoken.DAYS['en'][d.weekday()].casefold()}s " in flat


def heard(w: World, said: str, value: str) -> set[str]:
    """The words of a name that are said. A month or a longer word may also be cut or have another ending."""
    if w.lang == "zh":
        flat = tok(said).replace(" ", "")
        return {x for x in words(value, "zh") if x in flat}
    there = tok(said).split()
    return {x for x in words(value, "en") if any(x == t or len(x) > 2 and t.startswith(x) or len(t) > 3 and x.startswith(t) or len(x) > 5 and t[:5] == x[:5] for t in there)}


def fits(w: World, kind: str, mine: Row, other: Row, said: str, elsewhere: set[str]) -> bool:
    """Whether everything that is said of the one thing is also true of the other. A day or an hour may be said about something `elsewhere`."""
    for p, value in mine.items():
        if p == "day":
            if says_day(w, said, value) and (not says_day(w, said, other[p]) or other[p] != value and other[p] in elsewhere):
                return False
        elif p == "hour":
            if value and says_time(said, value, w.lang) and (not other[p] or not says_time(said, other[p], w.lang) or other[p] != value and other[p] in elsewhere):
                return False
        else:
            got, theirs = heard(w, said, value), words(other[p], w.lang)
            # Somebody who says a whole name does not mean the longer name that begins the same way.
            if not got <= theirs or got == words(value, w.lang) and got < theirs and not heard(w, said, other[p]) - got:
                return False
    return True


def unclear(w: World, thing: Thing, said: str, elsewhere: set[str]) -> list[str]:
    """The other things that these words fit as well."""
    kind, i = thing
    mine = values(w, kind, i)
    return [j for j in of_kind(w, kind) if j != i and fits(w, kind, mine, values(w, kind, j), said, elsewhere)]


def described(w: World, kind: str, i: str) -> str:
    """A thing with everything that tells it from others, for whoever writes the request again."""
    v = values(w, kind, i)
    match kind:
        case "event":
            return f"{v['title']} ({spoken.date(v['day'], w.lang)}{', ' + spoken.time(v['hour'], w.lang) if v['hour'] else ''})"
        case "mail":
            return f"{v['from']}: {v['about']}"
        case "message":
            return f"{v['from']}, {v['where']}: {v['about'][:60]}"
        case "row":
            return f"{v['row']} ({v['sheet']})"
    return v["name"]
