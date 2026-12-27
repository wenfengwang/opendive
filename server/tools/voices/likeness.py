"""Says how much alike two voices are, with a model that was trained to recognize speakers."""

import os
from collections.abc import Callable

import numpy as np

from . import audio as au
from .bank import VoiceSpec

MODEL = {"name": "Wespeaker/wespeaker-voxceleb-resnet221-LM", "version": "26732f43821f238bfb258c5ef54924a798e62118", "license": "Apache-2.0"}


class Likeness:
    """Turns a clip into a vector of length one. The product of two such vectors says how much alike the voices are."""

    def __init__(self):
        import onnxruntime
        from huggingface_hub import hf_hub_download

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = int(os.environ.get("OMP_NUM_THREADS", 8))
        model = hf_hub_download(MODEL["name"], "voxceleb_resnet221_LM.onnx", revision=MODEL["version"])
        self._session = onnxruntime.InferenceSession(model, options, providers=["CPUExecutionProvider"])

    def __call__(self, sound: np.ndarray) -> np.ndarray:
        import torch
        from torchaudio.compliance.kaldi import fbank

        features = fbank(torch.from_numpy(sound)[None] * 32768, num_mel_bins=80, dither=0.0, sample_frequency=au.RATE, window_type="hamming", use_energy=False)
        features = features - features.mean(0, keepdim=True)
        [vector] = self._session.run(None, {self._session.get_inputs()[0].name: features[None].numpy()})[0]
        return vector / np.linalg.norm(vector)


class ReferenceLikeness:
    """Says how much a clip sounds like the one its voice was cloned from."""

    def __init__(self, likeness: Callable[[np.ndarray], np.ndarray]):
        self._likeness = likeness
        self._references: dict[str, np.ndarray] = {}

    def __call__(self, voice: VoiceSpec, sound: np.ndarray) -> float:
        if voice.id not in self._references:
            self._references[voice.id] = self._likeness(au.load(voice.params["ref"]))
        return float(self._references[voice.id] @ self._likeness(sound))
