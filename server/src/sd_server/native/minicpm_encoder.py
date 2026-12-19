"""Frozen MiniCPM-o towers and the shared text/embedding layout for one recording."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from .layout import RATE, Block, Ids

SYSTEM = (
    "Listen to the microphone and operate the user's screen. Each step contains command results, "
    "an optional updated screen, and the audio received since the last step. Reply with exactly one line: "
    "<wait> to do nothing, say TEXT to speak, or one direct command: click X,Y, double X,Y, rclick X,Y, "
    "move X,Y, drag X,Y, release, scroll DY[,DX], type TEXT, press KEY, hotkey KEY+KEY, finish. "
    "Use a 0..1000 grid, origin at top left. Listen for interruptions and corrections."
)
END = "<|im_end|>"
PROTOCOL_MARKERS = {
    "<think>", "</think>", "<tool_call>", "</tool_call>", "<tool_response>", "</tool_response>",
    "<|fim_prefix|>", "<|fim_middle|>", "<|fim_suffix|>", "<|fim_pad|>", "<|repo_name|>", "<|file_sep|>",
}


@dataclass(frozen=True)
class LayoutConfig:
    step_seconds: float = 0.2
    history_seconds: float = 0.0
    context: int = 8192
    max_output: int = 48
    max_slice_nums: int = 1
    layout: str = 'turns'

    def __post_init__(self):
        if self.layout not in ('turns', 'segments'):
            raise ValueError('unknown native layout')
        if not 0.1 <= self.step_seconds <= 0.25 or round(self.step_seconds * RATE) / RATE != self.step_seconds:
            raise ValueError("invalid step_seconds")
        if self.history_seconds not in (0.0, 1.0):
            raise ValueError("history_seconds must be 0 or 1")
        if not all(type(x) is int for x in (self.context, self.max_output, self.max_slice_nums)):
            raise ValueError("integer context, max_output and max_slice_nums required")
        if not 1 < self.max_output < self.context or not 1 <= self.max_slice_nums <= 9:
            raise ValueError("invalid context, max_output or max_slice_nums")

    def manifest(self) -> dict:
        from .base import MODEL_ID, REVISION

        return dict(version=2, base=MODEL_ID, revision=REVISION, system=SYSTEM, end=END, **asdict(self))

    def save(self, checkpoint: Path | str) -> None:
        (Path(checkpoint) / "layout.json").write_text(json.dumps(self.manifest(), indent=2) + "\n")

    @classmethod
    def load(cls, checkpoint: Path | str, *, step_seconds: float, max_output: int, layout: str = 'turns') -> "LayoutConfig":
        raw = json.loads((Path(checkpoint) / "layout.json").read_text())
        if not isinstance(raw, dict) or not cls.__dataclass_fields__.keys() <= raw.keys():
            raise ValueError("incomplete layout.json")
        config = cls(**{k: raw[k] for k in cls.__dataclass_fields__})
        if config.manifest() != raw or (config.layout, config.step_seconds, config.max_output) != (layout, step_seconds, max_output):
            raise ValueError("checkpoint layout does not match runtime")
        return config


class AudioWindow:
    """A pool cell is hop * convolution stride * pool samples. Align past and current separately."""

    def __init__(self, cell: int, history: int, capacity: int):
        self.cell = cell
        self.history = history
        self.limit = (capacity - (history + cell - 1) // cell) * cell
        if self.limit <= 0:
            raise ValueError("audio encoder cannot fit the selected history")
        self.past = np.empty(0, dtype=np.float32)

    def push(self, samples: np.ndarray):
        samples = np.asarray(samples, dtype=np.float32)
        if samples.ndim != 1:
            raise ValueError("expected mono audio")
        for start in range(0, len(samples), self.limit):
            new = samples[start:start + self.limit]
            joined = np.concatenate((self.past, new))
            left = -len(self.past) % self.cell
            right = -len(new) % self.cell
            if self.history:
                self.past = joined[-self.history:].copy()
            yield np.pad(joined, (left, right)), (len(new) + right) // self.cell


class MiniCPMEncoder:
    def __init__(self, model, processor, config: LayoutConfig):
        self.model = model
        self.processor = processor
        self.tokenizer = processor.tokenizer
        self.config = config
        self.end = self._ids(END)
        if len(self.end) != 1 or self.end[0] != model.llm.config.eos_token_id:
            raise ValueError("unexpected MiniCPM end token")
        # MiniCPM marks extra vision/turn controls as special outside the named special-token map.
        self.control_ids = frozenset(self.end).union(
            self.tokenizer.all_special_ids,
            self.tokenizer.additional_special_tokens_ids,
            (i for i, token in self.tokenizer.added_tokens_decoder.items()
             if token.special or token.content in PROTOCOL_MARKERS),
        )
        if config.context > model.llm.config.max_position_embeddings:
            raise ValueError("layout exceeds decoder context")
        self.header = self._ids(f"<|im_start|>system\n{SYSTEM}{END}")
        self._user = self._ids("\n<|im_start|>user\n")
        self._audio_start = self._ids(self.tokenizer.audio_start)
        audio_end = self._ids(self.tokenizer.audio_end)
        reply = self._ids(f"{END}\n<|im_start|>assistant\n")
        self.readout = reply if config.layout == 'segments' else ()
        self._reply = audio_end if self.readout else audio_end + reply
        apm = model.apm
        hop = processor.audio_processor.hop_length
        pool = model.config.audio_pool_step
        cell = hop * apm.conv1.stride[0] * apm.conv2.stride[0] * pool
        self._window = AudioWindow(cell, round(config.history_seconds * RATE), apm.embed_positions.weight.shape[0] // pool)

    def _ids(self, text: str) -> Ids:
        return tuple(self.tokenizer.encode(text, add_special_tokens=False))

    def target(self, line: str) -> Ids:
        ids = self._ids(line)
        if not self.control_ids.isdisjoint(ids):
            raise ValueError("model control token in target body")
        return ids

    def results(self, texts: tuple[str, ...]) -> Ids:
        if not texts:
            return self._user
        data = json.dumps(texts, ensure_ascii=False).replace("<", "\\u003c")
        return self._user + self._ids(f"Results: {data}\n")

    def image(self, frame):
        size = self.config.max_slice_nums
        inputs = self.processor.process_image(frame, max_slice_nums=size).to(self.model.apm.conv1.weight.device)
        slices = self.model.get_vision_embedding(inputs)[0]
        proc = self.processor.image_processor
        template = proc.get_slice_image_placeholder(frame.size, max_slice_nums=size, use_image_id=False)
        pieces = template.split(proc.unk_token * proc.image_feature_size)
        ids = self._ids(pieces[0])
        spans = []
        for vectors, suffix in zip(slices, pieces[1:], strict=True):
            spans.append((len(ids), vectors.detach()))
            ids += (0,) * len(vectors) + self._ids(suffix)
        return ids, tuple(spans)

    def _project(self, wave: np.ndarray):
        import torch

        extractor = self.processor.audio_processor
        features = extractor(wave, sampling_rate=RATE, padding=False, truncation=False, return_tensors="pt")["input_features"]
        if features.shape[-1] * extractor.hop_length != len(wave):
            raise ValueError("unexpected mel frame count")
        features = features.to(self.model.apm.conv1.weight)
        data = {"audio_features": features,
                "audio_feature_lens": [torch.tensor([features.shape[-1]], device=features.device)]}
        return self.model.get_audio_embedding(data, dummy=False)[0][0]

    def audio(self, samples):
        ids = self._audio_start
        spans = []
        for wave, current in self._window.push(samples):
            vectors = self._project(wave)
            if len(vectors) * self._window.cell != len(wave):
                raise ValueError("unexpected audio projection length")
            spans.append((len(ids), vectors[-current:].detach()))
            ids += (0,) * current
        return ids + self._reply, tuple(spans)

    def embeddings(self, blocks: tuple[Block, ...]):
        import torch

        lookup = self.model.llm.get_input_embeddings()
        ids = [token for b in blocks for token in b.ids]
        out = lookup(torch.tensor(ids, dtype=torch.long, device=lookup.weight.device))
        # PEFT checkpointing can make the frozen lookup output a grad-requiring leaf.
        if torch.is_grad_enabled() and out.requires_grad and any(b.payload for b in blocks):
            out = out.clone()
        offset = 0
        for block in blocks:
            for start, vectors in block.payload or ():
                out[offset + start:offset + start + len(vectors)] = vectors
            offset += len(block.ids)
        return out.unsqueeze(0)
