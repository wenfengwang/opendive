"""Whether somebody who only hears a request knows which program it is about.

The program of a task is often not in front when the user speaks. If the request also fits the window that is, a recording in which somebody goes to another program teaches the wrong thing. So an open-weight model is told what is open and what the user says, but not which program is right, and has to find it every time.
"""

import csv
import json
import random
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path

from made_apps.model import Model, Unfinished

from .eyes import Row

TIMES = 3
SYSTEM, UNSURE = "the system itself", "cannot be told"
FOUR = {
    "code": ("VSCodium", "writing code and texts"),
    "picture": ("GIMP", "editing pictures"),
    "player": ("VLC media player", "playing music and films"),
    "mail": ("Thunderbird", "mail, the calendar, tasks and the address book"),
}
FILES = ("Files", "the file manager")
COVERS = {
    "gedit": ("Text Editor", "writing plain texts, with nothing in it yet"),
    "totem": ("Videos", "playing films, with no film open"),
    "eog": ("Image Viewer", "looking at pictures, with no picture open"),
}
DOCK = [("Google Chrome", "looking at web pages"), FILES, *FOUR.values(), ("LibreOffice Calc", "spreadsheets"), ("LibreOffice Impress", "presentations"), ("LibreOffice Writer", "documents"), ("Terminal", "typing commands")]
STANDS = {"covered": "it is running, but its window is hidden behind the other one", "hidden": "it is running, but its window is hidden at the moment", "closed": "not open, it is in the list of all programs"}
ASK = """Somebody works at a computer with Ubuntu and asks an assistant by voice to do something on it. The assistant sees the screen and can bring any window to the front.

This is open at the moment:
{there}

The person can also mean the system itself, such as its settings, its desktop or its updates.

The person says: “{request}”

Where does the person want this to be done? Think of what each of them is for and what can be set or done in it. If the words fit more than one of them about equally well, the answer is "{unsure}".

Answer with JSON only: {{"why": "one short sentence", "where": one of {answers}}}"""


def elsewhere(row: Row) -> bool:
    return row.get("view", "front") != "front"


@cache
def purposes() -> dict[str, str]:
    with (Path(__file__).parent / "programs.tsv").open(encoding="utf-8") as file:
        return {each["program"]: each["for"] for each in csv.DictReader(file, delimiter="\t")}


def program(row: Row) -> tuple[str, str]:
    """What the program is called, and what it is for."""
    return FOUR.get(row["program"]) or (row["source"]["name"], purposes()[row["source"]["name"]])


def cover(command: Sequence[str]) -> tuple[str, str]:
    if command[0] == "nautilus":
        return FILES[0], f"{FILES[1]}, showing {command[1]}"
    return COVERS[command[0]]


def question(row: Row, number: int) -> tuple[str, list[str]]:
    """The question and its answers, in another order each time."""
    right, rng = program(row), random.Random(f"{row['id']}/{number}")
    there = {right: STANDS[row["view"]]}
    if row["view"] == "covered":
        there[cover(row["cover"]["command"])] = "its window is in front"
    elif row["view"] == "closed":
        there |= {each: "not open, but its icon is in the dock" for each in DOCK}
    lines, answers = [f"- {name} ({purpose}): {how}" for (name, purpose), how in there.items()], [*(name for name, _ in there), SYSTEM]
    rng.shuffle(lines)
    rng.shuffle(answers)
    answers.append(UNSURE)
    return ASK.format(there="\n".join(lines), request=row["request"], unsure=UNSURE, answers=json.dumps(answers, ensure_ascii=False)), answers


def heard(rows: Sequence[Row], model: Model, at_once: int) -> dict[str, list[str]]:
    """Which program the model takes each of these requests to be about, each of the `TIMES`."""

    def ask(job: tuple[Row, int]) -> str:
        text, answers = question(*job)
        form = {"type": "object", "properties": {"why": {"type": "string", "maxLength": 200}, "where": {"enum": answers}}, "required": ["why", "where"], "additionalProperties": False}
        try:
            return model.ask(text, schema=form, seed=job[1], tokens=400)["where"]
        except (Unfinished, json.JSONDecodeError):
            return UNSURE

    jobs = [(row, number) for row in rows for number in range(TIMES)]
    with ThreadPoolExecutor(at_once) as pool:
        said = [*pool.map(ask, jobs)]
    return {row["id"]: said[n * TIMES : (n + 1) * TIMES] for n, row in enumerate(rows)}


def clear(row: Row, said: Sequence[str]) -> bool:
    return all(each == program(row)[0] for each in said)
