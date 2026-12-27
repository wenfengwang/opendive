"""Says whether a task has been done, from what is different in the settings and files afterwards."""

import re
from collections.abc import Mapping, Sequence
from typing import Any

Row = dict[str, Any]
Usual = Mapping[str, Sequence[Any]]
# Stands for any value but the old one, where a program computes a slightly different one each time.
ANY = "*"
# What is different each time, whatever is done: logs, copies that a program makes for itself, the places of windows and cursors, hints that have been shown, random numbers, what an embedded browser keeps, and settings that a program only copies from its own defaults.
# That there is a new file of settings doesn't count either, because each value in it has a name of its own.
ALWAYS = re.compile(
    r"/LOG(\.old)?: |\.log: |-log\.txt: |\.bash_history|/\.backup/|^file \.|/completedTours\.list: |/QtWebEngine/|^\.gnupg/"
    r"|_window\.[xywh]$|\] \w+_pos$|gprename: (height|width)$|\[Geometries\] |\[(MainW|w)indow\] (height|width|position|[xy]Position)$|:  (State$|screen (Height|Width|[XY]Position) )|: line state [\w/+=]+#|\] Cursor(Column|Line)$|[cC]ursorPosition"
    r"|gnucash/(storage|mediakeys/v1)/salt|abiword/profile: /Scheme\[_builtin_\]"
)
# Names that are drawn at random: the folder that a program of Mozilla gives a user, and the calendar in it.
DRAWN = re.compile(r"\b[a-z0-9]{8}(?=\.default)|\b[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\b")


def plain(name: str) -> str:
    """The name without what is counted or drawn at random."""
    return re.sub(r"\d+", "#", DRAWN.sub("~", name))


def by_itself(name: str, value: Any, usual: Usual) -> bool:
    """Whether the program writes this down by itself. `usual` has the values that it writes, or `*` for any."""
    known = usual.get(plain(name), ())
    return ANY in known or value in known or bool(ALWAYS.search(name))


def missing(wanted: Mapping[str, Sequence[Any]], changed: Mapping[str, Sequence[Any]]) -> Row:
    """What should be different and isn't, or is in another way: `[wanted, got]`."""
    right = lambda name, before, value: name in changed and (changed[name][1] == value or value == ANY and changed[name][1] != before)
    return {name: [value, changed.get(name, [None, None])[1]] for name, (before, value) in wanted.items() if not right(name, before, value)}


def judge(row: Row, changed: Mapping[str, Sequence[Any]], usual: Usual) -> Row:
    """A task is done if all of `row["changed"]` is different as it says, and nothing else is. What the right way changes as well (`row["besides"]`) may be so or not, and what the program writes down by itself doesn't count."""
    besides = row.get("besides", {})
    allowed = lambda name, value: name in besides and besides[name] in (value, ANY) or by_itself(name, value, usual)
    wrong = missing(row["changed"], changed)
    unasked = {name: [before, value] for name, (before, value) in changed.items() if name not in row["changed"] and not allowed(name, value)}
    return {"done": not wrong and not unasked, "missing": wrong, "unasked": unasked}
