"""Probe the visual performance ceiling with complete text requests in the lab only.
Do not use with speech, production services or formal evaluations.

Add server/tools to PYTHONPATH and use the same text adapter for all five visual snapshots:
    --arm text --adapter ceiling.visual_models:factory --model "$MODEL" --model-version "$REV"
For Tencent only, you can also run :ui_mate_factory. Report its results separately: it borrows
only the single-call format from Tencent/UI-Mate@1cb9e1e44ce856e23b593992b02efbd489943fcb.
It does not reproduce the official prompt, history, sampling, executor or scores. Never count
finish as proof of task success.

Offline runs require one BF16-capable CUDA GPU, torch, torchvision, accelerate and Transformers
(API checked against 5.8.0). Use only original, read-only safetensors snapshots. Set REV to the
full revision in PINS. The config digest identifies the configuration, not the weights. The
caller must independently verify the snapshot.

The unified prompt must prefill <think> without a system message.
Only Qwen3.8 explicitly sets medium to omit the extra instruction added by the default xhigh.
The adapter checks the rendered template character for character. prompt_sha256 hashes the
prompt before image placeholder expansion. The separate Tencent adapter adds a system message
specifying the output format.

Each step sees only the current original screenshot, the full request and previously executed
canonical actions. The processor aligns the image to multiples of 32 (1280x704). Coordinates are
normalized over the entire image; do not rescale them again for height. Greedy decoding produces
at most 4096 new tokens including the end token. Equal limits or prompts do not imply equal
reasoning effort. inference_ms measures only synchronized generation. raw contains the verbatim
final answer after a single, non-nested thinking block, including leading and trailing whitespace
but excluding reasoning, template prefill and the end token. On truncation or boundary errors,
raw is empty and no action is dispatched. For the full generation, only the token sequence digest
(generation_sha256), length and generation status are recorded.
"""

import hashlib
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import numpy as np
from PIL import Image

from . import commands


class _Pin(NamedTuple):
    revision: str
    config_sha256: str
    reasoning_effort: str | None = None


ADAPTER = 'ceiling.visual_models:factory'
UI_MATE_ADAPTER = 'ceiling.visual_models:ui_mate_factory'
_UI_MATE_NAME = 'tencent/UI-Mate-27B'
PINS = {
    'Qwen/Qwen3.5-4B': _Pin('851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a',
                            'ddc63e1c717afa86c865bb5e01313d89d72bb53b97ad4a8a03ba8510c0621670'),
    'Qwen/Qwen3.5-9B': _Pin('c202236235762e1c871ad0ccb60c8ee5ba337b9a',
                            'd0883072e01861ed0b2d47be3c16c36a8e81c224c7ffaa310c6558fb3f932b05'),
    'Qwen/Qwen3.8-27B': _Pin('37561816e66b5b9153b1b64c10968c18c1e6f4a0',
                             '191e0af232104ed8b65258cf3fb2b842e288008baca7633c11b82a1ac7203aab', 'medium'),
    'Qwen/Qwen3.6-27B': _Pin('1cda14dd71a3f47115850eb790f416f165da1cb5',
                             '69db4eb7196bc8190813231b3018ca05d8c2e3abc7b1af19d55c157af44a9d9c'),
    _UI_MATE_NAME: _Pin('3ade2378fc84032d5017c1a9c93c4eaa77d65e57',
                        'f6e4547010fc79dd7815939657317abcbf09f71ae83bb0fdb7acaadad97e927f'),
}
_CONFIGS = {pin.config_sha256: name for name, pin in PINS.items()}
_LIMIT = 4096
_EOS = {248046: 'im_end', 248044: 'endoftext'}
_UI_MATE = """Act on the current screenshot for the complete request. History contains only executed
OpenDive actions, oldest first: click X,Y on a 0..1000 grid from top left to bottom right,
or scroll DY in pixels (positive down, negative up). Only indicate success when the task is done.
After thinking, output <action>one brief imperative</action> followed by exactly one
<tool_call><function=computer_use><parameter=action>NAME</parameter>...</function></tool_call>.
Replace ... with the required parameters in the same tag format. No other output.
left_click: coordinate [x,y] on a 0..999 integer grid from top left to bottom right.
scroll: direction vertical and pixels (nonzero integer, positive UP, negative DOWN, magnitude
at most 1000). Note the opposite sign and different grid from OpenDive history.
finished: status success or failure. call_user: text. wait: time. No other actions available."""

