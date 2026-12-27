"""What lists of training sessions teach after the same signal: what has changed since the last list, and which steps are nearly always followed by the same thing.

    python tools/list_signals.py old.jsonl new.jsonl

Nothing here says which words or steps matter. Every word, every two words next to each other and every kind of step is counted. With one list, there are only the tables about what's nearly always the same.

It can't show what both lists teach wrong, what depends on when somebody speaks, or a new word with fewer than 40 sessions.
"""

import argparse
import re
from bisect import bisect
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from functools import reduce
from itertools import islice
from math import ceil, inf
from pathlib import Path
from typing import Any, NamedTuple

from list_totals import DESKTOPS, REAL, kind, origin, program

from sd_server.native.format import Press, Status
from sd_server.native.session_file import Session, read

SECONDS, LEAST, MOVED, ONE_SIDED, SHARE, ROWS, LONG = 4, 40, 0.05, 100, 0.95, 30, 80
PLACES = FIRST, MIDWAY, LATER = "the first request", "during the work", "after the work"
DOES = WAITS, ACTS, DONE, SPEAKS, INTERRUPTS = "waits", "acts", "says that it's done", "speaks", "interrupts"
GOES_ON = "takes another step"
OFFICE = {"scalc", "swriter", "simpress", "several"}
MARKS = " .,;:!?…\"“”‘’、，。；：！？《》（）()"


class Case(NamedTuple):
    """One place in a session: the signals there, and what the model learns to do after them."""

    where: str
    signals: set[str]
    then: str
    folder: str
    example: str


def sentences(session: Session) -> list[list[dict[str, Any]]]:
    """The words of each request and of each sentence during the work."""
    info, parts = session.info, defaultdict(list)
    starts = sorted(one["starts"] for one in (*(info.get("requests") or ()), *((info.get("midway") or {}).get("said") or ())))
    for word in info.get("words") or ():
        parts[bisect(starts, word["t"] + 0.05)].append(word)
    return [parts[n] for n in sorted(parts)]


def acts(session: Session, until: float = inf) -> list[int]:
    """The units before a time in which the model takes a step or says that it's done. An interrupt is neither."""
    return [k for k, unit in enumerate(session.units) if k + 1 <= until and unit.reply.action and unit.reply.action != Status("interrupt")]


def follows(session: Session, end: float, until: float) -> str | None:
    """The first thing that the model learns to do in the seconds after a sentence and before the next one, or None if it learns nothing there."""
    does = None
    for k in range(ceil(end) - 1, min(len(session.units), int(end + SECONDS))):
        unit, action = session.units[k], session.units[k].reply.action
        if k + 1 >= until:
            break
        if not unit.learn:
            continue
        if action and action != Status("interrupt"):
            return DONE if isinstance(action, Status) else ACTS
        if unit.reply.speech:
            return SPEAKS
        does = INTERRUPTS if action else does or WAITS
    return does


def join(one: str, two: str) -> str:
    return one + ("" if min(one[-1], two[0]) >= "\u2e80" else " ") + two


def signals(words: Sequence[dict[str, Any]]) -> set[str]:
    """Each word and each two words next to each other, and with dots those at the beginning."""
    said = [text for word in words if (text := word["text"].strip(MARKS).lower())]
    pairs = [join(one, two) for one, two in zip(said, said[1:])]
    return {*said, *pairs, *(f"{text} …" for text in (*said[:1], *pairs[:1]))}


def spoken(session: Session) -> Iterator[Case]:
    """Each sentence. A signal that a session has twice in the same place counts once."""
    parts, seen = sentences(session), defaultdict(set)
    for n, words in enumerate(parts):
        start, end = words[0]["t"], max(word["end"] for word in words)
        done = acts(session, start)
        place = FIRST if not n else LATER if done and isinstance(session.units[done[-1]].reply.action, Status) else MIDWAY
        then = follows(session, end, parts[n + 1][0]["t"] if n + 1 < len(parts) else inf)
        if then:
            yield Case(place, signals(words) - seen[place], then, session.id.partition("/")[0], reduce(join, (word["text"] for word in words)))
            seen[place] |= signals(words)


def steps(session: Session) -> Iterator[Case]:
    """The kinds of steps that are followed by the same thing in the same program, unless the user speaks in between. Text and keys also count together with what was clicked before them, which shows where they go."""
    where, starts, app, last, found, cases = origin(session), [words[0]["t"] for words in sentences(session)], "", "", acts(session), defaultdict(set)
    for k, after in zip(found, found[1:]):
        action, then, info = session.units[k].reply.action, session.units[after], session.units[k].info
        if isinstance(action, Status):
            last = ""
            continue
        name = f"press {action.keys}" if isinstance(action, Press) else kind(action)
        about = info.get("target") or info.get("what") or info.get("about") or ""
        if where == DESKTOPS and (plain := re.match(r"([a-z]+)\.[a-z]+(_[a-z]+(?![^_]))*", about)):
            app, about = plain[1], plain[0]
        what = f"{name}: {about}" if about not in ("", name) else name
        names = {name, what}
        if name.startswith(("type", "press")):
            names |= {f"{what}, after {last}"} if last else set()
        elif about:
            last = what
        if then.learn and not any(k + 1 < start < after + 1 for start in starts):
            part = f"{where}, {app or 'no program'}" if where == DESKTOPS else "LibreOffice" if where == REAL and program(session, k) in OFFICE else where
            cases[part, DONE if isinstance(then.reply.action, Status) else GOES_ON] |= names
    for (part, then), names in cases.items():
        yield Case(part, names, then, session.id.partition("/")[0], session.id)


