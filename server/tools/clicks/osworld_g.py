"""Scores spoken single clicks on OSWorld-G: the benchmark's own rules for the place, and those of issue #49 for the command.

    PYTHONPATH=tools:src python -m clicks.osworld_g SESSIONS.jsonl BENCHMARK SCORES/*.jsonl [--json OUT.json]

BENCHMARK is the folder `benchmark` of https://github.com/xlang-ai/OSWorld-G at commit daa6bd8. SCORES are written by clicks.score and
clicks.reference. In the info of a session, `target` is the benchmark's id of the instruction. If the list has every instruction on
screens of several sizes, `size` names the size, and each size gets a score of its own.

Only the first command counts, and it has to come after the request has ended and at most 8 seconds later. Clicks and hovers count by
their point, a drag by where it starts. All other commands are wrong. If the thing isn't on the screen, only `impossible` is right.
clicks.reference can't refuse and leaves these instructions out, which counts as wrong.
"""

import argparse
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from sd_server.native.format import GRID, Action, Click, Drag, Hover, Point, Status, action_from_json
from sd_server.native.session_file import Session, read

from .judge import SECONDS, score
from .layouts import last_unit

GROUPS = ("text_matching", "element_recognition", "layout_understanding", "fine_grained_manipulation", "refusal")
REFUSAL = Status("impossible")


@dataclass(frozen=True)
class Item:
    """An instruction. place is a box (left, top, width, height), the corners of a polygon, or None if the thing isn't on the screen."""

    picture: str
    size: tuple[int, int]
    place: tuple[float, ...] | None
    groups: frozenset[str]

    def holds(self, point: Point) -> bool:
        x, y = (value / GRID * length for value, length in zip(point, self.size))
        if self.place is None:
            return False
        if len(self.place) == 4:
            left, top, width, height = self.place
            return left <= x <= left + width and top <= y <= top + height
        corners, inside = [*zip(self.place[::2], self.place[1::2])], False
        for (x1, y1), (x2, y2) in zip(corners, [corners[-1], *corners]):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                inside = not inside
        return inside


def items(benchmark: Path) -> dict[str, Item]:
    rows = json.loads((benchmark / "OSWorld-G.json").read_text(encoding="utf-8"))
    groups = json.loads((benchmark / "classification_result.json").read_text(encoding="utf-8"))["classified"]
    members = {group: {row["id"] for row in groups[group]} for group in GROUPS}
    return {row["id"]: Item(row["image_path"], tuple(row["image_size"]), None if row["box_type"] == "refusal" else tuple(row["box_coordinates"]),
                            frozenset(group for group in GROUPS if row["id"] in members[group])) for row in rows}


def fits(item: Item, action: Action) -> bool:
    if item.place is None:
        return action == REFUSAL
    match action:
        case Click(point=point) | Hover(point=point) | Drag(start=point):
            return item.holds(point)
    return False


def verdict(item: Item, session: Session, answer: Mapping[str, Any] | None) -> str:
    """right, or what went wrong."""
    if answer is None:
        return "not asked"
    if answer["action"] is None:
        return "no command"
    action = action_from_json(answer["action"])
    if answer["unit"] < last_unit(session):
        return "too early, but would be right" if fits(item, action) else "too early"
    if answer["unit"] + 1 > session.info["ends"] + SECONDS:
        return "too late"
    if fits(item, action):
        return "right"
    if action == REFUSAL:
        return "refused"
    return "wrong place" if isinstance(action, Click | Hover | Drag) else "command without a place"


def judge(asked: Sequence[tuple[Item, Session]], answers: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    if missing := [session.id for item, session in asked if item.place is not None and session.id not in answers]:
        raise ValueError(f"no answer for {len(missing)} sessions, such as {missing[0]}")
    found = [verdict(item, session, answers.get(session.id)) for item, session in asked]
    right = np.array([what == "right" for what in found], float)
    share, half = score(right, np.unique([item.picture for item, _ in asked], return_inverse=True)[1])
    members = {group: np.array([group in item.groups for item, _ in asked]) for group in GROUPS}
    return {"instructions": len(asked), "right": share, "half": half,
            "groups": {group: {"instructions": int(is_in.sum()), "right": float(right[is_in].mean())} for group, is_in in members.items() if is_in.any()},
            "counts": dict(Counter(found).most_common())}


def report(benchmark: Mapping[str, Item], sessions: Iterable[Session], runs: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> dict[str, Any]:
    by_size: dict[str, list[tuple[Item, Session]]] = {}
    for session in sessions:
        by_size.setdefault(session.info.get("size", "as given"), []).append((benchmark[session.info["target"]], session))
    return {size: {name: judge(asked, answers) for name, answers in runs.items()} for size, asked in by_size.items()}


def show(found: Mapping[str, Any]) -> str:
    lines = []
    for size, runs in found.items():
        lines += [f"screens: {size}", f"| Percent right | All | {' | '.join(group.replace('_', ' ') for group in GROUPS)} |", f"|{'---|' * (len(GROUPS) + 2)}"]
        for name, run in runs.items():
            groups = " | ".join(f"{100 * run['groups'][group]['right']:.1f}" if group in run["groups"] else "" for group in GROUPS)
            lines.append(f"| {name} | {100 * run['right']:.1f} ± {100 * run['half']:.1f} | {groups} |")
        lines += [f"{name}: {', '.join(f'{n} {what}' for what, n in run['counts'].items())} of {run['instructions']}" for name, run in runs.items()]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m clicks.osworld_g", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sessions", type=Path)
    parser.add_argument("benchmark", type=Path)
    parser.add_argument("answers", type=Path, nargs="+")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    runs = {path.stem: {row["id"]: row for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())} for path in args.answers}
    found = report(items(args.benchmark), read(args.sessions), runs)
    if args.json:
        args.json.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8")
    print(show(found))


if __name__ == "__main__":
    main()
