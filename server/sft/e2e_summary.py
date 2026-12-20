"""Click hits and first-command latency from tools/scenario.py `single` reports.

    python e2e_summary.py OUT.json REPORT.json [REPORT.json ...]       (file names: CONFIG_CASE.json)
"""

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from summarize import fmt


def main() -> None:
    out, files = sys.argv[1], sys.argv[2:]
    runs: dict[str, list[dict]] = defaultdict(list)
    for f in files:
        config, case = Path(f).stem.split("_", 1)
        for run in json.loads(Path(f).read_text())["runs"]:
            clicks = [c for c in run["commands"] if c["command"]["type"] == "computer.click"]
            hit = run["expect"]["hit"]
            end = run["speeches"][0]["end"]
            runs[config].append({
                "case": case, "answered": bool(clicks), "hit": bool(hit and hit[0]),
                "latency_s": clicks[0]["t"] - end if clicks else None,
                "prefill_ms": statistics.median([t["prefill_ms"] for t in run["timings"] if t["prefill_ms"]] or [0]),
                "generate_ms": statistics.median([t["generate_ms"] for t in run["timings"] if t["generate_ms"]] or [0]),
            })
    result = {}
    for config, rs in sorted(runs.items()):
        lat = sorted(r["latency_s"] for r in rs if r["latency_s"] is not None)
        result[config] = {
            "n": len(rs), "answered": fmt(sum(r["answered"] for r in rs), len(rs)), "first click inside the target": fmt(sum(r["hit"] for r in rs), len(rs)),
            "first click after speech end, median s": lat[len(lat) // 2] if lat else None,
            "median prefill ms": statistics.median(r["prefill_ms"] for r in rs), "median generate ms": statistics.median(r["generate_ms"] for r in rs),
            "per case": {c: fmt(sum(r["hit"] for r in rs if r["case"] == c), sum(1 for r in rs if r["case"] == c)) for c in sorted({r["case"] for r in rs})},
        }
        print(config, json.dumps(result[config]))
    Path(out).write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
