import argparse
import json
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from closed_loop.tasks import TASKS
from sd_server import eventlog

from . import timing
from .desktop import IMAGES, build
from .episode import LIMIT_SECONDS, lines, nothing, reference, run
from .mac import Keeping, described
from .voice import clip_id, load

AGENTS = {"reference": reference, "nothing": nothing}


def attempt(name: str, agent: str, clips: Path | None, out: Path, limit: float) -> dict[str, Any]:
    task, path = TASKS[name], out / f"{name}.jsonl"
    try:
        done = run(task, AGENTS[agent], path, clips=load(clips, lines(task)) if clips else None, limit=limit)
        log = eventlog.load(path)
        return {"task": name, "done": done, "seconds": log.all("end")[0]["t"], "problems": eventlog.check(log)}
    except Exception:
        return {"task": name, "error": traceback.format_exc()}


def run_tasks(args: argparse.Namespace) -> None:
    names = args.tasks or [*TASKS]
    if unknown := set(names) - TASKS.keys():
        raise SystemExit(f"unknown tasks: {', '.join(sorted(unknown))}")
    args.out.mkdir(parents=True)
    results = []
    with ProcessPoolExecutor(args.at_once) as pool, (args.out / "results.jsonl").open("x", encoding="utf-8") as file:
        for ended in as_completed([pool.submit(attempt, name, args.agent, args.clips, args.out, args.limit) for name in names]):
            results.append(ended.result())
            print(json.dumps(results[-1], ensure_ascii=False), file=file, flush=True)
    print(f"{sum(r.get('done', False) for r in results)} of {len(results)} done, {sum(bool(r.get('problems')) for r in results)} with a faulty log, "
          f"{sum('error' in r for r in results)} broken")


def write_lines(_: argparse.Namespace) -> None:
    spoken = json.loads((Path(__file__).parent / "spoken.json").read_text(encoding="utf-8"))
    requests = {line: {"id": clip_id(line), "lang": task.lang, "split": "test", "seed": 1, "text": spoken.get(line, line)} for task in TASKS.values() for line in lines(task)}
    for request in requests.values():
        print(json.dumps(request, ensure_ascii=False))


def measure_times(args: argparse.Namespace) -> None:
    args.out.mkdir(parents=True)
    with ProcessPoolExecutor(args.at_once) as pool:
        rows = [row for desktop in pool.map(timing.measure, [args.out / f"{n}.jsonl" for n in range(1, args.at_once + 1)], [args.tries] * args.at_once) for row in desktop]
    print(timing.table(rows))


parser = argparse.ArgumentParser(prog="python -m desktops")
commands = parser.add_subparsers(required=True)
builds = commands.add_parser("build", help="build the image that the desktops start from")
builds.add_argument("kind", nargs="?", choices=[folder.name for folder in IMAGES.iterdir()], default="desktop", help="ubuntu has real applications, desktop only our own")
builds.add_argument("--for-training", action="store_true", help="ubuntu without the programs that a model must not see before it is tested")
builds.set_defaults(do=lambda args: build(IMAGES / args.kind, "training" if args.for_training else ""))
commands.add_parser("lines", help="print everything the user says in all tasks, as requests for `python -m voices.speak`").set_defaults(do=write_lines)
runs = commands.add_parser("run", help="run tasks and log every episode")
runs.add_argument("tasks", nargs="*", help="all tasks if none is named")
runs.add_argument("--agent", choices=AGENTS, default="reference")
runs.add_argument("--clips", type=Path, help="what `python -m voices.speak` wrote for the lines; without it the user makes no sound")
runs.add_argument("--out", type=Path, required=True, help="a new folder for the logs and results.jsonl")
runs.add_argument("--at-once", type=int, default=1, help="how many desktops run at the same time")
runs.add_argument("--limit", type=float, default=LIMIT_SECONDS, help="seconds after which an episode ends")
runs.set_defaults(do=run_tasks)
keeps = commands.add_parser("keep", help="keep the files, the settings and the screen of a Mac as they are now. They come back before every task")
keeps.add_argument("mac", type=Path, help="the file that says how to reach it")
keeps.set_defaults(do=lambda args: Keeping(described(args.mac)).close())
times = commands.add_parser("timing", help="compare the times in a log with what happened, and stop actions partway")
times.add_argument("--out", type=Path, required=True, help="a new folder for the logs and what was really seen")
times.add_argument("--tries", type=int, default=20, help="how often each desktop does each thing")
times.add_argument("--at-once", type=int, default=1, help="how many desktops run at the same time")
times.set_defaults(do=measure_times)

if __name__ == "__main__":
    args = parser.parse_args()
    args.do(args)
