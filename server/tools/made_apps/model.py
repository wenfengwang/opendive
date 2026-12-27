"""Asks an open-weight model behind an OpenAI-compatible server."""

import base64
import http.client
import json
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from heapq import heappop, heappush
from itertools import count
from pathlib import Path
from threading import Condition
from typing import Any
from urllib.parse import urlparse

WRITER = {"name": "Qwen/Qwen3.6-35B-A3B-FP8", "version": "c653bba46dfa06e9658dcc0b0dc87fe4685f14a2", "license": "Apache-2.0"}
READER = {"name": "google/gemma-4-12B-it-qat-w4a16-ct", "version": "1d2c2d7f2466070e69d6fb3fd5ce9a7d75f2f6ee", "license": "Apache-2.0"}
TRIES, PAUSE = 60, 10


class Unfinished(Exception):
    pass


class Gate:
    """Lets only so many through at the same time, and those with the smallest number first. A server that has to put questions aside for lack of memory reads them all over again."""

    def __init__(self, room: int):
        self.room, self.line, self.count, self.change = room, [], count(), Condition()

    @contextmanager
    def turn(self, number: int) -> Iterator[None]:
        ticket = (number, next(self.count))
        with self.change:
            heappush(self.line, ticket)
            self.change.wait_for(lambda: self.room > 0 and self.line[0] == ticket)
            heappop(self.line)
            self.room -= 1
            self.change.notify_all()
        try:
            yield
        finally:
            with self.change:
                self.room += 1
                self.change.notify_all()


class Model:
    """`where` is the address of the server or the path of its unix socket, and `at_once` is how many questions wait for an answer at the same time.

    `thinking` is off unless a question gives it a number of tokens. A question that is `later` waits until those before it have their answers.
    """

    def __init__(self, where: str, name: str, at_once: int, priority: int = 0, seconds: int = 1800):
        self.where, self.name, self.gate, self.priority, self.seconds = where, name, Gate(at_once), priority, seconds

    def _connect(self) -> http.client.HTTPConnection:
        if self.where.startswith("http"):
            to = urlparse(self.where)
            return http.client.HTTPConnection(to.hostname, to.port, timeout=self.seconds)
        connection = http.client.HTTPConnection("model")
        connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.sock.settimeout(self.seconds)
        connection.sock.connect(self.where)
        return connection

    def ask(self, text: str, *, system: str = "", images: tuple[Path, ...] = (), schema: dict[str, Any] | None = None, temperature: float = 0.7, seed: int = 0, tokens: int = 4000, thinking: int = 0, later: int = 0) -> Any:
        pictures = [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()}} for path in images]
        body = {
            "model": self.name, "priority": self.priority + later, "temperature": temperature, "top_p": 0.95, "seed": seed, "max_tokens": tokens + thinking,
            "messages": [*([{"role": "system", "content": system}] if system else []), {"role": "user", "content": [*pictures, {"type": "text", "text": text}] if pictures else text}],
            "chat_template_kwargs": {"enable_thinking": thinking > 0},
        }
        if thinking:
            body["thinking_token_budget"] = thinking
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}
        for left in reversed(range(TRIES)):
            try:
                with self.gate.turn(later):
                    connection = self._connect()
                    connection.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
                    answer = connection.getresponse()
                    data = answer.read()
                break
            except OSError:
                if not left:
                    raise
                time.sleep(PAUSE)
        if answer.status != 200:
            raise RuntimeError(f"the model server says {answer.status}: {data[:300]!r}")
        choice = json.loads(data)["choices"][0]
        if choice["finish_reason"] != "stop":
            raise Unfinished(choice["finish_reason"])
        content = choice["message"]["content"] or ""
        return json.loads(content) if schema else content
