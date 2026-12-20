"""Incremental inference on a fixed Bridge. One consumer; observe and interrupt may race a forward."""

from contextlib import contextmanager
from copy import copy, deepcopy
from dataclasses import dataclass
from threading import RLock

import numpy as np

from sd_server.native.layout import WAIT, Block, Step

from .qwen35 import _check_step, acoustic_rows


@dataclass(frozen=True, eq=False)
class Readout:
    status: str
    arrived_samples: int
    streamed_samples: int
    covered_samples: int
    passes: int
    rechecked_tokens: int
    corrections: int
    consumed_observations: int


class _Cursor:
    def __init__(self, bridge):
        self.bridge = bridge
        self.cache = self.last = None
        self.length = self.axis = 0

    def fork(self):
        import torch
        from transformers.cache_utils import DynamicCache, DynamicLayer, LinearAttentionLayer

        if type(self.cache) is not DynamicCache or self.cache.offloading or any(
            type(layer) not in (DynamicLayer, LinearAttentionLayer) or getattr(layer, 'record_past', False)
            for layer in self.cache.layers
        ):
            raise TypeError('expected the unmodified Qwen3.5 dynamic cache')
        with torch.inference_mode():
            branch = copy(self)
            branch.cache = copy(self.cache)
            # In Transformers 5.17 DynamicLayer replaces K/V on append. Linear layers mutate both states in place.
            branch.cache.layers = [copy(layer) if type(layer) is DynamicLayer else deepcopy(layer)
                                   for layer in self.cache.layers]
            return branch

    def push(self, events, keep=0):
        import torch

        with torch.inference_mode():
            b = self.bridge
            parts, ids, grids = [], [], []
            for event in events:
                if event is None:
                    if len(events) != 1 or self.last is None:
                        raise RuntimeError('feedback requires its preceding forward')
                    parts.append(self.last)
                    ids.append(0)
                else:
                    b._extend(event, parts, ids, grids)
            x = torch.cat(parts)[None]
            if grids:
                pos = b._positions(ids, grids)
            else:
                pos = torch.arange(len(ids), device=x.device).view(1, 1, -1).repeat(4, 1, 1)
            pos[0] += self.length
            pos[1:] += self.axis
            self.length += len(ids)
            self.axis = pos[1:].amax() + 1
            args = dict(inputs_embeds=x, position_ids=pos, past_key_values=self.cache, use_cache=True, return_dict=True)
            out = b.model(**args, logits_to_keep=keep) if keep else b.model.model(**args)
            self.cache = out.past_key_values
            if self.cache is None or self.cache.get_seq_length() != self.length:
                raise RuntimeError('missing or misaligned Qwen3.5 history')
            if keep:
                scores = out.logits[0].float()
                if scores.shape != (keep, b.text.vocab) or not torch.isfinite(scores).all():
                    raise FloatingPointError('invalid Qwen scores')
                return scores.argmax(dim=-1).tolist()
            self.last = out.last_hidden_state[0, -1:].clone()
            if not torch.isfinite(self.last).all():
                raise FloatingPointError('non-finite Qwen hidden state')


class _Draft:
    def __init__(self):
        self.ids = ()
        self.branch = None
        self.passes = self.rechecked = self.corrections = 0

    def step(self, trunk):
        text = trunk.bridge.text
        if self.branch is None:
            self.branch = trunk.fork()
            inputs = text.readout + self.ids
            start = 0
            self.rechecked += len(self.ids)
        else:
            inputs = self.ids[-1:]
            start = len(self.ids)
        self.passes += 1
        picks = self.branch.push([Block('readout', inputs)], keep=len(self.ids) - start + 1)
        for i, token in enumerate(picks, start):
            if i == len(self.ids):
                break
            if token != self.ids[i]:
                # This cache has already ingested the wrong suffix, even if only one token differs.
                self.branch = None
                self.ids = self.ids[:i]
                self.corrections += 1
                break
        if token in text.stops:
            try:
                line = text.decode(self.ids)
                text.answer(line, self.ids + (token,))
            except ValueError:
                return 'invalid', None
            return ('wait', None) if line == WAIT else ('candidate', line)
        if not text.ordinary(token) or len(self.ids) + 1 >= text.limit:
            return 'invalid', None
        self.ids += (token,)
        return None, None


