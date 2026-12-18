import importlib.util
import os
import threading

import numpy as np

from .. import audio as au
from ..bank import VoiceSpec

RATE = 24_000


def available() -> bool:
    return importlib.util.find_spec("kokoro") is not None


class Engine:
    name = "kokoro"
    native_rate = True
    native_emotion = False

    def __init__(self):
        self._models: dict = {}
        self._pipelines: dict = {}
        self._lock = threading.Lock()

    def _pipeline(self, repo: str, lang_code: str):
        with self._lock:
            if (repo, lang_code) not in self._pipelines:
                import torch
                from kokoro import KModel, KPipeline

                if repo not in self._models:
                    device = os.environ.get("KOKORO_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
                    self._models[repo] = KModel(repo_id=repo).to(device).eval()
                english = None
                if lang_code == "z":
                    english = KPipeline(lang_code="a", repo_id=repo, model=False)
                self._pipelines[repo, lang_code] = KPipeline(
                    lang_code=lang_code, repo_id=repo, model=self._models[repo],
                    **({"en_callable": lambda text: next(english(text)).phonemes} if english else {}),
                )
            return self._pipelines[repo, lang_code]

    def render(self, spec: VoiceSpec, text: str, rate: float, emotion: str | None) -> np.ndarray:
        repo = spec.params.get("repo", "hexgrad/Kokoro-82M")
        pipeline = self._pipeline(repo, spec.params["lang_code"])
        chunks = [result.audio.detach().cpu().numpy() for result in pipeline(text, voice=spec.params["voice"], speed=rate, split_pattern=None) if result.audio is not None]
        if not chunks:
            return np.zeros(0, np.float32)
        return au.resample(np.concatenate(chunks).astype(np.float32), RATE)
