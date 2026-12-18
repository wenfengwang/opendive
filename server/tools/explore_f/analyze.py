"""Tables from replay.py rows: per method and scenario, correct / early / missed with Wilson 95% intervals and first-click latency.

    python analyze.py RESULTS_DIR [--methods A025 ...] [--by-lang] [--json OUT]
"""

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from stats import wilson

SCENARIOS = ["full", "pause03", "pause06", "pause10", "pause20", "correction", "half", "chatter", "noise", "varied_done", "varied_cut"]
INERT = ("computer.label", "computer.sleep", "computer.finish", "computer.move")


def judge_run(row: dict, reference: dict | None = None) -> dict:
    target, t_end = row["target"], row["t_end"]
    varied = row["scenario"].startswith("varied")
    clicks = [c for c in row["commands"] if (c["type"] not in INERT if varied else c["type"] == "computer.click")]
    if target == "*":
        early = any(c["t"] < t_end for c in clicks)
        correct = not early
        acted = lambda r: any(c["type"] not in INERT and c["t"] >= t_end for c in r["commands"])
        miss = reference is not None and acted(reference) and not acted(row)
    elif target is None:
        correct = not clicks
        early = bool(clicks)
        miss = False
    else:
        correct = bool(clicks) and all(c["hit"] == target for c in clicks)
        early = any(c["t"] < t_end for c in clicks)
        miss = not clicks
    first = clicks[0] if clicks else None
    latency = first["t"] - t_end if correct and first and first["t"] >= t_end else None
    visible = [c for c in row["commands"] if c["type"] in ("computer.click", "computer.move", "computer.label")]
    drafts = [t for t in row["trace"] if t["kind"] == "draft"]
    discarded = [t for t in drafts if t["outcome"].startswith("discarded")]
    judge_ms = lambda t: t.get("judge_ms") or (t.get("wall_ms") or 0 if t["kind"] == "judge" else 0)
    model_ms = sum(t.get("wall_ms") or 0 if t["kind"] != "judge" else 0 for t in row["trace"]) + sum(judge_ms(t) for t in row["trace"])
    return {"correct": correct, "early": early, "miss": miss, "wrong_only": bool(clicks) and not correct, "latency": latency, "clicks": len(clicks),
            "first_visible": visible[0]["t"] - t_end if visible else None, "drafts": len(drafts), "discarded": len(discarded),
            "wasted_ms": sum(t["wall_ms"] + (t.get("judge_ms") or 0) for t in discarded), "model_ms": model_ms}


def rate(values: list[bool]) -> str:
    n = len(values)
    if not n:
        return "-"
    k = sum(values)
    lo, hi = wilson(k, n)
    return f"{k}/{n} {k / n:.0%} [{lo:.0%},{hi:.0%}]"


def pct(values: list[float], q: float) -> str:
    if not values:
        return "-"
    values = sorted(values)
    return f"{values[min(len(values) - 1, int(q * len(values)))] * 1000:.0f}"


REFERENCE: dict[str, dict] = {}


def summarize(rows: list[dict]) -> dict:
    judged = [judge_run(r, REFERENCE.get(r["id"])) for r in rows]
    lat = [j["latency"] for j in judged if j["latency"] is not None]
    drafts = sum(j["drafts"] for j in judged)
    return {"n": len(judged), "correct": rate([j["correct"] for j in judged]), "early": rate([j["early"] for j in judged]), "miss": rate([j["miss"] for j in judged]),
            "lat_n": len(lat), "lat_p50": pct(lat, 0.5), "lat_p90": pct(lat, 0.9),
            "drafts": drafts, "discarded": sum(j["discarded"] for j in judged), "wasted_ms": round(sum(j["wasted_ms"] for j in judged)), "model_ms": round(sum(j["model_ms"] for j in judged)),
            "visible_p50": pct([j["first_visible"] for j in judged if j["first_visible"] is not None], 0.5)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("dir")
    parser.add_argument("--methods", nargs="*")
    parser.add_argument("--by-lang", action="store_true")
    parser.add_argument("--json")
    parser.add_argument("--matrix", action="store_true", help="one row per method and one column per scenario instead of a table per scenario")
    args = parser.parse_args()
    runs: dict[str, list[dict]] = {}
    for path in sorted(Path(args.dir).glob("runs_*.jsonl")):
        name = path.stem.removeprefix("runs_")
        if not args.methods or name in args.methods:
            runs[name] = [json.loads(line) for line in path.read_text().splitlines()]
    order = args.methods or sorted(runs)
    for row in runs.get("A025", []):
        REFERENCE[row["id"]] = row
    out = {}
    if args.matrix:
        for field, title in (("correct", "correct action"), ("early", "early or false click"), ("miss", "missed (varied_done: the 0.25 s silence window acted on the request and this method never did)")):
            print(f"\n#### {title}\n")
            print("| method | " + " | ".join(SCENARIOS) + " |")
            print("|---|" + "---|" * len(SCENARIOS))
            for name in order:
                cells = []
                for scenario in SCENARIOS:
                    rows = [r for r in runs.get(name, []) if r["scenario"] == scenario]
                    cells.append(summarize(rows)[field].split(" ")[0] if rows else "-")
                print(f"| {name} | " + " | ".join(cells) + " |")
        return
    for scenario in SCENARIOS:
        print(f"\n### {scenario}\n")
        print("| method | n | correct | early / false click | missed | first click after speech end p50 / p90 ms (n) | drafts discarded | wasted model time |")
        print("|---|---|---|---|---|---|---|---|")
        for name in order:
            rows = [r for r in runs.get(name, []) if r["scenario"] == scenario]
            if not rows:
                continue
            s = summarize(rows)
            out[f"{name}/{scenario}"] = s
            waste = f"{s['wasted_ms'] / s['model_ms']:.0%}" if s["model_ms"] else "-"
            disc = f"{s['discarded']}/{s['drafts']}" if s["drafts"] else "-"
            print(f"| {name} | {s['n']} | {s['correct']} | {s['early']} | {s['miss']} | {s['lat_p50']} / {s['lat_p90']} ({s['lat_n']}) | {disc} | {waste} |")
            if args.by_lang:
                for lang in ("en", "zh"):
                    sub = [r for r in rows if r["lang"] == lang]
                    if sub:
                        t = summarize(sub)
                        print(f"| &nbsp;&nbsp;{lang} | {t['n']} | {t['correct']} | {t['early']} | {t['miss']} | {t['lat_p50']} / {t['lat_p90']} ({t['lat_n']}) | | |")
    if args.json:
        Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
