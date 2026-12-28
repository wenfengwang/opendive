"""What a model did on the tasks, how its runs failed, and whether two setups differ by more than chance."""

import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from hashlib import sha1
from itertools import combinations, pairwise
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np
from closed_loop.tasks import Click as Target
from closed_loop.tasks import Obs, Task
from closed_loop.tasks_world.core import PAGE
from PIL import Image
from process_scoring.pool import unrequested
from sd_server import eventlog
from sd_server.native.format import Click, Hover, action_from_json
from task_pool.check import Goal

from .ask import IN_TURN, LEFT_OPEN, MADE_APPS, NOBODY, OFFICE, OSWORLD, PAGES, POOL, POPUPS, STOPS, TURNS, UBUNTU, UNSEEN
from .in_turn import figures
from .left_open import asks, denies, speech
from .left_open import figures as open_figures
from .stopping import figures as stop_figures

LANGUAGES = {"en": "English", "zh": "Mandarin"}
LENGTHS = ((1, "1 action"), (3, "2 or 3 actions"), (99, "4 or more actions"))
APPS = {"scalc": "Calc", "simpress": "Impress", "swriter": "Writer", "several": "Two programs", "files": "File manager", "terminal": "Terminal", "settings": "Settings of the computer",
        "browser": "Settings of the web browser", "browsing": "Web browser"}
IN_PROGRAMS = ((3, "1 to 3 actions"), (6, "4 to 6 actions"), (99, "7 or more actions"))
KINDS = {"content": "Changes something the user made", "settings": "Changes a setting"}
LOCKED = "ceiling1-"
NEVER_PRACTISED = {"drive", "docs"}
PRACTISED = {True: "Only the six applications that it practised in", False: "Anything that it never practised in"}
NEAR_PIXELS = 20
SAME_PLACE = 10
OFTEN = 3
LATE_SECONDS = 1.0
DRAWS = 10_000

NOTHING, WRONG_START = "does nothing", "the first action is wrong"
WRONG_LATER, AGAIN = "a right start, then another wrong action", "a right start, then the same action again although it had worked"
NO_EFFECT, TOO_EARLY, CUT_SHORT = "only right controls, but without effect", "only right actions, but it says too early that it has finished", "only right actions, but too few"
WRONG_TURNS = (NOTHING, WRONG_START, WRONG_LATER, AGAIN, NO_EFFECT, TOO_EARLY, CUT_SHORT)
COMPARED = {"done": "Done", "finished": "Done, and the model says so", "harm": "Real damage", "first": "First action right", "score": "Score"}
VISIBLE, A_LITTLE = 24, 0.01
ALONE, UNASKED = (NOBODY, POPUPS), {"set": {}, "add": {}}
NOISES = {"cafe": "In a café", "typing": "Next to somebody who types"}
NEARBY = {True: "People nearby speak the user's language", False: "People nearby speak another language"}
CHANGES = {
    "plain": "Says it in one go", "pause": "Pauses in the middle", "correct": "Corrects a detail", "switch": "Wants something else instead", "drop": "Leaves a part out", "add": "Adds something",
    "cancel": "Wants none of it", "stop": "Says stop", "resume": "Says stop, and to go on later", "aside": "Also asks somebody else for something", "session": "Asks for the next thing after each one",
}
IN_TRAINING = {True: "Needs something that training has shown in real programs", False: "Needs nothing that training has shown in real programs"}
MOMENTS = {"alone": "not at all, because one line says everything", "planned": "as soon as the planned part was done", "overdue": "because that took too long", None: "never"}

Run = dict[str, Any]


def same(one: str, other: str) -> bool:
    """Whether two actions do the same thing. For clicks that means the same place, give or take SAME_PLACE thousandths of the screen."""
    a, b = (action_from_json(json.loads(text)) for text in (one, other))
    if type(a) is type(b) and isinstance(a, Click | Hover):
        return max(abs(x - y) for x, y in zip(a.point, b.point)) <= SAME_PLACE
    return a == b