_POINT = re.compile(r'\[\s*(0|[1-9][0-9]{0,2})\s*,\s*(0|[1-9][0-9]{0,2})\s*\]', re.ASCII)
_CALL = re.compile(
    r'<action>([^<>]+)</action>\s*<tool_call>\s*<function=computer_use>'
    r'(.*?)</function>\s*</tool_call>', re.ASCII | re.DOTALL,
)
_PARAM = re.compile(r'<parameter=([a-z_]+)>([^<>]*)</parameter>\s*', re.ASCII)


def _category(result: dict, final: str, grammar: re.Pattern) -> str:
    if result['line']:
        return result['line'].split()[0]
    if result['refusal']:
        return 'refusal'
    if result['failure']:
        return 'failure'
    if result['unsupported']:
        verb = final.split()[0].lower()
        return verb if verb in ('ask', 'wait') else 'unsupported'
    if sum(bool(grammar.fullmatch(s.strip())) for s in re.split(r'[;\r\n]', final)) > 1:
        return 'multiple'
    return 'invalid'


def _ui_mate(text: str) -> tuple[str, str | None]:
    if text.lower() in ('refuse', 'refusal'):
        return 'refusal', None
    if text.count('<tool_call>') > 1:
        return 'multiple', None
    call = _CALL.fullmatch(text)
    if not call or len(call[1].strip().splitlines()) != 1:
        return 'invalid', None
    params = {}
    body = call[2].strip()
    pos = 0
    while pos < len(body):
        match = _PARAM.match(body, pos)
        if not match or match[1] in params or not match[2].strip():
            return 'invalid', None
        params[match[1]] = match[2].strip()
        pos = match.end()
    action = params.pop('action', None)
    if action == 'left_click' and params.keys() == {'coordinate'}:
        point = _POINT.fullmatch(params['coordinate'])
        if point:
            x, y = (round(int(v) * 1000 / 999) for v in point.groups())
            return 'click', f'click {x},{y}'
    elif action == 'scroll' and params.keys() == {'direction', 'pixels'}:
        if params['direction'] == 'horizontal':
            return 'unsupported', None
        if params['direction'] == 'vertical' and commands.LINE.fullmatch('scroll ' + params['pixels']):
            return 'scroll', f"scroll {-int(params['pixels'])}"
    elif action == 'finished' and params.keys() == {'status'}:
        if params['status'] == 'success':
            return 'finish', 'finish'
        if params['status'] == 'failure':
            return 'failure', None
    elif action == 'call_user':
        return 'ask', None
    elif action == 'wait':
        return 'wait', None
    elif action and action not in ('left_click', 'scroll', 'finished'):
        return 'unsupported', None
    return 'invalid', None


def _result(tokenizer, ids: list[int], ui_mate: bool, *, actions=commands.DESKTOP) -> dict:
    stop = _EOS.get(ids[-1]) if ids else None
    stats = dict(new_tokens=len(ids), max_new_tokens=_LIMIT, generation_sha256=commands.generation_sha256(ids),
                 stop_reason=stop, truncated=False)
    empty = dict(raw='', line=None, unsupported=False, refusal=False, failure=False, boundary_error=None)
    if not stop or len(ids) > _LIMIT:
        stats.update(stop_reason='length' if len(ids) >= _LIMIT else 'missing_eos', truncated=True)
        return dict(empty, action='truncated', **stats)
    if any(i in _EOS for i in ids[:-1]):
        return dict(empty, action='invalid', boundary_error='embedded_eos', **stats)
    text = tokenizer.decode(ids[:-1], skip_special_tokens=False, clean_up_tokenization_spaces=False)
    if '<|im_end|>' in text or '<|endoftext|>' in text:
        return dict(empty, action='invalid', boundary_error='embedded_eos', **stats)
    result = actions.decode(text, prefilled=True)
    if result['boundary_error']:
        return dict(empty, action='invalid', boundary_error=result['boundary_error'], **stats)
    final = result['raw'].strip()
    if ui_mate:
        action, line = _ui_mate(final)
        result.update(line=line, unsupported=action in ('ask', 'wait', 'unsupported'),
                      refusal=action == 'refusal', failure=action == 'failure')
    else:
        action = _category(result, final, actions.grammar)
    return dict(result, action=action, **stats)


