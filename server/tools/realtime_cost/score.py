"""What a model did on the tasks, how its runs failed, and whether two setups differ by more than chance."""

import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from hashlib import sha1
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np
from closed_loop.tasks import Obs, Task
from sd_server import eventlog
from sd_server.native.format import Click, Hover, action_from_json

LANGUAGES = {"en": "English", "zh": "Mandarin"}
LENGTHS = ((1, "1 action"), (3, "2 or 3 actions"), (99, "4 or more actions"))
LOCKED = "ceiling1-"
NEAR_PIXELS = 20
SAME_PLACE = 10
OFTEN = 3
LATE_SECONDS = 1.0
DRAWS = 10_000

NOTHING, WRONG_START = "does nothing", "the first action is wrong"
WRONG_LATER, AGAIN = "a right start, then another wrong action", "a right start, then the same action again although it had worked"
NO_EFFECT, TOO_EARLY, CUT_SHORT = "only right controls, but without effect", "only right actions, but it says too early that it has finished", "only right actions, but too few"
WRONG_TURNS = (NOTHING, WRONG_START, WRONG_LATER, AGAIN, NO_EFFECT, TOO_EARLY, CUT_SHORT)

Run = dict[str, Any]


def same(one: str, other: str) -> bool:
    """Whether two actions do the same thing. For clicks that means the same place, give or take SAME_PLACE thousandths of the screen."""
    a, b = (action_from_json(json.loads(text)) for text in (one, other))
    if type(a) is type(b) and isinstance(a, Click | Hover):
        return max(abs(x - y) for x, y in zip(a.point, b.point)) <= SAME_PLACE
    return a == b


def most_repeats(acts: Sequence[Run]) -> int:
    kinds = Counter()
    for act in acts:
        kinds[next((kind for kind in kinds if same(kind, act["action"])), act["action"])] += 1
    return max(kinds.values(), default=0)


def wrong_turn(acts: Sequence[Run], stop: str) -> str:
    """Where a run that failed left the right way for the first time."""
    if not acts:
        return NOTHING
    wrong = next((n for n, act in enumerate(acts) if not act["useful"]), None)
    if wrong == 0:
        return WRONG_START
    if wrong:
        return AGAIN if same(acts[wrong - 1]["action"], acts[wrong]["action"]) else WRONG_LATER
    return TOO_EARLY if stop == "finish" else NO_EFFECT if most_repeats(acts) >= OFTEN else CUT_SHORT


def led_to(folder: Path, log: eventlog.Episode, rows: Sequence[Run], since: float) -> Counter:
    """What followed each screen that was new to the model and reached it after this moment."""
    kinds, shown, found = {row["step"]: row.get("kind") for row in rows}, None, Counter()
    for step in log.all("model.step"):
        for screen in step.get("screens", ()):
            before, shown = shown, sha1((folder / f"screen-{screen}.png").read_bytes()).digest()
            if shown != before and step["end"] >= since:
                found[kinds.get(step["id"]) or "nothing"] += 1
    return found


def load(folder: Path, reference: Mapping[str, int], known: Mapping[str, Task]) -> list[Run]:
    """Every finished run of these tasks. The state in its log is judged with the checks of today, so that all runs are judged alike."""
    found = []
    for path in sorted(folder.glob("*/result.json")):
        run, answers = json.loads(path.read_text(encoding="utf-8")), path.with_name("answers.jsonl")
        name, crashed = run["task"], run["stop"] == "crash"
        if name not in reference:
            continue
        rows = [json.loads(line) for line in answers.read_text(encoding="utf-8").splitlines()] if answers.exists() else []
        read = [row for row in rows if "kind" in row]
        acts = [row for row in read if row["kind"] == "action"]
        first = next((row for row in read if "useful" in row), {})
        log = eventlog.Episode({}, []) if crashed else eventlog.load(path.with_name(f"{path.parent.name}.jsonl"))
        verdicts = [(state["t"], known[name].done(Obs(state["value"], {}))) for state in log.all("state")]
        done, since = not crashed and verdicts[-1][1], next((t for t, right in verdicts if right), None)
        words, asked = log.all("user.word"), log.all("action.requested")
        late = [row["late"] for row in rows if "late" in row]
        found.append({
            "task": name, "condition": run["condition"], "language": name[-2:], "length": next(label for most, label in LENGTHS if reference[name] <= most),
            "live": bool(late), "stop": run["stop"], "actions": len(acts), "answers": Counter(row["kind"] for row in read),
            "several": sum(row["written"] > 1 for row in read), "loose": sum(row["kind"] in ("action", "finish") and not row["exact"] for row in read),
            "first": first.get("useful", False), "off_by": first.get("off_by"),
            "wrong click": bool(first) and not first["useful"] and (first.get("action") or "").startswith('{"CLICK"'),
            "done": done, "finished": done and run["stop"] == "finish", "reached": since is not None, "spoilt": since is not None and not done, "after": Counter() if since is None else led_to(path.parent, log, rows, since),
            "went on": since is not None and any(action["t"] >= since for action in asked), "claimed": run["stop"] == "finish" and not done,
            "repeats": most_repeats(acts) >= OFTEN, "early": bool(words and asked) and asked[0]["t"] < words[-1]["end"],
            "turn": None if done or crashed else wrong_turn(acts, run["stop"]), "late": max(late, default=0) > LATE_SECONDS,
        })
    return found


