import argparse
import json
import shutil
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
from pathlib import Path
from typing import Any

from closed_loop.tasks import TASKS


def attempt(name: str, made: dict[str, Any] | None, reference: int, args: argparse.Namespace) -> dict[str, Any]:
    from desktop_sessions.made import harm, made_task
    from sd_server import eventlog
    from task_maker.play import QUIET

    from .ask import Teacher
    from .solve import OnPages, OnUbuntu, most_actions, solve, solve_in_parts

    folder = args.out / name
    result = folder / "result.json"
    if result.exists():
        return json.loads(result.read_text(encoding="utf-8"))
    shutil.rmtree(folder, ignore_errors=True)
    try:
        number = int(sha256(f"{args.seed}/{name}".encode()).hexdigest()[:6], 16)
        real, teacher, most = made and "functions" in made, Teacher(args.url, args.model, args.temperature), args.most or most_actions(reference)
        if real and "lines" in made:
            row = solve_in_parts(made, args.worlds, teacher, folder, most, number)
        else:
            task = OnUbuntu(made, args.worlds) if real else OnPages(made_task(made | {"start": QUIET | made["start"]}, args.worlds, any_route=True) if made else TASKS[name])
            row = solve(task, teacher, folder, most, number)
        log = eventlog.load(folder / str(row.get("part", "")) / "log.jsonl")
        row |= {"reference": reference, "source": args.source, "log": eventlog.check(log)}
        if not real:
            row["harm"] = harm(made, args.worlds, (event["value"] for event in log.all("state"))) if made else []
    except Exception:
        return {"task": name, "reference": reference, "error": traceback.format_exc()}
    result.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    return row


def solve_all(args: argparse.Namespace) -> None:
    from .solve import summary

    lines = args.tasks.read_text(encoding="utf-8").splitlines()
    if args.tasks.suffix == ".jsonl":
        listed = [(row["id"], row, row.get("steps", 0)) for row in map(json.loads, lines) if args.lang in (None, row["lang"])]
    else:
        listed = [(name, None, int(reference)) for name, reference in (line.split("\t") for line in lines)]
        if unknown := {name for name, *_ in listed} - TASKS.keys():
            raise SystemExit(f"unknown tasks: {', '.join(sorted(unknown))}")
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    with ProcessPoolExecutor(args.at_once) as pool:
        for ended in as_completed([pool.submit(attempt, *each, args) for each in listed]):
            rows.append(ended.result())
            print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    print(summary([row for row in rows if "error" not in row]))
    if broken := [row["task"] for row in rows if "error" in row]:
        print(f"not counted because of an error: {', '.join(broken)}")


parser = argparse.ArgumentParser(prog="python -m teacher")
commands = parser.add_subparsers(required=True)
solving = commands.add_parser("solve", help="let a model do tasks one action at a time. The same command goes on where it was stopped")
solving.add_argument("tasks", type=Path, help="a list from task_maker, or lines with the name of an evaluation task, a tab and the number of actions the reference solution takes")
solving.add_argument("out", type=Path, help="folder that gets one folder for each task")
solving.add_argument("--worlds", type=Path, help="folder with the contents that task_maker wrote for its tasks")
solving.add_argument("--lang", choices=("en", "zh"), help="only the tasks in this language")
solving.add_argument("--url", required=True, help="an OpenAI-compatible server, such as http://127.0.0.1:8000")
solving.add_argument("--model", required=True, help="the name the server knows the model by")
solving.add_argument("--source", type=json.loads, required=True, help='the model as a session file lists it: {"name": ..., "version": ..., "license": ...}')
solving.add_argument("--temperature", type=float, default=1.0)
solving.add_argument("--most", type=int, help="how many actions a task may take. Without it, three times as many as the reference solution, at least 6 and at most 24")
solving.add_argument("--at-once", type=int, default=1, help="how many desktops run at the same time")
solving.add_argument("--seed", type=int, default=0)
solving.set_defaults(do=solve_all)

if __name__ == "__main__":
    args = parser.parse_args()
    args.do(args)
