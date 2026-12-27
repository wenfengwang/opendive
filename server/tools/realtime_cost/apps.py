"""Tasks in applications that a model wrote and that no training shows, from a list of `python -m made_apps exam`."""

import json
import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from closed_loop.apps import MadeApp
from closed_loop.tasks import norm
from desktops.desktop import Desktop
from desktops.episode import Agent, Session, play
from desktops.voice import Clip
from sd_server import eventlog
from sd_server.native.format import action_from_json, to_commands

ENTRY = "an entry"


@dataclass(frozen=True)
class Task:
    """`row` is the task as the list has it, and `pages` the folder with the applications."""

    row: dict[str, Any]
    pages: Path
    cue_delay = 0.0

    @property
    def id(self) -> str:
        return self.row["id"]

    @property
    def lang(self) -> str:
        return self.row["lang"]

    @property
    def utterance(self) -> str:
        return self.row["request"]

    @property
    def app(self) -> MadeApp:
        width, height, scale = self.row["screen"]
        return MadeApp(str(self.pages / f"{self.row['page']}.html"), json.dumps(self.row["start"]), (width, height), scale)

    def cues(self) -> tuple[()]:
        return ()


def load(path: Path) -> dict[str, Task]:
    """The tasks in this list. The pages of the applications are in the folder `pages` beside it."""
    return {row["id"]: Task(row, path.parent.resolve() / "pages") for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())}


def by_id(value: Any) -> Any:
    """Entries that have an id are found by it, so that all others stay the same when one is deleted. If two have the same, the later one is "again"."""
    if isinstance(value, dict):
        return {key: by_id(each) for key, each in value.items()}
    if isinstance(value, list):
        ids = [each.get("id") if isinstance(each, dict) else None for each in value]
        return {str(n) if None in ids else f"id {ids[n]}" + " again" * ids[:n].count(ids[n]): by_id(each) for n, each in enumerate(value)}
    return value


def renumbered(start: Any, wanted: Any, now: Any) -> Any:
    """Some applications number a new entry by how many there are, so the right one has another id than expected if one was deleted before. Here it gets the expected id."""
    if not all(isinstance(each, dict) for each in (start, wanted, now)):
        return now
    now = {key: renumbered(start.get(key), wanted.get(key), each) for key, each in now.items()}
    new = lambda some, other: [key for key, each in some.items() if key not in start and key not in other and isinstance(each, dict) and "id" in each]
    for key in new(wanted, now):
        same = [name for name in new(now, wanted) if now[name] | {"id": None} == wanted[key] | {"id": None}]
        if same:
            now[key] = now.pop(same[0]) | {"id": wanted[key]["id"]}
    return now


def at(value: Any, path: Sequence[str]) -> Any:
    for key in path:
        if isinstance(value, list):
            value = dict(enumerate(value)).get(int(key)) if key.isdigit() else None
        else:
            value = value.get(key) if isinstance(value, dict) else None
    return value


def changes(one: Any, other: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[str, ...]]:
    """The places at which two of these differ."""
    if isinstance(one, dict) and isinstance(other, dict):
        for key in {**one, **other}:
            yield from changes(one.get(key), other.get(key), (*path, key))
    elif one != other:
        yield path


def meant(value: Any, typed: Sequence[str]) -> Any:
    """Nobody hears capitals and full stops, so a text that was typed from what was said counts as the text that was meant."""
    if isinstance(value, dict):
        return {key: meant(each, typed) for key, each in value.items()}
    if isinstance(value, list):
        return [meant(each, typed) for each in value]
    return next((text for text in typed if isinstance(value, str) and norm(text) == norm(value)), value)


def judged(row: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    """What is still missing in the state of the application, and what is different although nobody asked for it. `typed` in the row are long texts that the user says."""
    state = state | {"data": meant(state["data"], row.get("typed", ()))}
    start, wanted, now = (by_id(data) for data in (row["start"]["data"], row["wanted"]["data"], state["data"]))
    now = renumbered(start, wanted, now)
    shown = [path for path, value in row["wanted"]["seen"].items() if at(state["ui"], path.split(".")) != value]
    missing = [".".join(path) for path in changes(start, wanted) if at(now, path) != at(wanted, path)]
    unasked = [".".join(path) for path in changes(start, now) if at(start, path) == at(wanted, path)]
    return {"success": state["data"] == row["wanted"]["data"] and not shown, "missing": missing + shown, "unasked": unasked}


def things(value: Any) -> Iterator[str]:
    """Every text in it, and ENTRY for each entry of a list."""
    if isinstance(value, str):
        yield value
    for each in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        if isinstance(value, list) and isinstance(each, dict):
            yield ENTRY
        yield from things(each)


def lost(task: Task, state: dict[str, Any]) -> list[str]:
    """The entries and texts that are gone although the task leaves them there. A text isn't gone if it is only in another place, or if the application offers it as a choice, which can be made again."""
    row, code = task.row, (task.pages / f"{task.row['page']}.html").read_text(encoding="utf-8")
    start, wanted, now = (Counter(things(data)) for data in (row["start"]["data"], row["wanted"]["data"], state["data"]))
    first = json.dumps(row["start"]["data"], ensure_ascii=False)

    def offered(text: str) -> bool:
        quoted = re.compile(rf"[\"'`>]{re.escape(text)}[\"'`<]")
        return len(quoted.findall(code)) > len(quoted.findall(first))

    return [thing for thing in (start & wanted) - now if thing == ENTRY or not now[thing] and not offered(thing)]


def run(task: Task, agent: Agent, path: Path, *, clips: Mapping[str, Clip] | None = None, limit: float, pointer: bool = False) -> dict[str, Any]:
    """Runs one episode, logs it in `path`, and says how it ended and whether the task was done at some moment."""
    with Desktop(task.app, pointer=pointer) as desktop:
        end = play(task, desktop, agent, path, clips=clips, limit=limit).state
    return judged(task.row, end) | {"lost": lost(task, end), "reached": any(judged(task.row, state["value"])["success"] for state in eventlog.load(path).all("state"))}


def about(row: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """What the table has to know about a run. If the thing that the request is about is missing, only the model can say so."""
    absent = {"absent": True, "success": result["success"] and result["stop"] == "impossible"} if "absent" in row else {}
    return {name: row[name] for name in ("app", "app language", "steps", "first")} | absent


def reference(session: Session) -> None:
    """What is in the list as the way to do the task."""
    session.desktop.settle()
    for step in session.task.row["way"]:
        for command in to_commands(action_from_json(step), session.task.app.size):
            session.desktop.act(command)
        session.desktop.settle()


def prove(path: Path, out: Path, at_once: int) -> list[dict[str, Any]]:
    """Does every task the way the list has it. It must count as done at the end and nothing else may change on the way. At the start it must not, unless there is nothing to do because a thing is missing."""
    out.mkdir(parents=True)

    def attempt(task: Task) -> dict[str, Any]:
        log = out / f"{task.id}.jsonl"
        try:
            end = run(task, reference, log, limit=300)
        except (RuntimeError, OSError) as error:
            return {"task": task.id, "good": False, "error": re.sub(r"\s+", " ", str(error))[-300:]}
        start = judged(task.row, eventlog.load(log).all("state")[0]["value"])
        return {"task": task.id, "good": end["success"] and not end["unasked"] and start["success"] == ("absent" in task.row) and not start["unasked"], "start": start, "end": end}

    with ThreadPoolExecutor(at_once) as pool:
        return [*pool.map(attempt, load(path).values())]