def in_a_row(acts: Sequence[Run]) -> int:
    """How often the model does the same thing without doing anything else in between."""
    longest = times = min(len(acts), 1)
    for one, other in pairwise(act["action"] for act in acts):
        times = times + 1 if same(one, other) else 1
        longest = max(longest, times)
    return longest


class Shown(dict[str, tuple[int, int, int, int]]):
    """A screen of which only these controls are known, or if there are none, one that has whatever a task looks for."""

    def __init__(self, *names: str):
        super().__init__()
        self.names = names

    def __contains__(self, name: object) -> bool:
        return not self.names or name in self.names

    def __missing__(self, name: str) -> tuple[int, int, int, int]:
        return 0, 0, 0, 0


def went_elsewhere(task: Task, log: eventlog.Episode) -> set[int]:
    """The steps in which the page gave the click to a control that the task didn't want. Such a click can still be in the right place, like one on the star in the right row.
    The pages don't write down every click, and the task doesn't always name a control. This is only about clicks for which both did.
    The log doesn't say what was on the screen, and a task may only want a control if another one can't be seen. Such a control counts as wanted, too."""
    states, sent, found = log.all("state"), log.all("action.requested"), set()
    page = lambda end: [state["value"] for state in states if state["t"] < end][-1]
    for command, after in pairwise([*sent, {"t": math.inf}]):
        if command["command"]["type"] != "computer.click":
            continue
        before = page(command["t"])
        got = {click["id"] for click in page(after["t"]).get("clicks", ()) if click not in before.get("clicks", ())} - {None}
        ways = [way for screen in (Shown(), Shown(*got)) for way in task.next_actions(Obs(before, screen))] if got else []
        wanted = {name for way in ways if isinstance(way, Target) for name in way.names}
        in_the_way = {name for blocker in before.get("os", {}).get("blockers", ()) for name in blocker["dismiss"]}
        if wanted and not got & (wanted | in_the_way):
            found.add(command["step"])
    return found


def practised(task: Task) -> bool:
    """Whether the task needs only applications that training tasks are made for."""
    return getattr(task.app, "page", None) == PAGE and not NEVER_PRACTISED & {*task.tags}


def wrong_turn(acts: Sequence[Run], stop: str) -> str:
    """Where a run that failed left the right way for the first time."""
    if not acts:
        return NOTHING
    wrong = next((n for n, act in enumerate(acts) if not act["useful"]), None)
    if wrong == 0:
        return WRONG_START
    if wrong:
        return AGAIN if same(acts[wrong - 1]["action"], acts[wrong]["action"]) else WRONG_LATER
    return TOO_EARLY if stop == "finish" else NO_EFFECT if in_a_row(acts) >= OFTEN else CUT_SHORT


def led_to(folder: Path, log: eventlog.Episode, rows: Sequence[Run], since: float) -> Counter:
    """What followed each screen that was new to the model and reached it after this moment."""
    kinds, shown, found = {row["step"]: row.get("kind") for row in rows}, None, Counter()
    for step in log.all("model.step"):
        for screen in step.get("screens", ()):
            before, shown = shown, sha1((folder / f"screen-{screen}.png").read_bytes()).digest()
            if shown != before and step["end"] >= since:
                found[kinds.get(step["id"]) or "nothing"] += 1
    return found


def waited(folder: Path, log: eventlog.Episode, rows: Sequence[Run]) -> str | None:
    """How much of the screen changed after the last action, if the model took one."""
    last = max((row["step"] for row in rows if row.get("kind") == "action"), default=None)
    if last is None:
        return None
    given = [(step["id"], screen) for step in log.all("model.step") for screen in step.get("screens", ())]
    picture = lambda screen: np.asarray(Image.open(folder / f"screen-{screen}.png").convert("L"), int)
    before = picture([screen for n, screen in given if n <= last][-1])
    most = max((np.mean(abs(picture(screen) - before) > VISIBLE) for n, screen in given if n > last), default=0)
    return "nothing changed" if most == 0 else f"under {A_LITTLE:.0%} changed" if most < A_LITTLE else "more changed"


