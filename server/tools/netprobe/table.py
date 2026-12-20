"""Markdown table of probe results: python3 -I table.py RESULT.json..."""

import json
import sys


def ms(spread: dict, key: str) -> str:
    return "-" if not spread.get("n") else f"{spread[key]:.0f}"


print("| Condition | Time to data channel open (ms) | Video latency median/p95 (ms) | Video stalls >1 s | Total stall time (s) "
      "| Wrong frames (seconds shown) | Audio gaps (s) | Audio latency median/p95 (ms) | Command round trip median/p95/max (ms) | Commands >1 s late/sent |")
print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
for path in sys.argv[1:]:
    run = json.load(open(path))
    for s in run["summary"]["sessions"]:
        v, a, c = s["video"], s["audio"], s["commands"]
        print(f"| {run['label']} | {(s.get('signaling_ms') or {}).get('to_open', '-')} "
              f"| {ms(v['latency'], 'p50_ms')}/{ms(v['latency'], 'p95_ms')} | {v['stalls_over_1s']} | {v['stalled_s']} "
              f"| {v['wrong_frames']} ({v['wrong_shown_s']}) | {a['hole_s']} | {ms(a['latency'], 'p50_ms')}/{ms(a['latency'], 'p95_ms')} "
              f"| {ms(c['round_trip'], 'p50_ms')}/{ms(c['round_trip'], 'p95_ms')}/{ms(c['round_trip'], 'max_ms')} | {c['delivered_over_1s_late']}/{c['sent']} |")
