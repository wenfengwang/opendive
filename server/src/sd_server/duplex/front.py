"""The full-duplex front model of route A, in its own process, reached over HTTP.

The front listens to one-second units of audio with a low-resolution frame and either listens or speaks. To hand a
task to the computer it writes `<delegate>task</delegate>` inside its output; what the back end did comes back to it
as text `<backend>…</backend>` fed with a later unit. Its weights need other library versions than the server, so it
runs as a separate process (`python -m sd_server.duplex.serve`).

`POST /reset {"system": str}` starts a new session; `POST /unit {"audio", "frame", "texts"}` appends one unit (`audio`:
base64 of little-endian float32 mono at 16 kHz; `frame`: base64 JPEG or null; `texts`: queued until the front's turn
has ended, then fed after the unit's audio) and answers `{"listen", "raw", "end_of_turn", "prefill_ms", "generate_ms"}`,
where `raw` is the decoded output of the unit with its control tokens. One loaded model holds one session; the server
answers one request at a time.
"""

import base64
import io
import json
import re
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Protocol

import numpy as np
from PIL import Image

OPEN, CLOSE = "<delegate>", "</delegate>"
CONTROL = re.compile(r"<\|[^|<>]*\|>|</?unit>|</?image>|</?slice>|</?backend>")


@dataclass(frozen=True)
class Unit:
    listen: bool
    raw: str
    end_of_turn: bool = False
    prefill_ms: float = 0.0
    generate_ms: float = 0.0


class Front(Protocol):
    def reset(self, system: str) -> None: ...

    def unit(self, audio: np.ndarray, frame: Image.Image | None, texts: list[str]) -> Unit: ...


def backend_text(text: str) -> str:
    """`text` as the front reads a result: inside one `<backend>` span, with every control tag removed from it."""
    clean = CONTROL.sub("", text.replace(OPEN, "").replace(CLOSE, "")).strip()
    return f"<backend>{clean}</backend>"


@dataclass
class Handoffs:
    """Splits the front's streamed output into what it says and the tasks it hands over, across unit boundaries."""

    spoken: str = ""
    _pending: str = ""
    _inside: bool = False
    _task: str = ""

    def feed(self, raw: str) -> tuple[str, bool, list[str]]:
        """The speech in `raw`, whether a task is still being written at its end, and the tasks completed in it."""
        self._pending += raw
        said, tasks = [], []
        while True:
            if self._inside:
                at = self._pending.find(CLOSE)
                if at < 0:
                    keep = _partial_tag(self._pending, CLOSE)
                    self._task += self._pending[:len(self._pending) - keep]
                    self._pending = self._pending[len(self._pending) - keep:]
                    break
                task = CONTROL.sub("", self._task + self._pending[:at]).strip()
                if task:
                    tasks.append(task)
                self._inside, self._task, self._pending = False, "", self._pending[at + len(CLOSE):]
                continue
            at = self._pending.find(OPEN)
            if at < 0:
                keep = _partial_tag(self._pending, OPEN)
                said.append(self._pending[:len(self._pending) - keep])
                self._pending = self._pending[len(self._pending) - keep:]
                break
            said.append(self._pending[:at])
            self._inside, self._pending = True, self._pending[at + len(OPEN):]
        text = CONTROL.sub("", "".join(said))
        self.spoken += text
        return text, self._inside, tasks


def _partial_tag(text: str, tag: str) -> int:
    for size in range(min(len(text), len(tag) - 1), 0, -1):
        if text.endswith(tag[:size]):
            return size
    return 0


def encode_audio(audio: np.ndarray) -> str:
    return base64.b64encode(np.asarray(audio, "<f4").tobytes()).decode()


def decode_audio(data: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(data), "<f4").copy()


def encode_frame(frame: Image.Image, longest: int) -> str:
    image = frame.convert("RGB")
    scale = longest / max(image.size)
    if scale < 1:
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.BILINEAR)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=90)
    return base64.b64encode(out.getvalue()).decode()


def decode_frame(data: str | None) -> Image.Image | None:
    if not data:
        return None
    image = Image.open(io.BytesIO(base64.b64decode(data)))
    image.load()
    return image.convert("RGB")


@dataclass
class RemoteFront:
    url: str
    longest: int = 640
    timeout: float = 30.0
    last: dict = field(default_factory=dict)

    def _post(self, path: str, body: dict) -> dict:
        request = urllib.request.Request(self.url.rstrip("/") + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read())

    def reset(self, system: str) -> None:
        self._post("/reset", {"system": system})

    def unit(self, audio: np.ndarray, frame: Image.Image | None, texts: list[str]) -> Unit:
        answer = self._post("/unit", {"audio": encode_audio(audio), "frame": None if frame is None else encode_frame(frame, self.longest), "texts": texts})
        self.last = answer
        return Unit(answer["listen"], answer["raw"], answer.get("end_of_turn", False), answer.get("prefill_ms", 0.0), answer.get("generate_ms", 0.0))


def make_server(front: Front, host: str = "127.0.0.1", port: int = 0) -> HTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            if self.path == "/reset":
                front.reset(body.get("system", ""))
                answer: dict = {"ok": True}
            elif self.path == "/unit":
                unit = front.unit(decode_audio(body["audio"]), decode_frame(body.get("frame")), list(body.get("texts") or []))
                answer = {"listen": unit.listen, "raw": unit.raw, "end_of_turn": unit.end_of_turn, "prefill_ms": unit.prefill_ms, "generate_ms": unit.generate_ms}
            else:
                self.send_error(404)
                return
            payload = json.dumps(answer, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args) -> None:
            pass

    return HTTPServer((host, port), Handler)