class Interleave:
    def __init__(self, bridge):
        self._history = bridge.session()
        self._trunk = _Cursor(bridge)
        processor = bridge.image_processor
        patches = processor.get_number_of_image_patches(height=720, width=1280)
        self._screen_positions = patches // processor.merge_size**2 + 2
        self._sent_events = self._arrived = self._queued = self._consumed = 0
        self._inbox = []
        self._offer = None
        self._interrupted = self._failed = self._busy = False
        self._gate = RLock()

    def _open(self):
        if self._failed or self._history._finished:
            raise RuntimeError('session failed, writing or already finished')

    def observe(self, step: Step):
        self._accept(step, owned=False)

    def _accept(self, step: Step, *, owned: bool):
        with self._gate:
            self._open()
            self._offer = None
            self._failed = True
            _check_step(step)
            arrived = self._arrived + step.audio.size
            # Charge a lower bound before copying. Only the consumer tokenizes reports and knows exact history size.
            extra = acoustic_rows(arrived) - acoustic_rows(self._arrived) + int(bool(step.results))
            if step.frame is not None:
                extra += self._screen_positions
            if self._history._used + self._queued + extra > self._history.bridge.budget:
                raise ValueError('prefix exceeds context')
            if step.audio.dtype != np.float32 or not np.isfinite(step.audio).all():
                raise ValueError('expected finite mono float32 PCM')
            self._queued += extra
            if not owned:
                frame = step.frame.copy() if step.frame is not None else None
                step = Step(step.audio.copy(), frame, step.results)
            self._inbox.append(step)
            self._arrived = arrived
            self._failed = False

    def interrupt(self, *, if_open=False):
        with self._gate:
            if if_open and (self._failed or self._history._finished):
                return
            self._open()
            self._offer = None
            self._interrupted = True

    @contextmanager
    def _turn(self):
        with self._gate:
            self._open()
            if self._busy:
                raise RuntimeError('only one consumer per session')
            self._busy = True
            self._interrupted = False
            self._offer = None
        try:
            yield
        except BaseException:
            with self._gate:
                self._offer = None
                self._failed = True
            raise
        finally:
            with self._gate:
                self._busy = False

    def _flush(self):
        events = self._history._events
        if self._sent_events < len(events) and len(events) > 1:
            self._trunk.push(events[self._sent_events:])
            self._sent_events = len(events)
            return True
        return False

    def _consume(self):
        with self._gate:
            self._open()
            incoming, self._inbox = self._inbox, []
            self._queued = 0
        self._history._reserve()
        for step in incoming:
            self._history.observe(step)
        self._consumed += len(incoming)
        return self._flush()

    def internal(self) -> bool:
        """Retain one feedback position, unless there was nothing to process or a newer input won the boundary."""
        with self._turn():
            self._consume()
            with self._gate:
                self._open()
                if self._interrupted or self._queued or not self._sent_events:
                    return False
            self._history.internal()
            return self._flush()

    def read(self) -> Readout:
        h = self._history
        draft = _Draft()

        def result(status):
            return Readout(status, self._arrived, h.covered_samples + h.held_samples, h.covered_samples,
                           draft.passes, draft.rechecked, draft.corrections, self._consumed)

        with self._turn():
            for _ in range(2 * h.bridge.text.limit):
                if self._consume():
                    draft.branch = None
                with self._gate:
                    self._open()
                    if self._interrupted:
                        return result('interrupted')
                    if self._queued:
                        continue
                    if not h._screen or not h.covered_samples:
                        return result('missing_media')
                status, line = draft.step(self._trunk)
                target = h.bridge.text.past(line) if line is not None else None
                with self._gate:
                    self._open()
                    if self._interrupted:
                        return result('interrupted')
                    if self._queued or status is None:
                        continue
                    ticket = result(status)
                    if target is not None:
                        self._offer = ticket, line, target
                    return ticket
            with self._gate:
                self._open()
                return result('interrupted' if self._interrupted else 'stale')

    def write(self, ticket: Readout, try_write) -> bool:
        """Consume one offer. try_write(line) must be nonblocking, non-reentrant and report an actual write."""
        with self._gate:
            self._open()
            if self._offer is None or self._offer[0] is not ticket:
                return False
            _, line, target = self._offer
            self._offer = None
            # Re-entry and uncertain writes fail closed. No observation can split the write from its history entry.
            self._failed = True
            sent = try_write(line)
            if type(sent) is not bool:
                raise TypeError('unknown write outcome')
            if sent:
                self._history._remember(line, target)
            self._failed = False
            return sent
