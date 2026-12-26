"""What a model does first in each click session.

    PYTHONPATH=tools:src python -m clicks.score SESSIONS.jsonl ANSWERS.jsonl --model FOLDER [--checkpoint RUN/final] [--layout live]

ANSWERS.jsonl gets one line for each session, in the same order:

    {"id": "page-5-en", "unit": 4, "action": {"CLICK": [564, 903]}, "said": [], "problems": [], "tokens": [[151705], ...]}

  unit      the unit in which the first action was written, or null if there was none
  action    that action. Everything after it is left out
  said      units before it in which the model spoke or thought, and what it wrote
  problems  units in which it wrote something that doesn't fit the model format
  tokens    what it wrote in each unit, up to the end of that action

The model always takes its first choice. Many sessions go through it at once, which makes this fast but not live. Tokens, pictures and
sound are the ones that sd_server.native.train and sd_server.native.stream use, and Writer decides what may be written.
"""

import argparse
import json
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path
from typing import Any

import numpy as np

from sd_server.native.base import MODEL_ID, load_base, use_resampler
from sd_server.native.encoder import PATCH, cut, encode_pictures, encode_sound, spectrogram
from sd_server.native.format import AUDIO_SLOT, LISTEN, VIEW_SLOT, Action, Codec, History, Settings, Writer, action_to_json
from sd_server.native.session_file import SAMPLE_RATE, Session, read

from .layouts import LAYOUTS, answered, close, tokens, turns

PICTURES = 32


@dataclass
class Row:
    """One session on its way through the model. written holds the tokens of the answers that are settled."""

    number: int
    id: str
    units: list[int]
    arrived: list[tuple[int, ...]]
    screens: list[Path]
    mel: np.ndarray
    written: list[list[int]] = field(default_factory=list)
    unit: int | None = None
    action: Action | None = None
    said: list[tuple[int, str]] = field(default_factory=list)
    problems: list[tuple[int, str]] = field(default_factory=list)

    def answer(self) -> dict[str, Any]:
        return {"id": self.id, "unit": self.unit, "action": self.action and action_to_json(self.action), "said": self.said, "problems": self.problems, "tokens": self.written}


@dataclass(frozen=True)
class Pictures:
    paths: list[Path]
    processor: Any
    views: int

    def __len__(self) -> int:
        return len(self.paths)

    def __getitem__(self, k: int) -> tuple[tuple[np.ndarray, ...], ...]:
        return cut(self.paths[k], self.processor.image_processor, self.views)


@dataclass(frozen=True)
class Rows:
    sessions: list[Session]
    folder: Path
    layout: str
    codec: Codec
    processor: Any
    rows: dict[Path, list[int]]

    def __len__(self) -> int:
        return len(self.sessions)

    def __getitem__(self, k: int) -> Row:
        session, screens, sound, arrived = self.sessions[k], [], [], []
        for spans, *_ in turns(self.layout, session, self.folder, self.codec, lambda path: tuple((path,) * n for n in self.rows[path]), results=False):
            screens += [span.payload[0] for span in spans if span.part == "screen"]
            sound += [np.ravel(span.payload) for span in spans if span.part == "audio"]
            arrived.append(tuple(token for span in spans for token in span.ids))
        return Row(k, session.id, answered(self.layout, session), arrived, screens, spectrogram(np.concatenate(sound).reshape(-1, SAMPLE_RATE), self.processor))


def loaded(items: Any, workers: int) -> Iterator[Any]:
    from torch.utils.data import DataLoader

    yield from DataLoader(items, batch_size=None, num_workers=workers)


