"""Offline Qwen3.5 acoustic projection experiment. No loader, transcript or executor.

Supply verified, already loaded Qwen3_5ForConditionalGeneration and processor,
VoxtralRealtimeFeatureExtractor and encoder (Transformers 5.17). Bridge freezes
both models in place. Use one serial session per recording, with fixed weights.
Only Step contains observations. A past action is intent, never its result.
"""

import json
from dataclasses import dataclass

import numpy as np
from PIL import Image

from sd_server.native.layout import WAIT, Block, Step, check_target
from sd_server.native.minicpm_encoder import END, PROTOCOL_MARKERS, SYSTEM
from voxtral_stream import VoxtralStream, _positions as acoustic_rows

from .data import read_steps
from .update import train_recordings

_HEADER = (f'<|im_start|>system\n{SYSTEM} Use the latest screen. Past actions express intent, '
           f'not proof of execution.{END}\n<|im_start|>user\n')
_READOUT = f'{END}\n<|im_start|>assistant\n<think>\n\n</think>\n\n'


def _check_step(step):
    if not isinstance(step, Step) or not isinstance(step.audio, np.ndarray) or step.audio.ndim != 1:
        raise ValueError('expected a Step with mono PCM')
    if not step.audio.size and step.frame is None and not step.results:
        raise ValueError('empty step')
    if not isinstance(step.results, tuple) or any(not isinstance(r, str) or not r.strip() for r in step.results):
        raise ValueError('invalid operation results')
    image = step.frame
    if image is not None and (not isinstance(image, Image.Image) or image.mode != 'RGB' or image.size != (1280, 720)):
        raise ValueError('expected a 1280x720 RGB screen')


class _Text:
    def __init__(self, tokenizer, config, eos, max_output):
        self.tokenizer = tokenizer
        self.vocab = config.text_config.vocab_size
        self.limit = max_output
        self.end = self.encode(END)
        if self.end != (tokenizer.eos_token_id,):
            raise ValueError('expected the Qwen tokenizer to end turns with im_end')
        # Qwen3.5-4B declares endoftext in its text config but im_end in its tokenizer.
        stops = set()
        for source in (tokenizer.eos_token_id, getattr(config, 'eos_token_id', None),
                       getattr(config.text_config, 'eos_token_id', None), eos):
            if source is None:
                continue
            for i in source if isinstance(source, (list, tuple)) else (source,):
                if type(i) is not int or not 0 <= i < self.vocab:
                    raise ValueError('invalid Qwen stop token ID')
                marker = tokenizer.convert_ids_to_tokens(i)
                if marker not in (END, '<|endoftext|>') or self.encode(marker) != (i,):
                    raise ValueError('invalid Qwen stop token')
                stops.add(i)
        self.stops = frozenset(stops)
        self.control_ids = self.stops.union(
            tokenizer.all_special_ids,
            (i for i, token in tokenizer.added_tokens_decoder.items()
             if token.special or token.content in PROTOCOL_MARKERS or token.content.startswith('<|')),
        )
        start = self.encode('<|im_start|>')
        if len(start) != 1 or start[0] not in self.control_ids:
            raise ValueError('unexpected Qwen role marker')
        for token, index in [('<|vision_start|>', config.vision_start_token_id), ('<|image_pad|>', config.image_token_id),
                             ('<|vision_end|>', config.vision_end_token_id), ('<|video_pad|>', config.video_token_id)]:
            if self.encode(token) != (index,) or index not in self.control_ids:
                raise ValueError('unexpected Qwen vision token')
        self.header = self.encode(_HEADER)
        self.readout = self.encode(_READOUT)

    def decode(self, ids):
        return self.tokenizer.decode(list(ids), skip_special_tokens=False, clean_up_tokenization_spaces=False)

    def encode(self, text):
        ids = tuple(self.tokenizer.encode(text, add_special_tokens=False))
        if not ids or any(not 0 <= i < self.vocab for i in ids) or self.decode(ids) != text:
            raise ValueError('tokenization mismatch')
        return ids

    def target(self, line):
        ids = self.encode(line)
        if not self.control_ids.isdisjoint(ids):
            raise ValueError('model control token in text')
        return ids

    def ordinary(self, token):
        return token not in self.control_ids and self.tokenizer.convert_ids_to_tokens(token) is not None

    def past(self, line):
        return Block('target', self.target(f'\nPast action: {line}\n'))

    def answer(self, line, generated_ids=None):
        if generated_ids is not None:
            if (not generated_ids or len(generated_ids) > self.limit or generated_ids[-1] not in self.stops
                    or self.decode(generated_ids[:-1]) != line):
                raise ValueError('invalid generated answer or terminator')
            # Check every original body ID, normalizing only the already validated stop to the training terminator.
            generated_ids = generated_ids[:-1] + self.end
        body = check_target(line, self, generated_ids=generated_ids)
        if len(body) + 1 > self.limit:
            raise ValueError('answer exceeds output budget')
        return body + self.end


