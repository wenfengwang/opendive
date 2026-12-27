"""Finds simple cues that give the right answer away, such as silence in every unit in which to wait. A model may learn the cue and not the task."""

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image

from .format import Action, Status
from .session_file import Session, read_audio

STEPS = (0, 1, 2, 3, 4, 6, 10, 20)
ENOUGH = 20
CLEARLY = 0.03


def _bin(number: int | None) -> str:
    if number is None:
        return "never"
    k = bisect_right(STEPS, number)
    if k == len(STEPS):
        return f"{STEPS[-1]} or more"
    return str(STEPS[k - 1]) if STEPS[k] - STEPS[k - 1] == 1 else f"{STEPS[k - 1]} to {STEPS[k] - 1}"


def _kind(action: Action | None) -> str:
    return "wait" if action is None else "finish" if isinstance(action, Status) else "act"


def _loudness(sound: np.ndarray) -> str:
    power = float(np.square(sound).mean())
    return f"about {6 * round(10 * np.log10(power) / 6)} dB" if power else "silent"


@cache
def _size(picture: Path) -> str:
    with Image.open(picture) as image:
        return "{} x {}".format(*image.size)


def learned_units(session: Session, folder: Path) -> Iterator[tuple[str, dict[str, str], str]]:
    """The situation in each unit that is learned, the simple cues in it, and the right answer."""
    screen, before, actions, last = None, None, 0, dict.fromkeys(("screen", "result", "action"))
    for k, (unit, sound) in enumerate(zip(session.units, read_audio(session, folder))):
        action, new = unit.reply.action, unit.screen not in (None, screen)
        screen = unit.screen or screen
        if unit.result:
            last["result"] = k
        if unit.learn > 0:
            yield (
                "before the first action" if not before else "later, with a new screen" if new else "later, without a new screen",
                {"last action": _kind(before) if before else "none", "number of actions": _bin(actions), "loudness": _loudness(sound), "size of the screen": _size(folder / screen), "time since the start": _bin(k)}
                | {f"time since the last {what}": _bin(None if at is None else k - at) for what, at in last.items()},
                _kind(action),
            )
        if new:
            last["screen"] = k
        if action:
            last["action"], before, actions = k, action, actions + 1


def habits(session: Session) -> Iterator[tuple[str, int, bool]]:
    """Two questions that only the screen should answer, how far the task is, and the right answer.

    If one answer is right nearly always, or much more often at one point than at the others, a model learns that and doesn't look at the screen.
    """
    screen, actions, result, shown = None, 0, None, False
    for k, unit in enumerate(session.units):
        action = unit.reply.action
        if unit.screen not in (None, screen):
            screen, shown = unit.screen, True
        if unit.result:
            result = k
        if unit.learn > 0 and action and actions:
            yield "finish and not act again, by the number of actions in the task", actions, isinstance(action, Status)
        if unit.learn > 0 and result is not None and not shown:
            yield "go on and not wait, by the units since a result without a new screen", k - result, action is not None
        if action:
            actions = 0 if isinstance(action, Status) else actions + 1
            result, shown = None, False


def report(sessions: Iterable[Session], folder: Path) -> str:
    """The answers in each situation, every cue that leads to a clearly better guess than always giving the most common one, and the habits."""
    tables: dict[str, dict[str, dict[str, Counter]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(Counter)))
    shares: dict[str, dict[int, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for session in sessions:
        for question, number, yes in habits(session):
            shares[question][number][yes] += 1
        for situation, cues, answer in learned_units(session, folder):
            for cue, value in {"": "", **cues}.items():
                tables[situation][cue][value][answer] += 1
    lines = []
    for situation, cues in tables.items():
        answers = cues.pop("")[""]
        units, (usual, right) = answers.total(), answers.most_common(1)[0]
        lines.append(f"{situation}: {units} units, " + ", ".join(f"{answer} {n / units:.0%}" for answer, n in answers.most_common()))
        for cue, values in cues.items():
            better = {value: counts for value, counts in values.items() if counts.total() >= ENOUGH and max(counts.values()) > counts[usual]}
            gain = sum(max(counts.values()) - counts[usual] for counts in better.values())
            if gain >= CLEARLY * units:
                told = ", ".join(f"{value}: {counts.most_common(1)[0][0]} {max(counts.values()) / counts.total():.0%}" for value, counts in better.items())
                lines.append(f"  the {cue} alone raises a guess from {right / units:.0%} to {(right + gain) / units:.0%} ({told})")
    for question, numbers in sorted(shares.items()):
        if told := ", ".join(f"{number}: {counts[True] / counts.total():.0%}" for number, counts in sorted(numbers.items()) if counts.total() >= ENOUGH):
            lines.append(f"{question}: {told}")
    return "\n".join(lines)
