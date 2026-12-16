"""Feeds speech clips and a rendered page straight to the MiniCPM backend, as fast as the model runs, and prints what it writes per prompt.

    python prompt_probe.py MODEL_DIR OUT.json --clips WAV[,WAV...] --prompts FILE[,FILE...] [--reps 3] [--units 18] [--lead 3] [--layout default]
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import scene
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.commandlang import CommandParser, FrameRef
from sd_server.model.minicpm import MiniCPMBackend


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("out")
    parser.add_argument("--clips", required=True)
    parser.add_argument("--prompts", required=True)
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--units", type=int, default=18)
    parser.add_argument("--lead", type=int, default=3)
    parser.add_argument("--layout", default="default")
    parser.add_argument("--window", default="basic")
    args = parser.parse_args()

    backend = MiniCPMBackend(args.model, window=args.window)
    buttons = scene.LAYOUTS[args.layout](1280, 720)
    page = scene.render_page(1280, 720, buttons)
    results = []
    for prompt_file in args.prompts.split(","):
        prompt = Path(prompt_file).read_text()
        for clip in args.clips.split(","):
            speech = scene.load_audio(clip)
            audio = np.concatenate([np.zeros(args.lead * 16000, np.float32), speech, np.zeros(args.units * 16000, np.float32)])
            for rep in range(args.reps):
                backend.reset(prompt)
                commands = CommandParser()
                texts, ready = [], []
                for unit in range(args.units):
                    backend.prefill(audio[unit * 16000:(unit + 1) * 16000], page, 0.0)
                    for event in backend.generate():
                        if isinstance(event, Text):
                            texts.append((unit, event.text))
                            updates = commands.feed(event.text, FrameRef(1, 1280, 720))
                        elif isinstance(event, (TurnEnd, Listening)):
                            updates = commands.finish_line()
                        else:
                            updates = []
                        ready += [u for u in updates if u["op"] in ("ready", "ground")]
                results.append({"prompt": prompt_file, "clip": clip, "rep": rep, "texts": texts, "commands": ready, "rejected": commands.rejected})
                print(Path(prompt_file).name, Path(clip).name, rep, "|", "".join(t for _, t in texts)[:150].replace("\n", "\\n"), flush=True)
    Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
