import importlib.util
import threading

import numpy as np

from .. import audio as au
from ..bank import VoiceSpec, home


def available() -> bool:
    return importlib.util.find_spec("piper_tts") is not None


class Engine:
    name = "piper"
    native_rate = True
    native_emotion = False

    def __init__(self):
        self._voices: dict = {}
        self._lock = threading.Lock()

    def _voice(self, model: str):
        with self._lock:
            if model not in self._voices:
                from piper_tts import PiperVoice
                from piper_tts.download_voices import download_voice

                directory = home() / "piper"
                directory.mkdir(parents=True, exist_ok=True)
                if not (directory / f"{model}.onnx").exists():
                    download_voice(model, directory)
                self._voices[model] = PiperVoice.load(directory / f"{model}.onnx", download_dir=directory)
            return self._voices[model]

    def render(self, spec: VoiceSpec, text: str, rate: float, emotion: str | None) -> np.ndarray:
        from piper_tts import SynthesisConfig

        voice = self._voice(spec.params["model"])
        speaker = spec.params.get("speaker")
        config = SynthesisConfig(
            speaker_id=voice.config.speaker_id_map[speaker] if speaker is not None else None,
            length_scale=voice.config.length_scale / rate,
        )
        chunks = [c.audio_float_array for c in voice.synthesize(text, config)]
        if not chunks:
            return np.zeros(0, np.float32)
        return au.resample(np.concatenate(chunks), voice.config.sample_rate)
