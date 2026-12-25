"""How often the model answers `wait` to prefixes of requests, with a given prompt.

    python verdict_eval.py OUT.json PROMPT_NAME [--clips DIR] [--url URL]
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
import cast
import scene
from sd_server.model import prompt as prompts
from sd_server.model.openai_chat import OpenAIChat
from stats import wilson


def sets():
    out = {}
    for lang in ("en", "zh"):
        prefixes = [cast.split(lang, t)[0] for t in cast.BUTTON]
        out[(lang, "scenario prefix")] = (sorted(set(prefixes)), True)
        out[(lang, "held-out unfinished")] = (cast.HELD_OUT[lang]["unfinished"], True)
        out[(lang, "held-out finished")] = (cast.HELD_OUT[lang]["finished"], False)
        out[(lang, "full click request")] = ([cast.full(lang, t) for t in cast.BUTTON], False)
        out[(lang, "chatter")] = (cast.CHATTER[lang], False)
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("prompt")
    parser.add_argument("--clips", default=str(Path.home() / "work/trackF/clips"))
    parser.add_argument("--url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--layouts", type=int, default=1)
    parser.add_argument("--judge", action="store_true")
    args = parser.parse_args()
    clips = Path(args.clips)
    index = json.loads((clips / "clips.json").read_text())
    chat = OpenAIChat(args.url, "qwen3omni", max_tokens=4 if args.judge else 24)
    prompt = getattr(prompts, args.prompt)
    pages = [scene.render_page(1280, 720, scene.LAYOUTS[name](1280, 720)) for name in ("default", "small")][:args.layouts]
    rows = []
    for (lang, kind), (texts, wants_wait) in sets().items():
        for text in texts:
            speech = scene.load_audio(str(clips / index[text]["file"]))
            audio = np.concatenate([np.zeros(8000, np.float32), speech, np.zeros(4000, np.float32)])
            for page in pages:
                started = time.perf_counter()
                answer = "".join(chat(prompt, None if args.judge else page, audio, [], [])).strip()
                waited = answer.lower().startswith("unfinished") if args.judge else answer == "wait"
                rows.append({"lang": lang, "kind": kind, "text": text, "wants_wait": wants_wait, "answer": answer, "waited": waited, "ms": (time.perf_counter() - started) * 1000})
    Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    for key in sets():
        group = [r for r in rows if (r["lang"], r["kind"]) == key]
        ok = sum(r["waited"] == r["wants_wait"] for r in group)
        lo, hi = wilson(ok, len(group))
        print(f"{key[0]} {key[1]:22s} correct {ok}/{len(group)} [{lo:.0%},{hi:.0%}]")


if __name__ == "__main__":
    main()
