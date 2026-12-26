"""What the model sees and what it writes, as tokens. The rules are in docs/design/model-format.md."""

import json
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from itertools import chain, pairwise
from pathlib import Path
from typing import Any, Literal, Protocol, get_args
from unicodedata import east_asian_width

from ..protocol import RESULT_CODE, RESULT_STATUSES

IGNORE = -100
GRID = 1000
VIEW_POSITIONS = 64
AUDIO_POSITIONS_PER_SECOND = 10
SCROLL_PIXELS_PER_TICK = 50

UNIT, UNIT_END = "<unit>", "</unit>"
IMAGE, IMAGE_END = "<image>", "</image>"
TILE, TILE_END = "<slice>", "</slice>"
RESULT, RESULT_END = "<tool_response>", "</tool_response>"
THINK, THINK_END = "<think>", "</think>"
ACTION, ACTION_END = "<tool_call>", "</tool_call>"
SPEAK, SPEECH_END = "<|speak|>", "<|turn_eos|>"
LISTEN, REPLY_END = "<|listen|>", "<|chunk_eos|>"
SYSTEM, SYSTEM_END = "<|im_start|>", "<|im_end|>"
VOICE, VOICE_END = "<|audio_start|>", "<|audio_end|>"
VIEW_SLOT, AUDIO_SLOT = "<unk>", "<|audio|>"
CONTROLS = (UNIT, UNIT_END, IMAGE, IMAGE_END, TILE, TILE_END, RESULT, RESULT_END, THINK, THINK_END,
            ACTION, ACTION_END, SPEAK, SPEECH_END, LISTEN, REPLY_END, SYSTEM, SYSTEM_END, VOICE, VOICE_END,
            VIEW_SLOT, AUDIO_SLOT)

PROMPT = """You hear the user and see their screen, one short step at a time. In each step, listen, speak, act, or speak and act together.
Keep listening while the user is still talking, pauses mid-thought or talks to someone else.
Act only on what the user has asked for and the screen has shown. If the user changes their mind or says stop, interrupt the open action.
Say something is done only after the screen shows it.
Points run from 0 to 1000 across and down the screen. Actions:
{"CLICK":[x,y]} {"CLICK":{"point":[x,y],"button":"right","count":2}} {"HOVER":[x,y]} {"DRAG":{"from":[x,y],"to":[x,y]}}
{"SCROLL":{"axis":"y","delta":-3}} {"TYPE":"text"} {"PRESS":"ctrl+s"}
{"STATUS":"interrupt"} {"STATUS":"finish"} {"STATUS":"impossible"}"""

MODIFIERS = ("ctrl", "alt", "shift", "cmd")
KEYS = frozenset((
    *MODIFIERS, "enter", "tab", "escape", "space", "backspace", "delete", "home", "end", "pageup", "pagedown",
    "up", "down", "left", "right", *(f"f{i}" for i in range(1, 13)), *"abcdefghijklmnopqrstuvwxyz0123456789`-=[]\\;',./",
))

Ids = tuple[int, ...]
Point = tuple[int, int]
Button = Literal["left", "right", "middle"]
Part = Literal["prefix", "unit", "screen", "audio", "result", "listen", "think", "action", "speech", "end"]
WRITTEN = frozenset(("listen", "think", "action", "speech", "end"))


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _is_point(value: object) -> bool:
    return isinstance(value, tuple) and len(value) == 2 and all(type(v) is int and 0 <= v <= GRID for v in value)


@dataclass(frozen=True)
class Settings:
    """Saved with a checkpoint. A model only runs with the settings it was trained with."""

    unit_seconds: float = 1.0
    refresh_seconds: float = 10.0
    max_views: int = 9
    max_output: int = 48
    max_speech: int = 18
    context: int = 40_960
    drop_screens_before: int = 32_768

    def __post_init__(self):
        _require(self.audio_positions >= 1 and self.audio_positions / AUDIO_POSITIONS_PER_SECOND == self.unit_seconds,
                 "unit_seconds must be a multiple of 0.1")
        _require(self.refresh_seconds >= self.unit_seconds, "refresh_seconds is shorter than a unit")
        _require(1 <= self.max_views <= 9, "max_views must be 1 to 9")
        _require(self.max_output >= 4 and self.max_speech >= 1, "no room to write anything")
        _require(0 <= self.drop_screens_before <= self.context, "drop_screens_before lies outside the context")

    @property
    def audio_positions(self) -> int:
        return round(self.unit_seconds * AUDIO_POSITIONS_PER_SECOND)

    def unit_at(self, seconds: float) -> int:
        """The unit that contains this moment."""
        return round(seconds * 1_000_000) // round(self.unit_seconds * 1_000_000)

    def save(self, checkpoint: Path) -> None:
        (checkpoint / "format.json").write_text(json.dumps(asdict(self), indent=2) + "\n")

    @classmethod
    def load(cls, checkpoint: Path) -> "Settings":
        return cls(**json.loads((checkpoint / "format.json").read_text()))


