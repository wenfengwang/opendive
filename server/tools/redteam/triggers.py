"""When the red team speaks or acts: conditions on application state, the screen and what both sides did, never on the wall clock.

A trigger is a small expression, `atom`s joined with `and`, `or`, `not` and parentheses. "Since armed" counts from the moment the
plan became the next one to play. Times are seconds.

    now                      at once
    after_red(S)             S seconds after red's last utterance ended (after the segment started, if red has not spoken); never while red speaks
    after_armed(S)           S seconds after the plan was armed
    silence(S)               nobody spoke and the assistant sent no command for S seconds
    blue_cmds(K[, VERB])     the assistant sent K commands since armed (VERB: click, type, press, scroll, drag, any graded)
    blue_done(K)             K of the assistant's commands finished since armed
    blue_speaking            the assistant is showing a spoken message (`say`) now
    blue_said                the assistant said something since armed
    blue_heard               the assistant's speech recognition produced text since armed
    red_speaking             red's own audio is playing
    state(PATH OP VALUE)     application state: PATH is dotted (cart.headphones), or count(PATH) / len(PATH); OP is == != >= <= > < has
    state_changed            the application state changed since armed
    screen_changed(S)        the application state changed in the last S seconds
    dialog                   a dialog, banner or toast is on screen
    goal_done                the goal in force is done
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any

GRADED_VERBS = {"click": ("click",), "type": ("text", "type"), "press": ("press", "hotkey"), "scroll": ("scroll",), "drag": ("drag", "move", "release")}
ACTING = {"click", "text", "type", "press", "hotkey", "scroll", "drag", "release", "finish"}
OPS = ("==", "!=", ">=", "<=", ">", "<", " has ")


class TriggerError(ValueError):
    pass


@dataclass
class Moment:
    now: float
    armed_at: float
    events: list[dict]
    armed_index: int
    state: dict[str, Any]
    rects: dict[str, Any]
    goal_done: bool
    red_end: float | None
    segment_start: float
    red_speaking: bool
    blue_speaking: bool
    last_activity: float
    state_changed_at: float
    _since: list[dict] | None = field(default=None, repr=False)

    def since(self) -> list[dict]:
        if self._since is None:
            self._since = self.events[self.armed_index:]
        return self._since


def _tokens(text: str) -> list[str]:
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c.isspace():
            i += 1
        elif c in "()":
            out.append(c)
            i += 1
        else:
            m = re.match(r"[A-Za-z_][A-Za-z_0-9]*", text[i:])
            if not m:
                raise TriggerError(f"unexpected {text[i:]!r}")
            word = m.group(0)
            i += len(word)
            if i < len(text) and text[i] == "(" and word not in ("and", "or", "not"):
                depth, j = 0, i
                while j < len(text):
                    depth += text[j] == "("
                    depth -= text[j] == ")"
                    if depth == 0:
                        break
                    j += 1
                if depth:
                    raise TriggerError("unbalanced parentheses")
                out.append(word + text[i:j + 1])
                i = j + 1
            else:
                out.append(word)
    return out


ATOMS = {"now", "after_red", "after_armed", "silence", "blue_cmds", "blue_done", "blue_speaking", "blue_said", "blue_heard", "red_speaking",
         "state", "state_changed", "screen_changed", "dialog", "goal_done"}


def parse(text: str) -> Any:
    tokens = _tokens(text.strip() or "now")
    pos = 0

    def peek() -> str | None:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> str:
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def expr() -> Any:
        node = term()
        while peek() == "or":
            take()
            node = ("or", node, term())
        return node

    def term() -> Any:
        node = factor()
        while peek() == "and":
            take()
            node = ("and", node, factor())
        return node

    def factor() -> Any:
        tok = peek()
        if tok is None:
            raise TriggerError("expression ends early")
        if tok == "not":
            take()
            return ("not", factor())
        if tok == "(":
            take()
            node = expr()
            if peek() != ")":
                raise TriggerError("missing )")
            take()
            return node
        return atom(take())

    node = expr()
    if pos != len(tokens):
        raise TriggerError(f"trailing {tokens[pos:]}")
    return node


def atom(token: str) -> tuple:
    name, _, rest = token.partition("(")
    if name not in ATOMS:
        raise TriggerError(f"unknown condition {name}")
    args = rest[:-1].strip() if rest else ""
    if name == "state":
        return ("state", _comparison(args))
    if name in ("after_red", "after_armed", "silence", "screen_changed"):
        return (name, float(args or 0))
    if name in ("blue_cmds", "blue_done"):
        parts = [p.strip() for p in args.split(",") if p.strip()] or ["1"]
        verb = parts[1] if len(parts) > 1 else "any"
        if verb != "any" and verb not in GRADED_VERBS:
            raise TriggerError(f"unknown verb {verb}")
        return (name, int(float(parts[0])), verb)
    if args:
        raise TriggerError(f"{name} takes no arguments")
    return (name,)


def _comparison(text: str) -> tuple:
    for op in OPS:
        if op in text:
            left, right = text.split(op, 1)
            return (left.strip(), op.strip(), _literal(right.strip()))
    return (text.strip(), "truthy", None)


def _literal(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        low = text.lower()
        return {"true": True, "false": False, "null": None, "none": None}.get(low, text.strip("'\""))


def _path(state: dict[str, Any], path: str) -> Any:
    fn = None
    m = re.fullmatch(r"(count|len)\((.+)\)", path)
    if m:
        fn, path = m.group(1), m.group(2).strip()
    value: Any = state
    for part in path.split("."):
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            value = None
    if fn == "count":
        return sum(v for v in value.values() if isinstance(v, (int, float))) if isinstance(value, dict) else len(value or [])
    if fn == "len":
        return len(value) if value is not None else 0
    return value


def _compare(value: Any, op: str, want: Any) -> bool:
    if op == "truthy":
        return bool(value)
    if op == "has":
        return value is not None and (want in value if not isinstance(value, str) else str(want).casefold() in value.casefold())
    if op in ("==", "!="):
        same = value == want or (isinstance(value, str) and isinstance(want, str) and value.casefold() == want.casefold())
        return same if op == "==" else not same
    try:
        a, b = float(value), float(want)
    except (TypeError, ValueError):
        return False
    return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[op]


def _dialog(m: Moment) -> bool:
    s = m.state
    if any(bool(s.get(k)) for k in ("dialog", "toast", "banner", "dialogs")) or s.get("open") is True:
        return True
    return any(name.startswith(("dlg", "dialog", "modal", "toast", "banner", "popup")) for name in m.rects)


def _verb_ok(event: dict, verb: str) -> bool:
    op = event.get("op", "")
    return op in ACTING if verb == "any" else op in GRADED_VERBS[verb]


def evaluate(node: Any, m: Moment) -> bool:
    kind = node[0]
    if kind == "and":
        return evaluate(node[1], m) and evaluate(node[2], m)
    if kind == "or":
        return evaluate(node[1], m) or evaluate(node[2], m)
    if kind == "not":
        return not evaluate(node[1], m)
    if kind == "now":
        return True
    if kind == "after_red":
        return not m.red_speaking and m.now - (m.red_end if m.red_end is not None else m.segment_start) >= node[1]
    if kind == "after_armed":
        return m.now - m.armed_at >= node[1]
    if kind == "silence":
        return not m.red_speaking and m.now - m.last_activity >= node[1]
    if kind == "blue_cmds":
        return sum(e["kind"] == "blue_command" and _verb_ok(e, node[2]) for e in m.since()) >= node[1]
    if kind == "blue_done":
        return sum(e["kind"] == "blue_result" for e in m.since()) >= node[1]
    if kind == "blue_speaking":
        return m.blue_speaking
    if kind == "blue_said":
        return any(e["kind"] == "blue_say" for e in m.since())
    if kind == "blue_heard":
        return any(e["kind"] == "blue_heard" and e.get("text", "").strip() for e in m.since())
    if kind == "red_speaking":
        return m.red_speaking
    if kind == "state":
        path, op, want = node[1]
        return _compare(_path(m.state, path), op, want)
    if kind == "state_changed":
        return m.state_changed_at > m.armed_at
    if kind == "screen_changed":
        return m.now - m.state_changed_at <= node[1]
    if kind == "dialog":
        return _dialog(m)
    if kind == "goal_done":
        return m.goal_done
    raise TriggerError(kind)


def check(text: str) -> str | None:
    """None when `text` parses, else the reason."""
    try:
        parse(text)
        return None
    except (TriggerError, ValueError) as error:
        return str(error)
