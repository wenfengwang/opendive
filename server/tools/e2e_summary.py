"""Summarizes the reports of e2e_bench.py: per case, how many runs clicked, how many first clicks hit the target, and the timings.

    python e2e_summary.py DIR [DIR ...]
"""

import json
import statistics
import sys
from pathlib import Path


def med(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else float("nan")


def main() -> None:
    for directory in [a for a in sys.argv[1:] if not a.startswith('--')]:
        reports: dict[str, list[dict]] = {}
        for path in sorted(Path(directory).glob("*.json")):
            report = json.loads(path.read_text())
            if "--exclusive" in sys.argv and not report.get("gpu_peers", {}).get("exclusive"):
                continue
            reports.setdefault(path.stem.rsplit("-", 1)[0], []).append(report)
        print(f"== {directory}" + (" (runs with no other GPU process)" if "--exclusive" in sys.argv else ""))
        totals = {"n": 0, "clicked": 0, "hit": 0}
        everything = {"latency": [], "age": [], "ground": [], "prefill": [], "generate": []}
        for name, runs in reports.items():
            first = []
            for r in runs:
                clicks = [c for c in r["commands"] if c["command"]["type"] == "computer.click"]
                first.append(clicks[0] if clicks else None)
            hits = sum(1 for c in first if c and c["hit_target"])
            clicked = sum(1 for c in first if c)
            latency = [r["first_ready_after_speech_end_ms"] for r, c in zip(runs, first) if c]
            ages = [c["frame_age_ms"] for c in first if c]
            ground = [g["ms"] for r in runs for g in r.get("grounding", [])]
            prefill = [t["prefill_ms"] for r in runs for t in r["timings"]]
            generate = [t["generate_ms"] for r in runs for t in r["timings"]]
            speaking = [t["generate_ms"] for r in runs for t in r["timings"] if not t["listened"]]
            n_commands = [len(r["commands"]) for r in runs]
            gates = [c["gate"] for r in runs for c in r["commands"]]
            errors = [c["capture_error_ms"] for r in runs for c in r["commands"] if c.get("capture_error_ms") is not None]
            print(f"  {name:14s} n={len(runs)} clicked={clicked} hit={hits}  first-command after speech end p50 {med(latency):6.0f} ms  frame age {med(ages):5.0f} ms"
                  f"  grounding p50 {med(ground):5.0f} ms (n={len(ground)})  unit prefill {med(prefill):4.0f} + generate {med(generate):4.0f} ms  skipped {sum(r['skipped_units'] for r in runs)}  commands/run {statistics.mean(n_commands):.1f}"
                  f"  admitted {sum(g == 'admitted' for g in gates)}/{len(gates)}  capture error p50 {med(errors):.0f} ms")
            everything["latency"] += latency
            everything["age"] += ages
            everything["ground"] += ground
            everything["prefill"] += prefill
            everything["generate"] += generate
            totals["n"] += len(runs)
            totals["clicked"] += clicked
            totals["hit"] += hits
        print(f"  TOTAL n={totals['n']} clicked={totals['clicked']} hit={totals['hit']} ({totals['hit'] / max(totals['n'], 1):.0%})"
              f"  first-command p50 {med(everything['latency']):.0f} ms  frame age p50 {med(everything['age']):.0f} ms  grounding p50 {med(everything['ground']):.0f} ms"
              f"  unit prefill p50 {med(everything['prefill']):.0f} + generate p50 {med(everything['generate']):.0f} ms")


if __name__ == "__main__":
    main()
