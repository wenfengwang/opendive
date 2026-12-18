"""Tables of S1 runs.

    python -m bench.s1_report DIR [DIR ...]

One row per condition and parameter set: runs, targets that appeared (the sample), hits, missed (their life ran out), still up when the time ran out, misclicks,
mean, median and 90th percentile reaction time over the hits, hits per minute, and for the closed loop where the time went.
"""

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

from .s1 import pct


def load(paths: list[str]) -> list[dict]:
    rows = []
    for path in paths:
        p = Path(path)
        for file in [p] if p.is_file() else sorted(p.glob("s1*.jsonl")):
            rows += [json.loads(line) for line in file.read_text().splitlines() if line]
    return rows


def params_key(p: dict) -> str:
    return f"{p['size']} px, {p['max_live']} at once, respawn {p['respawn']} ms, interval {p['interval']} ms, life {p['life']} ms, {p['duration']:g} s"


def ms(value: float | None) -> str:
    return "-" if value is None else f"{value:.0f}"


def table(rows: list[dict]) -> list[str]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["cond"], r["lang"], params_key(r["params"]))].append(r)
    out = ["| condition | lang | parameters | runs | targets (n) | hits | missed | up at the end | misclicks | mean ms | median ms | p90 ms | fastest ms | hits per minute |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for (cond, lang, params), g in sorted(groups.items()):
        reactions = [x for r in g for x in r["reactions_ms"]]
        targets, hits = sum(r["targets"] for r in g), sum(r["hits"] for r in g)
        minutes = sum(r["params"]["duration"] for r in g) / 60
        out.append(f"| {cond} | {lang} | {params} | {len(g)} | {targets} | {hits} | {sum(r['missed'] for r in g)} | {sum(r['open_at_end'] for r in g)} | {sum(r['misclicks'] for r in g)} | "
                   f"{ms(statistics.fmean(reactions) if reactions else None)} | {ms(statistics.median(reactions) if reactions else None)} | {ms(pct(reactions, 0.9))} | "
                   f"{ms(min(reactions) if reactions else None)} | {hits / minutes:.0f} |")
    return out


def breakdown_table(rows: list[dict]) -> list[str]:
    rows = [r for r in rows if r.get("breakdown")]
    if not rows:
        return []
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["cond"]].append(r)
    out = ["| condition | hits decomposed | appearance to decision frame ms | frame to command at the client ms | waiting in the client ms | input to the page ms | first command after the speech s |",
           "|---|---|---|---|---|---|---|"]
    for cond, g in sorted(groups.items()):
        cell = lambda key: ms(statistics.median([r["breakdown"][key] for r in g if key in r["breakdown"]])) if any(key in r["breakdown"] for r in g) else "-"
        first = [r["first_command_s"] for r in g if r.get("first_command_s") is not None]
        out.append(f"| {cond} | {sum(r['breakdown'].get('n', 0) for r in g)} | {cell('to_frame')} | {cell('decide')} | {cell('queue')} | {cell('input')} | {f'{statistics.median(first):.2f}' if first else '-'} |")
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("dirs", nargs="+")
    args = p.parse_args()
    rows = load(args.dirs)
    print("\n".join(table(rows)))
    extra = breakdown_table(rows)
    if extra:
        print("\nMedians per run, then the median over runs:\n")
        print("\n".join(extra))


if __name__ == "__main__":
    main()