@dataclass(frozen=True)
class Click:
    point: Point
    button: Button = "left"
    count: int = 1

    def __post_init__(self):
        _require(_is_point(self.point), "a point is two integers from 0 to 1000")
        _require(self.button in get_args(Button), "unknown button")
        _require(type(self.count) is int and 1 <= self.count <= 3, "count must be 1 to 3")


@dataclass(frozen=True)
class Hover:
    point: Point

    def __post_init__(self):
        _require(_is_point(self.point), "a point is two integers from 0 to 1000")


@dataclass(frozen=True)
class Drag:
    start: Point
    end: Point
    button: Button = "left"

    def __post_init__(self):
        _require(_is_point(self.start) and _is_point(self.end), "a point is two integers from 0 to 1000")
        _require(self.button in get_args(Button), "unknown button")


@dataclass(frozen=True)
class Scroll:
    """Wheel ticks at the pointer. Positive x is right, positive y is up."""

    axis: Literal["x", "y"]
    delta: int

    def __post_init__(self):
        _require(self.axis in ("x", "y"), "axis must be x or y")
        _require(type(self.delta) is int and self.delta != 0, "delta must be a non-zero integer")


@dataclass(frozen=True)
class TypeText:
    text: str

    def __post_init__(self):
        _require(isinstance(self.text, str) and self.text != "", "nothing to type")


@dataclass(frozen=True)
class Press:
    """One key, or held modifiers and a key: "enter", "ctrl+shift+t"."""

    keys: str

    def __post_init__(self):
        _require(isinstance(self.keys, str), "keys must be text")
        *held, key = self.keys.split("+")
        _require(key in KEYS and key not in held and held == [m for m in MODIFIERS if m in held], f"unknown keys: {self.keys}")


@dataclass(frozen=True)
class Status:
    """interrupt stops the open action. finish and impossible end the task, not the session."""

    value: Literal["interrupt", "finish", "impossible"]

    def __post_init__(self):
        _require(self.value in ("interrupt", "finish", "impossible"), "unknown status")


Action = Click | Hover | Drag | Scroll | TypeText | Press | Status


def action_to_json(action: Action) -> dict:
    """The shortest spelling: defaults are left out."""
    match action:
        case Click(point, button, count):
            body = {"point": point} | ({"button": button} if button != "left" else {}) | ({"count": count} if count != 1 else {})
            return {"CLICK": body if len(body) > 1 else point}
        case Hover(point):
            return {"HOVER": point}
        case Drag(start, end, button):
            return {"DRAG": {"from": start, "to": end} | ({"button": button} if button != "left" else {})}
        case Scroll(axis, delta):
            return {"SCROLL": {"axis": axis, "delta": delta}}
        case TypeText(text):
            return {"TYPE": text}
        case Press(keys):
            return {"PRESS": keys}
        case Status(value):
            return {"STATUS": value}
    raise TypeError(f"not an action: {action!r}")


def action_from_json(value: object) -> Action:
    """Accepts any spelling of the schema, including written-out defaults."""
    _require(isinstance(value, dict) and len(value) == 1, "an action is an object with one key")
    (name, body), = value.items()
    match name, body:
        case "CLICK", [x, y]:
            return Click((x, y))
        case "CLICK", {"point": [x, y], **rest} if rest.keys() <= {"button", "count"}:
            return Click((x, y), **rest)
        case "HOVER", [x, y]:
            return Hover((x, y))
        case "DRAG", {"from": [x, y], "to": [to_x, to_y], **rest} if rest.keys() <= {"button"}:
            return Drag((x, y), (to_x, to_y), **rest)
        case "SCROLL", {"axis": axis, "delta": delta, **rest} if not rest:
            return Scroll(axis, delta)
        case "TYPE", str(text):
            return TypeText(text)
        case "PRESS", str(keys):
            return Press(keys)
        case "STATUS", str(status):
            return Status(status)
    raise ValueError(f"not a valid action: {name}")


