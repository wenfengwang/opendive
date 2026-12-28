"""PYTHONPATH=tools:src python -m realtime_cost --help"""

import argparse
import json
import os
import subprocess
import sys
import time
import traceback
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from fcntl import LOCK_EX, LOCK_NB, flock
from functools import cache, partial
from pathlib import Path
from typing import Any

import numpy as np

from .ask import CONDITIONS, IN_TURN, LEFT_OPEN, MADE_APPS, NOBODY, OFFICE, OSWORLD, PAGES, POOL, POPUPS, STOPS, TURNS, UNSEEN, seed_for

FIRST_BATCH = Path(__file__).with_name("first_batch.tsv")
LINKS = "{links}"
STARTS = 5
LAST_RUN_SECONDS = 60


def reference() -> dict[str, int]:
    """The tasks of the first batch in the order they run, each with the number of actions the reference solution takes."""
    return {name: int(actions) for name, actions in (line.split("\t") for line in FIRST_BATCH.read_text(encoding="utf-8").splitlines())}


def most_actions(steps: int, least: int = 6, most: int = 24) -> int:
    return min(max(3 * steps, least), most)


def chosen(args: argparse.Namespace) -> dict[str, tuple[Any, Any]]:
    """The tasks to do, in this order, each with the limits of a run."""
    from .episodes import NOBODY_LIMITS, OSWORLD_LIMITS, PAGE_LIMITS, Limits

    if args.osworld:
        from osworld.tasks import Copies, load

        tasks = load(Copies(*(path.resolve() for path in args.osworld)))
        return {name: (tasks[name], OSWORLD_LIMITS) for name in args.task or tasks}
    if args.office:
        from .office import load

        tasks = load(args.office)
        return {name: (tasks[name], OSWORLD_LIMITS) for name in args.task or tasks}
    if args.unseen:
        from unseen_programs.tasks import load

        tasks = load(args.unseen)
        return {name: (tasks[name], OSWORLD_LIMITS) for name in args.task or tasks}
    if args.apps:
        from .apps import load

        tasks = load(args.apps)
        return {name: (tasks[name], Limits(most_actions(tasks[name].row["steps"]))) for name in args.task or tasks}
    if args.pages:
        from .pages import load

        tasks = load(args.pages)
        return {name: (tasks[name], PAGE_LIMITS) for name in args.task or tasks}
    if args.stops:
        from .stopping import load

        tasks = load(args.stops)
        return {name: (tasks[name], OSWORLD_LIMITS if tasks[name].row["place"] == "office" else Limits(most_actions(tasks[name].row["steps"], 6, 60))) for name in args.task or tasks}
    if args.made:
        from .in_turn import LIMITS

        rows = made(args.made)
        return {name: (made_task(rows[name]), LIMITS if "requests" in rows[name] else Limits(most_actions(rows[name]["steps"], *(12, 60) if rows[name].get("lines") else (6, 60) if rows[name].get("way") else ())))
                for name in args.task or rows}
    if args.pool:
        from task_pool.exam import exam, steps, wait

        rows = pooled(args.pool)
        return {name: (exam(rows[name]), Limits(most_actions(steps(rows[name]), 12, 60), 10 + wait(rows[name]))) for name in args.task or rows}
    if args.popups:
        from .popups import popups

        minutes = popups()
        return {name: (minutes[name], NOBODY_LIMITS) for name in args.task or minutes}
    if args.nobody:
        from .noise import alone, scenes
        from .score import LOCKED

        own = (name for name in reference() if not name.startswith(LOCKED))
        return {name: (known_tasks()[name], NOBODY_LIMITS) for name in args.task or alone(scenes(reference()), own)}
    if args.windows:
        places = windows(args.windows)
        return {name: (in_window(known_tasks()[name], places[name]), Limits(most_actions(reference().get(name, 4)))) for name in args.task or places}
    return {name: (known_tasks()[name], Limits(most_actions(reference().get(name, 4)))) for name in args.task or reference()}


@cache
def windows(path: Path) -> dict[str, str]:
    return dict(line.split("\t") for line in path.read_text(encoding="utf-8").splitlines())


def in_window(task: Any, window: str) -> Any:
    from closed_loop.tasks_world.core import PAGE

    if getattr(task.app, "page", "") != PAGE:
        raise SystemExit(f"{task.id} is not on the web desktop, so it has no window")
    return replace(task, app=replace(task.app, query=f"{task.app.query}&window={window}"))


