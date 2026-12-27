"""What the teacher is told, and how its answers become actions of docs/design/model-format.md."""

import base64
import io
import json
import re
import time
import urllib.request
from dataclasses import dataclass
from typing import Any

from PIL import Image
from sd_server.native.format import MODIFIERS, Action, Click, Drag, Hover, Press, Scroll, Status, TypeText

RULES = """You operate a desktop computer for a user, with nothing but the mouse and the keyboard. The user makes one request. After each of your actions you see the screen again.

- Do what the request asks for and nothing else. Do not change, send or delete anything that was not asked for.
- Make exactly one tool call at a time. Points run from 0 to 1000 across and down the whole screenshot.
- Look at the new screenshot to see whether your last action worked. If it did not, or if something went wrong, put it right.
- If something covers what you need, close it first.
- Do it as people do it in the windows of the programs. Never use a terminal.
- What you type, paste or insert takes the place of whatever is selected. If the selection has to stay, first put the cursor where the new thing goes.
- To put the cursor at the end of a paragraph, click into its last line and press the end key. A click near the last letter often lands before the full stop.
- In a text document a picture appears above the paragraph that the cursor is in. To get it below a paragraph, go to the end of that paragraph and press enter first.
- A program may take some seconds to open. If you have just opened something and nothing has changed, wait before you try again.
- What you type into a box of a toolbar or a dialog often takes effect only once you press enter.
- As soon as the screen shows that the request is done, call finish. If the request is a question, find the answer on the screen and say it in finish."""

ONE, FURTHER = "The user makes one request.", (
    "The user makes a request, and may say more while you are at work. If several things are asked for, do them in the order in which they were said, one after the other. "
    "As soon as the user says more, do what is wanted after everything that has been said: "
    "what is off is not done any more, what is done already although it is off now has to become what it was before, and everything else that was asked for still counts."
)

SENTENCE = (
    'What you do now and with which thing, as one short sentence, always in English, for example "Open the Extensions menu." or "Type the new title." '
    "Call the thing by the name written on it. No coordinates or other places in numbers. At most 10 words."
)
PICTURES = 3
TICKS = 10
THOUGHT_TOKENS = 6000
KEYS = {
    "return": "enter", "esc": "escape", "del": "delete", "control": "ctrl", "option": "alt", "command": "cmd", "meta": "cmd", "super": "cmd", "win": "cmd",
    "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right", "page_up": "pageup", "page_down": "pagedown", "spacebar": "space",
}


def _tool(name: str, what: str, **fields: dict[str, Any]) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": what, "parameters": {"type": "object", "properties": fields, "required": [*fields]}}}


def _tools() -> list[dict[str, Any]]:
    sentence = {"type": "string", "description": SENTENCE}
    element = {"type": "string", "description": "Detailed description of the thing on the screen that this is aimed at"}
    x, y = ({"type": "integer", "description": f"{axis} coordinate as integer in [0, 1000]"} for axis in "XY")
    return [
        _tool("click", "Click once at a point with the left button.", sentence=sentence, element=element, x=x, y=y),
        _tool("double_click", "Click twice at a point with the left button, for example to open a file or a folder.", sentence=sentence, element=element, x=x, y=y),
        _tool("right_click", "Click once at a point with the right button, for example to open a menu.", sentence=sentence, element=element, x=x, y=y),
        _tool("move", "Move the pointer to a point without clicking, for example to show what appears when it is over something.",
              sentence=sentence, element=element, x=x, y=y),
        _tool("drag", "Press the left button at the first point, move to the second and let go.",
              sentence=sentence, element=element, x=x, y=y, to_x=x, to_y=y),
        _tool("scroll", "Turn the mouse wheel over a point.", sentence=sentence, element=element, x=x, y=y,
              direction={"type": "string", "enum": ["up", "down", "left", "right"]},
              ticks={"type": "integer", "description": f"1 to {TICKS}. In most windows 5 ticks move the content by nearly a whole screen"}),
        _tool("type", "Type text at the cursor. It does not replace what is already there unless that is selected.", sentence=sentence,
              text={"type": "string", "description": "A line break is the Enter key"}),
        _tool("press", "Press one key, or several held together.", sentence=sentence,
              keys={"type": "string", "description": "Such as enter, escape, tab, backspace, ctrl+a"}),
        _tool("wait", "Do nothing for two seconds, for example because the page is still loading."),
        _tool("finish", "The request is done, or the question can be answered.",
              say={"type": "string", "description": "What you tell the user, in the language of the request: the answer to a question, or that it is done. One short sentence"}),
    ]


TOOLS = _tools()


class Unusable(ValueError):
    """The answer holds no action that can be carried out. The message is for the teacher."""


@dataclass(frozen=True)
class Move:
    """What one call asks for. A scroll away from the pointer is two actions. A wait has none."""

    actions: tuple[Action, ...]
    sentence: str = ""
    element: str = ""
    say: str = ""


def press(keys: str) -> Press:
    """Some answers have a list of the keys."""
    names = [KEYS.get(name, name) for name in (part.strip().lower() for part in (json.loads(keys) if keys.startswith("[") else keys.split("+")))]
    held = [name for name in MODIFIERS if name in names]
    return Press("+".join([*held, *(name for name in names if name not in held)]))


