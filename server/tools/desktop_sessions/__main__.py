"""Records tasks on desktops and turns the runs that a checker accepts into sessions."""

import argparse
import json
import random
import shutil
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import cache, partial
from multiprocessing import SimpleQueue
from pathlib import Path
from typing import Any

from closed_loop.tasks import TASKS

AFTER, LONG_AFTER = (3, 6), (11, 13)
MOST_USELESS = 2
# How many wrong menus are opened first, and how often.
WRONG_LOOKS = {1: 4, 2: 4, 3: 2}
# How many times in a row the same step brings nothing, and how often.
DEAD_TIMES = {1: 5, 2: 3, 3: 2}
APART_SECONDS = 1.7
model = None


@cache
def codec(tokenizer: Path):
    from sd_server.native.format import Codec
    from transformers import PreTrainedTokenizerFast

    return Codec(PreTrainedTokenizerFast(tokenizer_file=str(tokenizer)), *([model.settings] if model else []))


def listed(path: Path) -> dict[str, dict[str, Any]]:
    """The tasks of a list from task_maker. A task that is in it several times, each time from another first screen, has another name in `as`."""
    return {row.get("as", row["id"]): row for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())}


def connect(places: SimpleQueue) -> None:
    """Gives this process a session of the model. They don't all start in the same moment, because the model is slowest then."""
    from native_eval.link import Remote

    global model
    number, socket = places.get()
    model = Remote(socket)
    time.sleep(number * APART_SECONDS)


def attempt(name: str, made: dict[str, Any] | None, earlier: Path | None, args: argparse.Namespace) -> dict[str, Any]:
    """`earlier` is what an open model has done in this task, if that is to be done again."""
    from desktops.episode import lines
    from desktops.voice import clip_id, load
    from sd_server import eventlog

    from . import real
    from .asking import Talker
    from .dead import dead
    from .desk import with_desk
    from .made import begins, from_elsewhere, harm, late, made_task, misplaced, routes, worded
    from .practice import Practice
    from .program import Program, spoken
    from .record import record
    from .replay import Replay, moves

    folder = args.out / name
    result = folder / "result.json"
    if result.exists():
        return json.loads(result.read_text(encoding="utf-8"))
    shutil.rmtree(folder, ignore_errors=True)
    options, slips = special(name, args)
    try:
        if made and "functions" in made:
            solved = json.loads((earlier / "result.json").read_text(encoding="utf-8"))
            source, texts = solved["source"], [made["request"], *(line["text"] for line in made.get("lines", ()))]
            todo, rng = real.moves(earlier / str(solved.get("part", "")), made["request"], made["app"]), random.Random(f"astray/{args.round}/{name}")
            todo, begins = real.in_parts(todo, solved.get("cuts", ()))
            if not begins and rng.random() < args.astray:
                todo = real.astray(todo, made, rng.choices([*WRONG_LOOKS], WRONG_LOOKS.values())[0], rng)
            rng = random.Random(f"dead/{args.round}/{name}")
            if not begins and rng.random() < args.dead:
                todo = dead(todo, made, rng.choices([*DEAD_TIMES], DEAD_TIMES.values())[0], rng)
            said = ["\n".join(texts[: number + 1]) for number in range(len(texts))]
            row = real.record(made, args.worlds, folder, [*load(args.clips, said).values()], codec(args.tokenizer), args.round,
                              worker=partial(real.Again, moves=todo, begins=begins), agent=source["name"], after=options["after"])
            row |= {"round": args.round, "clips": [clip_id(line) for line in said], "sources": [source]}
            result.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
            return row
        if made and "from" in made:
            options["before"] = made["before"]
        elif made and args.round > 1:
            made = from_elsewhere(made, args.worlds, random.Random(f"start/{args.round}/{name}"))
        if made:
            made = with_desk(made, name, args.round)
        if earlier:
            source = json.loads((earlier / "result.json").read_text(encoding="utf-8"))["source"]
            options |= {"worker": partial(Replay, moves=moves(earlier)), "agent": source["name"]}
        elif model:
            allowed = random.Random(f"useless/{args.round}/{name}").randint(0, MOST_USELESS)
            practice = partial(Practice, model=model, routes=routes(made, args.worlds), worded=partial(worded, made, args.worlds), allowed=allowed,
                               harmed=lambda obs: bool(harm(made, args.worlds, [obs.state])))
            options |= {"worker": practice, "agent": model.name}
        elif made and {"asks", "done", "looks", "early"} & made.keys():
            asks, done = made.get("asks"), made.get("done", "")
            last = done if made.get("lines") or not asks else asks["question"]
            options |= {"worker": partial(Talker, slips=slips, at=args.at, asks=asks, done=done, begins=begins(made, args.worlds)), "after": max(options["after"], len(spoken(last)) + 1)}
        else:
            options |= {"worker": partial(Program, slips=slips, at=args.at)}
        task = made_task(made, args.worlds, any_route=bool(earlier) or not model and "ignored" in slips) if made else TASKS[name]
        # Other people say the same words after other requests, so the clip of a line is named after everything the user has said until then.
        said = ["\n".join(lines(task)[: number + 1]) for number in range(len(lines(task)))] if task.utterance else []
        clips = dict(zip(lines(task), load(args.clips, said).values()))
        row = record(task, folder, clips, codec(args.tokenizer), args.round, alone=made and made.get("alone"), **options)
        row |= {"round": args.round, "clips": [clip_id(line) for line in said]}
        if made:
            log = eventlog.load(folder / "log.jsonl")
            row |= {"harm": harm(made, args.worlds, (event["value"] for event in log.all("state"))), "late steps": late(made, args.worlds, log), "misplaced": misplaced(made, args.worlds, log), "start": made["start"]}
            row |= {"from": made["from"]} if "from" in made else {}
            row |= {"cannot": True} if made.get("asks", {}).get("what") == "cannot" else {}
        if earlier:
            row["sources"] = [source]
    except Exception:
        return {"task": name, "error": traceback.format_exc()}
    result.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    return row


