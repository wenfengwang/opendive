"""What every condition asks the model, and how its answers are read."""

import json
import re
from collections.abc import Sequence
from contextlib import suppress
from hashlib import sha256
from typing import NamedTuple

from sd_server.native.format import Action, Click, Drag, Press, Status, TypeText, action_from_json, action_to_json


class Condition(NamedTuple):
    thinking: bool = False
    marker: bool = False
    sound: bool = False
    live: bool = False
    trained: bool = False


CONDITIONS = {
    "typed-think": Condition(thinking=True),
    "typed": Condition(),
    "typed-marked": Condition(marker=True),
    "spoken": Condition(marker=True, sound=True),
    "live": Condition(sound=True, live=True),
    "live-trained": Condition(sound=True, live=True, trained=True),
}
OSWORLD, OFFICE, UBUNTU, UNSEEN = "OSWorld", "LibreOffice", "Ubuntu desktop", "Programs that no training has shown"
MADE_APPS = "Applications that a model wrote and no training has shown"
PAGES = "Pages of MiniWoB++, as LiveStage opens them"
NOBODY, POPUPS, TURNS = "Nobody speaks", "Nobody speaks, and something new comes up", "The user changes their mind"
IN_TURN = "The user asks for one thing after another"
POOL = "Our own requests, with all that the user says in between"
LEFT_OPEN = "Something is left open, or can't be done"
STOPS = "The user says to stop"

RULES = """Operate the desktop to complete the user request. The image shows the current screen. Use the visible result of previous actions. Return exactly ONE action, the next one, on one line, no explanation:
{"CLICK":[x,y]}  (left click; integer coordinates 0..1000 over the entire image, top left 0,0)
{"CLICK":{"point":[x,y],"button":"right"}}  (right click)
{"CLICK":{"point":[x,y],"count":2}}  (double click)
{"HOVER":[x,y]}  (move the pointer there)
{"DRAG":{"from":[x,y],"to":[x,y]}}
{"SCROLL":{"axis":"y","delta":n}}  (integer wheel ticks at the pointer, positive up, negative down)
{"TYPE":"text"}  (type at the cursor)
{"PRESS":"enter"}  (one key, or keys held together such as ctrl+s)
{"STATUS":"finish"}  (only when the task is complete)
If you refuse, output refuse."""
IMAGE, SOUND = "<image>./</image>", "<audio>./</audio>"
DONE = "Previously executed actions, oldest first:"

OPEN_THOUGHT = "<think>\n"
NAMES = ("CLICK", "HOVER", "DRAG", "SCROLL", "TYPE", "PRESS", "STATUS")


def _one_action(pairs: list[tuple[str, object]]) -> object:
    """An object that repeats a key or holds several actions stays a list, so it is not read as an action."""
    names = [name for name, _ in pairs]
    return pairs if len({*names}) < len(names) or sum(name in NAMES for name in names) > 1 else dict(pairs)


DECODER = json.JSONDecoder(object_pairs_hook=_one_action)
NUMBER = r"(-?\d+(?:\.\d+)?)"
POINT = re.compile(r'"?<point>\s*(\d+)[\s,]+(\d+)\s*</point>"?')
NO_COMMA = re.compile(r"(:\s*\[\s*\d+)\s+(\d+\s*\])")
PLACE = r"\[\s*(\d+)[\s,]+(\d+)\s*\]"
DRAG = re.compile(rf"\b(?:click|point|drag|from)\b\W{{0,12}}?{PLACE}\W{{0,6}}to\b\W{{0,6}}{PLACE}", re.I)
CLICK = re.compile(
    r"(?<!double.)(?<!right.)\b(?:click|point)\b(?:\s+(?:at|on)\b)?\W{0,12}?(?:(?:point|x)\W{1,6}?)?"
    rf"{NUMBER}\W{{1,6}}?(?:y\W{{1,4}}?)?{NUMBER}(?![\d.]*\d|[, ]+\d|\W{{0,6}}to\b\W{{0,6}}[\[<])", re.I)
LOOSE = re.compile(r'[\s{"]*(TYPE|PRESS)"?\s*:\s*(.*?)[\s}]*')
FINISH = re.compile(r"\W*(?:status\W{1,5})?finish(?:ed)?\W*", re.I)
REFUSE = re.compile(r"\W*(?:refuse|refusal)\W*", re.I)


