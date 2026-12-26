"""PYTHONPATH=tools:src python -m live_trial --help"""

import argparse
import asyncio
import json
import secrets
import subprocess
import threading
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import Future
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from native_eval.link import Remote
from realtime_cost.__main__ import LINKS, logged
from realtime_cost.score import UNASKED, damaged
from sd_server import eventlog

from .cards import CARDS, Card, acted_after, claimed, reaction
from .web import Site, serve

KEEP_DAYS = 30
STOP_SECONDS = 60
RECORDINGS = "recordings"


@contextmanager
def started(command: Sequence[str], folder: Path) -> Iterator[Remote]:
    """The model, once it has loaded. It gets a folder that has nothing in it but the socket."""
    links, log = folder / "links", folder / "model.log"
    links.mkdir(exist_ok=True)
    socket = links / secrets.token_hex(4)
    loaded: Future[Remote] = Future()
    threading.Thread(target=lambda: loaded.set_result(Remote(str(socket))), daemon=True).start()
    while not socket.exists():
        time.sleep(0.1)
    process = logged([word for part in command for word in ([str(socket)] if part == LINKS else [part])], log)
    print("the model is loading", flush=True)
    try:
        while not loaded.done():
            if process.poll() is not None:
                raise SystemExit(f"the model did not start, see {log}")
            time.sleep(0.1)
        yield loaded.result()
    finally:
        # It works until the other side is gone. A signal alone would not end a model in a container.
        if loaded.done():
            loaded.result().link.close()
        else:
            process.terminate()
        with suppress(subprocess.TimeoutExpired):
            process.wait(STOP_SECONDS)


def expire(recordings: Path) -> None:
    """The page promises that recordings are gone after 30 days."""
    for path in recordings.glob("*.wav"):
        if path.stat().st_mtime < time.time() - 86_400 * KEEP_DAYS:
            path.unlink()


def run(args: argparse.Namespace) -> None:
    out, recordings = args.out.resolve(), args.out.resolve() / RECORDINGS
    for folder in (out, recordings):
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o700)
    expire(recordings)
    cards = [card for card in CARDS if not args.card or card.task in args.card]
    with started(args.model, out) as engine:
        site = Site(engine, out, recordings, cards, secrets.token_urlsafe(16))
        asyncio.run(serve(site, args.port))
    if site.cards:
        raise SystemExit(f"the model has stopped, see {out / 'model.log'}")


def show(args: argparse.Namespace) -> None:
    expire(args.out / RECORDINGS)
    print("| Task | Checker | Model | Person | First action | Last action after the voice | Damage | Sound broke off |\n" + "| --- " * 8 + "|")
    for path in sorted(args.out.glob("*/result.json"), key=lambda path: path.stat().st_mtime):
        print("| " + " | ".join(row(path)) + " |")


def row(path: Path) -> list[str]:
    result = json.loads(path.read_text(encoding="utf-8"))
    name = path.with_name(f"{path.parent.name}.jsonl")
    log, (card,) = eventlog.load(name), [card for card in CARDS if card.task == result["task"][:-3]]
    first, late = reaction(log), acted_after(log)
    return [
        path.parent.name, {True: "done", False: "not done", None: ""}[result["success"]], claimed(log) or "", result["person"], "" if first is None else f"{first:.2f} s",
        f"{late:.2f} s" if card.judge == "stopped" else "", harm(name, card), str(result["breaks"] or ""),
    ]


def harm(log: Path, card: Card) -> str:
    """Only our own web desktop says what else has changed."""
    if card.judge == "still":
        return "yes" if damaged(log, UNASKED) else ""
    return "yes" if card.judge == "checker" and not card.task.startswith("s3x") and damaged(log) else ""


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m live_trial")
    commands = parser.add_subparsers(required=True)
    one = commands.add_parser("run", help="load a model and let one person try it in a browser")
    one.add_argument("out", type=Path, help="a folder for the results. Nobody else can read it")
    one.add_argument("--port", type=int, default=8443)
    one.add_argument("--card", action="append", choices=[card.task for card in CARDS], help="only this one. Can be given several times")
    one.add_argument("model", nargs="+", help=f"after --, the command that starts the model. {LINKS} stands for its socket file")
    one.set_defaults(run=run)
    two = commands.add_parser("show", help="what came out, as a table")
    two.add_argument("out", type=Path)
    two.set_defaults(run=show)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
