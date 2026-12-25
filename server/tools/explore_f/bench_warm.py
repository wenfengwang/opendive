"""Cost of a first answer with and without the frame already prefilled by `OpenAIChat.warm`, one request at a time.

    python bench_warm.py OUT.json [--n 16] [--clips DIR] [--url URL]
"""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
import cast
import scenarios
import scene
from sd_server.model import prompt as prompts
from sd_server.model.openai_chat import OpenAIChat


def timed(chat, image, audio, history=None):
    started = time.perf_counter()
    first = None
    text = ""
    for piece in chat(prompts.TURN_PROMPT, image, audio, [], history):
        if first is None:
            first = (time.perf_counter() - started) * 1000
        text += piece
    return {"first_ms": first, "total_ms": (time.perf_counter() - started) * 1000, "text": text}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--n", type=int, default=16)
    parser.add_argument("--clips", default=str(Path.home() / "work/trackF/clips"))
    parser.add_argument("--url", default="http://127.0.0.1:8000/v1")
    args = parser.parse_args()
    clips = Path(args.clips)
    index = json.loads((clips / "clips.json").read_text())
    chat = OpenAIChat(args.url, "qwen3omni", max_tokens=32)
    rows = []
    for k in range(args.n):
        target = list(cast.BUTTON)[k % 4]
        text = cast.full("en" if k % 2 == 0 else "zh", target)
        speech = scene.load_audio(str(clips / index[text]["file"]))
        audio = np.concatenate([speech, np.zeros(4000, np.float32)])
        layout = "default" if target in ("Submit", "Cancel") else "small"
        for mode in ("cold", "warm") if k % 2 == 0 else ("warm", "cold"):
            image, _ = scenarios.page(layout, 5000 + 2 * k + (mode == "warm"))
            if mode == "warm":
                started = time.perf_counter()
                chat.warm(prompts.TURN_PROMPT, image)
                warm_ms = (time.perf_counter() - started) * 1000
                time.sleep(0.3)
            result = timed(chat, image, audio)
            rows.append({"mode": mode, **result, **({"warm_ms": warm_ms} if mode == "warm" else {})})
    Path(args.out).write_text(json.dumps(rows, indent=1))
    for mode in ("cold", "warm"):
        sel = [r for r in rows if r["mode"] == mode]
        print(mode, "first token p50 %.0f ms, total p50 %.0f ms, n=%d" % (statistics.median(r["first_ms"] for r in sel), statistics.median(r["total_ms"] for r in sel), len(sel)))
    print("warm request p50 %.0f ms" % statistics.median(r["warm_ms"] for r in rows if r["mode"] == "warm"))


if __name__ == "__main__":
    main()
