"""What a list of sessions must not have. A program looks for it in all of them.

    unchanged  the screen looks at the end as it did before the first step, and what was set in a window could not be seen before that was closed either
    window     a window is still open that was not there before
    called off something is done although it was called off
    early      most of the screen changes after it has been said that something is done, although nobody does anything
    learned    a step that went wrong is learned, or the quiet seconds after it
    again      after a step that went wrong comes the same one at the same place
    twice      the same step comes twice in a row, and the first one is learned
    unseen     a step that is learned changes nothing on the screen before the next one
    unmarked   between a selection and what is done with it is no picture
    gap        for many seconds nothing is done between two steps, although nothing has gone wrong
"""

import json
import re
from collections.abc import Iterable, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np
from PIL import Image

from .eyes import Box, Row
from .sessions import SAME, far

FINISH = {"STATUS": "finish"}
# A video that plays on changes less than this in a few seconds.
MOST = 0.4
# The height of the bar with the clock.
BAR = 32
# A tick in a box is about 40 points, and a cursor is thinner than this.
SEEN_PIXELS, CURSOR_WIDTH = 30, 4
# For how many units nothing may be done between two steps.
GAP = 5
# The windows of the programs themselves, whose titles change with what is open.
MAIN = r"^(?!Write).*Mozilla Thunderbird$|VSCodium$|(GIMP|GNU Image Manipulation Program)$|VLC media player$"
CLOSES = re.compile(r"(?i)^(click on _?(ok|close|save|apply|done)\b|press (enter|escape))")
SELECTS = ("draw over", "select", "press ctrl+a")
Found = tuple[str, str]


def info(unit: Row) -> Row:
    return unit.get("info", {})


def shown(units: Sequence[Row], number: int) -> str | None:
    """The picture that is on the screen in this unit."""
    return next((units[n]["screen"] for n in range(number, -1, -1) if units[n].get("screen")), None)


def point(action: Row) -> Box | None:
    """Where the pointer is after an action."""
    for name in ("CLICK", "HOVER", "DRAG"):
        if (where := action.get(name)) is not None:
            return where.get("point", where.get("to")) if isinstance(where, dict) else where
    return None


def repeated(one: Row, other: Row) -> bool:
    if one == other:
        return True
    a, b = one.get("CLICK"), other.get("CLICK")
    if not a or type(a) is not type(b) or isinstance(a, dict) and {**a, "point": 0} != {**b, "point": 0}:
        return False
    return max(abs(x - y) for x, y in zip(point(one), point(other))) < 8


def visible(one: Path, other: Path) -> bool:
    """Whether somebody could tell two screens apart by more than the clock and a cursor."""
    a, b = (np.asarray(Image.open(path).convert("RGB"))[BAR:].astype(int) for path in (one, other))
    columns = np.nonzero((np.abs(a - b) > 12).any(2))[1]
    return len(columns) >= SEEN_PIXELS and np.ptp(columns) >= CURSOR_WIDTH


def set_before(units: Sequence[Row], acts: Sequence[int], folder: Path) -> bool:
    """Whether the last step has only closed a window in which the step before it can be seen."""
    good = [number for number in acts if not info(units[number]).get("slip")]
    closes = CLOSES.search(info(units[acts[-1]]).get("what", ""))
    return bool(closes) and len(good) > 2 and visible(folder / shown(units, good[-2]), folder / shown(units, good[-1]))


def steps(session: Row, folder: Path, windows: Sequence[Sequence[str]] = ()) -> Iterator[Found]:
    """What is wrong with a session by itself. `windows` has the titles of those that are open at the start and at the end."""
    units = session["units"]
    acts, begin = [number for number, unit in enumerate(units) if "action" in unit], 0
    kinds = session["info"].get("kinds", [])
    for part, end in enumerate([number for number in acts if units[number]["action"] == FINISH]):
        mine, begin = [number for number in acts if begin <= number < end], end + 1
        if kinds[part : part + 1] == ["stop"]:
            if mine:
                yield "called off", info(units[mine[0]]).get("what", "")
            continue
        if not mine or far(folder / shown(units, mine[0]), folder / shown(units, end)) < SAME and not set_before(units, mine, folder):
            yield "unchanged", f"done in unit {end}"
        if far(folder / shown(units, end), folder / shown(units, next((number for number in acts if number > end), len(units)) - 1)) > MOST:
            yield "early", f"done in unit {end}"
    if windows and "stays open" not in session["info"] and len(windows[-1]) > max(1, len(windows[0])) and (new := [title for title in windows[-1] if title not in windows[0] and not re.search(MAIN, title)]):
        yield "window", new[-1]
    yield from (("learned", info(unit).get("what", "quiet")) for unit in units if (info(unit).get("slip") or info(unit).get("rest")) and unit.get("learn", True))
    for one, two in zip(acts, acts[1:]):
        action, following, what = units[one]["action"], units[two]["action"], info(units[one]).get("what", "")
        if action == FINISH:
            continue
        if sum(not info(unit).get("rest") for unit in units[one + 1 : two]) > GAP:
            yield "gap", what
        same, went_wrong, learned = repeated(action, following), info(units[two]).get("slip"), units[one].get("learn", True)
        if same and info(units[one]).get("slip") and not went_wrong:
            yield "again", what
        if same and learned and not went_wrong and not {"PRESS", "SCROLL"} & {*action}:
            yield "twice", what
        if what.startswith(SELECTS) and not any("screen" in unit for unit in units[one + 1 : two + 1]):
            yield "unmarked", what
        # Some fields don't show that they have the cursor. What is written there can be seen.
        writes = what.startswith("put the cursor into") and info(units[two]).get("what", "").startswith(("write into", "select what"))
        if learned and not went_wrong and not writes and "HOVER" not in action and far(folder / shown(units, one), folder / shown(units, two)) == 0:
            yield "unseen", what


def titles(runs: Iterable[Path], task: str) -> list[list[str]]:
    """The windows that were open at the start and at the end of a recording."""
    log = next((path for run in runs if (path := run / task / "log.jsonl").exists()), None)
    states = [json.loads(line)["value"].get("windows", []) for line in log.read_text(encoding="utf-8").splitlines() if '"event": "state"' in line] if log else []
    return [states[0], states[-1]] if states else []


def one(session: Row, folder: Path, runs: Sequence[Path]) -> list[Found]:
    return [*steps(session, folder, titles(runs, session["info"]["task"]))]


def check(path: Path, runs: Sequence[Path], at_once: int = 24) -> dict[str, list[Found]]:
    """What is found in the sessions of a list, by the name of the task. `runs` are the folders of their recordings."""
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    with ProcessPoolExecutor(at_once) as pool:
        return dict(zip((row["info"]["task"] for row in rows), pool.map(partial(one, folder=path.parent, runs=runs), rows, chunksize=4)))
