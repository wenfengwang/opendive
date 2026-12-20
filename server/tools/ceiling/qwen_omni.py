"""Qwen3-Omni Instruct, offline full-request diagnostic only."""

import json
import time
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image

from .commands import DESKTOP, FOCUS, decode, generation_sha256

_REVISION = '26291f793822fb6be9555850f06dfe95f2d7e695'
_FILES = {
    'config.json': 'eab5093d47807aaf894119506b238b2b1cee70d08456e894fee9a012d88f2e0d',
    'preprocessor_config.json': 'b10e27fd4542cf89ec7145942b87f3e65408d4e9f9d031a29acdd293c15fb3fc',
    'tokenizer_config.json': 'dc3c31c3bdaedd5016382bb3cbe07323026775ad51f5a4fb564505992ae4a670',
    'generation_config.json': '7fa40989be8e43c078907810c41c25d33747523afce3d5a34d5850f930c886cb',
    'model.safetensors.index.json': '03ffe9a54efe9007ceb788c2b036f5c589094918c4582add4e92bc17e1cba838',
}
_TEMPLATE = '45777d2e798aae1d1ce6844e69edcb23fc0c710009554711c78efab9044da2c8'
_IMAGE = '<|vision_start|><|image_pad|><|vision_end|>'
_AUDIO = '<|audio_start|><|audio_pad|><|audio_end|>'
_LIMIT = 4096
_EOS, _PAD = 151645, 151643
_THINK, _END_THINK = 151667, 151668


