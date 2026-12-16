"""Checks that a restored prefix gives the same greedy output as a freshly prepared session: python verify_restore.py minicpm|gander"""

import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
import hit_duplex
import scene
from sd_server.model.prompt import SYSTEM_PROMPT


def trace(backend, image, audio):
    out = []
    for u in range(len(audio) // 16000):
        backend.prefill(audio[u * 16000:(u + 1) * 16000], image, 0.0)
        out.append("".join(getattr(e, "text", "<L>" if type(e).__name__ == "Listening" else "<E>") for e in backend.generate()))
    return out


def main() -> None:
    name = sys.argv[1]
    backend = hit_duplex.make_backend(name, "tools")
    backend.decode_mode = "greedy"
    if hasattr(backend, "temperature"):
        backend.temperature = 0.0
    image = scene.render_page(1280, 720)
    speech = scene.speak("Please click the blue Submit button.")
    audio = np.concatenate([np.zeros(2 * 16000, np.float32), speech, np.zeros(5 * 16000, np.float32)])
    runs = []
    for _ in range(4):
        if len(sys.argv) > 2 and sys.argv[2] == "fresh":
            from sd_server.model.minicpm import MiniCPMBackend

            MiniCPMBackend.reset(backend, SYSTEM_PROMPT)
        else:
            backend.reset(SYSTEM_PROMPT)
        runs.append(trace(backend, image, audio))
    for r in runs:
        print(r)
    print("restore matches fresh:", all(r == runs[0] for r in runs))


if __name__ == "__main__":
    main()
