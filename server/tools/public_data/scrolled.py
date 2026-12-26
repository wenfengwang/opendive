"""Measures how far the screen moved in the recorded scrolls of AgentNet.

The recorder for Windows and macOS logs a scroll in a unit that isn't known, and more than half of them as exactly 10. The
pictures before and after tell more. Every small piece of the screen that changed votes for the distance at which it is found
again in the picture before. If most of the pieces that moved agree, the screen was scrolled by this distance.
"""

import json
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path

import numpy as np
from PIL import Image

from public_data.actions import joined
from public_data.tasks import load

SQUEEZE, TALL, WIDE, STEP = 4, 20, 32, 16
TEXTURE, CHANGED, FAINT = 6, 3, 3
ALIKE, BETTER, NEAR, STILL = 0.85, 0.1, 3, 2
MOVED, VOTES, AGREED, FOUND = 0.03, 60, 0.5, 0.3


def grey(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        return np.asarray(image.convert("L").resize((image.width // SQUEEZE, image.height), Image.BOX), dtype=np.float32)


def pieces(values: np.ndarray) -> np.ndarray:
    """The sum over every piece of TALL rows and WIDE columns. A piece starts at every row and at every STEP-th column."""
    rows = np.cumsum(np.pad(values, ((1, 0), (0, 0))), axis=0, dtype=np.float64)
    columns = np.cumsum(np.pad(rows[TALL:] - rows[:-TALL], ((0, 0), (1, 0))), axis=1)
    return columns[:, WIDE::STEP] - columns[:, :-WIDE:STEP]


def around(rows: np.ndarray, columns: np.ndarray, shape: tuple[int, int]) -> list[float]:
    """The box around these pieces as shares of the screen: left, top, right, bottom. A few pieces far away don't count."""
    (left, right), (top, bottom) = (np.quantile(values, (0.02, 0.98)) for values in (columns * STEP, rows))
    return [round(float(value), 3) for value in (left / shape[1], top / shape[0], (right + WIDE) / shape[1], (bottom + TALL) / shape[0])]


def measure(before: np.ndarray, after: np.ndarray) -> dict:
    """Counts the pieces that changed without standing still, those that vote, and those that agree on the distance `by`.

    The distance is in heights of the screen, and positive if the screen was scrolled down. `changes` is the box around what changed, and
    `area` the box around what moved by this distance.
    """
    size, height = TALL * WIDE, len(after)
    sums = pieces(before), pieces(after)
    spread = [pieces(picture * picture) - total * total / size for picture, total in zip((before, after), sums)]
    changed = (spread[1] > TEXTURE**2 * size) & (pieces(np.abs(before - after)) > CHANGED * size)
    best = np.full(changed.shape, -1.0)
    second, where = best.copy(), np.zeros(changed.shape, int)
    for shift in range(2 * TALL - height, height - 2 * TALL + 1):
        first, last = max(0, -shift), min(len(changed), len(changed) - shift)
        here, there = slice(first, last), slice(first + shift, last + shift)
        both = pieces(after[first : last + TALL - 1] * before[first + shift : last + shift + TALL - 1]) - sums[1][here] * sums[0][there] / size
        alike = both / np.sqrt(np.maximum(spread[0][there], FAINT**2 * size) * np.maximum(spread[1][here], FAINT**2 * size))
        far, better = np.abs(where[here] - shift) > NEAR, alike > best[here]
        second[here] = np.where(far, np.where(better, best[here], np.maximum(second[here], alike)), second[here])
        where[here], best[here] = np.where(better, shift, where[here]), np.maximum(best[here], alike)
    voting = changed & (best > ALIKE) & (best - second > BETTER)
    changed &= ~(voting & (np.abs(where) <= STILL))
    voting &= changed
    found = {"pieces": changed.size, "changed": int(changed.sum()), "voters": int(voting.sum()), "votes": 0}
    if found["changed"]:
        found["changes"] = around(*np.nonzero(changed), after.shape)
    if found["voters"]:
        shifts, counts = np.unique(where[voting], return_counts=True)
        near = [counts[np.abs(shifts - shift) <= 1].sum() for shift in shifts]
        agreed = voting & (np.abs(where - shifts[np.argmax(near)]) <= 1)
        rows, columns = np.nonzero(agreed)
        area = around(np.concatenate((rows, rows + where[agreed])), np.concatenate((columns, columns)), after.shape)
        found |= {"votes": len(rows), "by": round(float(where[agreed].mean()) / height, 4), "area": area}
    return found


def look(step: dict, following: dict, screens: Path) -> dict | None:
    before, after = (grey(screens / f"{Path(name).stem}.webp") for name in (step["image"], following["image"]))
    return measure(before, after) if before.shape == after.shape else None


def moved(found: dict) -> bool:
    return found["changed"] >= MOVED * found["pieces"]


def distance(found: dict) -> float | None:
    """How far the screen was scrolled, or None if the pictures don't tell.

    Of what changed, only the part that was already visible before can be found again.
    """
    if found["votes"] < max(VOTES, AGREED * found["voters"]):
        return None
    visible = 1 - abs(found["by"]) / (found["changes"][3] - found["changes"][1])
    return found["by"] if found["votes"] >= FOUND * max(visible, 0.1) * found["changed"] else None


def upright(actions: list[dict]) -> bool:
    """Whether all that was done is one scroll up or down."""
    return len(actions) == 1 and actions[0]["kind"] == "scroll" and not actions[0]["dx"]


def write(root: Path, folder: Path, jobs: int):
    """Looks at every scroll in the recordings whose pictures `sessions.screens` has put into the folder."""
    there = {path.stem for path in (folder / "screens").iterdir()}
    steps = [
        (task["id"], number, step, following)
        for task in load(root) if not task["repeat"]
        for number, (step, following) in enumerate(zip(task["steps"], task["steps"][1:]))
        if upright(joined(step["actions"] or [])) and {Path(step["image"]).stem, Path(following["image"]).stem} <= there
    ]
    names, numbers, before, after = zip(*steps)
    with ProcessPoolExecutor(jobs) as pool:
        found = list(pool.map(look, before, after, repeat(folder / "screens"), chunksize=4))
    rows = ({"id": name, "step": number} | row for name, number, row in zip(names, numbers, found) if row)
    (root / "scrolled.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def read(root: Path) -> dict[tuple[str, int], dict]:
    with open(root / "scrolled.jsonl", encoding="utf-8") as lines:
        return {(row["id"], row["step"]): row for row in map(json.loads, lines)}
