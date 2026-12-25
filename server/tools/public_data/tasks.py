"""Reads the recorded tasks of ProCUA-SFT and AgentNet into one plain shape.

A task is a dict with id, origin (what it was built from), start (the id of its starting state), goal, system, apps, size,
store (the shard or archive that holds its images) and steps. A step holds the images seen before and after it and its
parsed actions (None if the recorded code cannot be read).

Only ProCUA-SFT: `still` says that the images before and after a step are the same file, and `say` is the sentence that
names the step.
Only AgentNet: `repeat` marks a second task with the same id, `complaint` a reviewer's note that names a fault, and
`private` a note that asks for privacy. The text that a closed model wrote is left out.
"""

import gzip
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from public_data.actions import Unreadable, read_actions

WORDS = {"DONE": {"kind": "finish", "status": "success"}, "FAIL": {"kind": "finish", "status": "failure"}, "WAIT": {"kind": "wait"}}

PRIVATE = ("privacy", "private")


def parsed(code: str, size: tuple[float, float] = (1, 1)) -> list[dict] | None:
    if code in WORDS:
        return [WORDS[code]]
    try:
        return read_actions(code, size)
    except (Unreadable, KeyError, IndexError, TypeError, AttributeError):
        return None


def procua_screens(shot: str, code: str) -> tuple[str, str | None]:
    """The card of ProCUA-SFT says that a step names the screen before its action, but it names the screen after it.

    Images are numbered in the order they were taken, so the screen before is one lower. DONE and FAIL do nothing and name
    the last screen again.
    """
    if code in ("DONE", "FAIL"):
        return shot, None
    episode, number = shot.removesuffix(".png").split("-")
    return f"{episode}-{int(number) - 1}.png", shot


def procua_task(row: dict, shard: int) -> dict:
    record, images = row["record"], row["images"]
    setup = record["metadata"]["osworld_setup"] or {}
    size = [int(side) for side in record["metadata"]["screen_size"].split("x")]
    steps = []
    for part in record["steps"]:
        for action in part["actions"]:
            made = action["action_generation"]
            before, after = procua_screens(Path(action["screenshot"]).name, made["code"])
            steps.append({
                "image": f"{row['folder']}/{before}", "after": after and f"{row['folder']}/{after}",
                "still": after in images and images.get(before) == images[after],
                "actions": parsed(made["code"], size), "say": made.get("action"),
            })
    return {
        "id": row["folder"], "origin": setup.get("data_source") or setup.get("source"), "start": setup.get("id"),
        "goal": record["goal"], "system": "Ubuntu", "apps": [setup["snapshot"]] if setup else [], "size": size,
        "store": shard, "steps": steps,
    }


def procua_shard(path: Path) -> int:
    import zstandard

    shard = int(path.name[:5])
    out = path.parents[1] / "tasks" / f"{shard:05d}.jsonl.gz"
    with zstandard.open(path, "rt", encoding="utf-8") as lines:
        return write(out, (procua_task(row, shard) for row in map(json.loads, lines) if row["record"]))


def procua(root: Path, jobs: int):
    (root / "tasks").mkdir(exist_ok=True)
    with ProcessPoolExecutor(jobs) as pool:
        print(json.dumps({"tasks": sum(pool.map(procua_shard, sorted((root / "records").glob("*.jsonl.zst"))))}))


def agentnet_tasks(root: Path):
    with open(root / "meta_data_merged.jsonl", encoding="utf-8") as lines:
        about = {row["task_id"]: row for row in map(json.loads, lines)}
    seen = set()
    for store, name in (("ubuntu", "agentnet_ubuntu_5k.jsonl"), ("win_mac", "agentnet_win_mac_18k.jsonl")):
        with open(root / name, encoding="utf-8") as lines:
            for row in map(json.loads, lines):
                meta = about[row["task_id"]]
                note = meta["verify_feedback"]
                later = [step["image"] for step in row["traj"][1:]] + [None]
                yield {
                    "id": row["task_id"], "origin": "annotators", "start": None, "goal": row["instruction"], "system": meta["system"],
                    "apps": meta["applications"] if "applications" in meta else [meta["domains"]],
                    "size": [meta.get("screen_width"), meta.get("screen_height")], "store": store,
                    "repeat": row["task_id"] in seen, "complaint": isinstance(note, dict) and "feedback" in note,
                    "private": any(word in json.dumps(note).lower() for word in PRIVATE),
                    "steps": [{"image": step["image"], "after": after, "actions": parsed(step["value"]["code"])}
                              for step, after in zip(row["traj"], later)],
                }
                seen.add(row["task_id"])


def agentnet(root: Path):
    (root / "tasks").mkdir(exist_ok=True)
    print(json.dumps({"tasks": write(root / "tasks" / "all.jsonl.gz", agentnet_tasks(root))}))


def write(path: Path, tasks) -> int:
    count = 0
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=3) as sink:
        for task in tasks:
            sink.write(json.dumps(task, ensure_ascii=False) + "\n")
            count += 1
    return count


def load(root: Path):
    for path in sorted((root / "tasks").glob("*.jsonl.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as lines:
            yield from map(json.loads, lines)
