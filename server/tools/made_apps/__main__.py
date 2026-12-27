"""Lets an open-weight model write applications and makes tasks and sessions of them.

    python -m made_apps purposes purposes.txt --model http://127.0.0.1:8000 qwen
    python -m made_apps start ROOT purposes.txt 1-40
    python -m made_apps write ROOT ICONS --model http://127.0.0.1:8000 qwen --reader http://127.0.0.1:8001 gemma     where the models are
    python -m made_apps try ROOT ICONS --judge http://127.0.0.1:8000 qwen --tokenizer tokenizer.json     where the browsers are
    python -m made_apps requests ROOT plain/
    python -m made_apps sessions ROOT ICONS OUT --speech clips/ --name made
    python -m made_apps absent ROOT ABSENT     where the browsers are
    python -m made_apps sessions ROOT ICONS OUT --speech clips/ --name pairs --absent ABSENT
    python -m made_apps exam ROOT --icons ICONS --out EXAM
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .model import Model
from .steps import work

SEED = 116


def codec(tokenizer: Path):
    from sd_server.native.format import Codec
    from transformers import PreTrainedTokenizerFast

    return Codec(PreTrainedTokenizerFast(tokenizer_file=str(tokenizer)))


def purposes(args: argparse.Namespace) -> None:
    from .design import AXES
    from .make import purposes

    args.out.write_text("".join(f"{line}\n" for line in purposes(Model(*args.model, len(AXES["areas"])), args.seed, args.rounds)), encoding="utf-8")


def begin(args: argparse.Namespace) -> None:
    from .make import start

    first, _, end = args.numbers.partition("-")
    names = args.purposes.read_text(encoding="utf-8").splitlines()
    for number in range(int(first), int(end or first) + 1):
        start(number, names, SEED, args.root)


def second(args: argparse.Namespace) -> None:
    from .make import second

    print(second(args.root, args.more), "applications")


def write(args: argparse.Namespace) -> None:
    from .agree import Agreeing
    from .make import Writing
    from .say import Saying

    writer, reader = Model(*args.model, args.at_once, args.priority), Model(*args.reader, args.readers)
    does, says, compares = Writing(writer, args.icons, args.thinking), Saying(writer, reader, args.at_once), Agreeing(writer, reader, args.at_once)
    kinds = {name: (getattr(does, name), args.at_once) for name in ("write", "repair", "grow", "goals", "goals_repair")} | {"agree": (compares.agree, args.at_once), "say": (says.say, args.at_once), "say_rest": (says.say_rest, args.at_once)}
    work(args.root, {name: kind for name, kind in kinds.items() if name in (args.only or kinds)}, args.until_done)


def attempt(args: argparse.Namespace) -> None:
    from .trying import Trying

    does = Trying(Model(*args.judge, 6, priority=2), args.icons, codec(args.tokenizer), args.tasks, args.cpus)
    kinds = {"look": (does.look, args.at_once), "judge": (does.judge, 6), "prove": (does.prove, args.at_once), "play": (does.play, args.at_once)}
    work(args.root, {name: kind for name, kind in kinds.items() if name in (args.only or kinds)}, args.until_done)


def requests(args: argparse.Namespace) -> None:
    from .sessions import listed, requests

    print(requests(args.root, args.out, args.size, {row["id"] for path in args.without for row in listed(path)}), "requests")


def exam(args: argparse.Namespace) -> None:
    from .exam import write

    only = set(args.only.read_text(encoding="utf-8").split()) if args.only else None
    for name, number in sorted(write(args.roots, args.icons, args.out, args.count, args.seed, only, args.absent).items()):
        print(f"{number:4} {name}")


def absent(args: argparse.Namespace) -> None:
    from .trying import without

    with ThreadPoolExecutor(args.at_once) as pool:
        print(dict(sum(pool.map(lambda app: without(app, args.out / app.name, args.cpus), sorted(path.parent for path in args.root.glob("*/steps"))), Counter())))


def sessions(args: argparse.Namespace) -> None:
    from .sessions import build_all, jobs, pairs

    only = set(args.only.read_text(encoding="utf-8").split()) if args.only else None
    todo = pairs(args.root, args.absent, args.speech, args.pairs, args.seed, only) if args.absent else [*jobs(args.root, args.speech)]
    print(dict(build_all(todo, args.icons, args.out, args.name, args.seed, args.at_once, not args.on_time)))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m made_apps", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)

    p = commands.add_parser("purposes", help="ask the model what applications there could be")
    p.add_argument("out", type=Path)
    p.add_argument("--model", nargs=2, required=True, metavar=("WHERE", "NAME"))
    p.add_argument("--rounds", type=int, default=1, help="how often it is asked for more")
    p.add_argument("--seed", type=int, default=SEED)
    p.set_defaults(run=purposes)

    p = commands.add_parser("start", help="draw designs. Every tenth is for the exam")
    p.add_argument("root", type=Path)
    p.add_argument("purposes", type=Path, help="one purpose per line")
    p.add_argument("numbers", help="such as 1-300")
    p.set_defaults(run=begin)

    p = commands.add_parser("second", help="other goals for the applications that are ready, for what sessions seldom have")
    p.add_argument("root", type=Path)
    p.add_argument("more", type=Path, help="the folder for them")
    p.set_defaults(run=second)

    p = commands.add_parser("write", help="everything that the model writes")
    p.add_argument("root", type=Path)
    p.add_argument("icons", type=Path)
    p.add_argument("--model", nargs=2, required=True, metavar=("WHERE", "NAME"))
    p.add_argument("--only", nargs="*", help="only these steps, such as write or say")
    p.add_argument("--reader", nargs=2, required=True, metavar=("WHERE", "NAME"), help="another model, which checks the requests")
    p.add_argument("--readers", type=int, default=16, help="how many questions the reader gets at once")
    p.add_argument("--thinking", type=int, default=0, help="how many tokens the model may think about an application before it writes")
    p.add_argument("--at-once", type=int, default=40, help="how many questions the server gets at once, and how many applications are in the same step")
    p.add_argument("--priority", type=int, default=0, help="for a server that others use too. Smaller goes first")
    p.add_argument("--until-done", action="store_true")
    p.set_defaults(run=write)

    p = commands.add_parser("try", help="everything that needs a browser")
    p.add_argument("root", type=Path)
    p.add_argument("icons", type=Path)
    p.add_argument("--judge", nargs=2, required=True, metavar=("WHERE", "NAME"), help="a model that sees pictures")
    p.add_argument("--tokenizer", type=Path, required=True)
    p.add_argument("--only", nargs="*", help="only these steps, such as look or play")
    p.add_argument("--tasks", type=int, default=40, help="how many tasks an application gets")
    p.add_argument("--at-once", type=int, default=32)
    p.add_argument("--cpus", default="")
    p.add_argument("--until-done", action="store_true")
    p.set_defaults(run=attempt)

    p = commands.add_parser("requests", help="lists of the requests for training, to be marked by voices.casual and spoken by voices.speak")
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--size", type=int, default=250)
    p.add_argument("--without", type=Path, nargs="*", default=[], help="lists with requests that are left out")
    p.set_defaults(run=requests)

    p = commands.add_parser("exam", help="draws tasks from the applications for the exam, for python -m realtime_cost run --apps")
    p.add_argument("roots", type=Path, nargs="+")
    p.add_argument("--icons", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True, help="a new folder")
    p.add_argument("--count", type=int, default=150)
    p.add_argument("--only", type=Path, help="a file with the names of the tasks that may be drawn")
    p.add_argument("--absent", type=Path, nargs="*", default=[], help="folders from the command absent. Then the list has only pairs, as many as --count says: a task that can be done, and the same request where the thing is missing")
    p.add_argument("--seed", type=int, default=SEED)
    p.set_defaults(run=exam)

    p = commands.add_parser("absent", help="takes the things out of the applications that tasks are about, and looks for them")
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path, help="a new folder")
    p.add_argument("--at-once", type=int, default=6)
    p.add_argument("--cpus", default="")
    p.set_defaults(run=absent)

    p = commands.add_parser("sessions", help="puts the spoken requests in front of the tasks")
    p.add_argument("root", type=Path)
    p.add_argument("icons", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--speech", type=Path, nargs="+", required=True, help="folders from voices.speak")
    p.add_argument("--name", required=True, help="name of the list, which is also the first part of the ids")
    p.add_argument("--on-time", action="store_true", help="no action comes late, for lists that another program makes late in places")
    p.add_argument("--absent", type=Path, help="the folder from the command absent. Then the list has only pairs: a task that can be done, and the same request where the thing is missing")
    p.add_argument("--pairs", type=int, default=100, help="how many pairs")
    p.add_argument("--only", type=Path, help="a file with the names of the tasks that may be in pairs")
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--at-once", type=int, default=16)
    p.set_defaults(run=sessions)

    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
