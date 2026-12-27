"""Puts the tasks whose reference worked into one list, for training or as an exam.

    python -m task_maker keep tasks.jsonl out.jsonl --played played.jsonl --exam en003 zh007

An exam task uses contents that no training task uses, and its request is not in the training tasks either. Of every length as many tasks
are kept as SHARES allows, and no request that sounds like one of our own practice or test tasks. Tasks in which the user speaks again are all kept.
"""

import json
import random
from collections import Counter
from pathlib import Path
from typing import Any

from closed_loop.tasks import TASKS
from closed_loop.tasks_world.core import tok
from task_pool import pool

from .model import READER, WRITER
from .tasks import Row

# The share of the tasks with up to so many steps.
SHARES = [(1, 0.2), (3, 0.4), (10, 0.35), (99, 0.05)]
CLOSE = 0.5
FIELDS = ("id", "use", "contents", "lang", "apps", "kinds", "steps", "start", "changes", "goal", "renamed", "way", "request", "lines", "sources")


def steps(actions: list[Row]) -> int:
    """How many actions a model needs for the same. It writes a drag as one action, which is three commands here."""
    kinds = [a["command"]["type"].split(".")[1] for a in actions]
    return len(kinds) - 2 * kinds.count("drag")


def sources(row: Row) -> list[Row]:
    """The models that wrote and checked the contents, the request and what is said later, listed as a session file lists them."""
    first = [row["id"].removesuffix(f"-{line['kind']}") for line in row.get("lines", [])]
    return [model | {"item": item} for item in (row["contents"], *first, row["id"]) for model in (WRITER, READER)]


def lines(row: Row, run: Row) -> Row:
    """The lines with the changes that the reference had done when each of them came."""
    out = []
    for n, line in enumerate(row.get("lines", [])):
        at_first = run["lines"][n - 1]["done"] if n else []
        held = next((a["done"] for a in reversed(run["actions"]) if a["heard"] == n and a["acts"] <= line["when"]["acts"]), at_first)
        out.append(line | {"when": line["when"] | {"done": held}})
    return {"lines": out} if out else {}


def length(row: Row) -> int:
    return next(i for i, (most, _) in enumerate(SHARES) if row["steps"] <= most)


def words(request: str, lang: str) -> set[Any]:
    w = tok(request).split()
    return {*zip(w, w[1:])} | ({*w} if lang == "en" else set())


def close(a: set[Any], b: set[Any]) -> bool:
    return len(a & b) > CLOSE * len(a | b)


def own() -> dict[str, list[set[Any]]]:
    """The requests of our own practice and test tasks."""
    out: dict[str, list[set[Any]]] = {"en": [], "zh": []}
    for t in TASKS.values():
        if t.spec in pool.goals() and pool.group(t.spec) != "familiar":
            out[t.lang].append(words(t.utterance, t.lang))
    return out


def chosen(rows: list[Row], rng: random.Random) -> list[Row]:
    """As many tasks as possible with the wanted share of every length. Only the longest ones may be fewer."""
    groups: list[list[Row]] = [[] for _ in SHARES]
    for row in rows:
        groups[length(row)].append(row)
    *usual, (_, most) = SHARES
    count = min(int(len(g) / share) for g, (_, share) in zip(groups, usual))
    return [r for g, (_, share) in zip(groups, SHARES) for r in rng.sample(g, min(len(g), round(count * share)))]


def keep(tasks: list[Path], played: list[Path], out: Path, exam: set[str], every_length: bool = False) -> None:
    read = lambda paths: [json.loads(line) for p in paths for line in p.read_text(encoding="utf-8").splitlines()]
    ran, held, lost = {r["id"]: r for r in read(played)}, own(), Counter[str]()
    rows: list[Row] = []
    said: set[str] = set()
    for row in sorted(read(tasks), key=lambda r: r["contents"] in exam):
        run = ran.get(row["id"])
        said_here = [row["request"], *(line["text"] for line in row.get("lines", []))]
        key = tok(" ".join(said_here))
        if run is None or run["problem"]:
            why = "the reference failed" if run else "not played"
        elif any(close(words(t, row["lang"]), x) for t in said_here for x in held[row["lang"]]):
            why = "like a practice or test task"
        elif row["contents"] in exam and not run["actions"]:
            why = "an exam that is passed by doing nothing"
        else:
            why = "said before" if key in said else ""
        if why:
            lost[why] += 1
            continue
        said.add(key)
        rows.append(row | lines(row, run) | {"steps": steps(run["actions"]), "use": "exam" if row["contents"] in exam else "training", "sources": sources(row)})
    rng = random.Random(len(rows))
    whole = [r for r in rows if every_length or "lines" in r]
    kept = whole + [r for use in ("training", "exam") for r in chosen([r for r in rows if r["use"] == use and r not in whole], rng)]
    out.write_text("".join(json.dumps({k: r[k] for k in FIELDS if k in r}, ensure_ascii=False) + "\n" for r in sorted(kept, key=lambda r: r["id"])), encoding="utf-8")
    print(f"{len(rows)} tasks can be used, left out: {dict(lost)}")
    for use in ("training", "exam"):
        some = [r for r in kept if r["use"] == use]
        print(f"{use}: {len(some)} tasks, {dict(Counter(r['lang'] for r in some))}, {len({r['contents'] for r in some})} sets of contents")
        for name, counts in (("steps", Counter(r["steps"] for r in some)), ("applications", Counter(a for r in some for a in r["apps"])), ("kinds", Counter(k for r in some for k in r["kinds"])), ("said later", Counter(line["kind"] for r in some for line in r.get("lines", [])))):
            print(f"  {name}: " + ", ".join(f"{k} {n}" for k, n in sorted(counts.items())))
