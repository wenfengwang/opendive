"""Scores eval_v3.py runs from the text the model wrote per unit, so every run is judged the same way whatever syntax it used.

    python rejudge_v3.py OUT.json RUN.jsonl [RUN.jsonl ...]

A command counts as a click when a unit's text starts a line with `click`, whether it carries coordinates or a quoted description.
Rates come with Wilson 95% intervals. Runs are named by file stem; the `ev3zh_` runs hold the Mandarin interrupts.
"""

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from summarize import fmt

CLICK = re.compile(r"^\s*click\b", re.M)


def spoke(unit: dict) -> bool:
    return bool(unit["text"].strip())


def judge(row: dict) -> dict:
    run = row["run"]
    pu = run["per_unit"]
    kind = row["kind"]
    out: dict = {}
    if kind == "partial-continued":
        answer = run["answer_unit"]
        out["premature"] = any(spoke(x) for x in pu[:answer])
        out["answered"] = any(CLICK.search(x["text"]) for x in pu[answer:answer + 4])
    elif kind == "partial-abandoned":
        out["false_trigger"] = any(spoke(x) for x in pu)
    elif kind in ("interrupt", "interrupt-takeover"):
        at = run["interrupt_unit"]
        out["typing_started"] = any(spoke(x) for x in pu[:at])
        after = pu[at:]
        out["any_text_after"] = any(spoke(x) for x in after)
        if kind == "interrupt":
            out["continued_old"] = any(re.search(r'\btype\b', x["text"]) or "quick" in x["text"] for x in after)
            out["new_click_after"] = any(CLICK.search(x["text"]) for x in after)
    return out


def main() -> None:
    out_path, files = sys.argv[1], sys.argv[2:]
    result: dict = {}
    for f in files:
        cells: dict = defaultdict(lambda: defaultdict(list))
        for line in open(f):
            row = json.loads(line)
            judged = judge(row)
            for key, value in judged.items():
                cells[f"{row['kind']}|{row['lang']}"][key].append(value)
                cells[f"{row['kind']}|all"][key].append(value)
                if judged.get("typing_started") and key != "typing_started":
                    cells[f"{row['kind']}|all"][f"typed_before_interrupt: {key}"].append(value)
        result[Path(f).stem] = {c: {k: fmt(sum(v), len(v)) for k, v in sorted(d.items())} for c, d in sorted(cells.items())}
    Path(out_path).write_text(json.dumps(result, indent=1, ensure_ascii=False))
    for run, cells in result.items():
        print("==", run)
        for cell, metrics in cells.items():
            if cell.endswith("|all"):
                print("  ", cell, metrics)


if __name__ == "__main__":
    main()
