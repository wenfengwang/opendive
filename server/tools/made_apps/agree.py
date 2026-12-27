"""Asks two models whether the sentence of a goal is true once the goal is reached.

The sentence of a goal and the function that changes the state are written separately, so the one may say 2.8 where the other sets 2.9. A program finds only some of
these mistakes. Neither of the models sees the code: they get the sentence and what is different in the state.
"""

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from typing import Any

from .design import ASK, fill
from .model import Model, Unfinished
from .steps import Row, after_goals

# If one of the two says no, each of them is asked twice more. A goal goes if two answers of the six are no.
MORE, AGAINST = 2, 2
KEPT, SHOWN, FEW = 16, 12, 6
NOISE = ("menu", "rtNote", "rtAsk", "toast", "contextMenu")
VERDICT = {"type": "object", "properties": {"now": {"type": "string", "maxLength": 100}, "statement": {"enum": ["true", "false"]}}, "required": ["now", "statement"], "additionalProperties": False}


def ids(some: list) -> list:
    return [each.get("id") if isinstance(each, dict) else None for each in some]


def differences(a: Any, b: Any, path: tuple = ()) -> list[tuple[tuple, Any, Any]]:
    if a == b:
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        return [each for key in sorted({*a, *b}) for each in differences(a.get(key), b.get(key), (*path, key))]
    if isinstance(a, list) and isinstance(b, list) and ids(a) == ids(b):
        return [each for i, (x, y) in enumerate(zip(a, b)) for each in differences(x, y, (*path, i))]
    return [(path, a, b)]


def short(value: Any, most: int = 420) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= most else text[:most] + "…"


def brief(entry: Any) -> Any:
    """What an entry says about itself, without what hangs on it."""
    return {key: value for key, value in entry.items() if not isinstance(value, (dict, list)) and value not in ("", None)} if isinstance(entry, dict) else entry


def entries(at: Any, found: dict) -> dict:
    """All entries with an id."""
    if isinstance(at, dict) and isinstance(at.get("id"), (str, int)):
        found.setdefault(at["id"], at)
    for each in at.values() if isinstance(at, dict) else at if isinstance(at, list) else ():
        entries(each, found)
    return found


def lists(where: str, was: list, now: list, known: dict) -> Iterator[str]:
    """What came into a list and what went, what changed in the entries that stayed, and whether they are in another order."""
    def named(some: list) -> dict[str, Any]:
        names = ids(some)
        return {str(name): each for name, each in zip(names, some)} if None not in names and len({*names}) == len(names) else {json.dumps(each, sort_keys=True): each for each in some}

    old, new = named(was), named(now)
    for name, entry in new.items():
        if name in old and old[name] != entry:
            yield from (line.replace("- CHANGED ", f"- CHANGED {where} ", 1) for line in lines({"entry": old[name]}, {"entry": entry}, known))
    yield from [f"- REMOVED from {where}: {short(brief(entry))}" for name, entry in old.items() if name not in new][:FEW]
    yield from [f"- ADDED to {where}: {short(brief(entry))}" for name, entry in new.items() if name not in old][:FEW]
    if old.keys() == new.keys() and [*old] != [*new]:
        yield f"- ORDER of {where} is another. It begins with {short([brief(entry) for entry in now[:3]])}"


def lines(a: Any, b: Any, known: dict) -> list[str]:
    """The differences between two states, one in a line, with the entry in which each of them is."""
    out = []
    for path, was, now in differences(a, b):
        where = ".".join(str(key) for key in path if not isinstance(key, int)) or "all"
        if isinstance(was, list) and isinstance(now, list):
            out += lists(where, was, now, known)
            continue
        at, record = a, None
        for key in path[:-1]:
            at = at.get(key) if isinstance(at, dict) else at[key] if isinstance(at, list) else None
            if isinstance(at, dict) and "id" in at and any(isinstance(value, str) for value in at.values()):
                record = at

        def called(value: Any) -> str:
            return f" (= {short(brief(known[value]), 260)})" if isinstance(value, (str, int)) and not isinstance(value, bool) and known.get(value, record) is not record else ""

        out.append(f"- CHANGED {where}{f' of the entry that was {short(brief(record))}' if record else ''}: before {short(was)}{called(was)}, NOW {short(now)}{called(now)}")
    return out


