"""Summarizes eval_duplex.py output: rates with Wilson 95% intervals per set, language and kind.

    python summarize.py OUT_SUMMARY.json RUN.jsonl [RUN2.jsonl ...]     (prints a table; one column group per run)
"""

import json
import math
import sys
from collections import defaultdict
from pathlib import Path


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def fmt(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {100 * k / n:.1f}% [{100 * lo:.1f}, {100 * hi:.1f}]" if n else "-"


def group(row: dict) -> str:
    return f"{row['source']}|{row['lang']}|{row['kind']}"


def metrics(rows: list[dict]) -> dict:
    out: dict = {"n": len(rows)}
    responded = [r for r in rows if r["ready"]]
    out["responded"] = (len(responded), len(rows))
    out["valid"] = (sum(1 for r in rows if r["ready"] and not r["rejected"] and r["text"].strip()), len(rows))
    garbled = [r for r in rows if r["rejected"] or (r["text"].strip() and not r["ready"])]
    out["garbled"] = (len(garbled), len(rows))
    kind = rows[0]["kind"]
    if kind == "point":
        out["hit"] = (sum(1 for r in rows if r.get("hit")), len(rows))
        out["hit_given_response"] = (sum(1 for r in responded if r.get("hit")), len(responded))
        out["verb_ok_given_response"] = (sum(1 for r in responded if r.get("verb_ok")), len(responded))
        misses = [r["miss_px"] for r in responded if r.get("miss_px") is not None and not r.get("hit")]
        out["median_miss_px"] = sorted(misses)[len(misses) // 2] if misses else None
    elif kind == "text":
        out["exact"] = (sum(1 for r in rows if r.get("exact")), len(rows))
    elif kind == "silent":
        out["false_trigger"] = (len(responded), len(rows))
    delays = [r["answer_delay_s"] for r in responded if r["answer_delay_s"] is not None]
    out["median_answer_delay_s"] = sorted(delays)[len(delays) // 2] if delays else None
    units = [ms for r in rows for ms in r["unit_ms"]]
    out["median_prefill_ms"] = sorted(p for p, _ in units)[len(units) // 2]
    out["median_generate_ms"] = sorted(g for _, g in units)[len(units) // 2]
    return out


def summarize(path: str) -> dict:
    rows = [json.loads(line) for line in open(path)]
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[group(r)].append(r)
        if r["kind"] == "point":
            groups[f"ALL|{r['lang']}|point"].append(r)
            groups[f"ALL|*|point"].append(r)
    return {g: metrics(v) for g, v in sorted(groups.items())}


def main() -> None:
    out_path, runs = sys.argv[1], sys.argv[2:]
    result = {Path(r).stem: summarize(r) for r in runs}
    Path(out_path).write_text(json.dumps(result, indent=1, ensure_ascii=False))
    for run, groups in result.items():
        print(f"== {run}")
        for g, m in groups.items():
            parts = [f"n={m['n']}"]
            for key in ("responded", "valid", "garbled", "hit", "hit_given_response", "verb_ok_given_response", "exact", "false_trigger"):
                if key in m:
                    parts.append(f"{key} {fmt(*m[key])}")
            parts.append(f"miss_px~{m.get('median_miss_px')}")
            parts.append(f"delay~{m['median_answer_delay_s']}")
            print(f"{g:34s} " + "; ".join(parts))


if __name__ == "__main__":
    main()
