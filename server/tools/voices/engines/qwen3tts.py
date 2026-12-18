import importlib.util
import os
import threading
from pathlib import Path

import numpy as np

from .. import audio as au
from ..bank import VoiceSpec

MODELS = {"clone": "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "custom": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice", "design": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign"}
LANGUAGES = {"en": "English", "zh": "Chinese"}
REFS = Path(__file__).parents[1] / "refs"
TOKENS_PER_SECOND = 12.5


def available() -> bool:
    if importlib.util.find_spec("qwen_tts") is None:
        return False
    import torch

    return torch.cuda.is_available()


class Engine:
    name = "qwen3tts"
    native_rate = False
    native_emotion = False
    stochastic = True

    def __init__(self):
        self._models: dict = {}
        self._prompts: dict = {}
        self._lock = threading.Lock()

    def _model(self, mode: str):
        if mode not in self._models:
            import torch
            from qwen_tts import Qwen3TTSModel

            self._models[mode] = Qwen3TTSModel.from_pretrained(
                os.environ.get(f"QWEN3TTS_{mode.upper()}", MODELS[mode]), device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa",
            )
        return self._models[mode]

    def _prompt(self, spec: VoiceSpec):
        ref = spec.params["ref"]
        if ref not in self._prompts:
            audio = au.load(REFS / ref)
            self._prompts[ref] = self._model("clone").create_voice_clone_prompt(ref_audio=(audio, au.RATE), ref_text=spec.params["ref_text"])
        return self._prompts[ref]

    def render(self, spec: VoiceSpec, text: str, rate: float, emotion: str | None) -> np.ndarray:
        return self.render_batch(spec, [text], rate, emotion)[0]

    def render_batch(self, spec: VoiceSpec, texts: list[str], rate: float, emotion: str | None) -> list[np.ndarray]:
        import torch

        mode = spec.params.get("mode", "clone")
        languages = [LANGUAGES[spec.lang]] * len(texts)
        per_unit = 0.35 if spec.lang == "zh" else 0.1
        limit = {"max_new_tokens": int(TOKENS_PER_SECOND * (3 + per_unit * max(map(len, texts))))}
        with self._lock:
            torch.manual_seed(spec.params.get("seed", 0))
            if mode == "clone":
                wavs, sr = self._model("clone").generate_voice_clone(text=texts, language=languages, voice_clone_prompt=self._prompt(spec), **limit)
            elif mode == "custom":
                n = len(texts)
                wavs, sr = self._model("custom").generate_custom_voice(text=texts, language=languages, speaker=[spec.params["speaker"]] * n, instruct=[spec.params.get("instruct", "")] * n, **limit)
            else:
                wavs, sr = self._model("design").generate_voice_design(text=texts, language=languages, instruct=[spec.params["instruct"]] * len(texts), **limit)
        return [au.resample(np.asarray(w, dtype=np.float32), sr) for w in wavs]
