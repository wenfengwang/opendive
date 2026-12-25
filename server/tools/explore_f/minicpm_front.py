"""Does MiniCPM-o 4.5's own listen/speak decision work as an end-of-request signal?

    python minicpm_front.py OUT.json [--clips DIR] [--limit N]

Runs on the Piper held-out sets of cast.py with one-second units, the way the model is driven in duplex mode: every unit carries the
same page and one second of audio. A request counts as taken (the model "speaks") when it stops listening in the silence that follows;
`speak_after_s` counts one-second units from the one in which the speech ended (0: that very unit). Needs the MiniCPM environment of track D (SD_MINICPM_MODEL).
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1] / "explore_d"))
import cast
import scene
from fast_minicpm import FastMiniCPM
from sd_server.model.backend import Listening, Text
from sd_server.model.prompt import SYSTEM_PROMPT


def run_text(backend, page, speech: np.ndarray, silence_after: int = 3) -> dict:
    audio = np.concatenate([np.zeros(16000, np.float32), speech])
    units = int(np.ceil(len(audio) / 16000))
    audio = np.concatenate([audio, np.zeros(units * 16000 - len(audio), np.float32), np.zeros(silence_after * 16000, np.float32)])
    speech_end_unit = units
    backend.reset(SYSTEM_PROMPT)
    spoke_at, text, per_unit = None, "", []
    for u in range(len(audio) // 16000):
        backend.prefill(audio[u * 16000:(u + 1) * 16000], page, time.time())
        events = list(backend.generate())
        listened = any(isinstance(e, Listening) for e in events)
        said = "".join(e.text for e in events if isinstance(e, Text))
        per_unit.append({"unit": u, "listen": listened, "text": said})
        if u >= speech_end_unit - 1 and not listened and spoke_at is None:
            spoke_at = u - (speech_end_unit - 1)
        if said:
            text += said
    return {"speak_after_s": spoke_at, "text": text, "units": per_unit}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--clips", default=str(Path.home() / "work/trackF/clips"))
    parser.add_argument("--limit", type=int, default=24)
    args = parser.parse_args()
    clips = Path(args.clips)
    index = json.loads((clips / "clips.json").read_text())
    backend = FastMiniCPM(os.environ["SD_MINICPM_MODEL"])
    page = scene.render_page(1280, 720)
    rows = []
    for lang in ("en", "zh"):
        sets = {"unfinished": cast.HELD_OUT[lang]["unfinished"], "finished": cast.HELD_OUT[lang]["finished"], "full click request": [cast.full(lang, t) for t in cast.BUTTON],
                "chatter": cast.CHATTER[lang]}
        for kind, texts in sets.items():
            for text in texts[:args.limit]:
                speech = scene.load_audio(str(clips / index[text]["file"]))
                row = {"lang": lang, "kind": kind, "text": text, **run_text(backend, page, speech)}
                rows.append(row)
                print(lang, kind, text, row["speak_after_s"], repr(row["text"][:40]), flush=True)
    Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
