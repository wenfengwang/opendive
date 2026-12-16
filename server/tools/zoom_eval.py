"""Scores click accuracy on a case directory made by ground_cases.py for the conditions of the zoom exploration.

    python zoom_eval.py MODEL_DIR CASES_DIR OUT.jsonl --condition C0 [--side 384] [--reps synth=2,desktop=1] [--sets synth,desktop] [--limit N] [--prompt look|plain|FILE]
    python zoom_eval.py --summary OUT.jsonl [...]

C0   duplex, one 448-px frame per unit, click coordinates straight from it (the step-4 baseline)
C1   duplex, `look` then `click`: the crop of --side pixels is added to the next unit as a second picture;
     with --refine the model's first click is turned into the look instead of the model writing `look`
C3   duplex, like C0 but the frame is cut into up to --slices slices (the duplex path's HD mode)
C2   non-duplex `chat`, the whole frame in one message, text instruction, up to --slices slices

Each case is a session: --lead silent units, the spoken request, --tail units of silence. The run ends at the first
point command. A hit is that point inside the target box.
"""

import argparse
import copy
import json
import math
import random
import re
import statistics
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).parent))
import scene
from sd_server.look import LookConfig, LookController
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.commandlang import CommandParser, FrameRef
from sd_server.model.prompt import LOOK_PROMPT, REFINE_PROMPT, SYSTEM_PROMPT

RATE = 16000


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = hits / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def utterance(case: dict) -> str:
    if case["set"] == "screenspot":
        return f"Please click: {case['target']}."
    return f"Please click {case['target']}."


class Speech:
    def __init__(self) -> None:
        self.cache: dict[str, np.ndarray] = {}

    def __call__(self, text: str) -> np.ndarray:
        if text not in self.cache:
            self.cache[text] = scene.speak(text)
        return self.cache[text]


SNAPSHOTS: dict[str, tuple] = {}


def start_session(backend, prompt: str) -> None:
    """`prepare` feeds the system prompt one token at a time, seconds per run. The first run per prompt does that and keeps the
    language model cache it ends with; later runs prepare a one-line prompt and put the kept cache in its place."""
    duplex = backend.duplex
    duplex.model.reset_session(reset_token2wav_cache=False)
    if prompt not in SNAPSHOTS:
        backend.reset(prompt)
        SNAPSHOTS[prompt] = (copy.deepcopy(duplex.decoder.cache), duplex.decoder._system_preserve_length)
        return
    backend.reset("")
    cache, length = SNAPSHOTS[prompt]
    duplex.decoder.cache = copy.deepcopy(cache)
    duplex.decoder._system_preserve_length = length


