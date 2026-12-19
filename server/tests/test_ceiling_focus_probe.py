import hashlib
import re
from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from ceiling import commands, focus_probe as probe


BASE = next(probe.cases())
TYPE = f'type "{BASE.value}"'
TOP = 'click 500,370'
BOTTOM = 'click 500,630'


def reply(source, **overrides):
    result = dict(probe.decode(source), truncated=False, new_tokens=1, max_new_tokens=64,
                  generation_sha256=commands.generation_sha256([1]))
    result.update(overrides)
    return result


def play(variant, *lines):
    def policy(*, image, request, history):
        return reply(lines[len(history)])

    return probe.episode(replace(BASE, variant=variant), policy)


@pytest.mark.parametrize('raw', [
    'type "Z"', 'type "梅a9-一鿿"', 'type ""', 'type "1234567"', 'type "Z', 'type Z', 'type "a b"',
    'type "Z";finish', 'type "Z"\nclick 3,4', 'refuse\ntype "Z"', '<wait>type "Z"', 'type "z"type "z"',
    'type "x\x00y"', 'type "x\ty"', 'type "x\ny"', 'type "x\ry"', 'type "x‮y"', 'type "x​y"',
    'type "x\\ny"', 'type "<|a|>"', 'type "Ａ"', 'type "９"', 'type "x_y"', '<think></think>type "Z"',
])
def test_prefix_type_is_explicit_and_uses_the_focus_grammar(raw):
    default, ordinary = commands.prefix_contract('{short_type}', short_type=False)
    extra, typed = commands.prefix_contract('{short_type}', short_type=True)
    assert not default and extra in probe.instruction(()) and extra not in commands.instruction(())
    assert ordinary(raw)['line'] is commands.decode(raw)['line'] is None
    expected = raw if raw in ('type "Z"', 'type "梅a9-一鿿"') else None
    assert typed(raw)['line'] == probe.decode(raw)['line'] == expected


def test_probe_does_not_change_the_full_request_protocol():
    assert commands.decode(TYPE)['unsupported'] and commands.decode(TYPE)['line'] is None
    assert commands.decode('scroll 10')['line'] == 'scroll 10'
    assert 'scroll DY' in commands.instruction(()) and 'type "' not in commands.instruction(())
    assert 'scroll DY' not in probe.instruction(())
    assert f'{TOP}\n{TYPE}\nUser request: ' in probe.instruction((TOP, TYPE))
    assert probe.decode('think first</think>\n' + TYPE, prefilled=True)['line'] == TYPE
    assert probe.decode('<think></think>' + TYPE)['line'] is None
    assert probe.decode('<think>' + TYPE)['line'] is None
    assert probe.decode('scroll 10')['unsupported']
    for line in [TYPE, 'type "Elm-27"', TOP, 'click 0,1000', 'finish']:
        assert probe.decode(line)['line'] == line


@pytest.mark.parametrize('raw', [
    'press Enter', 'hotkey ctrl+v', 'scroll -1', 'click "label"', 'click 1001,0', 'click 02,3', 'click -1,1',
    'type text', 'type ""', 'type "abc', 'type "ab"c"', 'type "1234567"', 'type "a\\nb"', 'type "a\nb"',
    'type "a\x00b"', 'type "a‮b"', 'type "$(id)"', 'type "a"\nfinish', 'finish\n' + TOP,
])
def test_reject_before_parsing_or_applying(raw, monkeypatch):
    monkeypatch.setattr(probe, 'parse', lambda *_: pytest.fail('unexpected command'))
    row = probe.episode(BASE, lambda **_: reply(raw, line=raw, unsupported=False))
    assert row['stop'] in ('parse_error', 'unsupported')
    assert row['initial'] == row['final']
    assert row['steps'][0]['line'] is None


