"""Makes training tasks for the real programs on the Ubuntu desktop. Open-weight models write the texts; programs choose and check."""

import argparse
import json
from pathlib import Path

from task_maker.model import Model

from . import browsing, contents, docks, either, files, keep, make, terminal, turns, whole_texts

parser = argparse.ArgumentParser(prog="python -m ubuntu_tasks", description=__doc__)
commands = parser.add_subparsers(required=True)

c = commands.add_parser("contents", help="write what is in the files of every person")
c.add_argument("worlds", type=Path, help="the invented people that `python -m task_maker contents` has made")
c.add_argument("out", type=Path)
c.add_argument("--another", default="", help="a letter for the names of the same people with a second set of files")
c.set_defaults(run=lambda a: contents.write(a.worlds, a.out, Model(a.writer), a.at_once, a.another))

h = commands.add_parser("homes", help="make the files, and home folders with them")
h.add_argument("plans", type=Path, help="what `contents` has written")
h.add_argument("worlds", type=Path)
h.add_argument("out", type=Path)
h.add_argument("--at-once", type=int, default=8)
h.set_defaults(run=lambda a: files.write(a.plans, a.worlds, a.out, a.at_once))

i = commands.add_parser("whole-texts", help="store every text in a spreadsheet in one piece, so that a new look for a cell reaches all of its letters. `homes` does this for the files it makes")
i.add_argument("folders", type=Path, nargs="+", help="all spreadsheets below them are changed")
i.set_defaults(run=lambda a: whole_texts.write(a.folders))

w = commands.add_parser("web", help="make up what the web browser of everybody remembers: bookmarks, history and downloads")
w.add_argument("homes", type=Path)
w.set_defaults(run=lambda a: browsing.write(a.homes, Model(a.writer), a.at_once))

x = commands.add_parser("texts", help="make up plain text files for everybody, to work on in the terminal, and put them into the home folders")
x.add_argument("homes", type=Path)
x.set_defaults(run=lambda a: terminal.write(a.homes, Model(a.writer), a.at_once))


def commands_in(path: Path) -> dict[str, set[str]]:
    return {app: {c.removeprefix(".uno:") for c in some} for app, some in json.loads(path.read_text(encoding="utf-8"))["commands"].items()}


def names_in(path: Path) -> set[str]:
    return {line.split()[0] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


t = commands.add_parser("tasks", help="pick changes for every home folder and have the requests written")
t.add_argument("homes", type=Path)
t.add_argument("out", type=Path)
t.add_argument("--each", type=int, default=20, help="tasks for each person")
t.add_argument("--seed", type=int, default=1)
t.add_argument("--reader", required=True, help="unix socket of the server with the model that checks")
t.add_argument("--kept-out", type=Path, required=True, help='the commands of LibreOffice that are only for an exam: {"commands": {"scalc": [".uno:Name"]}}')
t.add_argument("--kept-homes", type=Path, required=True, help="the homes that nothing for training is made from: one name at the beginning of each line, and the name of a person stands for all of their contents")
t.add_argument("--use", choices=("training", "exam"), default="training", help="half of the tasks for an exam use these commands")
t.add_argument("--what", nargs="*", choices=[*make.KINDS], default=[], help="only tasks of these kinds, in turn")
t.set_defaults(run=lambda a: make.write(a.homes, a.out, a.each, a.seed, Model(a.writer), Model(a.reader), commands_in(a.kept_out), names_in(a.kept_homes), a.use, a.at_once, tuple(a.what)))

e = commands.add_parser("pairs", help="make pairs of tasks with the same request that only the screen tells apart")
e.add_argument("homes", type=Path)
e.add_argument("out", type=Path, help="a new folder for the list and the contents")
e.add_argument("--each", type=int, default=5, help="pairs for each person")
e.add_argument("--seed", type=int, default=1)
e.add_argument("--reader", required=True, help="unix socket of the server with the model that checks")
e.add_argument("--kept-out", type=Path, required=True, help="as for `tasks`")
e.add_argument("--kept-homes", type=Path, required=True, help="as for `tasks`")
e.add_argument("--use", choices=("training", "exam"), default="training")
e.set_defaults(run=lambda a: either.write(a.homes, a.out, a.each, a.seed, Model(a.writer), Model(a.reader), commands_in(a.kept_out), names_in(a.kept_homes), a.use, a.at_once))

u = commands.add_parser("turns", help="add what somebody says while a request is still being carried out")
u.add_argument("homes", type=Path)
u.add_argument("out", type=Path)
u.add_argument("--tasks", type=Path, nargs="+", required=True, help="lists that `tasks` has made")
u.add_argument("--each", type=int, default=10, help="lines for each person")
u.add_argument("--seed", type=int, default=1)
u.add_argument("--reader", required=True, help="unix socket of the server with the model that checks")
u.add_argument("--kept-out", type=Path, required=True, help="as for `tasks`")
u.add_argument("--kept-homes", type=Path, required=True, help="as for `tasks`")
u.set_defaults(run=lambda a: turns.write(a.homes, a.out, a.tasks, a.each, a.seed, Model(a.writer), Model(a.reader), commands_in(a.kept_out), names_in(a.kept_homes), a.at_once))

for p in (c, w, x, t, e, u):
    p.add_argument("--writer", required=True, help="unix socket of the server with the model that writes")
    p.add_argument("--at-once", type=int, default=8)

d = commands.add_parser("docks", help="give every task other programs in the dock, in another order. Only for recordings")
d.add_argument("tasks", type=Path)
d.add_argument("out", type=Path)
d.add_argument("--seed", type=int, default=1)
d.set_defaults(run=lambda a: docks.write(a.tasks, a.out, a.seed))

k = commands.add_parser("keep", help="put tasks into one list, each of them once")
k.add_argument("tasks", type=Path, nargs="+")
k.add_argument("out", type=Path)
k.add_argument("--without", type=Path, nargs="*", default=[], help="lists of tasks to leave out: one id at the beginning of each line")
k.set_defaults(run=lambda a: keep.keep(a.tasks, a.out, a.without))

args = parser.parse_args()
args.run(args)