def run_duplex(backend, case, image, prompt, args, speech, controller) -> dict:
    audio = np.concatenate([np.zeros(args.lead * RATE, np.float32), speech(utterance(case)), np.zeros((args.tail + 8) * RATE, np.float32)])
    speech_end = args.lead + math.ceil(len(speech(utterance(case))) / RATE)
    units = speech_end + args.tail
    chunks = [audio[u * RATE:(u + 1) * RATE] for u in range(args.lead, speech_end)][-args.replay_units:] if args.replay_units else []
    replay_from = None
    rng = random.Random(f"{case['id']}-{args.seed}")
    start_session(backend, prompt)
    if controller:
        controller.clear()
        controller.looks.clear()
    parser = CommandParser()
    base = FrameRef(1, image.width, image.height)
    row = {"units": [], "point": None, "look": None, "looks": 0, "first_point_unit": None, "prefill_ms": [], "generate_ms": []}
    def take_point(update: dict, unit: int) -> None:
        command = update["command"]
        row["point"] = command["at"] if "at" in command else [command["x"]["absolute"], command["y"]["absolute"]]
        row["first_point_unit"] = unit

    for unit in range(units):
        if controller:
            note = controller.take_note()
            if note:
                backend.add_text(note)
        if args.oracle >= 0 and unit == args.lead:
            x0, y0, x1, y1 = case["box"]
            jx, jy = rng.uniform(-args.oracle, args.oracle), rng.uniform(-args.oracle, args.oracle)
            controller.look({"center": [(x0 + x1) / 2 + jx, (y0 + y1) / 2 + jy], "size": None}, image, base)
        if args.replay_units and replay_from is None and controller and controller.looks:
            replay_from = unit
        crops = controller.take_crops() if controller else []
        ref, source = controller.view(base, image) if controller else (base, image)
        chunk = audio[unit * RATE:(unit + 1) * RATE]
        if replay_from is not None and unit >= replay_from:
            index = unit - replay_from
            chunk = chunks[index] if index < len(chunks) else np.zeros(RATE, np.float32)
        if hasattr(backend, "listen_prob_scale"):
            backend.listen_prob_scale = args.answer_scale if controller and controller.awaiting() else 1.0
        t0 = time.perf_counter()
        backend.prefill(chunk, image, time.time(), crops)
        t1 = time.perf_counter()
        events = list(backend.generate())
        t2 = time.perf_counter()
        text = "".join(e.text for e in events if isinstance(e, Text))
        updates = []
        for event in events:
            if isinstance(event, Text):
                updates += parser.feed(event.text, ref)
            elif isinstance(event, TurnEnd) or isinstance(event, Listening):
                updates += parser.finish_line()
        row["units"].append({"u": unit, "text": text, "crop": bool(crops), "view": None if ref.region is None else [ref.region.x, ref.region.y, ref.region.w, ref.region.h]})
        row["prefill_ms"].append((t1 - t0) * 1000)
        row["generate_ms"].append((t2 - t1) * 1000)
        for update in updates:
            if controller is not None:
                update = controller.handle(update, source, ref)
                if update is None:
                    continue
            if update["op"] == "ready" and update["command"]["type"] in ("computer.click", "computer.move") and row["point"] is None:
                take_point(update, unit)
        if controller:
            expired = controller.unit_done()
            if expired and row["point"] is None:
                take_point(controller.handle(*expired), unit)
                row["fallback"] = True
        if row["point"] is not None:
            break
    if controller and controller.looks:
        row["looks"] = len(controller.looks)
        row["look"] = controller.looks[0]["region"]
        row["coarse"] = controller.looks[0]["center"]
    row["speech_end_unit"] = speech_end
    row["rejected"] = parser.rejected
    return row


def make_backend(args):
    from sd_server.model.minicpm import MiniCPMBackend

    slices = args.slices if args.condition == "C3" else 1
    return MiniCPMBackend(args.model, frame_slices=slices, crop_slices=1)


def load_chat(args):
    import torch
    from transformers import AutoModel

    model = AutoModel.from_pretrained(
        args.model, trust_remote_code=True, attn_implementation="sdpa", torch_dtype=torch.bfloat16,
        init_vision=True, init_audio=False, init_tts=False,
    ).eval().cuda()
    tokenizer = __import__("transformers").AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    return model, tokenizer


def run_chat(model, tokenizer, case, image, prompt, args) -> dict:
    import torch

    msgs = [{"role": "system", "content": prompt}, {"role": "user", "content": [image, utterance(case)]}]
    torch.cuda.synchronize()
    t0 = time.perf_counter()
    reply = model.chat(msgs=msgs, tokenizer=tokenizer, max_new_tokens=40, do_sample=True, temperature=0.7, max_slice_nums=args.slices, use_tts_template=False, enable_thinking=False)
    torch.cuda.synchronize()
    ms = (time.perf_counter() - t0) * 1000
    parser = CommandParser()
    text = re.sub(r"(\d)\s+(\d)", r"\1,\2", str(reply))
    updates = parser.feed(text + "\n", FrameRef(1, image.width, image.height)) + parser.finish_line()
    point = None
    for update in updates:
        if update["op"] == "ready" and update["command"]["type"] in ("computer.click", "computer.move"):
            command = update["command"]
            point = command["at"] if "at" in command else [command["x"]["absolute"], command["y"]["absolute"]]
            break
    return {"units": [{"text": str(reply)}], "point": point, "chat_ms": ms, "rejected": parser.rejected}


