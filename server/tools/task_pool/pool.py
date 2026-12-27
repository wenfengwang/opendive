"""Our own practice and test tasks for the web desktop: what each one gets done (goals.json) and what it may be used for (split.toml).

A closed model wrote them, so they are never used for training. A goal is named after its kind, and some kinds have several goals:
`mail_star.kate` is one of `mail_star`. `set` has the facts (facts.py) that have to change, and `add` the entries that lists such as the
sent messages have to gain. `say` has groups of words of which the answer spoken to the user needs one each. check.py explains the patterns.
`want` says the same in plain words, `app` and `query` are the page that the goal starts from, `apps` are all applications it needs, and
`steps` is how many inputs the reference in tools/closed_loop/ takes.
"""

import json
import tomllib
from functools import cache
from pathlib import Path
from typing import Any

from .check import Goal

HERE = Path(__file__).parent
GROUPS = ("familiar", "practice", "test")
LANGS = ("en", "zh")
CHECKED = ("set", "add", "say")


@cache
def split() -> dict[str, Any]:
    return tomllib.loads((HERE / "split.toml").read_text(encoding="utf-8"))


@cache
def families() -> dict[str, tuple[str, str]]:
    """{spec: (family, group)}"""
    return {spec: (family, group) for group in GROUPS for family, specs in split()[group].items() for spec in specs}


@cache
def goals() -> dict[str, Goal]:
    return json.loads((HERE / "goals.json").read_text(encoding="utf-8"))


def spec(goal: str) -> str:
    return goal.split(".")[0]


def group(goal: str) -> str:
    return families()[spec(goal)][1]


def in_real_programs(goal: str) -> str:
    """The function of a real program that does the same and that training tasks have, or nothing."""
    return split()["in_real_programs"].get(spec(goal), "")


def resolve(value: Any, lang: str) -> Any:
    if isinstance(value, dict):
        return resolve(value[lang], lang) if value.keys() == set(LANGS) else {k: resolve(v, lang) for k, v in value.items()}
    return [resolve(v, lang) for v in value] if isinstance(value, list) else value
