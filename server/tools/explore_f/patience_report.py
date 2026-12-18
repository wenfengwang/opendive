"""What the judge's patience changed: drafts the judge held that were released anyway, and requests that got no command at all.

    python3 -I patience_report.py [--replay DIR] [--loop PACKED.jsonl.gz ...]

`--replay`: the runs_METHOD.jsonl rows of replay.py; per method and scenario, runs with a held draft released by the patience,
runs with a click before the speech ended or where none was wanted, and the release time after the end of the speech. `--loop`: packed closed-loop episodes; per
condition, episodes without any command, episodes with a draft given up or released by the patience, and per task where
either happened, the success at the end.
"""

import argparse
import gzip
import json
import statistics
from collections import defaultdict
from pathlib import Path


def drafts(trace: list[dict]) -> list[dict]:
    return [t for t in trace if t.get("kind") == "draft"]


def released(trace: list[dict]) -> bool:
    return any(t["outcome"] == "committed" and t["judged"] == "unfinished" for t in drafts(trace))


def gave_up(trace: list[dict]) -> bool:
    return any(t["outcome"] in ("discarded: gave up", "gave up") for t in drafts(trace))


def replay(folder: Path) -> None:
    print("| method | scenario | runs | released by patience | early or unwanted click | release after speech end, p50 / max (s) |\n|---|---|---|---|---|---|")
    for path in sorted(folder.glob("runs_*.jsonl")):
        cells: dict[str, list[dict]] = defaultdict(list)
        for line in path.read_text().splitlines():
            row = json.loads(line)
            cells[row["scenario"]].append(row)
        for scenario, rows in cells.items():
            late = [r for r in rows if released(r["trace"])]
            times = [c["t"] - r["t_end"] for r in late for c in r["commands"][:1]]
            early = sum(any(c["t"] < r["t_end"] for c in r["commands"] if c["type"] == "computer.click") or (r["target"] is None and any(c["type"] == "computer.click" for c in r["commands"])) for r in rows)
            spread = f"{statistics.median(times):.2f} / {max(times):.2f}" if times else "-"
            print(f"| {path.stem.removeprefix('runs_')} | {scenario} | {len(rows)} | {len(late)} | {early} | {spread} |")


def loop(files: list[Path]) -> None:
    print("| condition | episodes | no command | given up | released by patience | success |\n|---|---|---|---|---|---|")
    tasks: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for file in files:
        with gzip.open(file, "rt") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        name = file.name.removesuffix(".jsonl.gz")
        for r in rows:
            tasks[r["task"]][name].append(r)
        print(f"| {name} | {len(rows)} | {sum(not r['commands'] for r in rows)} | {sum(gave_up(r['model_calls']) for r in rows)} | "
              f"{sum(released(r['model_calls']) for r in rows)} | {sum(r['success'] for r in rows)} |")
    print("\n| task | condition | episodes | no command | released by patience | success |\n|---|---|---|---|---|---|")
    for task, conds in sorted(tasks.items()):
        if not any(gave_up(r["model_calls"]) or released(r["model_calls"]) for rows in conds.values() for r in rows):
            continue
        for name, rows in conds.items():
            print(f"| {task} | {name} | {len(rows)} | {sum(not r['commands'] for r in rows)} | {sum(released(r['model_calls']) for r in rows)} | {sum(r['success'] for r in rows)} |")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--loop", type=Path, nargs="*", default=[])
    args = parser.parse_args()
    if args.replay:
        replay(args.replay)
    if args.loop:
        print()
        loop(args.loop)


if __name__ == "__main__":
    main()