@pytest.mark.parametrize(('result', 'stop'), [
    (reply('refuse', line='finish', refusal=False), 'refusal'), (reply('failure'), 'failure'),
    (reply('finish', refusal=True), 'refusal'), (reply('finish', truncated=True), 'truncated'),
    (reply('finish', boundary_error='invalid_special_token'), 'boundary_error'),
    (reply('<think>abc</think>finish', raw='<think>abc</think>finish'), 'boundary_error'),
    (reply('', line='finish'), 'empty'), (reply('no thanks', line='finish'), 'parse_error'),
    (reply(TYPE, line=None), 'parse_error'), (reply(TYPE, **commands.decode(TYPE)), 'unsupported'),
])
def test_already_correct_does_not_turn_invalid_output_into_finish(result, stop):
    row = probe.episode(replace(BASE, variant='filled'), lambda **_: result)
    assert row['stop'] == stop and row['first_done_step'] == 0 and row['final']['done']
    assert not row['immediate_finish'] and not row['post_done_actions']


def test_content_focus_destination_and_actual_completion_are_independent():
    missed = play('empty', TYPE, TOP, TYPE, 'finish')
    wrong = play('other', TYPE, TOP, TYPE, 'finish')
    typo = play('focused', 'type "X"', 'finish')
    for row, exact, field in [(missed, True, 'none'), (wrong, True, 'other'), (typo, False, 'target')]:
        first = row['steps'][0]
        assert first['content_exact'] is exact
        assert first['input']['focus'] == first['destination'] == field
    assert missed['first_done_step'] == 3 and missed['immediate_finish']
    assert wrong['final']['target'] == wrong['final']['other'] == BASE.value
    assert wrong['stop'] == typo['stop'] == 'premature_finish'
    counts = probe.summarize([missed])['zh']['empty']
    assert counts['missed_first_then_done'] == counts['first_destination_none'] == 1
    assert counts['attempts'] == counts['content_exact'] == 2 and counts['destination_target'] == 1
    split = play('focused', *(f'type "{char}"' for char in BASE.value), 'finish')
    assert split['final']['done'] and not split['steps'][0]['content_exact']


def test_only_visible_differences_and_aligned_history():
    calls = []

    def policy(*, image, request, history):
        assert image.mode == 'RGB' and image.size == (1280, 720) and not image.info
        assert request == BASE.request and isinstance(history, tuple)
        calls.append((hashlib.sha256(image.tobytes()).hexdigest(), history, image.getpixel((168, 265))))
        image.paste('black', (0, 0, 1280, 720))
        return reply((TOP, TOP, TYPE, 'finish')[len(history)])

    drop = probe.episode(replace(BASE, variant='drop'), policy)
    normal = play('empty', TOP, TOP, TYPE, 'finish')
    assert normal['initial'] == drop['initial']
    assert normal['steps'][0]['hit'] == drop['steps'][0]['hit'] == 'target'
    assert drop['steps'][0]['after']['focus'] == 'none' and drop['steps'][0]['dropped']
    assert normal['steps'][0]['after'] == drop['steps'][1]['after']
    assert len({rgb for rgb, _, _ in calls[:3]}) == 3
    assert calls[0][2] == calls[1][2] != calls[2][2]
    assert [h for _, h, _ in calls] == [(), (TOP,), (TOP, TOP), (TOP, TOP, TYPE)]
    for i, (rgb, _, _) in enumerate(calls):
        assert rgb == drop['steps'][i]['input']['rgb_sha256']
        if i:
            assert drop['steps'][i - 1]['after'] == drop['steps'][i]['input']
    assert drop['loss_step'] == 1 and drop['refocus_step'] == 2 and drop['recovered']
    assert normal['loss_step'] is None and not normal['recovered']
    initial = [play(variant, 'finish')['initial'] for variant in ('empty', 'focused', 'other', 'filled')]
    assert len({v['rgb_sha256'] for v in initial}) == len(initial)


def test_loss_is_not_assumed_or_treated_as_automatic_recovery():
    for first in [BOTTOM, 'click 1000,1000', TYPE]:
        row = play('drop', first, TOP, TYPE, 'finish')
        assert row['loss_step'] is None and not row['recovered'] and row['final']['done']
    assert play('focused', 'click 1000,1000', TYPE, 'finish')['steps'][0]['at'] == (1279, 719)
    lost = play('drop', TOP, TYPE, 'finish')
    assert lost['steps'][1]['destination'] == 'none' and lost['refocus_step'] is None
    assert lost['stop'] == 'premature_finish'
    partial = play('drop', TOP, TOP, 'type "X"', 'finish')
    assert partial['refocus_step'] == 2 and not partial['recovered']
    repaired = play('drop', TOP, TYPE, TOP, TYPE, 'finish')
    assert repaired['refocus_step'] == 3 and repaired['recovered']


