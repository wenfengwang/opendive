"""The reference for running the model live: one session at a time, one unit after the other.

It runs on the base model's own encoders and decoder and shows what the model sees and writes. It is not built for speed.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .base import MODEL_ID, load_base, use_resampler
from .encoder import LEAD, enlarge
from .format import AUDIO_SLOT, PROMPT, VIEW_SLOT, Action, Codec, History, Reply, Result, Settings, Span, Unit, Writer
from .session_file import SAMPLE_RATE


def first_choice(scores: Any) -> int:
    return int(scores.argmax())


@dataclass(frozen=True)
class Step:
    """What the model wrote in one unit. wrote also has what the Writer took out again, and problem says why. ids are the tokens of wrote.

    If tokens were drawn at random, odds has the logarithm of the chance of each token in wrote.
    """

    reply: Reply
    wrote: str
    problem: str | None
    odds: tuple[float, ...] = ()
    ids: tuple[int, ...] = ()


class Engine:
    """A unit goes in, and what the model writes comes out. pick chooses the next token from the scores of all tokens."""

    def __init__(self, stream: "Stream", codec: Codec, pick: Callable[[Any], int] = first_choice):
        self.stream, self.codec, self.pick = stream, codec, pick

    def start(self, prompt: str = PROMPT) -> None:
        self.history = History(self.codec, self.codec.prefix(prompt))
        self.stream.start(self.history.ids)

    def step(self, sound: np.ndarray, screen: Image.Image | None = None, result: Result | None = None,
             send: Callable[[Action], bool] = lambda action: True, only_listen: bool = False, given: Sequence[int] = ()) -> Step:
        """send gets an action as soon as it is complete and says whether it left for the desktop. With only_listen the model can't do anything.

        The model writes the tokens `given` first, whatever it would choose, and then goes on by itself. With the ids of an earlier Step, it has the same history as then.
        """
        unit = Unit(sound, () if screen is None else self.stream.views(screen), result)
        if not self.history.fits(unit):
            self.shorten()
        scores = self.stream.read(self.history.observe(unit))
        start, writer, picked = self.stream.length, Writer(self.history, send, only_listen), []
        while True:
            picked.append(given[len(picked)] if len(picked) < len(given) else self.pick(scores))
            kept = len(writer.ids)
            writer.add(picked[-1])
            if writer.done:
                break
            scores = self.stream.feed(writer.ids[kept:] or picked[-1:])
        written = self.history.generated(writer.ids)
        self.stream.rewind(start)
        self.stream.feed([token for span in written for token in span.ids])
        return Step(self.codec.read_reply(written[:-1]), self.codec.text(picked), writer.problem, ids=tuple(picked))

    def shorten(self) -> None:
        kept = {id(span) for span in self.history.without_old_screens()}
        self.stream.again([id(span) in kept for span in self.history.spans for _ in span.ids])
        self.history.shorten()


class Stream:
    """The base model's live encoders and decoder, without its voice and without its rules for generating.

    The base model's own live step is not used, because it leaves out the line breaks between rows of tiles.
    """

    def __init__(self, model: Any, settings: Settings):
        # as_duplex always calls this, and it would read two pickle files.
        model.init_tts = lambda *_, **__: None
        model.requires_grad_(False)
        model.llm.lm_head.float().register_forward_pre_hook(lambda _, inputs: (inputs[0].float(),))
        unit_ms = round(settings.unit_seconds * 1000)
        self.duplex = model.as_duplex(generate_audio=False, chunk_ms=unit_ms, first_chunk_ms=unit_ms + LEAD * 1000 // SAMPLE_RATE)
        self.model, self.processor, self.decoder = model, self.duplex.processor, self.duplex.decoder
        self.tiles = max(1, settings.max_views - 1)
        self.view_slot, self.audio_slot = self.duplex.tokenizer.convert_tokens_to_ids([VIEW_SLOT, AUDIO_SLOT])
        self.vectors: list[Any] = []

    def start(self, prefix: Sequence[int]) -> None:
        self.model.reset_session(reset_token2wav_cache=False)
        self.model.init_streaming_processor()
        self.decoder.reset()
        self.vectors.clear()
        self.feed(prefix)

    def views(self, screen: Image.Image) -> tuple[tuple[Image.Image, ...], ...]:
        """The views of a Unit. Each one is the whole screen, because the base model's processor cuts it itself."""
        rules = self.processor.image_processor
        screen = enlarge(screen, rules, self.tiles)
        columns, rows = rules.get_sliced_grid(screen.size, self.tiles) or (0, 0)
        return ((screen,), *[(screen,) * columns] * rows)

    def read(self, spans: Sequence[Span]) -> Any:
        """Takes in what one unit brings, and returns the scores for the first token of the answer."""
        *before, last = map(self.embed, spans)
        for vectors in before:
            self._take(vectors)
        return self._take(last, return_logits=True)[0]

    def embed(self, span: Span) -> Any:
        """One vector for each token of a span. In the slots they come from the picture or the sound."""
        vectors = self.decoder.embed_tokens(list(span.ids))
        if span.part == "screen":
            vectors[[token == self.view_slot for token in span.ids]] = self._see(span.payload[0])
        elif span.part == "audio":
            vectors[[token == self.audio_slot for token in span.ids]] = self._hear(span.payload)
        return vectors

    def _see(self, screen: Image.Image) -> Any:
        pixels = self.processor.process_image([screen], max_slice_nums=self.tiles).to(self.duplex.device)
        return self.model.get_vision_embedding(pixels)[0].flatten(0, 1)

    def _hear(self, sound: np.ndarray) -> Any:
        first = self.model.audio_past_key_values is None
        if first:
            sound = np.concatenate([np.zeros(LEAD, np.float32), sound])
        mel = self.processor.process_audio_streaming(sound, return_batch_feature=True).to(self.duplex.device)
        ((vectors,),) = self.model.get_audio_embedding_streaming(
            mel, use_extra_context=True, prefix_extra_frames=0 if first else 2, suffix_extra_frames=2)
        return vectors

    def feed(self, ids: Sequence[int]) -> Any:
        return self._take(self.decoder.embed_tokens(list(ids)), return_logits=True)[0]

    def _take(self, vectors: Any, **options: Any) -> Any:
        self.vectors.append(vectors)
        return self.decoder.feed(vectors, **options)

    @property
    def length(self) -> int:
        return self.decoder.get_cache_length()

    def rewind(self, length: int) -> None:
        import torch

        self.decoder.cache.crop(length)
        self.vectors[:] = [torch.cat(self.vectors)[:length]]

    def again(self, keep: Sequence[bool]) -> None:
        """Reads the history once more, without the positions that are not kept."""
        import torch

        vectors = torch.cat(self.vectors)[torch.tensor(keep)]
        self.decoder.reset()
        self.vectors.clear()
        for block in vectors.split(4096):
            self._take(block)


def load(weights: str | Path = MODEL_ID, checkpoint: Path | None = None) -> Engine:
    """checkpoint is what training exports: format.json and adapter/, with a LoRA and perhaps a resampler. Without it the base model runs untrained."""
    model, processor = load_base(weights)
    settings = Settings()
    if checkpoint:
        from peft import PeftModel

        settings = Settings.load(checkpoint)
        model.llm = PeftModel.from_pretrained(model.llm, str(checkpoint / "adapter")).merge_and_unload()
        use_resampler(model, checkpoint / "adapter")
    return Engine(Stream(model, settings), Codec(processor.tokenizer, settings))
