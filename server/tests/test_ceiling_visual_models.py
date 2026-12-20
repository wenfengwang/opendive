import hashlib
import json
import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, call

import numpy as np
from PIL import Image
import pytest

from ceiling import commands, visual_models as visual
from ceiling.__main__ import arguments


class Tokenizer:
    @staticmethod
    def decode(ids, *, skip_special_tokens, clean_up_tokenization_spaces):
        assert not skip_special_tokens and not clean_up_tokenization_spaces
        return ''.join(map(chr, ids))


def result(final, *, ui=False, eos=248046, prefix='prior candidate: click 3,4\n</think>\n\n'):
    raw = prefix + final
    ids = list(map(ord, raw)) + ([] if eos is None else [eos])
    out = visual._result(Tokenizer(), ids, ui)
    assert out['new_tokens'] == len(ids) and out['max_new_tokens'] == 4096
    assert out['generation_sha256'] == hashlib.sha256(json.dumps(ids, separators=(',', ':')).encode()).hexdigest()
    assert 'prior candidate' not in json.dumps(out) and json.loads(json.dumps(out)) == out
    if out['truncated'] or out['boundary_error']:
        assert out['raw'] == '' and out['line'] is None
    else:
        assert out['raw'] == raw.partition('</think>')[2]
    return out


@pytest.mark.parametrize('line', ['click 0,1000', 'click 1000,0', 'scroll 1', 'scroll -1000', 'finish'])
def test_one_complete_action(line):
    out = result(line + '\n', eos=248044)
    assert out['line'] == line and out['action'] == line.split()[0]
    assert out['stop_reason'] == 'endoftext' and not out['truncated']
    assert not (out['refusal'] or out['failure'] or out['unsupported'])


@pytest.mark.parametrize('text', [
    'click 1001,0', 'click 1,-1', 'click 1.0,2', 'click 01,2', 'click １,2', 'click 1, 2',
    'scroll -0', 'scroll 0', 'scroll +1', 'scroll 001', 'scroll 1001', 'scroll -1001', 'scroll 1,2',
    'finish?', 'Explanation\nfinish', 'finish\ntext', '```\nclick 0,0\n```', '', 'finish<|im_end|>',
    'finish\x00', '<think>ignored</think>finish', 'finished', 'pyautogui.click(5,7)',
])
def test_no_salvage(text):
    out = result(text)
    assert out['line'] is None and out['action'] == 'invalid'


@pytest.mark.parametrize('text,action', [
    ('ask 哪一个？', 'ask'), ('wait', 'wait'), ('press enter', 'unsupported'), ('refuse', 'refusal'),
    ('failure', 'failure'), ('click 1,2\nfinish', 'multiple'), ('scroll -50; click 2,3', 'multiple'),
])
def test_no_action_flags(text, action):
    out = result(text)
    assert out['line'] is None and out['action'] == action
    assert out['unsupported'] == (action in ('ask', 'wait', 'unsupported'))
    assert out['refusal'] == (action == 'refusal') and out['failure'] == (action == 'failure')


def tool(action, **kwargs):
    params = ''.join(f'<parameter={k}>\n{v}\n</parameter>\n' for k, v in dict(action=action, **kwargs).items())
    return ('<action>\nTake the next step.\n</action>\n<tool_call>\n<function=computer_use>\n'
            + params + '</function>\n</tool_call>')


@pytest.mark.parametrize('text,line', [
    (tool('left_click', coordinate='[0, 999]'), 'click 0,1000'),
    (tool('left_click', coordinate='[499,500]'), 'click 499,501'),
    (tool('scroll', direction='vertical', pixels='-1000'), 'scroll 1000'),
    (tool('scroll', direction='vertical', pixels='25'), 'scroll -25'),
    (tool('finished', status='success'), 'finish'),
])
def test_ui_mate_is_separate_and_uses_its_own_grid_and_sign(text, line):
    assert result(text, ui=True)['line'] == line
    assert result(text)['line'] is None
    assert result(line, ui=True)['line'] is None
    assert result(text, ui=True, eos=None)['line'] is None


_DONE = tool('finished', status='success')


@pytest.mark.parametrize('ui,final', [(False, 'finish'), (True, _DONE)])
@pytest.mark.parametrize('prefix,error', [
    ('', 'malformed_thinking'), ('secret', 'malformed_thinking'),
    ('secret<think>other</think>', 'malformed_thinking'), ('secret</think></think>', 'malformed_thinking'),
    ('secret</think><think>other</think>', 'malformed_thinking'), ('secret</THINK>', 'malformed_thinking'),
    ('secret</think><think attr=x>', 'malformed_thinking'), ('\n</think>', 'empty_thinking'),
    ('secret' + chr(248044) + '</think>', 'embedded_eos'), ('secret</think><|im_end|>', 'embedded_eos'),
])
def test_bad_thinking_boundary_never_exposes_text_or_action(ui, final, prefix, error):
    out = result(final, prefix=prefix, ui=ui)
    assert out['boundary_error'] == error and out['action'] == 'invalid'
    assert 'secret' not in json.dumps(out) and not out['truncated']