def interval(runs: Sequence[Run], value: Callable[[Run], float], least: float = 0) -> dict[str, Any]:
    """The mean with its 95% interval. The two languages of a task are alike, so whole kinds of tasks are drawn again."""
    kinds = defaultdict(list)
    for run in runs:
        kinds[re.sub(r"[-_](en|zh)$", "", run["task"])].append(value(run))
    sums, sizes = np.array([(sum(values), len(values)) for values in kinds.values()], float).T
    drawn = np.random.default_rng(0).integers(len(kinds), size=(DRAWS, len(kinds)))
    low, high = np.quantile(sums[drawn].sum(1) / sizes[drawn].sum(1), (0.025, 0.975))
    if len({*(sums / sizes)}) == 1:
        # Drawing equal values again always gives the same. This many kinds can still differ without one having shown up.
        unseen = 1 - 0.025 ** (1 / len(kinds))
        low, high = max(low - unseen, least), min(high + unseen, 1)
    return {"mean": round(sums.sum() / sizes.sum(), 3), "from": round(low, 3), "to": round(high, 3), "tasks": len(runs)}


def gap(before: Sequence[Run], after: Sequence[Run], key: str) -> dict[str, Any]:
    """The mean change over the tasks that both setups ran."""
    second = {run["task"]: run[key] for run in after}
    return interval([run for run in before if run["task"] in second], lambda run: second[run["task"]] - float(run[key]), least=-1)


def percent(runs: Sequence[Run], key: str) -> str:
    found = interval(runs, lambda run: run[key])
    return f"{sum(run[key] for run in runs)} = {found['mean']:.0%} ({100 * found['from']:.0f}–{100 * found['to']:.0f})"


def done(runs: Sequence[Run]) -> str:
    return f"{sum(run['done'] for run in runs)} of {len(runs)}"


def counted(kinds: Mapping[str, int]) -> str:
    return ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items(), key=lambda item: -item[1])) or "–"


def column(runs: Sequence[Run], locked: Sequence[Run]) -> dict[str, str]:
    """The figures that every setup gets, by their names in the table."""
    def number(key: str) -> str:
        return str(sum(run[key] for run in runs))

    live, near = any(run["live"] for run in runs), [run["off_by"] for run in runs if run["wrong click"]]
    after = sum((run["after"] for run in runs), Counter())
    return {
        "Tasks": str(len(runs)),
        "**Done**": f"**{percent(runs, 'done')}**",
        "Done, and the model says so": percent(runs, "finished"),
        **{name: done([run for run in runs if run["language"] == key]) for key, name in LANGUAGES.items()},
        **{name: done([run for run in runs if run["length"] == name]) for _, name in LENGTHS},
        "First action right": percent(runs, "first"),
        f"Wrong first clicks within {NEAR_PIXELS} pixels": f"{sum(off is not None and off <= NEAR_PIXELS for off in near)} of {len(near)}",
        "Acts before the user has finished": number("early") if live else "–",
        f"Does the same thing {OFTEN} times or more": number("repeats"),
        "Says it has finished when it hasn't": number("claimed"),
        "**Had done the task at some moment**": f"**{percent(runs, 'reached')}**",
        "Acts again after that": number("went on"),
        "New screens after that which led to another action": f"{after['action']} of {after.total()}" + (f" = {after['action'] / after.total():.0%}" if after else ""),
        "Spoils it after that": number("spoilt"),
        **{f"Fails: {turn}": str(sum(run["turn"] == turn for run in runs)) for turn in WRONG_TURNS},
        "Crashes": str(sum(run["stop"] == "crash" for run in runs)),
        "Ended by": counted(Counter(run["stop"] for run in runs)),
        "Answers": counted(sum((run["answers"] for run in runs), Counter())),
        "Answers with several actions": number("several"),
        "Answers in another form than asked for": number("loose"),
        f"Runs with an answer more than {LATE_SECONDS:.0f} s late": number("late") if live else "–",
        "Locked tasks done": done(locked),
    }


def change(before: Sequence[Run], after: Sequence[Run], key: str) -> str:
    found = gap(before, after, key)
    return f"{100 * found['mean']:+.1f} points ({100 * found['from']:+.1f} to {100 * found['to']:+.1f})"


def against(before: Sequence[Run], after: Sequence[Run]) -> list[str]:
    """What changes from one setup to another, on the tasks that both ran."""
    tasks = {run["task"] for run in before} & {run["task"] for run in after}
    first, second = ({run["task"] for run in runs if run["done"]} & tasks for runs in (before, after))
    changes = [change(before, after, key) if tasks else "–" for key in ("done", "finished", "first")]
    return [str(len(tasks)), *changes, str(len(first & second)), str(len(first - second)), str(len(second - first))]


def table(head: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    return "\n".join(f"| {' | '.join(row)} |" for row in (head, ["---"] * len(head), *rows))


def report(setups: Mapping[str, Sequence[Run]]) -> str:
    """In Markdown: the figures with a column for each setup, and what changes between each two of them."""
    own, locked = ({name: [run for run in runs if run["task"].startswith(LOCKED) is kept] for name, runs in setups.items()} for kept in (False, True))
    own = {name: runs for name, runs in own.items() if runs}
    columns = [column(runs, locked[name]) for name, runs in own.items()]
    parts = [table(["", *own], [[row, *(figures[row] for figures in columns)] for row in next(iter(columns), ())])]
    if len(own) > 1:
        parts.append(table(["From", "To", "Tasks", "Done", "Done, and the model says so", "First action right", "Both did", "Only the first", "Only the second"],
                           [[one, other, *against(own[one], own[other])] for one, other in combinations(own, 2)]))
    return "\n\n".join(parts)
