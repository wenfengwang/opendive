"""Check selected native candidates for mandatory typed text crossing the development boundary, before speech."""

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parents[i] / name) for i, name in ((1, ""), (2, "src"))]

from closed_loop.policy import command_line
from closed_loop.tasks import Obs, Type
from native_data.batch import TRAIN_PAIRS
from native_data.episode import dump, parse, require
from native_data.isolation import Boundary, Excluded
from native_data.partition import MODES, outside, planned_texts, scene_for
from native_data.script import SCREEN, Scenario
from route_c import gen


DEV = ("dev", "duplex_dev")
TRAIN = tuple(mode for mode in MODES if mode not in DEV) + tuple(TRAIN_PAIRS)


def _mandatory(scene: Scenario) -> set[str] | None:
    """Only successful normal runs from the generated initial state. None means not proven, not an empty command set."""
    task = scene.generated
    if task is None or scene.grants or scene.variant or scene.ask:
        return None
    goals = [g for stage in task.stages for g in stage]
    if any(isinstance(g, gen.Open) and g.search for g in goals):
        return None
    fields = [g for g in goals if isinstance(g, gen.Val) and g.kind == "input"]
    if not fields:
        return set()
    if task.family not in ("form1", "form2", "form3", "code") or task.cue:
        return None
    if scene.tactic not in ("plain", "pause_mid", "code_switch", "bystander", "hurry", "silent_after_done"):
        return None
    widgets = {i.get("id"): i for block in task.spec.get("blocks", ()) for i in block["items"] if i.get("type") == "input"}
    result = set()
    for g in fields:
        if task.init.get(g.id) != "" or widgets.get(g.id, {}).get("value") != "" or task.path.get(g.id):
            return None
        obs = Obs({"values": task.init, "focus": g.id, "ready": True}, {})
        actions = gen.goal_actions(task, g, obs)
        if gen.satisfied(g, obs) or len(actions) != 1 or not isinstance(actions[0], Type):
            return None
        cmd = parse(command_line(actions[0], obs, random.Random(0), 0.), SCREEN)
        if cmd.get("text") != g.want:
            return None
        result.add(cmd["text"])
    return result


def preflight(selected: dict[str, list[int]], boundary: Boundary) -> dict:
    """Hold development fixed. Check both directions of typed-vs-planned text, never infer text from the seed alone."""
    require(isinstance(selected, dict) and selected.keys() <= set(DEV + TRAIN), "invalid candidate modes")
    require(any(selected.get(m) for m in DEV) and any(selected.get(m) for m in TRAIN), "need development and training")
    seen, unknown = set(), Counter()

    def candidates(modes):
        for mode in modes:
            seeds = selected.get(mode, [])
            require(isinstance(seeds, list), "expected selected seeds")
            for seed in seeds:
                require(type(seed) is int and seed >= 0 and seed not in seen, "invalid or duplicate seed")
                seen.add(seed)
                scene = scene_for(mode, seed, boundary)
                lines, typed = planned_texts(mode, scene), _mandatory(scene)
                if typed is None:
                    unknown[mode] += 1
                    typed = set()
                for text in lines | typed:
                    boundary.text(text)
                yield mode, seed, lines, typed

    dev_lines, dev_typed = set(), set()
    for _, _, lines, typed in candidates(DEV):
        dev_lines.update(lines)
        dev_typed.update(typed)
    all_dev, typed_dev = outside(dev_lines | dev_typed), outside(dev_typed)
    conflicts = []
    for mode, seed, lines, typed in candidates(TRAIN):
        try:
            for text in typed:
                all_dev.text(text)
            for text in lines:
                typed_dev.text(text)
        except Excluded:
            conflicts.append(dict(mode=mode, seed=seed))
    return dict(conflicts=conflicts, unknown=unknown)


def _unique_modes(pairs):
    selected = dict(pairs)
    require(len(selected) == len(pairs), "duplicate candidate mode")
    return selected


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--exclude", type=Path, required=True)
    args = p.parse_args()
    if not args.exclude.is_file():
        p.error("use a frozen exclusion manifest")
    try:
        result = preflight(json.load(sys.stdin, object_pairs_hook=_unique_modes), Boundary.load(args.exclude))
    except (ValueError, KeyError, TypeError, OSError):
        p.error("invalid selection, excluded candidate or invalid manifest")
    print(dump(result), end="")
    return int(bool(result["conflicts"]))


if __name__ == "__main__":
    sys.exit(main())