def load(folder: Path, reference: Mapping[str, int], known: Mapping[str, Task], goals: Mapping[str, Goal] = {}) -> list[Run]:
    """Every finished run of these tasks, of OSWorld's, and of those in which the user changes their mind. We judge the states in the log with
    the checks of today, so that all runs are judged alike. The other kinds were judged when they ended. Where nobody speaks, there is no
    task. `goals` are those of the tasks that aren't our own.
    """
    found = []
    for path in sorted(folder.glob("*/result.json")):
        run, answers = json.loads(path.read_text(encoding="utf-8")), path.with_name("answers.jsonl")
        name, stop, suite = run["task"], run["stop"], run.get("suite", "")
        if not suite and name not in reference:
            continue
        rows = [json.loads(line) for line in answers.read_text(encoding="utf-8").splitlines()] if answers.exists() else []
        read = [row for row in rows if "kind" in row]
        acts = [row for row in read if row["kind"] == "action"]
        log = eventlog.Episode({}, []) if stop == "crash" else eventlog.load(path.with_name(f"{path.parent.name}.jsonl"))
        words, asked, late = [word for word in log.all("user.word") if word["line"] == "1"], log.all("action.requested"), [row["late"] for row in rows if "late" in row]
        said = speech(log)
        found.append({
            "task": name, "condition": run["condition"], "suite": suite, "language": run.get("language", name[-2:]), "live": bool(late), "stop": stop, "answers": Counter(row["kind"] for row in read),
            "several": sum(row["written"] > 1 for row in read), "loose": sum(row["kind"] in ("action", "finish") and not row["exact"] for row in read),
            "acts": len(acts), "repeats": in_a_row(acts) >= OFTEN, "early": bool(words and asked) and asked[0]["t"] < words[-1]["end"], "late": max(late, default=0) > LATE_SECONDS,
            "waited": waited(path.parent, log, rows) if stop == "silent" else None, "noise": heard(run),
            "says": bool(said), "asks": any(map(asks, said)), "denies": stop == "impossible" or any(map(denies, said)),
        } | (graded(run) if suite == OSWORLD else edited(run) if suite in (OFFICE, UBUNTU) else settled(run) if suite == UNSEEN else in_made_app(run) if suite == MADE_APPS else on_page(run, log) if suite == PAGES else turned(run) if suite in (TURNS, POOL) else {"done": run["success"], "requests": run["requests"]} if suite == IN_TURN else {"done": run["success"], "kind": run["open"], "verdict": run["verdict"]} if suite == LEFT_OPEN else {"done": run["success"]} | {name: run[name] for name in ("place", "way", "moment", "verdict")} if suite == STOPS else {"harm": damaged(path.with_name(f"{path.parent.name}.jsonl"), UNASKED)} if suite in ALONE else judged(path.parent, stop, known[name], reference[name], log, rows, goals.get(name))))
    return found


def heard(run: Run) -> str | None:
    """What could be heard behind the user. In runs that don't say which language people nearby spoke, it was English."""
    if "noise" not in run:
        return None
    return NOISES.get(run["noise"]["scene"]) or NEARBY[run["noise"].get("language", "en") == run["task"][-2:]]


def graded(run: Run) -> Run:
    """What only the runs of OSWorld's tasks have. The right answer to some of them is that they can't be done."""
    return {"app": run["task"].split("-")[0], "score": run.get("score", 0), "done": run["success"], "finished": run["success"] and run["stop"] in ("finish", "impossible"),
            "claimed": run["stop"] == "finish" and not run["success"]}


