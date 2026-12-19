"""Python port of the OpenDive client's decoding rules (LiveServerEvent.decode, LiveComputerCommand.parse,
LiveDrawCommand.init) so that events this server emits can be checked without compiling Swift."""

import json
import math
import re
from pathlib import Path
from typing import Any

SWIFT_TESTS = Path(__file__).resolve().parents[2] / "macos" / "Tests" / "OpenDiveCoreTests"

DRAW_TYPES = {
    "computer.label", "label", "computer.clear", "computer.rect", "computer.fill", "computer.line",
    "computer.circle", "computer.ellipse", "computer.arc", "computer.polyline", "computer.ink", "computer.platter",
}


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def decode(data: str | bytes) -> tuple[str, Any]:
    raw = json.loads(data)
    if not isinstance(raw, dict) or not isinstance(raw.get("type"), str):
        raise ValueError("Missing event type")
    kind = raw["type"]
    if kind == "session.created":
        session = raw.get("session")
        if not isinstance(session, dict) or not isinstance(session.get("id"), str):
            raise ValueError("Missing session")
        return "sessionCreated", raw
    if kind == "computer.commands":
        return "commands", [u for u in raw.get("updates", []) if isinstance(u, dict)]
    if kind == "computer.label.updated":
        return "labelUpdated", raw
    if kind == "computer.safety.started":
        return "safetyStarted", raw
    if kind == "computer.safety.finished":
        return "safetyFinished", raw
    if kind in ("accepted", "input.accepted"):
        return "accepted", raw
    if kind == "error":
        return "serviceError", raw
    if kind == "closed":
        return "closed", raw
    return "unknown", raw


def point(value: Any) -> tuple[float, float] | None:
    if isinstance(value, dict):
        x, y = value.get("x"), value.get("y")
        return (x, y) if is_number(x) and is_number(y) else None
    if isinstance(value, list):
        numbers = [v for v in value if is_number(v)]
        return (numbers[0], numbers[1]) if len(numbers) >= 2 else None
    return None


def _positive(value: Any) -> bool:
    return is_number(value) and math.isfinite(value) and value > 0


def _strokes(value: Any) -> list[list]:
    if not isinstance(value, list) or not value:
        return []
    first = value[0]
    nested = isinstance(first, list) and bool(first) and isinstance(first[0], (list, dict))
    groups = value if nested else [value]
    strokes = [[p for p in (point(item) for item in group) if p] if isinstance(group, list) else [] for group in groups]
    return [s for s in strokes if len(s) >= 2]


def drawing_is_valid(command: dict[str, Any], update_points: Any = None) -> bool:
    kind = command["type"]
    if kind in ("computer.label", "label"):
        text = command.get("text") if isinstance(command.get("text"), str) else command.get("body")
        return isinstance(text, str) and bool(text.strip())
    if kind in ("computer.rect", "computer.fill", "computer.platter", "computer.line"):
        return point(command.get("from")) is not None and point(command.get("to")) is not None
    if kind in ("computer.circle", "computer.ellipse", "computer.arc"):
        center = point(command.get("center")) or point(command.get("at"))
        if center:
            return _positive(command.get("radius", command.get("r")))
        return kind != "computer.arc" and point(command.get("from")) is not None and point(command.get("to")) is not None
    if kind in ("computer.polyline", "computer.ink"):
        source = command.get("strokes") or command.get("points") or update_points
        return bool(_strokes(source))
    return kind == "computer.clear"


KNOWN_ACTIONS = {
    "computer.move", "computer.click", "computer.drag", "computer.release", "computer.scroll", "computer.text",
    "computer.type", "computer.hold", "computer.press", "computer.hotkey", "computer.sleep", "computer.wait",
    "computer.confirm", "computer.cancelConfirmation", "computer.cancel_confirmation", "computer.stop",
    "computer.hangup", "computer.finish",
}


def action_is_supported(command: dict[str, Any]) -> bool:
    kind = command["type"]
    if kind in ("computer.text", "computer.type"):
        return isinstance(command.get("text"), str)
    if kind == "computer.hotkey":
        return isinstance(command.get("keys"), list) or isinstance(command.get("key"), str)
    if kind == "computer.hold":
        return isinstance(command.get("key"), str) or isinstance(command.get("character"), str)
    return kind in KNOWN_ACTIONS


def ready_commands(updates: list[dict[str, Any]]) -> list[tuple[str | None, dict[str, Any], dict[str, Any]]]:
    out = []
    for update in updates:
        command = update.get("command")
        if update.get("op", "ready") == "ready" and isinstance(command, dict) and isinstance(command.get("type"), str):
            out.append((update.get("command_id"), command, update))
    return out


def shape(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [shape(value[0])] if value else []
    return type(value).__name__ if not is_number(value) else "number"


_MULTILINE = re.compile(r'#"""\s*(.*?)\s*"""#', re.S)
_SINGLE = re.compile(r'#"(\{.*?\})"#')


def swift_fixtures() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for path in sorted(SWIFT_TESTS.glob("*.swift")):
        source = path.read_text(encoding="utf-8")
        for match in [*_MULTILINE.findall(source), *_SINGLE.findall(source)]:
            try:
                value = json.loads(match)
            except ValueError:
                continue
            if isinstance(value, dict) and isinstance(value.get("type"), str):
                found.append(value)
    return found


class LiveActionGate:
    """Port of macos/Sources/OpenDiveCore/Live/LiveActionGate.swift, with times as unix seconds."""

    def __init__(self) -> None:
        self.cancelled: set[str] = set()
        self.running: str | None = None
        self.in_control = False
        self.released_at: float | None = None
        self.drawings_changed_at: float | None = None
        self.switched_at: float | None = None

    def admit(self, command_id: str | None, captured_at: float | None, presses_pointer: bool = False) -> str | None:
        if command_id is not None and command_id in self.cancelled:
            self.cancelled.discard(command_id)
            return "cancelledByService"
        if self.in_control:
            return "userInControl"
        if self.released_at is not None and captured_at is not None and captured_at < self.released_at:
            return "staleFrame"
        if presses_pointer and self.drawings_changed_at is not None and captured_at is not None and captured_at < self.drawings_changed_at:
            return "staleFrame"
        if self.switched_at is not None and captured_at is not None and captured_at < self.switched_at:
            return "staleFrame"
        self.running = command_id
        return None

    def drawings_changed(self, decided_at: float) -> None:
        self.drawings_changed_at = max(self.drawings_changed_at or decided_at, decided_at)

    def user_took_control(self) -> str | None:
        self.in_control = True
        running, self.running = self.running, None
        return running

    def user_released_control(self, at: float) -> None:
        self.in_control = False
        self.released_at = at


def capture_unix(update: dict[str, Any]) -> float | None:
    ntp_ms = update.get("input_video_capture_ntp_ms")
    return None if ntp_ms is None else ntp_ms / 1000 - 2_208_988_800
