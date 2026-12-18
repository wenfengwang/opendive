"""Markdown table of probe results: python3 -I table.py RESULT.json..."""

import json
import sys


def ms(spread: dict, key: str) -> str:
    return "-" if not spread.get("n") else f"{spread[key]:.0f}"


print("| 条件 | 建连到数据通道（毫秒） | 视频时延 中位/95%（毫秒） | 视频卡顿>1秒 次数 | 卡顿总时长（秒） | 错帧 个数（显示秒数） | 音频空洞（秒） | 音频时延 中位/95%（毫秒） | 指令往返 中位/95%/最大（毫秒） | 晚到>1秒的指令 |")
print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
for path in sys.argv[1:]:
    run = json.load(open(path))
    for s in run["summary"]["sessions"]:
        v, a, c = s["video"], s["audio"], s["commands"]
        print(f"| {run['label']} | {(s.get('signaling_ms') or {}).get('to_open', '-')} "
              f"| {ms(v['latency'], 'p50_ms')}/{ms(v['latency'], 'p95_ms')} | {v['stalls_over_1s']} | {v['stalled_s']} "
              f"| {v['wrong_frames']}（{v['wrong_shown_s']}） | {a['hole_s']} | {ms(a['latency'], 'p50_ms')}/{ms(a['latency'], 'p95_ms')} "
              f"| {ms(c['round_trip'], 'p50_ms')}/{ms(c['round_trip'], 'p95_ms')}/{ms(c['round_trip'], 'max_ms')} | {c['delivered_over_1s_late']}/{c['sent']} |")
