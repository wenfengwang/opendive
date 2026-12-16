"""Recomputes success and command grades of stored episodes with the current task definitions.

    python -m closed_loop.regrade SRC_DIR OUT_DIR

SRC_DIR holds episodes_*.jsonl and history/TASK_REP.json.gz as the worker wrote them; OUT_DIR gets episodes_0.jsonl with the same rows
regraded. Use it after a checker or the grading rules change, so every condition is judged by the same rules.
"""

import gzip
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .grade import Logged, grade
from .report import load
from .tasks import TASKS, Obs


def regrade(row: dict, history_file: Path) -> dict:
    task = TASKS[row["task"]]
    with gzip.open(history_file, "rt") as f:
        history = [(t, Obs(state, {k: tuple(v) for k, v in rects.items()}, t, vt)) for t, vt, state, rects in json.load(f)]
    commands = [Logged(c["id"], c["command"], c["captured"], c["received"], c["started"], c["finished"], c["gate"], c["status"], c["code"]) for c in row["commands"]]
    speech_end = row["speech_end"]
    result = grade(task, commands, history, speech_end, speech_end + row["duration_after_speech_s"])
    final = history[-1][1] if history else None
    done_at = next((t for t, o in history if t >= speech_end and task.done(o)), None)
    out = dict(row)
    out.update(success=bool(final is not None and task.done(final)), done_after_speech_s=None if done_at is None else done_at - speech_end, grade=result)
    out["commands"] = [{**old, "grade": c.grade, "reason": c.reason, "slow": c.slow, "repeat": c.repeat, "age_ms": c.age_ms} for old, c in zip(row["commands"], commands)]
    return out


def main() -> None:
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    rows = [regrade(r, src / "history" / f"{r['task']}_{r['rep']}.json.gz") for r in load(src)]
    with (out / "episodes_0.jsonl").open("w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    print(f"{len(rows)} episodes regraded")


if __name__ == "__main__":
    main()
