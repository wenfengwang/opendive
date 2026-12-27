"""Looks for OSWorld on the screens of AgentNet recordings, with an open vision model.

OSWorld is for testing only, and the goal of a task doesn't say what else is on its screens. So `sessions` and `talks` only use a task if the
model has looked at all of its screens and found nothing.
"""

import json
import re
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path

from PIL import Image

from public_data import open_model
from public_data.tasks import load

WIDTH = 1280
NAMES = re.compile(r"os[\s_-]?world|desktop[\s_-]?env\b|desktopenv|evaluation[\s_-]?examples|mm[\s_-]?agents|\bevaluators?\b", re.I)
ASK = """This is the screen of somebody who works at a computer. Look at every window, also those behind others: title bars, tabs, folder lists, addresses, terminals, pages and documents.

OSWorld is a benchmark with tasks for computers. Is anything of it here? That is:
- its name, also inside another name, such as "osworld_test" or "xlang-ai/OSWorld"
- the settings of one of its tasks: a JSON text with "instruction", "config" and "evaluator"
- its programs that run or check tasks, such as desktop_env, mm_agents, evaluators, DesktopEnv
- its folder evaluation_examples, or files in it

"words": copy the words that show it exactly as they stand on the screen, or "" if there are none.
"found": "yes" or "no"

Answer in JSON."""
SHAPE = {
    "type": "object", "required": ["words", "found"], "additionalProperties": False,
    "properties": {"words": {"type": "string", "maxLength": 160}, "found": {"enum": ["yes", "no"]}},
}


def look(path: Path, url: str, priority: int) -> str:
    """The words that show OSWorld, or an empty text. The model also says yes to other projects, so the words decide."""
    with Image.open(path) as opened:
        image = opened.convert("RGB")
    image.thumbnail((WIDTH, image.height), Image.LANCZOS)
    answer = open_model.ask(url, [image], ASK, SHAPE, priority=priority)[0]
    return answer["words"] if answer["found"] == "yes" and NAMES.search(answer["words"]) else ""


def write(root: Path, folder: Path, chosen: Iterable[Path], url: str, priority: int, jobs: int):
    """Asks about every screen of the tasks in the lists `chosen` whose pictures `sessions.screens` has put into the folder. Goes on where it stopped."""
    known = read(root) if (root / "osworld_shown.jsonl").exists() else {}
    names = {json.loads(line)["id"] for path in chosen for line in open(path, encoding="utf-8")}
    wanted = {Path(step["image"]).stem for task in load(root) if task["id"] in names for step in task["steps"]}
    paths = [path for name in sorted(wanted - known.keys()) if (path := folder / "screens" / f"{name}.webp").exists()]
    with ThreadPoolExecutor(jobs) as pool, open(root / "osworld_shown.jsonl", "a", 1, encoding="utf-8") as rows:
        for path, words in zip(paths, pool.map(look, paths, repeat(url), repeat(priority))):
            rows.write(json.dumps({"image": path.stem, "words": words}, ensure_ascii=False) + "\n")


def read(root: Path) -> dict[str, str]:
    with open(root / "osworld_shown.jsonl", encoding="utf-8") as lines:
        return {row["image"]: row["words"] for row in map(json.loads, lines)}


def clear(task: dict, found: dict[str, str]) -> bool:
    """Whether the model has looked at every screen of the task and found nothing."""
    return all(found.get(Path(step["image"]).stem) == "" for step in task["steps"])
