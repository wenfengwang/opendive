"""Speech for generated tasks, in voices of the voice bank other than the two evaluation voices.

    PYTHONPATH=tools:src python -m route_c.tts OUT_DIR --start 0 --count 8000

Several processes can share the work: `--shard I --shards N` takes every N-th seed into OUT_DIR/shardI. Writes OUT_DIR/index.json in the format of `closed_loop.tts` (sentence -> wav file) plus OUT_DIR/voices.json (sentence -> voice id,
rate, disfluency). The voice, rate and disfluency follow from the sentence, so a sentence always sounds the same. Needs `piper-tts`
and the Piper voices under VOICES_HOME.
"""

import argparse
import hashlib
import json
import random
from pathlib import Path

EVALUATION_VOICES = frozenset({"piper-lessac", "piper-huayan"})


def choose(bank, text: str, lang: str):
    from voices.style import Style

    rng = random.Random(int(hashlib.sha1(text.encode()).hexdigest()[:12], 16))
    voice = bank.sample(lang, rng, engine="piper", exclude=set(EVALUATION_VOICES))
    style = Style(rate=round(rng.uniform(0.88, 1.15), 2), disfluency=0.3 if rng.random() < 0.12 else 0.0)
    return voice, style


def main() -> None:
    from voices import audio as au
    from voices.bank import VoiceBank

    from .gen import generate
    from .leak import verdict

    p = argparse.ArgumentParser()
    p.add_argument("out")
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--count", type=int, default=1000)
    p.add_argument("--shard", type=int, default=0)
    p.add_argument("--shards", type=int, default=1)
    args = p.parse_args()
    out = Path(args.out) / f"shard{args.shard}" if args.shards > 1 else Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    index = json.loads((out / "index.json").read_text()) if (out / "index.json").exists() else {}
    used = json.loads((out / "voices.json").read_text()) if (out / "voices.json").exists() else {}
    bank = VoiceBank.load()
    made = 0
    for seed in range(args.start + args.shard, args.start + args.count, args.shards):
        g = generate(seed)
        for text in (g.sentence, g.cue):
            if not text or text in index or not verdict(text)[0]:
                continue
            voice, style = choose(bank, text, g.lang)
            name = hashlib.sha1(text.encode()).hexdigest()[:12] + ".wav"
            au.write_wav(out / name, voice.synthesize(text, style))
            index[text] = name
            used[text] = {"voice": voice.id, "rate": style.rate, "disfluency": style.disfluency}
            made += 1
            if made % 50 == 0:
                (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=0))
                (out / "voices.json").write_text(json.dumps(used, ensure_ascii=False, indent=0))
                print(f"{made} clips, seed {seed}", flush=True)
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=0))
    (out / "voices.json").write_text(json.dumps(used, ensure_ascii=False, indent=0))
    print(f"done: {made} new clips, {len(index)} in the index")


if __name__ == "__main__":
    main()