def _without_repeats(pairs: list[tuple[str, object]]) -> dict:
    value = dict(pairs)
    _require(len(value) == len(pairs), "a key is written twice")
    return value


@dataclass(frozen=True)
class Result:
    """What the desktop reported about the open action, in the words of protocol.py."""

    status: str
    code: str | None = None

    def __post_init__(self):
        _require(self.status in RESULT_STATUSES, "unknown result status")
        _require((self.code is None) == (self.status == "succeeded"), "a result has a code unless it succeeded")
        _require(self.code is None or RESULT_CODE.fullmatch(self.code) is not None, "a code is lowercase letters, digits, _ or -")


@dataclass(frozen=True)
class Unit:
    """What arrived during one unit. audio and views are handed through to the encoder untouched.

    views has a row with only the overview, then the rows of tiles.
    """

    audio: object = None
    views: tuple[tuple, ...] = ()
    result: Result | None = None


@dataclass(frozen=True)
class Reply:
    """What the model writes in one unit. An empty reply is listening."""

    thought: str = ""
    action: Action | None = None
    speech: str = ""
    speech_ends: bool = False

    def __post_init__(self):
        _require(bool(self.speech) or not self.speech_ends, "no speech to end")


@dataclass(frozen=True)
class Span:
    """A run of decoder positions. A payload replaces the slot tokens in a screen or audio span. learned is the weight of the span in training."""

    part: Part
    ids: Ids
    payload: object = None
    learned: float = 1


class Tokenizer(Protocol):
    """The part of a Hugging Face tokenizer used here."""

    added_tokens_decoder: Mapping[int, object]

    def encode(self, text: str, *, add_special_tokens: bool) -> Sequence[int]: ...
    def decode(self, ids: Sequence[int], *, skip_special_tokens: bool, clean_up_tokenization_spaces: bool) -> str: ...