def run(args) -> None:
    import torch

    cases = [json.loads(line) for line in (Path(args.cases) / "cases.jsonl").read_text().splitlines()]
    if args.sets:
        cases = [c for c in cases if c["set"] in args.sets.split(",")]
    if args.target_stride > 1:
        targets = sorted({c["target"] for c in cases if c["set"] == "desktop"})
        keep = set(targets[::args.target_stride])
        cases = [c for c in cases if c["set"] != "desktop" or c["target"] in keep]
    if args.screenspot_stride > 1:
        picked = [c["id"] for c in cases if c["set"] == "screenspot"][::args.screenspot_stride]
        cases = [c for c in cases if c["set"] != "screenspot" or c["id"] in picked]
    if args.limit:
        cases = cases[:args.limit]
    reps = {part.split("=")[0]: int(part.split("=")[1]) for part in args.reps.split(",") if "=" in part}
    default_reps = int(args.reps) if args.reps.isdigit() else 1
    if args.prompt == "look":
        prompt = LOOK_PROMPT
    elif args.prompt == "refine":
        prompt = REFINE_PROMPT
    elif args.prompt == "plain":
        prompt = SYSTEM_PROMPT
    else:
        prompt = Path(args.prompt).read_text()
    if args.condition == "C2":
        model, tokenizer = load_chat(args)
        backend = None
    else:
        backend = make_backend(args)
        model = tokenizer = None
    controller = None
    if args.condition == "C1":
        controller = LookController(LookConfig(side=args.side, margin=args.margin, refine=args.refine, note=args.note, replay_units=args.replay_units))
    speech = Speech()
    out = Path(args.out)
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            r = json.loads(line)
            if "id" in r:
                done.add((r["id"], r["rep"]))
    sink = out.open("a")
    if not done:
        sink.write(json.dumps({"meta": {"condition": args.condition, "side": args.side, "slices": args.slices, "prompt": args.prompt, "replay_units": args.replay_units, "oracle": args.oracle, "refine": args.refine, "note": args.note, "margin": args.margin, "lead": args.lead, "tail": args.tail, "cases": len(cases), "reps": args.reps, "target_stride": args.target_stride, "screenspot_stride": args.screenspot_stride, "gpu_other": gpu_others()}}) + "\n")
    torch.cuda.reset_peak_memory_stats()
    def reps_of(case: dict) -> int:
        return reps.get(case["set"], default_reps)

    total = sum(reps_of(c) for c in cases)
    count = 0
    for rep in range(max(reps_of(c) for c in cases)):
        for case in cases:
            if rep >= reps_of(case):
                continue
            count += 1
            if (case["id"], rep) in done:
                continue
            image = Image.open(Path(args.cases) / case["image"]).convert("RGB")
            if args.condition == "C2":
                row = run_chat(model, tokenizer, case, image, prompt, args)
            else:
                row = run_duplex(backend, case, image, prompt, args, speech, controller)
            x0, y0, x1, y1 = case["box"]
            point = row["point"]
            row.update({k: case[k] for k in ("id", "set", "group", "target", "box", "size")}, rep=rep)
            row["hit"] = bool(point and x0 <= point[0] <= x1 and y0 <= point[1] <= y1)
            if point:
                row["dist_px"] = math.hypot(point[0] - (x0 + x1) / 2, point[1] - (y0 + y1) / 2)
                row["miss_px"] = max(x0 - point[0], point[0] - x1, y0 - point[1], point[1] - y1, 0.0)
            if row.get("look"):
                lx, ly, lw, lh = row["look"]
                row["look_has_target"] = bool(lx <= (x0 + x1) / 2 <= lx + lw and ly <= (y0 + y1) / 2 <= ly + lh)
            sink.write(json.dumps(row) + "\n")
            sink.flush()
            if count % 20 == 0:
                print(f"{count}/{total}", flush=True)
    sink.write(json.dumps({"peak_gb": torch.cuda.max_memory_allocated() / 2**30, "reserved_gb": torch.cuda.memory_reserved() / 2**30}) + "\n")
    sink.close()


