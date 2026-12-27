"""Makes training tasks for the web desktop. Open-weight models write the texts; programs choose and check."""

import argparse
import json
from pathlib import Path

from . import absent, asks, contents, details, doubles, further, keep, make, pairs, play, recheck, turns
from .model import Model
from .tasks import APPS

parser = argparse.ArgumentParser(prog="python -m task_maker", description=__doc__)
commands = parser.add_subparsers(required=True)

c = commands.add_parser("contents", help="write sets of contents")
c.add_argument("count", type=int)
c.add_argument("out", type=Path)
c.add_argument("--lang", choices=("en", "zh"), required=True)
c.set_defaults(run=lambda a: contents.write(Model(a.writer), Model(a.reader), a.lang, a.count, a.out, a.at_once))

d = commands.add_parser("doubles", help="derive sets of contents with things that are easily taken for each other")
d.add_argument("worlds", type=Path)
d.add_argument("out", type=Path)
d.set_defaults(run=lambda a: doubles.write(Model(a.writer), Model(a.reader), a.worlds, a.out, a.at_once))

t = commands.add_parser("tasks", help="pick changes for every set of contents and write the requests")
t.add_argument("worlds", type=Path)
t.add_argument("out", type=Path)
t.add_argument("--each", type=int, default=20, help="tasks per set of contents")
t.add_argument("--seed", type=int, default=1)
t.add_argument("--app", choices=APPS, help="every task changes something in this application")
t.set_defaults(run=lambda a: make.make(a.worlds, a.out, a.each, Model(a.writer), Model(a.reader), a.at_once, a.seed, a.app))

j = commands.add_parser("pairs", help="tasks that join changes of every two sorts")
j.add_argument("worlds", type=Path)
j.add_argument("out", type=Path)
j.add_argument("--count", type=int, default=5000, help="tasks")
j.add_argument("--rounds", type=int, default=3, help="how often to make up for requests that were not understood")
j.add_argument("--only", nargs="*", default=[], help="sets of contents to use")
j.add_argument("--apart", type=Path, help="JSON list of the pairs of sorts that no training task may join")
j.add_argument("--exam", action="store_true", help="one task in each language for each of the pairs kept apart")
j.add_argument("--used", type=Path, nargs="*", default=[], help="lists of tasks that are not made again")
j.add_argument("--seed", type=int, default=1)
j.set_defaults(run=lambda a: pairs.make(a.worlds, a.out, a.count, a.rounds, a.only, pairs.read_pairs(a.apart), a.exam, a.used, Model(a.writer), Model(a.reader), a.at_once, a.seed))

u = commands.add_parser("turns", help="add what the user says while a request is being carried out")
u.add_argument("tasks", type=Path)
u.add_argument("worlds", type=Path)
u.add_argument("out", type=Path)
u.add_argument("--played", type=Path, required=True, help="what `play` wrote about these tasks")
u.add_argument("--each", type=int, default=12, help="tasks per set of contents")
u.add_argument("--seed", type=int, default=1)
u.add_argument("--openings", type=Path, help="with which words people begin who want something to end, as `python -m ubuntu_tasks turns` writes them")
u.set_defaults(run=lambda a: turns.make(a.tasks, a.worlds, a.out, a.played, a.each, Model(a.writer), Model(a.reader), a.at_once, a.seed, json.loads(a.openings.read_text(encoding="utf-8")) if a.openings else None))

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
q.add_argument("--shares", nargs="*", default=[], metavar="WHAT=NUMBER", help=f"what is left open, and how often: {', '.join((*asks.WHICH, *asks.DETAILS))}")
q.add_argument("--more", type=float, default=asks.WITH_MORE, help="the share of the requests that also ask for something in which nothing is open")
q.add_argument("--broken", type=float, default=asks.BROKEN_OFF, help="the share of the requests without a detail that break off right before it")
q.set_defaults(run=lambda a: asks.make(a.worlds, a.out, a.count, Model(a.writer, a.priority), Model(a.reader, a.priority, a.readers), a.at_once, a.seed, {k: float(v) for k, v in (x.split("=") for x in a.shares)}, a.more, a.broken))

