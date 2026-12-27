"""What comes before and after the learning in each step of a practice: which tasks the model does, how much each unit of its tries counts, and when to stop."""

import random
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from statistics import mean
from typing import Any

from sd_server.native.session_file import Session

LATEST = 8
LEAST_MIXED = 0.3
WORST_CHANGE, OVER_STEPS = -5.0, 5
LEAST_SAID = 0.9
MOST_APART = 2.0

Results = Mapping[str, Sequence[bool]]
Row = dict[str, Any]


def right(done: bool, end: str) -> bool:
    """Whether a try was right: the task is done, nothing else has changed, and the model has said that it is finished."""
    return done and end == "finish"


def mixed(results: Sequence[bool]) -> bool:
    return 0 < sum(results) < len(results)


def choose(before: Results, past: Sequence[Row], count: int, most: int, dice: random.Random) -> list[str]:
    """The tasks of the next step. At most this many are tasks that the model lately did sometimes and sometimes not. The others can be any that are left. Those with the fewest turns come first, in both."""
    results, turns = {task: [*found] for task, found in before.items()}, Counter()
    for line in past:
        for task, found in line["tasks"].items():
            results[task] += found
            turns[task] += 1
    fewest = lambda tasks: sorted(tasks, key=lambda task: (turns[task], dice.random()))
    chosen = fewest(task for task, found in results.items() if mixed(found[-LATEST:]))[:min(most, count)]
    return chosen + fewest(task for task in results if task not in chosen)[:count - len(chosen)]


def by_task(sessions: Sequence[Session]) -> dict[str, list[bool]]:
    found = defaultdict(list)
    for session in sessions:
        found[session.info["task"]].append(right(session.info["done"], session.info["end"]))
    return dict(found)


def weigh(sessions: Sequence[Session]) -> list[Session]:
    """What was drawn in a try counts by as much as the try was better than all tries of the task on average, and against it if it was worse.

    Where the try ends because the model says that it is finished, that also counts by how much the try was better than all others that ended like this.
    Without that, nothing would be against it in a task that it always gets wrong. If the model says so before the user has said everything, it ends nothing.
    A try that only ended with its last action teaches nothing. It is the longest of all and says the same again and again.
    """
    tasks = by_task(sessions)
    ended = [right(session.info["done"], session.info["end"]) for session in sessions if session.info["end"] == "finish"]

    def weighed(session: Session) -> Session:
        good = right(session.info["done"], session.info["end"])
        usual = 0.0 if session.info["end"] == "action limit" else good - mean(tasks[session.info["task"]])
        last = usual + good - mean(ended) if session.info["end"] == "finish" else usual
        *units, end = session.units
        return replace(session, units=(*(replace(unit, learn=usual) for unit in units), replace(end, learn=last)))

    return [*map(weighed, sessions)]


def numbers(sessions: Sequence[Session], before: Results) -> Row:
    """What a step was like. `change` is by how many points its tasks went better than before the practice, on average."""
    tasks, about = by_task(sessions), [session.info for session in sessions]
    said, done = [info for info in about if info["end"] == "finish"], [info for info in about if info["done"]]
    return {
        "tries": len(sessions), "right": sum(map(sum, tasks.values())), "tasks": tasks, "mixed": sum(map(mixed, tasks.values())),
        "change": round(100 * mean(mean(found) - mean(before[task]) for task, found in tasks.items()), 1),
        "says so when done": round(mean(info["end"] == "finish" for info in done), 3) if done else None,
        "done when it says so": round(mean(info["done"] for info in said), 3) if said else None,
        "lost": sum(bool(info.get("lost")) for info in about), "ends": Counter(info["end"] for info in about), "actions": round(mean(info["actions"] for info in about), 1),
        "seconds": round(mean(len(session.units) * session.unit_seconds for session in sessions), 1),
    }


def stops(line: Row, past: Sequence[Row]) -> list[str]:
    """Why the practice should end with this step."""
    why, changes = [], [one["change"] for one in (*past, line)][-OVER_STEPS:]
    if line["mixed"] < LEAST_MIXED * len(line["tasks"]):
        why.append(f"the model did only {line['mixed']} of {len(line['tasks'])} tasks sometimes and sometimes not, which is too few to learn from")
    if len(changes) == OVER_STEPS and mean(changes) < WORST_CHANGE:
        why.append(f"the tasks went {-mean(changes):.1f} points worse than before, on average over {OVER_STEPS} steps")
    if line["says so when done"] is not None and line["says so when done"] < LEAST_SAID:
        why.append(f"the model said that it was finished in only {line['says so when done']:.0%} of the tries in which it was")
    if past and "learned" in line and line["learned"]["apart"] >= MOST_APART * past[0]["learned"]["apart"]:
        why.append(f"the service and the training are {line['learned']['apart']:.1%} apart, and were {past[0]['learned']['apart']:.1%} in the first step")
    return why
