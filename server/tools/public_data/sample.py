"""Draws the steps and tasks to judge. The same seed always gives the same items in the same order.

`items.jsonl` is what the judge sees. `key.jsonl` says why each item was drawn and which ones carry a planted error, and
stays closed until every verdict is in.
"""

import hashlib
import json
from pathlib import Path

from public_data import rules
from public_data.actions import label, points
from public_data.tasks import load

RANDOM, PER_TYPE, PLANTED, WHOLE = 100, 25, 12, 20
TYPES = {"drag": {"drag"}, "scroll": {"scroll", "sideways scroll"}, "shortcut": {"shortcut"}}


def rank(name: str, seed: int) -> str:
    return hashlib.sha256(f"{seed}/{name}".encode()).hexdigest()


def allowed(task: dict) -> bool:
    return bool(task["steps"]) and task["origin"] not in (None, "osworld") and not task.get("private") and not task.get("repeat")


def draw(tasks, seed: int) -> tuple[list[tuple[str, int, str]], list[str]]:
    steps, whole = [], []
    for task in filter(allowed, tasks):
        whole.append((rank(f"task/{task['id']}", seed), task["id"]))
        for index, step in enumerate(task["steps"]):
            if step["actions"]:
                steps.append((rank(f"step/{task['id']}/{index}", seed), task["id"], index, sorted({label(action) for action in step["actions"]})))
    steps.sort()
    used, drawn = set(), []
    kinds = {}

    def take(count: int, why: str, fits=lambda labels: True):
        for _, name, index, labels in steps:
            if count <= 0:
                return
            if name not in used and fits(labels):
                used.add(name)
                drawn.append((name, index, why))
                kinds[name] = labels
                count -= 1

    take(RANDOM, "random")
    for kind, labels in TYPES.items():
        already = sum(bool(labels & set(found)) for found in kinds.values())
        take(PER_TYPE - already, kind, lambda found: bool(labels & set(found)))
    take(PLANTED // 2, "planted point", lambda found: bool({"click", "double click", "right click", "drag"} & set(found)))
    take(PLANTED - PLANTED // 2, "planted step")
    return drawn, [name for _, name in sorted(whole)[:WHOLE]]


def plant(task: dict, index: int, why: str, seed: int) -> dict:
    """Gives a step the point, or the whole command, of another step of its task."""
    step, others = task["steps"][index], [other for at, other in enumerate(task["steps"]) if at != index and other["actions"]]
    others.sort(key=lambda other: rank(f"plant/{other['image']}", seed))
    if why == "planted point":
        old = points(step)[-1]
        for other in others:
            for new in points(other):
                if max(abs(new[0] - old[0]), abs(new[1] - old[1])) > 0.05:
                    moved = [{key: new if key in ("at", "to") and value else value for key, value in action.items()} for action in step["actions"]]
                    return step | {"actions": moved}
    for other in others:
        if other["actions"] != step["actions"]:
            return step | {"actions": other["actions"], "say": other.get("say")}
    raise ValueError(f"nothing to plant in {task['id']}")


def draw_again(first: Path, root: Path, seed: int) -> list[tuple[str, int, str]]:
    """New shortcuts that the rules keep, from tasks that are not in the first sample."""
    seen = {json.loads(line)[key] for name, key in (("items", "task"), ("whole", "id")) for line in open(first / f"{name}.jsonl", encoding="utf-8")}
    steps = [
        (rank(f"step/{task['id']}/{index}", seed), task["id"], index)
        for task, reasons in rules.kept("agentnet", root, judged=True) if task["id"] not in seen
        for index, (step, reason) in enumerate(zip(task["steps"], reasons)) if not reason and label(step["actions"][0]) == "shortcut"
    ]
    one_per_task = {name: (name, index, "shortcut") for _, name, index in sorted(steps, reverse=True)}
    return sorted(one_per_task.values(), key=lambda item: rank(f"step/{item[0]}/{item[1]}", seed))[:PER_TYPE]


def write(root: Path, out: Path, seed: int, first: Path | None = None):
    drawn, whole = (draw_again(first, root, seed), []) if first else draw(load(root), seed)
    wanted = {name for name, _, _ in drawn} | set(whole)
    tasks = {task["id"]: task for task in load(root) if task["id"] in wanted and not task.get("repeat")}
    out.mkdir(parents=True, exist_ok=True)
    drawn.sort(key=lambda item: rank(f"order/{item[0]}/{item[1]}", seed))
    with open(out / "items.jsonl", "w", encoding="utf-8") as items, open(out / "key.jsonl", "w", encoding="utf-8") as key:
        for number, (name, index, why) in enumerate(drawn, 1):
            task = tasks[name]
            step = plant(task, index, why, seed) if why.startswith("planted") else task["steps"][index]
            earlier = [{"actions": past["actions"], "say": past.get("say")} for past in task["steps"][max(0, index - 5) : index]]
            row = {"n": number, "task": name, "step": index, "of": len(task["steps"]), "goal": task["goal"], "apps": task["apps"], "size": task["size"], "store": task["store"]}
            items.write(json.dumps(row | {"earlier": earlier, "actions": step["actions"], "say": step.get("say"), "image": step["image"], "after": step["after"]}, ensure_ascii=False) + "\n")
            key.write(json.dumps({"n": number, "why": why}) + "\n")
    with open(out / "whole.jsonl", "w", encoding="utf-8") as sink:
        for number, name in enumerate(whole, 1):
            sink.write(json.dumps({"n": number} | tasks[name], ensure_ascii=False) + "\n")


def images(out: Path) -> dict[str | int, set[str]]:
    """Names every image the drawn steps and tasks need, by the archive that holds it."""
    wanted = {}
    for line in open(out / "items.jsonl", encoding="utf-8"):
        item = json.loads(line)
        wanted.setdefault(item["store"], set()).update(name for name in (item["image"], item["after"]) if name)
    for line in open(out / "whole.jsonl", encoding="utf-8"):
        task = json.loads(line)
        wanted.setdefault(task["store"], set()).update(step[key] for step in task["steps"] for key in ("image", "after") if step[key])
    return wanted
