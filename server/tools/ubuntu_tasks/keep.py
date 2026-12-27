"""Puts the tasks of several runs into one list: no task twice, and none that is on a list of those to leave out."""

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .make import SHARES, bucket

LENGTHS = [f"up to {most}" if most < 99 else "more" for most, _ in SHARES]


def same(row: dict[str, Any]) -> tuple[Any, ...]:
    return row["contents"], json.dumps(row["changes"], sort_keys=True), row["begins"]


def keep(tasks: list[Path], out: Path, without: list[Path]) -> None:
    left_out = {line.split()[0] for p in without for line in p.read_text(encoding="utf-8").splitlines() if line.strip()}
    rows: dict[str, dict[str, Any]] = {}
    seen, lost = set(), Counter[str]()
    for line in (line for p in tasks for line in p.read_text(encoding="utf-8").splitlines()):
        row = json.loads(line)
        if row["id"] in left_out:
            lost["on a list"] += 1
        elif row["id"] in rows or same(row) in seen:
            lost["there already"] += 1
        else:
            rows[row["id"]] = row
            seen.add(same(row))
    # Another beginning of a task goes with the task.
    kept = [row for _, row in sorted(rows.items()) if not row["same_request"] or row["same_request"] in rows]
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in kept)
    out.write_text(text, encoding="utf-8")
    print(f"{len(kept)} tasks, sha256 {hashlib.sha256(text.encode()).hexdigest()}, left out: {dict(lost)}")
    for name, counts in (("programs", Counter(r["app"] for r in kept)), ("languages", Counter(r["lang"] for r in kept)), ("steps", Counter(LENGTHS[bucket(r["steps"])] for r in kept)), ("beginnings", Counter(r["begins"] for r in kept))):
        print(f"  {name}: " + ", ".join(f"{k} {n}" for k, n in counts.most_common()))
