"""Caches the vision and audio embeddings of the behaviour trajectories made by build_v3.py.

    python embed_cache_v3.py MODEL_DIR DATA_ROOT v3train.jsonl OUT_DIR [--shard I --shards N] [--limit N]

Like embed_cache.py, but a trajectory has several frames, per unit text (command results, the interrupt note) and
unit plans compiled from its ops (layout.compile_units) once the length of every spoken segment is known.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import layout
from embed_cache import augment


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("root")
    ap.add_argument("jsonl")
    ap.add_argument("out")
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()
    root, out = Path(args.root), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    from transformers import AutoModel
    from sd_server.model.prompt import GROUNDED_PROMPT, SYSTEM_PROMPT

    model = AutoModel.from_pretrained(args.model, trust_remote_code=True, attn_implementation="sdpa", torch_dtype=torch.bfloat16).eval()
    for name, child in model.named_children():
        if name != "llm":
            child.cuda()
    model.llm.model.embed_tokens.cuda()
    duplex = model.as_duplex(device="cuda", generate_audio=False)
    tok = duplex.tokenizer
    duplex.decoder.feed = lambda *a, **k: (None, None)

    captured: dict[str, torch.Tensor] = {}
    original = model.get_audio_embedding_streaming

    def spy(*a, **k):
        result = original(*a, **k)
        captured["audio"] = torch.cat([t for g in result for t in g], dim=0).detach().cpu()
        return result

    model.get_audio_embedding_streaming = spy
    memo: dict = {}
    process_image, get_vision = duplex.processor.process_image, model.get_vision_embedding

    def process_once(frames, **k):
        key = ("p", id(frames[0]), tuple(sorted(k.items())))
        if key not in memo:
            memo[key] = process_image(frames, **k)
        return memo[key]

    def vision_once(processed):
        key = ("v", id(processed))
        if key not in memo:
            memo[key] = get_vision(processed)
        return memo[key]

    duplex.processor.process_image = process_once
    model.get_vision_embedding = vision_once

    rows = [json.loads(line) for line in open(root / args.jsonl)]
    rows = rows[args.shard::args.shards][: args.limit]
    started = time.time()
    for n, row in enumerate(rows):
        path = out / f"{row['id']}.pt"
        if path.exists():
            continue
        rng = random.Random(row["id"])
        waves = {op["key"]: np.load(root / "audio" / f"{op['key']}.npy") for op in row["ops"] if op["op"] == "say"}
        compiled = layout.compile_units(tok, row["ops"], {k: len(w) / layout.SAMPLE_RATE for k, w in waves.items()})
        audio, n_units = layout.timeline_audio(compiled, waves)
        audio = augment(audio, rng) if rng.random() < 0.7 else audio
        frames = [Image.open(root / f).convert("RGB") for f in row["frames"]]
        memo.clear()
        prompt = GROUNDED_PROMPT if row["prompt"] == "ground" else SYSTEM_PROMPT
        with torch.no_grad():
            vis = []
            for frame in frames:
                processed = duplex.processor.process_image([frame], max_slice_nums=1)
                vis.append(model.get_vision_embedding(processed.to("cuda"))[0].detach().cpu().to(torch.bfloat16))
            duplex.prepare(prefix_system_prompt=prompt)
            units = []
            for u, plan in enumerate(compiled["units"]):
                chunk = audio[u * layout.SAMPLE_RATE:(u + 1) * layout.SAMPLE_RATE]
                captured.pop("audio", None)
                result = duplex.streaming_prefill(
                    audio_waveform=chunk, frame_list=[frames[plan["frame"]]], text_list=[plan["text"]] if plan["text"] else None,
                    max_slice_nums=1, batch_vision_feed=False,
                )
                assert result["success"], result
                units.append(captured["audio"].to(torch.bfloat16))
        torch.save({
            "id": row["id"], "kind": row["kind"], "prompt": row["prompt"], "frames_vis": vis, "unit_frame": [p["frame"] for p in compiled["units"]],
            "audio": units, "text": [p["text"] for p in compiled["units"]], "targets": [p["target"] for p in compiled["units"]],
        }, path)
        if n % 100 == 0:
            print(n, len(rows), f"{(time.time() - started) / (n + 1):.2f}s/sample", flush=True)


if __name__ == "__main__":
    main()
