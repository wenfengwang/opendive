"""MiniCPM-o 4.5 behind a socket file. It runs where the card is and gets only what a question carries."""

import json
import time
import traceback
from base64 import b64decode, b64encode
from collections.abc import Callable, Sequence
from multiprocessing.connection import Client, Listener
from pathlib import Path
from typing import Any

import numpy as np

from .ask import CONDITIONS, OPEN_THOUGHT, messages

SAMPLING = {"temperature": 0.7, "top_p": 0.8, "top_k": 100}
TILES = 8
THOUGHT_TOKENS = 2048
ANSWER_TOKENS = 256
ENDS = ("<|im_end|>", "<|endoftext|>")
MARKER_END = "<|tts_eos|>"


def pack(message: dict[str, Any]) -> bytes:
    def array(value: np.ndarray) -> dict[str, Any]:
        return {"dtype": value.dtype.str, "shape": value.shape, "data": b64encode(value.tobytes()).decode()}

    return json.dumps(message, ensure_ascii=False, default=array).encode()


def unpack(data: bytes) -> dict[str, Any]:
    def array(value: dict[str, Any]) -> Any:
        if value.keys() != {"dtype", "shape", "data"}:
            return value
        return np.frombuffer(b64decode(value["data"]), value["dtype"]).reshape(value["shape"])

    return json.loads(data, object_hook=array)


class ModelFailed(RuntimeError):
    """The model process is gone or broken. That is no answer, so the run it happened in does not count."""


class Model:
    """The model in its own process, once that has connected to the socket."""

    def __init__(self, address: str):
        with Listener(address, "AF_UNIX") as listener:
            self.connection = listener.accept()

    def ask(self, **question: Any) -> dict[str, Any]:
        try:
            self.connection.send_bytes(pack(question))
            reply = unpack(self.connection.recv_bytes())
        except (EOFError, OSError) as error:
            raise ModelFailed("the model process is gone") from error
        if "error" in reply:
            raise ModelFailed(reply["error"])
        return reply

    def close(self) -> None:
        self.connection.close()


def work(answer: Callable[..., dict[str, Any]], address: str) -> None:
    """Answers questions until the other end is gone, so that no idle model holds a card."""
    with Client(address, "AF_UNIX") as connection:
        while True:
            try:
                question = unpack(connection.recv_bytes())
            except EOFError:
                return
            try:
                reply = answer(**question)
            except Exception:
                connection.send_bytes(pack({"error": traceback.format_exc()}))
                raise
            connection.send_bytes(pack(reply))


class AnswerLimit:
    """Stops an answer that is too long. The thought before it has a limit of its own."""

    def __init__(self, thought_end: int):
        self.thought_end, self.left = thought_end, None

    def __call__(self, ids: Any, scores: Any, **_: Any) -> Any:
        if self.left is not None:
            self.left -= 1
        elif ids[0, -1] == self.thought_end:
            self.left = ANSWER_TOKENS
        return ids.new_full((1,), self.left == 0, dtype=bool)


def load(weights: Path, checkpoint: Path | None) -> tuple[Any, Any]:
    from sd_server.native.base import load_base, use_resampler

    model, processor = load_base(weights)
    if checkpoint:
        from peft import PeftModel

        model.llm = PeftModel.from_pretrained(model.llm, str(checkpoint / "adapter")).merge_and_unload()
        use_resampler(model, checkpoint / "adapter")
    return model, processor.tokenizer


class Chat:
    """The whole request goes in at once, one answer comes out.

    These are the steps of the model's own `chat`. That one also searches the text for speech markers afterwards, which takes seconds.
    """

    def __init__(self, model: Any, tokenizer: Any):
        self.model, self.tokenizer = model, tokenizer
        # The scores of neighbouring numbers are so close that bf16 can swap them.
        model.llm.lm_head.float().register_forward_pre_hook(lambda _, inputs: (inputs[0].float(),))

    def prompt(self, condition: str, request: str, done: Sequence[str]) -> str:
        c = CONDITIONS[condition]
        return self.tokenizer.apply_chat_template(
            messages(condition, request, done), tokenize=False, add_generation_prompt=True, use_tts_template=c.marker, enable_thinking=c.thinking,
        ) + OPEN_THOUGHT * c.thinking

    def answer(self, *, condition: str, image: np.ndarray, request: str | np.ndarray, done: Sequence[str], seed: int) -> dict[str, Any]:
        import torch
        from PIL import Image

        c, typed, model = CONDITIONS[condition], isinstance(request, str), self.model
        if c.live or c.sound == typed:
            raise ValueError(f"{condition} does not take this request")
        started = time.monotonic()
        prompt = self.prompt(condition, request if typed else "", done)
        inputs = model.processor(
            [prompt], [[Image.fromarray(image)]], [[] if typed else [request.copy()]], [[] if typed else [1]],
            max_slice_nums=TILES, use_image_id=None, stream_input=False, return_tensors="pt", max_length=8192,
        ).to(model.device)
        torch.manual_seed(seed)
        with torch.inference_mode():
            embeds, _ = model.get_vllm_embedding(inputs)
            embeds = model.get_omni_embedding(inputs, input_embeddings=embeds, chunk_length=model.config.audio_chunk_length)
            output = model.llm.generate(
                inputs_embeds=embeds, attention_mask=inputs["attention_mask"], pad_token_id=0,
                eos_token_id=self.tokenizer.convert_tokens_to_ids(list(ENDS)), max_new_tokens=ANSWER_TOKENS + THOUGHT_TOKENS * c.thinking,
                stopping_criteria=[AnswerLimit(self.tokenizer.convert_tokens_to_ids("</think>"))],
                do_sample=True, num_beams=1, repetition_penalty=1.0, **SAMPLING)
        ids = output[0].tolist()
        text, cut = body(self.tokenizer, ids)
        return {"text": OPEN_THOUGHT * c.thinking + text, "cut": cut, "tokens": len(ids), "width": embeds.shape[1],
                "seconds": round(time.monotonic() - started, 3), "prompt": prompt}


class Draw:
    """Draws the next live token with the model's own live rules, and never one that opens a thought."""

    def __init__(self, stream: Any, thought: int):
        self.decoder = stream.decoder
        self.decoder.forbidden_token_ids.append(thought)

    def seed(self, seed: int) -> None:
        import torch

        torch.manual_seed(seed)

    def __call__(self, scores: Any) -> int:
        return self.decoder.decode(logits=scores, mode="sampling", text_repetition_penalty=1.0, **SAMPLING).item()


def body(tokenizer: Any, ids: list[int]) -> tuple[str, bool]:
    """The answer without the tokens that end it, and whether it ran into the length limit instead."""
    ends = tokenizer.convert_tokens_to_ids(list(ENDS))
    cut = ids[-1] not in ends
    ids = ids if cut else ids[:-1]
    if ids[-1:] == tokenizer.convert_tokens_to_ids([MARKER_END]):
        ids = ids[:-1]
    return tokenizer.decode(ids, skip_special_tokens=False, clean_up_tokenization_spaces=False), cut
