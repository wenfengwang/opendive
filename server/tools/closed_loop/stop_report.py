"""Compares conditions of the closed loop on what matters for stopping.

    python -m closed_loop.stop_report RES_DIR COND... [--ref COND] [--tiers]

Every column is computed from the episode rows: success at the end, done at some point (the checker saw the finished state after the speech),
commands applied after the task was first done, duration, the first command's delay, and what the stop policy decided
(a decision is wrong when its verdict disagrees with the checker's reading of the application at the moment of the decision).
"""

import argparse
import json
import math
import statistics
from pathlib import Path

from .report import load


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (c - h) / d, (c + h) / d


def cell(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {100 * k / n:.0f}% [{100 * lo:.0f}%, {100 * hi:.0f}%]" if n else "0/0"


def mcnemar(a_only: int, b_only: int) -> float:
    n = a_only + b_only
    if n == 0:
        return 1.0
    k = min(a_only, b_only)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2**n)


def extra_commands(row: dict) -> int:
    if row["done_after_speech_s"] is None:
        return 0
    done = row["speech_end"] + row["done_after_speech_s"]
    return sum(1 for c in row["commands"] if c["status"] != "skipped" and c["started"] is not None and c["started"] >= done)


def first_delay(row: dict) -> float | None:
    times = [c["received"] - row["speech_end"] for c in row["commands"]]
    return min(times) if times else None


def last_command(row: dict) -> float | None:
    times = [c["finished"] - row["speech_end"] for c in row["commands"] if c["finished"] is not None]
    return max(times) if times else None


def decisions(row: dict) -> list[dict]:
    return [m for m in row["model_calls"] if m.get("kind") in ("stop", "vet")]


def summary(rows: list[dict]) -> dict:
    n = len(rows)
    stops = [d for r in rows for d in decisions(r) if d["kind"] == "stop" and not d["wait"]]
    ended = [d for d in stops if d["stop"]]
    held = [d for d in stops if not d["stop"]]
    vets = [d for r in rows for d in decisions(r) if d["kind"] == "vet"]
    dropped = [d for d in vets if d["dropped"]]
    delays = [x for x in map(first_delay, rows) if x is not None]
    return {
        "n": n,
        "success": sum(r["success"] for r in rows),
        "ever": sum(r["done_after_speech_s"] is not None for r in rows),
        "lost": sum(r["done_after_speech_s"] is not None and not r["success"] for r in rows),
        "extra": sum(extra_commands(r) for r in rows),
        "extra_eps": sum(extra_commands(r) > 0 for r in rows),
        "commands": sum(r["n_commands"] for r in rows),
        "duration": statistics.median(r["duration_after_speech_s"] for r in rows),
        "to_done": statistics.median([r["done_after_speech_s"] for r in rows if r["done_after_speech_s"] is not None] or [float("nan")]),
        "last": statistics.mean(x for x in map(last_command, rows) if x is not None),
        "first": statistics.median(delays) if delays else float("nan"),
        "stops": len(ended),
        "false_stops": sum(not d["done_at_t"] for d in ended),
        "continues": len(held),
        "missed_stops": sum(d["done_at_t"] for d in held),
        "vets": len(vets),
        "dropped": len(dropped),
        "false_drops": sum(not d["done_at_t"] for d in dropped),
        "stop_eps": sum(any(d["stop"] for d in decisions(r) if d["kind"] == "stop" and not d["wait"]) for r in rows),
        "false_stop_eps": sum(any(d["stop"] and not d["done_at_t"] for d in decisions(r) if d["kind"] == "stop" and not d["wait"]) and r["done_after_speech_s"] is None for r in rows),
        "judge_ms": statistics.median([d["ms"] for r in rows for d in decisions(r) if d["kind"] == "stop" and not d["wait"]] or [float("nan")]),
    }