def _prompt(processor, request: str, history: tuple[str, ...], ui_mate: bool, options: dict, actions) -> str:
    if ui_mate:
        prior = '\n'.join(history) or '(none)'
        text = f'Previously executed OpenDive actions:\n{prior}\nUser request: ' + request
        messages = [{'role': 'system', 'content': _UI_MATE}]
    else:
        text = actions.instruction(history) + request
        messages = []
    messages.append({'role': 'user', 'content': [{'type': 'image'}, {'type': 'text', 'text': text}]})
    prompt = processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=False,
                                           enable_thinking=True, **options)
    system = f'<|im_start|>system\n{_UI_MATE}<|im_end|>\n' if ui_mate else ''
    expected = (system + '<|im_start|>user\n<|vision_start|><|image_pad|><|vision_end|>'
                + text.rstrip() + '<|im_end|>\n<|im_start|>assistant\n<think>\n')
    if prompt != expected:
        raise ValueError('Unexpected rendered prompt; check template, system instructions and thinking prefix')
    return prompt


def config_for(directory: Path, *, ui_mate: bool) -> str:
    digest = hashlib.sha256((directory / 'config.json').read_bytes()).hexdigest()
    name = _CONFIGS.get(digest)
    if not name or (ui_mate and name != _UI_MATE_NAME):
        raise ValueError('Expected a pinned local visual configuration for this protocol')
    return name


def _load(model: Path, ui_mate: bool, *, actions=commands.DESKTOP) -> Callable:
    directory = model.resolve(strict=True)
    name = config_for(directory, ui_mate=ui_mate)

    import torch
    from transformers import AutoProcessor, Qwen3_5ForConditionalGeneration

    local = dict(local_files_only=True, trust_remote_code=False)
    processor = AutoProcessor.from_pretrained(directory, **local)
    net = Qwen3_5ForConditionalGeneration.from_pretrained(
        directory, **local, dtype=torch.bfloat16, use_safetensors=True, device_map={'': 'cuda:0'},
    ).eval()
    effort = PINS[name].reasoning_effort
    options = {'reasoning_effort': effort} if effort else {}

    def policy(*, image: Image.Image, request: str | np.ndarray, history: tuple[str, ...]) -> dict:
        if not isinstance(request, str) or not request.strip():
            raise ValueError('Expected a complete text request; audio is not supported')
        if not isinstance(image, Image.Image) or image.mode != 'RGB' or image.size != (1280, 720):
            raise ValueError('Expected one 1280x720 RGB screenshot')
        if not actions.valid_history(history):
            allowed = 'click/type' if actions is commands.FOCUS else 'click/scroll'
            raise ValueError(f'Expected only previously executed canonical {allowed} actions')
        if actions is commands.FOCUS:
            image = Image.frombytes('RGB', image.size, image.tobytes())
        prompt = _prompt(processor, request, history, ui_mate, options, actions)
        inputs = processor(text=[prompt], images=[image], return_tensors='pt', truncation=False)
        grid = inputs['image_grid_thw'].tolist()
        if grid != [[1, 44, 80]] or 'mm_token_type_ids' not in inputs:
            raise ValueError('Unexpected visual grid or missing multimodal token types')
        inputs = inputs.to(net.device)
        with torch.inference_mode():
            torch.cuda.synchronize(net.device)
            start = time.perf_counter()
            output = net.generate(**inputs, max_new_tokens=_LIMIT, do_sample=False, num_beams=1,
                                  eos_token_id=list(_EOS), pad_token_id=248044, forced_eos_token_id=None)
            torch.cuda.synchronize(net.device)
            elapsed = (time.perf_counter() - start) * 1000
        ids = output[0, inputs['input_ids'].shape[1]:].tolist()
        return dict(_result(processor.tokenizer, ids, ui_mate, actions=actions), inference_ms=elapsed,
                    protocol='ui_mate_single' if ui_mate else 'unified', config_for=name,
                    prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(), enable_thinking=True,
                    image_grid_thw=grid[0], input_tokens=inputs['input_ids'].shape[1], **options)

    return policy


def factory(model: Path) -> Callable:
    return _load(model, ui_mate=False)


def focus_factory(*, model: Path) -> Callable:
    return _load(model, ui_mate=False, actions=commands.FOCUS)


def ui_mate_factory(model: Path) -> Callable:
    return _load(model, ui_mate=True)
