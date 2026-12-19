import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from .. import audio as au
from ..bank import VoiceSpec, home

API = "https://api.elevenlabs.io"
KEY_FILE = Path("~/.config/elevenlabs/api-key").expanduser()
MODELS = {"v3": "eleven_v3", "flash": "eleven_flash_v2_5"}
SPEED = (0.7, 1.2)


def available() -> bool:
    return KEY_FILE.is_file() and KEY_FILE.stat().st_size > 0


def _key() -> str:
    return KEY_FILE.read_text().strip()


def _request(method: str, path: str, body: dict | None = None, query: str = "") -> urllib.request.Request:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{API}{path}{query}", data=data, method=method)
    request.add_header("xi-api-key", _key())
    if data is not None:
        request.add_header("Content-Type", "application/json")
    return request


def subscription() -> dict:
    with urllib.request.urlopen(_request("GET", "/v1/user/subscription"), timeout=30) as response:
        sub = json.load(response)
    return {k: sub.get(k) for k in ("tier", "character_count", "character_limit", "next_character_count_reset_unix", "can_extend_character_limit", "allowed_to_extend_character_limit")}


def list_voices(**filters: str) -> list[dict]:
    voices, token = [], None
    while True:
        query = {"page_size": "100", **filters}
        if token:
            query["next_page_token"] = token
        qs = "?" + "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in query.items())
        with urllib.request.urlopen(_request("GET", "/v2/voices", query=qs), timeout=30) as response:
            page = json.load(response)
        voices += page["voices"]
        token = page.get("next_page_token")
        if not page.get("has_more") or not token:
            return voices


class Ledger:
    """Characters sent per request, appended to <home>/elevenlabs/usage.jsonl; requests beyond the budget are refused."""

    def __init__(self, path: Path, budget: int):
        self.path = path
        self.budget = budget
        self._lock = threading.Lock()

    def used(self) -> int:
        if not self.path.exists():
            return 0
        return sum(json.loads(line)["chars"] for line in self.path.read_text().splitlines() if line)

    def spend(self, chars: int, model: str, voice: str) -> None:
        with self._lock:
            if self.used() + chars > self.budget:
                raise RuntimeError(f"ElevenLabs character budget {self.budget} would be exceeded")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as f:
                f.write(json.dumps({"t": round(time.time(), 3), "chars": chars, "model": model, "voice": voice}) + "\n")


class _Engine:
    model = ""
    native_rate = True
    native_emotion = False
    stochastic = True

    def __init__(self):
        self.ledger = Ledger(home() / "elevenlabs" / "usage.jsonl", int(os.environ.get("ELEVENLABS_CHAR_BUDGET", "150000")))

    def _text(self, text: str, emotion: str | None) -> str:
        return text

    def _body(self, spec: VoiceSpec, text: str, rate: float) -> dict:
        settings = dict(spec.params.get("settings", {}))
        if self.native_rate:
            settings["speed"] = min(max(rate, SPEED[0]), SPEED[1])
        body = {"text": text, "model_id": self.model, "voice_settings": settings}
        if spec.params.get("language_code"):
            body["language_code"] = spec.params["language_code"]
        if spec.params.get("seed") is not None:
            body["seed"] = spec.params["seed"]
        return body

    def _post(self, spec: VoiceSpec, text: str, rate: float, emotion: str | None, stream: bool, attempts: int = 4):
        body = self._body(spec, self._text(text, emotion), rate)
        self.ledger.spend(len(body["text"]), self.model, spec.id)
        path = f"/v1/text-to-speech/{spec.params['voice_id']}" + ("/stream" if stream else "")
        for attempt in range(attempts):
            try:
                return urllib.request.urlopen(_request("POST", path, body, "?output_format=pcm_16000"), timeout=60)
            except urllib.error.HTTPError as error:
                if error.code not in (409, 429) and error.code < 500 or attempt == attempts - 1:
                    raise
            except (urllib.error.URLError, TimeoutError):
                if attempt == attempts - 1:
                    raise
            time.sleep(2 ** (attempt + 1))

    def _rest(self, audio: np.ndarray, rate: float) -> np.ndarray:
        if not self.native_rate:
            return audio
        remainder = rate / min(max(rate, SPEED[0]), SPEED[1])
        return au.stretch(audio, remainder) if abs(remainder - 1) > 1e-3 else audio

    def render(self, spec: VoiceSpec, text: str, rate: float, emotion: str | None) -> np.ndarray:
        with self._post(spec, text, rate, emotion, stream=False) as response:
            pcm = response.read()
        return self._rest(np.frombuffer(pcm[: len(pcm) // 2 * 2], "<i2").astype(np.float32) / 32768.0, rate)

    def stream(self, spec: VoiceSpec, text: str, rate: float = 1.0, emotion: str | None = None, chunk_bytes: int = 3200) -> Iterator[np.ndarray]:
        """Yields float32 16 kHz chunks as they arrive (rate outside the native speed range is not applied)."""
        carry = b""
        with self._post(spec, text, rate, emotion, stream=True) as response:
            while True:
                data = response.read1(chunk_bytes) if hasattr(response, "read1") else response.read(chunk_bytes)
                if not data:
                    break
                data = carry + data
                cut = len(data) // 2 * 2
                carry = data[cut:]
                if cut:
                    yield np.frombuffer(data[:cut], "<i2").astype(np.float32) / 32768.0


class V3Engine(_Engine):
    name = "elevenlabs-v3"
    model = MODELS["v3"]
    native_rate = False
    native_emotion = True

    def _text(self, text: str, emotion: str | None) -> str:
        return f"[{emotion}] {text}" if emotion else text

    def _body(self, spec: VoiceSpec, text: str, rate: float) -> dict:
        body = super()._body(spec, text, rate)
        body["voice_settings"] = {k: v for k, v in body["voice_settings"].items() if k == "stability"}
        return body


class FlashEngine(_Engine):
    name = "elevenlabs-flash"
    model = MODELS["flash"]
