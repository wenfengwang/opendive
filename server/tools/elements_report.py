"""Hit rates with Wilson 95% intervals from elements_bench.py outputs, per condition, set and group.

    python elements_report.py C0.jsonl C1.jsonl [...] [--ids ids.txt]

Trials of one target are not independent, so the overall line of each condition also has a 95% interval from a
bootstrap over targets (`cluster`).
"""

import argparse
import json
import math
import random
from pathlib import Path


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - r) / d, (c + r) / d)


def cluster(rows: list[dict], rounds: int = 2000) -> tuple[float, float]:
    by: dict[str, list[bool]] = {}
    for r in rows:
        by.setdefault(r["id"], []).append(r["hit"])
    keys = list(by)
    rng = random.Random(0)
    rates = []
    for _ in range(rounds):
        pick = [by[rng.choice(keys)] for _ in keys]
        rates.append(sum(sum(h) for h in pick) / sum(len(h) for h in pick))
    rates.sort()
    return rates[int(rounds * 0.025)], rates[int(rounds * 0.975)]


def line(label: str, rows: list[dict], with_cluster: bool = False) -> str:
    if not rows:
        return f"  {label:30s} n=0"
    k = sum(r["hit"] for r in rows)
    lo, hi = wilson(k, len(rows))
    text = f"  {label:30s} n={len(rows):4d} targets={len({r['id'] for r in rows}):3d} hit {k:4d} = {k / len(rows):6.1%}  Wilson95 [{lo:5.1%}, {hi:5.1%}]"
    if with_cluster:
        clo, chi = cluster(rows)
        text += f"  cluster95 [{clo:5.1%}, {chi:5.1%}]"
    none = sum(r["status"] == "none" for r in rows)
    bad = sum(r["status"] == "bad_id" for r in rows)
    nomatch = sum(r["status"] == "no_match" for r in rows)
    return text + f"  no-command {none}  bad-id {bad}  no-match {nomatch}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--ids")
    args = ap.parse_args()
    wanted = set(Path(args.ids).read_text().split()) if args.ids else None
    for path in args.files:
        rows = [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
        if wanted:
            rows = [r for r in rows if r["id"] in wanted]
        print(f"== {path}")
        print(line("ALL", rows, True))
        for s in sorted({r["set"] for r in rows}):
            print(line(s, [r for r in rows if r["set"] == s], True))
        for g in sorted({(r["set"], r["group"]) for r in rows}):
            print(line("  " + "/".join(g), [r for r in rows if (r["set"], r["group"]) == g]))


if __name__ == "__main__":
    main()