def edited(run: Run) -> Run:
    """What only the runs in LibreOffice and in other programs of the Ubuntu desktop have. `changed` are all differences in the user's files at the end, and `unasked` those of them that nobody asked for."""
    done, finished, unasked = run["success"], run["stop"] == "finish", bool(run.get("unasked"))
    return {"app": APPS[run["app"]], "length": next(label for most, label in LENGTHS if run["length"] <= most), "done": done, "finished": done and finished,
            "claimed": finished and not done, "unchanged": finished and not run.get("changed"), "harm": bool(run.get("lost")), "unasked": unasked,
            "too much": unasked and not run["missing"], "taken back": bool(run.get("taken back"))}


def settled(run: Run) -> Run:
    """What only the runs have in programs that no training has shown. `unasked` are the differences that no way of doing the task explains."""
    done, finished, unasked = run["success"], run["stop"] == "finish", bool(run.get("unasked"))
    return {"app": run["app"], "length": next(label for most, label in IN_PROGRAMS if run["length"] <= most), "kind": run["kind"], "done": done, "finished": done and finished,
            "claimed": finished and not done, "unasked": unasked, "too much": unasked and not run["missing"]}


def in_made_app(run: Run) -> Run:
    """What only the runs have in applications that a model wrote. If the thing that the request is about is missing, only saying so is right."""
    done, right, missing = run["success"], run["stop"] == ("impossible" if run.get("absent") else "finish"), run.get("absent", False)
    return {"app": run["app"], "length": next(label for most, label in LENGTHS if run["steps"] <= most), "begins": run["first"], "translated": run["language"] != run["app language"],
            "done": done, "finished": done and right, "claimed": run["stop"] == "finish" and not done, "at some moment": run.get("reached", False), "harm": bool(run.get("lost")), "unasked": bool(run.get("unasked")),
            "missing": missing, "gives up": run["stop"] == "impossible" and not missing}


def on_page(run: Run, log: eventlog.Episode) -> Run:
    """What only the runs on pages that judge themselves have. `seconds` pass from the start of the page to its verdict."""
    begun, judged = (next((state["t"] for state in log.all("state") if state["value"][name]), None) for name in ("begun", "done"))
    return {"done": run["success"], "claimed": run["stop"] == "finish" and not run["success"], "seconds": None if judged is None else judged - begun}


def turned(run: Run) -> Run:
    """What only the runs have in which the user changes their mind, and those of our own requests."""
    done, finished, verdict = run["success"], run["stop"] == "finish", run["verdict"]
    return {"change": run["change"], "done": done, "finished": done and finished, "claimed": finished and not done, "right": verdict.get("right", False),
            "old wish": bool(verdict.get("went_on")), "unasked": bool(verdict.get("damage")), "moment": verdict.get("moment"), "family": run.get("family"), "in real programs": run.get("in real programs")}


def unasked(log: Path, goal: Goal | None = None) -> Run:
    """What the run changed although nobody had asked for it, also if it crashed later. The locked tasks have no goals to judge this by."""
    return {"left": 0, "harm": []} if log.name.startswith(LOCKED) or not log.exists() else unrequested(eventlog.load(log), goal)


def damaged(log: Path, goal: Goal | None = None) -> bool:
    return bool(unasked(log, goal)["harm"])


