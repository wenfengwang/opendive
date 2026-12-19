"""Gemma 4 Unified causal reference. One policy per recording, no dispatch or KV cache."""

import json
import re
import threading
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image

from sd_server.native.layout import RATE, WAIT, Step

from .commands import decode, prefix_contract
from .gemma_av import _FRAME, _MAX_NEW, _MAX_SAMPLES, _TEMPLATE_SHA256, _result

_PROMPT = (
    'Operate the desktop using the user’s ongoing speech, screens and action results in arrival order. '
    'The latest screen is current. Prior model actions are proposals, not evidence of execution. '
    'Follow corrections and stop immediately when asked. Return just ONE line, no explanation:\n'
    '<wait>  (take no action now, including when more evidence is needed)\n'
    'click X,Y  (left click; integer coordinates 0..1000 over the entire image, top left 0,0)\n'
    'scroll DY  (integer pixels, 1..1000 down, -1..-1000 up)\n'
    '{short_type}'
    'finish  (only when the task is complete)\n'
    'Use decimal integers without plus signs or leading zeros. If you refuse, output refuse.'
)
_USER = '<turn|>\n<|turn>user\n'
_MODEL = '<turn|>\n<|turn>model\n'
_READOUT = _MODEL + '<|channel>thought\n<channel|>'
_Event = np.ndarray | Image.Image | tuple[str, ...] | str


def _append_audio(events: list[_Event], samples: np.ndarray):
    if not samples.size:
        return
    # Only a trailing audio segment can grow. A later result, screen or action seals its partial frame in place.
    if events and isinstance(events[-1], np.ndarray) and events[-1].size < _MAX_SAMPLES:
        samples = np.concatenate((events.pop(), samples))
    else:
        samples = samples.copy()
    events.extend(samples[i:i + _MAX_SAMPLES] for i in range(0, samples.size, _MAX_SAMPLES))


