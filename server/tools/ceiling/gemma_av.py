"""Gemma 4 Unified full-request diagnostic, not streaming or speech output."""

from pathlib import Path

import numpy as np
from PIL import Image

from ceiling.commands import LINE, decode, instruction

_MAX_NEW = 4096
_FRAME = 640
_MAX_SAMPLES = 30 * 16_000


def _reject(reason, *, truncated=False):
    return dict(decode(''), stop_reason=reason, unsupported=True, new_tokens=0,
                max_new_tokens=_MAX_NEW, truncated=truncated)


def _check_inputs(inputs, config, audio):
    ids = np.asarray(inputs.get('input_ids'))
    pixels = inputs.get('pixel_values')
    positions = np.asarray(inputs.get('image_position_ids'))
    if (ids.ndim != 2 or ids.shape[0] != 1 or pixels is None or pixels.ndim != 3
            or pixels.shape[0] != 1 or positions.shape != (*pixels.shape[:2], 2)):
        return _reject('missing_image_inputs')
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


def _result(tokenizer, generated):
    # Only <eos> and <turn|> close a text answer. ID 50 starts a tool response.
    ended = bool(generated) and generated[-1] in (1, 106)
    raw = tokenizer.decode(generated[:-1] if ended else generated, skip_special_tokens=False,
                           clean_up_tokenization_spaces=False)
    result = decode(raw)
    if len(generated) >= _MAX_NEW:
        reason = 'length'
    elif generated and generated[-1] == 50:
        reason = 'tool_response'
    else:
        reason = 'eos' if ended else 'missing_eos'
    if reason != 'eos':
        result['line'] = None
    return dict(result, new_tokens=len(generated), max_new_tokens=_MAX_NEW,
                truncated=reason in ('length', 'missing_eos'), stop_reason=reason)


def factory(model: Path):
    if not model.is_dir():
        raise ValueError('Expected a local Gemma 4 12B Unified snapshot directory')
    import torch
    from transformers import AutoModelForMultimodalLM, AutoProcessor

    local = dict(local_files_only=True, trust_remote_code=False)
    processor = AutoProcessor.from_pretrained(model, **local)
    if (processor.feature_extractor.sampling_rate != 16_000
            or processor.feature_extractor.audio_samples_per_token != _FRAME
            or processor.audio_seq_length != 750):
        raise ValueError('Expected 16 kHz Gemma 4 Unified audio settings')
    net = AutoModelForMultimodalLM.from_pretrained(
        model, **local, use_safetensors=True, dtype='auto', device_map='auto',
    ).eval()
    if net.config.model_type != 'gemma4_unified':
        raise ValueError('Expected Gemma 4 Unified')

    def policy(*, image: Image.Image, request: str | np.ndarray, history: tuple[str, ...]) -> dict:
        if not isinstance(image, Image.Image) or image.mode != 'RGB' or image.size != (1280, 720):
            return _reject('invalid_screen')
        if not isinstance(history, tuple) or any(
            not isinstance(line, str) or not LINE.fullmatch(line) or line == 'finish' for line in history
        ):
            return _reject('invalid_history')
        prompt = instruction(history)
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
                enable_thinking=False, tokenize=True, return_dict=True, return_tensors='pt',
                processor_kwargs={'images_kwargs': {'max_soft_tokens': 1120}, 'truncation': False},
            )
            error = _check_inputs(inputs, net.config, audio)
            if error:
                return error
            prefix = inputs['input_ids'].shape[1]
            output = net.generate(**inputs.to(net.device), do_sample=False, num_beams=1,
                                  max_new_tokens=_MAX_NEW, return_dict_in_generate=False)
            return _result(processor.tokenizer, output[0, prefix:].tolist())

    return policy


factory.audio = True