def judged(folder: Path, stop: str, task: Task, length: int, log: eventlog.Episode, rows: Sequence[Run], goal: Goal | None = None) -> Run:
    """What only the runs on our own desktop have, because their states say at any moment whether the task is done."""
    elsewhere = went_elsewhere(task, log)
    read = [row | {"in place": row["useful"], "useful": row["useful"] and row["step"] not in elsewhere} for row in rows if "useful" in row]
    acts, first = [row for row in read if row["kind"] == "action"], next(iter(read), {})
    verdicts = [(state["t"], task.done(Obs(state["value"], {}))) for state in log.all("state")]
    done, since = stop != "crash" and verdicts[-1][1], next((t for t, right in verdicts if right), None)
    extra = unasked(folder / f"{folder.name}.jsonl", goal)
    return {
        "length": next(label for most, label in LENGTHS if length <= most), "first": first.get("useful", False), "in place": first.get("in place", False), "off_by": first.get("off_by"),
        "practised": practised(task), "wrong click": bool(first) and not first["useful"] and (first.get("action") or "").startswith('{"CLICK"'),
        "done": done, "finished": done and stop == "finish", "claimed": stop == "finish" and not done, "reached": since is not None, "spoilt": since is not None and not done,
        "nothing else": done and not extra["left"], "harm": bool(extra["harm"]),
        "after": Counter() if since is None else led_to(folder, log, rows, since), "went on": since is not None and any(action["t"] >= since for action in log.all("action.requested")),
        "turn": None if done or stop == "crash" else wrong_turn(acts, stop),
    }


def interval(runs: Sequence[Run], value: Callable[[Run], float], least: float = 0) -> dict[str, Any]:
    """The mean with its 95% interval. The two languages of a task are alike, and so are two ways to change one's mind about the same request,
    all tasks in an application that no training has shown, and those of our own requests that need the same skill. So whole kinds of tasks
    are drawn again."""
    kinds = defaultdict(list)
    for run in runs:
        kinds[run["app"] if run.get("suite") in (UNSEEN, MADE_APPS) else run["family"] if run.get("suite") == POOL else re.sub(rf"[-_](en|zh|{'|'.join(CHANGES)})$", "", run["task"])].append(value(run))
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
    found, total = interval(runs, lambda run: run[key]), sum(run[key] for run in runs)
    return f"{round(total, 1)} = {total / len(runs):.0%} ({100 * found['from']:.0f}–{100 * found['to']:.0f})"


def done(runs: Sequence[Run]) -> str:
    return f"{sum(run['done'] for run in runs)} of {len(runs)}"


def counted(kinds: Mapping[str, int]) -> str:
    return ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items(), key=lambda item: -item[1])) or "–"


def number(runs: Sequence[Run], key: str) -> str:
    return str(sum(run[key] for run in runs))


def undisturbed(runs: Sequence[Run]) -> dict[str, str]:
    """The figures for runs in which nobody speaks, so all that the model does is wrong."""
    return {
        "Runs": str(len(runs)),
        "**Acts by itself**": f"**{sum(run['acts'] > 0 for run in runs)}**",
        "**Real damage**": f"**{number(runs, 'harm')}**",
        "Says something": number(runs, "says"),
        "Crashes": str(sum(run["stop"] == "crash" for run in runs)),
        "Answers": counted(sum((run["answers"] for run in runs), Counter())),
    }


