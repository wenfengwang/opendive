"""Offline Gemma 4 Unified interleaving kernel. No task prompt, dispatch or execution history."""

import json
import threading
from contextlib import contextmanager
from copy import copy, deepcopy
from dataclasses import dataclass, field
from hashlib import sha256

import numpy as np
from PIL import Image

from sd_server.native.layout import RATE, WAIT, Step

from .commands import prefix_contract
from .gemma_av import _FRAME, _MAX_NEW, _MAX_SAMPLES, _TEMPLATE_SHA256, _result
from .gemma_prefix import _READOUT


@dataclass(frozen=True, eq=False)
class Readout:
    status: str


@dataclass(eq=False, repr=False)
class _Cursor:
    cache: object = None
    kinds: object = None
    scores: object = None
    frames: int = 0
    tail: np.ndarray = field(default_factory=lambda: np.empty(0, np.float32))

    def fork(self):
        from transformers.cache_utils import DynamicCache, DynamicLayer, DynamicSlidingWindowLayer

        # These dynamic layers replace K/V tensors by concatenation; only their handles and counters are mutable.
        if type(self.cache) is not DynamicCache or any(
            type(layer) not in (DynamicLayer, DynamicSlidingWindowLayer) or getattr(layer, 'record_past', False)
            for layer in self.cache.layers
        ):
            raise TypeError('expected unmodified dynamic Gemma cache')
        branch = copy(self)
        branch.cache = copy(self.cache)
        branch.cache.layers = [copy(layer) for layer in self.cache.layers]
        return branch


