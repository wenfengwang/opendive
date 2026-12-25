"""Turns verdicts into error rates with 95% Wilson intervals, by the rules in docs/research/public-data.md."""

import json
import math
from collections import Counter
from pathlib import Path

from public_data import boxes, rules
from public_data.actions import label
from public_data.sample import TYPES

ERRORS = {"wrong target", "wrong step", "wrong screen"}
BOX_ERRORS = {"wrong", "vague"}


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in open(path, encoding="utf-8")]


def wilson(hits: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if not total:
        return 0.0, 1.0
    share, scale = hits / total, 1 + z * z / total
    centre = (share + z * z / (2 * total)) / scale
    half = z * math.sqrt(share * (1 - share) / total + z * z / (4 * total * total)) / scale
    return max(0.0, centre - half), min(1.0, centre + half)


def rate(verdicts: list[str], bad: set[str]) -> str:
    judged = [verdict for verdict in verdicts if verdict != "can't tell"]
    hits = sum(verdict in bad for verdict in judged)
    low, high = wilson(hits, len(judged))
    return f"{hits}/{len(judged)} = {hits / max(1, len(judged)):.1%} ({low:.1%} to {high:.1%})"


def join(source: str, root: Path, sample: Path, verdicts: Path) -> list[dict]:
    """Adds to each verdict what was judged, why it was drawn and why the rules would not learn it, but no text of the dataset."""
    judged = rows(verdicts)
    if "whole" in verdicts.name:
        tasks = {task["n"]: task["id"] for task in rows(sample / "whole.jsonl")}
        return [{"n": row["n"], "task": tasks[row["n"]]} | row for row in judged]
    items = {item["n"]: item for item in rows(sample / "items.jsonl")}
    if source == "osatlas":
        screens = {part: boxes.screens(root / boxes.PARTS[part]) for part in {item["part"] for item in items.values()}}
        return [box_row(items[row["n"]], screens) | row for row in judged]
    why = {row["n"]: row["why"] for row in rows(sample / "key.jsonl")}
    names = {item["task"] for item in items.values()}
    reasons = {task["id"]: found for task, found in rules.kept(source, root, judged=True) if task["id"] in names}
    return [step_row(items[row["n"]], why[row["n"]], reasons) | row for row in judged]


def step_row(item: dict, why: str, reasons: dict[str, list[str | None]]) -> dict:
    reason = reasons[item["task"]][item["step"]] if item["task"] in reasons else "task left out"
    kinds = sorted({label(action) for action in item["actions"]})
    return {"n": item["n"], "why": why, "task": item["task"], "step": item["step"], "image": item["image"], "kinds": kinds, "not learned": reason}


def box_row(item: dict, screens: dict[str, dict]) -> dict:
    legible = boxes.legible(screens[item["part"]][item["image"]])
    return {"n": item["n"], "part": item["part"], "image": item["image"], "legible": (item["text"], item["box"]) in legible}


def steps(judged: list[dict]) -> list[str]:
    real, planted = [[row for row in judged if row["why"].startswith("planted") == wanted] for wanted in (False, True)]
    random = [row for row in real if row["why"] == "random"]
    groups = {
        "random steps": random,
        "random steps, without those that invent data": [row for row in random if not row["note"].startswith("invents data")],
        "random steps that the rules keep": [row for row in random if not row["not learned"]],
    }
    groups |= {f"{kind}, with the extra steps": [row for row in real if labels & set(row["kinds"])] for kind, labels in TYPES.items()}
    lines = []
    for field in ("verdict", "recorded"):
        if field not in judged[0]:
            continue
        lines += [f"[{field}] errors, {name}: {rate([row[field] for row in group], ERRORS)}" for name, group in groups.items() if group]
        if random:
            lines.append(f"[{field}] needless, random steps: {rate([row[field] for row in random], {'needless'})}")
        if planted:
            lines.append(f"[{field}] planted errors caught: {sum(row[field] in ERRORS for row in planted)} of {len(planted)}")
        lines.append(f"[{field}] all verdicts: {dict(Counter(row[field] for row in random or real).most_common())}")
    return lines


def whole(judged: list[dict]) -> list[str]:
    reached = [row["verdict"] == "goal reached" for row in judged]
    open_to_doubt = [row["note"].startswith("borderline") for row in judged]
    counts = {
        "goal reached": sum(reached),
        "goal reached, strict": sum(good and not doubt for good, doubt in zip(reached, open_to_doubt)),
        "goal reached, lenient": sum(good or doubt for good, doubt in zip(reached, open_to_doubt)),
    }
    return [f"{name}: {count} of {len(judged)} ({wilson(count, len(judged))[0]:.1%} to {wilson(count, len(judged))[1]:.1%})" for name, count in counts.items()]


def places(judged: list[dict]) -> list[str]:
    parts = {"all": judged}
    for row in judged:
        parts.setdefault(row["part"], []).append(row)
        if row["legible"]:
            parts.setdefault(f"{row['part']}, legible only", []).append(row)
    return [f"{part}: {rate([row['verdict'] for row in found], BOX_ERRORS)} {dict(Counter(row['verdict'] for row in found))}" for part, found in parts.items()]


def report(path: Path) -> list[str]:
    judged = rows(path)
    if "part" in judged[0]:
        return places(judged)
    return steps(judged) if "why" in judged[0] else whole(judged)
