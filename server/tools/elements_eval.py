"""Scores an element extractor on a case directory made by ground_cases.py.

    python elements_eval.py omniparser WEIGHTS_DIR CASES_DIR OUT.jsonl [--tokenizer MODEL_DIR] [--annotate DIR]
    python elements_eval.py --summary OUT.jsonl

`match_hit` is whether matching the case's own target description against the element texts (elements/match.py) lands in the box.
A case is recalled when the center of some element lies inside the target box, which is exactly when choosing that
element would hit. `n_hit` counts how many elements do.
"""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

from sd_server.elements.base import serialize
from sd_server.elements.match import match


def run(args) -> None:
    import torch

    cases = [json.loads(line) for line in (Path(args.cases) / "cases.jsonl").read_text().splitlines()]
    if args.sets:
        cases = [c for c in cases if c["set"] in args.sets.split(",")]
    from sd_server.elements.omniparser import OmniParserExtractor

    tokenizer = None
    if args.tokenizer:
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(args.tokenizer, trust_remote_code=True)
    started = time.perf_counter()
    extractor = OmniParserExtractor(args.weights, device=args.device)
    load_s = time.perf_counter() - started
    warm = Image.open(Path(args.cases) / cases[0]["image"]).convert("RGB")
    for _ in range(3):
        extractor.extract(warm)
    cuda = args.device == "cuda"
    if cuda:
        torch.cuda.reset_peak_memory_stats()
    if args.annotate:
        Path(args.annotate).mkdir(parents=True, exist_ok=True)
    with Path(args.out).open("w") as sink:
        sink.write(json.dumps({"meta": {"load_s": load_s, "loaded_gb": torch.cuda.memory_allocated() / 2**30 if cuda else 0, "cases": len(cases)}}) + "\n")
        for case in cases:
            image = Image.open(Path(args.cases) / case["image"]).convert("RGB")
            elements = extractor.extract(image)
            x0, y0, x1, y1 = case["box"]
            hits = [e for e in elements if x0 <= e.center[0] <= x1 and y0 <= e.center[1] <= y1]
            text = serialize(elements, image.size)
            matched = match(case["target"], elements)
            row = {**{k: case[k] for k in ("id", "set", "group", "target", "box", "size")}, **extractor.last,
                   "recalled": bool(hits), "n_hit": len(hits), "chars": len(text),
                   "matched": matched is not None, "match_hit": bool(matched and x0 <= matched.center[0] <= x1 and y0 <= matched.center[1] <= y1)}
            if tokenizer:
                row["tokens"] = len(tokenizer(text)["input_ids"])
            sink.write(json.dumps(row) + "\n")
            if args.annotate:
                canvas = image.copy()
                draw = ImageDraw.Draw(canvas)
                for e in elements:
                    draw.rectangle(e.box, outline="red" if e.kind == "icon" else "green", width=2)
                draw.rectangle(case["box"], outline="blue", width=3)
                canvas.save(Path(args.annotate) / f"{case['id']}.png")
        sink.write(json.dumps({"peak_gb": torch.cuda.max_memory_allocated() / 2**30 if cuda else 0}) + "\n")


def summary(path: str) -> None:
    meta, rows = {}, []
    for line in Path(path).read_text().splitlines():
        row = json.loads(line)
        if "meta" in row:
            meta.update(row["meta"])
        elif "peak_gb" in row:
            meta["peak_gb"] = row["peak_gb"]
        else:
            rows.append(row)
    print(f"load {meta.get('load_s', 0):.1f}s weights {meta.get('loaded_gb', 0):.2f} GB peak {meta.get('peak_gb', 0):.2f} GB")

    def line(label: str, group: list[dict]) -> None:
        if not group:
            return
        ms = sorted(r["total_ms"] for r in group)
        toks = [r.get("tokens", r["chars"] / 3.5) for r in group]
        match = f" match-hit {sum(r['match_hit'] for r in group) / len(group):6.1%}" if "match_hit" in group[0] else ""
        print(f"  {label:26s} n={len(group):4d} recall {sum(r['recalled'] for r in group) / len(group):6.1%}{match} elements p50 {statistics.median(r['n'] for r in group):4.0f}  tokens p50 {statistics.median(toks):5.0f} max {max(toks):5.0f}  total p50 {statistics.median(ms):5.0f} ms p95 {ms[int(len(ms) * .95) - 1]:5.0f}  ocr p50 {statistics.median(r['ocr_ms'] for r in group):4.0f} detect p50 {statistics.median(r['detect_ms'] for r in group):4.0f}")

    line("ALL", rows)
    for s in sorted({r["set"] for r in rows}):
        line(s, [r for r in rows if r["set"] == s])
    for g in sorted({(r["set"], r["group"]) for r in rows}):
        line("  " + "/".join(g), [r for r in rows if (r["set"], r["group"]) == g])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary")
    parser.add_argument("method", nargs="?")
    parser.add_argument("weights", nargs="?")
    parser.add_argument("cases", nargs="?")
    parser.add_argument("out", nargs="?")
    parser.add_argument("--tokenizer")
    parser.add_argument("--annotate")
    parser.add_argument("--sets")
    parser.add_argument("--device", default="cuda")
    args = parser.parse_args()
    summary(args.summary) if args.summary else run(args)


if __name__ == "__main__":
    main()