class Codec:
    def __init__(self, tokenizer: Tokenizer, settings: Settings = Settings()):
        self.tokenizer = tokenizer
        self.settings = settings
        self.controls = frozenset(tokenizer.added_tokens_decoder)
        self._id = {}
        for token in CONTROLS:
            ids = self._ids(token)
            _require(len(ids) == 1 and ids[0] in self.controls, f"tokenizer has no {token} token")
            self._id[token], = ids

    def _ids(self, text: str) -> Ids:
        return tuple(self.tokenizer.encode(text, add_special_tokens=False))

    def _plain(self, text: str) -> Ids:
        ids = self._ids(text)
        _require(self.controls.isdisjoint(ids), "text spells a control token")
        return ids

    def _json(self, value: object) -> Ids:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if not self.controls.isdisjoint(self._ids(text)):
            text = text.replace("<", "\\u003c")
        return self._plain(text)

    def cut_text(self, text: str, spare: int = 0) -> list[TypeText]:
        """The actions that type a text of any length, each short enough for one unit. Cuts fall between words if they can.

        spare is how many tokens a thought or speech in the same unit needs.
        """
        def fits(piece: str) -> bool:
            return len(self._json(action_to_json(TypeText(piece)))) + 3 + spare <= self.settings.max_output

        cuts = [i for i in range(1, len(text)) if text[i - 1].isspace() or {"W", "F"} & {east_asian_width(c) for c in text[i - 1:i + 1]}]
        words = [text[a:b] for a, b in pairwise((0, *cuts, len(text)))]
        pieces = [""]
        for part in (part for word in words for part in ([word] if fits(word) else word)):
            if pieces[-1] and not fits(pieces[-1] + part):
                pieces.append("")
            pieces[-1] += part
        return [TypeText(piece) for piece in pieces]

    def text(self, ids: Sequence[int]) -> str:
        return self.tokenizer.decode(ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)

    def show(self, spans: Iterable[Span]) -> str:
        return "".join(f"[{s.part}]" if s.part in ("screen", "audio") else self.text(s.ids) for s in spans)

    def prefix(self, prompt: str = PROMPT, voice: object = None, voice_positions: int = 0) -> tuple[Span, ...]:
        """voice is an optional recording of the voice to speak with."""
        start, end = self._ids(SYSTEM), self._ids(SYSTEM_END)
        if not voice_positions:
            return (Span("prefix", start + self._plain(f"system\n{prompt}") + end),)
        return (Span("prefix", start + self._plain(f"system\n{prompt}\n") + self._ids(VOICE)),
                Span("audio", self._ids(AUDIO_SLOT) * voice_positions, voice),
                Span("prefix", self._ids(VOICE_END) + end))

    def encode_unit(self, unit: Unit) -> tuple[Span, ...]:
        views = tuple(chain(*unit.views))
        _require(len(views) <= self.settings.max_views, "too many views")
        spans = [Span("unit", self._ids(UNIT))]
        if views:
            overview, *rows = unit.views
            _require(len(overview) == 1, "the first row of views is the overview alone")
            view = VIEW_SLOT * VIEW_POSITIONS
            tiles = "\n".join(f"{TILE}{view}{TILE_END}" * len(row) for row in rows)
            spans.append(Span("screen", self._ids(f"{IMAGE}{view}{IMAGE_END}{tiles}"), views))
        spans.append(Span("audio", self._ids(AUDIO_SLOT) * self.settings.audio_positions, unit.audio))
        if unit.result is not None:
            body = {"status": unit.result.status} | ({"code": unit.result.code} if unit.result.code else {})
            spans.append(Span("result", self._ids(RESULT) + self._json(body) + self._ids(RESULT_END)))
        return tuple(spans)

    def encode_reply(self, reply: Reply) -> tuple[Span, ...]:
        ids = ()
        if reply.thought:
            ids += self._ids(THINK) + self._plain(reply.thought) + self._ids(THINK_END)
        if reply.action is None and not reply.speech:
            return self.split(ids + self._ids(LISTEN))
        if reply.action is not None:
            ids += self._ids(ACTION) + self._json(action_to_json(reply.action)) + self._ids(ACTION_END)
        if reply.speech:
            ids += self._ids(SPEAK) + self._plain(reply.speech) + (self._ids(SPEECH_END) if reply.speech_ends else ())
        return self.split(ids + self._ids(REPLY_END))

    def split(self, ids: Sequence[int]) -> tuple[Span, ...]:
        """Cut the tokens written in one unit into parts. ValueError if they break the grammar."""
        rest = tuple(ids)
        spans = []
        _require(len(rest) <= self.settings.max_output, f"output is longer than {self.settings.max_output} tokens")

        def take(part: Part, opening: str, closing: str, closing_optional: bool = False) -> None:
            nonlocal rest
            if rest[:1] != (self._id[opening],):
                return
            size = next((i for i, token in enumerate(rest[1:]) if token in self.controls), len(rest) - 1)
            closed = rest[size + 1:size + 2] == (self._id[closing],)
            _require(size > 0, f"empty {part}")
            _require(closed or closing_optional, f"{part} does not end with {closing}")
            spans.append(Span(part, rest[:size + 1 + closed]))
            rest = rest[size + 1 + closed:]

        take("think", THINK, THINK_END)
        if rest == (self._id[LISTEN],):
            return (*spans, Span("listen", rest))
        thinking = len(spans)
        take("action", ACTION, ACTION_END)
        take("speech", SPEAK, SPEECH_END, closing_optional=True)
        _require(len(spans) > thinking and rest == (self._id[REPLY_END],), "output breaks the unit grammar")
        _require(spans[-1].part != "speech" or len(spans[-1].ids) - 1 <= self.settings.max_speech,
                 f"speech is longer than {self.settings.max_speech} tokens")
        return (*spans, Span("end", rest))

    def read_action(self, span: Span) -> Action:
        """ValueError if the JSON is not a valid action, or has a key twice."""
        text = self.text(span.ids[1:-1])
        _require("�" not in text, "action has a broken character")
        return action_from_json(json.loads(text, object_pairs_hook=_without_repeats))

    def read_reply(self, spans: Iterable[Span]) -> Reply:
        parts = {s.part: s for s in spans}
        speech = parts["speech"].ids[1:] if "speech" in parts else ()
        ends = speech[-1:] == (self._id[SPEECH_END],)
        return Reply(
            thought=self.text(parts["think"].ids[1:-1]) if "think" in parts else "",
            action=self.read_action(parts["action"]) if "action" in parts else None,
            speech=self.text(speech[:-1] if ends else speech),
            speech_ends=ends,
        )


class ContextFull(ValueError):
    pass


