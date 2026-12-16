"""Click hit rate of MiniCPM-o on a case directory made by ground_cases.py, with and without an element list.

    python elements_bench.py MODEL_DIR WEIGHTS_DIR CASES_DIR OUT.jsonl --cond c0|c1 [--reps 5] [--sets synth,desktop] [--list system|text]

c0: the model writes `click X,Y` on a 0..1000 grid from the frame alone (the step 4 prompt).
c3: the model writes `click "description"` (the grounded prompt, no list in its context) and the description is matched to the text of
the extractor's elements by string overlap.
c1: the frame plus the numbered element list of OmniParserExtractor; the model writes `click #ID`.
Each trial replays one spoken request ("Please click <target>.") over the same frame, one unit per second, until the
first click command or `--max-units`. A hit is a click inside the target box; no command, a number outside the list
or an unparseable line is a miss.
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import scene
from sd_server.elements.base import serialize
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.commandlang import CommandParser, FrameRef, place
from sd_server.elements.match import match
from sd_server.model.prompt import ELEMENT_PROMPT, GROUNDED_PROMPT, SYSTEM_PROMPT

SR = 16000


def trial(backend, parser_cls, image, speech, prompt, listing, mode, max_units, lead, header):
    audio = np.concatenate([np.zeros(lead * SR, np.float32), speech, np.zeros(max_units * SR, np.float32)])
    total = lead + int(np.ceil(len(speech) / SR)) + max_units
    backend.reset(prompt + (("\n" + f"{header}\n{listing}") if listing and mode == "system" else ""))
    if listing and mode == "text":
        backend.add_text(f"{header}\n{listing}")
    parser = parser_cls()
    ref = FrameRef(1, image.width, image.height)
    units = []
    for unit in range(total):
        chunk = audio[unit * SR:(unit + 1) * SR]
        if len(chunk) < SR:
            chunk = np.pad(chunk, (0, SR - len(chunk)))
        t0 = time.perf_counter()
        backend.prefill(chunk, image, time.time())
        events = list(backend.generate())
        text = "".join(e.text for e in events if isinstance(e, Text))
        updates = []
        for event in events:
            if isinstance(event, Text):
                updates += parser.feed(event.text, ref)
            elif isinstance(event, (TurnEnd, Listening)):
                updates += parser.finish_line()
        units.append({"unit": unit, "text": text, "ms": (time.perf_counter() - t0) * 1000})
        for u in updates:
            if u["op"] in ("ready", "pick", "ground") and u["command"]["type"] in ("computer.click", "computer.move"):
                return units, u
    return units, None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("weights")
    ap.add_argument("cases")
    ap.add_argument("out")
    ap.add_argument("--cond", required=True, choices=["c0", "c1", "c3"])
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--sets")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--ids", help="file with one case id per line; only these cases run")
    ap.add_argument("--list", default="text", choices=["system", "text"])
    ap.add_argument("--max-units", type=int, default=6)
    ap.add_argument("--lead", type=int, default=1)
    ap.add_argument("--prompt-file", help="system prompt to use instead of the built-in one of the condition")
    ap.add_argument("--header", default="Screen elements:", help="first line of the list text")
    args = ap.parse_args()

    cases = [json.loads(l) for l in (Path(args.cases) / "cases.jsonl").read_text().splitlines()]
    if args.sets:
        cases = [c for c in cases if c["set"] in args.sets.split(",")]
    if args.ids:
        wanted = set(Path(args.ids).read_text().split())
        cases = [c for c in cases if c["id"] in wanted]
    if args.limit:
        cases = cases[:args.limit]
    from sd_server.model.minicpm import MiniCPMBackend

    backend = MiniCPMBackend(args.model)
    extractor = None
    cache: dict[str, tuple] = {}
    if args.cond in ("c1", "c3"):
        from sd_server.elements.omniparser import OmniParserExtractor

        extractor = OmniParserExtractor(args.weights)
    speech_cache: dict[str, np.ndarray] = {}
    prompt = Path(args.prompt_file).read_text() if args.prompt_file else ELEMENT_PROMPT if args.cond == "c1" else GROUNDED_PROMPT if args.cond == "c3" else SYSTEM_PROMPT
    out = Path(args.out)
    done = set()
    if out.exists():
        for l in out.read_text().splitlines():
            r = json.loads(l)
            done.add((r["id"], r["rep"]))
    with out.open("a") as sink:
        for rep in range(args.reps):
            for case in cases:
                if (case["id"], rep) in done:
                    continue
                image = Image.open(Path(args.cases) / case["image"]).convert("RGB")
                if case["target"] not in speech_cache:
                    speech_cache[case["target"]] = scene.speak(f"Please click {case['target']}.")
                listing, elements = None, []
                row = {}
                if extractor:
                    if case["image"] not in cache:
                        els = extractor.extract(image)
                        cache[case["image"]] = (els, serialize(els, image.size), dict(extractor.last))
                    elements, listing, ext = cache[case["image"]]
                    row["extract_ms"] = ext["total_ms"]
                units, update = trial(backend, CommandParser, image, speech_cache[case["target"]], prompt, listing if args.cond == "c1" else None, args.list, args.max_units, args.lead, args.header)
                point, status = None, "none"
                if update is not None:
                    if update["op"] == "ground":
                        chosen = match(update["target"], elements)
                        status = "ok" if chosen else "no_match"
                        if chosen:
                            point = list(chosen.center)
                    elif update["op"] == "pick":
                        chosen = next((e for e in elements if e.id == update["element"]), None)
                        status = "ok" if chosen else "bad_id"
                        if chosen:
                            point = list(chosen.center)
                    else:
                        status = "ok"
                        placed = update["command"]
                        point = [placed["at"][0], placed["at"][1]] if "at" in placed else [placed["x"]["absolute"], placed["y"]["absolute"]]
                x0, y0, x1, y1 = case["box"]
                hit = bool(point and x0 <= point[0] <= x1 and y0 <= point[1] <= y1)
                first = next((u["unit"] for u in units if u["text"].strip()), None)
                row.update({k: case[k] for k in ("id", "set", "group", "target", "box", "size")})
                row.update({"rep": rep, "cond": args.cond, "status": status, "point": point, "hit": hit, "first_text_unit": first,
                            "text": "".join(u["text"] for u in units).strip()[:200], "n_elements": len(elements)})
                sink.write(json.dumps(row) + "\n")
                sink.flush()


if __name__ == "__main__":
    main()
