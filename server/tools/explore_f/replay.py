"""Replays scenario audio against a backend at real speed, one 0.25 s unit at a time, the way the engine drives it.

    python replay.py OUT_DIR METHOD [METHOD ...] [--clips DIR] [--url URL] [--workers 3] [--reps 8] [--scenario NAME ...]

Writes OUT_DIR/runs_METHOD.jsonl, one row per run with every command the backend let through and when. Times are seconds
since the start of the audio; the backend gets the same unit audio the engine would feed it. Rows already present are skipped.
"""

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
import methods
import scenarios
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.commandlang import CommandParser, FrameRef

SETTLE = 1.0
RESULT_DELAY = 0.1


def inside(box, point) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def native_chunks(audio, unit):
    start, i = 0, 1
    duration = len(audio) / 16000
    while start < len(audio):
        end = min(i * unit, duration)
        stop = len(audio) if end == duration else int(end * 16000)
        yield end, audio[start:stop]
        start, i = stop, i + 1


def run_one(method: dict, case: dict, config: dict, *, steps: list | None = None) -> dict:
    backend, prompt = method["build"](config)
    backend.reset(prompt)
    parser = CommandParser()
    ref = FrameRef(1, 1280, 720)
    unit = method.get("unit", 0.25)
    chunk = int(unit * 16000)
    native = method["name"] == "native"
    wave = case["audio"]
    chunks = native_chunks(wave, unit) if native else (((i + 1) * unit, wave[i * chunk:(i + 1) * chunk]) for i in range(len(wave) // chunk))
    commands, results, texts_due = [], [], []
    started = time.perf_counter()
    last_command = None
    for u, (end, audio) in enumerate(chunks):
        wait = started + end - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        now = time.perf_counter() - started
        if steps is not None:
            step = {"t": end, "started_wall": time.time(), "behind": now - end, "audio_samples": len(audio), "ready_ids": []}
        # A slow decode must not move a later reply into an earlier native snapshot.
        cutoff = min(now, end) if native else now
        for due, text in list(texts_due):
            if due <= cutoff:
                backend.add_text(text)
                texts_due.remove((due, text))
        backend.prefill(audio, case["image"], end)
        for event in backend.generate():
            at = time.perf_counter() - started
            updates = []
            if isinstance(event, Text):
                updates = parser.feed(event.text, ref)
            elif isinstance(event, (TurnEnd, Listening)):
                updates = parser.finish_line()
            for update in updates:
                if update["op"] != "ready":
                    continue
                command = update["command"]
                row = {"t": at, "unit": u, "type": command["type"]}
                if steps is not None:
                    step["ready_ids"].append(update["command_id"])
                    row.update(id=update["command_id"], parsed_wall=time.time())
                if "at" in command:
                    row["at"] = command["at"]
                    row["hit"] = next((label for label, box in case["boxes"].items() if inside(box, command["at"])), None)
                commands.append(row)
                if command["type"] not in ("computer.move", "computer.label"):
                    last_command = at
                if command["type"] in ("computer.click", "computer.move"):
                    x, y = command["at"] if "at" in command else (command["x"]["absolute"], command["y"]["absolute"])
                    texts_due.append((at + RESULT_DELAY, f"Command results: {update['command_id']} {command['type'].removeprefix('computer.')} at {x},{y}: succeeded"))
        if steps is not None:
            step.update(finished_wall=time.time(), ms=(time.perf_counter() - started - now) * 1000)
            steps.append(step)
        if last_command is not None and time.perf_counter() - started - last_command > SETTLE and end > case["t_end"]:
            break
    time.sleep(0.05)
    trace = backend.trace + getattr(getattr(backend, "policy", None), "trace", [])
    return {"method": method["name"], "id": case["id"], "scenario": case["scenario"], "lang": case["lang"], "target": case["target"], "detail": case["detail"],
            "t_end": case["t_end"], "commands": commands, "trace": [{k: v for k, v in t.items() if k != "text"} | {"text": t.get("text", "")[:80]} for t in trace], "duration": time.perf_counter() - started}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("methods", nargs="+")
    parser.add_argument("--clips", default=str(Path.home() / "work/trackF/clips"))
    parser.add_argument("--url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--reps", type=int, default=8)
    parser.add_argument("--scenario", nargs="*")
    parser.add_argument("--phase", action="store_true", help="shift every scenario by a different fraction of a unit so that speech dips fall on other unit boundaries")
    parser.add_argument("--interleave", action="store_true", help="one run at a time, every method on the same case before the next case")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cases = [c for c in scenarios.build(args.clips, args.reps, args.phase) if not args.scenario or c["scenario"] in args.scenario]
    config = {"url": args.url}
    lock = threading.Lock()
    if args.interleave:
        for case in cases:
            for name in args.methods:
                path = out / f"runs_{name}.jsonl"
                if path.exists() and case["id"] in {json.loads(line)["id"] for line in path.read_text().splitlines()}:
                    continue
                row = run_one(methods.METHODS[name], case, config)
                with open(path, "a") as sink:
                    sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(case["id"], flush=True)
        return
    for name in args.methods:
        method = methods.METHODS[name]
        path = out / f"runs_{name}.jsonl"
        done = {json.loads(line)["id"] for line in path.read_text().splitlines()} if path.exists() else set()
        todo = [c for c in cases if c["id"] not in done]
        print(f"{name}: {len(todo)} runs", flush=True)

        def work(case: dict) -> None:
            row = run_one(method, case, config)
            with lock:
                with open(path, "a") as sink:
                    sink.write(json.dumps(row, ensure_ascii=False) + "\n")

        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(work, todo))
        print(f"{name}: done", flush=True)


if __name__ == "__main__":
    main()