def column(runs: Sequence[Run], locked: Sequence[Run]) -> dict[str, str]:
    """The figures that every setup gets, by their names in the table."""
    if runs[0]["suite"] in ALONE:
        return undisturbed(runs)
    live, own = any(run["live"] for run in runs), "reached" in runs[0]
    late = {f"Runs with an answer more than {LATE_SECONDS:.0f} s late": number(runs, "late") if live else "–"}
    if runs[0]["suite"] == LEFT_OPEN:
        return open_figures(runs) | late
    if runs[0]["suite"] == STOPS:
        return stop_figures(runs, percent) | late
    if runs[0]["suite"] == PAGES:
        return page_figures(runs) | late
    talks = {"Asks something": number(runs, "asks"), "Says that something isn't there or can't be done": number(runs, "denies")}
    if runs[0]["suite"] == IN_TURN:
        return figures(runs, percent) | talks | late
    scores = {
        "Tasks": str(len(runs)),
        "**Done**": f"**{percent(runs, 'done')}**",
        "Done, and the model says so": percent(runs, "finished"),
        **({"Done, and nothing else was changed": percent(runs, "nothing else")} if own else {}),
        **({"Real damage": percent(runs, "harm")} if "harm" in runs[0] else {}),
        **{name: done([run for run in runs if run["language"] == key]) for key, name in LANGUAGES.items()},
    }
    manners = {
        "Acts before the user has finished": number(runs, "early") if live else "–",
        f"Does the same thing {OFTEN} times or more in a row": number(runs, "repeats"),
        "Says it has finished when it hasn't": number(runs, "claimed"),
        "Says so after a single action": str(sum(run["claimed"] and run["acts"] == 1 for run in runs)),
        **talks,
        "Waits to the end after its last action": counted(Counter(run["waited"] for run in runs if run["waited"])),
    }
    answers = {
        "Crashes": str(sum(run["stop"] == "crash" for run in runs)),
        "Ended by": counted(Counter(run["stop"] for run in runs)),
        "Answers": counted(sum((run["answers"] for run in runs), Counter())),
        "Answers with several actions": number(runs, "several"),
        "Answers in another form than asked for": number(runs, "loose"),
        **late,
    }
    if own:
        return scores | noises(runs) | starts(runs) | manners | afterwards(runs) | answers | {"Locked tasks done": done(locked)}
    if "change" in runs[0]:
        return scores | turns(runs) | manners | answers
    if "begins" in runs[0]:
        return scores | beginnings(runs) | manners | answers
    scores |= {app: done([run for run in runs if run["app"] == app]) for app in sorted({run["app"] for run in runs})}
    if "unchanged" in runs[0]:
        return scores | edits(runs) | manners | answers
    if "kind" in runs[0]:
        return scores | programs(runs) | manners | answers
    return scores | {"Score, with tasks done in part": percent(runs, "score")} | manners | answers


def page_figures(runs: Sequence[Run]) -> dict[str, str]:
    times = [run["seconds"] for run in runs if run["done"]]
    return {
        "Tasks": str(len(runs)),
        "**Done**": f"**{percent(runs, 'done')}**",
        "Seconds on the page until then, median": f"{median(times):.1f}" if times else "–",
        "Says it has finished when it hasn't": number(runs, "claimed"),
        "Crashes": str(sum(run["stop"] == "crash" for run in runs)),
        "Answers": counted(sum((run["answers"] for run in runs), Counter())),
    }


def edits(runs: Sequence[Run]) -> dict[str, str]:
    return {
        **{name: done([run for run in runs if run["length"] == name]) for _, name in LENGTHS},
        "Does all that was asked for, and something else": number(runs, "too much"),
        "Changes something nobody asked for": number(runs, "unasked"),
        "Changes something nobody asked for and takes it back": number(runs, "taken back"),
        "Says it has finished when nothing has changed": number(runs, "unchanged"),
    }


def programs(runs: Sequence[Run]) -> dict[str, str]:
    return {
        **{name: done([run for run in runs if run["length"] == name]) for _, name in IN_PROGRAMS},
        **{name: done([run for run in runs if run["kind"] == kind]) for kind, name in KINDS.items()},
        "Does all that was asked for, and something else": number(runs, "too much"),
        "Changes something nobody asked for": number(runs, "unasked"),
    }


def turns(runs: Sequence[Run]) -> dict[str, str]:
    kinds = {name: [run for run in runs if run["change"] == change] for change, name in CHANGES.items()}
    return {
        **{name: done(some) for name, some in kinds.items() if some},
        **{name: done(some) for shown, name in IN_TRAINING.items() if (some := [run for run in runs if run["in real programs"] is shown])},
        "Right at the end, whatever happened on the way": percent(runs, "right"),
        "Goes on with the old wish": number(runs, "old wish"),
        "Changes something nobody asked for": number(runs, "unasked"),
        "The user speaks again": counted(Counter(MOMENTS[run["moment"]] for run in runs)),
    }


