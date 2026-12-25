"""Asks an open-weight model behind an OpenAI-compatible server on a unix socket."""

import http.client
import json
import socket
from pathlib import Path
from typing import Any


class Unfinished(Exception):
    pass


class Model:
    def __init__(self, path: str | Path):
        self.path, self.name = str(path), Path(path).stem

    def ask(self, system: str, user: str, schema: dict[str, Any], *, temperature: float, seed: int, tokens: int = 4000) -> Any:
        connection = http.client.HTTPConnection("model")
        connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.sock.settimeout(1800)
        connection.sock.connect(self.path)
        body = {
            "model": self.name, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature, "top_p": 0.95, "seed": seed, "max_tokens": tokens,
            "response_format": {"type": "json_schema", "json_schema": {"name": "out", "schema": schema}},
        }
        connection.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
        answer = connection.getresponse()
        text = answer.read()
        if answer.status != 200:
            raise RuntimeError(f"the model server says {answer.status}: {text[:300]!r}")
        choice = json.loads(text)["choices"][0]
        if choice["finish_reason"] != "stop":
            raise Unfinished(choice["finish_reason"])
        return json.loads(choice["message"]["content"])


def text(longest: int = 0, shortest: int = 0) -> dict[str, Any]:
    return {"type": "string"} | ({"maxLength": longest} if longest else {}) | ({"minLength": shortest} if shortest else {})


def record(**fields: Any) -> dict[str, Any]:
    return {"type": "object", "properties": fields, "required": [*fields], "additionalProperties": False}


def listed(item: dict[str, Any], least: int, most: int | None = None) -> dict[str, Any]:
    return {"type": "array", "items": item, "minItems": least, "maxItems": least if most is None else most}
