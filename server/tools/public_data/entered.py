"""Asks an open vision model whether the Enter behind a typed text did anything.

The recorder for Windows and macOS logs a text and the Enter behind it in one step. People who type with an input method for Chinese often
press Enter only to confirm the letters, and the recording looks the same. The screens before and after the step show the difference.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path

from PIL import Image

from public_data import open_model
from public_data.actions import joined
from public_data.tasks import load

ASK = """The first picture is a computer screen before a text was typed, the second picture is the same screen afterwards.

Typed text: {text}

A recorder claims that the Enter key was pressed right after this text. The recorder is often wrong in one way: people who type with an input method for Chinese or Japanese press Enter only to confirm the letters. Then the letters appear on the screen, but Enter has no effect of its own.

Look at the second picture and decide whether an Enter key took effect after the text:
- "effect": the second picture shows what Enter does at this place. Examples: a new empty line or list item with the cursor below the text; the next cell is selected and the cell with the text is no longer being edited; the dialog or box was confirmed and closed; a search, page or command was started; the message was sent; the new value was applied to the object and the field is no longer being edited.
- "none": the text stands in its field, line or cell and the cursor is right behind it, and nothing that Enter would cause at this place has happened. Examples: a dialog with an OK or Save button is still open with the text in its field; the text box has only one line with the cursor at its end; the cell is still being edited; the search was not started, only suggestions are shown.
- "unclear": the pictures don't show which of the two it is.

First describe where the text stands in the second picture and where the cursor or selection is."""
SHAPE = {
    "type": "object", "required": ["where", "enter"], "additionalProperties": False,
    "properties": {"where": {"type": "string", "maxLength": 300}, "enter": {"enum": ["effect", "none", "unclear"]}},
}
TOKENS, REASON = 300, 1500
PIXELS = 6_000_000  # Two larger screens don't fit into a context of 16,384 tokens


def asked(actions: list[dict], system: str) -> bool:
    """Whether all that was done is a text with Enter behind it, and an input method could have taken this Enter. Behind a digit or a sign it can't."""
    if system == "Ubuntu" or len(actions) != 1 or actions[0]["kind"] != "type":
        return False
    text = actions[0]["text"]
    return text.endswith("\n") and text.rstrip()[-1:].isalpha()


def look(text: str, before: Path, after: Path, url: str, priority: int) -> str:
    screens = []
    for path in (before, after):
        with Image.open(path) as opened:
            screens.append(opened.convert("RGB"))
        if (over := screens[-1].width * screens[-1].height / PIXELS) > 1:
            screens[-1].thumbnail([side / over**0.5 for side in screens[-1].size])
    question = ASK.format(text=json.dumps(text.rstrip("\n"), ensure_ascii=False))
    answers = open_model.ask(url, screens, question, SHAPE, tokens=TOKENS, reason=REASON, priority=priority)
    return answers[0]["enter"] if answers else "unclear"


def write(root: Path, folder: Path, url: str, priority: int, jobs: int):
    """Asks about the tasks whose pictures `sessions.screens` has put into the folder. Goes on where it stopped."""
    known, there = read(root) if (root / "entered.jsonl").exists() else {}, {path.stem: path for path in (folder / "screens").iterdir()}
    steps = [
        (task["id"], number, actions[0]["text"], there[Path(step["image"]).stem], there[Path(following["image"]).stem])
        for task in load(root) if not task["repeat"]
        for number, (step, following) in enumerate(zip(task["steps"], task["steps"][1:]))
        if asked(actions := joined(step["actions"] or []), task["system"]) and (task["id"], number) not in known
        and {Path(step["image"]).stem, Path(following["image"]).stem} <= there.keys()
    ]
    if not steps:
        return
    names, numbers, *shown = zip(*steps)
    with ThreadPoolExecutor(jobs) as pool, open(root / "entered.jsonl", "a", 1, encoding="utf-8") as rows:
        for name, number, enter in zip(names, numbers, pool.map(look, *shown, repeat(url), repeat(priority))):
            rows.write(json.dumps({"id": name, "step": number, "enter": enter}) + "\n")


def read(root: Path) -> dict[tuple[str, int], str]:
    with open(root / "entered.jsonl", encoding="utf-8") as lines:
        return {(row["id"], row["step"]): row["enter"] for row in map(json.loads, lines)}