def _render(events, header):
    parts = ['<bos><|turn>system\n' + header + _USER]
    images, waves = [], []
    for event in events:
        if isinstance(event, np.ndarray):
            parts.append('<|audio|>')
            waves.append(event)
        elif isinstance(event, Image.Image):
            parts.append('<|image|>')
            images.append(event)
        elif isinstance(event, tuple):
            data = json.dumps(event, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e')
            parts.append(f'\nResults: {data}\n')
        else:
            parts.append(_MODEL + event + _USER)
    return ''.join(parts) + _READOUT, images, waves


def _check(batch, processor, prompt, images, waves):
    ids = np.asarray(batch.get('input_ids'))
    mask = np.asarray(batch.get('attention_mask'))
    kinds = np.asarray(batch.get('mm_token_type_ids'))
    if (ids.ndim != 2 or ids.shape[0] != 1 or mask.shape != ids.shape or not (mask == 1).all()
            or not np.array_equal(kinds, (ids == processor.image_token_id) + 3 * (ids == processor.audio_token_id))):
        return 'invalid_layout'
    positions = np.asarray(batch.get('image_position_ids'))
    pixels = np.asarray(batch.get('pixel_values'))
    if (pixels.ndim != 3 or len(pixels) != len(images) or positions.shape != (*pixels.shape[:2], 2)):
        return 'missing_image_inputs'
    expanded = []
    for xy in positions:
        count = int((xy >= 0).all(-1).sum())
        if not count or not (xy[:count] >= 0).all() or not (xy[count:] == -1).all():
            return 'invalid_image_positions'
        expanded.append('<|image>' + '<|image|>' * count + '<image|>')
    prompt = re.sub(r'<\|image\|>', lambda _, parts=iter(expanded): next(parts), prompt)
    expanded = []
    features = np.asarray(batch.get('input_features'))
    valid = np.asarray(batch.get('input_features_mask'))
    if (valid.ndim != 2 or valid.dtype != bool or len(valid) != len(waves)
            or features.shape != (*valid.shape, _FRAME) or features.dtype != np.float32):
        return 'missing_audio_inputs'
    for wave, frames, active in zip(waves, features, valid, strict=True):
        count = (wave.size + _FRAME - 1) // _FRAME
        if (active.sum() != count or not active[:count].all()
                or not np.array_equal(frames.ravel()[:wave.size], wave) or frames.ravel()[wave.size:].any()):
            return 'incomplete_audio'
        expanded.append('<|audio>' + '<|audio|>' * count + '<audio|>')
    prompt = re.sub(r'<\|audio\|>', lambda _, parts=iter(expanded): next(parts), prompt)
    text = processor.tokenizer.decode(ids[0].tolist(), skip_special_tokens=False, clean_up_tokenization_spaces=False)
    if text != prompt:
        return 'prompt_mismatch'


def prefix_inputs(processor, events, header, image_tokens):
    prompt, images, waves = _render(events, header)
    batch = processor(text=prompt, images=[images] if images else None, audio=waves or None,
                      sampling_rate=RATE, add_special_tokens=False, return_tensors='pt', truncation=False,
                      images_kwargs={'max_soft_tokens': image_tokens})
    error = _check(batch, processor, prompt, images, waves) if images and waves else None
    return batch, images, waves, error


def _digest(batch):
    digest = sha256()
    for key, value in sorted(batch.items()):
        a = np.ascontiguousarray(value)
        digest.update(f'{key}:{a.shape}:{a.dtype}:'.encode())
        digest.update(memoryview(a).cast('B'))
    return digest.hexdigest()


class Policy:
    def __init__(self, processor, net, *, context=4096, max_new_tokens=32, image_tokens=1120, short_type: bool = False):
        self._header, self._parse = prefix_contract(_PROMPT, short_type=short_type)
        self.processor = processor
        self.net = net
        if not 2 <= max_new_tokens <= _MAX_NEW or not max_new_tokens < context <= net.config.text_config.max_position_embeddings:
            raise ValueError('invalid context or generation budget')
        self.context = context
        self.max_new_tokens = max_new_tokens
        self.image_tokens = image_tokens
        self._events: list[_Event] = []
        self._gate = threading.Lock()
        self._stop = threading.Event()
        self._failure = None

    @property
    def _held_samples(self):
        if self._events and isinstance(self._events[-1], np.ndarray):
            return self._events[-1].size % _FRAME
        return 0

    def interrupt(self):
        with self._gate:
            self._stop.set()

    def _observe(self, step):
        audio, frame = step.audio, step.frame
        if not isinstance(audio, np.ndarray) or audio.ndim != 1 or audio.dtype != np.float32:
            return 'invalid_audio'
        if audio.size > _FRAME * (self.context - self.max_new_tokens):
            return 'context_limit'
        if not np.isfinite(audio).all():
            return 'invalid_audio'
        if frame is not None and (not isinstance(frame, Image.Image) or frame.mode != 'RGB' or frame.size != (1280, 720)):
            return 'invalid_screen'
        if not isinstance(step.results, tuple) or not all(isinstance(s, str) for s in step.results):
            return 'invalid_results'
        if step.results:
            self._events.append(step.results)
        if frame is not None:
            self._events.append(Image.frombytes('RGB', frame.size, frame.tobytes()))
        _append_audio(self._events, audio)

    def _generate(self, batch):
        import torch

        net = self.net
        tokens = []
        with torch.inference_mode():
            media = dict(batch.to(net.device))
            ids = media.pop('input_ids')
            types = media.pop('mm_token_type_ids')
            attention = media.pop('attention_mask')
            while not self._stop.is_set() and len(tokens) < self.max_new_tokens:
                positions = torch.arange(ids.shape[1], device=ids.device)[None]
                # The generic forward mask is not the model's vision-specific generation mask.
                masks = net.create_masks_for_generate(
                    net.config, torch.empty((*ids.shape, 0), device=ids.device, dtype=net.dtype),
                    attention, None, positions, types, is_first_iteration=True,
                )
                out = net(input_ids=ids, position_ids=positions, mm_token_type_ids=types, attention_mask=masks,
                          **media, use_cache=False, logits_to_keep=1, return_dict=True)
                scores = out.logits[0, -1].to(dtype=torch.float32, copy=True)
                if not torch.isfinite(scores).all():
                    raise FloatingPointError('non-finite Gemma scores')
                scores[[258883, 258882]] = -torch.inf
                token = scores.argmax().item()
                tokens.append(token)
                if token in (1, 50, 106) or token in self.processor.tokenizer.all_special_ids:
                    break
                ids = torch.cat((ids, ids.new_tensor([[token]])), dim=1)
                types = torch.cat((types, types.new_zeros((1, 1))), dim=1)
                attention = torch.cat((attention, attention.new_ones((1, 1))), dim=1)
        return tokens

    def decide(self, step: Step) -> dict:
        record = dict(decode(''), evaluated=False, invalid=False, interrupted=False, truncated=False,
                      max_new_tokens=self.max_new_tokens, new_tokens=0, held_samples=0,
                      observation_padding=0, action_padding=0, sealed_padding=0)
        with self._gate:
            if self._events and isinstance(self._events[-1], str) and self._events[-1] == 'finish':
                return dict(record, stop_reason='finished')
            self._stop.clear()
        held = self._held_samples
        self._failure = self._failure or self._observe(step)
        record['held_samples'] = self._held_samples
        if self._failure:
            return dict(record, invalid=True, truncated=self._failure == 'context_limit', stop_reason=self._failure)
        if step.frame is not None or step.results:
            record['sealed_padding'] = record['observation_padding'] = (-held) % _FRAME
        elif not step.audio.size:
            return dict(record, stop_reason='empty_step')

        batch, images, waves, self._failure = prefix_inputs(self.processor, self._events, self._header, self.image_tokens)
        if self._failure:
            return dict(record, invalid=True, stop_reason=self._failure)
        record.update(input_tokens=batch['input_ids'].shape[1], input_sha256=_digest(batch),
                      image_count=len(images), audio_segments=[w.size for w in waves])
        if record['input_tokens'] + self.max_new_tokens > self.context:
            self._failure = 'context_limit'
            return dict(record, invalid=True, truncated=True, stop_reason=self._failure)
        if not images or not waves:
            return dict(record, stop_reason='missing_screen' if not images else 'missing_audio')

        try:
            ids = self._generate(batch)
        except FloatingPointError:
            return dict(record, evaluated=True, invalid=True, stop_reason='nonfinite_scores')
        result = _result(self.processor.tokenizer, ids, thinking=False, parse=self._parse,
                         max_new_tokens=self.max_new_tokens)
        line = result['line']
        # Interrupt and commit have one linearization point, after the final answer has been decoded.
        with self._gate:
            if self._stop.is_set():
                return dict(record, evaluated=bool(ids), interrupted=True, stop_reason='interrupted',
                            new_tokens=len(ids), generation_sha256=result['generation_sha256'])
            if line and line != WAIT:
                padding = (-self._held_samples) % _FRAME
                self._events.append(line)
                record.update(held_samples=0, action_padding=padding, sealed_padding=record['sealed_padding'] + padding)
            record.update(result, evaluated=True, invalid=line is None, max_new_tokens=self.max_new_tokens)
            return record


def factory(model: Path, *, short_type: bool = False):
    if not model.is_dir():
        raise ValueError('expected a local Gemma 4 Unified snapshot')
    from transformers import AutoModelForMultimodalLM, AutoProcessor

    local = dict(local_files_only=True, trust_remote_code=False)
    processor = AutoProcessor.from_pretrained(model, **local)
    if (sha256(processor.chat_template.encode()).hexdigest() != _TEMPLATE_SHA256
            or processor.feature_extractor.sampling_rate != RATE
            or processor.feature_extractor.audio_samples_per_token != _FRAME
            or processor.audio_seq_length * _FRAME != _MAX_SAMPLES):
        raise ValueError('unexpected Gemma 4 Unified processor')
    net = AutoModelForMultimodalLM.from_pretrained(
        model, **local, use_safetensors=True, dtype='auto', device_map='auto', attn_implementation='sdpa',
    ).eval()
    if (net.config.model_type != 'gemma4_unified' or net.config.text_config.use_bidirectional_attention != 'vision'
            or net.config.image_token_id != processor.image_token_id or net.config.audio_token_id != processor.audio_token_id):
        raise ValueError('unexpected Gemma 4 Unified model')
    return lambda: Policy(processor, net, short_type=short_type)
