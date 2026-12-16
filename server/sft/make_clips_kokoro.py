"""Speech clips for tools/scenario.py (--audio-dir) from Kokoro-82M: one wav per text and a clips.json that maps text to file.

    python make_clips_kokoro.py OUT_DIR VOICE [--lang en|zh] TEXT [TEXT ...]
"""

import argparse
import json
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro import KPipeline


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("voice")
    ap.add_argument("--lang", default="en")
    ap.add_argument("texts", nargs="+")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    index_path = out / "clips.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {}
    pipe = KPipeline(lang_code="z" if args.lang == "zh" else "a", repo_id="hexgrad/Kokoro-82M")
    for i, text in enumerate(args.texts):
        wave = np.concatenate([a.numpy() for _, _, a in pipe(text, voice=args.voice, speed=1.0)])
        name = f"clip_{len(index)}.wav"
        sf.write(out / name, wave, 24000)
        index[text] = name
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