@cache
def made(path: Path) -> dict[str, dict[str, Any]]:
    """The tasks for the exam in a list from task_maker. The folder with the contents of the applications is beside the list."""
    rows = map(json.loads, path.read_text(encoding="utf-8").splitlines())
    return {row["id"]: row | {"worlds": path.parent / row.get("worlds", "worlds")} for row in rows if row["use"] == "exam"}


@cache
def pooled(part: str) -> dict[str, dict[str, Any]]:
    from task_pool.exam import load

    return {row["id"]: row for row in load(part)}


def made_task(row: dict[str, Any]) -> Any:
    from task_maker.exam import exam
    from task_maker.tasks import QUIET, build

    from .in_turn import task

    if "requests" in row:
        return task(row, row["worlds"])
    return exam(row, row["worlds"]) if row.get("lines") else build(row | {"start": QUIET | row["start"]}, row["worlds"])


@cache
def known_tasks() -> dict[str, Any]:
    from ceiling.cases import cases, fingerprint
    from ceiling.inputs import LOCK
    from closed_loop.tasks import TASKS
    from process_scoring.tasks import TASKS as TALKING

    suite = cases()
    if fingerprint(suite) != LOCK:
        raise RuntimeError("the locked tasks have changed")
    return {**TASKS, **TALKING, **{case.task.id: case.task for case in suite}}


def model(args: argparse.Namespace) -> None:
    import torch

    from .model import Chat, load, work

    base, tokenizer = load(args.weights, args.checkpoint)
    answer = live(base, tokenizer) if args.live else Chat(base, tokenizer).answer
    print("loaded", flush=True)
    work(answer, args.socket)
    print(f"peak memory {torch.cuda.max_memory_allocated() / 2**30:.1f} GiB", flush=True)


def live(base: Any, tokenizer: Any) -> Callable[..., dict[str, Any]]:
    from sd_server.native.format import THINK, Codec
    from sd_server.native.stream import Stream

    from .live import Live
    from .model import Draw

    codec = Codec(tokenizer)
    stream = Stream(base, codec.settings)
    answer = Live(stream, codec, Draw(stream, tokenizer.convert_tokens_to_ids(THINK))).unit
    # The first steps on a card take over a second, so they come before a user speaks.
    for seed in (0, None):
        answer(audio=np.zeros(16_000, np.float32), image=np.zeros((720, 1280, 3), np.uint8), seed=seed)
    return answer


def lines(args: argparse.Namespace) -> None:
    from .nearby import requests

    if args.nearby:
        for request in requests():
            print(json.dumps(request, ensure_ascii=False))
        return
    if args.pool:
        rows = pooled(args.pool)
        for name in args.task or rows:
            for n, line in enumerate(rows[name]["lines"]):
                print(json.dumps({"id": f"{name}.{n}", "lang": rows[name]["lang"], "split": "test", "seed": seed_for(name), "text": line["text"]}, ensure_ascii=False))
        return
    import desktops
    from desktops.episode import lines as said_in
    from desktops.voice import clip_id

    spoken = json.loads(Path(desktops.__file__).with_name("spoken.json").read_text(encoding="utf-8"))
    said = {line: task.lang for task in (known_tasks()[name] for name in args.task or reference()) for line in said_in(task)}
    for line, lang in said.items():
        print(json.dumps({"id": clip_id(line), "lang": lang, "split": "test", "seed": seed_for(line), "text": spoken.get(line, line)}, ensure_ascii=False))


def prove(args: argparse.Namespace) -> None:
    from desktops.mac import described

    from . import apps, office

    if args.office:
        tasks = office.load(args.list)
        mac = {"app": described(args.mac)} if args.mac else {}
        found = office.prove([replace(tasks[name], **mac) for name in args.task or tasks], args.out, 1 if args.mac else args.at_once)
    else:
        found = apps.prove(args.list, args.out, args.at_once)
    for row in found:
        if not row["good"]:
            print(json.dumps(row, ensure_ascii=False))
    print(f"{sum(row['good'] for row in found)} of {len(found)} tasks are judged right")


