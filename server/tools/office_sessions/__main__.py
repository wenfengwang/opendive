"""Does tasks in LibreOffice like a person, records them, and turns the ones that were done right into training sessions."""

import argparse
import json
import multiprocessing
import random
import shutil
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import suppress
from functools import cache, partial
from pathlib import Path
from typing import Any

Row = dict[str, Any]
TRIES = 2


@cache
def codec(tokenizer: Path):
    from sd_server.native.format import Codec
    from transformers import PreTrainedTokenizerFast

    return Codec(PreTrainedTokenizerFast(tokenizer_file=str(tokenizer)))


def load(path: Path) -> list[Row]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def save(path: Path, rows: list[Row]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def world(row: Row, worlds: list[Path]) -> Path:
    return next(some for some in worlds if (some / row["contents"]).is_dir())


def heard(folders: list[Path]) -> dict[str, tuple[Path, str]]:
    """Where the recording of each request is. Only those that a recognizer has understood count."""
    return {name.partition("-")[2]: (folder, name) for folder in folders for name in (folder / "fine.txt").read_text(encoding="utf-8").split()}


def voice(row: Row) -> str:
    """Under which name the request was spoken. The same task with another beginning has the same recording."""
    return row.get("voice", row["id"])


def voices(row: Row) -> list[str]:
    """The names of everything that is said in a task, the request first."""
    return [voice(row), *(f"{voice(row)}-line{n}" for n in range(len(row.get("lines", ()))))]


def another_office() -> None:
    """The LibreOffice that reads the files for ubuntu_tasks can go down on a busy machine, and nothing after that would work any more."""
    from ubuntu_tasks import desk

    with suppress(Exception):
        desk.office().__exit__()
    desk.office.cache_clear()


def attempt(row: Row, clips: list[tuple[Path, str]], args: argparse.Namespace) -> Row:
    from desktops.voice import Clip

    from desktop_sessions.convert import read_clip

    from .person import WAYS
    from .record import record, wait_for_turn

    folder = args.out / row["id"]
    if (folder / "result.json").exists():
        return json.loads((folder / "result.json").read_text(encoding="utf-8"))
    shutil.rmtree(folder, ignore_errors=True)
    said = [Clip(sound.astype("float32") / 32768, tuple(clip["words"])) for clip, sound in (read_clip(*clip) for clip in clips)]
    for _ in range(TRIES):
        wait_for_turn()
        try:
            return record(row, world(row, args.worlds), folder, said, codec(args.tokenizer), args.catalog, args.seed, out=args.out_of_training, ways=WAYS | args.ways)
        except Exception:
            problem = traceback.format_exc()[-3000:]
            print(json.dumps({"task": row["id"], "failed": problem[-400:]}, ensure_ascii=False), flush=True)
            shutil.rmtree(folder, ignore_errors=True)
            another_office()
    return {"task": row["id"], "error": problem}


def good(row: Row, result: Row) -> bool:
    """Whether everything is as it should be: in the file, in the log, and in every single move."""
    if "error" in result or result["ended"] != "finish" or result["problem"] or result["missed"] or result["log"] or result["pointer"]:
        return False
    if "effect" not in row:
        return result["done"]
    from .record import as_expected

    return as_expected(row, result["opened"], result["changed"])


def record_all(args: argparse.Namespace) -> None:
    from .kept_out import asks_for, read
    from .record import read_catalog, take_turns

    args.catalog, args.out_of_training = read_catalog(), read(args.kept_out, args.sha256)
    clips = heard(args.clips)
    some = [row for row in load(args.rows) if clips.keys() >= {*voices(row)}]
    rows = [row for row in some if not asks_for(row) & args.out_of_training]
    print(f"{len(some) - len(rows)} of {len(some)} tasks need a command that is left out", flush=True)
    args.out.mkdir(parents=True, exist_ok=True)
    right = 0
    with ProcessPoolExecutor(args.at_once, initializer=take_turns, initargs=(multiprocessing.Value("d", 0.0),)) as pool:
        todo = {pool.submit(attempt, row, [clips[name] for name in voices(row)], args): row for row in rows}
        for n, ended in enumerate(as_completed(todo), 1):
            result = ended.result()
            right += good(todo[ended], result)
            print(json.dumps({"n": n, "right": right} | {k: v for k, v in result.items() if k != "notes"}, ensure_ascii=False), flush=True)
    print(f"{right} of {len(rows)} are right")


def tried(row: Row, catalog: Row, args: argparse.Namespace) -> Row:
    from .quick import do, mislead
    from .record import wait_for_turn

    wait_for_turn()
    return (mislead if args.mistakes else do)(row, world(row, args.worlds), catalog, args.seed)


def try_all(args: argparse.Namespace) -> None:
    from .record import read_catalog, take_turns

    catalog, rows, right = read_catalog(), load(args.rows), 0
    with ProcessPoolExecutor(args.at_once, initializer=take_turns, initargs=(multiprocessing.Value("d", 0.0),)) as pool:
        for ended in as_completed([pool.submit(tried, row, catalog, args) for row in rows]):
            result = ended.result()
            right += result["done"] and result.get("said", "finish") == "finish"
            print(json.dumps(result, ensure_ascii=False, default=str), flush=True)
    print(f"{right} of {len(rows)} are done right")


def leave_out(args: argparse.Namespace) -> None:
    from .kept_out import write

    print(write(args.survey, args.links, args.out, args.seed, args.practiced, args.checked))


def find_all(args: argparse.Namespace) -> None:
    from task_maker.model import Model

    from .finds import make_all
    from .kept_out import read
    from .mix import do_in_vain, look_elsewhere

    rows, near = make_all(args.survey, args.links, args.homes, args.rounds, args.seed, read(args.kept_out, args.sha256), Model(args.writer), Model(args.reader), args.at_once)
    catalog = json.loads((args.survey / "catalog.json").read_text(encoding="utf-8"))
    save(args.out, do_in_vain(look_elsewhere(rows, near, args.seed), catalog, args.seed))


def survey_all(args: argparse.Namespace) -> None:
    from .survey import survey

    survey(args.homes, args.out, args.at_once)


def turn(row: Row, args: argparse.Namespace, clips: dict[str, tuple[Path, str]]):
    from .convert import convert

    return convert(f"{args.name}-{row['id']}", args.runs / row["id"], row, [clips[name] for name in voices(row)], args.out, codec(args.tokenizer))


def convert_all(args: argparse.Namespace) -> None:
    from sd_server.native.session_file import write

    clips = heard(args.clips)
    rows = [row for row in load(args.rows) if (args.runs / row["id"] / "result.json").exists()]
    kept = [row for row in rows if good(row, json.loads((args.runs / row["id"] / "result.json").read_text(encoding="utf-8")))]
    for name in ("audio", "screens"):
        (args.out / name).mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(args.at_once) as pool:
        write(args.out / f"{args.name}.jsonl", pool.map(partial(turn, args=args, clips=clips), kept, chunksize=4))
    print(f"{len(kept)} of {len(rows)} recordings became sessions")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m office_sessions", description=__doc__)
    commands = parser.add_subparsers(required=True)

    s = commands.add_parser("survey", help="give every command in the menus once, to know what each of them does")
    s.add_argument("homes", type=Path, help="home folders from `python -m ubuntu_tasks homes`")
    s.add_argument("out", type=Path, help="folder for catalog.json, menus.json and commands.jsonl")
    s.set_defaults(do=survey_all)

    k = commands.add_parser("leave-out", help="draw the commands that are only for tests, and print the SHA-256 of the list")
    k.add_argument("survey", type=Path)
    k.add_argument("out", type=Path)
    k.add_argument("--seed", required=True)
    k.add_argument("--practiced", type=Path, help="a list of commands that a model has learned already, which cannot be drawn")
    k.add_argument("--checked", type=Path, help='commands whose result a program can check, which are drawn first: {"scalc": [".uno:Name"]}')
    k.set_defaults(do=leave_out)

    f = commands.add_parser("finds", help="make short tasks in which one command has to be found")
    f.add_argument("survey", type=Path)
    f.add_argument("homes", type=Path)
    f.add_argument("out", type=Path)
    f.add_argument("--rounds", type=int, default=2, help="how often each command comes up in both languages")
    f.add_argument("--writer", required=True, help="unix socket of the server with the model that writes")
    f.add_argument("--reader", required=True, help="unix socket of the server with the model that has to understand it")
    f.set_defaults(do=find_all)

    t = commands.add_parser("try", help="do the tasks as fast as LibreOffice follows")
    t.add_argument("rows", type=Path, help="tasks of ubuntu_tasks")
    t.add_argument("--mistakes", action="store_true", help="do a step of each task wrong, and let helper.py go on from there")
    t.set_defaults(do=try_all)

    p = commands.add_parser("record", help="do the tasks at the pace of a model. The same command goes on where it was stopped")
    p.add_argument("rows", type=Path, help="tasks of ubuntu_tasks, or short ones of `finds`")
    p.add_argument("out", type=Path, help="folder that gets one folder for each task")
    p.add_argument("--ways", type=json.loads, default={}, help='how often each way to a command is taken, where it differs from the usual, like {"menu": 0.5}')
    p.set_defaults(do=record_all)

    q = commands.add_parser("convert", help="turn the recordings that are right into a list of sessions")
    q.add_argument("rows", type=Path)
    q.add_argument("runs", type=Path, help="what `record` wrote")
    q.add_argument("out", type=Path, help="folder for the list and its files")
    q.add_argument("name", help="name of the list, and the beginning of the names of its sessions")
    q.set_defaults(do=convert_all)

    for each in (k, f):
        each.add_argument("--links", type=Path, required=True, help="links.txt from the pictures of LibreOffice, which says what commands share one")
    for each in (f, p):
        each.add_argument("--kept-out", type=Path, help="commands that are only for tests, from `leave-out`")
        each.add_argument("--sha256", help="the SHA-256 that this list must have")
    for each in (f, t, p):
        each.add_argument("--seed", type=int, default=1)
    for each in (t, p):
        each.add_argument("--worlds", type=Path, nargs="+", required=True, help="folders with the home folders, each of which is in one of them")
    for each in (p, q):
        each.add_argument("--clips", type=Path, nargs="+", required=True, help="folders that voices.speak wrote for the requests")
        each.add_argument("--tokenizer", type=Path, required=True, help="tokenizer.json of the base model")
    for each in (s, f, t, p, q):
        each.add_argument("--at-once", type=int, default=1, help="how many desktops, processes or questions work at the same time")

    args = parser.parse_args()
    args.do(args)


if __name__ == "__main__":
    main()
