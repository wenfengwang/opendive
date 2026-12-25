"""MiniCPM-o 4.5 behind a socket file. It runs where the card is and gets only what a question carries."""

import json
import time
import traceback
from base64 import b64decode, b64encode
from collections.abc import Callable, Sequence
from multiprocessing.connection import Client, Listener
from typing import Any

import numpy as np

from sd_server.native.format import AUDIO_SLOT, THINK, UNIT_END, VIEW_SLOT, Codec, Span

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


def load(weights: str, adapter: str | None) -> tuple[Any, Any, Any]:
    import torch
    from transformers import AutoModel, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(weights, trust_remote_code=True, local_files_only=True)
    model = AutoModel.from_pretrained(
        weights, trust_remote_code=True, local_files_only=True, use_safetensors=True, init_tts=False,
        attn_implementation="sdpa", torch_dtype=torch.bfloat16,
    ).eval().cuda()
    if adapter:
        from peft import PeftModel

        PeftModel.from_pretrained(model.llm, adapter).eval()
    model.prepare_processor(tokenizer=tokenizer)
    # The scores of neighbouring numbers are so close that bf16 can swap them.
    model.llm.lm_head.float().register_forward_pre_hook(lambda _, args: (args[0].float(),))
    return torch, tokenizer, model


class Chat:
    """The whole request goes in at once, one answer comes out.

    These are the steps of the model's own `chat`. That one also searches the text for speech markers afterwards, which takes seconds.
    """

    def __init__(self, weights: str, adapter: str | None = None):
        self.torch, self.tokenizer, self.model = load(weights, adapter)

    def prompt(self, condition: str, request: str, done: Sequence[str]) -> str:
        c = CONDITIONS[condition]
        return self.tokenizer.apply_chat_template(
            messages(condition, request, done), tokenize=False, add_generation_prompt=True, use_tts_template=c.marker, enable_thinking=c.thinking,
        ) + OPEN_THOUGHT * c.thinking

    def answer(self, *, condition: str, image: np.ndarray, request: str | np.ndarray, done: Sequence[str], seed: int) -> dict[str, Any]:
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
        self.torch.manual_seed(seed)
        with self.torch.inference_mode():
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


class Stream:
    """The model's own live encoders and decoder, one second at a time and without its voice. Live needs a process of its own:
    it switches the processor, which chat would share, to streaming.

    The model's own live step leaves out the line break between two rows of tiles, so it is not used.
    """

    def __init__(self, weights: str, adapter: str | None = None):
        self.torch, self.tokenizer, self.model = load(weights, adapter)
        # as_duplex always calls this, and it would read two pickle files.
        self.model.init_tts = lambda *_, **__: None
        self.model.requires_grad_(False)
        self.duplex = self.model.as_duplex(generate_audio=False)
        self.decoder = self.duplex.decoder
        self.lead = np.zeros((self.duplex.FIRST_CHUNK_MS - self.duplex.CHUNK_MS) * self.duplex.SAMPLE_RATE // 1000, np.float32)
        self.codec = Codec(self.tokenizer)
        self.unit_end, thought, self.view, self.audio = self.tokenizer.convert_tokens_to_ids([UNIT_END, THINK, VIEW_SLOT, AUDIO_SLOT])
        self.decoder.forbidden_token_ids.append(thought)

    def start(self, prefix: Sequence[Span], seed: int) -> None:
        """What `prepare` does, but the prompt is read in one pass instead of one per token."""
        self.model.reset_session(reset_token2wav_cache=False)
        self.duplex.clear_break_event()
        self.duplex.clear_session_stop()
        self.duplex._reset_streaming_state()
        self.decoder.reset()
        self.model.init_streaming_processor()
        self.feed([token for span in prefix for token in span.ids])
        self.decoder.register_system_prompt()
        self.torch.manual_seed(seed)

    def observe(self, spans: Sequence[Span]) -> Any:
        """Reads what one unit brings. The first output token comes from the last token read here."""
        self.decoder.register_unit_start()
        *before, last = map(self.embed, spans)
        for vectors in before:
            self.decoder.feed(vectors)
        logits = self.decoder.feed(last, return_logits=True)[0]
        self.reply_at = self.decoder.get_cache_length()
        return logits

    def embed(self, span: Span) -> Any:
        """One vector for each token. Those in the slots come from the picture or the sound."""
        vectors = self.decoder.embed_tokens(list(span.ids))
        if span.part == "screen":
            vectors[[token == self.view for token in span.ids]] = self.see(span.payload[0])
        elif span.part == "audio":
            vectors[[token == self.audio for token in span.ids]] = self.hear(span.payload)
        return vectors

    def see(self, image: np.ndarray) -> Any:
        from PIL import Image

        tiles = self.duplex.processor.process_image([Image.fromarray(image)], max_slice_nums=TILES).to(self.duplex.device)
        return self.model.get_vision_embedding(tiles)[0].flatten(0, 1)

    def hear(self, sound: np.ndarray) -> Any:
        first = self.model.audio_past_key_values is None
        piece = self.duplex.processor.process_audio_streaming(np.concatenate([self.lead, sound]) if first else sound, reset=False, return_batch_feature=True)
        ((vectors,),) = self.model.get_audio_embedding_streaming(
            piece.to(self.duplex.device), use_extra_context=True, prefix_extra_frames=0 if first else 2, suffix_extra_frames=2)
        return vectors

    def feed(self, ids: Sequence[int]) -> Any:
        return self.decoder.feed(self.decoder.embed_tokens(list(ids)), return_logits=True)[0]

    def sample(self, logits: Any) -> int:
        return self.decoder.decode(logits=logits, mode="sampling", text_repetition_penalty=1.0, **SAMPLING).item()

    def finish(self, reply: Sequence[int]) -> int:
        """Leaves exactly this reply in the history, whatever was written before, and returns how long the history is now."""
        self.decoder.cache.crop(self.reply_at)
        self.feed([*reply, self.unit_end])
        self.decoder.register_unit_end(input_type="omni", generated_tokens=list(reply))
        return self.decoder.get_cache_length()


def body(tokenizer: Any, ids: list[int]) -> tuple[str, bool]:
    """The answer without the tokens that end it, and whether it ran into the length limit instead."""
    ends = tokenizer.convert_tokens_to_ids(list(ENDS))
    cut = ids[-1] not in ends
    ids = ids if cut else ids[:-1]
    if ids[-1:] == tokenizer.convert_tokens_to_ids([MARKER_END]):
        ids = ids[:-1]
    return tokenizer.decode(ids, skip_special_tokens=False, clean_up_tokenization_spaces=False), cut
