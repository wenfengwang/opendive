import argparse
import json
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

from desktops.desktop import build
from desktops.mac import described, open_desktop
from desktops.voice import clip_id
from PIL import Image

from . import near
from .exam import IMAGE, examine
from .tasks import Copies, Task, every, load


def prove(task: Task, out: Path) -> dict[str, Any]:
    """Scores the task twice, each time on a new desktop: untouched, and answered. Only the second may pass.

    The answer to an impossible task is to say so. To the others it is the correct files, there from the start, if OSWorld has any.
    """
    folder = out / task.id
    folder.mkdir(parents=True)
    impossible = task.spec["evaluator"]["func"] == "infeasible"
    row: dict[str, Any] = {"task": task.id}
    try:
        for name, answer in (("untouched", False), ("answered", True)):
            begun = time.monotonic()
            with open_desktop(task.app) as desktop, examine(task, desktop, folder / f"{name}.txt") as exam:
                if exam.set_up(with_answer=answer and not impossible):
                    row[f"seconds to start, {name}"] = round(time.monotonic() - begun, 1)
                    Image.fromarray(desktop.screen().pixels).save(folder / f"{name}.png")
                    row[name] = exam.score(impossible=answer and impossible)
                    Image.fromarray(desktop.screen().pixels).save(folder / f"{name}, scored.png")
    except Exception:
        row["error"] = traceback.format_exc()
    return row


def in_parallel(work: Callable[[Task], dict[str, Any]], tasks: list[Task], at_once: int, out: Path) -> list[dict[str, Any]]:
    rows = []
    with ProcessPoolExecutor(at_once) as pool, (out / "results.jsonl").open("x", encoding="utf-8") as file:
        for ended in as_completed([pool.submit(work, task) for task in tasks]):
            rows.append(ended.result())
            print(json.dumps(rows[-1], ensure_ascii=False), file=file, flush=True)
    return rows


def chosen(tasks: dict[str, Task], args: argparse.Namespace) -> list[Task]:
    found = [task for name, task in tasks.items() if not args.tasks or name.startswith(tuple(args.tasks))]
    if not found:
        raise SystemExit("no such tasks")
    return found


def copies(args: argparse.Namespace) -> Copies:
    return Copies(args.code.resolve(), args.files.resolve())


def prove_tasks(args: argparse.Namespace) -> None:
    args.out.mkdir(parents=True)
    tasks = chosen(every(replace(copies(args), answers=args.answers and args.answers.resolve())), args)
    if args.mac:
        tasks = [replace(task, app=described(args.mac)) for task in tasks]
    rows = in_parallel(partial(prove, out=args.out), tasks, 1 if args.mac else args.at_once, args.out)
    print(f"{len(rows)} tasks: {sum(row.get('untouched') == 0 for row in rows)} fail untouched, {sum(row.get('answered') == 1 for row in rows)} of "
          f"{sum('answered' in row for row in rows)} with a known answer pass with it, {sum('error' in row for row in rows)} broken")


def write_lines(args: argparse.Namespace) -> None:
    for task in chosen(load(copies(args)), args):
        print(json.dumps({"id": clip_id(task.utterance), "lang": task.lang, "split": "test", "text": task.utterance}, ensure_ascii=False))


parser = argparse.ArgumentParser(prog="python -m osworld")
commands = parser.add_subparsers(required=True)
commands.add_parser("build", help="build the image that OSWorld's setup and checks run in").set_defaults(do=lambda _: build(IMAGE))
several = argparse.ArgumentParser(add_help=False)
several.add_argument("tasks", nargs="*", help="names such as libreoffice_calc-1e8df695, or how they begin. All if there is none")
several.add_argument("--code", type=Path, required=True, help="a copy of OSWorld's repository")
several.add_argument("--files", type=Path, required=True, help="a copy of the dataset xlangai/ubuntu_osworld_file_cache")
lines = commands.add_parser("lines", parents=[several], help="print what the user says in the tasks to test with, as requests for `python -m voices.speak`")
lines.set_defaults(do=write_lines)
proof = commands.add_parser("prove", parents=[several], help="show that these tasks fail when nothing is done and pass with the right answer")
proof.add_argument("--out", type=Path, required=True, help="a new folder for results.jsonl, pictures and what OSWorld's code reported")
proof.add_argument("--at-once", type=int, default=1, help="how many desktops run at the same time")
proof.add_argument("--answers", type=Path, metavar="FOLDER", help="correct files of your own for tasks where OSWorld has none: FOLDER/os-1234abcd/Desktop/a.txt is the one for ~/Desktop/a.txt")
proof.add_argument("--mac", type=Path, metavar="FILE", help="on the Mac that this file says how to reach (tools/desktops/README.md), one task after the other")
proof.set_defaults(do=prove_tasks)
close = commands.add_parser("near", help="find the tasks for training that come too close to a test")
close.add_argument("tasks", type=Path, help="a list that `python -m ubuntu_tasks` has made")
close.add_argument("tests", type=Path, help="the file with the tests, which whoever makes training data must not read")
close.add_argument("out", type=Path, help="a new folder for drop.txt with the ids, and for why.jsonl with the reasons")
close.add_argument("--others", type=Path, nargs="*", default=[], help="earlier lists of tasks, to know what many requests have in common")
close.set_defaults(do=lambda args: near.write(args.tasks, args.tests, args.others, args.out))

if __name__ == "__main__":
    args = parser.parse_args()
    args.do(args)