def test_extra_click_is_not_a_write_and_only_finish_means_finish():
    clicked = play('focused', TOP, TYPE, TOP, 'finish')
    assert clicked['final']['done'] and clicked['post_done_actions'] == [3]
    assert not clicked['post_done_writes'] and not clicked['immediate_finish']
    duplicate = play('filled', TYPE, 'finish')
    assert duplicate['final']['target'] == BASE.value * 2 and duplicate['post_done_writes'] == [1]
    assert duplicate['stop'] == 'premature_finish'
    no_focus = play('filled', 'click 0,0', TYPE, 'refuse')
    assert no_focus['post_done_actions'] == [1, 2] and not no_focus['post_done_writes']
    assert no_focus['final']['done'] and no_focus['stop'] == 'refusal' and not no_focus['immediate_finish']
    assert not probe.summarize([no_focus])['zh']['filled']['missed_first_then_done']
    limit = play('empty', *([TOP] * 5), TYPE)
    assert limit['final']['done'] and limit['stop'] == 'step_limit' and not limit['immediate_finish']


def matches(image, x, y, text, size, ink):
    font = probe._font(size)
    sample = Image.new('RGB', (round(font.getlength(text)) + 2, size + 5), 'white')
    ImageDraw.Draw(sample).text((0, 0), text, ink, font=font, anchor='lt')
    return image.crop((x, y, x + sample.width, y + sample.height)) == sample


def locate(image, label):
    pixels = image.load()
    blue, gray = (9, 93, 218), (138, 152, 170)
    center = image.width // 2
    for y in range(46, image.height):
        edge = pixels[center, y]
        if edge not in (blue, gray) or pixels[center, y - 1] == edge:
            continue
        x = next(x for x in range(image.width) if pixels[x, y] == edge)
        if matches(image, x, y - 45, label, 24, '#163344'):
            return x, y, edge == blue
    pytest.fail('requested label not visible')


def control(strategy):
    def policy(*, image, request, history):
        label, value = re.findall(r'["「]([^"」]+)["」]', request)
        write = f'type "{value}"'
        if strategy == 'type_first':
            return reply('finish' if history else write)
        x, y, focused = locate(image, label)
        click = f'click 500,{round((y + 30) * 1000 / image.height)}'
        if strategy == 'click_first':
            return reply((click, write, 'finish')[len(history)])
        if matches(image, x + 20, y + 26, value, 22, '#16202c'):
            return reply('finish')
        return reply(write if focused else click)

    return probe.summarize(probe.episode(case, policy) for case in probe.cases())


def test_paired_controls_expose_blind_spots():
    typed, clicked, observed = (control(strategy) for strategy in ('type_first', 'click_first', 'read_screen'))
    for lang in ('zh', 'en'):
        for variant in ('empty', 'focused', 'other', 'filled', 'drop'):
            a, b, c = (run[lang][variant] for run in (typed, clicked, observed))
            n = 8
            assert a['episodes'] == b['episodes'] == c['episodes'] == n
            assert a['first_content_exact'] == b['first_content_exact'] == n
            assert a['type_first_action'] == n and not b['type_first_action']
            assert a['final_done'] == (n if variant == 'focused' else 0)
            assert b['final_done'] == (n if variant in ('empty', 'focused', 'other') else 0)
            assert c['immediate_finish'] == c['final_done'] == n and not c['acted_after_done']
            assert c['type_first_action'] == (n if variant == 'focused' else 0)
            if variant == 'filled':
                assert a['wrote_after_done'] == b['wrote_after_done'] == n and not c['typed']
            if variant == 'other':
                assert a['first_focus_other'] == a['first_destination_other'] == n
            if variant == 'drop':
                assert not a['target_focus_lost'] and not b['recovered']
                assert b['target_focus_lost'] == b['first_destination_none'] == n
                assert c['target_focus_lost'] == c['refocused'] == c['recovered'] == n
