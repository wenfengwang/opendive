"""Does a task of ubuntu_tasks in the terminal, by typing its `commands` one after the other.

Each command is typed once the result of the one before can be seen. A task that begins without a terminal opens one first.
"""

from collections.abc import Iterable

from .eyes import Row
from .person import OPENING, Moves, Person, button_of

BY_BUTTON = 0.5
RUNNING = 20
EDITOR = "nano"
# What the editor shows after these keys.
ANSWERS = {"ctrl+o": ("save the file", "File Name to Write"), "enter": ("keep its name", "Wrote")}


def bare(text: str) -> str:
    """A long line goes on in the next one."""
    return "".join(text.split())


def waits(look: Row) -> bool:
    """Whether the terminal is at the front, and the shell waits for a command."""
    there = look["terminal"]
    return bool(there) and there["front"] and not there["reader"] and there["text"].rstrip().endswith("$")


class Typist(Person):
    def task(self, row: Row) -> Moves:
        yield from self.to_terminal()
        yield from self.type_all(row["commands"])

    def to_terminal(self) -> Moves:
        there = self.now["terminal"]
        if there and there["front"]:
            return
        if there or self.rng.random() < BY_BUTTON:
            yield from self.click(button_of("terminal"), "go to the terminal" if there else "open the terminal", waits, patience=OPENING)
        else:
            yield from self.press("ctrl+alt+t", "open the terminal", waits, patience=OPENING)

    def type_all(self, commands: Iterable[Row]) -> Moves:
        for command in commands:
            editing = self.now["terminal"]["reader"] == EDITOR
            if "keys" in command:
                keys = "+".join(command["keys"])
                what, answer = ANSWERS.get(keys, ("leave the editor", ""))
                yield from self.press(keys, what, (lambda s, answer=answer: answer in s["terminal"]["text"]) if answer else waits, patience=RUNNING)
                continue
            line = command["type"]
            yield from self.write(line, "write the new line" if editing else "type the command", lambda s, line=line: bare(line) in bare(s["terminal"]["text"]))
            opens = not editing and line.startswith(f"{EDITOR} ")
            yield from self.press("enter", "end the line" if editing else "run the command", (lambda s: s["terminal"]["reader"] == EDITOR) if opens else None if editing else waits, patience=0 if editing else RUNNING)


def somebody(row: Row, *args, **options) -> Person:
    """Who does this task."""
    return (Typist if "commands" in row else Person)(*args, **options)
