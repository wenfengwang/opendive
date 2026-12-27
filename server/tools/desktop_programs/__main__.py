import argparse
import json
import os
import shutil
import time
import traceback
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from multiprocessing import Value
from pathlib import Path

from closed_loop.apps import Ubuntu
from desktop_sessions.convert import read_clip
from desktops.desktop import Desktop
from desktops.voice import Clip
from made_apps.model import Model
from sd_server.native.format import Codec
from sd_server.native.session_file import write

from . import gates, meant
from .checks import check
from .eyes import Eyes, Row
from .record import record
from .sessions import besides, convert, right
from .stage import Stage

# How many sessions a desktop records before a new one is started, and how many seconds lie between two starts.
EACH, APART = 15, 2.2


def listed(path: Path) -> list[Row]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def codec(tokenizer: Path) -> Codec:
    from transformers import PreTrainedTokenizerFast

    return Codec(PreTrainedTokenizerFast(tokenizer_file=str(tokenizer)))


def places(folders: Sequence[Path]) -> dict[str, Path]:
    return {row["id"]: folder for folder in folders for row in listed(folder / "clips.jsonl")}


def share(value) -> None:
    global turn
    turn = value


def record_some(rows: Sequence[Row], args: argparse.Namespace) -> list[str]:
    os.environ["OMP_NUM_THREADS"] = "1"
    where, words, out = places(args.clips), codec(args.tokenizer), []
    with turn.get_lock():
        turn.value = begin = max(time.time(), turn.value + APART)
    time.sleep(max(0.0, begin - time.time()))
    try:
        with Desktop(Ubuntu(image=args.image, folders=((str(args.starts.resolve()), "/starts"),))) as desktop, Eyes(desktop) as eyes:
            stage = Stage(desktop, eyes, args.starts)
            for row in rows:
                said = [Clip(sound.astype("float32") / 32768, tuple(clip["words"])) for part in (row, *row.get("then", ())) for name in [part.get("clip", part["id"])] for clip, sound in [read_clip(where[name], name)]]
                shutil.rmtree(args.runs / row["id"], ignore_errors=True)
                done = record(row, stage, args.runs / row["id"], said, words, args.seed)
                out.append(f"{row['id']}: " + ("done" if done["done"] and not done["unasked"] else json.dumps({name: done[name] for name in ("ended", "problem", "missing", "unasked")}, ensure_ascii=False)))
    except Exception:
        out.append(traceback.format_exc())
    return out


def record_all(args: argparse.Namespace) -> None:
    rows = [row for row in listed(args.tasks) if not (args.runs / row["id"] / "result.json").exists()]
    if unasked := [row["id"] for row in rows if meant.elsewhere(row) and not row.get("meant")]:
        raise SystemExit("\n".join(["Another window is in front in these tasks. Find out first whether the request tells which program is meant (python -m desktop_programs meant):", *unasked]))
    args.runs.mkdir(parents=True, exist_ok=True)
    parts = [rows[at : at + EACH] for at in range(0, len(rows), EACH)]
    with ProcessPoolExecutor(args.at_once, initializer=share, initargs=(Value("d", 0.0),)) as pool:
        for lines in pool.map(partial(record_some, args=args), parts):
            print(*lines, sep="\n", flush=True)


def turn_into_session(row: Row, args: argparse.Namespace):
    return convert(row, args.runs / row["id"], places(args.clips), args.out, codec(args.tokenizer), args.name)


def convert_all(args: argparse.Namespace) -> None:
    os.environ["OMP_NUM_THREADS"] = "1"
    rows = [row for row in listed(args.tasks) if (args.runs / row["id"] / "result.json").exists()]
    results = {row["id"]: json.loads((args.runs / row["id"] / "result.json").read_text(encoding="utf-8")) for row in rows}
    usual = besides(rows, results)
    good = [row for row in rows if right(row, results[row["id"]], usual)]
    for folder in ("audio", "screens"):
        (args.out / folder).mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(args.at_once) as pool:
        write(args.out / f"{args.name}.jsonl", pool.map(partial(turn_into_session, args=args), good))
    print(f"{len(good)} of {len(rows)} recordings are right. Left out:", *(row["id"] for row in rows if row not in good), sep="\n")


def check_all(args: argparse.Namespace) -> None:
    found = {name: some for name, some in check(args.sessions, args.runs, args.at_once).items() if some}
    for name, some in found.items():
        print(name, *(f"{kind}: {what}" for kind, what in some), sep="\n    ")
    raise SystemExit(bool(found))