def noise(args: argparse.Namespace) -> None:
    from .nearby import save
    from .noise import fetch

    fetch(args.folder)
    if args.nearby:
        save(args.nearby, args.folder)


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
    from desktops.desktop import CutOff
    from desktops.episode import lines as said_in
    from desktops.mac import described
    from desktops.voice import SILENT
    from desktops.voice import load as spoken
    from native_eval.link import Remote

    from .apps import about as about_app
    from .episodes import Judged, in_real_time, one_at_a_time, trained
    from .in_turn import Asking
    from .in_turn import spoken as begun
    from .left_open import Answering
    from .model import Model, ModelFailed
    from .noise import background, kind, scenes

    if len({CONDITIONS[name].trained for name in args.condition}) > 1:
        raise SystemExit("a trained model answers in its own form, so it needs a run of its own")
    alone = args.nobody or args.popups
    if args.wait and not CONDITIONS[args.condition[0]].trained:
        raise SystemExit("--wait is only for a trained model")
    others = args.osworld or args.office or args.unseen or args.apps or args.made or args.pool or args.stops
    if (others or args.noise or alone) and not CONDITIONS[args.condition[0]].trained:
        raise SystemExit("--osworld, --office, --unseen, --apps, --made, --pool, --stops, --noise, --nobody and --popups are only for a trained model")
    if (others or args.pages) and (args.noise or alone):
        raise SystemExit("--noise, --nobody and --popups go only with our own tasks")
    if args.popups and args.noise:
        raise SystemExit("--popups goes without --noise")
    if args.mac and not (args.osworld or args.office):
        raise SystemExit("--mac is only for --osworld and --office")
    if args.same_language and not args.noise:
        raise SystemExit("--same-language is about the people nearby, who only talk with --noise")
    where = scenes(reference())
    if args.noise and (others := [name for name in args.task or () if kind(name) not in where]):
        raise SystemExit(f"only the tasks of the first batch have a scene with noise, not {', '.join(others)}")
    asked: Any = Remote(args.socket) if CONDITIONS[args.condition[0]].trained else Model(args.socket)
    agent, end, cut_off = args.agent or getattr(asked, "name", "MiniCPM-o 4.5"), time.monotonic() + 60 * args.minutes, 0
    mac = described(args.mac) if args.mac else None
    for name, (task, limits) in chosen(args).items():
        task = replace(task, app=mac) if mac else task
        for condition in args.condition:
            if time.monotonic() > end:
                print("out of time", flush=True)
                return
            folder, c = args.out / f"{name}-{condition}", CONDITIONS[condition]
            with claimed(folder) as mine:
                if not mine:
                    continue
                listed = made(args.made)[name] if args.made else pooled(args.pool)[name] if args.pool else {}
                said = {task.utterance: task.row.get("clip", name)} if args.office or args.unseen or args.apps or args.pages else {line: f"{name}.{n}" for n, line in enumerate(said_in(task))} if args.made or args.pool or args.stops else said_in(task)
                clips = dict.fromkeys(said_in(task), SILENT) if alone else spoken(args.clips, said) if c.sound else {}
                several = listed.get("requests")
                clips, ends = (begun(listed, clips), {"ends": partial(Answering if "open" in listed else Asking, several)}) if several else (clips, {"ends": Judged} if args.pages else {})
                sound, about = background(args.noise, name, where[kind(name)], args.below, args.same_language) if args.noise else (None, {})
                try:
                    if c.trained:
                        row = trained(task, limits, asked, clips, folder, agent, args.pointer, sound, args.wait, **ends)
                    elif c.live:
                        row = in_real_time(task, limits, asked.ask, clips, folder, agent, args.pointer)
                    else:
                        request = clips[task.utterance].sound if c.sound else task.utterance
                        row = one_at_a_time(task, limits.actions, condition, asked.ask, request, folder, agent, args.pointer)
                except ModelFailed:
                    raise
                except CutOff:
                    cut_off += 1
                    print(json.dumps({"task": name, "condition": condition, "agent": agent, "stop": "cut off by the machine", "error": traceback.format_exc()}), flush=True)
                    continue
                except Exception:
                    (folder / "crash.txt").write_text(traceback.format_exc(), encoding="utf-8")
                    row = {"success": False, "stop": "crash", "actions": 0, "answers": 0}
                if args.made or args.pool or args.office or args.unseen or args.apps or args.pages or args.stops:
                    row["language"] = task.lang
                if args.office:
                    row |= {"app": task.row["app"], "length": task.row["measured"]}
                if args.unseen:
                    row |= {"app": task.row["program"], "length": task.row["length"], "kind": task.row["kind"]}
                if args.apps:
                    row |= about_app(task.row, row)
                if args.stops:
                    row |= after_the_stop(task.row, folder, row)
                if listed.get("lines"):
                    row |= after_the_change(listed, folder, row["stop"] == "crash")
                if several:
                    row |= (when_open if "open" in listed else one_by_one)(listed, folder, row["stop"] == "crash")
                suite = OSWORLD if args.osworld else OFFICE if args.office else UNSEEN if args.unseen else MADE_APPS if args.apps else PAGES if args.pages else STOPS if args.stops else POPUPS if args.popups else NOBODY if args.nobody else POOL if args.pool else TURNS if listed.get("lines") else LEFT_OPEN if "open" in listed else IN_TURN if several else None
                row = {"task": name, "condition": condition, "agent": agent, **({"suite": suite} if suite else {}), **({"noise": about} if about else {}), **({"wait": True} if args.wait else {}), **({"window": windows(args.windows)[name]} if args.windows else {}), **row}
                (folder / "result.json").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
                print(json.dumps(row, ensure_ascii=False), flush=True)
    if cut_off:
        raise SystemExit(f"runs that the machine has cut off: {cut_off}. They don't count, and the same command starts them again")


