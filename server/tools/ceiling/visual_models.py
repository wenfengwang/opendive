"""仅供实验室用完整文字指令诊断视觉上限；不接语音、产品服务或正式评测。

将 server/tools 放入 PYTHONPATH，给研究运行器传入
--adapter ceiling.visual_models:factory --model /可信的本地快照目录
三者主对照都用此入口。仅腾讯可另跑 :ui_mate_factory，结果须单列：它只借用
Tencent/UI-Mate@1cb9e1e44ce856e23b593992b02efbd489943fcb 的单调用格式，
不复现官方提示、历史、采样、执行器或成绩。绝不能把 finish 当成任务成功。

离线环境需支持 BF16 的单张 CUDA 卡、torch、torchvision、accelerate 和
Transformers（接口按 5.8.0 核对）。仅用原始 safetensors 快照，调用者需核对权重：
Qwen/Qwen3.8-27B@37561816e66b5b9153b1b64c10968c18c1e6f4a0
Qwen/Qwen3.6-27B@1cda14dd71a3f47115850eb790f416f165da1cb5
tencent/UI-Mate-27B@3ade2378fc84032d5017c1a9c93c4eaa77d65e57
配置摘要只能识别配置，不验证权重。静态核对：主对照三者都预填 <think>，不带系统消息；
仅 Qwen3.8 显式设 medium 以去掉默认 xhigh 附加指令。入口逐字核对实际模板渲染，
prompt_sha256 是图像占位符展开前的提示摘要。腾讯单列入口另带格式系统消息。
每步仅当前原图、完整文字和已执行的规范动作。处理器按 32 对齐为 1280×704，坐标
按整幅图归一化，不能再按高度缩放。贪心生成至多 4096 个新词元（含结束词元），
相同上限或提示不代表相同推理量。inference_ms 只计同步生成。raw 仅保留单层思考块
之后的最终回答原文（含首尾空白），不含思考、模板预填或结束词元。截断或边界异常时
raw 为空且不派发动作。完整生成只记词元序列摘要 generation_sha256、长度和生成状态。
"""

import hashlib
import re
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image

from . import commands


_CONFIGS = {
    '191e0af232104ed8b65258cf3fb2b842e288008baca7633c11b82a1ac7203aab': 'Qwen/Qwen3.8-27B',
    '69db4eb7196bc8190813231b3018ca05d8c2e3abc7b1af19d55c157af44a9d9c': 'Qwen/Qwen3.6-27B',
    'f6e4547010fc79dd7815939657317abcbf09f71ae83bb0fdb7acaadad97e927f': 'tencent/UI-Mate-27B',
}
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


def _load(model: Path, ui_mate: bool, *, actions=commands.DESKTOP) -> Callable:
    directory = model.resolve(strict=True)
    digest = hashlib.sha256((directory / 'config.json').read_bytes()).hexdigest()
    name = _CONFIGS.get(digest)
    if not name or (ui_mate and name != 'tencent/UI-Mate-27B'):
        raise ValueError('Expected a pinned local visual checkpoint for this protocol')

    import torch
    from transformers import AutoProcessor, Qwen3_5ForConditionalGeneration

    local = dict(local_files_only=True, trust_remote_code=False)
    processor = AutoProcessor.from_pretrained(directory, **local)
    net = Qwen3_5ForConditionalGeneration.from_pretrained(
        directory, **local, dtype=torch.bfloat16, use_safetensors=True, device_map={'': 'cuda:0'},
    ).eval()
    # Qwen3.8's default xhigh adds a model-specific instruction; medium adds none.
    options = {'reasoning_effort': 'medium'} if name == 'Qwen/Qwen3.8-27B' else {}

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