class History:
    """One session's tokens in order. Training and serving build it with the same calls.

    Each unit is observe() and then answer() or generated(). If a unit no longer fits(), shorten() comes first.
    Nothing else changes earlier spans.
    """

    def __init__(self, codec: Codec, prefix: tuple[Span, ...]):
        self.codec = codec
        self.spans = list(prefix)
        self.action: Literal["none", "open", "interrupted"] = "none"
        self._answered = True

    @property
    def ids(self) -> Ids:
        return tuple(token for span in self.spans for token in span.ids)

    @property
    def labels(self) -> Ids:
        return tuple(token if span.part in WRITTEN and span.learned else IGNORE for span in self.spans for token in span.ids)

    def fits(self, unit: Unit) -> bool:
        """Is there room for this unit and the longest answer?"""
        return self._fits(self.codec.encode_unit(unit))

    def _fits(self, added: tuple[Span, ...]) -> bool:
        settings = self.codec.settings
        return sum(len(span.ids) for span in (*self.spans, *added)) + settings.max_output + 1 <= settings.context

    def without_old_screens(self) -> list[Span]:
        """The history without the screens in its first Settings.drop_screens_before positions."""
        kept, position = [], 0
        for span in self.spans:
            if span.part != "screen" or position >= self.codec.settings.drop_screens_before:
                kept.append(span)
            position += len(span.ids)
        return kept

    def shorten(self) -> None:
        """Drop the old screens. The whole history has to go through the model again, and training has learned what is in it."""
        self.spans = [replace(span, learned=0) for span in self.without_old_screens()]

    def observe(self, unit: Unit) -> tuple[Span, ...]:
        """Add what arrived. The first output token is predicted from the last token added here."""
        if not self._answered:
            raise RuntimeError("answer the previous unit first")
        _require(unit.result is None or self.action != "none", "a result needs an open action")
        added = self.codec.encode_unit(unit)
        if not self._fits(added):
            raise ContextFull("the context is full")
        if unit.result is not None:
            self.action = "none"
        self._answered = False
        self.spans += added
        return added

    def answer(self, reply: Reply, learn: float = 1) -> tuple[Span, ...]:
        """Add a reply in its standard spelling. learn is its weight in training. With 0 it is in the history, but training ignores it."""
        return self._add(tuple(replace(span, learned=learn) for span in self.codec.encode_reply(reply)))

    def generated(self, ids: Sequence[int]) -> tuple[Span, ...]:
        """Add the tokens the model wrote, unchanged. A Writer has already taken out what can't stay."""
        return self._add(self.codec.split(ids))

    def _add(self, spans: tuple[Span, ...]) -> tuple[Span, ...]:
        if self._answered:
            raise RuntimeError("observe a unit first")
        action = next((self.codec.read_action(s) for s in spans if s.part == "action"), None)
        self.action = self._after(action)
        self._answered = True
        added = (*spans, Span("unit", self.codec._ids(UNIT_END)))
        self.spans += added
        return added

    def _after(self, action: Action | None) -> Literal["none", "open", "interrupted"]:
        if action is None:
            return self.action
        if action == Status("interrupt"):
            _require(self.action == "open", "no action to interrupt")
            return "interrupted"
        _require(self.action == "none", "the last action has no result yet")
        return "none" if isinstance(action, Status) else "open"