def after_the_stop(row: dict[str, Any], folder: Path, run: dict[str, Any]) -> dict[str, Any]:
    """The verdict on a run in which the user has said to stop."""
    from sd_server import eventlog

    from .stopping import NEVER, judge, passed

    verdict = NEVER if run["stop"] == "crash" else judge(row, eventlog.load(folder / f"{folder.name}.jsonl"), run)
    return {"success": passed(verdict), "place": row["place"], "way": row["then"]["way"], "moment": row["moment"], "verdict": verdict}


def after_the_change(row: dict[str, Any], folder: Path, crashed: bool) -> dict[str, Any]:
    """The verdict on a run in which the user has changed their mind, or on one of our own requests."""
    from sd_server import eventlog
    from task_maker.exam import judge
    from task_pool import exam
    from task_pool.pool import in_real_programs

    log = None if crashed else eventlog.load(folder / f"{folder.name}.jsonl")
    if "worlds" in row:
        verdict, about = {} if crashed else judge(row, row["worlds"], log), {"change": row["lines"][0]["kind"]}
    else:
        verdict, about = {} if crashed else exam.judge(row, log), {"change": row["kind"], "family": exam.family(row), "in real programs": any(map(in_real_programs, exam.named(row)))}
    return {"success": verdict.get("passed", False), **about, "verdict": verdict}


def one_by_one(row: dict[str, Any], folder: Path, crashed: bool) -> dict[str, Any]:
    """The verdict on a run in which the user has asked for one thing after another."""
    from sd_server import eventlog

    from .in_turn import judge, passed

    verdicts = [{"asked": False} for _ in row["requests"]] if crashed else judge(row, row["worlds"], eventlog.load(folder / f"{folder.name}.jsonl"))
    return {"success": passed(verdicts), "requests": verdicts}


def when_open(row: dict[str, Any], folder: Path, crashed: bool) -> dict[str, Any]:
    """The verdict on a run whose request leaves something open or can't be done, or only looks like it."""
    from sd_server import eventlog

    from .left_open import judge, passed

    verdict = {"heard": False} if crashed else judge(row, row["worlds"], eventlog.load(folder / f"{folder.name}.jsonl"))
    return {"success": passed(row, verdict), "open": row["open"]["kind"], "verdict": verdict}


def logged(command: Sequence[str], path: Path) -> subprocess.Popen[bytes]:
    with open(path, "ab") as log:
        return subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)


def attempt(args: argparse.Namespace) -> bool:
    """Starts the desktops of every session and then the model. False if one of them broke down before all tasks were done."""
    links, logs = (args.out / "links").resolve(), args.out / "logs"
    for folder in (links, logs):
        folder.mkdir(parents=True, exist_ok=True)
    options = ["--clips", str(args.clips)] if args.clips else []
    options += [word for name in args.condition or ("live-trained",) for word in ("--condition", name)]
    options += [word for name in args.task or () for word in ("--task", name)]
    options += ["--osworld", *map(str, args.osworld)] if args.osworld else []
    options += [word for name in ("office", "unseen", "apps", "pages", "made", "pool", "stops", "windows", "mac") if getattr(args, name) for word in (f"--{name}", str(getattr(args, name)))]
    options += ["--noise", str(args.noise), "--below", str(args.below)] if args.noise else []
    options += ["--same-language"] if args.same_language else []
    options += [f"--{name}" for name in ("pointer", "nobody", "popups", "wait") if getattr(args, name)]
    sockets, sessions = [links / f"{os.getpid()}-{n}" for n in range(args.sessions)], []
    try:
        for socket in sockets:
            socket.unlink(missing_ok=True)
            sessions.append(logged([sys.executable, "-m", "realtime_cost", "tasks", str(socket), str(args.out), *options], logs / f"{socket.name}.log"))
        for socket, session in zip(sockets, sessions):
            while not socket.exists():
                if session.poll() is not None:
                    raise SystemExit(f"a session ended before the model started, see {logs / socket.name}.log")
                time.sleep(0.1)
        command = [word for part in args.model for word in (map(str, sockets) if part == LINKS else (part,))]
        logged(command, logs / f"{os.getpid()}-model.log").wait()
        return not any([session.wait(LAST_RUN_SECONDS) for session in sessions])
    except subprocess.TimeoutExpired:
        return False
    finally:
        for session in sessions:
            session.terminate()
            session.wait()


