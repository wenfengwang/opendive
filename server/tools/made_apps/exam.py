"""Draws an exam from the applications that no training shows. `python -m realtime_cost run --apps` reads the list.

Every task was carried out in its application before, from the same screen, and no goal of an application comes twice.
"""

import json
import random
from collections import Counter
from pathlib import Path

from sd_server.native.format import action_to_json

from .page import page
from .sessions import LENGTHS, action, length, listed
from .steps import USABLE, Row, last

# What the first step has to be how often. All others are "other".
FIRST = {"scroll": 5, "dropdown": 5, "slider": 3, "date or page": 4, "tab or sidebar": 4, "table cell": 4, "named": 5, "other": 4}
SAME = {"button": "named", "switch": "named"}
SHARES = {"first": FIRST, "length": {name: 1 for _, name in LENGTHS[:3]}, "lang": {"en": 1, "zh": 1}, "look": {True: 1, False: 5}}
CROWDED = 0.25
REPORT = '<script src="/static/made.js"></script>\n</body>'


def named(task: Row) -> str:
    return f"{task['id']}v{task['version']}" if "version" in task else task["id"]


def way(task: Row) -> list[Row]:
    return [action_to_json(action(line)) for line in task["log"] if line.get("slip") in (None, "astray", "early")]


def tasks(root: Path, only: set[str] | None) -> list[Row]:
    found = []
    for app in sorted(path.parent for path in root.glob("*/steps")):
        row = last(app)
        if row["next"] not in USABLE or row["design"]["use"] != "exam":
            continue
        said = {task["id"]: task for task in row["said"] if "request" in task}
        for name in ("tasks", "versions"):
            for task in listed(app / "play" / f"{name}.jsonl") if (app / "play" / f"{name}.jsonl").exists() else ():
                title = named(task)
                if task["id"] in said and length(task["inputs"]) in SHARES["length"] and task.get("first") and (only is None or title in only):
                    kind = SAME.get(task["first"], task["first"])
                    found.append({
                        "id": title, "use": "exam", "app": app.name[:5], "page": app.name, "lang": said[task["id"]]["lang"], "app language": row["design"]["language"], "request": said[task["id"]]["request"], "steps": task["inputs"],
                        "length": length(task["inputs"]), "first": kind if kind in FIRST else "other", "look": task["look"], "goals": [goal for goal, _ in task["goals"]], "asked": task["asked"], "screen": row["design"]["screen"],
                        "start": task["start"], "wanted": task["wanted"], "way": way(task),
                    })
    return found


def draw(rows: list[Row], count: int, seed: int) -> list[Row]:
    """Takes the task next of whose kinds the most is lacking, from applications that have few so far."""
    rows = random.Random(seed).sample(rows, len(rows))
    aims = {(name, value): count * share / sum(shares.values()) for name, shares in SHARES.items() for value, share in shares.items()}
    got, apps, goals, chosen = Counter(), Counter(), set(), []
    while len(chosen) < count:
        left = [row for row in rows if not goals & {(row["app"], goal) for goal in row["goals"]}]
        if not left:
            break
        best = max(left, key=lambda row: sum(1 - got[name, row[name]] / aims[name, row[name]] for name in SHARES) - CROWDED * apps[row["app"]])
        chosen.append(best)
        got.update((name, best[name]) for name in SHARES)
        apps[best["app"]] += 1
        goals |= {(best["app"], goal) for goal in best["goals"]}
    return sorted(chosen, key=lambda row: row["id"])


def pairs(rows: list[Row], absent: list[Path], count: int, seed: int) -> list[Row]:
    """Tasks that can be done, each followed by the same request, in the same recording, where the thing that it is about is missing (absent.py)."""
    known = {(row["page"], row["id"]): row for row in rows}
    found = [(known[key], gone) for root in absent for path in sorted(root.glob("*/play/absent.jsonl")) for gone in listed(path) if (key := (path.parts[-3], named(gone))) in known]
    chosen = []
    for number, (row, gone) in enumerate(sorted(random.Random(seed).sample(found, min(count, len(found))), key=lambda each: each[0]["id"]), 1):
        pair = {"pair": f"pair-{number:02d}"}
        missing = {"id": f"{row['id']}x", "clip": row["id"], "absent": gone["absent"], "start": gone["start"], "wanted": gone["wanted"], "steps": gone["inputs"], "way": way(gone)}
        chosen += [row | pair, row | pair | missing]
    return chosen


def write(roots: list[Path], icons: Path, out: Path, count: int, seed: int, only: set[str] | None, absent: list[Path]) -> Counter:
    """The list, a page for each application in it, and the requests for voices.speak."""
    rows = [task for root in roots for task in tasks(root, only)]
    chosen = pairs(rows, absent, count, seed) if absent else draw(rows, count, seed)
    (out / "pages").mkdir(parents=True)
    for name in {task["page"] for task in chosen}:
        row = last(next(root / name for root in roots if (root / name).exists()))
        known = json.loads((icons / f"{row['design']['icons']}.json").read_text(encoding="utf-8"))["icons"]
        (out / "pages" / f"{name}.html").write_text(page(row["css"], row["js"], row["design"], known).replace("</body>", REPORT), encoding="utf-8")
    lines = [{"id": task["id"], "lang": task["lang"], "split": "test", "seed": random.Random(f"{seed}/{task['id']}").randrange(2**31), "text": task["request"]} for task in chosen if "clip" not in task]
    for name, rows in (("exam", chosen), ("speech", lines)):
        (out / f"{name}.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    return Counter(f"{name}: {task[name]}" for task in chosen for name in SHARES) + Counter({"applications": len({task["app"] for task in chosen})})
