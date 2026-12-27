"""Asks an open-weight model behind an OpenAI-compatible server on this machine, over a unix socket or a port."""

import http.client
import json
import socket
from pathlib import Path
from threading import BoundedSemaphore
from typing import Any

WRITER = {"name": "Qwen/Qwen3.6-35B-A3B-FP8", "version": "c653bba46dfa06e9658dcc0b0dc87fe4685f14a2", "license": "Apache-2.0"}
READER = {"name": "google/gemma-4-12B-it-qat-w4a16-ct", "version": "1d2c2d7f2466070e69d6fb3fd5ce9a7d75f2f6ee", "license": "Apache-2.0"}


class Unfinished(Exception):
    pass


class Model:
    """`path` is a unix socket that has the name of the model, or `port/name`. A server that is asked by several people takes the requests with the lowest `priority` first."""

    def __init__(self, path: str | Path, priority: int = 0, at_once: int = 256):
        self.made = path, priority, at_once
        port, _, name = str(path).partition("/")
        self.path, self.port = str(path), int(port) if port.isdigit() else None
        self.name = name if self.port else Path(path).stem
        self.priority, self.free = priority, BoundedSemaphore(at_once)

    def __reduce__(self) -> tuple[Any, ...]:
        """Another process gets one of its own, which counts its own requests."""
        return type(self), self.made

    def ask(self, system: str, user: str, schema: dict[str, Any], *, temperature: float, seed: int, tokens: int = 4000) -> Any:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1800)
        if not self.port:
            connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connection.sock.settimeout(1800)
            connection.sock.connect(self.path)
        body = {
            "model": self.name, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature, "top_p": 0.95, "seed": seed, "max_tokens": tokens, "chat_template_kwargs": {"enable_thinking": False}, **({"priority": self.priority} if self.priority else {}),
            "response_format": {"type": "json_schema", "json_schema": {"name": "out", "schema": schema}},
        }
        with self.free:
            connection.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
            answer = connection.getresponse()
            text = answer.read()
        if answer.status != 200:
            raise RuntimeError(f"the model server says {answer.status}: {text[:300]!r}")
        choice = json.loads(text)["choices"][0]
        if choice["finish_reason"] != "stop":
            raise Unfinished(choice["finish_reason"])
        return json.loads(choice["message"]["content"], strict=False)


def text(longest: int = 0, shortest: int = 0) -> dict[str, Any]:
    return {"type": "string"} | ({"maxLength": longest} if longest else {}) | ({"minLength": shortest} if shortest else {})


def record(**fields: Any) -> dict[str, Any]:
    return {"type": "object", "properties": fields, "required": [*fields], "additionalProperties": False}


def listed(item: dict[str, Any], least: int, most: int | None = None) -> dict[str, Any]:
    return {"type": "array", "items": item, "minItems": least, "maxItems": least if most is None else most}
