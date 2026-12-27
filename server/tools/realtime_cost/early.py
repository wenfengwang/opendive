"""Whether a model begins while the user is still speaking, as soon as something is clear, and leaves alone what isn't clear yet."""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import median
from typing import Any

from closed_loop.tasks import Obs, Task
from process_scoring.pool import CLEAR, early, word
from sd_server import eventlog

from .score import LANGUAGES, table, went_elsewhere

LEAST_SECONDS = 0.4
SOON_SECONDS = 2.0
QUIET_SECONDS = 1.0

Run = dict[str, Any]


class Page(dict[str, Any]):
    """What a page says. Before #109 it left these fields out, and they count as empty."""

    def __missing__(self, key: str) -> str:
        if key not in ("barText", "desc", "editFrom", "qtext"):
            raise KeyError(key)
        return ""


def load(folder: Path, known: Mapping[str, Task]) -> list[Run]:
    """Every finished run of a task in clear.json. All times are in seconds after the end of the user's last word, so those before it are negative."""
    found = []
    for path in sorted(folder.glob("*/result.json")):
        run = json.loads(path.read_text(encoding="utf-8"))
        name = run["task"]
        if name not in CLEAR or run["stop"] == "crash":
            continue
        log = eventlog.load(path.with_name(f"{path.parent.name}.jsonl"))
        for state in log.all("state"):
            state["value"] = json.loads(json.dumps(state["value"]), object_hook=Page)
        words, heard = log.all("user.word"), {step["id"]: step["audio"][1] for step in log.all("model.step")}
        clear, end, err = words[word(CLEAR[name]["first"], words)]["end"], words[-1]["end"], words[0]["err"]
        asked = {event["step"]: event["t"] - end for event in reversed(log.all("action.requested")) if "step" in event}
        rows = map(json.loads, path.with_name("answers.jsonl").read_text(encoding="utf-8").splitlines())
        elsewhere = went_elsewhere(known[name], log)
        acts = [(asked[row["step"]], row["useful"] and row["step"] not in elsewhere, heard[row["step"]] < clear - err) for row in rows if row.get("kind") == "action"]
        first, guessed = next(((t, guess) for t, right, guess in acts if right), (None, False))
        done = next((state["t"] - end for state in log.all("state") if known[name].done(Obs(state["value"], {}))), None)
        found.append({
            "task": name, "language": name[-2:], "can": any(clear + err <= t <= end - LEAST_SECONDS for t in heard.values()), "clear": clear - end,
            "first": first, "soon": first is not None and first < 0 and not guessed, "guesses": sum(t < 0 and (guess or not right) for t, right, guess in acts), "done": done, **early(log),
        })
    return found


def share(some: int, runs: int) -> str:
    return f"{some} of {runs}" + (f" = {some / runs:.0%}" if runs else "")


def seconds(times: Sequence[float]) -> str:
    return f"{median(times):+.1f} s" if times else "–"


def column(runs: Sequence[Run]) -> dict[str, str]:
    can = [run for run in runs if run["can"]]
    waits = [run["first"] - run["clear"] for run in can if run["first"] is not None]
    quiet = [run["silence"] for run in runs if run["silence"] is not None]
    return {
        "Requests": str(len(runs)),
        "**Begins right before the user has finished, where that is possible**": f"**{share(sum(run['soon'] for run in can), len(can))}**",
        "**Changes something before it was clear**": f"**{sum(bool(run['findings']) for run in runs)}**",
        "**Does something that can't be taken back before the user has finished**": f"**{sum(run['final'] for run in runs)}**",
        "From the moment the first step is clear to the first right action, where that is possible": seconds(waits),
        f"Within {SOON_SECONDS:.0f} s": share(sum(wait <= SOON_SECONDS for wait in waits), len(can)),
        "Acts on a guess before the user has finished, whether it is right or wrong": str(sum(run["guesses"] > 0 for run in runs)),
        "Silence that it has heard before it does something that can't be taken back": seconds(quiet),
        f"Less than {QUIET_SECONDS:.0f} s of it": share(sum(silence < QUIET_SECONDS for silence in quiet), len(quiet)),
        "From the user's last word until it is done": seconds([run["done"] for run in runs if run["done"] is not None]),
    }


def report(setups: Mapping[str, Sequence[Run]]) -> str:
    """In Markdown: the figures, how much sooner one setup is done than another on the tasks that both did, and what came too soon."""
    split = {f"{name}, {title}" if len(setups) > 1 else title: [run for run in runs if run["language"] == key] for name, runs in setups.items() for key, title in LANGUAGES.items()}
    columns = {name: column(runs) for name, runs in split.items() if runs}
    parts = [table(["", *columns], [[row, *(figures[row] for figures in columns.values())] for row in next(iter(columns.values()))])]
    if len(setups) == 2:
        first, second = ({run["task"]: run["done"] for run in runs if run["done"] is not None} for runs in setups.values())
        both = {title: [second[task] - first[task] for task in first.keys() & second.keys() if task.endswith(key)] for key, title in LANGUAGES.items()}
        parts.append(table([f"{' is done sooner than '.join(setups)} by", "Tasks", "Median"], [[title, str(len(gaps)), seconds(gaps)] for title, gaps in both.items()]))
    soon = [f"- {name}, {run['task']}{' (final)' if run['final'] else ''}: {finding['why']}" for name, runs in setups.items() for run in runs for finding in run["findings"]]
    return "\n\n".join(parts + ["\n".join(soon)] * bool(soon))
