"""Compares what an application holds (facts.py) with what was asked for.

A value that is asked for is a text, which is compared without capitals and punctuation, or anything else, which has to be equal, or a pattern:

- {"any": [...]}: one of these
- {"min": 25, "max": 35}: a number in this range
- {"has": [["late", "behind"], ["five", "5"]], "not": ["not"], "like": "..."}: a text with a word from every group and none of `not`,
  at most about twice as long as `like`. With "once": true, no four words in a row may come twice
- {"after": {"has": ...}}: the text at the start, and then one that fits this
- {"from": "Acme", "to": ["Contoso"]}: the text at the start with every `from` replaced by one of `to`
- {}: anything
"""

from math import inf
from typing import Any

from closed_loop.tasks_world.core import mentions, tok

from .facts import Facts, lasting

Goal = dict[str, Any]


def doubled(text: str) -> bool:
    """Whether four words in a row come twice, as when somebody goes on with a half-typed text by typing it from the beginning."""
    words = tok(text).split()
    fours = [tuple(words[n : n + 4]) for n in range(len(words) - 3)]
    return len(set(fours)) < len(fours)


def fits(want: Any, got: Any, before: Any = None) -> bool:
    if want == {}:
        return True
    match want:
        case str() if isinstance(got, str):
            return tok(want) == tok(got)
        case list() if isinstance(got, list):
            return len(want) == len(got) and all(map(fits, want, got))
        case {"any": options}:
            return any(fits(o, got, before) for o in options)
        case {"min": low, "max": high}:
            return isinstance(got, int | float) and low <= got <= high
        case {"has": groups}:
            longest = 2 * len(tok(want["like"]).split()) + 4 if "like" in want else inf
            return (
                isinstance(got, str)
                and all(any(mentions(got, w) for w in g) for g in groups)
                and not any(mentions(got, w) for w in want.get("not", []))
                and len(tok(got).split()) <= longest
                and not (want.get("once") and doubled(got))
            )
        case {"after": new}:
            old, words = tok("\n".join(before)).split(), tok("\n".join(got)).split()
            return words[: len(old)] == old and fits(new, " ".join(words[len(old) :]))
        case {"from": old, "to": new}:
            text = "\n".join(before)
            return any(fits(text.replace(old, n).split("\n"), got) for n in new)
    return want == got


def same(want: Goal, entry: dict[str, Any]) -> bool:
    return entry.keys() <= want.keys() and all(fits(w, entry.get(k)) for k, w in want.items())


def left(want: Any, got: Any, before: Any) -> bool:
    """Whether a request that was cut short can have left this: what it asked for, or a slider or a list on the way there."""
    return fits(want, got, before) or isinstance(got, list | dict) or isinstance(want, dict) and "min" in want


def begun(want: Goal, entry: dict[str, Any]) -> bool:
    """The same for a new entry. A message is sent whole, but an event or a folder may still lack its details."""
    return same(want, entry) or any(k in want and fits(want[k], entry.get(k)) for k in ("title", "name"))


def pair(wanted: list[Goal], entries: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """The entries left over when each wanted one has its own, or None if one is missing."""
    if not wanted:
        return entries
    for i, entry in enumerate(entries):
        if same(wanted[0], entry) and (rest := pair(wanted[1:], entries[:i] + entries[i + 1 :])) is not None:
            return rest
    return None


def added(name: str, start: Facts, now: Facts) -> list[dict[str, Any]]:
    old, new = list(start.get(name, [])), []
    for entry in now.get(name, []):
        old.remove(entry) if entry in old else new.append(entry)
    return new


def changed(a: Facts, b: Facts) -> list[str]:
    return sorted(k for k in a.keys() | b.keys() if lasting(k) and a.get(k) != b.get(k))
