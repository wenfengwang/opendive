"""Speech to text for the cascade backend.

A `Transcriber` opens one `Utterance` per stretch of speech. The backend feeds it every 16 kHz mono float32 chunk from
the first loud chunk on, marking which chunks were speech, and asks `stable(token)` for the text of everything fed so far
once the speaker has paused. That answer is speculative: if more speech is fed afterwards it is discarded and the next
`stable` covers the whole utterance again. Feeding only silence after an answer keeps it, so the draft and the commit of
one request share one transcription. `partial()` is the newest text without waiting (empty when the implementation has
none). `close` says no more audio will come; a `stable` running or started after it still answers.
`feed` and `partial` never block; `stable` blocks and may run on another thread than `feed`; `token.cancel()` makes it
raise `Cancelled` at once.
"""

import io
import json
import re
import threading
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from .calls import Token, post_form

RATE = 16_000


@dataclass(frozen=True)
class Transcript:
    text: str
    audio_seconds: float
    ms: float
    reused: bool = False


class Utterance(Protocol):
    def feed(self, audio: np.ndarray, speech: bool) -> None: ...

    def partial(self) -> str: ...

    def stable(self, token: Token) -> Transcript: ...

    def close(self) -> None: ...


class Transcriber(Protocol):
    def open(self) -> Utterance: ...


def wav_bytes(audio: np.ndarray, rate: int = RATE) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    return out.getvalue()


ASR_TAG = re.compile(r"^\s*language\s+[^<]*<asr_text>", re.S)


def clean_asr_text(text: str) -> str:
    return ASR_TAG.sub("", text).strip()


class Buffered:
    """An utterance that keeps its audio and transcribes all of it in one call (`decode(audio, token) -> text`), the way
    Qwen3-ASR is served over HTTP: the model re-decodes the whole utterance; there is no incremental state to resume."""

    def __init__(self, decode: Callable[[np.ndarray, Token], str], max_seconds: float = 30.0):
        self.decode = decode
        self.max_samples = int(max_seconds * RATE)
        self._lock = threading.Lock()
        self._chunks: list[np.ndarray] = []
        self._samples = 0
        self._spoken = 0
        self._last: tuple[int, Transcript] | None = None

    def feed(self, audio: np.ndarray, speech: bool) -> None:
        with self._lock:
            self._chunks.append(audio)
            self._samples += len(audio)
            if speech:
                self._spoken = self._samples

    def partial(self) -> str:
        last = self._last
        return last[1].text if last else ""

    def stable(self, token: Token) -> Transcript:
        with self._lock:
            spoken = self._spoken
            last = self._last
            audio = np.concatenate(self._chunks)[-self.max_samples:] if self._chunks else np.zeros(0, np.float32)
        if last is not None and last[0] == spoken:
            return Transcript(last[1].text, last[1].audio_seconds, 0.0, reused=True)
        started = time.perf_counter()
        text = self.decode(audio, token)
        transcript = Transcript(text, len(audio) / RATE, (time.perf_counter() - started) * 1000)
        with self._lock:
            if self._spoken == spoken:
                self._last = (spoken, transcript)
        return transcript

    def close(self) -> None:
        pass


class HttpTranscriber:
    """Qwen3-ASR behind the OpenAI transcription route `POST {url}/audio/transcriptions` (multipart `file`, `model`,
    optional `language` and `prompt`; JSON answer with `text`), which SGLang-Omni (`sgl-omni serve`), vLLM and
    `qwen-asr-serve` all offer. Qwen3-ASR reads `prompt` as context that biases the transcript towards its words;
    `context()`, when given, is asked at every decode and joined to the fixed `prompt`."""

    def __init__(self, url: str, model: str, *, language: str | None = None, prompt: str | None = None, context: Callable[[], str] | None = None,
                 timeout: float = 5.0, max_seconds: float = 30.0):
        self.url = url.rstrip("/") + "/audio/transcriptions"
        self.model = model
        self.language = language
        self.prompt = prompt
        self.context = context
        self.timeout = timeout
        self.max_seconds = max_seconds

    def open(self) -> Buffered:
        return Buffered(self.decode, self.max_seconds)

    def decode(self, audio: np.ndarray, token: Token) -> str:
        fields = {"model": self.model, "response_format": "json"}
        if self.language:
            fields["language"] = self.language
        prompt = ", ".join(p for p in (self.prompt, self.context() if self.context else None) if p)
        if prompt:
            fields["prompt"] = prompt
        with post_form(self.url, fields, {"file": ("speech.wav", "audio/wav", wav_bytes(audio))}, token, timeout=self.timeout) as call:
            body = json.loads(call.read())
        return clean_asr_text(body.get("text", ""))
