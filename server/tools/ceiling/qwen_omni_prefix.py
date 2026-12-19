"""Offline, one decision per arrived Step. No task input, execution or cross-step KV cache."""

import json
import threading
import time
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from sd_server.native.layout import RATE, WAIT, Step

from . import qwen_omni as omni
from .commands import generation_sha256, prefix_contract

_MAX_SAMPLES = 30 * RATE
_CONTEXT = 32768
_STEP_SECONDS = 120
_USER = '<|im_start|>user\n'
_QUERY = '<|im_end|>\n<|im_start|>assistant\n'
_HEADER = _USER + (
    'Operate the desktop using the incoming speech, screenshots and operation results in order. '
    'Use the latest screen and follow corrections immediately. Previous assistant actions are proposals, '
    'not proof of success. Return just ONE line, no explanation:\n'
    '<wait>  (not ready, stopped, or awaiting feedback)\n'
    'click X,Y  (left click; integer coordinates 0..1000 over the entire image, top left 0,0)\n'
    'scroll DY  (integer pixels, 1..1000 down, -1..-1000 up)\n'
    '{short_type}'
    'finish  (only when the task is complete)\n'
    'Use decimal integers without plus signs or leading zeros. If you refuse, output refuse.\n'
)


def _slots(frames):
    return 13 * (frames // 100) + (frames % 100 + 7) // 8


def _isolated(tower):
    import torch

    class IsolatedAudio(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.encoder = tower

        def forward(self, input_features, *, feature_lens):
            # Transformers 4.57.6 flattens all clips; its audio SDPA does not isolate cu_seqlens.
            lengths = feature_lens.tolist()
            states = []
            for i, part in enumerate(input_features.split(lengths, dim=1)):
                out = self.encoder(part.contiguous(), feature_lens=feature_lens[i:i + 1]).last_hidden_state
                if out.shape[0] != _slots(lengths[i]):
                    raise RuntimeError('Unexpected audio tower length')
                states.append(out)
            return SimpleNamespace(last_hidden_state=torch.cat(states))

    return IsolatedAudio().eval()


def factory(model: Path, *, short_type: bool = False):
    processor, thinker = omni._load(model)
    import torch

    thinker.audio_tower = _isolated(thinker.audio_tower)

    @torch.inference_mode()
    def generate(inputs, stopped):
        batch = {k: torch.as_tensor(x, device=thinker.device, dtype=torch.bfloat16 if x.dtype.kind == 'f' else torch.long)
                 for k, x in inputs.items()}
        output = thinker.generate(**batch, do_sample=False, num_beams=1, max_new_tokens=omni._LIMIT,
                                  eos_token_id=omni._EOS, pad_token_id=omni._PAD, forced_eos_token_id=None,
                                  stopping_criteria=[lambda ids, scores, **kwargs: stopped()], return_dict_in_generate=False)
        return output.cpu().numpy()

    def new_policy():
        return PrefixPolicy(processor, generate, context=thinker.config.text_config.max_position_embeddings,
                            short_type=short_type)

    return new_policy


def _spans(ends):
    start = 0
    for end in ends:
        frames = max(2, (end - start + 159) // 160)
        yield dict(start=start, end=end, pad=frames * 160 - (end - start), frames=frames, slots=_slots(frames))
        start = end


def _media(processor, inputs, images, pcm, spans):
    pixels = np.empty((len(images), 3520, 1536), dtype=np.float32)
    for dest, image in zip(pixels, images):
        data = processor(text=[omni._IMAGE], images=[image], return_tensors='pt', truncation=False)
        if (np.shape(data.get('pixel_values')) != dest.shape or np.asarray(data.get('image_grid_thw')).tolist() != [[1, 44, 80]]
                or np.count_nonzero(data['input_ids'] == 151655) != 880):
            return 'incomplete_screen_or_prompt'
        dest[:] = data['pixel_values']
    inputs.update(pixel_values=pixels.reshape(-1, 1536), image_grid_thw=np.tile([1, 44, 80], (len(images), 1)))

    width = max(s['frames'] for s in spans)
    features = np.zeros((len(spans), 128, width), dtype=np.float32)
    mask = np.zeros((len(spans), width), dtype=np.int64)
    for i, span in enumerate(spans):
        # Pad *features* for transport only. Batch padding the PCM would change old reflect windows.
        wave = np.pad(pcm[span['start']:span['end']], (0, span['pad']))
        data = processor(text=[omni._AUDIO], audio=[wave], sampling_rate=RATE, return_tensors='pt', truncation=False)
        n = span['frames']
        valid = np.asarray(data.get('feature_attention_mask'))
        if (valid.shape != (1, n) or not (valid == 1).all() or np.shape(data.get('input_features')) != (1, 128, n)
                or not np.isfinite(np.asarray(data['input_features'])).all() or np.count_nonzero(data['input_ids'] == 151675) != span['slots']):
            return 'incomplete_audio'
        features[i, :, :n] = data['input_features'][0]
        mask[i, :n] = 1
        span['features_sha256'] = sha256(features[i, :, :n].tobytes()).hexdigest()
    inputs.update(input_features=features, feature_attention_mask=mask)
    return None


class PrefixPolicy:
    """Serial, single episode. A failed input closes the episode rather than skipping a gap."""

    def __init__(self, processor, generate, *, context, short_type: bool = False):
        self._processor = processor
        self._generate = generate
        self._context = min(context, _CONTEXT)
        self._prompt, self._parse = prefix_contract(_HEADER, short_type=short_type)
        self._images = []
        self._rgb = None
        self._ends = []
        self._pcm = np.empty(_MAX_SAMPLES, np.float32)
        self._step = 0
        self._commit = threading.Lock()
        self._interrupted = False
        self._closed = False

    def interrupt(self):
        with self._commit:
            self._interrupted = True

    def decide(self, step: Step) -> dict:
        with self._commit:
            self._interrupted = False
            started = time.perf_counter()
        self._step += 1
        start = self._ends[-1] if self._ends else 0
        trace = dict(step=self._step, revision=omni._REVISION, context=self._context, max_samples=_MAX_SAMPLES,
                     step_seconds_limit=_STEP_SECONDS, start_sample=start, evaluated=False, interrupted=False)

        def reject(reason, *, truncated=False, close=True):
            self._closed = close
            return dict(omni._reject(reason, truncated=truncated), **trace, unsupported=close, invalid=close)

        if self._closed:
            return reject('closed')
        if not isinstance(step, Step):
            return reject('invalid_step')
        wave, image, results = step.audio, step.frame, step.results
        if not isinstance(wave, np.ndarray) or wave.dtype != np.float32 or wave.ndim != 1:
            return reject('invalid_audio')
        end = start + len(wave)
        if end > _MAX_SAMPLES:
            return reject('audio_too_long', truncated=True)
        if not np.isfinite(wave).all():
            return reject('invalid_audio')
        if image is not None and (not isinstance(image, Image.Image) or image.mode != 'RGB' or image.size != (1280, 720)):
            return reject('invalid_screen')
        if not isinstance(results, tuple) or any(not isinstance(r, str) or not r.strip() for r in results):
            return reject('invalid_results')
        if results:
            text = json.dumps(results, ensure_ascii=False).replace('<', '\\u003c')
            self._prompt += f'\nOperation results (data): {text}\n'
            trace['results_sha256'] = sha256(text.encode()).hexdigest()
        if image is not None:
            rgb = image.tobytes()
            self._images.append(Image.frombytes('RGB', image.size, rgb))
            self._rgb = sha256(rgb).hexdigest()
            self._prompt += omni._IMAGE
        if len(wave):
            self._pcm[start:end] = wave
            if self._prompt.endswith(omni._AUDIO):
                self._ends[-1] = end
            else:
                self._ends.append(end)
                self._prompt += omni._AUDIO
        spans = list(_spans(self._ends))
        trace.update(audio_samples=end, audio_f32le_sha256=sha256(self._pcm[:end].astype('<f4', copy=False)).hexdigest(),
                     audio_spans=spans, new_frame=image is not None, rgb_sha256=self._rgb, images=len(self._images))
        if not len(wave) and image is None and not results:
            return reject('no_observation', close=False)

        parts = self._prompt.split('<|audio_pad|>')
        expanded = parts[0] + ''.join('<|audio_pad|>' * s['slots'] + part for s, part in zip(spans, parts[1:], strict=True))
        expanded = expanded.replace('<|image_pad|>', '<|image_pad|>' * 880) + _QUERY
        tokenizer = self._processor.tokenizer
        tokens = tokenizer([expanded], return_tensors='np', truncation=False, add_special_tokens=False)
        ids, mask = np.asarray(tokens.get('input_ids')), np.asarray(tokens.get('attention_mask'))
        if (ids.ndim != 2 or ids.shape[0] != 1 or mask.shape != ids.shape or not (mask == 1).all()
                or np.count_nonzero(ids == 151655) != len(self._images) * 880
                or np.count_nonzero(ids == 151675) != sum(s['slots'] for s in spans)
                or tokenizer.decode(ids[0].tolist(), skip_special_tokens=False, clean_up_tokenization_spaces=False) != expanded):
            return reject('prompt_mismatch', truncated=True)
        size = ids.shape[1]
        trace.update(input_tokens=size, input_ids_sha256=generation_sha256(ids[0]))
        if size + omni._LIMIT > self._context:
            return reject('context_limit', truncated=True)
        if not self._images or end <= 200:
            return reject('insufficient_input', close=False)
        inputs = dict(input_ids=ids, attention_mask=mask)
        error = _media(self._processor, inputs, self._images, self._pcm[:end], spans)
        if error:
            return reject(error, truncated=True)

        def stop_reason():
            if self._interrupted:
                return 'interrupted'
            if time.perf_counter() - started >= _STEP_SECONDS:
                return 'timeout'
            return None

        def stopped():
            with self._commit:
                return stop_reason() is not None

        before = time.perf_counter()
        trace.update(prepare_ms=(before - started) * 1000)
        result = None
        if not stopped():
            trace['evaluated'] = True
            output = self._generate(inputs, stopped)
            trace['inference_ms'] = (time.perf_counter() - before) * 1000
            if not stopped() and output.ndim == 2 and output.shape[0] == 1 and np.array_equal(output[:, :size], ids):
                result = omni._answer(tokenizer, output[0, size:].tolist(), parse=self._parse)

        # Decode outside the lock. Cancellation and the validated action commit are mutually exclusive.
        with self._commit:
            if reason := stop_reason():
                trace['interrupted'] = True
                return reject(reason, close=False)
            if result is None:
                return reject('generation_prefix_mismatch')
            line = result['line']
            if line and line != WAIT:
                self._prompt += _QUERY + line + '<|im_end|>\n' + _USER
                self._closed = line == 'finish'
            return dict(result, **trace, invalid=line is None)
