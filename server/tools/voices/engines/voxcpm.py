import importlib.util
import os
import threading
from pathlib import Path

import numpy as np

from .. import audio as au
from ..bank import VoiceSpec

REFS = Path(__file__).parents[1] / "refs"


def available() -> bool:
    if importlib.util.find_spec("voxcpm") is None:
        return False
    import torch

    return torch.cuda.is_available()


class Engine:
    name = "voxcpm2"
    native_rate = False
    native_emotion = False
    stochastic = True

    def __init__(self):
        self._model = None
        self._lock = threading.Lock()

    def render(self, spec: VoiceSpec, text: str, rate: float, emotion: str | None) -> np.ndarray:
        import torch
        from voxcpm import VoxCPM

        with self._lock:
            if self._model is None:
                self._model = VoxCPM.from_pretrained(os.environ.get("VOXCPM_MODEL", "openbmb/VoxCPM2"), load_denoiser=False)
            torch.manual_seed(spec.params.get("seed", 0))
            if "ref" in spec.params:
                ref = str(REFS / spec.params["ref"])
                wav = self._model.generate(
                    text=text, prompt_wav_path=ref, prompt_text=spec.params["ref_text"], reference_wav_path=ref,
                    cfg_value=spec.params.get("cfg", 2.0), inference_timesteps=spec.params.get("steps", 10),
                )
            else:
                wav = self._model.generate(text=f"({spec.params['design']}){text}", cfg_value=spec.params.get("cfg", 2.0), inference_timesteps=spec.params.get("steps", 10))
            sr = self._model.tts_model.sample_rate
        return au.resample(np.asarray(wav, dtype=np.float32), sr)