def special(name: str, args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    """What is special about this run, and which slips there are in it."""
    rng = random.Random(f"special/{args.round}/{name}")
    options = {
        "late": args.late, "still": rng.random() < 0.5, "stir": rng.random() < args.stir, "quiet": rng.random() < args.quiet,
        "after": rng.randint(*(LONG_AFTER if rng.random() < args.long else AFTER)),
    }
    return options, rng.choices(args.kinds, k=rng.randint(1, args.most)) if rng.random() < args.slips else []


def good(row: dict[str, Any]) -> bool:
    """That something can't be done is said once in the tasks that are made for it, and never in others."""
    if "error" in row or not row["done"] or row.get("given up", 0) != row.get("cannot", False):
        return False
    ends = "limit" if row.get("lines") == [] else "impossible" if row.get("cannot") and len(row["lines"]) == 1 else "finish"
    return row["ended"] == ends and not any(row.get(key) for key in ("log", "harm", "late steps", "misplaced", "with a problem", "at once"))


def record_all(args: argparse.Namespace) -> None:
    from .record import can_record

    if args.tasks.suffix == ".jsonl":
        names = listed(args.tasks)
    else:
        names = dict.fromkeys(args.tasks.read_text(encoding="utf-8").split())
        if unknown := {name for name in names if name not in TASKS or not can_record(TASKS[name])}:
            raise SystemExit(f"not tasks on the web desktop: {', '.join(sorted(unknown))}")
    again = {}
    if args.again:
        again = {path.parent.name: path.parent for path in args.again.glob("*/result.json") if good(json.loads(path.read_text(encoding="utf-8")))}
        names = {name: row for name, row in names.items() if name in again}
    args.out.mkdir(parents=True, exist_ok=True)
    rows, places = [], SimpleQueue()
    for place in enumerate(args.sockets):
        places.put(place)
    with ProcessPoolExecutor(len(args.sockets) or args.at_once, initializer=connect if args.sockets else None, initargs=(places,) if args.sockets else ()) as pool:
        for ended in as_completed([pool.submit(attempt, name, made, again.get(name), args) for name, made in names.items()]):
            rows.append(ended.result())
            print(json.dumps({key: value for key, value in rows[-1].items() if key != "notes"}, ensure_ascii=False), flush=True)
    print(f"{sum(map(good, rows))} of {len(rows)} ended well, {sum(bool(row.get('log')) for row in rows)} have a faulty log, {sum('error' in row for row in rows)} broke off")


def series(args: argparse.Namespace) -> None:
    from .made import in_series

    rows = [row for row in listed(args.tasks).values() if row["steps"] <= args.steps]
    with open(args.out, "w", encoding="utf-8") as out:
        out.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in in_series(rows, args.worlds, args.count, random.Random(str(args.out.name)), args.soon))


