"""The line-based command text the model is prompted to write, and the streaming parser that turns it into
`computer.commands` updates.

Grammar, one command per line. Coordinates are X,Y on a 0..1000 grid over the picture the model saw. The model
writes each unit's text separately and may leave a space inside a number that straddles two units, so spaces
inside X,Y are ignored.

    click X,Y | double X,Y | rclick X,Y | move X,Y
    click "description" | double "description" | rclick "description" | move "description"
    look X,Y | look X,Y,W,H   ask for a closer look: not a command, it comes out as a `look` update with the centre and
                              the size (None without W,H) in frame pixels
    scroll DY[,DX]            pixels, positive scrolls down
    type "text" | say "text"  the closing quote may be left out, then the line ends the text
    press KEY | hotkey KEY+KEY | wait MS | finish

A point verb with a description instead of X,Y is not a command yet: it comes out as a `ground` update holding the
command without its position and the description, and whoever resolves the description on the frame the command was
decided from completes it with `place`. The closing quote of a description ends the line.

A command is announced with `begin` when its verb is read, `delta` carries typed or spoken text as it
arrives, and `ready` closes it. Every update carries the capture time of the frame the command was
decided from, which is the frame of the unit in which the verb appeared.
"""

import re
from dataclasses import dataclass, field
from typing import Any

GRID = 1000.0
LABEL_ID = "status"
LABEL_AT = (0.02, 0.04)

POINT_VERBS = {
    "click": ("computer.click", {"button": "left"}),
    "double": ("computer.click", {"button": "left", "count": 2}),
    "rclick": ("computer.click", {"button": "right"}),
    "move": ("computer.move", {}),
}
TEXT_VERBS = {"type": "computer.text", "say": "computer.label"}
KEY_ALIASES = {"return": "enter", "esc": "escape", "command": "cmd", "control": "ctrl", "option": "alt"}
ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}
POINT = re.compile(r"(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)")
LOOK = re.compile(r"(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)(?:,(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?))?")


@dataclass(frozen=True)
class Region:
    """A rectangle of the frame in frame pixels. When a frame is viewed through one, the 0..1000 grid spans it."""

    x: int
    y: int
    w: int
    h: int

    def to_frame(self, gx: float, gy: float) -> tuple[float, float]:
        return self.x + min(max(gx, 0.0), GRID) / GRID * self.w, self.y + min(max(gy, 0.0), GRID) / GRID * self.h

    def from_frame(self, px: float, py: float) -> tuple[float, float]:
        return (px - self.x) / self.w * GRID, (py - self.y) / self.h * GRID


@dataclass(frozen=True)
class FrameRef:
    capture_ntp_ms: int | None
    width: int
    height: int
    seq: int | None = None
    basis: str | None = None
    region: Region | None = None


@dataclass
class _Open:
    command_id: str
    verb: str
    frame: FrameRef
    quoted: bool = False
    started: bool = False
    text: str = ""
    escape: bool = False