def tally(cases: Iterable[Case]) -> defaultdict[tuple[str, str], Counter]:
    counts: defaultdict[tuple[str, str], Counter] = defaultdict(Counter)
    for case in cases:
        for signal in case.signals:
            counts[case.where, signal][case.then] += 1
    return counts


def moved(old: Counter, new: Counter) -> float:
    """Which share of the new cases would have to teach something else for it to be as before."""
    return sum(abs(old[then] / old.total() - new[then] / new.total()) for then in old.keys() | new.keys()) / 2


def changed(old: Sequence[Case], new: Sequence[Case], usual: dict[str, Counter]) -> Iterator[tuple[str, str]]:
    """The places and signals, first those after which most sessions teach something else than before. A signal that the old list hardly has is compared with what's usual in its place, if that's given. One is left out if it only comes with those before it."""
    lists = [old, new]
    counts = before, now = [tally(cases) for cases in lists]
    rare = {key for key in now if before[key].total() < LEAST}

    def weight(key: tuple[str, str]) -> float:
        last = usual.get(key[0], Counter()) if key in rare else before[key]
        share = moved(last, now[key]) if min(last.total(), now[key].total()) >= LEAST else 0
        return share * now[key].total() if share >= MOVED else 0

    for key in sorted(filter(weight, now), key=lambda key: (-weight(key), key)):
        if not weight(key):
            continue
        yield key
        for n, cases in enumerate(lists):
            for other, gone in tally(case for case in cases if case.where == key[0] and key[1] in case.signals).items():
                counts[n][other] -= gone
            lists[n] = [case for case in cases if case.where != key[0] or key[1] not in case.signals]


def table(title: str, heads: str, thens: Sequence[str], places: Sequence[str], old: Sequence[Case], new: Sequence[Case]) -> str:
    """The first rows are about everything in the places given. If the old list has fewer than 40 sessions with a signal, only the new shares are there. The example is a short one of what has become more frequent."""
    before, usual = tally(old), {where: Counter(case.then for case in old if case.where == where) for where in places}
    lines = [f"## {title}", "", f"| | {heads} | Sessions | Teach something else | {' | '.join(thens)} | Mostly from | For example |", "|" + " --- |" * (7 + len(thens))]
    whole = [(where, "") for where in places if usual[where] and any(case.where == where for case in new)]
    for row, (where, signal) in enumerate([*whole, *islice(changed(old, new, usual), ROWS)], 1 - len(whole)):
        cases = [case for case in new if case.where == where and (not signal or signal in case.signals)]
        last, now = before[where, signal] if signal else usual[where], Counter(case.then for case in cases)
        number, last = last.total(), last if last.total() >= LEAST else usual[where]
        shares = [(f"{last[then] / last.total():.0%} → " if number >= LEAST else "") + f"{now[then] / now.total():.0%}" if last[then] or now[then] else "" for then in thens]
        more = max(now, key=lambda then: now[then] / now.total() - last[then] / last.total())
        examples = sorted((case.example for case in cases if case.then == more), key=len)
        origins = ", ".join(f"{name} {many / now.total():.0%}" for name, many in Counter(case.folder for case in cases).most_common(2))
        cells = [str(row) if signal else "", signal or "everything", where, f"{number:,} → {now.total():,}", f"{moved(last, now) * now.total():,.0f}", *shares, origins, examples[len(examples) // 4][:LONG]]
        lines.append(f"| {' | '.join(cell.replace('|', '/') for cell in cells)} |")
    return "\n".join(lines)


def one_sided(cases: Iterable[Case], then: str) -> str:
    lines = [f"## After which steps the model nearly always {then}", "", "| Step | Where | Sessions | Share |", "|" + " --- |" * 4]
    found = [(counts.total(), name, where, counts[then] / counts.total()) for (where, name), counts in tally(cases).items() if counts.total() >= ONE_SIDED and counts[then] >= SHARE * counts.total()]
    return "\n".join(lines + [f"| {name} | {where} | {number:,} | {share:.0%} |" for number, name, where, share in sorted(found, reverse=True)[:ROWS]])


def load(path: Path) -> tuple[list[Case], list[Case]]:
    said, done = [], []
    for session in read(path):
        said.extend(spoken(session))
        done.extend(steps(session))
    return said, done


def main() -> None:
    parser = argparse.ArgumentParser(description="Show after which words and steps a list of training sessions teaches something else than the last one, and after which steps it nearly always teaches the same.")
    parser.add_argument("lists", type=Path, nargs="+", help="the last list and the new one, or only the new one")
    *last, (said, done) = map(load, parser.parse_args().lists[-2:])
    print("\n\n".join([
        *(table("After which words something else is taught", "Words | When", DOES, PLACES, old, said) for old, _ in last),
        *(table("After which steps something else is taught", "Step | Where", (DONE, GOES_ON), (), old, done) for _, old in last),
        *(one_sided(done, then) for then in (DONE, GOES_ON)),
    ]))


if __name__ == "__main__":
    main()