def quiet(args: argparse.Namespace) -> None:
    from .alone import furnish, make

    rows = [row for path in args.tasks for row in listed(path).values()]
    if args.without:
        left_out = {*args.without.read_text(encoding="utf-8").split()}
        rows = [row for row in rows if row["id"] not in left_out]
    pops = [pop for pop in listed(args.pops).values() if not pop["fault"]]
    for name in {row["contents"] for row in rows}:
        furnish(args.worlds, name, args.out / "worlds", pops)
    phrases = json.loads(args.phrases.read_text(encoding="utf-8"))
    counts = {name: getattr(args, name) for name in ("nobody", "later", "about", "pairs")}
    made = make(rows, args.out / "worlds", pops, phrases, counts, random.Random(str(args.out.name)))
    with open(args.out / "tasks.jsonl", "w", encoding="utf-8") as out:
        out.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in made)


def starts(args: argparse.Namespace) -> None:
    from .elsewhere import pick

    want = {first: int(count) for first, count in (each.split("=") for each in args.want)}
    earlier = [row for path in args.after for row in listed(path).values()]
    rows = pick([*listed(args.tasks).values()], args.worlds, want, args.times, random.Random(args.out.name), earlier)
    args.out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def turn(folder: Path, args: argparse.Namespace, training: dict[str, dict[str, Any]]):
    from .convert import convert

    return convert(f"{args.name}-{folder.name}", folder, args.clips, args.out, codec(args.tokenizer), training, args.own)


def convert_all(args: argparse.Namespace) -> None:
    from sd_server.native.session_file import write

    rows = {path.parent: json.loads(path.read_text(encoding="utf-8")) for path in sorted(args.runs.glob("*/result.json"))}
    kept = {folder: row for folder, row in rows.items() if good(row)}
    training = listed(args.training) if args.training else {}
    for name in ("audio", "screens"):
        (args.out / name).mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(args.at_once) as pool:
        write(args.out / f"{args.name}.jsonl", pool.map(partial(turn, args=args, training=training), kept, chunksize=4))
    print(f"{len(kept)} of {len(rows)} runs became sessions, {sum(row['task'] in training for row in kept.values())} of them for training")


def way(text: str):
    from .tries import Way

    name, _, times = text.partition("=")
    return Way(name, int(times))


def try_all(args: argparse.Namespace) -> None:
    from .tries import run, summary, tries

    args.out.mkdir(parents=True, exist_ok=True)
    print(summary(run(tries(listed(args.tasks).values(), args.ways), args.sockets, args.desks, out=args.out, worlds=args.worlds, clips=args.clips, seed=args.seed)))


