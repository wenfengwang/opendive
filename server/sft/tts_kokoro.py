"""Synthesizes the spoken request of every sample with Kokoro-82M (Apache-2.0), several voices, to 16 kHz float32 .npy.

    python tts_kokoro.py DATA_ROOT train.jsonl eval.jsonl eval_ood.jsonl [--workers 8]

Runs in its own environment (kokoro, misaki[zh,en], scipy). Output: DATA_ROOT/audio/{id}.npy; samples with an empty
utterance get no file. The voice and speed are drawn from a hash of the id, so reruns are identical.
"""

import argparse
import hashlib
import json
import multiprocessing as mp
import random
import sys
from pathlib import Path

import numpy as np

EN_VOICES = ["af_heart", "af_bella", "af_nicole", "af_sarah", "am_adam", "am_michael", "bf_emma", "bm_george"]
ZH_VOICES = ["zf_xiaobei", "zf_xiaoni", "zf_xiaoxiao", "zf_xiaoyi", "zm_yunjian", "zm_yunxi", "zm_yunyang"]

_pipes: dict = {}


def pipe(lang: str):
    from kokoro import KPipeline

    if lang not in _pipes:
        _pipes[lang] = KPipeline(lang_code="z" if lang == "zh" else "a", repo_id="hexgrad/Kokoro-82M")
    return _pipes[lang]


def render(job: tuple[str, str, str, Path]) -> str:
    from scipy.signal import resample_poly

    sid, text, lang, out = job
    if out.exists():
        return sid
    rng = random.Random(int(hashlib.sha1(sid.encode()).hexdigest()[:8], 16))
    voice = rng.choice(ZH_VOICES if lang == "zh" else EN_VOICES)
    speed = rng.uniform(0.9, 1.15)
    parts = [a.numpy() for _, _, a in pipe(lang)(text, voice=voice, speed=speed)]
    wav = np.concatenate(parts) if parts else np.zeros(8000, np.float32)
    np.save(out, resample_poly(wav, 2, 3).astype(np.float32))
    return sid


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("lists", nargs="+")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    root = Path(args.root)
    (root / "audio").mkdir(exist_ok=True)
    jobs = []
    for name in args.lists:
        for line in open(root / name):
            r = json.loads(line)
            if r["utterance"]:
                jobs.append((r["id"], r["utterance"], r["lang"], root / "audio" / f"{r['id']}.npy"))
    print(len(jobs), "utterances", flush=True)
    import torch

    torch.set_num_threads(1)
    with mp.get_context("spawn").Pool(args.workers) as pool:
        for i, _ in enumerate(pool.imap_unordered(render, jobs, chunksize=8)):
            if i % 500 == 0:
                print(i, flush=True)


if __name__ == "__main__":
    main()
