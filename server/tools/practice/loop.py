"""A practice. In every step the model does some tasks several times on live desktops, learns once from how that went, and goes on with the new weights.

The loop runs where the desktops are. The service and the training run the code that comes with the weights, so they are programs of their own and can be in a container without a network. All they share is a folder.
"""

import argparse
import json
import random
import shutil
import signal
import time
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import replace
from functools import partial
from multiprocessing import active_children
from pathlib import Path

from desktop_sessions import tries
from desktop_sessions.tries import Try
from sd_server.native.session_file import Session, Source, read, write

from .shared import LOOK_SECONDS, at_work, folder
from .turns import Results, Row, choose, numbers, right, stops, weigh

ENOUGH = 0.9
KEEP_EVERY = 10


def earlier(runs: Path, way: str) -> tuple[Results, Results]:
    """How the tries before the practice went. One half of them tells which tasks the model does only sometimes, and the other half is what the practice is compared with.
    A task that was chosen for how it went looks better or worse the next time, even if nothing has changed."""
    found = defaultdict(list)
    for run in sorted((json.loads(path.read_text(encoding="utf-8")) for path in runs.glob("*/result.json")), key=lambda run: run["number"]):
        if run["way"] == way:
            found[run["task"]].append(right(run["success"], run["stop"]))
    return {task: some[::2] for task, some in found.items()}, {task: some[1::2] for task, some in found.items()}


class TooLong(Exception):
    """Not a TimeoutError, which Process.join() would swallow like any other OSError."""


@contextmanager
def at_most(seconds: float) -> Iterator[None]:
    """Goes on after this time and ends the processes that were started, because a service may fail, and podman sometimes never answers."""
    def over(*_: object) -> None:
        raise TooLong

    before = signal.signal(signal.SIGALRM, over)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        with suppress(TooLong):
            yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
        for process in active_children():
            process.kill()
            process.join()


def free(sockets: Sequence[str]) -> None:
    """Whoever was killed while it waited for the model has left its socket file, and a service would start for it."""
    for socket in sockets:
        Path(socket).unlink(missing_ok=True)


def do(todo: Sequence[Try], out: Path, seed: int, args: argparse.Namespace) -> list[Path]:
    """The folders of the tries. What is missing after the first round is tried once more."""
    done = lambda: [out / each.name for each in todo if (out / each.name / "result.json").exists()]
    for _ in range(2):
        if len(done()) < len(todo):
            free(args.sockets)
            with at_most(60 * args.minutes):
                tries.run(todo, args.sockets, args.desks, out=out, worlds=args.worlds, clips=args.clips, seed=seed)
            free(args.sockets)
    if len(done()) < ENOUGH * len(todo):
        raise SystemExit(f"only {len(done())} of {len(todo)} tries have a result")
    return done()


def tried(here: Path, number: int, tasks: Mapping[str, Row], before: Results, past: Sequence[Row], args: argparse.Namespace) -> list[Session]:
    """The tries of this step, right or wrong, with what each unit of them counts."""
    for name in ("audio", "screens"):
        (here / name).mkdir(parents=True, exist_ok=True)
    chosen = choose(before, past, args.each, args.mixed, random.Random(f"{args.seed}/{number}"))
    folders = do(tries.tries([tasks[task] for task in chosen], [args.way]), here / "tries", args.seed + number, args)
    kept = partial(tries.session, name=here.name, clips=args.clips, out=here, listed=tasks, source=Source(**json.loads(args.source)))
    with ProcessPoolExecutor(args.at_once) as pool:
        sessions = [*pool.map(kept, folders, chunksize=4)]
    return weigh([replace(session, info=session.info | {"digits": args.way.sampling.digits}) for session in sessions])


def learned(here: Path, minutes: float) -> Row:
    end = time.monotonic() + 60 * minutes
    while not (here / "final").exists():
        if time.monotonic() > end:
            raise SystemExit(f"there are still no new weights in {here}")
        time.sleep(LOOK_SECONDS)
    return json.loads((here / "learned.json").read_text(encoding="utf-8"))


def step(number: int, tasks: Mapping[str, Row], before: tuple[Results, Results], past: Sequence[Row], args: argparse.Namespace) -> Row:
    here, began = folder(args.root, number), time.monotonic()
    told = here / "learn.jsonl"
    sessions = [*read(told)] if told.exists() else tried(here, number, tasks, before[0], past, args)
    line = {"step": number, **numbers(sessions, before[1]), "seconds of tries": round(time.monotonic() - began)}
    line["stop"] = stops(line, past)
    if not line["stop"]:
        if not told.exists():
            write(told, sessions)
        line |= {"learned": learned(here, args.minutes), "seconds in all": round(time.monotonic() - began)}
        line["stop"] = stops(line, past)
    return line


def tidy(root: Path, number: int) -> None:
    """Only every tenth step keeps its sessions and weights, and the last one."""
    shutil.rmtree(folder(root, number) / "tries", ignore_errors=True)
    if (number - 1) % KEEP_EVERY:
        shutil.rmtree(folder(root, number - 1), ignore_errors=True)


def practice(args: argparse.Namespace) -> None:
    tasks, before = {row["id"]: row for row in map(json.loads, args.tasks.read_text(encoding="utf-8").splitlines())}, earlier(args.before, args.way.name)
    if len(tasks) < args.each:
        raise SystemExit(f"a step takes {args.each} tasks, and the list has {len(tasks)}")
    if new := [task for task in tasks if not before[1].get(task)]:
        raise SystemExit(f"{len(new)} tasks, such as {new[0]}, don't have two tries in {args.before} in which the model decided as in {args.way.name}")
    before = tuple({task: half[task] for task in tasks} for half in before)
    first, log = folder(args.root, 0), args.root / "log.jsonl"
    first.mkdir(parents=True, exist_ok=True)
    if not (first / "final").exists():
        shutil.copytree(args.checkpoint, first / "final.part", dirs_exist_ok=True)
        (first / "final.part").rename(first / "final")
    with at_work(args.root):
        print(f"at work in {args.root}", flush=True)
        past = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
        while len(past) < args.steps and not (past and past[-1]["stop"]):
            past.append(step(len(past) + 1, tasks, before, past, args))
            with open(log, "a", encoding="utf-8") as file:
                print(json.dumps(past[-1]), file=file)
            print("step {step}: {right} of {tries} tries right, {mixed} tasks only sometimes, {change:+} points since before the practice".format(**past[-1]), flush=True)
            if "learned" in past[-1]:
                tidy(args.root, len(past))
    if past and past[-1]["stop"]:
        raise SystemExit(f"The practice has stopped: {'; '.join(past[-1]['stop'])}")
