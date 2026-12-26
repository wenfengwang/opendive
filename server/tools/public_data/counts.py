"""Counts what is used and what is not, and writes the lists of tasks that are left out."""

import json
import re
from collections import Counter
from pathlib import Path
from statistics import quantiles

from public_data import boxes, recorder, rules
from public_data.actions import label
from public_data.tasks import load

COMMON = 20
WRITING = {"Japanese": "[\u3040-\u30ff]", "Korean": "[\uac00-\ud7af]", "Chinese": "[\u3400-\u9fff]", "Cyrillic": "[\u0400-\u04ff]", "Arabic": "[\u0600-\u06ff]", "Latin letters": "[A-Za-z]"}
ENGLISH = set("a an and are as at by for from i in into is it my new of on open or that the then this to use with you your".split())


def writing(text: str) -> str:
    return next((name for name, letters in WRITING.items() if re.search(letters, text)), "no letters")


def language(text: str) -> str:
    """Latin letters count as English if a very common English word is among them."""
    name = writing(text)
    if name == "Latin letters" and ENGLISH & set(re.findall(r"[a-z]+", text.lower())):
        return "English"
    return name


def ordered(counts: Counter) -> dict:
    return dict(sorted(counts.items(), key=lambda pair: (-pair[1], str(pair[0]))))


def common(counts: Counter) -> dict:
    """Leaves out rare names, some of which appear in a single task."""
    rare = [count for count in counts.values() if count < COMMON]
    return ordered(Counter({name: count for name, count in counts.items() if count >= COMMON})) | ({f"{len(rare)} rarer names": sum(rare)} if rare else {})


def tally(source: str, root: Path) -> dict:
    systems, apps, languages, typed, unused, lengths = Counter(), Counter(), Counter(), Counter(), Counter(), []
    learned, statuses = {}, Counter()
    for task, reasons in rules.kept(source, root):
        systems[task["system"]] += 1
        apps.update(task["apps"] or ["no name given"])
        languages[language(task["goal"])] += 1
        lengths.append(len(task["steps"]))
        unused.update(filter(None, reasons))
        for step, reason in zip(task["steps"], reasons):
            if not reason:
                action = step["actions"][0]
                learned.setdefault(task["system"], Counter())[label(action)] += 1
                if action["kind"] == "type":
                    typed[writing(action["text"])] += 1
                if action["kind"] == "finish":
                    statuses[action["status"]] += 1
    return {
        "tasks used": sum(systems.values()), "by system": ordered(systems), "by application": common(apps), "by language of the goal": ordered(languages),
        "steps per task, deciles": [round(length) for length in quantiles(lengths, n=10)],
        "steps": sum(lengths), "steps not learned": ordered(unused), "steps learned": sum(map(Counter.total, learned.values())),
        "steps learned by action": {system: ordered(found) for system, found in sorted(learned.items())},
        "learned text by writing system": ordered(typed), "learned finishes": ordered(statuses),
    }


def procua(root: Path) -> dict:
    left_out, starts, listed, tasks = Counter(), Counter(), {}, 0
    for task in load(root):
        tasks += 1
        if reason := rules.procua_task(task):
            left_out[reason] += 1
            if task["origin"] == "osworld":
                starts[task["start"]] += 1
            else:
                listed.setdefault(reason, []).append(task["id"])
    save("procua_left_out.json", {"OSWorld tasks and how many trajectories were built from each": dict(sorted(starts.items())), **listed})
    return {"tasks": tasks, "tasks left out": ordered(left_out)} | tally("procua", root)


def by_id(path: Path) -> dict[str, dict]:
    with open(path, encoding="utf-8") as lines:
        return {row["id"]: row for row in map(json.loads, lines)}


def agentnet(root: Path) -> dict:
    close, scaled = by_id(root / "overlap.jsonl"), by_id(root / "scaled.jsonl")
    left_out, listed, tasks, judged, faulty, windows = Counter(), [], 0, rules.judged_ids(), rules.faulty_ids(), recorder.read(root)
    for task in load(root):
        tasks += 1
        if task["repeat"]:
            left_out["second copy of a task"] += 1
            continue
        near, last = close[task["id"]], Path(task["steps"][-1]["image"]).stem if task["steps"] else None
        if reason := rules.agentnet_task(task, near["meaning"], near["words"], judged, scaled.keys(), windows.get(last), faulty):
            left_out[reason] += 1
            listed.append((task["id"], reason, f"{near['meaning']:.3f}", near["closest"], f"{near['words']:.3f}", near["closest in words"]))
    head = ("id", "reason", "meaning score", "closest OSWorld task", "word score", "closest OSWorld task")
    (rules.LISTS / "agentnet_left_out.tsv").write_text("".join("\t".join(row) + "\n" for row in [head, *sorted(listed)]), encoding="utf-8")
    doubtful = Counter(f"{system} {'+'.join(sorted(keys))}" for system, keys in rules.shift_lost(load(root)))
    return {"tasks": tasks, "tasks left out": ordered(left_out)} | tally("agentnet", root) | {"shortcuts that may lack Shift": sorted(doubtful)}


def osatlas(root: Path) -> dict:
    counts = {}
    for part, path in boxes.PARTS.items():
        found = boxes.screens(root / path)
        texts = [text for elements in found.values() for text, _ in boxes.usable(elements)]
        used = boxes.USED.get(part, lambda elements: [])
        counts[part] = {
            "images": len(found), "whole screens they were cut from": len(set(map(boxes.whole, found))), "boxes": sum(map(len, found.values())),
            "usable boxes": len(texts), "legible boxes": sum(len(boxes.legible(elements)) for elements in found.values()),
            "boxes used": sum(len(used(elements)) for elements in found.values()),
            "usable text by writing system": ordered(Counter(map(writing, texts))),
        }
    return counts


def save(name: str, value: dict):
    (rules.LISTS / name).write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def write(source: str, root: Path):
    save(f"{source}_counts.json", {"procua": procua, "agentnet": agentnet, "osatlas": osatlas}[source](root))
