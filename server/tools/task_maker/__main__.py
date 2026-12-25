"""Makes training tasks for the web desktop. Open-weight models write the texts; programs choose and check."""

import argparse
from pathlib import Path

from . import contents, make, play
from .model import Model

parser = argparse.ArgumentParser(prog="python -m task_maker", description=__doc__)
commands = parser.add_subparsers(required=True)

c = commands.add_parser("contents", help="write sets of contents")
c.add_argument("count", type=int)
c.add_argument("out", type=Path)
c.add_argument("--lang", choices=("en", "zh"), required=True)
c.set_defaults(run=lambda a: contents.write(Model(a.writer), Model(a.reader), a.lang, a.count, a.out, a.at_once))

t = commands.add_parser("tasks", help="pick changes for every set of contents and write the requests")
t.add_argument("worlds", type=Path)
t.add_argument("out", type=Path)
t.add_argument("--each", type=int, default=20, help="tasks per set of contents")
t.add_argument("--seed", type=int, default=1)
t.set_defaults(run=lambda a: make.make(a.worlds, a.out, a.each, Model(a.writer), Model(a.reader), a.at_once, a.seed))

for p in (c, t):
    p.add_argument("--writer", required=True, help="unix socket of the server with the model that writes")
    p.add_argument("--reader", required=True, help="unix socket of the server with the model that checks")
    p.add_argument("--at-once", type=int, default=8)
t.set_defaults(at_once=64)

r = commands.add_parser("play", help="carry out the reference of every task on isolated desktops")
r.add_argument("tasks", type=Path)
r.add_argument("worlds", type=Path)
r.add_argument("out", type=Path)
r.add_argument("--at-once", type=int, default=8)
r.add_argument("--pictures", type=Path)
r.set_defaults(run=lambda a: play.run(a.tasks, a.worlds, a.out, a.at_once, a.pictures))

args = parser.parse_args()
args.run(args)
