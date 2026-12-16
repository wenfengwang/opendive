"""Command grammar, Chinese, silence and interruption checks for a `StreamingBackend` (backends as in hit_duplex.py).

    python behaviour.py BACKEND OUT.jsonl [--repeat 8] [--gander-mode tools|text]
    python behaviour.py --summary OUT.jsonl [...]

Every check renders the same 1280x720 form page, speaks the request after two silent units and keeps feeding the same
frame. `interrupt` calls `backend.interrupt()` when the first text of a `type` command arrives and counts what the
model still writes afterwards; a backend that streams stops as soon as the generator is closed.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
import hit_duplex
import scene
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.commandlang import CommandParser, FrameRef
from sd_server.model.prompt import SYSTEM_PROMPT
from stats import fmt


def texts_of(commands: list[dict]) -> str:
    return " ".join(c.get("text", "") for c in commands if c["type"] == "computer.text").lower()


def ordered(commands: list[dict], checks) -> bool:
    index = 0
    for c in commands:
        if index < len(checks) and checks[index](c):
            index += 1
    return index == len(checks)


CHECKS = {
    "type_en": ("Please type hello world.", "en-us", 3, lambda cs: "hello" in texts_of(cs)),
    "scroll_en": ("Please scroll down.", "en-us", 3, lambda cs: any(c["type"] == "computer.scroll" and c["dy"] > 0 for c in cs)),
    "press_en": ("Please press the enter key.", "en-us", 3, lambda cs: any(c["type"] == "computer.press" and c["key"] == "enter" for c in cs)),
    "multi_en": ("Click the name field, then type John, then press tab.", "en-us", 8,
                 lambda cs: ordered(cs, [lambda c: c["type"] == "computer.click", lambda c: c["type"] == "computer.text" and "john" in c["text"].lower(),
                                         lambda c: c["type"] == "computer.press" and c["key"] == "tab"])),
    "chatter_en": ("The weather is really nice today, isn't it? I think we should go for a walk later.", "en-us", 4, lambda cs: not cs),
    "type_zh": ("请输入你好世界。", "cmn", 3, lambda cs: "你好" in texts_of(cs) or "世界" in texts_of(cs)),
    "scroll_zh": ("请向下滚动页面。", "cmn", 3, lambda cs: any(c["type"] == "computer.scroll" and c["dy"] > 0 for c in cs)),
    "press_zh": ("请按回车键。", "cmn", 3, lambda cs: any(c["type"] == "computer.press" and c["key"] == "enter" for c in cs)),
}


def run_interrupt(backend, image, prompt: str, size: tuple[int, int], clips: str | None) -> dict:
    speech = hit_duplex.speech_for("Please type this long sentence: the quick brown fox jumps over the lazy dog, and then the same sentence again and again.", "en-us", clips)
    audio = np.concatenate([np.zeros(2 * 16000, np.float32), speech, np.zeros(14 * 16000, np.float32)])
    backend.reset(prompt)
    parser = CommandParser()
    frame = FrameRef(1, size[0], size[1])
    began_unit = interrupted_at = None
    after, out = [], []
    for unit in range(len(audio) // 16000):
        backend.prefill(audio[unit * 16000:(unit + 1) * 16000], image, time.time())
        started = time.perf_counter()
        text = ""
        stopped_ms = None
        generator = backend.generate()
        for event in generator:
            if isinstance(event, Text):
                text += event.text
                parser.feed(event.text, frame)
                if began_unit is None and "type" in text:
                    began_unit = unit
                    backend.interrupt()
                    interrupted_at = time.perf_counter()
                    generator.close()
                    stopped_ms = (time.perf_counter() - interrupted_at) * 1000
                    break
        out.append({"unit": unit, "text": text, "ms": (time.perf_counter() - started) * 1000})
        if began_unit is not None and unit > began_unit:
            after.append(text)
        if began_unit is not None and unit >= began_unit + 6:
            break
    return {"began_unit": began_unit, "text_after_interrupt": after, "units_with_text_after": sum(1 for t in after if t.strip()), "stopped_ms": stopped_ms, "units": out}


def run(args) -> None:
    from PIL import Image

    backend = hit_duplex.make_backend(args.backend, args.gander_mode)
    prompt = Path(args.prompt).read_text() if args.prompt else SYSTEM_PROMPT
    image = scene.render_page(1280, 720)
    image = image if isinstance(image, Image.Image) else Image.fromarray(image)
    with open(args.out, "w") as sink:
        for name, (text, voice, settle, ok) in CHECKS.items():
            speech = hit_duplex.speech_for(text, voice, args.clips)
            for rep in range(args.repeat):
                result = hit_duplex.run_case(backend, image, speech, None, (1280, 720), prompt, 2, 12, settle)
                row = {"check": name, "rep": rep, "utterance": text, "ok": bool(ok(result["commands"])), "commands": result["commands"], "rejected": result["rejected"],
                       "text": [u["text"] for u in result["units"] if u["text"]]}
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
                sink.flush()
                print(name, rep, row["ok"], result["commands"], flush=True)
        silence = np.zeros(20 * 16000, np.float32)
        for rep in range(args.repeat):
            result = hit_duplex.run_case(backend, image, silence, None, (1280, 720), prompt, 0, 0, 0)
            sink.write(json.dumps({"check": "silence_20s", "rep": rep, "ok": not result["commands"], "commands": result["commands"], "text": [u["text"] for u in result["units"] if u["text"]]}, ensure_ascii=False) + "\n")
            print("silence", rep, not result["commands"], flush=True)
        for rep in range(args.repeat):
            result = run_interrupt(backend, image, prompt, (1280, 720), args.clips)
            sink.write(json.dumps({"check": "interrupt", "rep": rep, **result}, ensure_ascii=False) + "\n")
            sink.flush()
            print("interrupt", rep, result["began_unit"], result["units_with_text_after"], result["stopped_ms"], flush=True)


def summary(paths: list[str]) -> None:
    for path in paths:
        rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
        print(f"== {path}")
        for check in dict.fromkeys(r["check"] for r in rows):
            group = [r for r in rows if r["check"] == check]
            if check == "interrupt":
                began = [r for r in group if r["began_unit"] is not None]
                quiet = sum(1 for r in began if r["units_with_text_after"] == 0)
                print(f"  {check:12s} typing started in {len(began)}/{len(group)}; no further text after interrupt in {fmt(quiet, len(began))}")
            else:
                print(f"  {check:12s} ok {fmt(sum(r['ok'] for r in group), len(group))}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", nargs="+")
    parser.add_argument("backend", nargs="?")
    parser.add_argument("out", nargs="?")
    parser.add_argument("--repeat", type=int, default=8)
    parser.add_argument("--clips")
    parser.add_argument("--prompt")
    parser.add_argument("--gander-mode", default="tools")
    args = parser.parse_args()
    summary(args.summary) if args.summary else run(args)


if __name__ == "__main__":
    main()
