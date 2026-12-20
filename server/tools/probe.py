"""Feeds a rendered page and synthetic speech to the MiniCPM backend and prints what it writes per unit.

    python probe.py MODEL_DIR "click the blue button" [--prompt FILE] [--units N] [--lead N] [--out FILE]
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import scene
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.commandlang import CommandParser, FrameRef
from sd_server.model.minicpm import MiniCPMBackend
from sd_server.model.prompt import SYSTEM_PROMPT


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("utterance")
    parser.add_argument("--prompt")
    parser.add_argument("--units", type=int, default=12)
    parser.add_argument("--lead", type=int, default=2, help="silent units before the speech")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--out")
    args = parser.parse_args()

    prompt = Path(args.prompt).read_text() if args.prompt else SYSTEM_PROMPT
    backend = MiniCPMBackend(args.model)
    page = scene.render_page(args.width, args.height)
    speech = scene.speak(args.utterance)
    audio = np.concatenate([np.zeros(args.lead * 16000, np.float32), speech, np.zeros(args.units * 16000, np.float32)])
    backend.reset(prompt)
    commands = CommandParser()
    rows = []
    for unit in range(args.units):
        chunk = audio[unit * 16000:(unit + 1) * 16000]
        started = time.perf_counter()
        backend.prefill(chunk, page, time.time())
        prefilled = time.perf_counter()
        events = list(backend.generate())
        done = time.perf_counter()
        text = "".join(e.text for e in events if isinstance(e, Text))
        updates = []
        for event in events:
            if isinstance(event, Text):
                updates += commands.feed(event.text, FrameRef(1, args.width, args.height))
            elif isinstance(event, TurnEnd):
                updates += commands.finish_line()
        ready = [u["command"] for u in updates if u["op"] == "ready"]
        row = {"unit": unit, "speech": bool(np.abs(chunk).max() > 0.01), "listen": any(isinstance(e, Listening) for e in events),
               "text": text, "turn_end": any(isinstance(e, TurnEnd) for e in events), "ready": ready,
               "prefill_ms": (prefilled - started) * 1000, "generate_ms": (done - prefilled) * 1000}
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    print("rejected:", commands.rejected)
    if args.out:
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