def move(name: str, args: dict[str, Any], pointer: tuple[int, int] | None) -> Move:
    """Reads one tool call. `pointer` is where the pointer is now, if that is known."""

    def point(x: str = "x", y: str = "y") -> tuple[int, int]:
        """Some answers have the whole point where only x belongs, or brackets around the numbers."""
        numbers = re.findall(r"-?\d+(?:\.\d+)?", f"{args[x]} {args.get(y, '')}")
        if len(numbers) < 2:
            raise KeyError(y)
        return whole(numbers[0]), whole(numbers[1])

    def whole(value: Any) -> int:
        number = float(value)
        if number != int(number):
            raise ValueError(f"{value} is not a whole number")
        return int(number)

    try:
        match name:
            case "click" | "double_click" | "right_click":
                actions = (Click(point(), "right" if name == "right_click" else "left", 2 if name == "double_click" else 1),)
            case "move":
                actions = (Hover(point()),)
            case "drag":
                actions = (Drag(point(), point("to_x", "to_y")),)
            case "scroll":
                axis, sign = {"up": ("y", 1), "down": ("y", -1), "left": ("x", -1), "right": ("x", 1)}[args["direction"]]
                turn = Scroll(axis, sign * min(max(abs(whole(args["ticks"])), 1), TICKS))
                actions = (turn,) if pointer == point() else (Hover(point()), turn)
            case "type":
                actions = (TypeText(args["text"]),)
            case "press":
                actions = (press(args["keys"]),)
            case "wait":
                actions = ()
            case "finish":
                actions = (Status("finish"),)
            case _:
                raise Unusable(f"there is no tool {name}")
    except KeyError as error:
        raise Unusable(f"{name} lacks {error}") from None
    except (TypeError, ValueError, AttributeError) as error:
        raise error if isinstance(error, Unusable) else Unusable(f"{name} does not work like this: {error}") from None
    return Move(actions, *(" ".join(str(args.get(field) or "").split()) for field in ("sentence", "element", "say")))


@dataclass(frozen=True)
class Answer:
    """The first call in what the teacher wrote, if there is one. `calls` is how many there were."""

    message: dict[str, Any]
    name: str | None
    args: dict[str, Any]
    thought: str
    calls: int
    tokens: int
    seconds: float
    cut: bool


def png(picture: Image.Image) -> bytes:
    packed = io.BytesIO()
    picture.save(packed, "PNG", compress_level=1)
    return packed.getvalue()


class Talk:
    """The conversation about one task. Only the last few pictures stay in it. With `further` the user may say more."""

    def __init__(self, request: str, hint: str = "", further: bool = False):
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": RULES.replace(ONE, FURTHER) if further else RULES}]
        self.hear(request, hint)

    def hear(self, said: str, hint: str = "") -> None:
        self.messages.append({"role": "user", "content": f"{said}\n\nHint: {hint}" if hint else said})

    def show(self, picture: bytes) -> None:
        shown = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(picture).decode()}}
        self.messages.append({"role": "user", "content": [{"type": "text", "text": "<observation>\n"}, shown, {"type": "text", "text": "\n</observation>"}]})
        old = [message for message in self.messages if message["role"] == "user" and isinstance(message["content"], list)][:-PICTURES]
        for message in old:
            message["content"] = [part if part["type"] == "text" else {"type": "text", "text": "[screenshot evicted]"} for part in message["content"]]

    def took(self, answer: Answer, result: str) -> None:
        self.messages.append(answer.message)
        if answer.name:
            self.messages.append({"role": "tool", "tool_call_id": answer.message["tool_calls"][0]["id"], "content": result})
        else:
            self.messages.append({"role": "user", "content": result})


class Teacher:
    """A model behind an OpenAI-compatible server on this machine, such as `vllm serve`."""

    def __init__(self, url: str, name: str, temperature: float):
        self.url, self.name, self.temperature = url, name, temperature

    def ask(self, talk: Talk, seed: int) -> Answer:
        body = {
            "model": self.name, "messages": talk.messages, "tools": TOOLS, "tool_choice": "auto", "seed": seed, "max_tokens": THOUGHT_TOKENS,
            "temperature": self.temperature, "top_p": 0.95, "top_k": 20, "chat_template_kwargs": {"enable_thinking": True},
        }
        asked = time.monotonic()
        request = urllib.request.Request(f"{self.url}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=600) as reply:
            answer = json.load(reply)
        choice = answer["choices"][0]
        said = choice["message"]
        calls = said.get("tool_calls") or []
        kept = {"role": "assistant", "content": said.get("content") or ""}
        name, args = None, {}
        if calls:
            kept["tool_calls"] = [{"id": calls[0]["id"], "type": "function", "function": calls[0]["function"]}]
            name = calls[0]["function"]["name"]
            args = json.loads(calls[0]["function"]["arguments"])
        thought = said.get("reasoning") or said.get("reasoning_content") or ""
        return Answer(kept, name, args, thought, len(calls), answer["usage"]["completion_tokens"], time.monotonic() - asked, choice["finish_reason"] == "length")
