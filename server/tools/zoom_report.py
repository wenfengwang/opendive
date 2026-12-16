"""Turns the JSONL files of zoom_eval.py into one table and a summary.json.

    python zoom_report.py OUT_DIR SUMMARY.json
"""

import json
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from zoom_eval import load, wilson

ORDER = ["c0", "c2_s1", "c2_s9", "c3_s4", "c3_s9", "c1a_384", "c1b_256", "c1b_384", "c1b_512", "c1o_j0_256", "c1o_j0_384", "c1o_j0_512", "c1o_j150_384"]
SMALL = 60


def pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3 or statistics.pstdev(xs) == 0 or statistics.pstdev(ys) == 0:
        return None
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))


def ci(group: list[dict]) -> dict:
    hits = sum(r["hit"] for r in group)
    lo, hi = wilson(hits, len(group))
    return {"n": len(group), "hits": hits, "rate": hits / len(group) if group else 0.0, "ci95": [lo, hi]}


def per_target(rows: list[dict]) -> tuple[int, int, int]:
    counts: dict[str, int] = {}
    for r in rows:
        key = r["target"] if r["set"] != "synth" else r["group"]
        counts[key] = counts.get(key, 0) + 1
    return min(counts.values()), len(counts), sum(c < 5 for c in counts.values())


def crop_reading(rows: list[dict]) -> dict | None:
    used = [r for r in rows if r.get("look") and not r.get("fallback") and r.get("point")]
    if len(used) < 3:
        return None
    tx, ty, cx, cy = [], [], [], []
    for r in used:
        rx, ry, rw, rh = r["look"]
        x0, y0, x1, y1 = r["box"]
        tx.append(((x0 + x1) / 2 - rx) / rw * 1000)
        ty.append(((y0 + y1) / 2 - ry) / rh * 1000)
        cx.append((r["point"][0] - rx) / rw * 1000)
        cy.append((r["point"][1] - ry) / rh * 1000)
    inside = [i for i in range(len(used)) if 0 <= tx[i] <= 1000 and 0 <= ty[i] <= 1000]
    err = [math.hypot(cx[i] - tx[i], cy[i] - ty[i]) for i in inside]
    centre = [math.hypot(500 - tx[i], 500 - ty[i]) for i in inside]
    return {
        "n": len(used), "target_inside_crop": len(inside), "pearson_x": pearson([tx[i] for i in inside], [cx[i] for i in inside]),
        "pearson_y": pearson([ty[i] for i in inside], [cy[i] for i in inside]),
        "median_err_grid": statistics.median(err) if err else None, "median_err_if_click_crop_centre": statistics.median(centre) if centre else None,
    }


def latency(rows: list[dict]) -> dict:
    out: dict = {}
    units = [r["first_point_unit"] - r["speech_end_unit"] for r in rows if r.get("first_point_unit") is not None and "speech_end_unit" in r]
    if units:
        out["units_from_speech_end_to_point_p50"] = statistics.median(units)
    plain = [p + g for r in rows for p, g, u in zip(r.get("prefill_ms", []), r.get("generate_ms", []), r["units"]) if not u.get("crop")]
    withcrop = [p + g for r in rows for p, g, u in zip(r.get("prefill_ms", []), r.get("generate_ms", []), r["units"]) if u.get("crop")]
    if plain:
        out["unit_ms_p50_without_crop"] = statistics.median(plain)
    if withcrop:
        out["unit_ms_p50_with_crop"] = statistics.median(withcrop)
    chat = [r["chat_ms"] for r in rows if "chat_ms" in r]
    if chat:
        out["chat_ms_p50"] = statistics.median(chat)
    return out


def main() -> None:
    directory, target = sys.argv[1:3]
    summary = {}
    for name in ORDER:
        path = Path(directory) / f"{name}.jsonl"
        if not path.exists():
            continue
        meta, rows = load(str(path))
        if not rows:
            continue
        dist = [r["dist_px"] for r in rows if "dist_px" in r]
        entry = {
            "meta": {k: meta.get(k) for k in ("condition", "side", "slices", "prompt", "oracle", "replay_units", "refine", "peak_gb", "reserved_gb", "gpu_other")},
            "all": ci(rows), "answered": sum(r["point"] is not None for r in rows), "fallback": sum(bool(r.get("fallback")) for r in rows),
            "looked": sum(bool(r.get("look")) for r in rows), "targets": dict(zip(("min_runs_per_target", "targets", "targets_under_5_runs"), per_target(rows))),
            "median_dist_px": statistics.median(dist) if dist else None, "latency": latency(rows),
            "sets": {s: ci([r for r in rows if r["set"] == s]) for s in sorted({r["set"] for r in rows})},
            "small_targets": ci([r for r in rows if (r["box"][2] - r["box"][0]) * (r["box"][3] - r["box"][1]) <= SMALL * SMALL * 2 or min(r["box"][2] - r["box"][0], r["box"][3] - r["box"][1]) <= 40]),
            "look_has_target": ci([{"hit": r["look_has_target"]} for r in rows if "look_has_target" in r]) if any("look_has_target" in r for r in rows) else None,
            "crop_reading": crop_reading(rows),
        }
        summary[name] = entry
    Path(target).write_text(json.dumps(summary, indent=1))
    print("| run | n | targets (<5 runs) | hit | 95% CI | answered | fallback | looked | small-target hit | median dist px |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for name, e in summary.items():
        a, s = e["all"], e["small_targets"]
        print(f"| {name} | {a['n']} | {e['targets']['targets']} ({e['targets']['targets_under_5_runs']}) | {a['hits']} ({a['rate']:.0%}) | {a['ci95'][0]:.0%}-{a['ci95'][1]:.0%} | {e['answered']} | {e['fallback']} | {e['looked']} | {s['hits']}/{s['n']} | {e['median_dist_px'] or 0:.0f} |")


if __name__ == "__main__":
    main()
