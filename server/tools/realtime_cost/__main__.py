"""PYTHONPATH=tools:src python -m realtime_cost --help"""

import argparse
import json
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from fcntl import LOCK_EX, LOCK_NB, flock
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np

from .ask import CONDITIONS, seed_for

FIRST_BATCH = Path(__file__).with_name("first_batch.tsv")


def reference() -> dict[str, int]:
    """The tasks of the first batch in the order they run, each with the number of actions the reference solution takes."""
    return {name: int(actions) for name, actions in (line.split("\t") for line in FIRST_BATCH.read_text(encoding="utf-8").splitlines())}


def most_actions(name: str) -> int:
    return min(max(3 * reference().get(name, 4), 6), 24)


@cache
def known_tasks() -> dict[str, Any]:
    from ceiling.cases import cases, fingerprint
    from ceiling.inputs import LOCK
    from closed_loop.tasks import TASKS

    suite = cases()
    if fingerprint(suite) != LOCK:
        raise RuntimeError("the locked tasks have changed")
    return {**TASKS, **{case.task.id: case.task for case in suite}}


def model(args: argparse.Namespace) -> None:
    from .live import Live
    from .model import Chat, Stream, work

    engine = Stream(args.weights, args.adapter) if args.live else Chat(args.weights, args.adapter)
    answer: Callable[..., dict[str, Any]] = Live(engine).unit if args.live else engine.answer
    if args.live:
        # The first steps on a card take over a second, so they come before a user speaks.
        for seed in (0, None):
            answer(audio=np.zeros(16_000, np.float32), image=np.zeros((720, 1280, 3), np.uint8), seed=seed)
    print("loaded", flush=True)
    work(answer, args.socket)
    print(f"peak memory {engine.torch.cuda.max_memory_allocated() / 2**30:.1f} GiB", flush=True)


def lines(args: argparse.Namespace) -> None:
    import desktops
    from desktops.voice import clip_id

    spoken = json.loads(Path(desktops.__file__).with_name("spoken.json").read_text(encoding="utf-8"))
    said = {task.utterance: task for task in (known_tasks()[name] for name in args.task or reference())}
    for line, task in said.items():
        print(json.dumps({"id": clip_id(line), "lang": task.lang, "split": "test", "seed": seed_for(line), "text": spoken.get(line, line)}, ensure_ascii=False))


@contextmanager
def claimed(folder: Path) -> Iterator[bool]:
    """Whether this process may do this run now. Several processes work through the same list, and an unfinished run starts again."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "claim", "w") as claim:
        try:
            flock(claim, LOCK_EX | LOCK_NB)
        except BlockingIOError:
            yield False
            return
        free = not (folder / "result.json").exists()
        for old in [path for path in folder.iterdir() if path.name != "claim"] if free else ():
            old.unlink()
        yield free


def tasks(args: argparse.Namespace) -> None:
    from desktops.voice import load as spoken

    from .episodes import in_real_time, one_at_a_time
    from .model import Model, ModelFailed

    asked, end = Model(args.socket), time.monotonic() + 60 * args.minutes
    for name in args.task or reference():
        for condition in args.condition:
            if time.monotonic() > end:
                print("out of time", flush=True)
                return
            folder, task, c = args.out / f"{name}-{condition}", known_tasks()[name], CONDITIONS[condition]
            with claimed(folder) as mine:
                if not mine:
                    continue
                clip = spoken(args.clips, [task.utterance])[task.utterance] if c.sound else None
                try:
                    if c.live:
                        row = in_real_time(task, most_actions(name), asked.ask, clip, folder, args.agent)
                    else:
                        row = one_at_a_time(task, most_actions(name), condition, asked.ask, clip.sound if clip else task.utterance, folder, args.agent)
                except ModelFailed:
                    raise
                except Exception:
                    (folder / "crash.txt").write_text(traceback.format_exc(), encoding="utf-8")
                    row = {"success": False, "stop": "crash", "actions": 0, "answers": 0}
                row = {"task": name, "condition": condition, "agent": args.agent, **row}
                (folder / "result.json").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
                print(json.dumps(row, ensure_ascii=False), flush=True)
    asked.close()


def score(args: argparse.Namespace) -> None:
    from .score import load, report

    print(json.dumps(report(load(args.out, reference())), ensure_ascii=False, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(prog="realtime_cost", description="How much ability a model loses when it works in real time.")
    parts = parser.add_subparsers(required=True)

    p = parts.add_parser("lines", help="print the requests for python -m voices.speak, each with another person")
    p.add_argument("--task", action="append")
    p.set_defaults(run=lines)

    p = parts.add_parser("model", help="load the model and answer the questions that come through a socket file")
    p.add_argument("weights")
    p.add_argument("socket")
    p.add_argument("--live", action="store_true")
    p.add_argument("--adapter", help="a folder with a PEFT adapter for the language part")
    p.set_defaults(run=model)

    p = parts.add_parser("tasks", help="open the socket file, wait for the model and run whole tasks on a desktop")
    p.add_argument("socket")
    p.add_argument("out", type=Path)
    p.add_argument("--condition", action="append", choices=CONDITIONS, required=True)
    p.add_argument("--clips", type=Path, help="what python -m voices.speak wrote")
    p.add_argument("--task", action="append", help="instead of the first batch")
    p.add_argument("--agent", default="MiniCPM-o 4.5")
    p.add_argument("--minutes", type=float, default=1e9, help="start no new run after this time")
    p.set_defaults(run=tasks)

    p = parts.add_parser("score", help="report on the finished runs in a folder")
    p.add_argument("out", type=Path)
    p.set_defaults(run=score)

    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