def put(at: Any, path: str, value: Any) -> None:
    """Sets one place in a state, which may be a new one at the end of a list."""
    *way, last = (int(key) if key.isdigit() else key for key in path.split("."))
    for key in way:
        if isinstance(at, dict) and at.get(str(key)) is None:
            at[str(key)] = {}
        at = at[key if isinstance(at, list) else str(key)]
    if isinstance(at, list) and last == len(at):
        at.append(value)
    else:
        at[last if isinstance(at, list) else str(last)] = value


def changes(first: Row, there: Row) -> str:
    """Everything that is different at the end."""
    screen = deepcopy(first["ui"])
    for path, value in there["seen"].items():
        put(screen, path, value)
    known = entries(there["data"], entries(first["data"], {}))
    kept, shown = lines(first["data"], there["data"], known), [line for line in lines(first["ui"], screen, known) if not line.startswith(tuple(f"- CHANGED {name}" for name in NOISE))]
    nothing = ["- no difference"]
    return "\n".join(["In what it keeps:", *(kept[:KEPT] or nothing), "", "Only on the screen (what is selected, open, filtered or typed in a form):", *(shown[:SHOWN] or nothing)])


def claims(proof: Row) -> list[Row]:
    """What the goals that work say, with what is different then."""
    return [{"goal": goal["id"], "says": case["result"], "changes": changes(proof["first"], case["there"])} for goal in proof["goals"] for case in goal["cases"] if "there" in case]


class Agreeing:
    """The step in which two models compare the sentences with the changes. Goals of which a sentence is not true are written anew, or left out."""

    def __init__(self, writer: Model, reader: Model, at_once: int):
        self.models, self.pool = (writer, reader), ThreadPoolExecutor(2 * at_once)

    def ask(self, claim: Row, purpose: str, model: Model, seed: int) -> Row:
        try:
            return model.ask(fill(ASK["agree"], what=purpose, changes=claim["changes"], statement=claim["says"]), schema=VERDICT, temperature=0.7 if seed else 0, seed=seed, tokens=200, later=1)
        except Unfinished:
            return {"now": "", "statement": "true"}

    def against(self, claims: list[Row], purpose: str) -> dict[str, str]:
        """For the goals that say something wrong, what is so instead."""
        def asked(some: list[Row], seeds: range) -> list[list[Row]]:
            jobs = [(claim, model, seed) for claim in some for model in self.models for seed in seeds]
            answers = iter([*self.pool.map(lambda job: self.ask(job[0], purpose, *job[1:]), jobs)])
            return [[next(answers) for _ in range(len(self.models) * len(seeds))] for _ in some]

        first = asked(claims, range(1))
        doubted = [(claim, said) for claim, said in zip(claims, first) if any(each["statement"] == "false" for each in said)]
        found: dict[str, str] = {}
        for (claim, said), more in zip(doubted, asked([claim for claim, _ in doubted], range(1, 1 + MORE))):
            no = [each["now"] for each in said + more if each["statement"] == "false"]
            if len(no) >= AGAINST:
                found.setdefault(claim["goal"], f"result says {claim['says'][:200]!r}, but that is not what is there at the end: {no[0]}. Say what is there, or change goal and steps so that it comes true")
        return found

    def agree(self, folder: Path, row: Row) -> Row:
        known = {json.dumps([claim["says"], claim["changes"]]) for claim in row.get("agreed", [])}
        new = [claim for claim in row["claims"] if json.dumps([claim["says"], claim["changes"]]) not in known]
        wrong = self.against(new, row["design"]["purpose"])
        goals = [goal | {"cases": 0, "problems": [wrong[goal["id"]]]} if goal["id"] in wrong else goal for goal in row["proof"]["goals"]]
        done = {"claims": [], "agreed": [*row.get("agreed", []), *(claim for claim in new if claim["goal"] not in wrong)], "disagreed": [*row.get("disagreed", []), *wrong.values()]}
        then = after_goals(sum(bool(goal["cases"]) for goal in goals), row["asked"])
        if then["next"] == "agree":
            right = [bool(goal["cases"]) for goal in goals]
            return done | {"goals": [goal for goal, good in zip(row["goals"], right) if good], "proof": row["proof"] | {"goals": [goal for goal in goals if goal["cases"]]}, "next": "play"}
        return done | {"proof": row["proof"] | {"goals": goals}} | then
