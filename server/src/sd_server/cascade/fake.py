"""Stand-ins for the cascade's model services, for tests and runs without a GPU.

`FakeTranscriber` answers in process. `FakeOpenAI` is a local HTTP server with the two routes the cascade calls:
`/v1/chat/completions` streams the pieces `chat(body)` returns (a float sleeps that many seconds) as server-sent events,
and `/v1/audio/transcriptions` answers `transcribe(seconds_of_speech)`. It records every request and every stream the
client closed early.
"""

import io
import json
import threading
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

from .asr import RATE, Buffered
from .calls import Cancelled, Token


def speech_seconds(audio: np.ndarray, floor: float = 0.005) -> float:
    loud = np.flatnonzero(np.abs(audio) > floor)
    return 0.0 if not len(loud) else (loud[-1] + 1 - loud[0]) / RATE


class FakeTranscriber:
    """`text(seconds_of_speech)` after `delay` seconds, cut short by a cancel. Records every call."""

    def __init__(self, text: Callable[[float], str] | str, delay: float = 0.0):
        self.text = text if callable(text) else (lambda seconds, fixed=text: fixed)
        self.delay = delay
        self.calls: list[float] = []
        self.cancelled = 0

    def open(self) -> Buffered:
        return Buffered(self.decode)

    def decode(self, audio: np.ndarray, token: Token) -> str:
        self.calls.append(speech_seconds(audio))
        done = threading.Event()
        unbind = token.bind(done.set)
        try:
            done.wait(self.delay)
        finally:
            unbind()
        if token.cancelled:
            self.cancelled += 1
            raise Cancelled(token.reason)
        return self.text(self.calls[-1])


@dataclass
class Reply:
    pieces: list[str | float]
    finish: str = "stop"


@dataclass
class FakeOpenAI:
    chat: Callable[[dict], Reply | list[str | float]]
    transcribe: Callable[[float], str] = lambda seconds: ""
    asr_delay: float = 0.0
    requests: list[dict] = field(default_factory=list)
    transcriptions: list[float] = field(default_factory=list)
    asr_bodies: list[bytes] = field(default_factory=list)
    aborted: list[float] = field(default_factory=list)

    def __post_init__(self) -> None:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path.endswith("/chat/completions"):
                    fake._chat(self, json.loads(body))
                elif self.path.endswith("/audio/transcriptions"):
                    fake._transcribe(self, body)
                else:
                    self.send_error(404)

            def log_message(self, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}/v1"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _chat(self, handler: BaseHTTPRequestHandler, body: dict) -> None:
        self.requests.append(body)
        reply = self.chat(body)
        if not isinstance(reply, Reply):
            reply = Reply(list(reply))
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.send_header("Connection", "close")
        handler.end_headers()
        try:
            for piece in reply.pieces:
                if isinstance(piece, float):
                    time.sleep(piece)
                    continue
                self._event(handler, {"choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]})
            self._event(handler, {"choices": [{"index": 0, "delta": {}, "finish_reason": reply.finish}]})
            handler.wfile.write(b"data: [DONE]\n\n")
            handler.wfile.flush()
        except OSError:
            self.aborted.append(time.time())
        handler.close_connection = True

    def _event(self, handler: BaseHTTPRequestHandler, payload: dict) -> None:
        handler.wfile.write(f"data: {json.dumps(payload)}\n\n".encode())
        handler.wfile.flush()

    def _transcribe(self, handler: BaseHTTPRequestHandler, body: bytes) -> None:
        start = body.find(b"RIFF")
        with wave.open(io.BytesIO(body[start:])) as w:
            audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32767
        seconds = speech_seconds(audio)
        self.transcriptions.append(seconds)
        self.asr_bodies.append(body[:start])
        time.sleep(self.asr_delay)
        payload = json.dumps({"text": self.transcribe(seconds)}).encode()
        try:
            handler.send_response(200)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", str(len(payload)))
            handler.end_headers()
            handler.wfile.write(payload)
        except OSError:
            self.aborted.append(time.time())
