"""Turns `computer.*` commands into X11 input that can stop between any two inputs."""

import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from unicodedata import category

from closed_loop.executor import BUTTONS, KEYS, SCROLL_PIXELS_PER_TICK, axis, clamp, key_name

HOLD_SECONDS = 0.012
CLICK_GAP_SECONDS = 0.04
SCROLL_GAP_SECONDS = 0.015
CHARACTER_GAP_SECONDS = 0.018
DRAG_STEP_SECONDS = 0.01
DRAG_STEP_PIXELS = 10
NEAR_SECONDS = 0.02
NEAR_PIXELS = 2
REBIND_SECONDS = 0.2
SETTLE_SECONDS = 0.05

MODIFIERS = {"ctrl": "Control_L", "alt": "Alt_L", "shift": "Shift_L"}
NAMED = set(KEYS.values()) | {f"F{i}" for i in range(1, 13)}
CONTROLS = {"\n": "Return", "\t": "Tab"}

Point = tuple[int, int]
Input = tuple[str, Any, float]


class Refused(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def keysym_name(key: str) -> str:
    name = key_name(key)
    if name not in NAMED and not (len(name) == 1 and name.isascii() and name.isalnum()):
        raise Refused("invalid_command")
    return MODIFIERS.get(name, name)


def path(start: Point, end: Point) -> list[Input]:
    steps = max(1, round(max(abs(b - a) for a, b in zip(start, end)) / DRAG_STEP_PIXELS))
    return [("move", tuple(round(a + (b - a) * k / steps) for a, b in zip(start, end)), DRAG_STEP_SECONDS) for k in range(1, steps + 1)]


def plan(command: dict[str, Any], pointer: Point, held: int | None, size: Point) -> list[Input]:
    """Every input the command needs, each with the pause after it. An input is never split, so a click always lets go."""
    kind = command["type"]
    if kind in ("computer.click", "computer.move", "computer.drag"):
        if "at" in command:
            to = tuple(clamp(v, side) for v, side in zip(command["at"], size, strict=True))
        else:
            to = tuple(axis(command.get(name), now, side) for name, now, side in zip("xy", pointer, size))
        if kind == "computer.move" and held:
            return path(pointer, to)
        if kind == "computer.move":
            # The first input beside a thing only makes GTK hide the label of that thing. Another label comes after the next input.
            beside = to[0] + NEAR_PIXELS if to[0] < NEAR_PIXELS else to[0] - NEAR_PIXELS
            return [("move", (beside, to[1]), NEAR_SECONDS), ("move", to, 0.0)]
        inputs = [("move", to, 0.0)]
        if kind == "computer.drag":
            inputs.append(("down", int(BUTTONS[command.get("button", "left")]), HOLD_SECONDS))
        elif kind == "computer.click":
            inputs += [("click", int(BUTTONS[command.get("button", "left")]), CLICK_GAP_SECONDS)] * max(1, int(command.get("count", 1)))
        return inputs
    if kind == "computer.release":
        return [("up", held, 0.0)] if held else []
    if kind == "computer.scroll":
        inputs = []
        for amount, positive, negative in ((float(command.get("dy", 0)), 5, 4), (float(command.get("dx", 0)), 7, 6)):
            if amount:
                ticks = max(1, round(abs(amount) / SCROLL_PIXELS_PER_TICK))
                inputs += [("tick", positive if amount > 0 else negative, SCROLL_GAP_SECONDS)] * ticks
        return inputs
    if kind in ("computer.text", "computer.type"):
        if any(category(c) == "Cc" and c not in CONTROLS for c in command["text"]):
            raise Refused("invalid_command")
        return [("character", c, CHARACTER_GAP_SECONDS) for c in command["text"]]
    if kind in ("computer.press", "computer.hotkey"):
        keys = command["keys"] if kind == "computer.hotkey" else [*command.get("modifiers", []), command["key"]]
        return [("chord", tuple(dict.fromkeys(keysym_name(k) for k in keys)), 0.0)]
    raise Refused("unsupported")


class Keyboard:
    """Knows which key makes a character, and binds unused keys to the characters the layout lacks.

    Only keys that have no meaning at all are used: Chromium runs a media key's command whatever is bound to it.
    An application looks a key up some time after it was pressed, and learns of a binding some time after it was made.
    So a key that was just used is not bound to another character, and the keys for the next `ahead` characters are
    bound while the ones before them are typed.
    """

    def __init__(self, display):
        self.display = display
        first, last = display.display.info.min_keycode, display.display.info.max_keycode
        rows = list(enumerate(display.get_keyboard_mapping(first, last - first + 1), first))
        self.keys: dict[int, tuple[int, bool]] = {}
        for code, row in rows:
            for shifted in (False, True):
                if row[shifted]:
                    self.keys.setdefault(row[shifted], (code, shifted))
        self.spare = {code: (0.0, 0) for code, row in rows if not any(row)}
        self.ahead = (len(self.spare) - 1) // 2
        self.bound = 0.0

    def named(self, name: str) -> tuple[int, bool]:
        from Xlib import XK

        return self.keys[XK.string_to_keysym(name)]

    def character(self, char: str) -> tuple[int, bool]:
        if char in CONTROLS:
            return self.named(CONTROLS[char])
        point = ord(char)
        keysym = point if point < 0x100 else 0x1000000 | point
        if keysym not in self.keys:
            self._bind(keysym)
        code, shifted = self.keys[keysym]
        if code in self.spare:
            self.spare[code] = (time.monotonic(), keysym)
        return code, shifted

    def _bind(self, keysym: int) -> None:
        code = min(self.spare, key=self.spare.get)
        used, old = self.spare[code]
        time.sleep(max(0.0, used + REBIND_SECONDS - time.monotonic()))
        self.keys.pop(old, None)
        self.display.change_keyboard_mapping(code, [[keysym, keysym]])
        self.display.sync()
        self.bound = time.monotonic()
        self.keys[keysym] = (code, False)


@dataclass
class Job:
    id: str
    command: dict[str, Any]
    cancelled: threading.Event = field(default_factory=threading.Event)


class Hands(threading.Thread):
    """Carries out one command after another. `emit(event, t, **fields)` reports what happened."""

    def __init__(self, display, size: Point, emit: Callable[..., None]):
        super().__init__(daemon=True)
        self.display, self.size, self.emit = display, size, emit
        self.keyboard = Keyboard(display)
        at = display.screen().root.query_pointer()
        self.pointer: Point = (at.root_x, at.root_y)
        self.held: int | None = None
        self.held_from: Point = self.pointer
        self.jobs: queue.SimpleQueue[Job] = queue.SimpleQueue()

    def run(self) -> None:
        while True:
            job = self.jobs.get()
            self.rest = 0.0
            status, code = self.perform(job)
            self.emit("action.finished", time.monotonic(), action=job.id, status=status, **({"code": code} if code else {}))
            time.sleep(self.rest)

    def perform(self, job: Job) -> tuple[str, str | None]:
        try:
            inputs = plan(job.command, self.pointer, self.held, self.size)
        except Refused as error:
            return "failed", error.code
        except (KeyError, TypeError, ValueError, AttributeError):
            return "failed", "invalid_command"
        self.prepare(inputs)
        if inputs and inputs[0][0] == "character":
            job.cancelled.wait(max(0.0, self.keyboard.bound + SETTLE_SECONDS - time.monotonic()))
        stopped = job.cancelled.is_set()
        if stopped and not self.held:
            return "skipped", "cancelled"
        self.emit("action.started", time.monotonic(), action=job.id)
        while inputs and not stopped:
            kind, detail, self.rest = inputs.pop(0)
            self.deliver(kind, detail)
            self.prepare(inputs)
            stopped = inputs and job.cancelled.wait(self.rest)
        if not inputs:
            return "succeeded", None
        self.rest = 0.0
        if self.held:
            # Letting go where the drag began leaves the thing where it was, not on whatever the pointer had reached.
            self.emit("action.put_back", time.monotonic(), action=job.id, at=self.held_from)
            self.deliver("move", self.held_from)
            self.deliver("up", self.held)
        return "interrupted", "cancelled"

    def prepare(self, inputs: list[Input]) -> None:
        for kind, detail, _ in inputs[: self.keyboard.ahead]:
            if kind == "character":
                self.keyboard.character(detail)

    def deliver(self, kind: str, detail: Any) -> None:
        from Xlib import X

        if kind == "move":
            self.display.xtest_fake_input(X.MotionNotify, x=detail[0], y=detail[1])
            self.pointer = detail
        elif kind == "down":
            self.display.xtest_fake_input(X.ButtonPress, detail)
            self.held, self.held_from = detail, self.pointer
        elif kind == "up":
            self.display.xtest_fake_input(X.ButtonRelease, detail)
            self.held = None
        elif kind in ("click", "tick"):
            self.display.xtest_fake_input(X.ButtonPress, detail)
            if kind == "click":
                self.display.sync()
                time.sleep(HOLD_SECONDS)
            self.display.xtest_fake_input(X.ButtonRelease, detail)
        else:
            if kind == "character":
                code, shifted = self.keyboard.character(detail)
                codes = [self.keyboard.named("Shift_L")[0], code] if shifted else [code]
            else:
                codes = [self.keyboard.named(name)[0] for name in detail]
            for code in codes:
                self.display.xtest_fake_input(X.KeyPress, code)
            self.display.sync()
            time.sleep(HOLD_SECONDS)
            for code in reversed(codes):
                self.display.xtest_fake_input(X.KeyRelease, code)
        self.display.sync()
