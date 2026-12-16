"""`respond` for `TurnBackend` that runs a Hugging Face omni checkpoint (Gemma 4, or Qwen2.5-Omni-derived such as ROMA) in-process."""

import threading
from collections.abc import Iterator

import numpy as np
from PIL import Image


class HFOmni:
    def __init__(self, path: str, *, kind: str, max_new_tokens: int = 64, temperature: float = 0.2):
        import torch
        from transformers import AutoProcessor

        self.torch = torch
        self.kind = kind
        self.max_new_tokens = max_new_tokens
        self.temperature = temperature
        self.processor = AutoProcessor.from_pretrained(path)
        if kind == "gemma":
            from transformers import AutoModelForMultimodalLM

            self.processor.image_processor.max_soft_tokens = 1120
            self.model = AutoModelForMultimodalLM.from_pretrained(path, dtype=torch.bfloat16, device_map="cuda")
        else:
            from transformers import Qwen2_5OmniForConditionalGeneration

            self.model = Qwen2_5OmniForConditionalGeneration.from_pretrained(path, dtype=torch.bfloat16, device_map="cuda", enable_audio_output=False)
        self.model.eval()

    def __call__(self, system: str, frame: Image.Image | None, audio: np.ndarray | None, texts: list[str], history: list[dict] | None = None) -> Iterator[str]:
        from transformers import TextIteratorStreamer

        content: list[dict] = []
        if frame is not None:
            content.append({"type": "image", "image": frame})
        for text in texts:
            content.append({"type": "text", "text": text})
        if audio is not None:
            content.append({"type": "audio", "audio": audio})
        messages = [{"role": "system", "content": [{"type": "text", "text": system}]}, {"role": "user", "content": content}]
        inputs = self.processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=True, return_dict=True, return_tensors="pt")
        inputs = inputs.to(self.model.device)
        streamer = TextIteratorStreamer(self.processor.tokenizer, skip_prompt=True, skip_special_tokens=True)
        kwargs = dict(inputs, streamer=streamer, max_new_tokens=self.max_new_tokens, do_sample=self.temperature > 0)
        if self.temperature > 0:
            kwargs["temperature"] = self.temperature
        generate = self.model.thinker.generate if self.kind == "roma" else self.model.generate
        thread = threading.Thread(target=lambda: generate(**kwargs))
        thread.start()
        yield from (piece for piece in streamer if piece)
        thread.join()
