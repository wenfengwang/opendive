"""H Company Holo grounding models (Qwen3.5-based, Apache-2.0) through Transformers.

The prompt and output format follow H Company's localization recipe (hcompai/hai-cookbook, Holo2 notebook, and
the Holo-3.1 model card): the image is resized with the Qwen `smart_resize` rule, the model answers with JSON
`{"x": int, "y": int}` on a 0..1000 grid over the resized image, and thinking is off.
"""

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from .base import Located

SCHEMA = (
    "{'properties': {'x': {'description': 'The x coordinate, normalized between 0 and 1000.', 'maximum': 1000, "
    "'minimum': 0, 'title': 'X', 'type': 'integer'}, 'y': {'description': 'The y coordinate, normalized between 0 "
    "and 1000.', 'maximum': 1000, 'minimum': 0, 'title': 'Y', 'type': 'integer'}}, 'required': ['x', 'y'], "
    "'title': 'ClickCoordinates', 'type': 'object'}"
)
PROMPT = (
    "Localize an element on the GUI image according to the provided target and output a click position.\n"
    f"     * You must output a valid JSON following the format: {SCHEMA}\n"
    "     Your target is:"
)
GRID = 1000.0
ANSWER = re.compile(r'"x"\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*"y"\s*:\s*(-?\d+(?:\.\d+)?)')


def parse_answer(text: str) -> tuple[float, float] | None:
    """The grid position in a model answer, or None when it holds none."""
    try:
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])
        return float(data["x"]), float(data["y"])
    except (ValueError, KeyError, TypeError):
        pass
    match = ANSWER.search(text)
    return (float(match[1]), float(match[2])) if match else None


def to_pixels(grid_x: float, grid_y: float, width: int, height: int) -> Located:
    return Located(min(max(grid_x, 0.0), GRID) / GRID * width, min(max(grid_y, 0.0), GRID) / GRID * height)


@dataclass
class _Clock:
    """A generation streamer that records when each token arrives."""

    started: float = 0.0
    stamps: list[float] = field(default_factory=list)
    skipped_prompt: bool = False

    def put(self, value: Any) -> None:
        if not self.skipped_prompt:
            self.skipped_prompt = True
            return
        self.stamps.append(time.perf_counter())

    def end(self) -> None:
        pass


class HoloGrounder:
    def __init__(self, model_path: str, *, device: str = "cuda", max_new_tokens: int = 32, experts: str | None = None):
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor

        self._torch = torch
        self.processor = AutoProcessor.from_pretrained(model_path)
        options = {} if experts is None else {"experts_implementation": experts}
        self.model = AutoModelForImageTextToText.from_pretrained(model_path, dtype=torch.bfloat16, device_map=device, **options).eval()
        self.max_new_tokens = max_new_tokens
        self.last: dict[str, Any] = {}

    def locate(self, image: Image.Image, target: str) -> Located | None:
        from transformers.models.qwen2_vl.image_processing_qwen2_vl import smart_resize

        torch = self._torch
        config = self.processor.image_processor
        height, width = smart_resize(
            image.height, image.width, factor=config.patch_size * config.merge_size,
            min_pixels=config.size["shortest_edge"], max_pixels=config.size["longest_edge"],
        )
        resized = image.convert("RGB").resize((width, height), resample=Image.Resampling.LANCZOS)
        messages = [{"role": "user", "content": [{"type": "image", "image": resized}, {"type": "text", "text": f"{PROMPT}\n{target}"}]}]
        text = self.processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        inputs = self.processor(text=[text], images=[resized], padding=True, return_tensors="pt").to(self.model.device)
        clock = _Clock()
        torch.cuda.synchronize()
        clock.started = time.perf_counter()
        with torch.inference_mode():
            ids = self.model.generate(**inputs, max_new_tokens=self.max_new_tokens, do_sample=False, streamer=clock)
        torch.cuda.synchronize()
        done = time.perf_counter()
        answer = self.processor.decode(ids[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True)
        self.last = {
            "answer": answer, "prompt_tokens": int(inputs["input_ids"].shape[1]), "resized": [width, height],
            "first_token_ms": (clock.stamps[0] - clock.started) * 1000 if clock.stamps else None,
            "total_ms": (done - clock.started) * 1000,
        }
        grid = parse_answer(answer)
        return None if grid is None else to_pixels(*grid, image.width, image.height)
