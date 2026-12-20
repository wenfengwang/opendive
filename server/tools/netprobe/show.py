"""One line per session of a probe result: python3 -I show.py RESULT.json"""

import json
import sys


def ms(spread: dict, key: str = "p50_ms") -> str:
    return "-" if not spread.get("n") else f"{spread[key]:.0f}"


run = json.load(open(sys.argv[1]))
summary = run["summary"]
print(f"{run['label']}: {len(summary['sessions'])} session(s), recovery {summary['recovery_s']} s, longest video gap {summary['longest_video_gap_s']} s")
for s in summary["sessions"]:
    sig, v, a, c = s.get("signaling_ms", {}), s["video"], s["audio"], s["commands"]
    print(f"  signaling post {sig.get('post')} open {sig.get('to_open')} ms | rtcp rtt {ms(s['rtcp_rtt'])} ms"
          f" | video {v['decoded']}/{v['made']} lat {ms(v['latency'])}/{ms(v['latency'], 'p95_ms')} ms stalls>1s {v['stalls_over_1s']}"
          f" stalled {v['stalled_s']} s wrong {v['wrong_frames']} ({v['wrong_shown_s']} s)"
          f" | audio holes {a['holes']} ({a['hole_s']} s) late {a['late_packets']} lat {ms(a['latency'])} ms"
          f" | cmds {c['answered']}/{c['sent']} rtt {ms(c['round_trip'])}/{ms(c['round_trip'], 'p95_ms')}/{ms(c['round_trip'], 'max_ms')} ms"
          f" dup {c['duplicated']} late>1s {c['delivered_over_1s_late']} | {s['error'] or ''}")
