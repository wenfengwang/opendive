"""A minimal Gemini generateContent client with a spending ledger and a hard cap.

The API key is read from ~/.config/gemini/api-key on every client construction and sent only in the `x-goog-api-key` header, never in
a URL, an error message or a file. Cost is computed from the response's usageMetadata (prompt tokens at the input price, candidate and
thought tokens at the output price) with the prices below, which are the paid-tier list prices on ai.google.dev/gemini-api/docs/pricing
as read on 2026-12-18 (gemini-3.8-flash: the rate in force through 2026-12-31; gemini-3.5-transcribe: the audio input price). Every call is appended to the ledger (one per user by default, shared by
all rounds and archives); a call is refused once the ledger's total reaches the cap.
"""

import base64
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

KEY_FILE = Path.home() / ".config" / "gemini" / "api-key"
LEDGER = Path.home() / ".cache" / "redteam_judge" / "gemini_spend.jsonl"
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
PRICES = {
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-3.1-pro-preview": (2.00, 12.00),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-3.5-transcribe": (2.00, 12.00),
}
CAP_USD = 55.0


class BudgetExceeded(RuntimeError):
    pass


class JudgeError(RuntimeError):
    pass


@dataclass
class Usage:
    prompt: int
    output: int
    thoughts: int
    cost: float


class Ledger:
    def __init__(self, path: Path, cap: float = CAP_USD):
        self.path = Path(path)
        self.cap = cap
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]

    def total(self) -> float:
        return sum(e["cost"] for e in self.entries())

    def check(self) -> None:
        spent = self.total()
        if spent >= self.cap:
            raise BudgetExceeded(f"Gemini spending {spent:.2f} USD has reached the cap of {self.cap:.2f} USD")

    def add(self, **entry: Any) -> None:
        with self.path.open("a") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def cost(model: str, usage: dict) -> Usage:
    if model not in PRICES:
        raise JudgeError(f"no price for {model}; add it to PRICES before using it")
    p_in, p_out = PRICES[model]
    prompt = int(usage.get("promptTokenCount", 0))
    output = int(usage.get("candidatesTokenCount", 0))
    thoughts = int(usage.get("thoughtsTokenCount", 0))
    return Usage(prompt, output, thoughts, (prompt * p_in + (output + thoughts) * p_out) / 1e6)


def image_part(jpeg: bytes) -> dict:
    return {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}}


def audio_part(wav: bytes) -> dict:
    return {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav).decode()}}


class Gemini:
    def __init__(self, model: str, ledger: Ledger, key_file: Path = KEY_FILE, timeout: float = 180.0, retries: int = 3):
        if model not in PRICES:
            raise JudgeError(f"no price for {model}; add it to PRICES before using it")
        self.model = model
        self.ledger = ledger
        self.timeout = timeout
        self.retries = retries
        self._key = Path(key_file).read_text().strip()

    def generate(self, parts: list[dict], *, tag: str, schema: dict | None = None, mime: str = "application/json") -> tuple[str, Usage]:
        self.ledger.check()
        config: dict[str, Any] = {"responseMimeType": mime}
        if schema:
            config["responseSchema"] = schema
        body = json.dumps({"contents": [{"role": "user", "parts": parts}], "generationConfig": config}).encode()
        request = urllib.request.Request(ENDPOINT.format(model=self.model), data=body, method="POST",
                                         headers={"Content-Type": "application/json", "x-goog-api-key": self._key})
        last = ""
        for attempt in range(self.retries):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    data = json.load(response)
                break
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}"
                if e.code not in (429, 500, 502, 503, 504):
                    raise JudgeError(f"{self.model}: {last}") from None
            except (urllib.error.URLError, TimeoutError) as e:
                last = type(e).__name__
            time.sleep(5 * (attempt + 1))
        else:
            raise JudgeError(f"{self.model}: {last} after {self.retries} attempts")
        usage = cost(self.model, data.get("usageMetadata", {}))
        self.ledger.add(t=time.time(), model=self.model, tag=tag, prompt_tokens=usage.prompt, output_tokens=usage.output,
                        thought_tokens=usage.thoughts, cost=round(usage.cost, 6))
        candidates = data.get("candidates") or []
        text = "".join(p.get("text", "") for p in (candidates[0].get("content", {}).get("parts", []) if candidates else []))
        if not text:
            raise JudgeError(f"{self.model}: empty answer ({(candidates[0].get('finishReason') if candidates else 'no candidates')})")
        return text, usage
