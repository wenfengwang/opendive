"""Keeps what an open vision model finds on the screens of the chosen AgentNet recordings, for osworld_shown.py and captchas.py.

`sessions` and `talks` only use a recording if the model has looked at all of its screens and found nothing.
"""

import json
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path

from PIL import Image

from public_data import open_model
from public_data.tasks import load

WIDTH = 1280


def ask(path: Path, url: str, text: str, shape: dict, priority: int) -> dict:
    with Image.open(path) as opened:
        image = opened.convert("RGB")
    image.thumbnail((WIDTH, image.height), Image.LANCZOS)
    return open_model.ask(url, [image], text, shape, priority=priority)[0]


def write(table: Path, look: Callable[[Path, str, int], str], root: Path, folder: Path, chosen: Iterable[Path], url: str, priority: int, jobs: int):
    """Adds the words that `look` returns for every screen of the tasks in the lists `chosen` whose pictures `sessions.screens` has put into the
    folder. Goes on where it stopped.
    """
    known = read(table) if table.exists() else {}
    names = {json.loads(line)["id"] for path in chosen for line in open(path, encoding="utf-8")}
    wanted = {Path(step["image"]).stem for task in load(root) if task["id"] in names for step in task["steps"]}
    paths = [path for name in sorted(wanted - known.keys()) if (path := folder / "screens" / f"{name}.webp").exists()]
    with ThreadPoolExecutor(jobs) as pool, open(table, "a", 1, encoding="utf-8") as rows:
        for path, words in zip(paths, pool.map(look, paths, repeat(url), repeat(priority))):
            rows.write(json.dumps({"image": path.stem, "words": words}, ensure_ascii=False) + "\n")


def read(table: Path) -> dict[str, str]:
    with open(table, encoding="utf-8") as lines:
        return {row["image"]: row["words"] for row in map(json.loads, lines)}


def clear(task: dict, found: dict[str, str]) -> bool:
    """Whether the model has looked at every screen of the task and found nothing."""
    return all(found.get(Path(step["image"]).stem) == "" for step in task["steps"])
