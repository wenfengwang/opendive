"""Numbers from one probe run (client raw data plus the server's report per session)."""

import json
from typing import Any

import numpy as np

STALL = 0.25
DAMAGED = 10.0
WRONG_BAND = 20.0
TAIL = 2.0


def wrong_flags(frames: list) -> list[bool]:
    """A frame shows the wrong picture when its number was already seen (an older frame shown again), its band is not
    the band of its number (parts of older frames), or the static background is off."""
    seen: set[int] = set()
    flags = []
    for frame in frames:
        number, damage = frame[0], frame[2]
        band = frame[3] if len(frame) > 3 else 0.0
        flags.append(number in seen or damage > DAMAGED or band > WRONG_BAND)
        seen.add(number)
    return flags


def spread(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    a = np.asarray(values, dtype=float) * 1000
    return {"n": len(a), "p50_ms": round(float(np.percentile(a, 50)), 1), "p95_ms": round(float(np.percentile(a, 95)), 1),
            "max_ms": round(float(a.max()), 1)}


def session_numbers(s: dict, fps: int) -> dict[str, Any]:
    marks, server = s["marks"], s.get("server") or {}
    out: dict[str, Any] = {"session": s["session"], "error": s["error"]}
    if "created" in marks:
        out["signaling_ms"] = {
            "tls": round((marks["tls"] - marks["offer"]) * 1000, 1) if "tls" in marks else None,
            "post": round((marks["answer"] - marks["offer"]) * 1000, 1),
            "to_open": round((marks["open"] - marks["start"]) * 1000, 1),
            "to_created": round((marks["created"] - marks["start"]) * 1000, 1),
        }
    end = (server.get("closed_at") or marks.get("end") or 0) - TAIL
    captured = {int(k): v for k, v in s["captured"].items()}
    frames = server.get("frames", [])
    wrong = wrong_flags(frames)
    good = [f for f, w in zip(frames, wrong) if not w]
    arrivals = sorted(f[1] for f in good)
    gaps = np.diff(arrivals) if len(arrivals) > 1 else np.array([])
    numbers = {f[0] for f in good}
    made = [n for n, t in captured.items() if t < end]
    latency = [f[1] - captured[f[0]] for f in good if f[0] in captured]
    wrong_s = 0.0
    for i, (frame, flag) in enumerate(zip(frames, wrong)):
        if flag:
            following = frames[i + 1][1] if i + 1 < len(frames) else frame[1]
            wrong_s += following - frame[1]
    out["video"] = {
        "made": len(made), "decoded": len(numbers & set(made)),
        "missing": len(set(made) - numbers),
        "wrong_frames": int(sum(wrong)), "wrong_shown_s": round(wrong_s, 2),
        "latency": spread(latency),
        "stalls_over_250ms": int((gaps > STALL).sum()), "stalls_over_1s": int((gaps > 1.0).sum()),
        "stalled_s": round(float(np.clip(gaps[gaps > STALL] - 1 / fps, 0, None).sum()), 2) if len(gaps) else 0.0,
        "longest_gap_ms": round(float(gaps.max()) * 1000, 1) if len(gaps) else None,
        "band_error_p50": round(float(np.median([f[3] for f in good])), 1) if good and len(good[0]) > 3 else None,
    }
    holes = [h for _, h in server.get("audio_holes", [])]
    out["audio"] = {
        "frames": server.get("audio_frames", 0), "holes": len(holes), "hole_s": round(sum(holes), 3),
        "longest_hole_ms": round(max(holes, default=0.0) * 1000, 1), "late_packets": server.get("audio_late", 0),
        "latency": spread(server.get("audio_latency", [])),
    }
    sent = {i: t for t, ids in server.get("sent", []) for i in ids}
    answered = {i: t for t, ids, _ in server.get("results", []) for i in ids}
    delivered: dict[str, list[float]] = {}
    for t, raw in s["received"]:
        event = json.loads(raw)
        if event.get("type") == "computer.commands":
            for u in event["updates"]:
                if u["op"] == "ready":
                    delivered.setdefault(u["command_id"], []).append(t)
    due = [i for i, t in sent.items() if t < end]
    one_way = [delivered[i][0] - sent[i] for i in due if i in delivered]
    out["commands"] = {
        "sent": len(due), "delivered": sum(1 for i in due if i in delivered), "answered": sum(1 for i in due if i in answered),
        "duplicated": sum(1 for v in delivered.values() if len(v) > 1),
        "round_trip": spread([answered[i] - sent[i] for i in due if i in answered]),
        "server_to_client": spread(one_way),
        "delivered_over_1s_late": sum(1 for d in one_way if d > 1.0),
        "rejected_results": len(server.get("rejected", [])),
    }
    out["rtcp_rtt"] = spread([r for _, kind, r in s["rtt"] if kind == "video"])
    out["closed_by_server"] = server.get("closed_at") is not None
    out["client_states"] = [(round(t - marks.get("start", t), 2), k, v) for t, k, v in s["states"] if v in ("failed", "closed", "disconnected")]
    return out


def summarize(run: dict) -> dict[str, Any]:
    sessions = [session_numbers(s, run["fps"]) for s in run["sessions"]]
    arrivals = sorted(f[1] for s in run["sessions"] for f in ((s.get("server") or {}).get("frames", [])))
    recoveries = []
    for previous, following in zip(run["sessions"], run["sessions"][1:]):
        broken = [t for t, _, v in previous["states"] if v in ("failed", "closed")]
        if broken and "created" in following["marks"]:
            recoveries.append(round(following["marks"]["created"] - broken[0], 2))
    return {
        "sessions": sessions, "reconnects": len(sessions) - 1, "recovery_s": recoveries,
        "longest_video_gap_s": round(float(np.diff(arrivals).max()), 2) if len(arrivals) > 1 else None,
    }


if __name__ == "__main__":
    import sys

    for path in sys.argv[1:]:
        with open(path) as file:
            run = json.load(file)
        run["summary"] = summarize(run)
        with open(path, "w") as file:
            json.dump(run, file)