@pytest.mark.parametrize('ui,final', [(False, 'finish'), (True, _DONE)])
def test_only_final_text_and_exact_budget_termination(ui, final):
    assert result('   ', ui=ui)['boundary_error'] == 'missing_final'
    out = result('  ' + final + '\n ', ui=ui)
    assert out['raw'] == '\n\n  ' + final + '\n ' and out['line'] == 'finish'
    short = result(final, ui=ui, eos=None)
    assert short['truncated'] and short['stop_reason'] == 'missing_eos'
    prefix = 'x' * (4096 - len('</think>' + final)) + '</think>'
    cut = result(final, prefix=prefix, ui=ui, eos=None)
    assert cut['truncated'] and cut['stop_reason'] == 'length' and cut['new_tokens'] == 4096
    exact = result(final, prefix=prefix[1:], ui=ui)
    assert not exact['truncated'] and exact['line'] == 'finish' and exact['new_tokens'] == 4096
    assert exact['raw'] == final and exact['stop_reason'] == 'im_end'
    assert exact['generation_sha256'] != cut['generation_sha256']


@pytest.mark.parametrize('ui', [True, False])
def test_unterminated_generation_is_not_decoded(ui):
    tokenizer = Mock()
    for ids in ([], list(map(ord, 'secret')), list(map(ord, 'secret</think>finish')), [1] * 4096):
        out = visual._result(tokenizer, ids, ui)
        assert out['truncated'] and out['raw'] == '' and out['line'] is None
        assert out['new_tokens'] == len(ids)
    tokenizer.decode.assert_not_called()


@pytest.mark.parametrize('text,action', [
    (tool('call_user', text='Confirm?'), 'ask'), (tool('wait', time='2'), 'wait'),
    (tool('finished', status='failure'), 'failure'), ('refuse', 'refusal'),
    (tool('scroll', direction='horizontal', pixels='4'), 'unsupported'),
    (tool('right_click', coordinate='[1,2]'), 'unsupported'),
    (tool('type', text='__import__("os")'), 'unsupported'), (_DONE + _DONE, 'multiple'),
])
def test_ui_mate_never_promotes_non_actions_to_finish(text, action):
    out = result(text, ui=True)
    assert out['action'] == action and out['line'] is None
    assert out['failure'] == (action == 'failure') and out['refusal'] == (action == 'refusal')
    assert out['unsupported'] == (action in ('ask', 'wait', 'unsupported'))


@pytest.mark.parametrize('text', [
    '<action>Done</action>', _DONE.split('</action>')[1], _DONE.replace('computer_use', 'other'),
    _DONE.replace('status', 'action'), _DONE.replace('success', 'ok'), _DONE + '\nfinish',
    _DONE.replace('</function>', '<parameter=status>failure</parameter></function>'),
    _DONE.replace('</parameter>', '</parameter>ignored'), _DONE.replace('Take the next step.', 'x\ny'),
    tool('finished'), tool('finished', status='success', text='also click'), tool('left_click'),
    tool('scroll', pixels=1), tool('scroll', pixels=0, direction='vertical'),
    tool('scroll', pixels='1.5', direction='vertical'), tool('scroll', pixels=-1001, direction='vertical'),
    *(tool('left_click', coordinate=p) for p in ('[-1,0]', '[0,1000]', '[2,3,4]', '[01,2]', '[1,true]',
                                                  '[1.0,2]', '1,2', '[0,0]; finish', '[1,2]\n[3,4]')),
])
def test_ui_mate_rejects_ambiguous_or_malformed_calls(text):
    out = result(text, ui=True)
    assert out['line'] is None and out['action'] == 'invalid'


class Batch(dict):
    def to(self, device):
        assert device == 'cuda:0'
        return self


def rendered(messages, **kwargs):
    def body(content):
        if isinstance(content, str):
            return content
        return ''.join(item.get('text', '<|vision_start|><|image_pad|><|vision_end|>') for item in content)

    turns = [f"<|im_start|>{m['role']}\n{body(m['content']).strip()}<|im_end|>\n" for m in messages]
    return ''.join(turns) + '<|im_start|>assistant\n<think>\n'


