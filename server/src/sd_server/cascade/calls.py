"""HTTP requests that another thread can cancel at any moment.

`Token.cancel()` runs on whichever thread decides the work is no longer wanted (a unit that heard new speech, an
interrupt). It shuts down the socket of every request bound to the token, so a worker blocked on connect or read wakes
at once with `Cancelled` instead of waiting for the next byte; the server sees the connection close and aborts the request.
"""

import http.client
import json
import socket
import threading
import time
import urllib.parse
import uuid
from collections.abc import Callable, Iterator


class Cancelled(Exception):
    pass


class Token:
    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock = clock
        self.requested_at: float | None = None
        self.reason = ""
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[], None]] = []

    @property
    def cancelled(self) -> bool:
        return self.requested_at is not None

    def cancel(self, reason: str = "") -> None:
        with self._lock:
            if self.requested_at is not None:
                return
            self.requested_at, self.reason = self.clock(), reason
            callbacks, self._callbacks = self._callbacks, []
        for callback in callbacks:
            callback()

    def bind(self, callback: Callable[[], None]) -> Callable[[], None]:
        with self._lock:
            if self.requested_at is None:
                self._callbacks.append(callback)
                return lambda: self._unbind(callback)
        callback()
        return lambda: None

    def check(self) -> None:
        if self.cancelled:
            raise Cancelled(self.reason)

    def _unbind(self, callback: Callable[[], None]) -> None:
        with self._lock:
            if callback in self._callbacks:
                self._callbacks.remove(callback)


class Call:
    """One POST. `lines()` streams the response body line by line, `read()` returns all of it."""

    def __init__(self, url: str, body: bytes, content_type: str, token: Token, *, timeout: float = 30.0, headers: dict[str, str] | None = None):
        self.token = token
        parts = urllib.parse.urlsplit(url)
        kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        self._conn = kind(parts.hostname, parts.port, timeout=timeout)
        self._path = parts.path + (f"?{parts.query}" if parts.query else "")
        self._body = body
        self._headers = {"Content-Type": content_type, **(headers or {})}
        self._response: http.client.HTTPResponse | None = None
        self._sock: socket.socket | None = None

    def __enter__(self) -> "Call":
        self.token.check()
        self._unbind = self.token.bind(self._abort)
        try:
            self._conn.connect()
            self._sock = self._conn.sock
            self.token.check()
            self._conn.request("POST", self._path, self._body, self._headers)
            self._response = self._conn.getresponse()
            self.token.check()
        except BaseException as error:
            self.close()
            raise self._translate(error) from error
        if self._response.status >= 400:
            detail = self._response.read()[:500].decode(errors="replace")
            self.close()
            raise OSError(f"HTTP {self._response.status}: {detail}")
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def lines(self) -> Iterator[str]:
        assert self._response is not None
        try:
            for raw in self._response:
                yield raw.decode(errors="replace").rstrip("\r\n")
        except BaseException as error:
            raise self._translate(error) from error
        self.token.check()

    def read(self) -> bytes:
        assert self._response is not None
        try:
            body = self._response.read()
        except BaseException as error:
            raise self._translate(error) from error
        self.token.check()
        return body

    def close(self) -> None:
        unbind = getattr(self, "_unbind", None)
        if unbind:
            unbind()
        if self._response is not None:
            self._response.close()
        self._conn.close()
        if self._sock is not None:
            self._sock.close()

    def _abort(self) -> None:
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _translate(self, error: BaseException) -> BaseException:
        if self.token.cancelled and isinstance(error, (OSError, http.client.HTTPException, ValueError, AttributeError)):
            return Cancelled(self.token.reason)
        return error


def post_json(url: str, body: dict, token: Token, *, timeout: float = 30.0, headers: dict[str, str] | None = None) -> Call:
    return Call(url, json.dumps(body).encode(), "application/json", token, timeout=timeout, headers=headers)


def post_form(url: str, fields: dict[str, str], files: dict[str, tuple[str, str, bytes]], token: Token, *, timeout: float = 30.0,
              headers: dict[str, str] | None = None) -> Call:
    boundary = uuid.uuid4().hex
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, (filename, mime, data) in files.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return Call(url, b"".join(parts), f"multipart/form-data; boundary={boundary}", token, timeout=timeout, headers=headers)


def sse_data(lines: Iterator[str]) -> Iterator[dict]:
    """The JSON payloads of an OpenAI-style server-sent event stream, up to `data: [DONE]`."""
    for line in lines:
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            return
        if payload:
            yield json.loads(payload)