def _snapshot(path):
    if not path.is_dir() or (path / 'model.safetensors').exists():
        raise ValueError('Expected a local sharded Qwen3-Omni Instruct snapshot')
    for name, digest in _FILES.items():
        if sha256((path / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f'Unexpected Qwen3-Omni Instruct snapshot: {name}')
    return json.loads((path / 'model.safetensors.index.json').read_bytes())['weight_map'].keys()


def _check_weights(net, info, keys):
    unused = {k for k in keys if k.startswith(('talker.', 'code2wav.'))}
    if (net.has_talker or hasattr(net, 'talker') or hasattr(net, 'code2wav')
            or info['missing_keys'] or info['mismatched_keys'] or info['error_msgs']
            or set(info['unexpected_keys']) != unused or net.state_dict().keys() != keys - unused
            or any(p.is_meta for p in net.parameters())):
        raise RuntimeError('Expected all and only the pinned Thinker weights; refusing partial initialization')


def _reject(reason, *, truncated=False):
    return dict(decode(''), unsupported=True, stop_reason=reason, truncated=truncated,
                max_new_tokens=_LIMIT, new_tokens=0, generation_sha256=generation_sha256([]))


def _answer(tokenizer, ids, *, parse=decode):
    if len(ids) > _LIMIT:
        raise RuntimeError('Generation exceeded the requested budget')
    stats = dict(new_tokens=len(ids), max_new_tokens=_LIMIT, generation_sha256=generation_sha256(ids))
    if not ids or ids[-1] != _EOS:
        reason = 'length' if len(ids) == _LIMIT else 'missing_eos'
        return dict(decode(''), **stats, truncated=True, stop_reason=reason)
    stats.update(truncated=False, stop_reason='im_end')
    body = ids[:-1]
    if any(i >= _PAD and i not in (_THINK, _END_THINK) for i in body):
        return dict(decode(''), **stats, boundary_error='invalid_special_token')
    text = tokenizer.decode(body, skip_special_tokens=False, clean_up_tokenization_spaces=False)
    if ('<|' in text or '<tts_' in text or '<tool_' in text
            or text.count('<think>') != body.count(_THINK) or text.count('</think>') != body.count(_END_THINK)):
        return dict(decode(''), **stats, boundary_error='invalid_special_token')
    result = parse(text)
    if result['boundary_error'] or '<think' in result['raw'].lower() or '</think' in result['raw'].lower():
        return dict(decode(''), **stats, boundary_error=result['boundary_error'] or 'malformed_thinking')
    return dict(result, **stats)


def _check_inputs(batch, tokenizer, prompt, samples):
    ids = np.asarray(batch.get('input_ids'))
    mask = np.asarray(batch.get('attention_mask'))
    if (ids.ndim != 2 or ids.shape[0] != 1 or mask.shape != ids.shape or not (mask == 1).all()
            or np.asarray(batch.get('image_grid_thw')).tolist() != [[1, 44, 80]]
            or np.shape(batch.get('pixel_values')) != (3520, 1536) or np.count_nonzero(ids == 151655) != 880):
        return _reject('incomplete_screen_or_prompt')
    # Native STFT drops the last window. Each full 100-frame chunk yields 13 audio tokens.
    frames = samples // 160
    tokens = 13 * (frames // 100) + (frames % 100 + 7) // 8
    if samples:
        valid = np.asarray(batch.get('feature_attention_mask'))
        if (valid.shape != (1, frames) or not (valid == 1).all()
                or np.shape(batch.get('input_features')) != (1, 128, frames)):
            return _reject('incomplete_audio', truncated=True)
    elif 'input_features' in batch or 'feature_attention_mask' in batch:
        return _reject('unexpected_audio')
    expanded = prompt.replace('<|image_pad|>', '<|image_pad|>' * 880).replace('<|audio_pad|>', '<|audio_pad|>' * tokens)
    if (np.count_nonzero(ids == 151675) != tokens
            or tokenizer.decode(ids[0].tolist(), skip_special_tokens=False, clean_up_tokenization_spaces=False) != expanded):
        return _reject('prompt_mismatch', truncated=True)
    return None


def _load(model: Path):
    keys = _snapshot(model)
    import torch
    from transformers import Qwen3OmniMoeConfig, Qwen3OmniMoeForConditionalGeneration, Qwen3OmniMoeProcessor, __version__

    if __version__ != '4.57.6':
        raise ValueError('This adapter requires transformers==4.57.6')
    local = dict(local_files_only=True, trust_remote_code=False)
    processor = Qwen3OmniMoeProcessor.from_pretrained(model, **local)
    template = processor.chat_template
    if (not isinstance(template, str) or sha256(template.encode()).hexdigest() != _TEMPLATE
            or processor.feature_extractor.sampling_rate != 16000 or processor.tokenizer.eos_token_id != _EOS):
        raise ValueError('Unexpected Qwen3-Omni processor or template')
    config = Qwen3OmniMoeConfig.from_pretrained(model, **local)
    config.enable_audio_output = False
    net, info = Qwen3OmniMoeForConditionalGeneration.from_pretrained(
        model, **local, config=config, use_safetensors=True, output_loading_info=True,
        dtype=torch.bfloat16, device_map={'': 'cuda:0'}, attn_implementation='sdpa',
    )
    _check_weights(net, info, keys)
    thinker = net.thinker.eval()
    torch.cuda.synchronize(thinker.device)
    return processor, thinker


def _policy(model: Path, actions):
    processor, thinker = _load(model)
    import torch

    def policy(*, image: Image.Image, request: str | np.ndarray, history: tuple[str, ...]) -> dict:
        if not isinstance(image, Image.Image) or image.mode != 'RGB' or image.size != (1280, 720):
            return _reject('invalid_screen')
        if not actions.valid_history(history):
            return _reject('invalid_history')
        if actions is FOCUS and not isinstance(request, str):
            return _reject('invalid_request')
        audio = None
        if isinstance(request, str):
            if not request.strip() or '<|' in request:
                return _reject('invalid_request')
            payload = request
        else:
            if (not isinstance(request, np.ndarray) or request.dtype != np.float32 or request.ndim != 1
                    or request.size <= 200 or not np.isfinite(request).all()):
                return _reject('invalid_audio')
            if request.size > 30 * 16000:
                return _reject('audio_too_long', truncated=True)
            payload, audio = _AUDIO, request.copy()
        samples = 0 if audio is None else audio.size
        rgb = image.tobytes()
        screen = Image.frombytes('RGB', image.size, rgb)
        # Exact single-user branch of the pinned template, without executing snapshot Jinja.
        prompt = f'<|im_start|>user\n{_IMAGE}{actions.instruction(history)}{payload}<|im_end|>\n<|im_start|>assistant\n'
        with torch.inference_mode():
            inputs = processor(text=[prompt], images=[screen], audio=None if audio is None else [audio],
                               sampling_rate=16000, return_tensors='pt', truncation=False)
            error = _check_inputs(inputs, processor.tokenizer, prompt, samples)
            if error:
                return error
            prefix = inputs['input_ids'][0].tolist()
            if len(prefix) + _LIMIT > thinker.config.text_config.max_position_embeddings:
                return _reject('context_limit', truncated=True)
            inputs = inputs.to(thinker.device, dtype=torch.bfloat16)
            torch.cuda.synchronize(thinker.device)
            start = time.perf_counter()
            output = thinker.generate(**inputs, do_sample=False, num_beams=1, max_new_tokens=_LIMIT,
                                      eos_token_id=_EOS, pad_token_id=_PAD, forced_eos_token_id=None,
                                      return_dict_in_generate=False)
            torch.cuda.synchronize(thinker.device)
            elapsed = (time.perf_counter() - start) * 1000
            if output.ndim != 2 or output.shape[0] != 1 or output[0, :len(prefix)].tolist() != prefix:
                raise RuntimeError('Unexpected Thinker generation prefix')
            result = _answer(processor.tokenizer, output[0, len(prefix):].tolist(), parse=actions.decode)
        return dict(result, revision=_REVISION, input_tokens=len(prefix), input_ids_sha256=generation_sha256(prefix),
                    rgb_sha256=sha256(rgb).hexdigest(), audio_samples=samples, inference_ms=elapsed,
                    audio_f32le_sha256=sha256(request.astype('<f4', copy=False).tobytes()).hexdigest() if samples else None)

    return policy


def factory(model: Path):
    return _policy(model, DESKTOP)


def focus_factory(*, model: Path):
    return _policy(model, FOCUS)


factory.audio = True
