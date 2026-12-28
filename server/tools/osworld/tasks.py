"""OSWorld's tasks, read from a copy of its repository."""

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from closed_loop.apps import App, Ubuntu

EXAMPLES = "evaluation_examples"
REQUESTS = Path(__file__).parent / "requests.json"
ONLY_ON_TEST_DESKTOP = {"gimp", "thunderbird", "vlc", "vs_code", "vscode"}


@dataclass(frozen=True)
class Copies:
    """`code` is a copy of OSWorld's repository, and `files` one of the dataset with the files its tasks open and compare.

    `answers` has a folder for each task that somebody has done by hand, with the correct files where they belong below the home folder."""

    code: Path
    files: Path
    answers: Path | None = None


@dataclass(frozen=True)
class Task:
    """`spec` is the task as OSWorld wrote it. The user says all of it at the start."""

    id: str
    lang: str
    utterance: str
    spec: dict[str, Any]
    copies: Copies
    app: App
    cue_delay: float = 0.0

    @property
    def needs_test_desktop(self) -> bool:
        """Whether it needs one of the applications that the desktop for training does not have. OSWorld names Thunderbird for `multi_apps-e135df7c`, which does without."""
        return not ONLY_ON_TEST_DESKTOP.isdisjoint(self.spec["related_apps"]) and not self.spec["id"].startswith("e135df7c")

    def cues(self) -> tuple[()]:
        return ()


def every(copies: Copies) -> dict[str, Task]:
    """All tasks in OSWorld's own words, by names such as `libreoffice_calc-1e8df695`. That is enough of an id to be unique."""
    examples = copies.code / EXAMPLES
    app = Ubuntu(folders=((str(copies.code / "desktop_env" / "server"), "/osworld"),))
    tasks = {}
    for group, ids in json.loads((examples / "test_all.json").read_text(encoding="utf-8")).items():
        for long in ids:
            spec = json.loads((examples / "examples" / group / f"{long}.json").read_text(encoding="utf-8"))
            name = f"{group}-{long.split('-')[0]}"
            tasks[name] = Task(name, "en", spec["instruction"], spec, copies, app)
    return tasks


def load(copies: Copies) -> dict[str, Task]:
    """The tasks to test with, each in every language it is asked for in: `libreoffice_calc-1e8df695_en` and `libreoffice_calc-1e8df695_zh`."""
    tasks = every(copies)
    requests = json.loads(REQUESTS.read_text(encoding="utf-8"))
    return {f"{name}_{lang}": replace(tasks[name], id=f"{name}_{lang}", lang=lang, utterance=text) for name, said in requests.items() for lang, text in said.items()}
