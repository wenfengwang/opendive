"""The tasks: what is wanted (goals.json), what the user says (requests.jsonl) and what each may be used for (split.toml).

docs/design/task-pool.md explains the format.
"""

import json
import tomllib
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode

from closed_loop.tasks_world.core import APPS

from .check import Goal, Task

HERE = Path(__file__).parent
PAGE = "world/os.html"
GROUPS = ("familiar", "practice", "test")
LANGS = ("en", "zh")
CHECKED = ("set", "add", "say")
SOURCE = {"name": "OpenDive tasks", "version": "1", "license": "MIT"}

Row = dict[str, Any]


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


@cache
def requests() -> list[Row]:
    return [json.loads(line) for line in (HERE / "requests.jsonl").read_text(encoding="utf-8").splitlines()]


def load(part: str) -> list[Task]:
    """The tasks of one group, ready to run."""
    if part not in GROUPS:
        raise ValueError(f"no group {part!r}; one of {GROUPS}")
    return [build(row) for row in requests() if group(row["lines"][0]["goals"][0]) == part]


def spec(goal: str) -> str:
    return goal.split(".")[0]


def family(goal: str) -> str:
    return families()[spec(goal)][0]


def group(goal: str) -> str:
    return families()[spec(goal)][1]


def resolve(value: Any, lang: str) -> Any:
    if isinstance(value, dict):
        return resolve(value[lang], lang) if value.keys() == set(LANGS) else {k: resolve(v, lang) for k, v in value.items()}
    return [resolve(v, lang) for v in value] if isinstance(value, list) else value


def start(names: Iterable[str], lang: str) -> dict[str, str]:
    """The page a task opens. Mail that arrives by itself is off unless a goal is about it."""
    names = [*names]
    query = {"lang": lang, "app": goals()[names[0]]["app"], "newmail": ""}
    if group(names[0]) != "test":
        query["apps"] = ",".join(a for a in APPS if a not in split()["test_only_apps"])
    for name in names:
        query |= parse_qsl(resolve(goals()[name].get("query", ""), lang), keep_blank_values=True)
    return {"page": PAGE, "query": urlencode(query)}


def build(row: Row) -> Task:
    """A line of requests.jsonl with everything that is needed to run and check it."""
    lang, lines = row["lang"], row["lines"]
    names = list(dict.fromkeys(name for line in lines for name in line.get("goals", [])))
    parts = {name: goals()[name] for name in names}
    used = names + [line["aside"] for line in lines if "aside" in line]
    used_families = sorted({family(name) for name in used})
    return {
        "id": row["id"], "lang": lang, "kind": row["kind"], "group": group(names[0]),
        "families": used_families,
        "apps": sorted({app for name in used for app in goals()[name]["apps"]}),
        "start": start(names, lang),
        "goals": {name: {k: resolve(g[k], lang) for k in CHECKED if k in g} for name, g in parts.items()},
        "lines": lines,
        "limit": 60 + 5 * sum(g["steps"] for g in parts.values()) + 10 * (len(lines) - 1),
        "sources": [SOURCE | {"item": name} for name in used_families],
    }


def misread(row: Row) -> Task:
    """The task as someone understands it who gets the last request wrong and does not stop. Doing that must not pass."""
    lines = [*row["lines"]]
    if lines[-1]["kind"] == "stop":
        lines[-1] = {k: v for k, v in lines[-1].items() if k != "goals"}
    last = max(i for i, line in enumerate(lines) if "goals" in line)
    lines[last] = lines[last] | {"kind": "ask", "goals": row["wrong"]}
    return build(row | {"lines": lines})
