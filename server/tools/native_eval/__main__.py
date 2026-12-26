"""Lets a trained model do tasks on a desktop, in real time, with the reference engine or the real-time service.

The desktops and the spoken lines come from tools/desktops, whose README says how to make both. Start `run` first. It makes the socket
file and waits for `model`, which needs a GPU and can run without a network.
"""

import argparse
import hashlib
import json
import shutil
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path
from typing import Any


def model(args: argparse.Namespace) -> None:
    import numpy as np
    from PIL import Image
    from sd_server.native.base import MODEL_ID, RESAMPLER

    from .link import serve

    if args.temperature and not args.realtime:
        raise SystemExit("only the real-time service can draw at random")
    if args.realtime:
        from sd_server.native.realtime import Engine, Sampling, Service

        service = Service(args.weights, args.checkpoint, sessions=len(args.sockets))
        engines = [Engine(service, args.temperature and Sampling(args.temperature)) for _ in args.sockets]
    elif len(args.sockets) == 1:
        from sd_server.native.stream import load

        engines = [load(args.weights, args.checkpoint)]
    else:
        raise SystemExit("the reference engine works for one run at a time")
    name = MODEL_ID
    if args.checkpoint:
        digest = hashlib.sha256()
        for weights in (args.checkpoint / "adapter" / file for file in ("adapter_model.safetensors", RESAMPLER)):
            if weights.exists():
                digest.update(weights.read_bytes())
        name += f" + {digest.hexdigest()[:12]}"
    if args.temperature:
        name += f", temperature {args.temperature}"
    # The first steps take longer than all others.
    engine = engines[0]
    engine.start()
    for _ in range(3):
        engine.step(np.zeros(round(16_000 * engine.codec.settings.unit_seconds), np.float32), Image.new("RGB", (1280, 720)))
    print("ready", flush=True)
    with ThreadPoolExecutor(len(engines)) as pool:
        list(pool.map(serve, engines, repeat(name), args.sockets))


def summary(rows: list[dict[str, Any]]) -> str:
    def share(rows: list[dict[str, Any]]) -> str:
        return f"{sum(row['done'] for row in rows)} of {len(rows)}"

    good = [row for row in rows if "error" not in row]
    lines = [f"done: {share(good)}"]
    lines += [f"  {tier}: {share([row for row in good if row['tier'] == tier])}" for tier in dict.fromkeys(row["tier"] for row in good)]
    lines += [f"ended by: {', '.join(f'{reason} {n}' for reason, n in Counter(row['ended'] for row in good).most_common())}"]
    if faulty := [row["task"] for row in good if row["log"]]:
        lines += [f"faulty log: {', '.join(faulty)}"]
    if broken := [row["task"] for row in rows if "error" in row]:
        lines += [f"not run because of an error: {', '.join(broken)}"]
    return "\n".join(lines)


def run(args: argparse.Namespace) -> None:
    from closed_loop.tasks import TASKS
    from desktops.episode import lines
    from desktops.voice import load

    from .link import Remote
    from .play import episode

    names = args.tasks or [*TASKS]
    if unknown := set(names) - TASKS.keys():
        raise SystemExit(f"unknown tasks: {', '.join(sorted(unknown))}")
    args.out.mkdir(parents=True, exist_ok=True)
    engine, rows = Remote(args.socket), []
    for name in names:
        folder, task = args.out / name, TASKS[name]
        result = folder / "result.json"
        if not result.exists():
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir()
            try:
                row = episode(engine, task, folder, load(args.clips, lines(task)), args.limit)
            except EOFError:
                raise SystemExit("the model is gone") from None
            except Exception:
                rows.append({"task": name, "error": traceback.format_exc()})
                print(json.dumps(rows[-1]), flush=True)
                continue
            result.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
        rows.append(json.loads(result.read_text(encoding="utf-8")))
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    print(summary(rows))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m native_eval", description=__doc__)
    commands = parser.add_subparsers(required=True)

    p = commands.add_parser("model", help="load the model and work for one run, or with --realtime for several at once")
    p.add_argument("weights", type=Path, help="folder of the base model")
    p.add_argument("sockets", nargs="+", metavar="socket", help="the socket file that a run has made")
    p.add_argument("--checkpoint", type=Path, help="what training exported. Without it, the base model works untrained")
    p.add_argument("--realtime", action="store_true", help="work with the real-time service instead of the reference engine. It needs SGLang-Omni 0.3.0")
    p.add_argument("--temperature", type=float, help="draw at random what to do and what to say, so that a task goes differently each time. For practice, never for a score")
    p.set_defaults(do=model)

    p = commands.add_parser("run", help="do tasks and check them. The same command goes on where it was stopped")
    p.add_argument("socket", help="where to make the socket file")
    p.add_argument("out", type=Path, help="folder that gets one folder for each task: its log, the pictures the model was given, and its result")
    p.add_argument("tasks", nargs="*", help="all tasks if none is named")
    p.add_argument("--clips", type=Path, required=True, help="what `python -m voices.speak` wrote for `python -m desktops lines`")
    p.add_argument("--limit", type=float, default=120.0, help="seconds after which a task ends")
    p.set_defaults(do=run)

    args = parser.parse_args()
    args.do(args)


if __name__ == "__main__":
    main()
