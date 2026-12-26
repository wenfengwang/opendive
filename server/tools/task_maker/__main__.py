"""Makes training tasks for the web desktop. Open-weight models write the texts; programs choose and check."""

import argparse
from pathlib import Path

from . import asks, contents, keep, make, play, recheck, turns
from .model import Model
from .tasks import APPS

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
t.add_argument("--app", choices=APPS, help="every task changes something in this application")
t.set_defaults(run=lambda a: make.make(a.worlds, a.out, a.each, Model(a.writer), Model(a.reader), a.at_once, a.seed, a.app))

u = commands.add_parser("turns", help="add what the user says while a request is being carried out")
u.add_argument("tasks", type=Path)
u.add_argument("worlds", type=Path)
u.add_argument("out", type=Path)
u.add_argument("--played", type=Path, required=True, help="what `play` wrote about these tasks")
u.add_argument("--each", type=int, default=12, help="tasks per set of contents")
u.add_argument("--seed", type=int, default=1)
u.set_defaults(run=lambda a: turns.make(a.tasks, a.worlds, a.out, a.played, a.each, Model(a.writer), Model(a.reader), a.at_once, a.seed))

n = commands.add_parser("namesakes", help="copy sets of contents, so that two people in each copy share a name")
n.add_argument("worlds", type=Path)
n.add_argument("out", type=Path)
n.add_argument("--seed", type=int, default=1)
n.set_defaults(run=lambda a: asks.copies(a.worlds, a.out, a.seed))

q = commands.add_parser("asks", help="write requests that leave something open, with the question, the answer and the same request with nothing left open")
q.add_argument("worlds", type=Path)
q.add_argument("out", type=Path)
q.add_argument("--count", type=int, required=True)
q.add_argument("--seed", type=int, default=1)
q.add_argument("--priority", type=int, default=0, help="servers with several users answer lower numbers first")
q.add_argument("--readers", type=int, default=8, help="how many questions at most the model that checks gets at the same time")
q.set_defaults(run=lambda a: asks.make(a.worlds, a.out, a.count, Model(a.writer, a.priority), Model(a.reader, a.priority, a.readers), a.at_once, a.seed))

l = commands.add_parser("recheck", help="look once more at finished dialogues, and drop those with something wrong")
l.add_argument("tasks", type=Path, help="what `asks` wrote")
l.add_argument("worlds", type=Path)
l.add_argument("out", type=Path)
l.set_defaults(run=lambda a: recheck.recheck(a.tasks, a.worlds, a.out, Model(a.writer), Model(a.reader), a.at_once))

for p in (c, t, u, q, l):
    p.add_argument("--writer", required=True, help="unix socket of the server with the model that writes, or its port and the name of the model, such as 8000/name")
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

k = commands.add_parser("keep", help="put the tasks whose reference worked into one list")
k.add_argument("tasks", type=Path, nargs="+")
k.add_argument("out", type=Path)
k.add_argument("--played", type=Path, nargs="+", required=True)
k.add_argument("--exam", nargs="*", default=[], help="sets of contents that no training task may use")
k.set_defaults(run=lambda a: keep.keep(a.tasks, a.played, a.out, {*a.exam}))

args = parser.parse_args()
args.run(args)