class Bridge:
    def __init__(self, model, processor, feature_extractor, encoder, *, context=8192, max_output=48):
        import torch

        cfg = model.config
        text = cfg.text_config
        if (cfg.model_type != 'qwen3_5' or type(context) is not int or type(max_output) is not int
                or not 1 < max_output < context <= text.max_position_embeddings):
            raise ValueError('expected Qwen3.5 and valid context and output budgets')
        self.lookup = model.get_input_embeddings()
        shape = (text.vocab_size, text.hidden_size)
        if self.lookup.weight.shape != shape or model.lm_head.weight.shape != shape:
            raise ValueError('unexpected Qwen vocabulary or hidden width')
        self.text = _Text(processor.tokenizer, cfg, model.generation_config.eos_token_id, max_output)
        self.budget = context - max_output - len(self.text.readout)
        if len(self.text.header) >= self.budget:
            raise ValueError('no observation fits in context')
        self.model = model.eval().requires_grad_(False)
        self.image_processor = processor.image_processor
        self.frontend = feature_extractor
        self.encoder = encoder.eval().requires_grad_(False)
        self.projection = torch.nn.Linear(encoder.config.hidden_size, text.hidden_size, bias=False,
                                          device=self.lookup.weight.device, dtype=torch.float32)

    def session(self):
        return Session(self)

    def interleave(self):
        from .qwen35_interleave import Interleave

        return Interleave(self)

    def _image(self, image, remaining):
        import torch

        cfg = self.model.config
        v = cfg.vision_config
        batch = self.image_processor(images=[image], return_tensors='pt')
        grid, pixels = batch['image_grid_thw'], batch['pixel_values']
        (t, h, w), = grid.tolist()
        m = v.spatial_merge_size
        if (t != 1 or min(h, w) <= 0 or h % m or w % m
                or pixels.shape != (h*w, v.in_channels * v.temporal_patch_size * v.patch_size**2)):
            raise ValueError('unexpected screen patch layout')
        n = h*w // (m*m)
        if n + 2 > remaining:
            raise ValueError('screen exceeds context')
        with torch.no_grad():
            device = self.model.model.visual.device
            rows, = self.model.get_image_features(pixel_values=pixels.to(device), image_grid_thw=grid.to(device),
                                                  return_dict=True).pooler_output
            if rows.shape != (n, cfg.text_config.hidden_size) or not torch.isfinite(rows).all():
                raise ValueError('invalid visual features')
        ids = (cfg.vision_start_token_id,) + (cfg.image_token_id,) * n + (cfg.vision_end_token_id,)
        return Block('image', ids, ((t, h, w), rows.to(self.lookup.weight)))

    def _positions(self, ids, grids):
        import torch

        layout = torch.tensor([ids], device=self.lookup.weight.device)
        image = (layout == self.model.config.image_token_id).int()
        axes, _ = self.model.model.get_rope_index(layout, image, image_grid_thw=layout.new_tensor(grids).reshape(-1, 3))
        order = torch.arange(len(ids), device=layout.device).view(1, 1, -1)
        return torch.cat((order, axes))

    def _embed(self, ids):
        import torch

        return self.lookup(torch.tensor(ids, device=self.lookup.weight.device))

    def _extend(self, event, parts, ids, grids):
        import torch

        ids.extend(event.ids)
        if event.kind == 'audio':
            rows = torch.from_numpy(event.payload.states).to(self.projection.weight)
            parts.append(self.projection(rows).to(self.lookup.weight))
        elif event.kind == 'image':
            grid, rows = event.payload
            grids.append(grid)
            bounds = self._embed((event.ids[0], event.ids[-1]))
            parts.extend((bounds[:1], rows, bounds[1:]))
        else:
            parts.append(self._embed(event.ids))

    def _prefix(self, events):
        import torch

        parts, ids, grids = [], [], []
        for event in (*events, Block('readout', self.text.readout)):
            if event is None:
                # Recompute each retained internal input from only its predecessors, without detaching it.
                out = self.model.model(inputs_embeds=torch.cat(parts)[None], position_ids=self._positions(ids, grids),
                                       use_cache=False, return_dict=True)
                parts.append(out.last_hidden_state[0, -1:].clone())
                ids.append(0)
            else:
                self._extend(event, parts, ids, grids)
        return torch.cat(parts)[None], self._positions(ids, grids)

    def _scores(self, prefix, body, keep):
        import torch

        x, pos = prefix
        if body:
            x = torch.cat((x, self._embed(body)[None]), dim=1)
            offset = torch.arange(1, len(body) + 1, device=pos.device)
            pos = torch.cat((pos, pos[:, :, -1:] + offset), dim=2)
        out = self.model(inputs_embeds=x, position_ids=pos, use_cache=False, logits_to_keep=keep, return_dict=True)
        return out.logits[0].float()


