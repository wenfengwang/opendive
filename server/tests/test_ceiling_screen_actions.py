from hashlib import sha256

import numpy as np
import pytest
from PIL import Image

from ceiling import commands, focus_probe, qwen_omni, screen_actions as screen
from native_data.episode import parse
from test_ceiling_focus_adapters import VISUAL, adapter, gemma_lab, local, omni_lab


SIZE = (1280, 720)
TEXT = 'type "  Example 2, 中英-一鿿，  好。 "'
HISTORY = ('click 0,1000', 'double 300,27', 'rclick 1000,0', 'move 500,250', 'scroll -1000',
           TEXT, 'press pageup', 'hotkey ctrl+shift+left')
KEYS = 'tab enter escape space left right up down home end pageup pagedown'.split()
COMBOS = ('ctrl+z ctrl+shift+z ctrl+a ctrl+f ctrl+b ctrl+i ctrl+u shift+left shift+right shift+up '
          'shift+down shift+home shift+end ctrl+shift+left ctrl+shift+right').split()


def test_exact_protocol_and_lossless_parser():
    assert set(screen._PRESS) == set(KEYS) and set(screen._HOTKEY) == set(COMBOS)
    prompt = screen.instruction(())
    assert all(key in prompt for key in KEYS + COMBOS)
    for line in (*HISTORY, 'scroll 1', 'scroll 1000', 'type "a"', 'type "' + '中' * 64 + '"', 'finish',
                 *('press ' + key for key in KEYS), *('hotkey ' + combo for combo in COMBOS)):
        assert screen.representable(line)
        assert screen._ACTIONS.decode(line)['line'] == line
        assert screen._ACTIONS.valid_history((line,)) == (line != 'finish')
        command = parse(line, SIZE)
        verb, _, arg = line.partition(' ')
        if verb == 'type':
            assert command == {'type': 'computer.text', 'text': arg[1:-1]}
        elif verb == 'press':
            assert command == {'type': 'computer.press', 'key': arg}
        elif verb == 'hotkey':
            assert command == {'type': 'computer.hotkey', 'keys': arg.split('+')}
        elif verb == 'scroll':
            assert command == {'type': 'computer.scroll', 'dy': int(arg), 'dx': 0}
        elif verb == 'finish':
            assert command == {'type': 'computer.finish'}
    assert parse(HISTORY[0], SIZE) == {'type': 'computer.click', 'at': [0, 720], 'button': 'left'}
    assert parse(HISTORY[1], SIZE) == {'type': 'computer.click', 'at': [384, 19], 'button': 'left', 'count': 2}
    assert parse(HISTORY[2], SIZE) == {'type': 'computer.click', 'at': [1280, 0], 'button': 'right'}
    assert parse(HISTORY[3], SIZE) == {'type': 'computer.move', 'x': {'absolute': 640}, 'y': {'absolute': 180}}


@pytest.mark.parametrize('line', [
    'click 0,1001', 'click １２,3', 'click "menu"', 'double -1,0', 'rclick 01,2', 'move 1, 2', 'move 2.0,3',
    'scroll 0', 'scroll +1', 'scroll 1,0', 'scroll -1001', 'scroll 01', 'tripleClick 1,2', 'drag 3,4', 'release',
    'keydown shift', 'press shift', 'press ctrl+c', 'press esc', 'press return', 'press delete', 'press f4',
    'press ENTER', 'hotkey ctrl+c', 'hotkey ctrl+v', 'hotkey ctrl+x', 'hotkey ctrl+insert', 'hotkey shift+insert',
    'hotkey ctrl+shift+v', 'hotkey alt+tab', 'hotkey ctrl+tab', 'hotkey ctrl+alt+t', 'hotkey win+r',
    'hotkey cmd+space', 'hotkey ctrl+o', 'hotkey ctrl+s', 'hotkey ctrl+w', 'hotkey ctrl+alt+delete',
    'hotkey ctrl++a', 'hotkey control+a', 'hotkey shift+ctrl+left', 'hotkey ctrl+A', 'hotkey ctrl+a+z',
    'type ""', 'type "   "', 'type "--"', 'type "' + 'z' * 65 + '"', 'type "x"suffix', 'type "x', 'type x',
    'type "a\\nb"', 'type "a\x00b"', 'type "a\tb"', 'type "a\rb"', 'type "a\nb"', 'type "a\u202eb"',
    'type "a\u200db"', 'type "Ａ"', 'type "a/../b"', 'type "C:\\test"', 'type "file.py"', 'type "~/x"',
    'type "<|im_end|>"', 'type "{{request}}"', 'type "$(x)"', 'type "x"type "y"', 'click 0,0\nfinish',
    'refuse\npress tab', 'finish\n' + TEXT, 'hotkey ctrl+a; press enter', 'say "yes"', 'wait 1', '<wait>',
])
def test_forbidden_as_output_and_as_history(line):
    assert not screen.representable(line) and not screen._ACTIONS.valid_history((line,))
    assert screen._ACTIONS.decode(line)['line'] is None


def test_cannot_load_as_cli_adapter_or_change_old_contracts(tmp_path):
    assert not getattr(screen.factory, 'audio', False)
    with pytest.raises(TypeError):
        screen.factory(tmp_path)
    with pytest.raises(ValueError, match='adapter'):
        screen.factory(model=tmp_path, adapter='ui_mate_factory')
    for line in ('press enter', 'double 1,2', 'hotkey ctrl+f', TEXT):
        assert commands.decode(line)['line'] is None and focus_probe.decode(line)['line'] is None
    assert commands.decode('scroll -1')['line'] == 'scroll -1' and focus_probe.decode('scroll -1')['unsupported']
    assert commands.decode('type "x"')['unsupported'] and focus_probe.decode('type "x"')['line'] == 'type "x"'


