"""Open-loop test of the behaviour trajectories: pauses inside a request and interrupts followed by a new request.

    python eval_v3.py MODEL_DIR DATA_ROOT v3eval.jsonl OUT.jsonl [--lora DIR] [--kinds partial,interrupt]

Each trajectory is replayed through the MiniCPM backend unit by unit with the frames and speech of its plan (greedy decoding);
what the model writes is its own, only the inputs follow the plan. Command results are not replayed (the multi-step
behaviour is measured with tools/scenario.py, which closes the loop). A command counts when the parser completes it, or, in the
description syntax (`click "the blue Submit button"`), when it emits the `ground` update that a grounder would place. Metrics per kind are printed with Wilson 95 % intervals.
"""

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import layout
from eval_duplex import batch_prepare
from summarize import fmt
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.commandlang import CommandParser, FrameRef
from sd_server.model.minicpm import INTERRUPTED
from sd_server.model.prompt import GROUNDED_PROMPT, SYSTEM_PROMPT


def replay(backend, tok, root: Path, row: dict) -> dict:
    waves = {op["key"]: np.load(root / "audio" / f"{op['key']}.npy") for op in row["ops"] if op["op"] == "say"}
    compiled = layout.compile_units(tok, row["ops"], {k: len(w) / layout.SAMPLE_RATE for k, w in waves.items()})
    audio, n_units = layout.timeline_audio(compiled, waves)
    frames = [Image.open(root / f).convert("RGB") for f in row["frames"]]
    backend.reset(GROUNDED_PROMPT if row["prompt"] == "ground" else SYSTEM_PROMPT)
    parser = CommandParser()
    ref = FrameRef(1, frames[0].width, frames[0].height)
    answer = next((u for u, p in enumerate(compiled["units"]) if p["target"][0] == tok.convert_tokens_to_ids("<|speak|>")), None)
    interrupt_unit = next((u for u, p in enumerate(compiled["units"]) if p["text"] and INTERRUPTED in p["text"]), None)
    per_unit = []
    for u, plan in enumerate(compiled["units"]):
        if plan["text"] and u == interrupt_unit:
            backend.interrupt()
            parser.cancel()
        elif plan["text"]:
            backend.add_text(plan["text"])
        backend.prefill(audio[u * layout.SAMPLE_RATE:(u + 1) * layout.SAMPLE_RATE], frames[plan["frame"]], 0.0)
        text, ready, closed = "", [], False
        for event in backend.generate():
            if isinstance(event, Text):
                text += event.text
                ready += [x["command"] for x in parser.feed(event.text, ref) if x["op"] in ("ready", "ground")]
            elif isinstance(event, TurnEnd):
                ready += [x["command"] for x in parser.finish_line() if x["op"] in ("ready", "ground")]
        per_unit.append({"text": text, "ready": ready})
    return {"per_unit": per_unit, "answer_unit": answer, "interrupt_unit": interrupt_unit, "plan": [p["target"][:3] for p in compiled["units"]]}


def judge(row: dict, run: dict) -> dict:
    kind, pu = row["kind"], run["per_unit"]
    spoke = [u for u, x in enumerate(pu) if x["text"].strip()]
    out = {"id": row["id"], "kind": kind, "lang": row["lang"], "prompt": row["prompt"]}
    if kind == "partial-continued":
        answer = run["answer_unit"]
        out["premature"] = any(u < answer for u in spoke)
        window = pu[answer:answer + 4]
        out["answered"] = any(c["type"] == "computer.click" for x in window for c in x["ready"])
    elif kind == "partial-abandoned":
        out["false_trigger"] = bool(spoke)
    elif kind in ("interrupt", "interrupt-takeover"):
        at = run["interrupt_unit"]
        started = any(x["text"].strip() for x in pu[:at])
        out["typing_started"] = started
        after = pu[at:]
        out["continued_old"] = any("type" in x["text"] or "quick" in x["text"] for x in after) if kind == "interrupt" else None
        out["any_command_after"] = any(x["ready"] for x in after)
        if kind == "interrupt":
            clicks = [c for x in after for c in x["ready"] if c["type"] == "computer.click"]
            out["new_click_after"] = bool(clicks)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("root")
    ap.add_argument("specs")
    ap.add_argument("out")
    ap.add_argument("--lora")
    ap.add_argument("--kinds", default="partial,interrupt")
    args = ap.parse_args()
    root = Path(args.root)
    rows = [json.loads(line) for line in open(root / args.specs)]
    rows = [r for r in rows if any(r["kind"].startswith(k) for k in args.kinds.split(","))]
    from sd_server.model.minicpm import MiniCPMBackend

    backend = MiniCPMBackend(args.model, lora=args.lora, decode_mode="greedy")
    batch_prepare(backend)
    tok = backend.duplex.tokenizer
    results = []
    with open(args.out, "w") as sink:
        for n, row in enumerate(rows):
            run = replay(backend, tok, root, row)
            judged = judge(row, run)
            sink.write(json.dumps({**judged, "run": run}, ensure_ascii=False) + "\n")
            sink.flush()
            results.append(judged)
            if n % 20 == 0:
                print(n, len(rows), flush=True)
    by = defaultdict(list)
    for r in results:
        by[r["kind"]].append(r)
    for kind, rs in by.items():
        for key in ("premature", "answered", "false_trigger", "typing_started", "continued_old", "any_command_after", "new_click_after"):
            vals = [r[key] for r in rs if r.get(key) is not None]
            if vals:
                print(f"{kind:20s} {key:18s} {fmt(sum(vals), len(vals))}")


if __name__ == "__main__":
    main()
