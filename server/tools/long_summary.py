"""Prints what a long-session report from scenario.py shows: answers per utterance, unit time per 30 units, memory and context cache growth.

    python long_summary.py REPORT.json
"""

import json
import statistics
import sys


def main() -> None:
    for run in json.load(open(sys.argv[1]))["runs"]:
        timings = run["timings"]
        print(f"units {len(timings)}  skipped {run['skipped_units']}  other GPU process seen in {run['gpu_peers']['foreign_samples']} of {run['gpu_peers']['samples']} samples  audio cache resets {len(run['warnings'])}")
        for o in run["outcomes"]:
            latency = "-" if o["latency_s"] is None else f"{o['latency_s']:.1f}s"
            print(f"  t={o['at']:>3} {o['kind']:6s} answered={o['answered']!s:5} hit={o['hit']} after speech end {latency}")
        print(f"  stray commands: {len(run['stray_commands'])}")
        for lo in range(0, len(timings), 30):
            window = timings[lo:lo + 30]
            print(f"  units {lo:3d}-{lo + len(window) - 1:3d}  prefill p50 {statistics.median(t['prefill_ms'] for t in window):4.0f} ms  generate p50 {statistics.median(t['generate_ms'] for t in window):3.0f} ms  max behind {max(t['behind'] for t in window):.2f} s")
        memory = run["memory"]
        print(f"  GPU memory in torch {memory[0]['mem_gb']:.2f} -> {memory[-1]['mem_gb']:.2f} GB; context cache {memory[0]['cache_tokens']} -> {memory[-1]['cache_tokens']} tokens (max {max(m['cache_tokens'] for m in memory)})")


if __name__ == "__main__":
    main()
