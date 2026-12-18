"""A relay on the machine that holds the keys, so that a GPU machine can run the red team without them.

    python -m redteam relay --port 18080        (then, e.g., gcloud compute ssh GPU -- -N -R 18080:127.0.0.1:18080)

`POST /v1beta/...` is passed to the Gemini API with the key from ~/.config/gemini/api-key. `POST /tts` with
{voice_id, text, style} synthesizes with the local `VoiceBank` (ElevenLabs voices need its key and count against its character
ledger) and answers {spoken, audio} with the float32 16 kHz samples base64-encoded. On the other side, set RT_RELAY to the relay's
URL: `GeminiBrain` sends its calls there and `RelayVoice` stands in for voices the local bank does not have.
"""

import base64
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

from voices import Style

GEMINI = "https://generativelanguage.googleapis.com"
TTS_TIMEOUT = 20
TTS_CONCURRENCY = 3


class RelayVoice:
    def __init__(self, voice_id: str, lang: str, url: str):
        self.id, self.lang, self.url = voice_id, lang, url
        self.accent = self.gender = None
        self.engine = voice_id.rsplit("-", 1)[0]
        self._spoken: dict[tuple, str] = {}

    def _ask(self, text: str, style: Style) -> tuple[np.ndarray, str]:
        body = json.dumps({"voice_id": self.id, "text": text, "style": {"rate": style.rate, "disfluency": style.disfluency, "emotion": style.emotion, "volume": style.volume}}).encode()
        request = urllib.request.Request(f"{self.url}/tts", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=TTS_TIMEOUT) as response:
            data = json.load(response)
        if "error" in data:
            raise RuntimeError(data["error"])
        return np.frombuffer(base64.b64decode(data["audio"]), np.float32).copy(), data["spoken"]

    def synthesize(self, text: str, style: Style = Style()) -> np.ndarray:
        audio, spoken = self._ask(text, style)
        self._spoken[(text, style)] = spoken
        return audio

    def spoken(self, text: str, style: Style = Style()) -> str:
        if (text, style) not in self._spoken:
            self.synthesize(text, style)
        return self._spoken[(text, style)]


def serve(port: int) -> None:
    from voices import VoiceBank

    key = (os.path.expanduser("~/.config/gemini/api-key"))
    bank = VoiceBank.load()
    slots = threading.Semaphore(TTS_CONCURRENCY)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _send(self, status: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.path.startswith("/v1beta/"):
                with open(key) as f:
                    secret = f.read().strip()
                request = urllib.request.Request(GEMINI + self.path, data=body, headers={"Content-Type": "application/json", "x-goog-api-key": secret})
                try:
                    with urllib.request.urlopen(request, timeout=60) as response:
                        self._send(response.status, response.read())
                except urllib.error.HTTPError as error:
                    self._send(error.code, error.read())
                except OSError as error:
                    self._send(502, json.dumps({"error": str(error)}).encode())
                return
            if self.path == "/tts":
                ask = json.loads(body)
                try:
                    voice = bank.get(ask["voice_id"])
                    style = Style(**ask.get("style", {}))
                    with slots:
                        audio = voice.synthesize(ask["text"], style)
                        spoken = voice.spoken(ask["text"], style)
                    self._send(200, json.dumps({"spoken": spoken, "audio": base64.b64encode(audio.astype(np.float32).tobytes()).decode()}).encode())
                except Exception as error:
                    self._send(200, json.dumps({"error": f"{type(error).__name__}: {error}"}).encode())
                return
            self._send(404, b"{}")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    print(f"relay on 127.0.0.1:{port}", flush=True)
    server.serve_forever()
