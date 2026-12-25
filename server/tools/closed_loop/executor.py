"""Turns `computer.*` commands into X11 input on the virtual desktop.

Coordinates in a command are pixels of the 1280x720 frame, which is the screen, so they are used as they are. The macOS
vocabulary is mapped onto the Linux desktop: cmd is ctrl and option is alt.
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

SCROLL_PIXELS_PER_TICK = 50
MAX_SLEEP_MS = 5000
TYPE_DELAY_MS = 8
CLICK_DELAY_MS = 40
SETTLE_SECONDS = 0.1
DRAG_STEPS = 5
REBIND_SECONDS = 0.2

KEYS = {
    "enter": "Return", "return": "Return", "tab": "Tab", "escape": "Escape", "esc": "Escape", "space": "space",
    "backspace": "BackSpace", "delete": "Delete", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next",
    "cmd": "ctrl", "command": "ctrl", "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "option": "alt", "shift": "shift",
    "`": "grave", "-": "minus", "=": "equal", "[": "bracketleft", "]": "bracketright", "\\": "backslash", ";": "semicolon",
    "'": "apostrophe", ",": "comma", ".": "period", "/": "slash",
}
BUTTONS = {"left": "1", "middle": "2", "right": "3"}


def key_name(key: str) -> str:
    key = key.strip().lower()
    if key in KEYS:
        return KEYS[key]
    if len(key) > 1 and key[0] == "f" and key[1:].isdigit():
        return key.upper()
    return key


def normalized_keys(keys: list[str]) -> tuple[str, ...]:
    return tuple(key_name(k).lower() for k in keys)


def clamp(value: float, size: int) -> int:
    return int(min(max(round(value), 0), size - 1))


@dataclass
class Pointer:
    x: int = 640
    y: int = 360


@dataclass
class Step:
    argv: list[str] | None = None
    sleep: float = 0.0
    program: str = "xdotool"


@dataclass
class Plan:
    steps: list[Step] = field(default_factory=list)
    pointer: tuple[int, int] | None = None
    ends_session: bool = False
    unsupported: str | None = None
    held: str | None = None


def axis(value: Any, current: int, size: int) -> int:
    if isinstance(value, (int, float)):
        return clamp(value, size)
    absolute = value.get("absolute") if isinstance(value, dict) else None
    relative = value.get("relative") if isinstance(value, dict) else None
    out = current if absolute is None else absolute
    return clamp(out + (relative or 0), size)


def type_step(text: str) -> Step:
    return Step(["type", "--delay", str(TYPE_DELAY_MS), "--clearmodifiers", "--", text])


def text_steps(text: str, spare: tuple[int, ...]) -> list[Step]:
    """xdotool types a character missing from the keymap by binding it to a scratch keycode and unbinding it right after the key
    event; the application can read the event after the unbinding and drop the character (seen with the last Chinese character of
    a string). So characters outside ASCII are bound to `spare` keycodes with xmodmap before the text is typed and stay bound."""
    if not spare or text.isascii():
        return [type_step(text)]
    chunks: list[tuple[list[str], str]] = []
    bound: list[str] = []
    chunk = ""
    for char in text:
        new = not char.isascii() and char not in bound
        if new and len(bound) == len(spare):
            chunks.append((bound, chunk))
            bound, chunk = [], ""
        if new:
            bound.append(char)
        chunk += char
    chunks.append((bound, chunk))
    steps: list[Step] = []
    for i, (chars, part) in enumerate(chunks):
        if i:
            steps.append(Step(sleep=REBIND_SECONDS))
        steps.append(Step([arg for code, c in zip(spare, chars) for arg in ("-e", f"keycode {code} = U{ord(c):04X} U{ord(c):04X}")], program="xmodmap"))
        steps.append(type_step(part))
    return steps


def plan(command: dict[str, Any], pointer: Pointer, size: tuple[int, int], held: str | None = None, spare: tuple[int, ...] = (), click_delay_ms: int = CLICK_DELAY_MS) -> Plan:
    kind = command["type"]
    width, height = size
    out = Plan(held=held)
    if kind == "computer.drag" and held:
        out.steps.append(Step(["mouseup", held]))
    if kind in ("computer.click", "computer.move", "computer.drag"):
        if "at" in command:
            x, y = clamp(command["at"][0], width), clamp(command["at"][1], height)
        else:
            x, y = axis(command.get("x"), pointer.x, width), axis(command.get("y"), pointer.y, height)
        if kind == "computer.move" and held:
            for k in range(1, DRAG_STEPS):
                out.steps.append(Step(["mousemove", str(round(pointer.x + (x - pointer.x) * k / DRAG_STEPS)), str(round(pointer.y + (y - pointer.y) * k / DRAG_STEPS))]))
        out.steps.append(Step(["mousemove", str(x), str(y)]))
        out.pointer = (x, y)
        if kind == "computer.click":
            count = max(1, int(command.get("count", 1)))
            out.steps.append(Step(["click", "--repeat", str(count), "--delay", str(click_delay_ms), BUTTONS.get(command.get("button", "left"), "1")]))
        elif kind == "computer.drag":
            out.steps.append(Step(["mousedown", BUTTONS.get(command.get("button", "left"), "1")]))
            out.held = BUTTONS.get(command.get("button", "left"), "1")
    elif kind == "computer.scroll":
        dx, dy = float(command.get("dx", 0)), float(command.get("dy", 0))
        for amount, positive, negative in ((dy, "5", "4"), (dx, "7", "6")):
            if amount:
                ticks = max(1, round(abs(amount) / SCROLL_PIXELS_PER_TICK))
                out.steps.append(Step(["click", "--repeat", str(ticks), "--delay", "15", positive if amount > 0 else negative]))
    elif kind in ("computer.text", "computer.type"):
        out.steps += text_steps(command["text"], spare)
    elif kind == "computer.press":
        key = command.get("key") or command.get("character")
        modifiers = [key_name(m) for m in command.get("modifiers", [])]
        out.steps.append(Step(["key", "--clearmodifiers", "+".join(modifiers + [key_name(key)])]))
    elif kind == "computer.hotkey":
        keys = command.get("keys") or [command["key"]]
        out.steps.append(Step(["key", "--clearmodifiers", "+".join(key_name(k) for k in keys)]))
    elif kind in ("computer.sleep", "computer.wait"):
        out.steps.append(Step(sleep=min(float(command.get("ms", command.get("milliseconds", 0))), MAX_SLEEP_MS) / 1000))
    elif kind == "computer.label":
        pass
    elif kind == "computer.release":
        if held:
            out.steps.append(Step(["mouseup", held]))
        out.held = None
    elif kind in ("computer.finish", "computer.stop", "computer.hangup"):
        out.ends_session = True
    else:
        out.unsupported = kind
    return out


@dataclass
class Executed:
    status: str
    code: str | None
    started: float
    finished: float
    pointer: tuple[int, int]


class Executor:
    def __init__(self, env: dict[str, str], size: tuple[int, int] = (1280, 720), click_delay_ms: int = CLICK_DELAY_MS, settle_seconds: float = SETTLE_SECONDS):
        self.env = env
        self.size = size
        self.click_delay_ms = click_delay_ms
        self.settle_seconds = settle_seconds
        self.pointer = Pointer()
        self.held: str | None = None
        self._spare: tuple[int, ...] | None = None

    def spare(self) -> tuple[int, ...]:
        """Keycodes with nothing bound in the display's keymap, minus one that xdotool keeps for its own scratch binding."""
        if self._spare is None:
            import subprocess

            out = subprocess.run(["xmodmap", "-pke"], env=self.env, capture_output=True, text=True).stdout
            free = [int(line.split()[1]) for line in out.splitlines() if line.startswith("keycode") and len(line.split()) <= 3]
            self._spare = tuple(free[1:-1])
        return self._spare

    async def run(self, command: dict[str, Any]) -> Executed:
        text = command.get("text") if command["type"] in ("computer.text", "computer.type") else None
        planned = plan(command, self.pointer, self.size, self.held, self.spare() if text and not text.isascii() else (), self.click_delay_ms)
        started = time.time()
        if planned.unsupported:
            return Executed("failed", "unsupported", started, time.time(), (self.pointer.x, self.pointer.y))
        for step in planned.steps:
            if step.sleep:
                await asyncio.sleep(step.sleep)
            elif step.argv:
                process = await asyncio.create_subprocess_exec(step.program, *step.argv, env=self.env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
                _, error = await process.communicate()
                if process.returncode:
                    return Executed("failed", "input_error", started, time.time(), (self.pointer.x, self.pointer.y))
        if planned.pointer:
            self.pointer.x, self.pointer.y = planned.pointer
        self.held = planned.held
        finished = time.time()
        if command["type"] not in ("computer.sleep", "computer.label", "computer.finish") and self.settle_seconds > 0:
            await asyncio.sleep(self.settle_seconds)
        return Executed("succeeded", None, started, finished, (self.pointer.x, self.pointer.y))
