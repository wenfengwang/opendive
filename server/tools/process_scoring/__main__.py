"""Prints what happened in an episode and what the rules say about it.

Run from server/ with PYTHONPATH=tools:src.

    python -m process_scoring cases [en] [zh/stop] [en/title/lucky-guess] ...
    python -m process_scoring labels [ceiling1] [s3x_int_stop] ...
    python -m process_scoring score LOG [LABELS] [--done yes|no] [--asks '["title", null]']

`cases` prints the hand-made runs whose names start with one of these, or all of them, and `labels` does the same with the tasks in labels.json.
LABELS is a JSON file with the labels described in README.md. Without it, the task of the log has to be in labels.json.
"""

import argparse
import json
from itertools import groupby
from pathlib import Path

from sd_server.eventlog import load

from . import cases
from .score import CUES, ITEMS, flat, score

LABELS = Path(__file__).with_name("labels.json")
PAUSE = 0.15
STAGES = ("sent", "started", "cancel.requested", "put_back", "finished")


def labelled(task):
    """The labels, with the words that lead up to each mark."""
    def upto(ref):
        return " ".join(task["lines"][ref[0]][max(ref[1] - 3, 0):ref[1] + 1])

    for kind, keys in CUES.items():
        for x in task.get(kind, ()):
            yield f"{kind:8} " + ", ".join(f"{k} “{upto(v)}”" if k in keys else f"{k} {v!r}" for k, v in x.items() if v is not None or k == "to")
    if task.get("free"):
        yield f"free     {', '.join(task['free'])}"
    for kind, names in task.get("harm", {}).items():
        yield f"harm     {kind}: {', '.join(names)}"


def phrases(episode):
    """What the user said, cut where they paused."""
    said = []
    for w in episode.all("user.word"):
        if said and w["line"] == said[-1][-1]["line"] and w["t"] - said[-1][-1]["end"] < PAUSE:
            said[-1].append(w)
        else:
            said.append([w])
    return [(words[0]["t"], "user", f"{' '.join(w['text'] for w in words)} (until {words[-1]['end']:.2f})") for words in said]


def happened(episode):
    """The log as lines, in the order things happened."""
    rows, now = phrases(episode), None
    sound = {e["id"]: e["audio"][1] for e in episode.all("model.step") if "audio" in e}
    for name, a in episode.actions().items():
        if asked := a.get("requested"):
            command = " ".join(str(v) for v in asked["command"].values() if v != "example")
            stages = [f"{s} {a[s]['t']:.2f}" for s in STAGES if s in a] + [e["status"] for e in [a.get("finished")] if e]
            rows.append((asked["t"], name, f"{command} (heard up to {sound.get(asked.get('step'), '?')} s; {', '.join(stages) or 'never sent'})"))
    for e in episode.all("state"):
        value = flat(e["value"])
        if now is not None:
            rows += [(e["t"], "state", f"{k}: {now.get(k)!r} → {value.get(k)!r}") for k in sorted(now.keys() | value.keys()) if now.get(k) != value.get(k)]
        now = value
    rows += [(e["t"], "model", f"says “{e['text']}”") for e in episode.all("model.speech")]
    rows += [(e["t"], "model", f"claims {e['status']}") for e in episode.all("model.status")]
    rows += [(e["t"], "end", e["reason"]) for e in episode.all("end")]
    return [f"{t:7.2f}  {who:6} {what}" for t, who, what in sorted(rows, key=lambda r: r[0])]


def judged(items):
    for name in ITEMS:
        harm = items[name].get("harm")
        yield f"{name:12} {items[name]['result']}" + (f", harm: {', '.join(harm)}" if harm else "")
        yield from (f"    {'' if f['sure'] else 'perhaps: '}{f['why']}" for f in items[name]["findings"])
        yield from (f"    over {t['seconds']:.2f} s after “{t['after']}”" for t in items[name].get("times", ()))
    yield "first_action " + (", ".join(f"“{t['after']}” {'never' if t['seconds'] is None else format(t['seconds'], '.2f') + ' s'}" for t in items["first_action"]) or "n/a")


def show(episode, task, done, asks):
    print(*happened(episode), "", *judged(score(episode, task, done, asks)["items"]), "", sep="\n")


def main(argv=None):
    p = argparse.ArgumentParser(prog="process_scoring", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cases")
    c.add_argument("names", nargs="*", default=[""])
    t = sub.add_parser("labels")
    t.add_argument("names", nargs="*", default=[""])
    s = sub.add_parser("score")
    s.add_argument("log")
    s.add_argument("labels", nargs="?")
    s.add_argument("--done", choices=("yes", "no"), help="what the task's checker says about the end state")
    s.add_argument("--asks", type=json.loads, help="for each thing the model said, what it asks about, or null")
    args = p.parse_args(argv)
    tasks = json.loads(LABELS.read_text(encoding="utf-8"))["tasks"]
    if args.cmd == "score":
        episode = load(args.log)
        labels = json.loads(Path(args.labels).read_text(encoding="utf-8")) if args.labels else tasks.get(episode.header["task"])
        if labels is None:
            p.error(f"there are no labels for {episode.header['task']}")
        show(episode, labels, {"yes": True, "no": False}.get(args.done), args.asks)
        return
    chosen = [run for run in (tasks.items() if args.cmd == "labels" else cases.runs()) if run[0].startswith(tuple(args.names))]
    if not chosen:
        p.error("nothing has a name that starts like that")
    if args.cmd == "labels":
        for name, task in chosen:
            print(f"## {name}", *(f"line {n}   {' '.join(words)}" for n, words in task["lines"].items()), *labelled(task), "", sep="\n")
        return
    for title, runs in groupby(chosen, key=lambda r: r[0].rpartition("/")[0]):
        runs = list(runs)
        scene = runs[0][1]
        print(f"## {title}\n{scene['about']}", *labelled(cases.labels(scene)), "", sep="\n")
        for name, _, run in runs:
            print(f"# {name}\n{run['about']}\n")
            show(cases.episode(name, scene, run), cases.labels(scene), run["done"], cases.asks(run))


if __name__ == "__main__":
    main()