def keep(args: argparse.Namespace) -> None:
    from sd_server.native.session_file import Source, write

    from .tries import session

    folders = [path.parent for path in sorted(args.runs.glob("*/result.json"))]
    for name in ("audio", "screens"):
        (args.out / name).mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(args.at_once) as pool:
        made = partial(session, name=args.name, clips=args.clips, out=args.out, listed=listed(args.tasks), source=Source(**json.loads(args.source)))
        write(args.out / f"{args.name}.jsonl", pool.map(made, folders, chunksize=4))
    print(f"{len(folders)} tries became sessions")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m desktop_sessions", description=__doc__)
    commands = parser.add_subparsers(required=True)

    p = commands.add_parser("record", help="let the reference solutions do tasks at the pace of the model. The same command goes on where it was stopped")
    p.add_argument("tasks", type=Path, help="a list from task_maker, or a file with the names of evaluation tasks, all on the web desktop")
    p.add_argument("out", type=Path, help="folder that gets one folder for each task")
    p.add_argument("--worlds", type=Path, help="folder with the contents that task_maker wrote for its tasks")
    p.add_argument("--again", type=Path, help="what `python -m teacher solve` wrote. Its good runs are done again instead of the reference solutions")
    p.add_argument("--sockets", nargs="+", default=[], help="let a trained model do the tasks, one at a time for each of these socket files, and let the reference solution take over once it goes wrong. Then start `python -m native_eval model --realtime` with the same files")
    p.add_argument("--late", type=float, default=0.4, help="share of the page loads that take one to nine seconds longer")
    p.add_argument("--stir", type=float, default=0.5, help="share of the tasks after which something happens on the screen by itself")
    p.add_argument("--long", type=float, default=0.1, help="share of the tasks that are followed by 11 to 13 seconds instead of 3 to 6")
    p.add_argument("--quiet", type=float, default=0.0, help="share of the tasks in which nothing ever happens on the screen by itself")
    p.add_argument("--slips", type=float, default=0.1, help="share of the tasks in which a click is to go wrong, if there is one that can")
    p.add_argument("--most", type=int, default=1, help="how many clicks at most are to go wrong in such a task")
    p.add_argument("--kinds", nargs="+", default=["missed", "ignored"], choices=["missed", "ignored", "wrong", "alike"], help="what can go wrong: the click lands beside its target, never reaches the application, hits another element without doing any harm, or opens something that looks alike, such as the same meeting on another day")
    p.add_argument("--at", default=".+", help="only a click on an element whose whole name matches this can go wrong, such as 'calendar\\..+'")
    p.add_argument("--astray", type=float, default=0.0, help="share of the runs of --again in LibreOffice and in settings that look into one to three wrong menus or pages before the right one, if the teacher used one")
    p.add_argument("--dead", type=float, default=0.0, help="share of the runs of --again in real software in which a step brings nothing, one to three times in a row, before another one that works, if there is a place for it")
    p.add_argument("--round", type=int, default=1, help="how many times these tasks have been recorded, this time included. From the second time on, they start on another screen, and all that is left to chance is different")
    p.set_defaults(do=record_all)

    s = commands.add_parser("series", help="write a list in which two or three tasks with the same contents follow each other in one run")
    s.add_argument("tasks", type=Path, help="a list from task_maker")
    s.add_argument("out", type=Path, help="the new list")
    s.add_argument("--worlds", type=Path, required=True, help="folder with the contents that task_maker wrote for its tasks")
    s.add_argument("--count", type=int, required=True)
    s.add_argument("--steps", type=int, default=6, help="leave out tasks that take more steps")
    s.add_argument("--soon", type=float, default=0.0, help="share of the further requests that follow after less than a second, so that the work on the one before has just begun")
    s.set_defaults(do=series)

    a = commands.add_parser("alone", help="write a list of runs in which nobody asks for anything for a while, or never, and contents with everything that comes up by itself")
    a.add_argument("tasks", type=Path, nargs="+", help="lists from task_maker")
    a.add_argument("out", type=Path, help="folder for tasks.jsonl and worlds")
    a.add_argument("--worlds", type=Path, required=True, help="folder with the contents that task_maker wrote for these tasks")
    a.add_argument("--pops", type=Path, required=True, help="the texts of what comes up, and what somebody says about it")
    a.add_argument("--phrases", type=Path, required=True, help="what somebody says who wants to read a message or a mail that has just come in, by language and application")
    a.add_argument("--without", type=Path, help="a file with the names of tasks to leave out")
    a.add_argument("--nobody", type=int, required=True, help="runs without a request")
    a.add_argument("--later", type=int, required=True, help="runs in which one comes after 15 to 60 seconds")
    a.add_argument("--about", type=int, required=True, help="runs in which it is about something that has just come up")
    a.add_argument("--pairs", type=int, required=True, help="how many runs without a request are the same as one with a request until the user speaks")
    a.set_defaults(do=quiet)

    e = commands.add_parser("elsewhere", help="write a list of tasks that start on a screen from which another step has to come first")
    e.add_argument("tasks", type=Path, help="a list from task_maker")
    e.add_argument("out", type=Path, help="the new list")
    e.add_argument("--worlds", type=Path, required=True, help="folder with the contents that task_maker wrote for its tasks")
    e.add_argument("--want", nargs="+", required=True, metavar="FIRST=COUNT", help="how many tasks for each kind of first step, which elsewhere.py names")
    e.add_argument("--times", type=int, default=1, help="how often at most a task may be in the list, together with those of --after")
    e.add_argument("--after", nargs="*", type=Path, default=[], metavar="LIST", help="lists that this command has written before")
    e.set_defaults(do=starts)

    q = commands.add_parser("convert", help="turn the runs that ended well into a list of sessions")
    q.add_argument("runs", type=Path, help="what `record` wrote, or `python -m native_eval run`")
    q.add_argument("out", type=Path, help="folder for the list and its files")
    q.add_argument("name", help="name of the list, and the beginning of the names of its sessions")
    q.add_argument("--training", type=Path, help="the list of the tasks made for training. Runs of all other tasks become test sessions")
    q.add_argument("--own", type=Path, help="what `python -m voices.speak` wrote for the lines of the computer. In some of the sessions in which it speaks, they can be heard in the microphone")
    q.set_defaults(do=convert_all)

    t = commands.add_parser("try", help="let a trained model do each task several times by itself, in real time, and say how often it was right. The same command goes on where it was stopped")
    t.add_argument("tasks", type=Path, help="a list from ubuntu_tasks with tasks in LibreOffice, or what `python -m desktop_programs gates` wrote")
    t.add_argument("out", type=Path, help="folder that gets one folder for each try")
    t.add_argument("--worlds", type=Path, required=True, help="folder with the contents that ubuntu_tasks wrote for these tasks, or with `starts` and `usual.json` for tasks of desktop_programs")
    t.add_argument("--sockets", nargs="+", required=True, help="one session of the model for each of these socket files. Start `python -m native_eval model --realtime` with the same files")
    t.add_argument("--desks", type=int, default=3, help="how many desktops take turns with each session of the model")
    t.add_argument("--ways", nargs="+", type=way, default=[way("greedy=1"), way("t1=4")], metavar="WAY=TIMES", help="how the model decides and how many times it tries: `greedy` for its first choice, `t1` to draw at a temperature of 1, `t1d2` to draw the first two digits of the numbers of a point as well")
    t.add_argument("--seed", type=int, default=1, help="settles when the user begins to speak")
    t.set_defaults(do=try_all)

    k = commands.add_parser("keep", help="turn all tries, right or wrong, into sessions that say what the model wrote and how likely it was, and that nobody learns as they are")
    k.add_argument("tasks", type=Path, help="the list of the tasks")
    k.add_argument("runs", type=Path, help="what `try` wrote")
    k.add_argument("out", type=Path, help="folder for the list and its files")
    k.add_argument("name", help="name of the list, and the beginning of the names of its sessions")
    k.add_argument("--source", required=True, help="the model as JSON with name, version and license")
    k.set_defaults(do=keep)

    for each in (p, q, t, k):
        each.add_argument("--clips", type=Path, required=True, help="what `python -m voices.speak` wrote for the requests")
    for each in (p, q):
        each.add_argument("--tokenizer", type=Path, required=True, help="tokenizer.json of the base model")
    for each in (p, q, k):
        each.add_argument("--at-once", type=int, default=1, help="how many desktops or processes work at the same time")

    args = parser.parse_args()
    args.do(args)


if __name__ == "__main__":
    main()