class Interleave:
    """One consumer per episode; observe and interrupt may also run during a forward."""

    def __init__(self, processor, net, *, context=4096, max_new_tokens=32, image_tokens=1120):
        cfg = net.config
        if (cfg.model_type != 'gemma4_unified' or net.training or cfg.text_config._attn_implementation != 'sdpa'
                or cfg.text_config.use_bidirectional_attention != 'vision'
                or processor.image_token_id != cfg.image_token_id or processor.audio_token_id != cfg.audio_token_id
                or processor.feature_extractor.sampling_rate != RATE or processor.feature_extractor.audio_samples_per_token != _FRAME
                or processor.audio_seq_length * _FRAME != _MAX_SAMPLES
                or sha256(processor.chat_template.encode()).hexdigest() != _TEMPLATE_SHA256):
            raise ValueError('expected the pinned Unified processor and an eval-mode SDPA model')
        if not 2 <= max_new_tokens <= _MAX_NEW or not max_new_tokens < context <= cfg.text_config.max_position_embeddings:
            raise ValueError('invalid context or generation budget')
        self._processor, self._net = processor, net
        self._masks = deepcopy(cfg)
        self._masks.text_config._attn_implementation = 'eager'
        self._context, self._limit, self._image_tokens = context, max_new_tokens, image_tokens
        self._tok = processor.tokenizer
        self._end_audio = self._tok.convert_tokens_to_ids(processor.eoa_token)
        self._end_image = self._tok.convert_tokens_to_ids(processor.eoi_token)
        self._special = set(self._tok.all_special_ids) | {1, 106}
        self._readout = self._tok.encode(_READOUT, add_special_tokens=False)
        _, self._parse = prefix_contract('', short_type=False)
        self._anchor, self._work = _Cursor(), None
        self._journal, self._inbox = [], []
        self._audio = self._screen = self._failed = self._cancel = False
        self._gate = threading.Lock()
        self._epoch, self._offer = 0, None

    def _invalidate(self):
        self._offer = None
        self._epoch += 1

    def observe(self, step: Step):
        with self._gate:
            if self._failed:
                raise RuntimeError('episode failed')
            try:
                x, image, results = step.audio, step.frame, step.results
                if (not isinstance(x, np.ndarray) or x.ndim != 1 or x.dtype != np.float32
                        or x.size > self._context * _FRAME or not np.isfinite(x).all()):
                    raise ValueError('invalid audio')
                if image is not None and (not isinstance(image, Image.Image) or image.mode != 'RGB' or image.size != (1280, 720)):
                    raise ValueError('invalid screen')
                if not isinstance(results, tuple) or not all(isinstance(s, str) for s in results):
                    raise ValueError('invalid results')
                if not x.size and image is None and not results:
                    return
                self._invalidate()
                self._inbox.append(Step(x.copy(), image.copy() if image is not None else None, results))
            except Exception:
                self._invalidate()
                self._failed = True
                raise

    def interrupt(self):
        with self._gate:
            self._invalidate()
            self._cancel = True

    def take(self, ticket: Readout) -> str | None:
        """Consume a still-current proposal once. This is neither dispatch nor acknowledgment."""
        with self._gate:
            if self._offer is None or self._offer[0] is not ticket:
                return None
            line = self._offer[1]
            self._invalidate()
            self._cancel = True
            return line

    def _push(self, state, batch):
        import torch

        net = self._net
        batch = {k: v.to(net.device) for k, v in batch.items()}
        ids = batch['input_ids']
        types = batch['mm_token_type_ids']
        if (ids.shape != types.shape or ids.shape[0] != 1 or not torch.equal(
                types, (ids == net.config.image_token_id).long() + 3 * (ids == net.config.audio_token_id).long())):
            raise ValueError('invalid media layout')
        kinds = types if state.kinds is None else torch.cat((state.kinds, types), dim=1)
        end, q = kinds.shape[1], ids.shape[1]
        if end > self._context:
            raise ValueError('context limit')
        pos = torch.arange(end - q, end, device=ids.device)[None]
        # Block IDs use absolute coordinates even when the sliding layer has evicted its first keys.
        masks = net.create_masks_for_generate(
            self._masks, torch.empty((1, q, 0), device=ids.device, dtype=net.dtype), torch.ones_like(kinds),
            state.cache, pos, kinds, is_first_iteration=state.cache is None,
        )
        for name in masks:
            masks[name] = masks[name].eq(0)
        out = net(**batch, attention_mask=masks, position_ids=pos, past_key_values=state.cache,
                  use_cache=True, logits_to_keep=1, return_dict=True)
        if out.past_key_values.get_seq_length() != end:
            raise RuntimeError('cache length mismatch')
        scores = out.logits[0, -1].to(dtype=torch.float32, copy=True)
        if not torch.isfinite(scores).all():
            raise FloatingPointError('non-finite Gemma scores')
        scores[[self._end_audio, self._end_image]] = -torch.inf
        state.cache, state.kinds, state.scores = out.past_key_values, kinds, scores

    def _tokens(self, state, ids):
        import torch

        seq = torch.tensor([ids], dtype=torch.long, device=self._net.device)
        self._push(state, dict(input_ids=seq, mm_token_type_ids=torch.zeros_like(seq)))

    def _pack(self, *, image=None, wave=None):
        p = self._processor
        batch = dict(p(text=p.image_token if image is not None else p.audio_token,
                       images=[[image]] if image is not None else None, audio=[wave] if wave is not None else None,
                       sampling_rate=RATE, add_special_tokens=False, truncation=False, return_tensors='pt',
                       images_kwargs={'max_soft_tokens': self._image_tokens}))
        if not batch.pop('attention_mask').all():
            raise ValueError('unexpected sequence padding')
        if image is not None:
            xy = batch['image_position_ids'][0]
            n = int((xy >= 0).all(-1).sum())
            if not n or not (xy[:n] >= 0).all() or not (xy[n:] == -1).all() or int((batch['input_ids'] == p.image_token_id).sum()) != n:
                raise ValueError('invalid image layout')
        else:
            frames = batch['input_features'].numpy().ravel()
            if (not batch['input_features_mask'].all() or frames.size != ((wave.size + _FRAME - 1) // _FRAME) * _FRAME
                    or not np.array_equal(frames[:wave.size], wave) or frames[wave.size:].any()
                    or batch['input_ids'][0, -1] != self._end_audio):
                raise ValueError('invalid audio layout')
        return batch

    def _audio_block(self, state, samples, close):
        batch = self._pack(wave=samples)
        for key in ('input_ids', 'mm_token_type_ids'):
            batch[key] = batch[key][:, int(bool(state.frames)):None if close else -1]
        self._push(state, batch)
        state.frames = 0 if close else state.frames + samples.size // _FRAME

    def _seal(self, state):
        if state.tail.size:
            self._audio_block(state, state.tail, True)
            state.tail = np.empty(0, np.float32)
        elif state.frames:
            self._tokens(state, [self._end_audio])
            state.frames = 0

    def _apply(self, state, step):
        if state.cache is None:
            self._tokens(state, [self._tok.bos_token_id])
        if step.results or step.frame is not None:
            self._seal(state)
        if step.results:
            data = json.dumps(step.results, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e')
            self._tokens(state, self._tok.encode(f'\nResults: {data}\n', add_special_tokens=False))
        if step.frame is not None:
            self._push(state, self._pack(image=step.frame))
            self._screen = True
        if step.audio.size:
            self._audio = True
            x = np.concatenate((state.tail, step.audio))
            while x.size >= _FRAME:
                room = _MAX_SAMPLES - state.frames * _FRAME
                n = min(room, x.size // _FRAME * _FRAME)
                self._audio_block(state, x[:n], n == room)
                x = x[n:]
            state.tail = x.copy()

    @contextmanager
    def _turn(self):
        import torch

        with self._gate:
            if self._failed:
                raise RuntimeError('episode failed')
            self._invalidate()
            epoch = self._epoch
            if self._cancel:
                self._work, self._cancel = None, False
            incoming, self._inbox = self._inbox, []
        try:
            with torch.inference_mode():
                # Only observations survive rollback. Replaying them also repairs an unfinished audio frame at the fork.
                if self._work is None:
                    incoming, self._journal = self._journal + incoming, []
                else:
                    self._journal.extend(incoming)
                for step in incoming:
                    self._apply(self._work or self._anchor, step)
                yield epoch
        except Exception:
            with self._gate:
                self._invalidate()
                self._failed = True
            self._work = None
            raise

    def _pick(self, state):
        return int(state.scores.argmax())

    def advance(self) -> bool:
        """Advance one private model-selected ordinary token. No token or text leaves this method."""
        with self._turn():
            if not (self._screen and self._audio):
                return False
            if self._work is None:
                self._work = self._anchor.fork()
            self._seal(self._work)
            token = self._pick(self._work)
            if token in self._special:
                self._work = None
                return False
            self._tokens(self._work, [token])
            with self._gate:
                if self._cancel or self._failed:
                    self._work = None
                    return False
                return True

    def read(self) -> Readout:
        with self._turn() as epoch:
            if not (self._screen and self._audio):
                return Readout('missing_media')
            branch = (self._work or self._anchor).fork()
            self._seal(branch)
            self._tokens(branch, self._readout)
            final = []
            line = None
            for _ in range(self._limit):
                with self._gate:
                    if self._epoch != epoch:
                        break
                token = self._pick(branch)
                if token in (1, 106):
                    line = _result(self._tok, final + [token], thinking=False, parse=self._parse,
                                   max_new_tokens=self._limit)['line']
                    break
                if token in self._special:
                    break
                final.append(token)
                if len(final) < self._limit:
                    self._tokens(branch, [token])
            with self._gate:
                if self._cancel or self._failed:
                    self._work = None
                    return Readout('interrupted')
                if self._epoch != epoch:
                    return Readout('stale')
                if not line or line == WAIT:
                    self._work = None
                    return Readout('wait' if line == WAIT else 'invalid')
                ticket = Readout('candidate')
                self._offer = (ticket, line)
                return ticket