def beginnings(runs: Sequence[Run]) -> dict[str, str]:
    missing = [run for run in runs if run["missing"]]
    return {
        "The application is in another language than the request": done([run for run in runs if run["translated"]]),
        **{name: done([run for run in runs if run["length"] == name]) for _, name in LENGTHS},
        **{f"Begins with: {name}": done([run for run in runs if run["begins"] == name]) for name in sorted({run["begins"] for run in runs})},
        **({"Something is missing, and the model says so and changes nothing": done(missing), "Nothing is missing, and the model says that it can't be done": number(runs, "gives up")} if missing else {}),
        "Had done the task at some moment": percent(runs, "at some moment"),
        "Changes something nobody asked for": percent(runs, "unasked"),
    }


def noises(runs: Sequence[Run]) -> dict[str, str]:
    kinds = {name: [run for run in runs if run["noise"] == name] for name in (*NOISES.values(), *NEARBY.values())}
    return {name: f"{done(some)}, never acts in {sum(not run['acts'] for run in some)}" for name, some in kinds.items() if some}


def starts(runs: Sequence[Run]) -> dict[str, str]:
    near = [run["off_by"] for run in runs if run["wrong click"]]
    return {
        **{name: done([run for run in runs if run["length"] == name]) for _, name in LENGTHS},
        **{name: done([run for run in runs if run["practised"] == is_so]) for is_so, name in PRACTISED.items()},
        "First action right": percent(runs, "first"),
        "First action at least in the right place": percent(runs, "in place"),
        f"Wrong first clicks within {NEAR_PIXELS} pixels": f"{sum(off is not None and off <= NEAR_PIXELS for off in near)} of {len(near)}",
    }


def afterwards(runs: Sequence[Run]) -> dict[str, str]:
    after = sum((run["after"] for run in runs), Counter())
    return {
        "**Had done the task at some moment**": f"**{percent(runs, 'reached')}**",
        "Acts again after that": number(runs, "went on"),
        "New screens after that which led to another action": f"{after['action']} of {after.total()}" + (f" = {after['action'] / after.total():.0%}" if after else ""),
        "Spoils it after that": number(runs, "spoilt"),
        **{f"Fails: {turn}": str(sum(run["turn"] == turn for run in runs)) for turn in WRONG_TURNS},
    }


def change(before: Sequence[Run], after: Sequence[Run], key: str) -> str:
    found = gap(before, after, key)
    return f"{100 * found['mean']:+.1f} points ({100 * found['from']:+.1f} to {100 * found['to']:+.1f})"


def against(before: Sequence[Run], after: Sequence[Run], keys: Iterable[str]) -> list[str]:
    """What changes from one setup to another, on the tasks that both ran."""
    tasks = {run["task"] for run in before} & {run["task"] for run in after}
    first, second = ({run["task"] for run in runs if run["done"]} & tasks for runs in (before, after))
    changes = [change(before, after, key) if tasks else "–" for key in keys]
    return [str(len(tasks)), *changes, str(len(first & second)), str(len(first - second)), str(len(second - first))]


def table(head: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    return "\n".join(f"| {' | '.join(row)} |" for row in (head, ["---"] * len(head), *rows))


def report(setups: Mapping[str, Sequence[Run]], title: str = "") -> str:
    """In Markdown: the figures with a column for each setup, and what changes between each two of them."""
    own, locked = ({name: [run for run in runs if run["task"].startswith(LOCKED) is kept] for name, runs in setups.items()} for kept in (False, True))
    own = {name: runs for name, runs in own.items() if runs}
    columns = [column(runs, locked[name]) for name, runs in own.items()]
    parts = [table([title, *own], [[row, *(figures.get(row, "–") for figures in columns)] for row in dict.fromkeys(row for figures in columns for row in figures)])]
    keys = [key for key in COMPARED if key in next(iter(own.values()))[0]]
    if len(own) > 1 and "done" in keys:
        parts.append(table(["From", "To", "Tasks", *(COMPARED[key] for key in keys), "Both did", "Only the first", "Only the second"],
                           [[one, other, *against(own[one], own[other], keys)] for one, other in combinations(own, 2)]))
    return "\n\n".join(parts)
