"""Read-only coverage of audited split markers. Unmarked time need not be acoustically quiet."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parents[i] / name) for i, name in ((1, ""), (2, "src"))]

from native_data.batch import GROUPS
from native_data.cues import CUE_TACTICS
from native_data.duplex_dev import TACTICS as DEV_TACTICS
from native_data.episode import RATE, WAIT, dump, require, rows
from native_data.feedback_pairs import TACTICS as FEEDBACK_TACTICS
from native_data.script import TACTICS

TRAIN_ONLY = set(CUE_TACTICS + FEEDBACK_TACTICS).union(*(group.TACTICS for group in GROUPS.values()))


def marker(turn):
    key = turn["key"]
    if key.startswith("cue") and key[3:].isdigit():
        key = "cue"
    if turn["speaker"] == "bystander":
        return "bystander"
    require(turn["speaker"] == "user" and key in ("request", "resume", "change", "cue", "question", "hurry", "takeover",
                                                  "destination", "proposal", "consider", "confirm", "stage", "aside", "stop"),
            "unknown speech marker")
    return "user." + key


def intervals(turns):
    for turn in turns:
        start, end = (round(turn[k] * RATE) for k in ("t0", "t1"))
        require(0 <= start < end, "invalid speech interval")
        yield start, end, marker(turn)


def activity(spans, step):
    """Compare positive input-window overlap with speech continuing across the decision boundary."""
    left, right = (round(step[k] * RATE) for k in ("t0", "t1"))
    require(0 <= left < right, "invalid step interval")
    window, ongoing = set(), set()
    for start, end, name in spans:
        if start < right and end > left:
            window.add(name)
            if end > right:
                ongoing.add(name)
    return "+".join(sorted(window)) or "none", "+".join(sorted(ongoing)) or "none"


def coverage(split):
    groups = defaultdict(Counter)
    sustained = defaultdict(Counter)
    episodes = Counter()
    for root in split.glob("native-*"):
        meta = json.loads((root / "meta.json").read_text())
        episode = json.loads((root / "episode.json").read_text())
        tactic, = meta["tactics"]
        allowed = (tactic in TACTICS or (split.name == "train" and tactic in TRAIN_ONLY)
                   or (split.name == "dev" and tactic in DEV_TACTICS))
        require(meta["split"] == split.name and allowed and episode["success"] is True, "unexpected episode")
        spans = list(intervals(episode["utterances"]))
        takeovers = {event["t"] for event in episode["takeover"]}
        steps = 0
        first = True
        for step in rows(root / "steps.jsonl"):
            target = step["target"]
            kind = "wait" if target == WAIT else "say" if target.startswith("say ") else "command"
            counts = groups[tactic, *activity(spans, step)]
            counts[kind] += 1
            left, right = (round(step[k] * RATE) for k in ("t0", "t1"))
            for name in {name for a, b, name in spans if a <= left and b >= right + (right - left)}:
                inside = sustained[tactic, name]
                inside[kind] += 1
                if kind == "command" and first:
                    inside["first_command"] += 1
            if kind == "command":
                first = False
            if step["t1"] in takeovers:
                require(target == WAIT, "command during manual takeover")
                counts["manual_click_in_wait"] += 1
                takeovers.remove(step["t1"])
            steps += 1
        require(steps and not takeovers, "missing steps or takeover")
        episodes[tactic] += 1
    require(episodes, "empty split")
    return dict(episodes=episodes,
                groups=[dict(tactic=tactic, window=window, ongoing=ongoing, **counts)
                        for (tactic, window, ongoing), counts in sorted(groups.items())],
                sustained=[dict(tactic=tactic, marker=name, **counts)
                           for (tactic, name), counts in sorted(sustained.items())])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", type=Path)
    print(dump(coverage(parser.parse_args().split)), end="")
