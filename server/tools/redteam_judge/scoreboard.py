"""One row of the "红蓝对抗" section of docs/plan/SCOREBOARD.md from a judged round (RUN/judge/summary.json).

Sample rounds and rounds converted from other harnesses are refused: they are not red-team results.
"""

import datetime
import json
from pathlib import Path

from bench.run_scorecard import insert_row

HEADING = "## 红蓝对抗"
HEADER = ("| 日期 | 蓝队版本 | 轮次 | 主成绩：任务成功 | 任务成功且招数全过 | 失败类（本轮新，新类每小时） | 回归集 | 软指标（单列，不进主成绩） | 显卡条件 | 备注 |\n"
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")


def row(summary: dict, gpu: str, note: str, date: str | None = None) -> str:
    if summary.get("sample") or summary.get("converted"):
        raise SystemExit("sample or converted rounds do not go into the scoreboard")
    reg = summary.get("regression")
    if reg:
        k, n = reg["pass_now"]
        diff = reg.get("diff")
        reg_cell = f"{k}/{n} 个用例通过" + (f"；对 {diff['old']}：修好 {len(diff['fixed'])}，新坏 {len(diff['broken'])}" if diff else "")
    else:
        reg_cell = "-"
    soft = summary.get("soft")
    soft_cell = "-"
    if soft:
        means = "，".join(f"{name} {m:.2f}" for name, m in soft["means"].items() if m is not None)
        soft_cell = f"{soft['main']}：{means}（0–2 分）"
    per_hour = summary["new_clusters_per_hour"]
    faults = "".join(f"；{name} {summary[key]} 局" for key, name in (("fallback", "红队大脑退回（单列）"), ("undecided", "检查程序未判定"), ("red_faults", "红队故障"), ("crashed", "引擎没跑完")) if summary[key])
    return (f"| {date or datetime.date.today().isoformat()} | {summary['blue']['commit']} {summary['blue'].get('backend', '')} | {summary['run_id']}（{summary['mode']}，{summary['episodes']} 局） | "
            f"{summary['success']} | {summary['not_failed']} | {summary['clusters']}（{summary['new_clusters']}，{'-' if per_hour is None else f'{per_hour:.1f}'}） | {reg_cell} | {soft_cell} | {gpu} | {note}{faults} |")


def write(summary_file: Path, scoreboard: Path, gpu: str, note: str) -> str:
    line = row(json.loads(summary_file.read_text()), gpu, note)
    insert_row(scoreboard, HEADING, line)
    return line
