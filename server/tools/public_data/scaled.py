"""Finds AgentNet recordings whose points are off by a factor.

On some computers with a scaled desktop, the recorder took the points and the pictures in different units. Something nearly
always changes where a click was. So a recording is listed if its clicks fit the changes on the screen much better once
all points are multiplied by another factor. In the virtual machines with Ubuntu this doesn't happen.
"""

import json
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from itertools import pairwise, repeat
from pathlib import Path

import numpy as np
from PIL import Image

from public_data.tasks import load

SIZE, CHANGED, LARGE, NEAR = (320, 180), 16, 0.15, 6
FACTORS = (1, 0.5, 4 / 7, 2 / 3, 0.75, 0.8, 1.25, 4 / 3, 1.5, 1.75, 2)
MORE, MOST = 2, 0.7


@lru_cache(2)
def small(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB").resize(SIZE, Image.BOX), dtype=np.int16)


def hits(before: np.ndarray, after: np.ndarray, point: list[float]) -> list[bool] | None:
    """For each factor whether something changed near the point. None if nothing changed, or too much to tell."""
    y, x = np.nonzero(np.abs(before - after).max(axis=2) > CHANGED)
    if not 0 < len(x) < LARGE * SIZE[0] * SIZE[1]:
        return None
    return [factor * max(point) < 1 and bool((np.hypot(x - factor * point[0] * SIZE[0], y - factor * point[1] * SIZE[1]) <= NEAR).any()) for factor in FACTORS]


def factor(task: dict, screens: Path) -> float | None:
    """What the points of the recording have to be multiplied by, if anything."""
    found = []
    for step, following in pairwise(task["steps"]):
        actions = step["actions"] or []
        if len(actions) == 1 and actions[0]["kind"] == "click" and step["image"] != following["image"]:
            before, after = (small(screens / f"{Path(name).stem}.webp") for name in (step["image"], following["image"]))
            found.append(hits(before, after, actions[0]["at"]))
    found = [row for row in found if row]
    counts = [sum(column) for column in zip(*found)] or [0]
    best = max(range(len(counts)), key=counts.__getitem__)
    return FACTORS[best] if counts[best] >= max(counts[0] + MORE, MOST * len(found)) else None


def write(root: Path, folder: Path, jobs: int):
    """Looks at every recording whose pictures `sessions.screens` has put into the folder."""
    there = {path.stem for path in (folder / "screens").iterdir()}
    tasks = [
        task for task in load(root) if task["system"] != "Ubuntu" and not task["repeat"] and all(Path(step["image"]).stem in there for step in task["steps"])
    ]
    with ProcessPoolExecutor(jobs) as pool:
        factors = list(pool.map(factor, tasks, repeat(folder / "screens"), chunksize=16))
    rows = ({"id": task["id"], "factor": round(value, 3)} for task, value in zip(tasks, factors) if value)
    (root / "scaled.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
