"""smoke.py's WebRTC loop with a turn-based model served over an OpenAI-compatible endpoint (SD_OPENAI_URL, SD_OPENAI_MODEL, SD_OPENAI_EXTRA).

    python e2e_turn.py REPORT.json --utterance "Please click the blue Submit button." --target Submit [--seed 3]
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import smoke
from sd_server.model.openai_chat import OpenAIChat
from sd_server.model.turn import TurnBackend


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("report")
    parser.add_argument("--utterance", default="Please click the blue Submit button.")
    parser.add_argument("--seconds", type=float, default=16)
    parser.add_argument("--lead", type=float, default=4)
    parser.add_argument("--unit-seconds", type=float, default=1.0)
    parser.add_argument("--layout", default="default")
    parser.add_argument("--target")
    parser.add_argument("--voice", default="en-us")
    parser.add_argument("--interrupt-after", type=float)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--silence-units", type=int, default=1)
    parser.add_argument("--prompt")
    parser.add_argument("--pause", type=float, help="split the request in two at 'click' with this many seconds of silence in between")
    args = parser.parse_args()
    args.model = None
    if args.pause:
        import numpy as np

        first, second = args.utterance.split(" click ", 1)
        speak = smoke.scene.speak
        smoke.scene.speak = lambda text, **kw: np.concatenate([speak(first + " click", **kw), np.zeros(int(args.pause * 16000), np.float32), speak(second, **kw)])
    if args.prompt:
        smoke.SYSTEM_PROMPT = Path(args.prompt).read_text()
    backend = TurnBackend(OpenAIChat(os.environ.get("SD_OPENAI_URL", "http://127.0.0.1:8000/v1"), os.environ["SD_OPENAI_MODEL"],
                                     extra=json.loads(os.environ.get("SD_OPENAI_EXTRA", "{}"))), silence_units=args.silence_units)
    report = asyncio.run(smoke.run(args, backend=backend))
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    print(json.dumps({k: report[k] for k in ("utterance", "connect_ms", "first_ready_after_speech_end_ms", "skipped_units")}))
    for c in report["commands"]:
        print(c["command_id"], c["command"], f"recv@{c['received_at']:.2f}s", f"frame_age={c['frame_age_ms']:.0f}ms", c["gate"], "hit" if c["hit_target"] else ("miss" if c["hit_target"] is False else ""))


if __name__ == "__main__":
    main()
