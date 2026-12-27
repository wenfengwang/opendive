"""Tasks that a model does by itself in the programs of the desktop. Only what is different in the settings and files at the end decides whether one is done, never what the screen shows or what the model says."""

import json
import random
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from closed_loop.apps import Ubuntu
from desktops.desktop import Desktop
from desktops.episode import Agent, play
from desktops.voice import Clip

from .eyes import Eyes, Row, calm
from .judge import Usual, judge
from .stage import Stage


@dataclass(frozen=True)
class Task:
    """`row` is the task as the list has it, with the `image` of its program. `starts` has the files and settings that the programs start with, and `usual` is what the program writes down by itself."""

    row: Row
    starts: Path
    usual: Usual = field(default_factory=dict)
    cue_delay = 0.0

    @property
    def app(self) -> Ubuntu:
        return Ubuntu(image=self.row["image"], folders=((str(self.starts.resolve()), "/starts"),))

    @property
    def id(self) -> str:
        return self.row["id"]

    @property
    def lang(self) -> str:
        return self.row["lang"]

    @property
    def utterance(self) -> str:
        return self.row["request"]

    def cues(self) -> tuple[()]:
        return ()


def load(tasks: Path, starts: Path, usual: Path) -> dict[str, Task]:
    """`usual` is the file with this name that `python -m desktop_programs gates` writes."""
    known = json.loads(usual.read_text(encoding="utf-8"))
    return {row["id"]: Task(row, starts, known.get(row["program"], {})) for row in map(json.loads, tasks.read_text(encoding="utf-8").splitlines())}


@contextmanager
def ready(task: Task, pointer: bool = False) -> Iterator[Stage]:
    """A new desktop on which the program looks the way it does when the user starts to speak."""
    with Desktop(task.app, pointer=pointer) as desktop, Eyes(desktop) as eyes:
        stage = Stage(desktop, eyes, task.starts)
        stage.begin(task.row)
        if "dock" in task.row:
            stage.shuffle(task.row, random.Random(task.row["dock"]))
        yield stage


def end(task: Task, stage: Stage) -> Row:
    """Closes the program, as many write down their settings only then, and judges what is different."""
    calm(stage.desktop)
    changed = stage.end()
    return judge(task.row, changed, task.usual) | {"changed": changed, "left": stage.left}


def run(task: Task, agent: Agent, path: Path, *, clips: Mapping[str, Clip] | None = None, limit: float, pointer: bool = False, turn: AbstractContextManager = nullcontext()) -> Row:
    """Runs one episode, logs it in `path`, and writes beside it everything that is different at the end, with the values before and after. Desktops that share an agent hold `turn` while they need it."""
    with ready(task, pointer) as stage:
        with turn:
            play(task, stage.desktop, agent, path, clips=clips, limit=limit)
        found = end(task, stage)
    path.with_suffix(".changes.json").write_text(json.dumps(found["changed"], ensure_ascii=False), encoding="utf-8")
    return {"success": found["done"], "missing": [*found["missing"]], "unasked": [*found["unasked"]], "changed": [*found["changed"]], **({"dock": stage.order} if stage.order else {})}
