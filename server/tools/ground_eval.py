"""Scores a grounder on a case directory made by ground_cases.py.

    python ground_eval.py holo MODEL_DIR CASES_DIR OUT.jsonl [--repeat 2] [--limit N]
    python ground_eval.py --summary OUT.jsonl [...]

A hit is a returned point inside the target box. Latency is measured on the GPU with a streamer: `first_ms` is the
time to the first generated token (the image prefill), `total_ms` the time until the whole answer was generated.
"""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

from PIL import Image


def run(args) -> None:
    import torch

    cases = [json.loads(line) for line in (Path(args.cases) / "cases.jsonl").read_text().splitlines()]
    if args.sets:
        cases = [c for c in cases if c["set"] in args.sets.split(",")]
    if args.limit:
        cases = cases[:args.limit]
    from sd_server.grounding.holo import HoloGrounder

    started = time.perf_counter()
    grounder = HoloGrounder(args.model, experts=args.experts)
    load_s = time.perf_counter() - started
    loaded_gb = torch.cuda.memory_allocated() / 2**30
    print(f"loaded in {load_s:.1f}s, {loaded_gb:.1f} GB", flush=True)
    warm = Image.open(Path(args.cases) / cases[0]["image"]).convert("RGB")
    for _ in range(2):
        grounder.locate(warm, "the first button")
    torch.cuda.reset_peak_memory_stats()
    out = Path(args.out)
    with out.open("w") as sink:
        sink.write(json.dumps({"meta": {"model": args.model, "load_s": load_s, "loaded_gb": loaded_gb, "cases": len(cases)}}) + "\n")
        for case in cases:
            image = Image.open(Path(args.cases) / case["image"]).convert("RGB")
            for rep in range(args.repeat):
                point = grounder.locate(image, case["target"])
                x0, y0, x1, y1 = case["box"]
                row = {**{k: case[k] for k in ("id", "set", "group", "target", "box", "size")}, "rep": rep, **grounder.last}
                row["point"] = None if point is None else [point.x, point.y]
                row["hit"] = bool(point and x0 <= point.x <= x1 and y0 <= point.y <= y1)
                if point:
                    row["miss_px"] = max(x0 - point.x, point.x - x1, y0 - point.y, point.y - y1, 0.0)
                sink.write(json.dumps(row) + "\n")
                sink.flush()
        sink.write(json.dumps({"peak_gb": torch.cuda.max_memory_allocated() / 2**30}) + "\n")


def load(path: str) -> tuple[dict, list[dict]]:
    meta, rows = {}, []
    for line in Path(path).read_text().splitlines():
        row = json.loads(line)
        if "meta" in row:
            meta.update(row["meta"])
        elif "peak_gb" in row:
            meta["peak_gb"] = row["peak_gb"]
        else:
            rows.append(row)
    return meta, rows


def summary(paths: list[str]) -> None:
    for path in paths:
        meta, rows = load(path)
        print(f"== {path}: {meta.get('model')}  load {meta.get('load_s', 0):.1f}s  weights {meta.get('loaded_gb', 0):.1f} GB  peak {meta.get('peak_gb', 0):.1f} GB")
        first = [r for r in rows if r["rep"] == 0]
        def line(label: str, group: list[dict]) -> None:
            if not group:
                return
            hits = sum(r["hit"] for r in group)
            lat = [r["first_token_ms"] for r in group if r.get("first_token_ms")]
            tot = [r["total_ms"] for r in group]
            print(f"  {label:28s} n={len(group):4d}  hit {hits:4d} = {hits / len(group):6.1%}  first-token p50 {statistics.median(lat):6.0f} ms  total p50 {statistics.median(tot):6.0f} ms p95 {sorted(tot)[int(len(tot) * .95) - 1]:6.0f} ms")
        line("ALL", first)
        for s in sorted({r["set"] for r in first}):
            line(s, [r for r in first if r["set"] == s])
        for g in sorted({(r["set"], r["group"]) for r in first}):
            line("  " + "/".join(g), [r for r in first if (r["set"], r["group"]) == g])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", nargs="+")
    parser.add_argument("model", nargs="?")
    parser.add_argument("cases", nargs="?")
    parser.add_argument("out", nargs="?")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--sets")
    parser.add_argument("--experts", help="MoE experts implementation: grouped_mm or batched_mm")
    args = parser.parse_args()
    if args.summary:
        summary(args.summary)
    else:
        run(args)


if __name__ == "__main__":
    main()
