"""OSWorld's tasks, read from a copy of its repository."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from closed_loop.apps import Ubuntu

EXAMPLES = "evaluation_examples"
SPOKEN = Path(__file__).parent / "spoken.json"


@dataclass(frozen=True)
class Copies:
    """`code` is a copy of OSWorld's repository, and `files` one of the dataset with the files its tasks open and compare."""

    code: Path
    files: Path


@dataclass(frozen=True)
class Task:
    """`spec` is the task as OSWorld wrote it. The user says all of it at the start."""

    id: str
    utterance: str
    spec: dict[str, Any]
    app: Ubuntu
    cue_delay: float = 0.0

    def cues(self) -> tuple[()]:
        return ()


def load(copies: Copies) -> dict[str, Task]:
    """All tasks by names such as `libreoffice_calc/1e8df695`, which is enough of an id to be unique."""
    spoken = json.loads(SPOKEN.read_text(encoding="utf-8"))
    app = Ubuntu(folders=((str(copies.code / "desktop_env" / "server"), "/osworld"),))
    tasks = {}
    for group, ids in json.loads((copies.code / EXAMPLES / "test_all.json").read_text(encoding="utf-8")).items():
        for name in ids:
            spec = json.loads((copies.code / EXAMPLES / "examples" / group / f"{name}.json").read_text(encoding="utf-8"))
            short = f"{group}/{name.split('-')[0]}"
            tasks[short] = Task(short, spoken.get(short, spec["instruction"]), spec, app)
    return tasks