def seed_for(*what: str | int) -> int:
    return int(sha256(json.dumps(what).encode()).hexdigest()[:8], 16)


def spell(action: Action) -> str:
    return json.dumps(action_to_json(action), ensure_ascii=False, separators=(",", ":"))


def messages(condition: str, request: str, done: Sequence[str]) -> list[dict[str, str]]:
    """The conversation up to the next action, with placeholders for the picture and the sound. done are the actions so far."""
    asked = SOUND if CONDITIONS[condition].sound else request
    return [{"role": "system", "content": RULES}, {"role": "user", "content": "\n".join((IMAGE, asked, DONE, *(done or ("(none)",))))}]


def split_thought(text: str, cut: bool = False) -> tuple[str, str]:
    """The thought and the answer after it.

    If the model finishes without closing its thought, everything it wrote is the answer. If it was cut off there, it gave none.
    """
    thought, closed, answer = text.rpartition("</think>")
    if closed:
        return thought.replace("<think>", ""), answer
    before, opened, rest = text.partition("<think>")
    return (rest, "") if opened and cut else ("", rest if opened else before)


class Reading(NamedTuple):
    """kind is action or finish, or why there is none: not offered, unreadable, talk, refused, cut off or silent.

    exact means that the answer is that one action and nothing else.
    """

    kind: str
    action: Action | None = None
    exact: bool = False
    why: str = ""


def _kind(action: Action) -> str:
    if isinstance(action, Status):
        return "finish" if action.value == "finish" else "not offered"
    return "action"


def plain(text: str) -> str:
    """The model's own ways to write a position, <point>x y</point> and [x y], become the one it was asked for."""
    return NO_COMMA.sub(r"\1,\2", POINT.sub(r"[\1,\2]", text))


def objects(text: str) -> dict[int, tuple[int, Reading]]:
    """The JSON objects in the text that are meant as actions: where each one starts and ends, and how it reads."""
    whole = text.strip().removeprefix("<tool_call>").removesuffix("</tool_call>").strip()
    found, end = {}, 0
    for brace in re.finditer(r"\{", text):
        start = brace.start()
        if start < end:
            continue
        try:
            value, stop = DECODER.raw_decode(text, start)
            if isinstance(value, list):
                reading = Reading("unreadable", why="several actions in one object")
            else:
                action = action_from_json(value)
                reading = Reading(_kind(action), action, text[start:stop] == whole)
        except ValueError:
            continue
        found[start], end = (stop, reading), stop
    return found


def written_actions(text: str) -> list[Reading]:
    """Every action in the text, in the order it is written. A click, a drag, or one text or key counts even if it is not valid JSON."""
    rest = text = plain(text)
    found = objects(text)
    for start, (end, _) in found.items():
        rest = rest[:start] + " " * (end - start) + rest[end:]
    if not found and (one := LOOSE.fullmatch(text)):
        name, value = one[1], one[2].strip('"')
        with suppress(ValueError):
            return [Reading("action", TypeText(value) if name == "TYPE" else Press(value))]
    readings = {start: reading for start, (_, reading) in found.items()}
    for drag in DRAG.finditer(rest):
        x, y, to_x, to_y = map(int, drag.groups())
        rest = rest[:drag.start()] + " " * len(drag[0]) + rest[drag.end():]
        with suppress(ValueError):
            readings[drag.start()] = Reading("action", Drag((x, y), (to_x, to_y)))
    for point in CLICK.finditer(rest):
        try:
            readings[point.start()] = Reading("action", Click(tuple(map(int, point.groups()))))
        except ValueError:
            continue
    return [readings[start] for start in sorted(readings)]


def read(text: str, cut: bool = False) -> Reading:
    """One answer, by the same rules in every condition. cut means that it ran into the length limit."""
    if found := written_actions(text):
        return found[0]._replace(exact=found[0].exact and not cut and plain(text) == text)
    if cut:
        return Reading("cut off")
    if not text.strip():
        return Reading("silent")
    if REFUSE.fullmatch(text):
        return Reading("refused")
    if FINISH.fullmatch(text):
        return Reading("finish", Status("finish"))
    if point := CLICK.search(text):
        whole = all("." not in value for value in point.groups())
        return Reading("unreadable", why="coordinates are outside 0 to 1000" if whole else "coordinates are not whole numbers")
    return Reading("unreadable", why="not a valid action") if "{" in text else Reading("talk")
