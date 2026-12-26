"""Turns recorded pyautogui code into plain actions. The code is parsed, never run.

Points are fractions of the screen and scroll steps count down and right as positive. The kinds are click (at, button,
count), drag (from, to, button), scroll (at, dx, dy), keys (keys, times), type (text), move (at), wait and finish
(status). `hold` lists the keys held down during a click, drag or scroll.
"""

import ast
import warnings

from sd_server.native.format import KEYS
from sd_server.native.format import MODIFIERS as HELD

CLICKS = {
    "click": ("left", 1), "doubleClick": ("left", 2), "tripleClick": ("left", 3), "rightClick": ("right", 1), "middleClick": ("middle", 1),
}
MODIFIERS = {
    "ctrl", "ctrlleft", "ctrlright", "alt", "altleft", "altright", "shift", "shiftleft", "shiftright", "win", "winleft", "winright",
    "command", "cmd", "option", "super", "fn",
}
NAMES = {
    "return": "enter", "esc": "escape", "shiftright": "shift",
    "unknown (187)": "=", "unknown (189)": "-", "unknown (190)": ".", "unknown (191)": "/", "unknown (192)": "`",
}


class Unreadable(ValueError):
    pass


def calls(code: str) -> list[tuple[str, list, dict]]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            lines = ast.parse(code.strip()).body
    except (SyntaxError, ValueError) as error:
        raise Unreadable(str(error)) from None
    found = []
    for line in lines:
        if isinstance(line, ast.Import):
            continue
        call = line.value if isinstance(line, ast.Expr) else None
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)):
            raise Unreadable(ast.unparse(line)[:80])
        try:
            args = [ast.literal_eval(value) for value in call.args]
            named = {word.arg: ast.literal_eval(word.value) for word in call.keywords}
        except ValueError:
            raise Unreadable(ast.unparse(line)[:80]) from None
        found.append((f"{call.func.value.id}.{call.func.attr}", args, named))
    return found


def typed(text):
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace") if isinstance(text, str) else text


def read_actions(code: str, size: tuple[float, float] = (1, 1)) -> list[dict]:
    actions, held, pointer, start = [], [], None, None
    pressed = moved = fresh = False

    def point(args, named):
        x, y = args[:2] if len(args) > 1 else (named.get("x"), named.get("y"))
        return pointer if x is None or y is None else [x / size[0], y / size[1]]

    def add(kind, **fields):
        nonlocal moved, fresh
        if kind == "click" and fields["at"] is None or kind == "drag" and fields["from"] is None:
            raise Unreadable(f"a {kind} without a place")
        if held and kind in ("click", "drag", "scroll"):
            fields["hold"] = list(held)
        actions.append({"kind": kind, **fields})
        moved = fresh = False

    for name, args, named in calls(code):
        module, _, call = name.partition(".")
        if module not in ("pyautogui", "computer", "time"):
            raise Unreadable(name)
        if call in CLICKS:
            button, count = CLICKS[call]
            pointer = point(args, named)
            add("click", at=pointer, button=named.get("button", button), count=named.get("clicks", count))
        elif call == "moveTo":
            pointer, moved = point(args, named), True
        elif call == "dragTo":
            start, pointer = pointer, point(args, named)
            add("drag", **{"from": start, "to": pointer, "button": named.get("button", "left")})
        elif call == "mouseDown":
            start = pointer = point(args, named)
            pressed = True
        elif call == "mouseUp" and pressed:
            pointer, pressed = point(args, named), False
            if pointer == start:
                add("click", at=pointer, button="left", count=1)
            else:
                add("drag", **{"from": start, "to": pointer, "button": "left"})
        elif call in ("scroll", "hscroll"):
            steps = args[0] if args else named["clicks"]
            pointer = point(args[1:], named)
            add("scroll", at=pointer, dx=steps if call == "hscroll" else 0, dy=0 if call == "hscroll" else -steps)
        elif call == "keyDown":
            held.append(args[0].lower())
            fresh = True
        elif call == "keyUp":
            if fresh:
                add("keys", keys=list(held), times=1)
            if args[0].lower() in held:
                held.remove(args[0].lower())
        elif call == "hotkey":
            add("keys", keys=[key.lower() for key in (args[0] if isinstance(args[0], list) else args)], times=1)
        elif call == "press":
            keys = args[0] if args else named["keys"]
            for key in [keys] if isinstance(keys, str) else keys:
                add("keys", keys=[key.lower()], times=named.get("presses", args[1] if len(args) > 1 else 1))
        elif call in ("write", "typewrite"):
            if text := typed(args[0] if args else named["message"]):
                add("type", text=text)
        elif call == "terminate":
            add("finish", status=args[0] if args else named["status"])
        elif call not in ("sleep", "wait"):
            raise Unreadable(name)
    if pressed or held:
        raise Unreadable("a button or key is left down")
    if moved:
        add("move", at=pointer)
    return actions or [{"kind": "wait"}]


def joined(actions: list[dict]) -> list[dict]:
    """Joins what the recording has in one step, without a screen in between.

    Enter right behind typed text becomes a part of it: a line break in a text is the Enter key (docs/design/model-format.md). Scrolls
    become one, and if fingers on a trackpad drifted at most half as far to the side, that is dropped.
    """
    found = []
    for action in actions:
        last = found[-1] if found else {"kind": None}
        if action.get("keys") == ["enter"] and last["kind"] == "type":
            found[-1] = last | {"text": last["text"] + "\n" * action["times"]}
        elif action["kind"] == last["kind"] == "scroll":
            found[-1] = last | {way: last[way] + action[way] for way in ("dx", "dy")}
        else:
            found.append(action)
    return [action | {"dx": 0} if action["kind"] == "scroll" and 2 * abs(action["dx"]) <= abs(action["dy"]) else action for action in found]


def points(step: dict) -> list[list[float]]:
    return [action[key] for action in step["actions"] or [] for key in ("at", "from", "to") if action.get(key)]


def key_name(name: str, system: str) -> str | None:
    """The key as docs/design/model-format.md names it, or None if the name is unknown or the format has no such key.

    `cmd` stands for the Windows key in recordings from Windows. The delete key of a Mac erases backward.
    """
    if system == "Darwin" and name == "delete":
        return "backspace"
    if system != "Darwin" and name == "cmd":
        return None
    name = NAMES.get(name, name)
    return name if name in KEYS else None


def press(keys: list[str], system: str) -> str | None:
    """The same keys as docs/design/model-format.md writes them, or None if they are not held modifiers and one other key."""
    names = [key_name(key, system) for key in keys]
    held, plain = [name for name in HELD if name in names], [name for name in names if name not in HELD]
    return "+".join(held + plain) if len(plain) == 1 and plain[0] else None


def label(action: dict) -> str:
    kind = action["kind"]
    if kind == "click":
        named = {("left", 1): "click", ("left", 2): "double click", ("left", 3): "triple click", ("right", 1): "right click"}
        return named.get((action["button"], action["count"]), "other click")
    if kind == "keys":
        return "shortcut" if len(action["keys"]) > 1 or set(action["keys"]) & MODIFIERS else "key"
    if kind == "scroll":
        return "sideways scroll" if action["dx"] else "scroll"
    return kind
