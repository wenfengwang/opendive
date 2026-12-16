"""Shrinks the episode files of a condition into one gzip file the report can read.

    python -m closed_loop.pack SRC_DIR OUT.jsonl.gz

Keeps everything the tables use and the first 160 characters of each model answer; drops the per-unit timings.
"""

import gzip
import json
import sys
from pathlib import Path

from .report import load

COMMAND_KEYS = ("id", "command", "captured", "received", "started", "finished", "gate", "status", "code", "grade", "reason", "slow", "repeat", "age_ms", "capture_error_ms")


def compact(row: dict) -> dict:
    out = {k: v for k, v in row.items() if k not in ("unit_timings", "commands", "model_calls")}
    out["commands"] = [{k: c[k] for k in COMMAND_KEYS if k in c} for c in row["commands"]]
    out["model_calls"] = [{**{k: v for k, v in m.items() if k != "text"}, **({"text": m["text"][:160]} if "text" in m else {})} for m in row["model_calls"]]
    return out


def main() -> None:
    rows = load(Path(sys.argv[1]))
    with gzip.open(sys.argv[2], "wt") as f:
        for row in rows:
            f.write(json.dumps(compact(row), ensure_ascii=False, default=str) + "\n")
    print(f"{len(rows)} episodes -> {sys.argv[2]}")


if __name__ == "__main__":
    main()
