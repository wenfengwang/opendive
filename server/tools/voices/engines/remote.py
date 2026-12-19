import io
import json
import urllib.request

import numpy as np

from .. import audio as au
from ..bank import VoiceSpec


def offered(url: str) -> list[dict]:
    with urllib.request.urlopen(f"{url.rstrip('/')}/engines", timeout=5) as response:
        return json.load(response)["engines"]


class RemoteEngine:
    def __init__(self, url: str, name: str, native_rate: bool, native_emotion: bool, stochastic: bool = False):
        self.url = url.rstrip("/")
        self.name = name
        self.native_rate = native_rate
        self.native_emotion = native_emotion
        self.stochastic = stochastic

    def render(self, spec: VoiceSpec, text: str, rate: float, emotion: str | None) -> np.ndarray:
        body = json.dumps({"voice": spec.id, "text": text, "rate": rate, "emotion": emotion, "seed": spec.params.get("seed")}).encode()
        request = urllib.request.Request(f"{self.url}/render", data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request, timeout=600) as response:
            data, rate_in = au.read_wav(io.BytesIO(response.read()))
        return au.resample(data, rate_in)
