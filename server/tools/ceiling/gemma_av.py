"""Gemma 4 Unified full-request diagnostic, not streaming or speech output."""

from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image

from ceiling.commands import DESKTOP, FOCUS, decode, generation_sha256

_TEMPLATE_SHA256 = 'ae53464bf3be25802b3a5b37def7fd89667067d7577049b3b2d74c4d8de4c6d4'
_MAX_NEW = 4096
_FRAME = 640
_MAX_SAMPLES = 30 * 16_000


def _reject(reason, *, truncated=False):
    return dict(decode(''), stop_reason=reason, unsupported=True, new_tokens=0,
                max_new_tokens=_MAX_NEW, truncated=truncated)


def _check_inputs(inputs, config, audio, thinking):
    ids = np.asarray(inputs.get('input_ids'))
    pixels = inputs.get('pixel_values')
    positions = np.asarray(inputs.get('image_position_ids'))
    if (ids.ndim != 2 or ids.shape[0] != 1 or pixels is None or pixels.ndim != 3
            or pixels.shape[0] != 1 or positions.shape != (*pixels.shape[:2], 2)):
        return _reject('missing_image_inputs')
    markers = [int(i) for i in ids[0] if i in (98, 100, 101)]
    if markers != ([98] if thinking else [100, 101]):
        return _reject('thinking_mode_mismatch')
    patches = np.count_nonzero((positions != -1).all(axis=-1))
    if not patches or np.count_nonzero(ids == config.image_token_id) != patches:
        return _reject('image_token_mismatch')
    if ids.shape[1] + _MAX_NEW > config.text_config.max_position_embeddings:
        return _reject('context_limit', truncated=True)
    tokens = np.count_nonzero(ids == config.audio_token_id)
    if audio is None:
        if tokens or 'input_features' in inputs or 'input_features_mask' in inputs:
            return _reject('unexpected_audio')
        return None

    # Unified frames are the original samples, with only the final frame zero-padded.
    frames = (audio.size + _FRAME - 1) // _FRAME
    features = np.asarray(inputs.get('input_features'))
    mask = np.asarray(inputs.get('input_features_mask'))
    if (tokens != frames or mask.shape != (1, frames) or not mask.all()
            or features.shape != (1, frames, _FRAME)
            or not np.array_equal(features.ravel()[:audio.size], audio)
            or features.ravel()[audio.size:].any()):
        return _reject('incomplete_audio', truncated=True)
    return None


def _result(tokenizer, generated, thinking, *, parse=decode, max_new_tokens=_MAX_NEW):
    # Only <eos> and <turn|> close a text answer. ID 50 starts a tool response.
    ended = bool(generated) and generated[-1] in (1, 106)
    body = generated[:-1] if ended else generated
    text = tokenizer.decode(body, skip_special_tokens=False, clean_up_tokenization_spaces=False)
    start, end = '<|channel>', '<channel|>'
    boundaries = (body.count(100) == text.count(start) == int(thinking)
                  and body.count(101) == text.count(end) == int(thinking))
    raw, thinking_tokens, error = '', None, None
    if thinking and boundaries and body[0] == 100 and text.startswith(start + 'thought\n'):
        block, _, raw = text.partition(end)
        thinking_tokens = body.index(101) + 1
        if not block.removeprefix(start + 'thought\n').strip():
            error = 'empty_thinking'
    elif not thinking and boundaries:
        raw, thinking_tokens = text, 0
    else:
        error = 'malformed_thinking'

    truncated = not ended or len(generated) > max_new_tokens
    tool = any(46 <= i <= 51 for i in body) or '<|tool' in text or '<tool' in text
    if tool:
        reason = 'tool_response' if generated and generated[-1] == 50 else 'tool_call'
    elif truncated:
        reason = 'length' if len(generated) >= max_new_tokens else 'missing_eos'
    else:
        reason = 'eos'
    if truncated or any(i in (1, 106, 98, 105) for i in body):
        raw, error = '', error or 'invalid_termination'
    if not raw.strip():
        error = error or 'missing_final'
    result = parse(raw)
    if result['raw'] != raw or result['boundary_error']:
        result, error = decode(''), 'malformed_thinking'
    if error or tool:
        result.update(line=None, boundary_error=error, unsupported=tool, refusal=False, failure=False)
    return dict(result, new_tokens=len(generated), max_new_tokens=max_new_tokens,
                truncated=truncated, stop_reason=reason, thinking_tokens=thinking_tokens,
                generation_sha256=generation_sha256(generated))


