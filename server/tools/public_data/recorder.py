"""Finds the window of the program that AgentNet was recorded with, with an open vision model.

Annotators opened it in the middle of some recordings. It can also still cover the first screen, or already the last one.
"""

import json
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path

from PIL import Image

from public_data import open_model
from public_data.tasks import load

WIDTH = 960
ASK = """This is a picture of a computer screen. Is a window of the program "AgentNet Tool" (AgentNet annotator) open on it? It is a recording tool, its window says "AgentNet Tool: Scaling Multimodal Computer Agent Data to 1M+ Trajectories" or has a button such as "Start Recording" or "Stop Recording". An icon of it in the task bar or dock, or its name in a menu bar, does not count. Answer in JSON: "tool" is "no", "small" if it is only a small preview or a small part of the screen, "behind" if another window lies in front of most of it, or "large" if it is the window in front and covers a large part of the screen."""
SHAPE = {"type": "object", "required": ["tool"], "additionalProperties": False, "properties": {"tool": {"enum": ["no", "small", "behind", "large"]}}}


def look(path: Path, url: str, priority: int) -> str:
    with Image.open(path) as opened:
        image = opened.convert("RGB")
    image.thumbnail((WIDTH, WIDTH), Image.LANCZOS)
    return open_model.ask(url, [image], ASK, SHAPE, tokens=20, priority=priority)[0]["tool"]


def write(root: Path, folder: Path, chosen: Iterable[Path], url: str, priority: int, jobs: int):
    """Asks about the last screen of every task whose pictures `sessions.screens` has put into the folder, and about all screens of the tasks in
    the lists `chosen`. Goes on where it stopped.
    """
    known = read(root) if (root / "recorder.jsonl").exists() else {}
    names = {json.loads(line)["id"] for path in chosen for line in open(path, encoding="utf-8")}
    wanted = {Path(step["image"]).stem for task in load(root) if not task["repeat"] for step in task["steps"][0 if task["id"] in names else -1 :]}
    paths = [path for name in sorted(wanted - known.keys()) if (path := folder / "screens" / f"{name}.webp").exists()]
    with ThreadPoolExecutor(jobs) as pool, open(root / "recorder.jsonl", "a", 1, encoding="utf-8") as rows:
        for path, tool in zip(paths, pool.map(look, paths, repeat(url), repeat(priority))):
            rows.write(json.dumps({"image": path.stem, "tool": tool}) + "\n")


def read(root: Path) -> dict[str, str]:
    with open(root / "recorder.jsonl", encoding="utf-8") as lines:
        return {row["image"]: row["tool"] for row in map(json.loads, lines)}
