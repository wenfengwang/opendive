from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Step:
    event: dict[str, Any]
    delay: float = 0.0


def commands(*updates: dict[str, Any], delay: float = 0.0) -> Step:
    return Step({"type": "computer.commands", "updates": list(updates)}, delay)


def ready(command_id: str, command: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {"op": "ready", "command_id": command_id, "command": command, **fields}


def begin(command_id: str, command_type: str, **fields: Any) -> dict[str, Any]:
    return {"op": "begin", "command_id": command_id, "command_type": command_type, **fields}


def delta(command_id: str, **fields: Any) -> dict[str, Any]:
    return {"op": "delta", "command_id": command_id, **fields}


def cancelled(command_id: str, command: dict[str, Any]) -> dict[str, Any]:
    return {"op": "cancelled", "command_id": command_id, "command": command}


def default_script(step_delay: float = 0.0) -> list[Step]:
    d = step_delay
    return [
        commands(
            begin("cmd_label", "computer.label", preview={"at": {"x": 222, "y": 76}, "style": {"color": "red"}}),
            delta("cmd_label", field="text", append="Starting "),
            delta("cmd_label", field="text", append="the demo."),
            ready("cmd_label", {
                "type": "computer.label", "id": "status", "at": [222, 76], "text": "Starting the demo.",
                "style": {"color": "red", "text_style": "title1"},
            }),
            ready("cmd_platter", {"type": "computer.platter", "from": [10, 20], "to": [300, 120], "style": {"fill": "#00000080"}}),
            ready("cmd_rect", {"type": "computer.rect", "from": [95, 250], "to": [550, 320], "style": {"fill": "white"}}),
            ready("cmd_fill", {"type": "computer.fill", "from": [1, 2], "to": [3, 4], "style": {"fill": "black"}}),
            ready("cmd_line", {"type": "computer.line", "from": [970, 637], "to": [954, 661], "style": {"stroke": "blue", "width": 4}}),
            ready("cmd_circle", {"type": "computer.circle", "center": [100, 50], "radius": 20, "style": {"stroke": "red", "width": 3}}),
            ready("cmd_arc", {
                "type": "computer.arc", "center": [100, 100], "radius": 50, "start_angle": 0, "end_angle": 90,
                "style": {"stroke": "orange", "width": 4},
            }),
            ready("cmd_polyline", {"type": "computer.polyline", "points": [[1, 2], [3, 4], [5, 6]], "style": {"stroke": "green", "width": 5}}),
            delay=d,
        ),
        commands(
            begin("cmd_ink", "computer.ink", ink_preview={"tool": "pen", "points": [[0, 0], [4, 4]]}),
            delta("cmd_ink", points=[[8, 8], [12, 12]]),
            ready("cmd_ink", {"type": "computer.ink", "style": {"color": "red"}}, points=[[0, 0], [4, 4], [8, 8], [12, 12]]),
            ready("cmd_ink_strokes", {"type": "computer.ink", "strokes": [[[0, 0], [1, 1]], [[7, 7], [8, 8]]]}),
            delay=d,
        ),
        Step({
            "type": "computer.label.updated", "label_id": "status", "text": "Moving the pointer.",
            "style": {"color": "green", "text_style": "headline"},
        }, d),
        commands(
            ready("cmd_move", {"type": "computer.move", "x": {"absolute": 500}, "y": {"absolute": 240}}),
            ready("cmd_click", {"type": "computer.click", "button": "left", "at": [500, 240]}),
            ready("cmd_click_right", {
                "type": "computer.click", "button": "right", "count": 2, "x": {"absolute": 300}, "y": {"relative": -20},
            }),
            ready("cmd_drag", {"type": "computer.drag", "button": "left"}),
            ready("cmd_drag_move", {"type": "computer.move", "x": {"absolute": 500}, "y": {"relative": 100}}),
            ready("cmd_release", {"type": "computer.release"}),
            ready("cmd_scroll", {"type": "computer.scroll", "dy": -120, "dx": 0}),
            ready("cmd_press", {"type": "computer.press", "key": "enter"}),
            ready("cmd_hotkey", {"type": "computer.hotkey", "keys": ["cmd", "c"]}),
            ready("cmd_sleep", {"type": "computer.sleep", "ms": 200.0}),
            delay=d,
        ),
        commands(
            begin("cmd_text", "computer.text", begins_typing=True),
            delta("cmd_text", field="text", append="hel"),
            delta("cmd_text", field="text", append="lo "),
            delta("cmd_text", field="text", append="world"),
            ready("cmd_text", {"type": "computer.text", "text": "hello world"}),
            delay=d,
        ),
        Step({"type": "computer.safety.started", "check_id": "check_1"}, d),
        Step({"type": "computer.safety.finished", "check_id": "check_1", "outcome": "allowed"}, d),
        commands(begin("cmd_blocked", "computer.click"), delay=d),
        Step({"type": "computer.safety.started", "check_id": "check_2"}, d),
        Step({
            "type": "computer.safety.finished", "check_id": "check_2", "outcome": "blocked",
            "explanation": "Action: click Buy now\nReason: it would spend money",
        }, d),
        commands(cancelled("cmd_blocked", {"type": "computer.click", "button": "left", "at": [640, 400]}), delay=d),
        commands(
            ready("cmd_clear", {"type": "computer.clear"}),
            ready("cmd_finish", {"type": "computer.finish"}),
            delay=d,
        ),
    ]
