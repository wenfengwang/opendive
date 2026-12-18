"""Rejection sampling: keep the executor calls of successful episodes, in the exact form the executor sent them, as training samples.

    PYTHONPATH=tools:src python -I -m route_c.dataset OUT.jsonl RUN_DIR [RUN_DIR ...] [--keep-wrong] [--judge]

A sample is the request body's `messages` as recorded by `collect.Recorder` (system prompt, text history, the user turn with the
picture), with the picture as a path, and `target`: the command lines the executor passed on, joined by newlines, which is what the
history of later calls holds as the assistant turn. Kept are calls of episodes whose checker passed, that ran to the end (not
cancelled, not a draft that new speech replaced) and passed on at least one line. Tasks marked idle (`chatter`) count as successful
only when no acting command was sent. A call whose pointer, key or text command the grader marked `wrong` is dropped unless
`--keep-wrong`. Each sample carries its task's split (`gen.split`): dev tasks are never trained on.

`--hold-families A,B` marks every sample of those task families as split `holdout` (default `gen.HOLDOUT`; `none` for no holdout):
whole families the student never trains on, so agreement on them measures generalization to unseen kinds of task rather than to
new seeds of the same kinds.

`--judge` adds the completeness judge's answers (text-only samples; the cascade asks the same model) from the same episodes.
"""

import argparse
import gzip
import json
import re
from collections import Counter
from pathlib import Path

ACTING = ("computer.click", "computer.text", "computer.type", "computer.press", "computer.hotkey", "computer.scroll", "computer.drag", "computer.release", "computer.move")
VERBS = {"click": ("computer.click",), "double": ("computer.click",), "rclick": ("computer.click",), "type": ("computer.text", "computer.type"),
         "press": ("computer.press",), "hotkey": ("computer.hotkey", "computer.press"), "scroll": ("computer.scroll",), "drag": ("computer.drag",),
         "release": ("computer.release",), "move": ("computer.move",)}
SEED = re.compile(r"^gen_(\d+)_")


def episodes(run: Path) -> list[dict]:
    out = []
    for file in sorted(run.glob("episodes_*.jsonl")):
        for line in file.read_text().splitlines():
            if line.strip():
                out.append(json.loads(line))
    return out


def calls(run: Path, task: str, rep: int) -> list[dict]:
    path = run / "calls" / f"{task}_{rep}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def grades(commands: list[dict], lines: list[list]) -> list[str]:
    """The grade of the command each line became: commands of the same kind, in order, that reached the client after the line was written."""
    out, used = [], set()
    for text, written in lines:
        verb = text.split()[0].lower() if text.split() else ""
        kinds = VERBS.get(verb)
        if not kinds:
            continue
        for i, c in enumerate(commands):
            if i in used or c["command"]["type"] not in kinds or c["received"] < written - 0.05 or c["received"] > written + 5:
                continue
            used.add(i)
            out.append(c["grade"])
            break
    return out


def history(run: Path, task: str, rep: int) -> list:
    path = run / "history" / f"{task}_{rep}.json.gz"
    if not path.exists():
        return []
    with gzip.open(path, "rt") as f:
        return json.load(f)


def target_rect(snapshots: list, at: float, target: str) -> list[int] | None:
    """The screen rectangle the first pointer command of `target` falls in, in the world state current at `at`."""
    m = re.match(r"^(?:click|double|rclick|move|drag)\s+(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", target)
    if not m:
        return None
    x, y = float(m.group(1)) / 1000 * 1280, float(m.group(2)) / 1000 * 720
    rects = None
    for t, _, _, r in snapshots:
        if t <= at:
            rects = r
        else:
            break
    if not rects:
        return None
    hits = [box for box in rects.values() if box[0] <= x <= box[2] and box[1] <= y <= box[3]]
    return min(hits, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])) if hits else None


def idle_ok(row: dict) -> bool:
    return not any(c["command"]["type"] in ACTING for c in row["commands"])


def split_of(task: str, family: str | None = None, hold: frozenset[str] = frozenset()) -> str:
    from .gen import split

    m = SEED.match(task)
    if not m:
        return "other"
    return "holdout" if family in hold else split(int(m.group(1)))


def build(runs: list[Path], keep_wrong: bool = False, judge: bool = False, hold: frozenset[str] = frozenset()) -> tuple[list[dict], Counter]:
    samples: list[dict] = []
    stats: Counter = Counter()
    seen_judge: set[tuple[str, str]] = set()
    for run in runs:
        for row in episodes(run):
            stats["episodes"] += 1
            ok = row["success"] and (row["spec"] != "chatter" or idle_ok(row))
            if not ok:
                continue
            stats["successful"] += 1
            stats[f"family:{row['spec']}"] += 1
            snapshots = history(run, row["task"], row["rep"])
            for n, call in enumerate(calls(run, row["task"], row["rep"])):
                if call["kind"] == "judge":
                    answer = (call.get("answer") or "").strip().lower()
                    key = (call["prompt"], call["said"])
                    if judge and not call["cancelled"] and answer in ("complete", "unfinished") and key not in seen_judge:
                        seen_judge.add(key)
                        samples.append({"id": f"{row['task']}_{row['rep']}_j{n}", "kind": "judge", "task": row["task"], "split": split_of(row["task"], row["spec"], hold),
                                        "messages": [{"role": "system", "content": call["prompt"]}, {"role": "user", "content": call["said"]}], "target": answer})
                        stats["judge"] += 1
                    continue
                stats["calls"] += 1
                if call["cancelled"] or not call["completed"]:
                    stats["drop:cancelled"] += 1
                    continue
                if not call["lines"]:
                    stats["drop:no_lines"] += 1
                    continue
                if not keep_wrong and "wrong" in grades(row["commands"], call["lines"]):
                    stats["drop:wrong"] += 1
                    continue
                messages = []
                for m in call["body"]["messages"]:
                    if isinstance(m["content"], list):
                        parts = []
                        for part in m["content"]:
                            if part.get("type") == "image_url":
                                parts.append({"type": "image", "image": str((run / "img" / part["image_url"]["url"].removeprefix("file:")).resolve())})
                            else:
                                parts.append(part)
                        messages.append({"role": m["role"], "content": parts})
                    else:
                        messages.append(m)
                target = "\n".join(text.rstrip("\n") for text, _ in call["lines"])
                samples.append({"id": f"{row['task']}_{row['rep']}_{n}", "kind": "exec", "task": row["task"], "family": row["spec"], "lang": row["lang"],
                                "split": split_of(row["task"], row["spec"], hold), "messages": messages, "target": target,
                                "first_verb": target.split()[0].lower(), "request": call["body"].get("max_tokens"),
                                "target_rect": target_rect(snapshots, call["started"], target)})
                stats["kept"] += 1
                stats[f"verb:{target.split()[0].lower()}"] += 1
    return samples, stats


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("out")
    p.add_argument("runs", nargs="+")
    p.add_argument("--keep-wrong", action="store_true")
    p.add_argument("--judge", action="store_true")
    p.add_argument("--hold-families", default=None)
    args = p.parse_args()
    from .gen import HOLDOUT

    names = HOLDOUT if args.hold_families is None else tuple(f for f in args.hold_families.split(",") if f and f != "none")
    samples, stats = build([Path(r) for r in args.runs], args.keep_wrong, args.judge, frozenset(names))
    out = Path(args.out)
    with out.open("w") as f:
        for s in samples:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
    by_split = Counter(s["split"] for s in samples)
    print(json.dumps({"samples": len(samples), "by_split": by_split, **dict(sorted(stats.items()))}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
