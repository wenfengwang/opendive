from collections.abc import Iterator
from pathlib import Path

import numpy as np
from PIL import Image

from native_data.episode import replay
from sd_server.native.layout import Step


def read_steps(root: Path) -> Iterator[tuple[Step, str]]:
    previous_path = previous_rgb = None
    for obs, target in replay(root):
        audio = np.frombuffer(obs.pcm16, dtype="<i2").astype(np.float32) / 32768
        frame = None
        if obs.frame != previous_path:
            with Image.open(obs.frame) as image:
                rgb = image.convert("RGB")
            key = (rgb.size, rgb.tobytes())
            if key != previous_rgb:
                frame = rgb
            previous_path, previous_rgb = obs.frame, key
        yield Step(audio, frame, obs.results), target
