"""`respond` for `TurnBackend` that calls an OpenAI-compatible chat endpoint (vLLM) with the frame and the speech as inline media."""

import base64
import io
import json
import urllib.request
from collections.abc import Callable, Iterator

import numpy as np
from PIL import Image


def wav_bytes(audio: np.ndarray, rate: int = 16000) -> bytes:
    import wave

    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    return out.getvalue()


def data_url(mime: str, raw: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}"


class OpenAIChat:
    def __init__(self, url: str, model: str, *, max_tokens: int = 64, temperature: float = 0.0, audio_part: str = "input_audio", extra: dict | None = None):
        self.url = url.rstrip("/") + "/chat/completions"
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.audio_part = audio_part
        self.extra = extra or {}

    def audio_part_for(self, audio: np.ndarray) -> dict:
        raw = wav_bytes(audio)
        if self.audio_part == "input_audio":
            return {"type": "input_audio", "input_audio": {"data": base64.b64encode(raw).decode(), "format": "wav"}}
        return {"type": "audio_url", "audio_url": {"url": data_url("audio/wav", raw)}}

    def _request(self, system: str, frame: Image.Image | None, audio: np.ndarray | None, texts: list[str], history: list[dict] | None, **body) -> urllib.request.Request:
        messages = [{"role": "system", "content": system}]
        for turn in history or []:
            earlier = [self.audio_part_for(turn["audio"])] if turn["audio"] is not None else []
            earlier += [{"type": "text", "text": text} for text in turn["texts"]]
            messages += [{"role": "user", "content": earlier or [{"type": "text", "text": "(no input)"}]}, {"role": "assistant", "content": turn["reply"] or "none"}]
        content: list[dict] = []
        if frame is not None:
            png = io.BytesIO()
            frame.save(png, format="PNG")
            content.append({"type": "image_url", "image_url": {"url": data_url("image/png", png.getvalue())}})
        if audio is not None:
            content.append(self.audio_part_for(audio))
        for text in texts:
            content.append({"type": "text", "text": text})
        body = {"model": self.model, "stream": True, "max_tokens": self.max_tokens, "temperature": self.temperature,
                "messages": messages + [{"role": "user", "content": content}], **self.extra, **body}
        return urllib.request.Request(self.url, json.dumps(body).encode(), {"Content-Type": "application/json"})

    def __call__(self, system: str, frame: Image.Image | None, audio: np.ndarray | None, texts: list[str], history: list[dict] | None = None) -> Iterator[str]:
        with urllib.request.urlopen(self._request(system, frame, audio, texts, history), timeout=300) as response:
            for line in response:
                line = line.decode().strip()
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                delta = json.loads(line[5:])["choices"][0]["delta"].get("content")
                if delta:
                    yield delta

    def warm(self, system: str, frame: Image.Image | None, history: list[dict] | None = None) -> None:
        """Makes the server prefill the system prompt, the history and the frame, which every later call with them shares as its prefix."""
        request = self._request(system, frame, None, [], history, max_tokens=1, stream=False)
        with urllib.request.urlopen(request, timeout=300) as response:
            response.read()

def canonical(audio: np.ndarray, rate: int = 16000, floor: float = 0.005, lead: float = 0.2, tail: float = 0.3) -> np.ndarray:
    """The speech of `audio` with its leading silence cut to `lead` seconds and its trailing silence replaced by `tail` seconds, so that the judge hears the same thing wherever the unit boundaries fell."""
    loud = np.flatnonzero(np.abs(audio) > floor)
    if not len(loud):
        return audio
    return np.concatenate([np.zeros(int(lead * rate), audio.dtype), audio[loud[0]:loud[-1] + 1], np.zeros(int(tail * rate), audio.dtype)])


def completeness_judge(chat: "OpenAIChat", prompt: str, *, normalise: bool = False) -> Callable[[np.ndarray], bool]:
    """A `GatedTurnBackend` judge: True when the model hears a finished sentence. It sees the audio only and answers in one word."""

    def judge(audio: np.ndarray) -> bool:
        heard = canonical(audio) if normalise else audio
        return not "".join(chat(prompt, None, heard, [], [])).strip().lower().startswith("unfinished")

    return judge


def done_judge(chat: "OpenAIChat", prompt: str) -> Callable[[np.ndarray, Image.Image], bool]:
    """A `DoneJudge` judge: True when the model, given the spoken request and the screen as it is now, says `done`."""

    def judge(audio: np.ndarray, frame: Image.Image) -> bool:
        return "".join(chat(prompt, frame, audio, [], [])).strip().lower().startswith("done")

    return judge
