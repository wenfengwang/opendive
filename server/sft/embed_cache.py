"""Runs the frozen vision and audio towers once per training sample and stores what the language model will read.

    python embed_cache.py MODEL_DIR DATA_ROOT train.jsonl OUT_DIR [--shard I --shards N] [--slices 1] [--prompt FILE]

The audio goes through the duplex wrapper's own streaming path (chunk by chunk, with its encoder state), with the language
model feed stubbed out, so the stored embeddings are the ones inference produces. Each output file holds the vision
embeddings of the frame (slices x 64 x hidden), the audio embedding of every unit, and the target token ids of every unit.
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

SYSTEM_PROMPT_MODULE = "sd_server.model.prompt"


def augment(audio: np.ndarray, rng: random.Random) -> np.ndarray:
    audio = audio * rng.uniform(0.6, 1.4)
    if rng.random() < 0.5:
        snr = rng.uniform(25, 45)
        power = float(np.mean(audio ** 2)) + 1e-6
        audio = audio + np.random.default_rng(rng.randrange(1 << 30)).normal(0, np.sqrt(power / 10 ** (snr / 10)), audio.shape).astype(np.float32)
    return np.clip(audio, -1, 1).astype(np.float32)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("root")
    ap.add_argument("jsonl")
    ap.add_argument("out")
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--slices", type=int, default=1)
    ap.add_argument("--prompt")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--reverse", action="store_true")
    ap.add_argument("--subset", type=int, help="keep a fixed random subset of this many rows")
    args = ap.parse_args()
    root, out = Path(args.root), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    from transformers import AutoModel
    from sd_server.model.prompt import SYSTEM_PROMPT

    prompt = Path(args.prompt).read_text() if args.prompt else SYSTEM_PROMPT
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
    if args.subset:
        rows = random.Random(0).sample(rows, args.subset)
    rows = rows[args.shard::args.shards][: args.limit]
    if args.reverse:
        rows.reverse()
    started = time.time()
    for n, row in enumerate(rows):
        path = out / f"{row['id']}.pt"
        if path.exists():
            continue
        rng = random.Random(row["id"])
        speech = None
        if row["utterance"]:
            speech = np.load(root / "audio" / f"{row['id']}.npy")
        audio, answer = layout.timeline(speech, rng.uniform(1.0, 3.0))
        audio = augment(audio, rng) if rng.random() < 0.7 else audio
        n_units = len(audio) // layout.SAMPLE_RATE
        frame = Image.open(root / row["frame"]).convert("RGB")
        memo.clear()
        with torch.no_grad():
            processed = duplex.processor.process_image([frame], max_slice_nums=args.slices)
            vis = model.get_vision_embedding(processed.to("cuda") if hasattr(processed, "to") else processed)[0].detach().cpu().to(torch.bfloat16)
            duplex.prepare(prefix_system_prompt=prompt)
            units = []
            for u in range(n_units):
                chunk = audio[u * layout.SAMPLE_RATE:(u + 1) * layout.SAMPLE_RATE]
                captured.pop("audio", None)
                result = duplex.streaming_prefill(audio_waveform=chunk, frame_list=[frame], max_slice_nums=args.slices, batch_vision_feed=False)
                assert result["success"], result
                units.append(captured["audio"].to(torch.bfloat16))
        torch.save({"id": row["id"], "vis": vis, "audio": units, "targets": layout.unit_targets(tok, row["command"], n_units, answer), "answer": answer}, path)
        if n % 100 == 0:
            print(n, len(rows), f"{(time.time() - started) / (n + 1):.2f}s/sample", flush=True)


if __name__ == "__main__":
    main()