def gpu_others() -> str:
    import subprocess

    return subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()


def load(path: str) -> tuple[dict, list[dict]]:
    meta, rows = {}, []
    for line in Path(path).read_text().splitlines():
        row = json.loads(line)
        if "meta" in row:
            meta.update(row["meta"])
        elif "peak_gb" in row:
            meta.update(row)
        else:
            rows.append(row)
    return meta, rows


def summary(paths: list[str]) -> None:
    for path in paths:
        meta, rows = load(path)
        print(f"== {path}: {meta.get('condition')} side={meta.get('side')} slices={meta.get('slices')} peak {meta.get('peak_gb', 0):.1f} GB")
        def line(label: str, group: list[dict]) -> None:
            if not group:
                return
            hits = sum(r["hit"] for r in group)
            lo, hi = wilson(hits, len(group))
            answered = sum(r["point"] is not None for r in group)
            looked = sum(bool(r.get("look")) for r in group)
            dist = [r["dist_px"] for r in group if "dist_px" in r]
            lat = [r["chat_ms"] for r in group if "chat_ms" in r] or [sum(r["prefill_ms"]) + sum(r["generate_ms"]) for r in group if r.get("prefill_ms")]
            print(f"  {label:34s} n={len(group):4d} hit {hits:4d} = {hits / len(group):6.1%} [{lo:5.1%},{hi:5.1%}] answered {answered:4d} looked {looked:4d} dist p50 {statistics.median(dist) if dist else 0:5.0f}px compute p50 {statistics.median(lat) if lat else 0:6.0f} ms")
        line("ALL", rows)
        for s in sorted({r["set"] for r in rows}):
            line(s, [r for r in rows if r["set"] == s])
        for g in sorted({(r["set"], r["group"]) for r in rows}):
            line("  " + "/".join(g), [r for r in rows if (r["set"], r["group"]) == g])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", nargs="+")
    parser.add_argument("model", nargs="?")
    parser.add_argument("cases", nargs="?")
    parser.add_argument("out", nargs="?")
    parser.add_argument("--condition", choices=["C0", "C1", "C2", "C3"], default="C0")
    parser.add_argument("--side", type=int, default=384)
    parser.add_argument("--margin", type=float, default=0.25)
    parser.add_argument("--slices", type=int, default=9)
    parser.add_argument("--reps", default="1", help="a number, or per set like synth=2,desktop=1,screenspot=5")
    parser.add_argument("--screenspot-stride", type=int, default=1, help="keep every Nth ScreenSpot case")
    parser.add_argument("--target-stride", type=int, default=1, help="keep every Nth desktop target")
    parser.add_argument("--lead", type=int, default=1)
    parser.add_argument("--tail", type=int, default=6)
    parser.add_argument("--sets")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--prompt", default="plain")
    parser.add_argument("--answer-scale", type=float, default=1.0, help="C1: factor on the listen token while a crop awaits an answer")
    parser.add_argument("--replay-units", type=int, default=0, help="C1: after a look, the model hears the last N units of the request again (0 = not)")
    parser.add_argument("--oracle", type=float, default=-1, help="C1: look at the true target centre, off by up to this many pixels, instead of the model's own look")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--refine", action="store_true", help="C1: the first click becomes the look")
    parser.add_argument("--note", default="", help="C1: text told to the model with each crop")
    args = parser.parse_args()
    if args.summary:
        summary(args.summary)
    else:
        run(args)


if __name__ == "__main__":
    main()
