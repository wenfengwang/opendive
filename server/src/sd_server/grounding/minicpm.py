"""The MiniCPM-o 4.5 already loaded for the duplex loop, asked through its ordinary `chat` path to point at a described element.

`chat` slices a large picture into up to `max_slice_nums` tiles of about 448 px plus a small overview, 64 tokens each, which is
the resolution mode the model was trained for. The duplex path feeds one 448 px picture per unit and does not use it.
The model answers in the command language of the prompt, `click X,Y` on a 0..1000 grid over the whole picture, sometimes with a space
instead of the comma.
"""

import re
from typing import Any

from PIL import Image

from ..model.prompt import SYSTEM_PROMPT
from .base import Located

GRID = 1000.0
ANSWER = re.compile(r"(?:click|double|rclick|move)\s+(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)


def parse_answer(text: str) -> tuple[float, float] | None:
    match = ANSWER.search(text)
    return (float(match[1]), float(match[2])) if match else None


class MiniCPMGrounder:
    def __init__(self, model: Any, tokenizer: Any, *, max_slice_nums: int = 9, max_new_tokens: int = 40):
        self.model = model
        self.tokenizer = tokenizer
        self.max_slice_nums = max_slice_nums
        self.max_new_tokens = max_new_tokens
        self.last: dict[str, Any] = {}

    def locate(self, image: Image.Image, target: str) -> Located | None:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": [image, f"Please click {target}."]}]
        answer = self.model.chat(
            msgs=messages, tokenizer=self.tokenizer, max_new_tokens=self.max_new_tokens, do_sample=False,
            max_slice_nums=self.max_slice_nums, use_tts_template=False, enable_thinking=False,
        )
        self.last = {"answer": str(answer)}
        grid = parse_answer(str(answer))
        if grid is None:
            return None
        x, y = (min(max(v, 0.0), GRID) / GRID for v in grid)
        return Located(x * image.width, y * image.height)