@pytest.fixture
def local(monkeypatch, tmp_path):
    batch = Batch(input_ids=np.array([[9, 8]]), image_grid_thw=np.array([[1, 44, 80]]),
                  mm_token_type_ids=np.array([[0, 1]]), pixel_values=np.array([1]))
    processor = Mock(return_value=batch, tokenizer=Tokenizer())
    processor.apply_chat_template.side_effect = rendered
    net = Mock(device='cuda:0')
    net.eval.return_value = net
    net.generate.return_value = np.array([[9, 8, *map(ord, 'secret</think>\nfinish'), 248046]])
    lib = SimpleNamespace(AutoProcessor=Mock(), Qwen3_5ForConditionalGeneration=Mock())
    lib.AutoProcessor.from_pretrained.return_value = processor
    lib.Qwen3_5ForConditionalGeneration.from_pretrained.return_value = net
    torch = SimpleNamespace(bfloat16='bf16', inference_mode=nullcontext, cuda=Mock())
    monkeypatch.setitem(sys.modules, 'torch', torch)
    monkeypatch.setitem(sys.modules, 'transformers', lib)
    (tmp_path / 'config.json').write_bytes(b'test')
    digest = hashlib.sha256(b'test').hexdigest()
    monkeypatch.setitem(visual._CONFIGS, digest, 'tencent/UI-Mate-27B')
    return SimpleNamespace(path=tmp_path, digest=digest, lib=lib, torch=torch, net=net, batch=batch,
                           processor=processor, image=Image.new('RGB', (1280, 720)))


@pytest.mark.parametrize('name', visual.PINS)
def test_local_only_common_inputs_and_generation(local, name):
    assert visual._CONFIGS[visual.PINS[name].config_sha256] == name
    visual._CONFIGS[local.digest] = name
    policy = visual.factory(local.path)
    local.lib.AutoProcessor.from_pretrained.assert_called_once_with(local.path, local_files_only=True,
                                                                   trust_remote_code=False)
    local.lib.Qwen3_5ForConditionalGeneration.from_pretrained.assert_called_once_with(
        local.path, local_files_only=True, trust_remote_code=False, use_safetensors=True,
        dtype='bf16', device_map={'': 'cuda:0'})
    history = ('scroll -170', 'click 2,3')
    request = '请看这里\n再看那里。'
    out = policy(image=local.image, request=request, history=history)
    messages, = local.processor.apply_chat_template.call_args.args
    assert messages == [{'role': 'user', 'content': [{'type': 'image'},
                         {'type': 'text', 'text': commands.instruction(history) + request}]}]
    options = local.processor.apply_chat_template.call_args.kwargs
    assert options['enable_thinking'] and options['add_generation_prompt'] and not options['tokenize']
    assert options.get('reasoning_effort') == ('medium' if '3.8' in name else None)
    prompt = rendered(messages)
    assert out['enable_thinking'] and out['prompt_sha256'] == hashlib.sha256(prompt.encode()).hexdigest()
    local.processor.assert_called_once_with(text=[prompt], images=[local.image], return_tensors='pt', truncation=False)
    local.net.generate.assert_called_once_with(**local.batch, max_new_tokens=4096, do_sample=False,
                                              num_beams=1, eos_token_id=[248046, 248044],
                                              pad_token_id=248044, forced_eos_token_id=None)
    assert local.torch.cuda.synchronize.call_args_list == [call('cuda:0')] * 2
    assert out['protocol'] == 'unified' and out['config_for'] == name and out['stop_reason'] == 'im_end'
    assert out['raw'] == '\nfinish' and out['line'] == 'finish' and out['input_tokens'] == 2
    assert out['inference_ms'] >= 0 and out['image_grid_thw'] == [1, 44, 80]
    assert 'secret' not in json.dumps(out)
    assert out['generation_sha256'] == commands.generation_sha256(local.net.generate.return_value[0, 2:])


def test_ui_mate_factory_has_distinct_prompt_and_no_memory(local):
    policy = visual.ui_mate_factory(local.path)
    local.net.generate.return_value = np.array([[9, 8, *map(ord, 'secret</think>' + _DONE), 248046]])
    for history in [('scroll 400',), ()]:
        out = policy(image=local.image, request='完成', history=history)
        assert out['protocol'] == 'ui_mate_single' and out['line'] == 'finish'
        assert out['raw'] == _DONE and 'secret' not in json.dumps(out)
        system, user = local.processor.apply_chat_template.call_args.args[0]
        assert 'computer_use' in system['content'] and 'positive UP' in system['content']
        text = user['content'][1]['text']
        assert text.endswith('User request: 完成') and ('scroll 400' in text) == bool(history)


