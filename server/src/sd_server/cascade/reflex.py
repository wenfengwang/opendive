"""Fixed spoken phrases that become commands without the executor model.

The rule table is data (`reflex_rules.json`). A transcript is normalised (NFKC, lower case, punctuation removed,
politeness prefixes and suffixes stripped) and must match one of a rule's patterns as a whole; anything longer or
different goes to the model. A rule's `lines` are command-language lines and leave through the same gate, parser and
`computer.commands` path as the model's. `{app}` in a pattern matches an alias of a listed application and in the lines
becomes its name. A rule with `repeat` repeats the lines of the last reflex, when that was one of the named rules and no
more than `follow_seconds` ago; only hits passed to `fired` count.
"""

import json
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

RULES = Path(__file__).with_name("reflex_rules.json")


@dataclass(frozen=True)
class Hit:
    rule: str
    lines: list[str]
    base: str


@dataclass(frozen=True)
class _Rule:
    name: str
    patterns: list[re.Pattern]
    lines: list[str]
    repeat: frozenset[str]


def normalise(text: str, prefixes: list[str] = (), suffixes: list[str] = ()) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = "".join(" " if unicodedata.category(c).startswith("P") or c in "~`^" else c for c in text)
    text = re.sub(r"\s+", " ", text).strip()
    changed = True
    while changed and text:
        changed = False
        for prefix in prefixes:
            if text.startswith(prefix) and len(text) > len(prefix) and (not prefix.isascii() or text[len(prefix)] == " "):
                text, changed = text[len(prefix):].strip(), True
        for suffix in suffixes:
            if text.endswith(suffix) and len(text) > len(suffix) and (not suffix.isascii() or text[-len(suffix) - 1] == " "):
                text, changed = text[:-len(suffix)].strip(), True
    return text


class Reflex:
    def __init__(self, table: dict, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.follow_seconds = float(table.get("follow_seconds", 15))
        self.prefixes = sorted(table.get("prefixes", []), key=len, reverse=True)
        self.suffixes = sorted(table.get("suffixes", []), key=len, reverse=True)
        self.apps: dict[str, str] = {alias.lower(): name for name, aliases in table.get("apps", {}).items() for alias in aliases}
        alternation = "|".join(re.escape(alias) for alias in sorted(self.apps, key=len, reverse=True)) or "(?!)"
        self.rules = [
            _Rule(rule["name"], [re.compile(p.replace("{app}", f"(?P<app>{alternation})")) for p in rule["patterns"]], list(rule.get("lines", [])), frozenset(rule.get("repeat", [])))
            for rule in table["rules"]
        ]
        self._last: tuple[str, list[str], float] | None = None

    @classmethod
    def load(cls, path: Path | str = RULES, clock: Callable[[], float] = time.monotonic) -> "Reflex":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")), clock)

    def match(self, said: str) -> Hit | None:
        text = normalise(said, self.prefixes, self.suffixes)
        if not text:
            return None
        for rule in self.rules:
            found = next((m for m in (p.fullmatch(text) for p in rule.patterns) if m), None)
            if found is None:
                continue
            if rule.repeat:
                last = self._last
                if last is None or last[0] not in rule.repeat or self.clock() - last[2] > self.follow_seconds:
                    return None
                return Hit(rule.name, list(last[1]), last[0])
            app = found.groupdict().get("app")
            return Hit(rule.name, [line.replace("{app}", self.apps[app]) if app else line for line in rule.lines], rule.name)
        return None

    def fired(self, hit: Hit) -> None:
        """Called once the hit's commands were released, so that a later `repeat` rule can follow it."""
        self._last = (hit.base, hit.lines, self.clock())