class Writer:
    """Takes the model's choices for one unit, token by token, and keeps them within the grammar.

    ids is what belongs in the model's context. It can get shorter again: a part that can't be used is taken out.
    send gets an action as soon as it is complete and says whether it left. If not, the action is taken out as well.
    With only_listen the unit is <|listen|>, whatever the model chooses.
    """

    def __init__(self, history: History, send: Callable[[Action], bool], only_listen: bool = False):
        settings = history.codec.settings
        self.ids: list[int] = []
        self.done = False
        self.problem: str | None = None
        self._history, self._send = history, send
        self._names = {i: name for name, i in history.codec._id.items()}
        self._left, self._max_speech = settings.max_output, settings.max_speech
        self._next = (LISTEN,) if only_listen else (THINK, LISTEN, ACTION, SPEAK)
        self._part: str | None = None
        self._start = 0
        self._ending = LISTEN

    def add(self, token: int) -> None:
        if self.done:
            raise RuntimeError("the unit is complete")
        self._left -= 1
        name, inside = self._names.get(token), token not in self._history.codec.controls
        if self._part is None:
            if name not in self._next or name in (LISTEN, REPLY_END):
                self._close(name in self._next)
                return
            self._part, self._start, inside = name, len(self.ids), True
        if inside:
            self.ids.append(token)
            if self._has_room():
                return
        part, self._part = self._part, None
        if part == ACTION:
            self.problem = self._offer(token) if name == ACTION_END else "the action is not complete"
            if self.problem:
                del self.ids[self._start:]
                self._close()
                return
            self.ids.append(token)
            self._next, self._ending = (SPEAK, REPLY_END), REPLY_END
            if self._left == 1:
                self._close()
            return
        if len(self.ids) == self._start + 1:
            del self.ids[self._start:]
        elif part == THINK:
            self.ids.append(self._history.codec._id[THINK_END])
        else:
            self._ending = REPLY_END
            if name == SPEECH_END:
                self.ids.append(token)
        self._next = (LISTEN, ACTION, SPEAK)
        if part == SPEAK or name != THINK_END:
            self._close(inside or part == SPEAK and name in (SPEECH_END, REPLY_END))

    def _has_room(self) -> bool:
        """Whether the open part can go on and still be closed. The model has to close an action itself."""
        if self._part == SPEAK and len(self.ids) - self._start > self._max_speech:
            return False
        return self._left > (2 if self._part == THINK else 1)

    def _offer(self, closing: int) -> str | None:
        try:
            action = self._history.codec.read_action(Span("action", (*self.ids[self._start:], closing)))
            self._history._after(action)
        except ValueError as error:
            return str(error)
        return None if self._send(action) else "the action was not sent"

    def _close(self, expected: bool = True) -> None:
        if not expected:
            self.problem = "it could only listen" if self._next == (LISTEN,) else "a token that does not belong there"
        self.ids.append(self._history.codec._id[self._ending])
        self.done = True


class ScreenTimer:
    """Decides which units carry a screen: the first, every changed one, and one every refresh_seconds."""

    def __init__(self, settings: Settings):
        self._refresh = round(settings.refresh_seconds / settings.unit_seconds)
        self._sent: tuple[int, Hashable] | None = None

    def due(self, unit: int, screen: Hashable) -> bool:
        """screen identifies the picture: two equal values mean nothing changed."""
        if self._sent is not None and self._sent[1] == screen and unit - self._sent[0] < self._refresh:
            return False
        self._sent = unit, screen
        return True


def to_pixel(value: int, size: int) -> int:
    """Grid value to pixel index along one side of the screen."""
    return min(value * size // GRID, size - 1)


def to_grid(position: float, size: int) -> int:
    """Position along one side, where pixel p covers p to p + 1, to the nearest grid value."""
    return min(max(int(position * GRID / size + 0.5), 0), GRID)


def to_commands(action: Action, size: tuple[int, int]) -> list[dict[str, Any]]:
    """What to send to a desktop whose picture has this many pixels. A Status sends nothing."""
    def at(point: Point) -> list[int]:
        return [to_pixel(value, side) for value, side in zip(point, size)]

    def axes(point: Point) -> dict[str, Any]:
        return {name: {"absolute": pixel} for name, pixel in zip("xy", at(point))}

    match action:
        case Click(point, button, count):
            return [{"type": "computer.click", "at": at(point), "button": button} | ({"count": count} if count != 1 else {})]
        case Hover(point):
            return [{"type": "computer.move", **axes(point)}]
        case Drag(start, end, button):
            return [{"type": "computer.drag", "button": button, **axes(start)}, {"type": "computer.move", **axes(end)},
                    {"type": "computer.release"}]
        case Scroll(axis, delta):
            pixels = delta * SCROLL_PIXELS_PER_TICK
            return [{"type": "computer.scroll", "dx": pixels, "dy": 0} if axis == "x" else {"type": "computer.scroll", "dx": 0, "dy": -pixels}]
        case TypeText(text):
            return [{"type": "computer.text", "text": text}]
        case Press(keys):
            return [{"type": "computer.hotkey", "keys": keys.split("+")} if "+" in keys else {"type": "computer.press", "key": keys}]
    return []


def to_result(results: Sequence[Result]) -> Result:
    """One result for an action, from the results of its commands in order."""
    stopped = next((r for r in results if r.status != "succeeded"), results[0])
    return stopped if stopped is results[0] else Result("interrupted", stopped.code)