@dataclass(frozen=True, eq=False)
class Candidate:
    line: str


class Session:
    """Append observations or retained internal work. Both invalidate any unconfirmed proposal."""

    def __init__(self, bridge):
        self.bridge = bridge
        self._stream = VoxtralStream(bridge.frontend, bridge.encoder)
        self._events: list[Block | None] = [Block('header', bridge.text.header)]
        self._used = len(bridge.text.header)
        self._pending = None
        self._screen = self._failed = self._finished = False
        self.covered_samples = self.held_samples = 0

    def _open(self):
        if self._failed or self._finished:
            raise ValueError('session failed or already finished')

    def _reserve(self, extra=0):
        if self._used + extra > self.bridge.budget:
            self._pending = None
            self._failed = True
            raise ValueError('prefix exceeds context')

    def _append(self, event):
        self._used += 1 if event is None else len(event.ids)
        self._events.append(event)

    def observe(self, step: Step):
        self._open()
        self._pending = None
        self._failed = True
        _check_step(step)
        if step.results:
            data = json.dumps(step.results, ensure_ascii=False).replace('<', '\\u003c')
            self._append(Block('results', self.bridge.text.target(f'\nResults: {data}\n')))
        received = self.covered_samples + self.held_samples
        new_rows = acoustic_rows(received + step.audio.size) - acoustic_rows(received)
        self._reserve(new_rows)
        if step.frame is not None:
            self._append(self.bridge._image(step.frame, self.bridge.budget - self._used - new_rows))
            self._screen = True
        batch = self._stream.push(step.audio)
        self.covered_samples, self.held_samples = batch.covered_samples, batch.held_samples
        if len(batch.states):
            self._append(Block('audio', (0,) * len(batch.states), batch))
        self._failed = False

    def internal(self):
        """Retain one internal position, lazily evaluated on full-prefix replay."""
        self._open()
        if len(self._events) == 1:
            raise ValueError('no observation to process')
        self._pending = None
        self._reserve(1)
        self._append(None)

    def _prefix(self):
        self._open()
        self._reserve()
        if not self._screen or not self.covered_samples:
            raise ValueError('need a screen and at least one complete acoustic row')
        return self.bridge._prefix(self._events)

    def loss(self, line):
        """Summed next-token cross-entropy and token count, with no history write."""
        import torch

        target = self.bridge.text.answer(line)
        # The last readout position predicts the first token. The last body position predicts im_end.
        scores = self.bridge._scores(self._prefix(), target[:-1], len(target))
        labels = torch.tensor(target, device=scores.device)
        return torch.nn.functional.cross_entropy(scores, labels, reduction='sum'), len(target)

    def propose(self) -> Candidate:
        import torch

        self._pending = None
        text = self.bridge.text
        body = []
        with torch.no_grad():
            prefix = self._prefix()
            for _ in range(text.limit):
                scores = self.bridge._scores(prefix, body, 1)
                if not torch.isfinite(scores).all():
                    raise FloatingPointError('non-finite Qwen scores')
                token = scores.argmax().item()
                if token in text.stops:
                    line = text.decode(body)
                    text.answer(line, (*body, token))
                    candidate = Candidate(line)
                    if line != WAIT:
                        self._pending = candidate
                    return candidate
                if not text.ordinary(token):
                    raise ValueError('invalid generated token')
                body.append(token)
        raise ValueError('missing answer terminator')

    def _remember(self, line, prepared=None):
        if line != WAIT:
            self._append(self.bridge.text.past(line) if prepared is None else prepared)
            self._finished = line == 'finish'

    def commit(self, candidate: Candidate):
        """Confirm an actual write of the current non-wait proposal, not execution or success."""
        if self._pending is None or self._pending is not candidate:
            raise ValueError('no matching pending action')
        self._pending = None
        self._remember(candidate.line)


def train_batch(bridge, paths, optimizer):
    """One update on complete audited train recordings, teacher-forcing demonstrated intent only."""
    def losses(path):
        session = bridge.session()
        for step, line in read_steps(path):
            session.observe(step)
            yield session.loss(line)
            session._remember(line)

    return train_recordings(list(bridge.projection.parameters()), paths, optimizer, losses, 'Qwen3.5')