class Scorer:
    def __init__(self, weights: str, checkpoint: Path | None, max_views: int):
        self.base, self.processor = load_base(weights)
        self.base.requires_grad_(False)
        self.llm = self.base.llm
        self.llm.lm_head.float()
        self.settings, self.lora = Settings(max_views=max_views), None
        if checkpoint:
            from peft import PeftModel

            self.settings = Settings.load(checkpoint)
            self.lora = PeftModel.from_pretrained(self.llm, str(checkpoint / "adapter")).eval()
            use_resampler(self.base, checkpoint / "adapter")
        self.codec = Codec(self.processor.tokenizer, self.settings)
        self.view_slot, self.audio_slot, self.listen = (tokens(self.codec, name)[0] for name in (VIEW_SLOT, AUDIO_SLOT, LISTEN))
        self.prefix = [token for span in self.codec.prefix() for token in span.ids]
        self.close = [*close(self.codec).ids]
        self.seen: dict[Path, Any] = {}
        self.rows: dict[Path, list[int]] = {}

    def look(self, paths: Sequence[Path], workers: int) -> None:
        """Encodes every picture once."""
        import torch

        views = loaded(Pictures([*paths], self.processor, self.settings.max_views), workers)
        for k in range(0, len(paths), PICTURES):
            part = []
            for path, rows in zip(paths[k:k + PICTURES], views):
                self.rows[path] = [len(row) for row in rows]
                part.append((path, [view for row in rows for view in row]))
            flat = [view for _, cuts in part for view in cuts]
            sizes = np.array([view.shape[:2] for view in flat])
            patches = np.zeros((len(flat), sizes.prod(1).max(), PATCH, PATCH, 3), np.uint8)
            for row, view, size in zip(patches, flat, sizes.prod(1)):
                row[:size] = view.reshape(-1, PATCH, PATCH, 3)
            with torch.inference_mode():
                vectors = encode_pictures(self.base, torch.from_numpy(patches).cuda(), torch.from_numpy(sizes).cuda())
            self.seen |= zip((path for path, _ in part), vectors.split([len(cuts) for _, cuts in part]))

    def _model(self, **inputs: Any) -> tuple[Any, Any]:
        import torch
        from peft.helpers import disable_input_dtype_casting

        with torch.autocast("cuda", torch.bfloat16), disable_input_dtype_casting(self.lora or self.llm):
            out = self.llm.model(**inputs, use_cache=True)
        return out.last_hidden_state, out.past_key_values

    def _choices(self, hidden: Any) -> Any:
        return self.llm.lm_head(hidden.float()).argmax(-1)

    def run(self, rows: Sequence[Row]) -> None:
        """Assumes that the model listens in every unit that is not settled, and settles the first one in which it does not."""
        import torch

        with torch.inference_mode():
            sound = encode_sound(self.base, torch.from_numpy(np.concatenate([row.mel for row in rows])).cuda(), [len(row.mel) for row in rows])
            heard = {row.number: part.flatten(0, 1) for row, part in zip(rows, sound.split([len(row.mel) for row in rows]))}
            left = [*rows]
            while left:
                left = self._pass(left, heard)

    def _pass(self, rows: list[Row], heard: dict[int, Any]) -> list[Row]:
        import torch

        texts, ends = [], []
        for row in rows:
            text, at = [*self.prefix], []
            for k, arrived in enumerate(row.arrived):
                text += arrived
                at.append(len(text) - 1)
                text += [*(row.written[k] if k < len(row.written) else [self.listen]), *self.close]
            texts.append(text[:at[-1] + 1])
            ends.append(at)
        ids = torch.zeros(len(rows), max(map(len, texts)), dtype=torch.long)
        for line, text in zip(ids, texts):
            line[:len(text)] = torch.tensor(text)
        ids = ids.cuda()
        embeds = self.llm.model.embed_tokens(ids)
        embeds[ids == self.view_slot] = torch.cat([self.seen[path].flatten(0, 1) for row in rows for path in row.screens]).to(embeds.dtype)
        embeds[ids == self.audio_slot] = torch.cat([heard[row.number] for row in rows]).to(embeds.dtype)
        hidden, cache = self._model(inputs_embeds=embeds)
        lines = [r for r, row in enumerate(rows) for _ in ends[r][len(row.written):]]
        columns = [end for r, row in enumerate(rows) for end in ends[r][len(row.written):]]
        choices = iter(self._choices(hidden[lines, columns]).tolist())
        starts = []
        for r, row in enumerate(rows):
            first = [next(choices) for _ in ends[r][len(row.written):]]
            k = next((k for k, token in enumerate(first) if token != self.listen), len(first))
            row.written += [[self.listen] for _ in range(k)]
            if k < len(first):
                starts.append((r, ends[r][len(row.written)], first[k]))
        if starts:
            self._write([rows[r] for r, _, _ in starts], cache, *map(list, zip(*starts)))
        return [rows[r] for r, _, _ in starts if rows[r].action is None and len(rows[r].written) < len(rows[r].arrived)]

    def _write(self, rows: list[Row], cache: Any, lines: list[int], ends: list[int], choices: list[int]) -> None:
        """Lets the model finish the unit it has begun to write in. ends are the positions of the last input tokens."""
        import torch

        cache.batch_select_indices(torch.tensor(lines).cuda())
        cache.crop(max(ends) + 1)
        end = torch.tensor(ends).cuda()
        mask = (torch.arange(max(ends) + 1).cuda() <= end[:, None]).long()
        found: list[list[Action]] = [[] for _ in rows]
        writers = [Writer(History(self.codec, ()), lambda action, k=k: not found[k].append(action)) for k in range(len(rows))]
        picked, queues = [[] for _ in rows], [[] for _ in rows]
        for step in count(1):
            for k, writer in enumerate(writers):
                if queues[k] or writer.done or found[k]:
                    continue
                picked[k].append(choices[k])
                kept = len(writer.ids)
                writer.add(choices[k])
                queues[k] = writer.ids[kept:] or [choices[k]]
            if all(writer.done or action for writer, action in zip(writers, found)):
                break
            fed = torch.tensor([queue.pop(0) if queue else self.listen for queue in queues]).cuda()
            mask = torch.cat([mask, mask.new_ones(len(rows), 1)], 1)
            hidden, cache = self._model(input_ids=fed[:, None], attention_mask=mask, position_ids=(end + step)[:, None], past_key_values=cache)
            choices = self._choices(hidden[:, -1]).tolist()
        for k, (row, writer) in enumerate(zip(rows, writers)):
            unit = row.units[len(row.written)]
            if writer.problem:
                row.problems.append((unit, f"{writer.problem}: {self.codec.text(picked[k])}"))
            row.written.append(writer.ids)
            if found[k]:
                row.unit, row.action = unit, found[k][0]
            elif writer.ids != [self.listen]:
                row.said.append((unit, self.codec.text(writer.ids)))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m clicks.score", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sessions", type=Path)
    parser.add_argument("answers", type=Path)
    parser.add_argument("--model", default=MODEL_ID, help="folder of the base model")
    parser.add_argument("--checkpoint", type=Path, help="what training exports: format.json and adapter/")
    parser.add_argument("--max-views", type=int, default=9, help="only without a checkpoint, which has its own")
    parser.add_argument("--layout", choices=LAYOUTS, default="live")
    parser.add_argument("--first", type=int, help="only this many sessions from the start of the list")
    parser.add_argument("--positions", type=int, default=60_000, help="positions that go through the model at once")
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args()

    import torch

    began = time.monotonic()
    folder, sessions = args.sessions.parent, [*read(args.sessions)][:args.first]
    scorer = Scorer(args.model, args.checkpoint, args.max_views)
    print(f"loaded after {time.monotonic() - began:.0f} s", flush=True)
    began = time.monotonic()
    paths = [*dict.fromkeys(folder / unit.screen for session in sessions for unit in session.units if unit.screen)]
    scorer.look(paths, args.workers)
    print(f"{len(paths)} screens after {time.monotonic() - began:.0f} s", flush=True)
    rows = [*loaded(Rows(sessions, folder, args.layout, scorer.codec, scorer.processor, scorer.rows), args.workers)]
    size = lambda row: len(scorer.prefix) + sum(map(len, row.arrived)) + 2 * len(row.arrived)
    waiting, done = sorted(rows, key=size), 0
    while waiting:
        rows_at_once = max(1, args.positions // size(waiting[-1]))
        part, waiting = waiting[-rows_at_once:], waiting[:-rows_at_once]
        scorer.run(part)
        done += len(part)
        print(f"{done} of {len(rows)} after {time.monotonic() - began:.0f} s", flush=True)
    part = Path(f"{args.answers}.part")
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_text("".join(json.dumps(row.answer(), ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    part.replace(args.answers)
    print(f"{len(rows)} sessions, peak memory {torch.cuda.max_memory_allocated() / 2**30:.1f} GiB", flush=True)


if __name__ == "__main__":
    main()