def _load(model: Path, thinking: bool, *, actions=DESKTOP):
    if not model.is_dir():
        raise ValueError('Expected a local Gemma 4 12B Unified snapshot directory')
    import torch
    from transformers import AutoModelForMultimodalLM, AutoProcessor

    local = dict(local_files_only=True, trust_remote_code=False)
    processor = AutoProcessor.from_pretrained(model, **local)
    template = processor.chat_template
    if not isinstance(template, str) or sha256(template.encode()).hexdigest() != _TEMPLATE_SHA256:
        raise ValueError('Expected the pinned Gemma 4 12B Unified chat template')
    if (processor.feature_extractor.sampling_rate != 16_000
            or processor.feature_extractor.audio_samples_per_token != _FRAME
            or processor.audio_seq_length != 750):
        raise ValueError('Expected 16 kHz Gemma 4 Unified audio settings')
    net = AutoModelForMultimodalLM.from_pretrained(
        model, **local, use_safetensors=True, dtype='auto', device_map='auto',
    ).eval()
    if net.config.model_type != 'gemma4_unified':
        raise ValueError('Expected Gemma 4 Unified')

    def step(image, request, history):
        if not isinstance(image, Image.Image) or image.mode != 'RGB' or image.size != (1280, 720):
            return _reject('invalid_screen')
        if not actions.valid_history(history):
            return _reject('invalid_history')
        if actions is FOCUS and not isinstance(request, str):
            return _reject('invalid_request')
        prompt = actions.instruction(history)
        audio = None
        if isinstance(request, str):
            if not request.strip():
                return _reject('empty_request')
            prompt += request
        else:
            if (not isinstance(request, np.ndarray) or request.ndim != 1
                    or request.dtype != np.float32 or not request.size):
                return _reject('invalid_audio')
            if request.size > _MAX_SAMPLES:
                return _reject('audio_too_long', truncated=True)
            if not np.isfinite(request).all():
                return _reject('invalid_audio')
            audio = np.asarray(request)
        content = [
            {'type': 'image', 'image': Image.frombytes('RGB', image.size, image.tobytes())},
            {'type': 'text', 'text': prompt},
        ]
        if audio is not None:
            content.append({'type': 'audio', 'audio': audio.copy()})
        with torch.inference_mode():
            inputs = processor.apply_chat_template(
                [{'role': 'user', 'content': content}], add_generation_prompt=True,
                chat_template=template, enable_thinking=thinking, tokenize=True,
                return_dict=True, return_tensors='pt',
                processor_kwargs={'images_kwargs': {'max_soft_tokens': 1120}, 'truncation': False},
            )
            error = _check_inputs(inputs, net.config, audio, thinking)
            if error:
                return error
            prefix = inputs['input_ids'].shape[1]
            output = net.generate(**inputs.to(net.device), do_sample=False, num_beams=1,
                                  max_new_tokens=_MAX_NEW, return_dict_in_generate=False)
            return _result(processor.tokenizer, output[0, prefix:].tolist(), thinking, parse=actions.decode)

    def policy(*, image: Image.Image, request: str | np.ndarray, history: tuple[str, ...]) -> dict:
        return dict(step(image, request, history), enable_thinking=thinking)

    return policy


def factory(model: Path):
    return _load(model, thinking=True)


def focus_factory(*, model: Path):
    return _load(model, thinking=True, actions=FOCUS)


def no_thinking_factory(model: Path):
    return _load(model, thinking=False)


factory.audio = no_thinking_factory.audio = True
