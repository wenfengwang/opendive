"""Tasks in LibreOffice from a list of ubuntu_tasks, which sets each of them up and says at the end what is different in the user's files."""

import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from threading import Timer
from typing import Any

from closed_loop.apps import App, Ubuntu
from desktops.desktop import Desktop
from desktops.episode import Agent, play
from desktops.mac import open_desktop
from desktops.voice import Clip
from office_sessions.shown import Shown, needed
from PIL import Image
from ubuntu_tasks.desk import Started, calm

LOOK_SECONDS = PAST_SECONDS = 240
CELL = re.compile(r"sheet .*\.[A-Z]{1,3}[0-9]+$")
WORD = re.compile(r"\w+")


@dataclass(frozen=True)
class Task:
    """`row` is the task as the list has it, and `contents` the folder with the files of every user."""

    row: dict[str, Any]
    contents: Path
    app: App = Ubuntu(for_training=True)
    cue_delay = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.app, Ubuntu) and needed(self.row):
            raise ValueError(f"{self.id} is about what LibreOffice shows, and only Ubuntu can tell that")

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

    def beside(self, agent: Agent) -> Agent:
        """The agent, and whoever takes notes while it works."""
        return agent


def load(path: Path) -> dict[str, Task]:
    """The tasks for the exam in this list. The files of the users are in the folder `contents` beside it."""
    rows = map(json.loads, path.read_text(encoding="utf-8").splitlines())
    return {row["id"]: Task(row, path.parent.resolve() / "contents") for row in rows if row["use"] == "exam"}


def set_up(task: Task, desktop: Desktop) -> Started:
    return (Shown if needed(task.row) else Started)(desktop, task.row, task.contents)


@contextmanager
def at_most(seconds: float, desktop: Desktop) -> Iterator[None]:
    """Ends the desktop if LibreOffice no longer answers. Whoever waits for it then gets an error."""
    timer = Timer(seconds, desktop.kill)
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


def things(name: str, value: Any) -> list[str]:
    """The files, pictures and contents of cells in this fact about the user's files."""
    if value in (None, "", "folder"):
        return []
    return [str(value[-1])] if name.endswith(".picture") else [str(value)] if name.startswith("files ") or CELL.search(name) else []


def words(name: str, value: Any) -> list[str]:
    """The words in this fact, if it is about a text."""
    if name.endswith(".portions"):
        return WORD.findall(" ".join(str(text) for _, text, *_ in value or ()))
    return WORD.findall(json.dumps(value or "", ensure_ascii=False)) if name.endswith((".notes", ".comments")) else []


def gone(changed: Mapping[str, tuple[Any, Any]], wanted: Mapping[str, Any]) -> list[str]:
    """What is no longer in the user's files although the task leaves it there. It may be in another place, and a word may be split, as long as all of its letters are there."""
    out = []
    for holds in (things, words):
        held = lambda facts: Counter(one for name, value in facts for one in holds(name, value))
        before, now = (held((name, values[n]) for name, values in changed.items()) for n in (0, 1))
        asked = held((name, then) for name, (then, _) in changed.items() if name in wanted) - held(wanted.items())
        some = [*(before - now - asked).elements()]
        letters = lambda many: Counter("".join(many).casefold())
        if holds is things or letters(some) - letters((now - before).elements()):
            out += some
    return out


def lost(changed: Mapping[str, tuple[Any, Any]], ways: Iterable[Mapping[str, Any]]) -> list[str]:
    """What is gone, compared with the way of doing the task that explains the most."""
    return min((gone(changed, way) for way in ways), key=len)


def run(task: Task, agent: Agent, path: Path, *, clips: Mapping[str, Clip] | None = None, limit: float, pointer: bool = False, turn: AbstractContextManager = nullcontext()) -> dict[str, Any]:
    """Runs one episode, logs it in `path`, and writes beside it what is different in the user's files at the end, with the values before and after. Desktops that share an agent hold `turn` while they need it.

    If the row has `old`, the result says too how many things could be undone when `beside` took its note, and what was different in each file when so many things could be undone.
    """
    with open_desktop(task.app, pointer=pointer) as desktop:
        started = set_up(task, desktop)
        with turn:
            play(task, desktop, task.beside(agent), path, clips=clips, limit=limit)
        undo = desktop.observe().state.get("undo", {})
        calm(desktop)
        with at_most(LOOK_SECONDS, desktop):
            found = started.look()
        path.with_suffix(".changes.json").write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
        try:
            with at_most(PAST_SECONDS, desktop):
                past = [name for name in started.past() if name not in found["unasked"]]
        except (RuntimeError, OSError):
            past = None
    return {"success": found["done"], "missing": found["missing"], "unasked": found["unasked"], "changed": [*found["changed"]], "lost": lost(found["changed"], started.ways), "taken back": past} | (
        {"undo": undo, "earlier": [[file, left, [*changed]] for (file, left), changed in started.earlier.items()]} if "old" in task.row else {})


def prove(tasks: Iterable[Task], out: Path, at_once: int) -> list[dict[str, Any]]:
    """Judges every task twice: when it has just been set up, and after LibreOffice has done it by itself the way the list has it. At first nothing may be different, and in the end everything as it was asked for.

    What has been judged already stays in `out`, so the same command goes on after a break.
    """
    out.mkdir(parents=True, exist_ok=True)

    def attempt(task: Task) -> dict[str, Any]:
        path = out / f"{task.id}.json"
        if not path.exists():
            try:
                with open_desktop(task.app) as desktop:
                    started = set_up(task, desktop)
                    start = started.look()
                    started.do()
                    end = started.look()
                    Image.fromarray(desktop.screen().pixels).save(path.with_suffix(".png"), compress_level=1)
            except (RuntimeError, OSError) as error:
                return {"task": task.id, "good": False, "error": re.sub(r"\s+", " ", str(error))[-300:]}
            path.write_text(json.dumps({"start": start, "end": end}, ensure_ascii=False), encoding="utf-8")
        found = json.loads(path.read_text(encoding="utf-8"))
        start, end = found["start"], found["end"]
        return {"task": task.id, "good": end["done"] and not start["changed"], "changed at the start": [*start["changed"]], "missing": end["missing"], "unasked": end["unasked"]}

    with ThreadPoolExecutor(at_once) as pool:
        return [*pool.map(attempt, tasks)]