def table(conds: dict[str, list[dict]], ref: str | None) -> str:
    out = ["| Condition | Episodes | Success at the end | Done at some point | Done then lost | Commands after done (episodes with any) | Commands / episode | Mean time of the last command after the request (s) | Median first command (s) |",
           "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for name, rows in conds.items():
        s = summary(rows)
        out.append(f"| {name} | {s['n']} | {cell(s['success'], s['n'])} | {cell(s['ever'], s['n'])} | {cell(s['lost'], s['ever'])} | {s['extra']} in {s['extra_eps']}/{s['n']} | {s['commands'] / s['n']:.1f} | {s['last']:.1f} | {s['first']:.2f} |")
    out += ["", "| Condition | Stop decisions | Wrong stops (task not done at that moment) | Episodes that were stopped and never done | Continue decisions | Missed stops (task already done) | Answers vetted | Dropped | Dropped while not done | Median policy call (ms) |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for name, rows in conds.items():
        s = summary(rows)
        if s["stops"] + s["continues"] + s["vets"] == 0:
            continue
        out.append(f"| {name} | {s['stops']} in {s['stop_eps']} episodes | {cell(s['false_stops'], s['stops'])} | {s['false_stop_eps']} | {s['continues']} | {cell(s['missed_stops'], s['continues'])} | {s['vets']} | {s['dropped']} | {cell(s['false_drops'], s['dropped'])} | {s['judge_ms']:.0f} |")
    if ref and ref in conds:
        out += ["", f"Paired against `{ref}` (same task and repetition):", "", "| Condition | Pairs | Success only here | Success only in the reference | McNemar p | Done at some point only here | only in the reference | p |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        base = {(r["task"], r["rep"]): r for r in conds[ref]}
        for name, rows in conds.items():
            if name == ref:
                continue
            pairs = [(r, base[(r["task"], r["rep"])]) for r in rows if (r["task"], r["rep"]) in base]
            a = sum(x["success"] and not y["success"] for x, y in pairs)
            b = sum(y["success"] and not x["success"] for x, y in pairs)
            c = sum(x["done_after_speech_s"] is not None and y["done_after_speech_s"] is None for x, y in pairs)
            d = sum(y["done_after_speech_s"] is not None and x["done_after_speech_s"] is None for x, y in pairs)
            out.append(f"| {name} | {len(pairs)} | {a} | {b} | {mcnemar(a, b):.3f} | {c} | {d} | {mcnemar(c, d):.3f} |")
    return "\n".join(out)


def by_tier(conds: dict[str, list[dict]]) -> str:
    tiers = ["single", "multi", "scroll", "dynamic"]
    out = ["| Condition | " + " | ".join(f"{t}: success / done at some point" for t in tiers) + " |", "| --- | " + " | ".join("---" for _ in tiers) + " |"]
    for name, rows in conds.items():
        cells = []
        for t in tiers:
            part = [r for r in rows if r["tier"] == t]
            cells.append(f"{cell(sum(r['success'] for r in part), len(part))} / {sum(r['done_after_speech_s'] is not None for r in part)}")
        out.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def by_task(conds: dict[str, list[dict]]) -> str:
    tasks = sorted({r["task"] for rows in conds.values() for r in rows})
    out = ["| Task | " + " | ".join(conds) + " |", "| --- | " + " | ".join("---" for _ in conds) + " |"]
    for task in tasks:
        cells = []
        for rows in conds.values():
            part = [r for r in rows if r["task"] == task]
            cells.append(f"{sum(r['success'] for r in part)}/{len(part)} ({sum(r['done_after_speech_s'] is not None for r in part)})")
        out.append(f"| {task} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("root")
    p.add_argument("conds", nargs="+")
    p.add_argument("--ref")
    p.add_argument("--tiers", action="store_true")
    p.add_argument("--tasks", action="store_true")
    args = p.parse_args()
    conds = {c: load(next(p for p in (Path(args.root) / c, Path(args.root) / f"{c}.jsonl.gz") if p.exists())) for c in args.conds}
    print(table(conds, args.ref))
    if args.tiers:
        print("\n" + by_tier(conds))
    if args.tasks:
        print("\nsuccess at the end (done at some point)\n\n" + by_task(conds))


if __name__ == "__main__":
    main()
