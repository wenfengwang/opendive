"""One row of the "Red team vs. blue team" section of docs/plan/SCOREBOARD.md from a judged round (RUN/judge/summary.json).

Sample rounds and rounds converted from other harnesses are refused: they are not red-team results.
"""

import datetime
import json
from pathlib import Path

from bench.run_scorecard import insert_row

HEADING = "## Red team vs. blue team"
HEADER = ("| Date | Blue build | Round | Primary: task success | Task success and all tactics passed | Failure types (new this round, new types/hour) | Regression set | Soft metrics (separate from the primary score) | GPU conditions | Notes |\n"
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")


def row(summary: dict, gpu: str, note: str, date: str | None = None) -> str:
    if summary.get("sample") or summary.get("converted"):
        raise SystemExit("sample or converted rounds do not go into the scoreboard")
    reg = summary.get("regression")
    if reg:
        k, n = reg["pass_now"]
        diff = reg.get("diff")
        reg_cell = f"{k}/{n} cases passed" + (f"; vs. {diff['old']}: {len(diff['fixed'])} fixed, {len(diff['broken'])} newly failing" if diff else "")
    else:
        reg_cell = "-"
    soft = summary.get("soft")
    soft_cell = "-"
    if soft:
        means = ", ".join(f"{name} {m:.2f}" for name, m in soft["means"].items() if m is not None)
        soft_cell = f"{soft['main']}: {means} (0–2 scale)"
    per_hour = summary["new_clusters_per_hour"]
    faults = "".join(f"; {name}: {summary[key]}" for key, name in (("fallback", "episodes with a fallback red model (reported separately)"), ("undecided", "episodes the checker left undecided"),
                                                               ("red_faults", "red team faults"), ("crashed", "episodes the engine did not finish")) if summary[key])
    return (f"| {date or datetime.date.today().isoformat()} | {summary['blue']['commit']} {summary['blue'].get('backend', '')} | {summary['run_id']} ({summary['mode']}, {summary['episodes']} episodes) | "
            f"{summary['success']} | {summary['not_failed']} | {summary['clusters']} ({summary['new_clusters']}, {'-' if per_hour is None else f'{per_hour:.1f}'}) | {reg_cell} | {soft_cell} | {gpu} | {note}{faults} |")


def write(summary_file: Path, scoreboard: Path, gpu: str, note: str) -> str:
    line = row(json.loads(summary_file.read_text()), gpu, note)
    insert_row(scoreboard, HEADING, line)
    return line