@pytest.fixture
def propose(adapter, tmp_path):
    name = 'visual_models' if adapter.name in VISUAL else {'gemma': 'gemma_av', 'omni': 'qwen_omni',
                                                         'minicpm': 'minicpm'}[adapter.name]
    return screen.factory(model=tmp_path, adapter=name)


def test_native_generation_prompt_and_metadata(adapter, propose):
    for i, (line, history) in enumerate([('hotkey ctrl+f', ()), (TEXT, HISTORY), ('press tab', (TEXT,)), ('finish', ())]):
        image = Image.new('RGB', SIZE, (i, 0, 0))
        image.filename = image.info['target'] = 'not an input'
        request = f'检查第{i}项'
        adapter.emit(line, None)
        result = propose(image=image, request=request, history=history)
        actual, prompt = adapter.inputs()
        assert actual is not image and not actual.info and not getattr(actual, 'filename', '')
        assert actual.tobytes() == image.tobytes() and prompt == screen.instruction(history) + request
        assert result['protocol'] == 'screen_actions' and result['proposal'] == line and 'line' not in result
        assert result['raw'] == '\n' + line and 'private' not in str(result)
        assert 0 < result['new_tokens'] <= result['max_new_tokens'] <= 4096 and not result['truncated']
        assert len(result['generation_sha256']) == 64 and result.get('audio_samples', 0) == 0
        if adapter.name in VISUAL:
            assert result['config_for'] == adapter.name and result['action'] == line.split()[0]
            assert result['image_grid_thw'] == [1, 44, 80] and result['enable_thinking']
            assert len(result['prompt_sha256']) == 64
            assert result.get('reasoning_effort') == ('medium' if '3.8' in adapter.name else None)
        elif adapter.name == 'gemma':
            assert result['enable_thinking'] and result['thinking_tokens'] == 3
        elif adapter.name == 'omni':
            assert result['revision'] == qwen_omni._REVISION and result['audio_f32le_sha256'] is None
            assert result['rgb_sha256'] == sha256(actual.tobytes()).hexdigest()
        else:
            assert result['enable_thinking'] and result['tts_separator'] and result['use_tts_template']
            assert len(result['template_sha256']) == 64 and not result['do_sample'] and result['num_beams'] == 1
        assert adapter.generate.call_count == i + 1


def test_no_model_input_substitution_or_proposal_salvage(adapter, propose):
    args = dict(image=Image.new('RGB', SIZE), request='go', history=HISTORY)
    for bad in (dict(request='  '), dict(request=np.zeros(640, np.float32)), dict(image=Image.new('L', SIZE)),
                dict(image=Image.new('RGB', (2, 1))), dict(history=list(HISTORY)), dict(history=('finish',)),
                dict(history=('hotkey ctrl+v',)), dict(history=(TEXT + '\nfinish',)), dict(history=(None,))):
        with pytest.raises(ValueError):
            propose(**(args | bad))
    adapter.generate.assert_not_called()
    failures = [(TEXT, 'cut'), (TEXT, 'control'), ('refuse', None), ('failure', None), ('hotkey alt+tab', None),
                ('press tab\nfinish', None), ('refuse\n' + TEXT, None), ('<think>again</think>' + TEXT, None)]
    for i, (line, fault) in enumerate(failures, 1):
        adapter.emit(line, fault)
        result = propose(**args)
        assert result['protocol'] == 'screen_actions' and result['proposal'] is None and 'line' not in result
        assert adapter.generate.call_count == i
        if fault == 'cut':
            assert result['truncated'] and not result['raw']
        if fault == 'control':
            assert result['boundary_error'] or result['unsupported']
        if line in ('refuse', 'failure'):
            assert result['refusal' if line == 'refuse' else 'failure']


@pytest.mark.parametrize('override', [dict(line=None), dict(truncated=True), dict(refusal=True), dict(failure=True),
                                     dict(unsupported=True), dict(boundary_error='invalid_special_token')])
def test_valid_looking_raw_is_not_an_authorized_proposal(monkeypatch, tmp_path, override):
    def load(model, actions):
        return lambda **_: dict(actions.decode(TEXT), truncated=False, new_tokens=5, max_new_tokens=4096) | override

    monkeypatch.setitem(screen._LOAD, 'gemma_av', load)
    propose = screen.factory(model=tmp_path, adapter='gemma_av')
    result = propose(image=Image.new('RGB', SIZE), request='go', history=())
    assert result['proposal'] is None and 'line' not in result


def test_command_parser_cannot_silently_change_text(adapter, propose, monkeypatch):
    monkeypatch.setattr(screen, 'parse', lambda *_: {'type': 'computer.text', 'text': 'changed'})
    assert not screen.representable(TEXT)
    image = Image.new('RGB', SIZE)
    with pytest.raises(ValueError, match='executed'):
        propose(image=image, request='go', history=(TEXT,))
    adapter.generate.assert_not_called()
    adapter.emit(TEXT, None)
    with pytest.raises(ValueError, match='proposal'):
        propose(image=image, request='go', history=())
    adapter.generate.assert_called_once()