def test_text_runner_requires_the_revision_for_the_local_config(local):
    args = ['--arm', 'text', '--exclude', 'index', '--pilot', 'pilot', '--out', 'results',
            '--gpu-use', 'shared', '--model', str(local.path), '--model-version']
    unified = ['--adapter', 'ceiling.visual_models:factory']
    xml = ['--adapter', 'ceiling.visual_models:ui_mate_factory']
    rev4 = visual.PINS['Qwen/Qwen3.5-4B'].revision
    rev9 = visual.PINS['Qwen/Qwen3.5-9B'].revision
    tencent = visual.PINS['tencent/UI-Mate-27B'].revision
    assert arguments([*args, tencent, *xml]).model_version == tencent
    visual._CONFIGS[local.digest] = 'Qwen/Qwen3.5-9B'
    assert arguments([*args, rev9, *unified]).model_version == rev9
    for invalid in ([rev4, *unified], [rev9[:8], *unified], [rev9, *xml], [tencent, *xml]):
        with pytest.raises(SystemExit):
            arguments([*args, *invalid])
    (local.path / 'config.json').write_bytes(b'{}')
    with pytest.raises(SystemExit):
        arguments([*args, rev9, *unified])
    local.lib.AutoProcessor.from_pretrained.assert_not_called()


@pytest.mark.parametrize('options', [
    ['--arm', 'text'],
    ['--arm', 'text', '--adapter', 'ceiling.gemma_av:factory'],
    ['--arm', 'audio', '--audio', 'clips'],
    ['--arm', 'audio', '--audio', 'clips', '--adapter', 'ceiling.visual_models:factory'],
    ['--arm', 'live', '--audio', 'clips'],
])
def test_matching_visual_revision_requires_an_explicit_visual_text_adapter(local, options):
    name = 'Qwen/Qwen3.5-9B'
    visual._CONFIGS[local.digest] = name
    with pytest.raises(SystemExit):
        arguments(['--exclude', 'index', '--pilot', 'pilot', '--out', 'results', '--gpu-use', 'shared',
                   '--model', str(local.path), '--model-version', visual.PINS[name].revision, *options])


def test_nonvisual_runs_and_preflight_skip_visual_config_checks(tmp_path, monkeypatch):
    check = Mock()
    monkeypatch.setattr(visual, 'config_for', check)
    common = ['--exclude', 'index', '--pilot', 'pilot', '--model', str(tmp_path), '--model-version']
    for arm in ('check', 'preflight'):
        assert arguments([*common, visual.PINS['Qwen/Qwen3.5-9B'].revision, '--arm', arm]).arm == arm
    run = [*common, 'custom-revision', '--out', 'results', '--gpu-use', 'shared']
    assert arguments([*run, '--arm', 'text']).adapter == 'ceiling.minicpm:factory'
    for arm in ('text', 'audio'):
        audio = ['--audio', 'clips'] if arm == 'audio' else []
        assert arguments([*run, '--arm', arm, *audio, '--adapter', 'custom:factory']).adapter == 'custom:factory'
    assert arguments([*run, '--arm', 'live', '--audio', 'clips']).adapter is None
    check.assert_not_called()


def test_factory_fails_closed_before_model_load(local):
    visual._CONFIGS[local.digest] = 'Qwen/Qwen3.6-27B'
    with pytest.raises(ValueError):
        visual.ui_mate_factory(local.path)
    with pytest.raises(FileNotFoundError):
        visual.factory(local.path / 'missing')
    (local.path / 'config.json').write_bytes(b'{}')
    with pytest.raises(ValueError):
        visual.factory(local.path)
    local.lib.AutoProcessor.from_pretrained.assert_not_called()


def test_no_audio_history_injection_or_wrong_frame(local):
    policy = visual.factory(local.path)
    for bad in [dict(request=np.ones(2)), dict(request=' '), dict(image=Image.new('RGB', (1, 1))),
                dict(image=Image.new('L', (1280, 720))), dict(history=['click 1,2']),
                dict(history=('finish',)), dict(history=('scroll 0',)), dict(history=('click 1,2\nfinish',))]:
        with pytest.raises(ValueError):
            policy(**dict(dict(image=local.image, request='请求', history=()), **bad))
    local.processor.assert_not_called()
    local.batch['image_grid_thw'] = np.array([[1, 46, 80]])
    with pytest.raises(ValueError, match='grid'):
        policy(image=local.image, request='请求', history=())
    local.net.generate.assert_not_called()


@pytest.mark.parametrize('name', visual.PINS)
@pytest.mark.parametrize('extra', [True, False])
def test_template_drift_fails_before_generation(local, extra, name):
    visual._CONFIGS[local.digest] = name

    def changed(*args, **kwargs):
        prompt = rendered(*args, **kwargs)
        if extra:
            return '<|im_start|>system\nextra<|im_end|>\n' + prompt
        return prompt + '\n</think>\n\n'

    local.processor.apply_chat_template.side_effect = changed
    with pytest.raises(ValueError, match='rendered prompt'):
        visual.factory(local.path)(image=local.image, request='请求', history=())
    local.net.generate.assert_not_called()
