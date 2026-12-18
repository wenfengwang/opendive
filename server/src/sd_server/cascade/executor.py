"""The executor model of the cascade: what the user said, the newest frame and the last turns in, command lines out.

It calls an OpenAI-compatible chat endpoint with a streamed answer (Qwen3.8-27B on SGLang, thinking off) and passes on
only complete lines that are commands of `commandlang`, each with its newline, as soon as the line is complete. Prose,
code fences and list markers are dropped; a line cut by `max_tokens` is dropped; after `max_lines` commands, or a first
line `none`, the request is closed.
"""

import base64
import io
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from PIL import Image

from ..model.commandlang import POINT, POINT_VERBS, CommandParser, FrameRef
from .calls import Token, post_json, sse_data

NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False}}

MARKER = re.compile(r"^(?:[-*•]\s+|\d+[.)]\s+)")
FINISHED_POINT = re.compile(r"(?:click|double|rclick|move|drag)\s+\d+\s*,\s*(?:\d{4}|(?!100$)\d{3})", re.I)
DESCRIPTION = re.compile(r'"[^"]*[^\W\d_][^"]*"')


@dataclass
class Turn:
    said: str | None
    texts: list[str] = field(default_factory=list)
    reply: str = ""
    settled: bool = False


def command_line(raw: str) -> str | None:
    """The command `raw` holds, normalised, or None when it is not one line of the command language (`none` passes)."""
    line = MARKER.sub("", raw.strip().strip("`").strip())
    verb, _, rest = line.partition(" ")
    verb, rest = verb.lower(), rest.strip()
    if verb == "none" and not rest:
        return "none"
    if verb in POINT_VERBS:
        if POINT.fullmatch(re.sub(r"\s+", "", rest)) or DESCRIPTION.fullmatch(rest):
            return f"{verb} {rest}"
        return None
    parser = CommandParser()
    updates = parser.feed(f"{verb} {rest}".strip() + "\n", FrameRef(None, 1000, 1000))
    if parser.rejected or not any(u["op"] == "ready" for u in updates):
        return None
    return f"{verb} {rest}".strip()


def command_lines(deltas: Iterable[tuple[str, str | None]], max_lines: int, early: bool = False) -> Iterator[str]:
    """Complete command lines, each ending in a newline, out of streamed `(text, finish_reason)` pieces. With `early`, a pointer
    line whose second coordinate can take no more digits on the 0..1000 grid goes out before its newline arrives."""
    pending = ""
    thinking = False
    count = 0
    finish = None
    skip = False
    for text, reason in deltas:
        finish = reason or finish
        if skip:
            if "\n" not in text:
                continue
            skip, text = False, text.split("\n", 1)[1]
        pending += text
        while True:
            if thinking or pending.lstrip().startswith("<think>"):
                end = pending.find("</think>")
                if end < 0:
                    thinking = True
                    break
                thinking, pending = False, pending[end + len("</think>"):]
                continue
            line, newline, rest = pending.partition("\n")
            if not newline:
                break
            pending = rest
            command = command_line(line)
            if command is None:
                continue
            yield command + "\n"
            if command == "none":
                return
            count += 1
            if count >= max_lines:
                return
        if early and not thinking and FINISHED_POINT.fullmatch(MARKER.sub("", pending.strip().strip("`").strip())):
            command = command_line(pending)
            if command is not None:
                yield command + "\n"
                pending, skip = "", True
                count += 1
                if count >= max_lines:
                    return
    if pending.strip() and finish != "length" and not thinking:
        command = command_line(pending)
        if command is not None:
            yield command + "\n"


def encode_frame(frame: Image.Image, longest: int = 1280, fmt: str = "jpeg", quality: int = 85) -> str:
    image = frame.convert("RGB")
    scale = longest / max(image.size)
    if scale < 1:
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.BILINEAR)
    out = io.BytesIO()
    if fmt == "png":
        image.save(out, format="PNG")
    else:
        image.save(out, format="JPEG", quality=quality)
    return f"data:image/{fmt};base64,{base64.b64encode(out.getvalue()).decode()}"


def user_text(said: str | None, texts: list[str]) -> str:
    parts = ([f"The user said: {said}"] if said is not None else []) + texts
    return "\n".join(parts) or "(no input)"


def chat_deltas(url: str, body: dict, token: Token, timeout: float) -> Iterator[tuple[str, str | None]]:
    """`(content, finish_reason)` of each chunk of a streamed `POST {url}/chat/completions`."""
    with post_json(url.rstrip("/") + "/chat/completions", body, token, timeout=timeout) as call:
        for chunk in sse_data(call.lines()):
            for choice in chunk.get("choices") or []:
                yield (choice.get("delta") or {}).get("content") or "", choice.get("finish_reason")


class Executor:
    def __init__(self, url: str, model: str, *, max_lines: int = 4, history_turns: int = 8, max_tokens: int = 192, temperature: float = 0.0,
                 extra: dict | None = None, longest: int = 1280, image_format: str = "jpeg", timeout: float = 10.0, early_lines: bool = False):
        self.url = url
        self.model = model
        self.max_lines = max_lines
        self.history_turns = history_turns
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.extra = NO_THINKING if extra is None else extra
        self.longest = longest
        self.image_format = image_format
        self.timeout = timeout
        self.early_lines = early_lines

    def body(self, system: str, said: str | None, frame: Image.Image | None, texts: list[str], history: list[Turn]) -> dict:
        messages: list[dict] = [{"role": "system", "content": system}]
        for turn in history[-self.history_turns:]:
            messages += [{"role": "user", "content": user_text(turn.said, turn.texts)}, {"role": "assistant", "content": turn.reply or "none"}]
        content: list[dict] = []
        if frame is not None:
            content.append({"type": "image_url", "image_url": {"url": encode_frame(frame, self.longest, self.image_format)}})
        content.append({"type": "text", "text": user_text(said, texts)})
        messages.append({"role": "user", "content": content})
        return {"model": self.model, "messages": messages, "stream": True, "max_tokens": self.max_tokens, "temperature": self.temperature, **self.extra}

    def stream(self, system: str, said: str | None, frame: Image.Image | None, texts: list[str], history: list[Turn], token: Token,
               mark: Callable[[str], None] = lambda stage: None, keep: Callable[[str], None] = lambda text: None) -> Iterator[str]:
        """`keep` gets every piece of the model's text as it arrives, before any line is filtered out."""
        body = self.body(system, said, frame, texts, history)
        mark("exec_started")
        first = [True]

        def deltas() -> Iterator[tuple[str, str | None]]:
            for text, reason in chat_deltas(self.url, body, token, self.timeout):
                if text and first[0]:
                    first[0] = False
                    mark("first_token")
                keep(text)
                yield text, reason

        source = deltas()
        try:
            yield from command_lines(source, self.max_lines, self.early_lines)
        finally:
            source.close()