def meant_all(args: argparse.Namespace) -> None:
    rows = listed(args.tasks)
    said = meant.heard([row for row in rows if meant.elsewhere(row)], Model(args.model, args.name, args.at_once), args.at_once)
    vague = {row["id"]: row["request"] for row in rows if row["id"] in said and not meant.clear(row, said[row["id"]])}
    good = [row | {"meant": True} if row["id"] in said else row for row in rows if row["id"] not in vague]
    args.out.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in good), encoding="utf-8")
    print(f"In {len(said)} of {len(rows)} tasks the program is not in front. {len(vague)} of these don't tell which one is meant:", *("\t".join([name, request, ", ".join(said[name])]) for name, request in vague.items()), sep="\n")


def gates_all(args: argparse.Namespace) -> None:
    os.environ["OMP_NUM_THREADS"] = "1"
    rows, functions = listed(args.tasks), defaultdict(list)
    for each in listed(args.functions):
        functions[each["program"]].append(each)
    if not args.only_count:
        gates.replay(rows, functions, args.starts, args.out, args.at_once)
    replays, idle, looks = gates.load(rows, args.out)
    rows = gates.about([row for row in rows if row["id"] in replays], replays)
    known = gates.usual(rows, replays, idle, looks, functions)
    rows = [row | {"besides": gates.besides(row, replays[row["id"]], known[row["program"]])} for row in rows]
    found = {row["id"]: gates.verdict(row, replays[row["id"]], idle[row["start"]], functions, known[row["program"]]) for row in rows}
    (args.out / "usual.json").write_text(json.dumps(known, ensure_ascii=False, indent=1), encoding="utf-8")
    (args.out / "gates.tsv").write_text("".join(f"{name}\t{gate}\t{why}\n" for name, (gate, why) in found.items()), encoding="utf-8")
    (args.out / "passed.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows if not found[row["id"]][0]), encoding="utf-8")
    print(gates.table(found))


parser = argparse.ArgumentParser(prog="python -m desktop_programs")
commands = parser.add_subparsers(required=True)
p = commands.add_parser("record", help="record tasks. The same command goes on after a stop")
p.add_argument("tasks", type=Path)
p.add_argument("runs", type=Path, help="gets a folder for each task")
p.add_argument("--image", required=True, choices=("ubuntu", "ubuntu-four", "ubuntu-hundred"), help="the desktop that has the programs")
p.add_argument("--starts", type=Path, required=True, help="folder with the files and settings that the programs start with")
p.add_argument("--seed", type=int, default=1, help="what is left to chance depends on it")
p.set_defaults(do=record_all)
q = commands.add_parser("sessions", help="turn the recordings that are right into sessions")
q.add_argument("tasks", type=Path)
q.add_argument("runs", type=Path)
q.add_argument("out", type=Path, help="folder for the list and its files")
q.add_argument("name", help="name of the list")
q.set_defaults(do=convert_all)
r = commands.add_parser("check", help="look for things in a list of sessions that nobody should learn")
r.add_argument("sessions", type=Path)
r.add_argument("runs", type=Path, nargs="+", help="where the recordings of its sessions are")
r.set_defaults(do=check_all)
m = commands.add_parser("meant", help="leave out the tasks that begin with another window in front if the request does not tell which program is meant")
m.add_argument("tasks", type=Path)
m.add_argument("out", type=Path, help="gets the tasks that `record` may take")
m.add_argument("--model", required=True, help="address or socket file of an OpenAI-compatible server with an open-weight model")
m.add_argument("--name", required=True, help="what the server calls the model")
m.set_defaults(do=meant_all)
g = commands.add_parser("gates", help="find out which tasks a program can judge. The same command goes on after a stop")
g.add_argument("tasks", type=Path, help="tasks that name the `image` of their program, too")
g.add_argument("out", type=Path, help="gets passed.jsonl, gates.tsv with the reason for every other task, and usual.json with what each program writes down by itself")
g.add_argument("--starts", type=Path, required=True, help="folder with the files and settings that the programs start with")
g.add_argument("--functions", type=Path, required=True, help="what else can be done in the programs: a line with `program`, `start`, `steps` and `changed` for each")
g.add_argument("--only-count", action="store_true", help="go no way again and count what there is")
g.set_defaults(do=gates_all)
for each in (p, q):
    each.add_argument("--clips", type=Path, nargs="+", required=True, help="folders that `python -m voices.speak` wrote, with a clip for the id of each request")
    each.add_argument("--tokenizer", type=Path, required=True, help="tokenizer.json of the base model")
for each in (p, q, r, m, g):
    each.add_argument("--at-once", type=int, default=1, help="how many desktops, processes or questions there are at the same time")

if __name__ == "__main__":
    args = parser.parse_args()
    args.do(args)