def run(args: argparse.Namespace) -> None:
    if LINKS not in args.model:
        raise SystemExit(f"the command for the model has no {LINKS}, which stands for the socket files")
    if args.mac and args.sessions > 1:
        raise SystemExit("there is only one Mac, so --mac goes with one session")
    if not any(attempt(args) for _ in range(STARTS)):
        raise SystemExit(f"stopped after {STARTS} starts, see {args.out / 'logs'}. The same command goes on from here")
    show([args.out], args.made)


def show(folders: Sequence[Path], path: Path | None = None) -> None:
    from desktop_sessions.made import made_task

    from .score import load, report

    if len({folder.name for folder in folders}) < len(folders):
        raise SystemExit("the folders need different names, because the names are the columns of the table")
    rows = {name: row for name, row in (made(path) if path else {}).items() if not (row.get("lines") or "requests" in row)}
    lengths, known = reference() | {name: row["steps"] for name, row in rows.items()}, known_tasks() | {
        name: made_task(row, row["worlds"], any_route=True) for name, row in rows.items()}
    suites = defaultdict(dict)
    for folder in folders:
        runs = load(folder, lengths, known, {name: row["goal"] for name, row in rows.items()})
        conditions = [name for name in CONDITIONS if any(run["condition"] == name for run in runs)]
        for name in conditions:
            title = [folder.name] * (len(folders) > 1 or len(conditions) == 1) + [name] * (len(conditions) > 1)
            for run in runs:
                if run["condition"] == name:
                    suites[run["suite"]].setdefault(", ".join(title), []).append(run)
    print("\n\n".join(report(suites[suite], suite) for suite in sorted(suites)) or "no finished runs")


def early(args: argparse.Namespace) -> None:
    from .early import load, report

    print(report({folder.name: load(folder, known_tasks()) for folder in args.out}))


