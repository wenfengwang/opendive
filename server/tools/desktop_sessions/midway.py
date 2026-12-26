"""A task in the file manager or the settings (../ubuntu_tasks) in which the user says something else while it is being done.

`changes` of a row are what is wanted at first, and those of each of its `lines` what is wanted from then on, in the order in which they are
done. `when` says how many of the changes wanted until then are finished when the line comes, and whether the next one has begun.
"""

import json
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ubuntu_tasks import home, switches
from ubuntu_tasks.compare import heard, same
from ubuntu_tasks.desk import UNTOUCHED, Started

from .made import ADDING, turning
from .program import spoken

Row = dict[str, Any]
# A model makes a step in this time while a program answers at once.
STEP_SECONDS = 1.6
WORDS = re.compile(r"[\u3400-\u9fff]|[^\W\u3400-\u9fff]+(?:['’][^\W\u3400-\u9fff]+)*")


def wanted(row: Row) -> list[Row]:
    """The task as it is at first and after each line."""
    return [row, *row.get("lines", ())]


def at_last(row: Row) -> Row:
    """The same task, but judged by what is wanted in the end. Every name that somebody has asked for counts however it is written."""
    typed = [text for each in wanted(row) for text in each["goal"].get("typed", ())]
    return row | {"goal": wanted(row)[-1]["goal"] | ({"typed": typed} if typed else {})}


def one_by_one(row: Row, worlds: Path) -> list[list[Row]]:
    """For what is wanted at first and after each line, what is different from the start once none of the changes is done, once one is, and so on."""
    if row["app"] == "settings":
        after = lambda changes: switches.goal([(switches.BY_ID["settings", change["function"]], change["value"]) for change in changes])
    else:
        folder = worlds / row["contents"]
        known = json.loads((folder / "files.json").read_text(encoding="utf-8")) | {"trash": row["start"].get("trash", [])}
        for path, file in known["files"].items():
            if file["kind"] == "zip":
                with zipfile.ZipFile(folder / "home" / path) as packed:
                    file["inside"] = packed.namelist()
        after = lambda changes: home.after_all(known, changes)
    return [[after(each["changes"][:count]) for count in range(len(each["changes"]) + 1)] for each in wanted(row)]


class Finished:
    """Says how many of the changes are finished at a time. `all` has everything that is different from the start at some time if all goes well."""

    def __init__(self, started: Started, row: Row, worlds: Path):
        self.started = started
        self.ways = [[started._wanted({"ways": [way]})[0] for way in ways] for ways in one_by_one(row, worlds)]
        self.all = [way for ways in self.ways for way in ways]

    def counts(self, now: Row) -> list[int | None]:
        """One number for what is wanted at first and one after each line, or None if it is not exactly the first changes of that list that are done."""
        changed = self.started._moved(now)
        fits = lambda way: changed.keys() <= way.keys() and all(same(name, self.there(name, now), value) for name, value in way.items())
        return [next((count for count, way in reversed([*enumerate(ways)]) if fits(way)), None) for ways in self.ways]

    def there(self, name: str, now: Row) -> Any:
        kind, _, path = name.partition(" ")
        if kind == "setting":
            value = now["settings"].get(path)
            return UNTOUCHED.get(path) if value is None else value
        return heard(now[kind], self.started.words).get(path) if path else now[kind]


@dataclass(frozen=True)
class Cut:
    """After how many steps the user begins to say a line, and after how many the first step comes that is there because of it. `over` is whether everything was done by then."""

    begins: int
    ends: int
    over: bool = False


def meanwhile(row: Row, number: int) -> int:
    """How many steps a model makes from the moment at which the user begins to say this line until a word tells that something is off."""
    line, before = row["lines"][number], [row["request"], *(each["text"] for each in row["lines"][:number])]
    words, known = (WORDS.findall(text) for text in (line["text"], " ".join(before)))
    return 1 + round(len(spoken(" ".join(words[: turning(line["kind"], words, known)]))) / STEP_SECONDS)


class Passed(ValueError):
    """The moment for a line has gone by."""


def cut(done: Sequence[int | None], line: Row, count: int, since: int, more: int) -> Cut | None:
    """Where a line comes, or None as long as that is not known. `done` says how many of the `count` changes that are wanted until then are finished after each number of steps, and `since` is where the line before came.

    While the user begins to speak nobody knows yet that something is off, so `more` steps are still made, if they don't finish another change.
    """
    finished, into = line["when"]["done"], line["when"]["into"]
    first = next((at for at in range(since, len(done)) if done[at] == finished), None)
    if first is None:
        return None
    if finished == count or line["kind"] in ADDING:
        whole = next((at for at in range(first, len(done)) if done[at] == count), None)
        return None if whole is None else Cut(whole, whole, True) if finished == count else Cut(min(first + into, whole), whole)
    last = first
    while done[last + 1 : last + 2] == [finished]:
        last += 1
    if last < len(done) - 1 and last < first + into:
        raise Passed(f"the next change was finished at once after step {first}")
    return Cut(first + into, min(last, first + into + more)) if last < len(done) - 1 or last >= first + into + more else None
