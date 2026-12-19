"""Offline, one-prefix-per-decision supervision for the Gemma Unified research policy."""

import json
from collections.abc import Iterable
from hashlib import sha256
from pathlib import Path

from ceiling.gemma_av import _FRAME, _MAX_SAMPLES, _TEMPLATE_SHA256
from ceiling.gemma_prefix import Policy, _READOUT, prefix_inputs
from sd_server.native.layout import RATE, WAIT, Step

from .data import read_steps


def _target(policy, line):
    if not isinstance(line, str) or not line or policy._parse(line)['line'] != line:
        raise ValueError('unsupported or noncanonical target')
    tok = policy.processor.tokenizer
    body = tok.encode(line, add_special_tokens=False)
    if not body or set(body).intersection(tok.all_special_ids):
        raise ValueError('empty or special-token target')
    target = body + [106]
    if len(target) > policy.max_new_tokens:
        raise ValueError('target exceeds output budget')
    joined = tok.encode(_READOUT + line + '<turn|>', add_special_tokens=False)
    if (joined != tok.encode(_READOUT, add_special_tokens=False) + target
            or tok.decode(body, skip_special_tokens=False, clean_up_tokenization_spaces=False) != line):
        raise ValueError('target tokenization mismatch')
    return target


def _examples(policy: Policy, steps: Iterable[tuple[Step, str]]):
    finished = False
    for step, line in steps:
        if finished:
            raise ValueError('observation after finish')
        error = policy._observe(step)
        if error:
            raise ValueError(error)
        if not step.audio.size and step.frame is None and not step.results:
            raise ValueError('empty_step')
        batch, images, waves, error = prefix_inputs(policy.processor, policy._events, policy._header, policy.image_tokens)
        if error:
            raise ValueError(error)
        if not images or not waves:
            raise ValueError('missing_screen' if not images else 'missing_audio')
        if batch['input_ids'].shape[1] + policy.max_new_tokens > policy.context:
            raise ValueError('context_limit')
        yield batch, _target(policy, line)
        del batch
        if line != WAIT:
            policy._events.append(line)
        finished = line == 'finish'


def _loss(model, batch, target):
    import torch

    media = dict(batch.to(model.device))
    ids = media.pop('input_ids')
    types = media.pop('mm_token_type_ids')
    attention = media.pop('attention_mask')
    labels = ids.new_tensor([target])
    ids = torch.cat((ids, labels), dim=1)
    types = torch.cat((types, types.new_zeros(labels.shape)), dim=1)
    attention = torch.cat((attention, attention.new_ones(labels.shape)), dim=1)
    positions = torch.arange(ids.shape[1], device=ids.device)[None]
    masks = model.create_masks_for_generate(
        model.config, torch.empty((*ids.shape, 0), device=ids.device, dtype=model.dtype),
        attention, None, positions, types, is_first_iteration=True,
    )
    # The last readout position predicts the first answer token; the final body token predicts <turn|>.
    keep = positions[0, -(len(target) + 1):-1]
    out = model(input_ids=ids, position_ids=positions, mm_token_type_ids=types, attention_mask=masks,
                **media, use_cache=False, logits_to_keep=keep, return_dict=True)
    return torch.nn.functional.cross_entropy(out.logits[0].float(), labels[0], reduction='sum')


def train_batch(model, processor, paths: Iterable[Path], optimizer, *, short_type=False,
                context=4096, max_output=32, image_tokens=1120):
    """One update over audited train recordings. A bad step discards the entire batch's gradients."""
    import torch

    cfg = model.config
    if (cfg.model_type != 'gemma4_unified' or cfg.text_config.use_bidirectional_attention != 'vision'
            or cfg.text_config._attn_implementation != 'sdpa' or processor.audio_token_id != cfg.audio_token_id
            or processor.image_token_id != cfg.image_token_id or processor.feature_extractor.sampling_rate != RATE
            or processor.feature_extractor.audio_samples_per_token != _FRAME
            or processor.audio_seq_length * _FRAME != _MAX_SAMPLES
            or sha256(processor.chat_template.encode()).hexdigest() != _TEMPLATE_SHA256):
        raise ValueError('expected the pinned Gemma Unified processor and SDPA model')
    params = [p for p in model.parameters() if p.requires_grad]
    selected = [p for group in optimizer.param_groups for p in group['params']]
    if not params or len(selected) != len(params) or set(selected) != set(params):
        raise ValueError('optimizer must select exactly the trainable model parameters')
    total = 0.
    episodes = steps = tokens = 0
    optimizer.zero_grad(set_to_none=True)
    try:
        with torch.enable_grad():
            for path in paths:
                if path.parent.name != 'train' or json.loads((path / 'meta.json').read_text()).get('split') != 'train':
                    raise ValueError('expected an audited train recording')
                policy = Policy(processor, model, context=context, max_new_tokens=max_output,
                                short_type=short_type, image_tokens=image_tokens)
                before = steps
                for batch, target in _examples(policy, read_steps(path)):
                    loss = _loss(model, batch, target)
                    if not torch.isfinite(loss):
                        raise FloatingPointError('non-finite Gemma loss')
                    loss.backward()
                    total += loss.item()
                    tokens += len(target)
                    steps += 1
                    del loss, batch
                if steps == before:
                    raise ValueError('empty recording')
                episodes += 1
        if not tokens:
            raise ValueError('empty batch')
        for p in params:
            if p.grad is None or not torch.isfinite(p.grad).all():
                raise FloatingPointError('missing or non-finite Gemma gradient')
            p.grad.div_(tokens)
        optimizer.step()
    except BaseException:
        optimizer.zero_grad(set_to_none=True)
        raise
    return dict(episodes=episodes, steps=steps, tokens=tokens, loss=total/tokens)
