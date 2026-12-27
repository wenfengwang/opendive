"""Lets a trained model practice on live desktops. README.md has the commands."""

import argparse
import os
import subprocess
import sys
from pathlib import Path


def loop(args: argparse.Namespace) -> None:
    from desktop_sessions.tries import Way

    from .loop import practice

    args.way = Way(args.way, args.tries)
    practice(args)


def serve(args: argparse.Namespace) -> None:
    from .shared import folder, follow, newest

    for _ in follow(args.root):
        if all(map(os.path.exists, args.sockets)):
            checkpoint = folder(args.root, newest(args.root)) / "final"
            subprocess.run([sys.executable, "-m", "native_eval", "model", str(args.weights), *args.sockets, "--checkpoint", str(checkpoint), "--realtime"])


def learn(args: argparse.Namespace) -> None:
    from .learner import practice

    practice(args)


def pick(args: argparse.Namespace) -> None:
    from sd_server.native.session_file import read, write

    from .pick import pick

    without = {line.split()[0] for path in args.without for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}
    picked = pick(read(args.sessions), args.most, without, args.seed)
    write(args.sessions.with_name(f"{args.name}.jsonl"), picked)
    print(f"{len(picked)} tries of {len({session.info['task'] for session in picked})} tasks")


def way(text: str) -> str:
    from desktop_sessions.tries import Way

    sampling = Way(text, 1).sampling
    if not sampling or sampling.temperature != 1:
        raise argparse.ArgumentTypeError("the model has to draw at a temperature of 1, because its chances are those of the training only then")
    return text


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m practice", description=__doc__)
    commands = parser.add_subparsers(required=True)

    p = commands.add_parser("loop", help="do tasks and learn from them in turn. The same command goes on where it was stopped")
    p.add_argument("root", type=Path, help="folder that all three programs work in")
    p.add_argument("tasks", type=Path, help="a list of tasks, as for `python -m desktop_sessions try`")
    p.add_argument("--checkpoint", type=Path, required=True, help="what training exported. The practice begins with it")
    p.add_argument("--before", type=Path, required=True, help="what `try` wrote when this checkpoint did each of the tasks at least twice in the same way")
    p.add_argument("--worlds", type=Path, required=True, help="as for `try`")
    p.add_argument("--clips", type=Path, required=True, help="what `python -m voices.speak` wrote for the requests")
    p.add_argument("--sockets", nargs="+", required=True, help="the socket files of all services")
    p.add_argument("--source", required=True, help="the model as JSON with name, version and license")
    p.add_argument("--steps", type=int, required=True, help="how many times the model learns")
    p.add_argument("--each", type=int, default=16, help="tasks in a step")
    p.add_argument("--mixed", type=int, default=12, help="at most this many of them are tasks that the model does only sometimes. The others are drawn from all")
    p.add_argument("--tries", type=int, default=8, help="how many times the model tries each task in a step")
    p.add_argument("--way", type=way, default="t1d2", help="how the model decides, as for `try`")
    p.add_argument("--desks", type=int, default=3, help="how many desktops take turns with each session of the model")
    p.add_argument("--minutes", type=float, default=30, help="the longest time for a round of tries, and for the learning. Tries without a result get a second round")
    p.add_argument("--at-once", type=int, default=16, help="how many processes turn the tries into sessions")
    p.add_argument("--seed", type=int, default=1)
    p.set_defaults(do=loop)

    p = commands.add_parser("serve", help="start the real-time service for each step with the newest weights")
    p.add_argument("root", type=Path)
    p.add_argument("weights", type=Path, help="folder of the base model")
    p.add_argument("sockets", nargs="+", metavar="socket", help="those of the loop that this service takes")
    p.set_defaults(do=serve)

    p = commands.add_parser("learn", help="keep the model on the GPUs and learn once in each step")
    p.add_argument("root", type=Path)
    p.add_argument("weights", type=Path, help="folder of the base model")
    p.add_argument("--learning-rate", type=float, default=3e-5)
    p.add_argument("--positions", type=int, default=7000, help="how much goes through a GPU at once, as in training")
    p.set_defaults(do=learn)

    p = commands.add_parser("pick", help="write a list of the right tries that a training on recorded sessions can learn from")
    p.add_argument("sessions", type=Path, help="a list that `python -m desktop_sessions keep` wrote")
    p.add_argument("name", help="name of the new list, which goes into the same folder")
    p.add_argument("--most", type=int, default=2, help="at most this many tries of a task")
    p.add_argument("--without", nargs="*", type=Path, default=[], help="files that begin each line with the name of a task to leave out")
    p.add_argument("--seed", type=int, default=1)
    p.set_defaults(do=pick)

    args = parser.parse_args()
    args.do(args)


if __name__ == "__main__":
    main()
