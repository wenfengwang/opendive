"""Runs eval cases through the MiniCPM backend exactly as the server does (unit by unit, speech in the audio channel).

    python eval_duplex.py MODEL_DIR DATA_ROOT OUT.jsonl eval.jsonl [eval_ood.jsonl ...] [--lora DIR] [--limit N] [--per-set N]

Each case: 2 to 3 s of silence, the spoken request, then silence until the model closes a turn and one more unit (at most
8 units after the speech). Greedy decoding. One output row per case with the raw text, the parsed commands, and whether the
first click landed inside the target box.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import layout
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.commandlang import CommandParser, FrameRef
from sd_server.model.prompt import SYSTEM_PROMPT

POINTS = ("computer.click", "computer.move")


def batch_prepare(backend) -> None:
    """The wrapper feeds the system prompt one token at a time; feed it as one block, which gives the same cache."""
    import torch

    decoder = backend.duplex.decoder
    feed, register = decoder.feed, decoder.register_system_prompt
    held: list = []
    state = {"on": False}

    def buffered(embeds, return_logits=False):
        if state["on"]:
            held.append(embeds)
            return None, None
        return feed(embeds, return_logits=return_logits)

    def flush_then_register():
        if held:
            state["on"] = False
            feed(torch.cat(held, dim=0))
            held.clear()
        register()

    decoder.feed = buffered
    decoder.register_system_prompt = flush_then_register
    prepare = backend.duplex.prepare

    def prepare_batched(*a, **k):
        state["on"] = True
        try:
            return prepare(*a, **k)
        finally:
            state["on"] = False

    backend.duplex.prepare = prepare_batched


def point_of(command: dict, size: list[int]) -> tuple[float, float] | None:
    if command["type"] == "computer.click":
        return command["at"][0], command["at"][1]
    if command["type"] == "computer.move":
        return command["x"]["absolute"], command["y"]["absolute"]
    return None


def parse_gold(text: str, size: list[int]) -> dict | None:
    parser = CommandParser()
    updates = parser.feed(text, FrameRef(1, size[0], size[1])) + parser.finish_line()
    ready = [u["command"] for u in updates if u["op"] == "ready"]
    return ready[0] if ready else None


def run_case(backend, root: Path, row: dict, prompt: str, rng: random.Random) -> dict:
    frame = Image.open(root / row["frame"]).convert("RGB")
    speech = np.load(root / "audio" / f"{row['id']}.npy") if row["utterance"] else None
    lead = rng.uniform(2.0, 3.0)
    audio, _ = layout.timeline(speech, lead)
    end_s = lead + (len(speech) / layout.SAMPLE_RATE if speech is not None else 0.0)
    audio = np.concatenate([audio, np.zeros(8 * layout.SAMPLE_RATE, np.float32)])
    parser = CommandParser()
    ref = FrameRef(1, frame.width, frame.height)
    backend.reset(prompt)
    texts, ready, tokens, timing = [], [], [], []
    first_unit = None
    closed_at = None
    for u in range(len(audio) // layout.SAMPLE_RATE):
        if closed_at is not None and u > closed_at + 1:
            break
        if u > end_s + 8:
            break
        t0 = time.perf_counter()
        backend.prefill(audio[u * layout.SAMPLE_RATE:(u + 1) * layout.SAMPLE_RATE], frame, 0.0)
        t1 = time.perf_counter()
        events = list(backend.generate())
        t2 = time.perf_counter()
        timing.append([(t1 - t0) * 1000, (t2 - t1) * 1000])
        tokens.append(backend.trace[-1]["tokens"])
        for e in events:
            if isinstance(e, Text):
                texts.append(e.text)
                new = parser.feed(e.text, ref)
            elif isinstance(e, TurnEnd):
                new = parser.finish_line()
                closed_at = u if closed_at is None else closed_at
            else:
                continue
            for update in new:
                if update["op"] == "ready":
                    ready.append(update["command"])
                    first_unit = u if first_unit is None else first_unit
    gold = parse_gold(row["command"], [frame.width, frame.height]) if row["command"] else None
    result = {"id": row["id"], "source": row["source"], "kind": row["kind"], "lang": row["lang"], "utterance": row["utterance"], "gold": row["command"],
              "text": "".join(texts), "ready": ready, "rejected": parser.rejected, "first_unit": first_unit, "speech_end_s": end_s,
              "answer_delay_s": None if first_unit is None else first_unit + 1 - end_s, "unit_ms": timing, "tokens": tokens[-6:]}
    if row["kind"] == "point" and ready:
        p = point_of(ready[0], row["size"])
        x0, y0, x1, y1 = (row["box"][0] * frame.width, row["box"][1] * frame.height, row["box"][2] * frame.width, row["box"][3] * frame.height)
        result["point"] = p
        result["hit"] = bool(p and x0 <= p[0] <= x1 and y0 <= p[1] <= y1)
        if p:
            result["miss_px"] = max(x0 - p[0], p[0] - x1, y0 - p[1], p[1] - y1, 0.0)
        result["verb_ok"] = bool(gold and ready[0]["type"] == gold["type"] and ready[0].get("count") == gold.get("count") and ready[0].get("button") == gold.get("button"))
    elif row["kind"] == "point":
        result["hit"] = False
    if row["kind"] == "text":
        result["exact"] = bool(ready and gold and ready[0] == gold)
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("root")
    ap.add_argument("out")
    ap.add_argument("lists", nargs="+")
    ap.add_argument("--lora")
    ap.add_argument("--slices", type=int, default=1)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--per-set", type=int, help="cap per (source, lang)")
    ap.add_argument("--prompt")
    args = ap.parse_args()
    root = Path(args.root)
    rows = [json.loads(line) for name in args.lists for line in open(root / name)]
    if args.per_set:
        seen: dict = {}
        kept = []
        for r in rows:
            key = (r["source"], r["lang"], r["kind"])
            if seen.get(key, 0) < args.per_set:
                seen[key] = seen.get(key, 0) + 1
                kept.append(r)
        rows = kept
    rows = rows[: args.limit]
    prompt = Path(args.prompt).read_text() if args.prompt else SYSTEM_PROMPT
    from sd_server.model.minicpm import MiniCPMBackend

    t0 = time.time()
    backend = MiniCPMBackend(args.model, lora=args.lora, slices=args.slices, decode_mode="greedy")
    batch_prepare(backend)
    print(f"loaded in {time.time() - t0:.1f}s, {len(rows)} cases", flush=True)
    rng = random.Random(5)
    with open(args.out, "w") as sink:
        for n, row in enumerate(rows):
            sink.write(json.dumps(run_case(backend, root, row, prompt, rng), ensure_ascii=False) + "\n")
            sink.flush()
            if n % 50 == 0:
                print(n, flush=True)


if __name__ == "__main__":
    main()
