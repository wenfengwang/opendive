from collections.abc import Iterable
from typing import Any

from .protocol import CommandResult


def describe(command: dict[str, Any]) -> str:
    kind = command["type"].removeprefix("computer.")
    if "at" in command:
        return f"{kind} at {command['at'][0]},{command['at'][1]}"
    if kind == "text":
        return f"type {len(command['text'])} characters"
    return kind


def format_results(results: Iterable[tuple[CommandResult, str]]) -> str:
    lines = []
    for result, detail in results:
        tail = result.status if result.code is None else f"{result.status} ({result.code})"
        lines.append(f"{result.command_id} {detail}: {tail}".replace(" :", ":"))
    return "Command results: " + "; ".join(lines)