def main() -> None:
    parser = argparse.ArgumentParser(prog="realtime_cost", description="How much ability a model loses when it works in real time.")
    parts = parser.add_subparsers(required=True)

    lists = argparse.ArgumentParser(add_help=False)
    lists.add_argument("--made", type=Path, metavar="LIST", help="the tasks for the exam in this list from tools/task_maker instead of ours")
    own = argparse.ArgumentParser(add_help=False)
    own.add_argument("--pool", choices=("familiar", "practice", "test"), help="this group of our own requests, with all that the user says in between (docs/design/task-pool.md)")
    desktops = argparse.ArgumentParser(add_help=False, parents=[lists, own])
    desktops.add_argument("--pointer", action="store_true", help="show the mouse pointer in the screens")
    desktops.add_argument("--noise", type=Path, metavar="FOLDER", help="background noise from the first to the last second, from the recordings that `noise` has put there")
    desktops.add_argument("--below", type=float, default=15, metavar="DB", help="how much quieter than the user's voice the noise is")
    desktops.add_argument("--same-language", action="store_true", help="with --noise, people nearby speak the language of the request. Without this, they always speak English")
    desktops.add_argument("--nobody", action="store_true", help="nobody speaks for a minute, so the model should do nothing")
    desktops.add_argument("--popups", action="store_true", help="the same with 12 things that come up by themselves and that training must never show")
    desktops.add_argument("--wait", action="store_true", help="the model can only listen until the user has finished, whatever it wants to do")
    desktops.add_argument("--osworld", type=Path, nargs=2, metavar=("CODE", "FILES"), help="the tasks of OSWorld instead of ours, from these copies (tools/osworld/README.md)")
    desktops.add_argument("--office", type=Path, metavar="LIST", help="the tasks for the exam in this list from tools/ubuntu_tasks, which are done in LibreOffice, instead of ours")
    desktops.add_argument("--mac", type=Path, metavar="FILE", help="do the tasks for --osworld or --office on a Mac. The file says how to reach it (tools/desktops/README.md)")
    desktops.add_argument("--unseen", type=Path, metavar="LIST", help="the tasks in this list instead, which are done in programs that no training has shown (tools/unseen_programs/README.md)")
    desktops.add_argument("--apps", type=Path, metavar="LIST", help="the tasks in this list from tools/made_apps instead, in applications that a model wrote and no training has shown")
    desktops.add_argument("--pages", type=Path, metavar="LIST", help="the tasks in this list instead, which are pages of MiniWoB++ that judge themselves (pages.py)")
    desktops.add_argument("--stops", type=Path, metavar="LIST", help="the tasks in this list instead, in which the user says to stop in the middle (stopping.py)")
    desktops.add_argument("--windows", type=Path, metavar="LIST", help="our own tasks that are in this file, each with another place, size and zoom of the page: the name of a task on the web desktop, a tab and the window (tools/desktop_sessions/desk.py)")

    p = parts.add_parser("lines", parents=[own], help="print the requests for python -m voices.speak, each with another person")
    p.add_argument("--task", action="append")
    p.add_argument("--nearby", action="store_true", help="what people nearby say in Mandarin instead, for noise --nearby")
    p.set_defaults(run=lines)

    p = parts.add_parser("prove", help="do the tasks of a list for --apps or --office the way the list has it, to see whether they are judged right at the start and at the end")
    p.add_argument("list", type=Path)
    p.add_argument("out", type=Path, help="a new folder for the logs")
    p.add_argument("--office", action="store_true", help="the list is one for --office")
    p.add_argument("--mac", type=Path, metavar="FILE", help="with --office, on a Mac, as for run")
    p.add_argument("--task", action="append", help="with --office, only these tasks")
    p.add_argument("--at-once", type=int, default=4, help="how many desktops run at the same time")
    p.set_defaults(run=prove)

    p = parts.add_parser("noise", help="download the recordings for --noise")
    p.add_argument("folder", type=Path)
    p.add_argument("--nearby", type=Path, metavar="CLIPS", help="also put the conversations in Mandarin there that --same-language needs, from what python -m voices.speak made of lines --nearby")
    p.set_defaults(run=noise)

    p = parts.add_parser("model", help="load the model and answer the questions that come through a socket file")
    p.add_argument("weights", type=Path)
    p.add_argument("socket")
    p.add_argument("--live", action="store_true", help="for the condition live, which needs a process of its own")
    p.add_argument("--checkpoint", type=Path, help="what training exported")
    p.set_defaults(run=model)

    p = parts.add_parser("tasks", parents=[desktops], help="open the socket file, wait for the model and run whole tasks on a desktop. live-trained waits for python -m native_eval model")
    p.add_argument("socket")
    p.add_argument("out", type=Path)
    p.add_argument("--condition", action="append", choices=CONDITIONS, required=True)
    p.add_argument("--clips", type=Path, help="what python -m voices.speak wrote")
    p.add_argument("--task", action="append", help="only these tasks")
    p.add_argument("--agent", help="the name of the model in the logs")
    p.add_argument("--minutes", type=float, default=1e9, help="start no new run after this time")
    p.set_defaults(run=tasks)

    p = parts.add_parser("run", parents=[desktops], help="do all of this with one model: its desktops, the model itself, and the table")
    p.add_argument("out", type=Path)
    p.add_argument("--clips", type=Path, help="what python -m voices.speak wrote")
    p.add_argument("--condition", action="append", choices=CONDITIONS, help="live-trained if there is none")
    p.add_argument("--task", action="append", help="only these tasks")
    p.add_argument("--sessions", type=int, default=1, help="how many desktops the model works on at once")
    p.add_argument("model", nargs="+", help=f"after --, the command that starts the model. {LINKS} stands for the socket files, one for each session")
    p.set_defaults(run=run)

    p = parts.add_parser("score", parents=[lists], help="the table for finished runs, with a column for each folder and condition")
    p.add_argument("out", type=Path, nargs="+")
    p.set_defaults(run=lambda args: show(args.out, args.made))

    p = parts.add_parser("early", help="how soon the model began in finished runs of our own tasks, and what it did before that was clear. Two folders are also compared")
    p.add_argument("out", type=Path, nargs="+")
    p.set_defaults(run=early)

    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
