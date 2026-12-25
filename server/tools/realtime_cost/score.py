"""How many tasks were done, and whether two conditions differ by more than chance."""

import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from sd_server import eventlog

GAPS = (("typed-think", "typed"), ("typed", "typed-marked"), ("typed", "spoken"), ("spoken", "live"), ("typed", "live"), ("live", "live-trained"))
LENGTHS = ((1, "1 action"), (3, "2 or 3 actions"), (99, "4 or more actions"))
LOCKED = "ceiling1-"
NEAR_PIXELS = 20
DRAWS = 10_000

Run = dict[str, Any]


def too_early(path: Path) -> bool:
    """Whether the model acted before the user had said the whole request."""
    if not path.exists():
        return False
    log = eventlog.load(path)
    said, acts = [word["end"] for word in log.all("user.word") if word["line"] == "1"], log.all("action.requested")
    return bool(said and acts) and acts[0]["t"] < said[-1]


def load(folder: Path, reference: dict[str, int]) -> list[Run]:
    """Every finished run with its first decision."""
    found = []
    for path in sorted(folder.glob("*/result.json")):
        run = json.loads(path.read_text(encoding="utf-8"))
        answers = path.with_name("answers.jsonl")
        rows = [json.loads(line) for line in answers.read_text(encoding="utf-8").splitlines()] if answers.exists() else []
        read = [row for row in rows if "kind" in row]
        first = next((row for row in read if "useful" in row), {})
        found.append({
            **run, "language": run["task"][-2:], "length": next(name for most, name in LENGTHS if reference[run["task"]] <= most),
            "reached": run["success"] or any(row.get("done", False) for row in read),
            "stuck": max(Counter(row["action"] for row in read if row["kind"] == "action").values(), default=0) > 2,
            "first": first.get("useful", False), "off_by": None if first.get("useful", True) else first.get("off_by"),
            "wrong click": bool(first) and not first["useful"] and (first.get("action") or "").startswith('{"CLICK"'),
            "kinds": Counter(row["kind"] for row in read), "several": sum(row["written"] > 1 for row in read),
            "repaired": sum(row["kind"] in ("action", "finish") and not row["exact"] for row in read), "late": [row["late"] for row in rows if "late" in row],
            "early": too_early(path.with_name(f"{path.parent.name}.jsonl")),
        })
    return found


def interval(runs: Sequence[Run], value: Callable[[Run], float], least: float = 0) -> dict[str, Any]:
    """The mean with its 95% interval. The two languages of a task are alike, so whole kinds of tasks are drawn again."""
    kinds = defaultdict(list)
    for run in runs:
        kinds[re.sub(r"[-_](en|zh)$", "", run["task"])].append(value(run))
    sums, sizes = np.array([(sum(values), len(values)) for values in kinds.values()], float).T
    drawn = np.random.default_rng(0).integers(len(kinds), size=(DRAWS, len(kinds)))
    low, high = np.quantile(sums[drawn].sum(1) / sizes[drawn].sum(1), (0.025, 0.975))
    if len({*(sums / sizes)}) == 1:
        # Drawing equal values again always gives the same. This many kinds can still differ without one having shown up.
        unseen = 1 - 0.025 ** (1 / len(kinds))
        low, high = max(low - unseen, least), min(high + unseen, 1)
    return {"mean": round(sums.sum() / sizes.sum(), 3), "from": round(low, 3), "to": round(high, 3), "tasks": len(runs)}


def summary(runs: Sequence[Run]) -> dict[str, Any]:
    replies, late = sum((run["kinds"] for run in runs), Counter()), [value for run in runs for value in run["late"]]
    groups = {key: {name: f"{sum(r['success'] for r in part)} of {len(part)}" for name in sorted({run[key] for run in runs}) if (part := [r for r in runs if r[key] == name])}
              for key in ("language", "length")}
    clicks = [run["off_by"] for run in runs if run["wrong click"]]
    return {
        "done": interval(runs, lambda run: run["success"]), "done at some point": interval(runs, lambda run: run["reached"]), **groups, "first action right": interval(runs, lambda run: run["first"]),
        "wrong first clicks": len(clicks), f"of them within {NEAR_PIXELS} pixels": sum(value is not None and value <= NEAR_PIXELS for value in clicks),
        "the same action three times or more": sum(run["stuck"] for run in runs),
        "stopped by": dict(Counter(run["stop"] for run in runs).most_common()), "actions": sum(run["actions"] for run in runs),
        "answers": dict(replies.most_common()), "with several actions": sum(run["several"] for run in runs), "in another form": sum(run["repaired"] for run in runs),
        **({"acted before the user had finished": sum(run["early"] for run in runs), "seconds late": {name: round(float(np.quantile(late, q)), 2) for name, q in (("median", 0.5), ("95%", 0.95), ("most", 1))}} if late else {}),
    }


def gap(before: Sequence[Run], after: Sequence[Run], key: str) -> dict[str, Any]:
    """The mean change over the tasks that both conditions ran."""
    second = {run["task"]: run[key] for run in after}
    return interval([run for run in before if run["task"] in second], lambda run: second[run["task"]] - float(run[key]), least=-1)


def report(runs: Sequence[Run]) -> dict[str, Any]:
    by_condition = defaultdict(list)
    for run in runs:
        by_condition[run["condition"]].append(run)
    pool = {name: [run for run in found if not run["task"].startswith(LOCKED)] for name, found in by_condition.items()}
    locked = {name: [run for run in found if run["task"].startswith(LOCKED)] for name, found in by_condition.items()}
    return {
        "tasks": {name: summary(found) for name, found in pool.items() if found},
        "gaps": {f"{a} to {b}": {"done": gap(pool[a], pool[b], "success"), "first action right": gap(pool[a], pool[b], "first")}
                 for a, b in GAPS if pool.get(a) and pool.get(b)},
        "locked tasks": {name: f"{sum(run['success'] for run in found)} of {len(found)}" for name, found in locked.items() if found},
    }