g = commands.add_parser("absent", help="write requests for things that aren't there, with what the computer says then, and the same request with the thing in another place")
g.add_argument("worlds", type=Path, help="copies that lack something are put into this folder, too")
g.add_argument("out", type=Path)
g.add_argument("--near", type=int, default=0, help="how many to try in which something much like the missing thing is there")
g.add_argument("--nothing", type=int, default=0, help="how many to try in which nothing like it is there")
g.add_argument("--seed", type=int, default=1)
g.set_defaults(run=lambda a: absent.make(a.worlds, a.out, a.near, a.nothing, Model(a.writer, a.priority), Model(a.reader, a.priority, a.readers), a.at_once, a.seed))

b = commands.add_parser("details", help="write requests that are right but for one detail, such as the month of a bill, with what the computer says then, and the same request where nothing is wrong")
b.add_argument("worlds", type=Path, help="copies with a second thing of the same kind are put into this folder, too")
b.add_argument("out", type=Path)
b.add_argument("--count", type=int, required=True)
b.add_argument("--seed", type=int, default=1)
b.add_argument("--shares", nargs="*", default=[], metavar="WHAT=NUMBER", help=f"what the detail is, and how often: {', '.join(details.SHARES)}")
b.set_defaults(run=lambda a: details.make(a.worlds, a.out, a.count, Model(a.writer, a.priority), Model(a.reader, a.priority, a.readers), a.at_once, a.seed, {k: float(v) for k, v in (x.split("=") for x in a.shares)}))

f = commands.add_parser("further", help="take finished requests, and put what they are about where it is found only at the second, third or fourth place")
f.add_argument("worlds", type=Path, help="copies in which the things are somewhere else are put into this folder, too")
f.add_argument("out", type=Path)
f.add_argument("--tasks", type=Path, nargs="+", required=True, help="finished tasks. Only those with one change are used")
f.add_argument("--count", type=int, required=True)
f.add_argument("--nowhere", type=int, default=0, help="for how many of those with four places there is a second task, in which the thing is nowhere")
f.add_argument("--seed", type=int, default=1)
f.add_argument("--shares", nargs="*", default=[], metavar="WHAT=NUMBER", help=f"what the thing is, and how often: {', '.join(further.SHARES)}")
f.set_defaults(run=lambda a: further.make(a.worlds, a.tasks, a.out, a.count, a.nowhere, Model(a.writer, a.priority), Model(a.reader, a.priority, a.readers), a.at_once, a.seed, {k: float(v) for k, v in (x.split("=") for x in a.shares)}))

l = commands.add_parser("recheck", help="look once more at finished dialogues, and drop those with something wrong")
l.add_argument("tasks", type=Path, help="what `asks`, `absent` or `details` wrote")
l.add_argument("worlds", type=Path)
l.add_argument("out", type=Path)
l.set_defaults(run=lambda a: recheck.recheck(a.tasks, a.worlds, a.out, Model(a.writer, a.priority), Model(a.reader, a.priority, a.readers), a.at_once))

for p in (q, g, b, f, l):
    p.add_argument("--priority", type=int, default=0, help="servers with several users answer lower numbers first")
    p.add_argument("--readers", type=int, default=8, help="how many questions at most the model that checks gets at the same time")

for p in (c, d, t, j, u, q, g, b, f, l):
    p.add_argument("--writer", required=True, help="unix socket of the server with the model that writes, or its port and the name of the model, such as 8000/name")
    p.add_argument("--reader", required=True, help="unix socket of the server with the model that checks")
    p.add_argument("--at-once", type=int, default=8)
t.set_defaults(at_once=64)
j.set_defaults(at_once=64)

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
k.add_argument("--every-length", action="store_true", help="keep all of them instead of a fixed share of every length")
k.set_defaults(run=lambda a: keep.keep(a.tasks, a.played, a.out, {*a.exam}, a.every_length))

args = parser.parse_args()
args.run(args)
