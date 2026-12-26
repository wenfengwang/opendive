"""Finds the window of the program that AgentNet was recorded with, with an open vision model.

Annotators opened it in the middle of some recordings. It can also still cover the first screen, or already the last one.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path

from PIL import Image

from public_data import open_model

WIDTH = 960
ASK = """This is a picture of a computer screen. Is a window of the program "AgentNet Tool" (AgentNet annotator) open on it? It is a recording tool, its window says "AgentNet Tool: Scaling Multimodal Computer Agent Data to 1M+ Trajectories" or has a button such as "Start Recording" or "Stop Recording". An icon of it in the task bar or dock, or its name in a menu bar, does not count. Answer in JSON: "tool" is "no", "small" if it is only a small preview or a small part of the screen, "behind" if another window lies in front of most of it, or "large" if it is the window in front and covers a large part of the screen."""
SHAPE = {"type": "object", "required": ["tool"], "additionalProperties": False, "properties": {"tool": {"enum": ["no", "small", "behind", "large"]}}}


def look(path: Path, url: str) -> str:
    with Image.open(path) as opened:
        image = opened.convert("RGB")
    image.thumbnail((WIDTH, WIDTH), Image.LANCZOS)
    return open_model.ask(url, [image], ASK, SHAPE, tokens=20)[0]["tool"]


def write(root: Path, folder: Path, url: str, jobs: int):
    """Asks about every picture that `sessions.screens` has put into the folder. Goes on where it stopped."""
    known = read(root) if (root / "recorder.jsonl").exists() else {}
    paths = [path for path in sorted((folder / "screens").iterdir()) if path.stem not in known]
    with ThreadPoolExecutor(jobs) as pool, open(root / "recorder.jsonl", "a", encoding="utf-8") as rows:
        for path, tool in zip(paths, pool.map(look, paths, repeat(url))):
            rows.write(json.dumps({"image": path.stem, "tool": tool}) + "\n")


def read(root: Path) -> dict[str, str]:
    with open(root / "recorder.jsonl", encoding="utf-8") as lines:
        return {row["image"]: row["tool"] for row in map(json.loads, lines)}
