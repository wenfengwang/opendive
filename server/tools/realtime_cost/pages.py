"""Small web pages for which other systems have published results: MiniWoB++, as LiveStage opens it. A page judges itself, and only full marks count."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from closed_loop.apps import SmallPage
from closed_loop.tasks import Obs


@dataclass(frozen=True)
class Task:
    """`row` is the task as the list has it, and `pages` the folder with the pages."""

    row: dict[str, Any]
    pages: Path
    lang = "en"
    cue_delay = 0.0

    @property
    def id(self) -> str:
        return self.row["id"]

    @property
    def utterance(self) -> str:
        return self.row["request"]

    @property
    def app(self) -> SmallPage:
        return SmallPage(str(self.pages), **{name: self.row[name] for name in ("page", "seed", "seconds", "before", "covered")})

    def cues(self) -> tuple[()]:
        return ()

    def judged(self, obs: Obs) -> bool:
        return obs.state["done"]

    def done(self, obs: Obs) -> bool:
        return obs.state["done"] and obs.state["raw"] == 1


def load(path: Path) -> dict[str, Task]:
    """The tasks in this list. The pages are in the folder `pages` beside it."""
    return {row["id"]: Task(row, path.parent.resolve() / "pages") for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())}