@dataclass
class CommandParser:
    """Feed model text in any chunking; `feed` returns the updates the new text completed."""

    next_id: int = 1
    rejected: list[str] = field(default_factory=list)
    _line: str = ""
    _line_frame: FrameRef = FrameRef(None, 1, 1)
    _open: _Open | None = None

    def feed(self, text: str, frame: FrameRef) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for char in text:
            self._char(char, frame, out)
        return out

    def finish_line(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        self._end_line(out)
        return out

    def cancel(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if self._open is not None:
            open_ = self._open
            kind = TEXT_VERBS.get(open_.verb)
            if open_.started and kind:
                out.append(_update(open_.frame, op="cancelled", command_id=open_.command_id, command={"type": kind}))
        self._open = None
        self._line = ""
        return out

    def _char(self, char: str, frame: FrameRef, out: list[dict[str, Any]]) -> None:
        if self._open is not None:
            self._text_char(char, out)
            return
        if char == "\n":
            self._end_line(out)
            return
        if not self._line.strip() and not char.isspace():
            self._line_frame = frame
        self._line += char
        stripped = self._line.lstrip()
        verb, space, rest = stripped.partition(" ")
        verb = verb.lower()
        if space and verb in TEXT_VERBS:
            self._begin_text(verb, rest, out)
        elif space and verb in POINT_VERBS and char == '"' and len(rest.strip()) > 2 and rest.strip().startswith('"'):
            self._end_line(out)

    def _begin_text(self, verb: str, rest: str, out: list[dict[str, Any]]) -> None:
        rest = rest.lstrip()
        if not rest:
            return
        open_ = _Open(self._new_id(), verb, self._line_frame, quoted=rest.startswith('"'))
        self._open = open_
        self._line = ""
        out.append(self._begin(open_))
        open_.started = True
        for char in rest[1:] if open_.quoted else rest:
            self._text_char(char, out)

    def _begin(self, open_: _Open) -> dict[str, Any]:
        if open_.verb == "type":
            return _update(open_.frame, op="begin", command_id=open_.command_id, command_type="computer.text", begins_typing=True)
        return _update(open_.frame, op="begin", command_id=open_.command_id, command_type="computer.label")

    def _text_char(self, char: str, out: list[dict[str, Any]]) -> None:
        open_ = self._open
        assert open_ is not None
        if open_.escape:
            open_.escape = False
            self._append(ESCAPES.get(char, char), out)
        elif char == "\\" and open_.quoted:
            open_.escape = True
        elif char == '"' and open_.quoted:
            self._close_text(out)
        elif char == "\n":
            self._close_text(out)
        else:
            self._append(char, out)

    def _append(self, char: str, out: list[dict[str, Any]]) -> None:
        open_ = self._open
        assert open_ is not None
        open_.text += char
        if out and out[-1]["op"] == "delta" and out[-1]["command_id"] == open_.command_id:
            out[-1]["append"] += char
        else:
            out.append(_update(open_.frame, op="delta", command_id=open_.command_id, field="text", append=char))

    def _close_text(self, out: list[dict[str, Any]]) -> None:
        open_ = self._open
        assert open_ is not None
        self._open = None
        text = open_.text
        if open_.verb == "type":
            command: dict[str, Any] = {"type": "computer.text", "text": text}
        else:
            x, y = LABEL_AT
            command = {
                "type": "computer.label", "id": LABEL_ID, "at": [round(x * open_.frame.width), round(y * open_.frame.height)],
                "text": text, "style": {"color": "white", "text_style": "title1"},
            }
        out.append(_update(open_.frame, op="ready", command_id=open_.command_id, command=command))

    def _end_line(self, out: list[dict[str, Any]]) -> None:
        line, self._line = self._line.strip(), ""
        if self._open is not None:
            self._close_text(out)
            return
        if line:
            self._plain(line, self._line_frame, out)

    def _plain(self, line: str, frame: FrameRef, out: list[dict[str, Any]]) -> None:
        verb, _, rest = line.partition(" ")
        verb = verb.lower()
        if verb == "look":
            looked = LOOK.fullmatch(re.sub(r"\s+", "", rest))
            if not looked:
                self.rejected.append(line)
                return
            cx, cy = _point(float(looked[1]), float(looked[2]), frame)
            size = None
            if looked[3] is not None:
                span = _span(frame)
                size = [_axis(float(looked[3]), span[0]), _axis(float(looked[4]), span[1])]
            out.append(_update(frame, op="look", center=[cx, cy], size=size))
            return
        if verb in POINT_VERBS and not POINT.fullmatch(re.sub(r"\s+", "", rest)):
            target = _description(rest)
            if not any(char.isalpha() for char in target):
                self.rejected.append(line)
                return
            kind, fields = POINT_VERBS[verb]
            out.append(_update(frame, op="ground", command_id=self._new_id(), command={"type": kind, **fields}, target=target))
            return
        command = _build(verb, rest.strip(), frame)
        if command is None:
            self.rejected.append(line)
            return
        command_id = self._new_id()
        out.append(_update(frame, op="ready", command_id=command_id, command=command))

    def _new_id(self) -> str:
        command_id = f"cmd_{self.next_id}"
        self.next_id += 1
        return command_id


def _update(frame: FrameRef, **fields: Any) -> dict[str, Any]:
    if frame.capture_ntp_ms is not None:
        fields["input_video_capture_ntp_ms"] = frame.capture_ntp_ms
    return fields


def _description(rest: str) -> str:
    rest = rest.strip()
    if rest.startswith('"'):
        rest = rest[1:].split('"')[0]
    return rest.strip()


def place(command: dict[str, Any], x: float, y: float) -> dict[str, Any]:
    """The command of a `ground` update with its position in frame pixels."""
    if command["type"] == "computer.move":
        return {**command, "x": {"absolute": round(x)}, "y": {"absolute": round(y)}}
    return {**command, "at": [round(x), round(y)]}


def _axis(value: float, size: float) -> float:
    return min(max(value, 0.0), GRID) / GRID * size


def _span(frame: FrameRef) -> tuple[float, float]:
    return (frame.width, frame.height) if frame.region is None else (frame.region.w, frame.region.h)


def _point(gx: float, gy: float, frame: FrameRef) -> tuple[float, float]:
    if frame.region is not None:
        return frame.region.to_frame(gx, gy)
    return _axis(gx, frame.width), _axis(gy, frame.height)


def _build(verb: str, rest: str, frame: FrameRef) -> dict[str, Any] | None:
    if verb in POINT_VERBS:
        match = POINT.fullmatch(re.sub(r"\s+", "", rest))
        if not match:
            return None
        kind, fields = POINT_VERBS[verb]
        x, y = _point(float(match[1]), float(match[2]), frame)
        if kind == "computer.move":
            return {"type": kind, "x": {"absolute": round(x)}, "y": {"absolute": round(y)}}
        return {"type": kind, **fields, "at": [round(x), round(y)]}
    if verb == "scroll":
        numbers = re.fullmatch(r"(-?\d+)(?:\s*,\s*(-?\d+))?", rest)
        if not numbers:
            return None
        return {"type": "computer.scroll", "dy": int(numbers[1]), "dx": int(numbers[2] or 0)}
    if verb == "press":
        key = _key(rest)
        return {"type": "computer.press", "key": key} if key else None
    if verb == "hotkey":
        keys = [_key(part) for part in rest.split("+")]
        return {"type": "computer.hotkey", "keys": keys} if keys and all(keys) else None
    if verb == "wait":
        return {"type": "computer.sleep", "ms": float(rest)} if re.fullmatch(r"\d+(?:\.\d+)?", rest) else None
    if verb == "finish" and not rest:
        return {"type": "computer.finish"}
    return None


def _key(text: str) -> str | None:
    key = text.strip().lower()
    key = KEY_ALIASES.get(key, key)
    return key if re.fullmatch(r"[a-z0-9]+|[^\sa-z0-9]", key) else None
