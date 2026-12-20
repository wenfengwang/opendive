"""Clocked fixed-shape and independent paired tests for the experimental action readouts."""

import argparse
import json
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "src")]

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from native_action import CONFIG, Policy, labels
from native_clock import PERIOD, annotate, ticks
from native_head_fit import fit
from native_probe import CLIPS, SAMPLES, digest, recording, screen
from sd_server.native.base import REVISION, load_base
from sd_server.native.layout import RATE, WAIT, Step
from sd_server.native.minicpm_encoder import MiniCPMEncoder


def schedule(n):
    images = []
    for x in (120, 840):
        im = Image.new("RGB", (1280, 720), "#132338")
        ImageDraw.Draw(im).rectangle((x, 180, x + 260, 320), fill="#9de6b8")
        images.append(im)
    t = np.arange(SAMPLES) / RATE
    for i in range(n):
        wave = (0.1 * np.sin(2 * np.pi * (430 + i) * t)).astype(np.float32)
        frame = images[i // 2 % 2] if i % 2 == 0 else None
        yield Step(wave, frame), WAIT if i % 4 in (0, 3) else "click 512,300"


def clock(policy, stream):
    records = []
    origin = time.perf_counter()
    for i, (step, forced) in enumerate(stream):
        cutoff = (i + 1) * PERIOD
        remaining = origin + cutoff - time.perf_counter()
        if remaining > 0:
            time.sleep(remaining)
        started = time.perf_counter() - origin
        policy.forced = forced
        row = policy.decide(step)
        ready = row.pop("ready_clock") - origin
        committed = row.pop("committed_clock") - origin
        finished = time.perf_counter() - origin
        row.update(cutoff=cutoff, started=started, ready=ready, done=committed, finished=finished,
                   queue_ms=(started - cutoff) * 1000, send_ms=(ready - cutoff) * 1000,
                   next_ms=(committed - cutoff) * 1000, forced=forced, pcm=digest(step.audio.tobytes()),
                   frame=digest(step.frame.tobytes()) if step.frame is not None else None)
        records.append(row)
    return records


def same_inputs(rows):
    return [(r["pcm"], r["frame"], r["cutoff"], r["forced"]) for r in rows]


def benchmark(policy, save):
    routes = ("R0", "R1", "R2")
    stream = list(schedule(20))
    reference = None
    for block in range(6):
        start = block % 3
        order = routes[start:] + routes[:start]
        for route in order:
            warm = policy(route)
            for step, line in stream[:4]:
                warm.forced = line
                warm.decide(step)
            rows = clock(policy(route), stream)
            if reference is not None and same_inputs(rows) != reference:
                raise RuntimeError("unpaired benchmark")
            reference = same_inputs(rows)
            save(case="timing", route=route, block=block, records=rows)


def paired(policy, clips, font, save):
    font = ImageFont.truetype(str(font), 66)
    for lang in CLIPS:
        for target, clip in enumerate(CLIPS[lang]):
            pcm, pad = recording(clips, *clip)
            end = (len(pcm) - pad) / RATE
            for swap in (0, 1):
                image = screen(lang, swap, font)
                reference = None
                for route, feedback in (("probe", "none"), ("probe", "one"), ("probe", "three"),
                                        ("R0", "none"), ("R1", "none"), ("R2", "none")):
                    steps = ticks(np.pad(pcm, (0, 5 * SAMPLES)), {0: image})
                    rows = clock(policy(route, feedback), ((step, None) for step in steps))
                    if reference is not None and same_inputs(rows) != reference:
                        raise RuntimeError("unpaired replay")
                    reference = same_inputs(rows)
                    annotate(rows, lang, target, swap, end)
                    for row in rows:
                        if row["action"] and row["line"].startswith("click "):
                            try:
                                _, x, y = labels(row["line"])
                            except ValueError:
                                continue
                            row["errors"] = [abs(x - (250 + 500 * (target ^ swap))), abs(y - 500)]
                    save(case="paired", route=route, feedback=feedback, lang=lang, target=target,
                         swap=swap, end=end, records=rows)


def run(args):
    import torch
    import transformers

    args.out.mkdir()
    model, processor = load_base(args.model)
    model.requires_grad_(False)
    enc = MiniCPMEncoder(model, processor, CONFIG)
    if len(enc.target(WAIT)) != 3 or CONFIG.step_seconds != PERIOD:
        raise ValueError("unexpected layout")
    heads = {}

    def policy(route, feedback="none"):
        return Policy(model, processor, heads[route if route in heads else "R1"], route, feedback)

    with (args.out / "evidence.jsonl").open("x", encoding="utf-8", buffering=1) as log:
        def save(**record):
            print(json.dumps(record, ensure_ascii=False, allow_nan=False), file=log)
            print(record["case"], record.get("route"), record.get("feedback"), record.get("block"), flush=True)

        save(case="environment", model=REVISION, torch=torch.__version__, transformers=transformers.__version__,
             gpu=torch.cuda.get_device_name(), wait=enc.target(WAIT), click=enc.target("click 512,300"), end=enc.end)
        for route in ("R1", "R2"):
            heads[route], result = fit(model, processor, enc, route, args.out)
            save(case="fit", route=route, **result)
            if not result["same_weights"] or not result["same_replay"]:
                raise RuntimeError("failed export replay")
        with torch.inference_mode():
            for route in ("R1", "R2"):
                p = policy(route)
                records = []
                for (step, _), line in zip(schedule(2), ("type azure", "say 收到"), strict=True):
                    p.forced = line
                    records.append(p.decide(step))
                save(case="text_roundtrip", route=route, records=records)
            benchmark(policy, save)
            paired(policy, args.clips, args.font, save)
        save(case="complete", peak_bytes=torch.cuda.max_memory_allocated())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("model", "clips", "font", "out"):
        parser.add_argument("--" + flag, type=Path, required=True)
    run(parser.parse_args())
