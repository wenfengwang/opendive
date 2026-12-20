import asyncio
import json
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from PIL import Image

from ceiling import pairs
from ceiling.__main__ import summarize
from ceiling.cases import cases
from ceiling.commands import decode
from ceiling.inputs import LOCK
from ceiling.loop import episode
from closed_loop.tasks import Obs
from native_data.capture import digest
from native_data.episode import dump

LEFT, RIGHT = Path('private-left'), Path('private-right')
SUITE = cases()
SHA = 'a' * 64


class Memory:
    def __truediv__(self, name):
        return self

    def write_text(self, text):
        self.row = json.loads(text)


class Desk:
    size = (1280, 720)
    mode = 'RGB'

    def __init__(self, case):
        self.state = dict(key=case.page.key, ready=True, clicks=[], pressed=[], sort={}, values=case.page.init.copy(),
                          submits={}, modal=None, removed=[], early=0)
        if case.page.family == 'nursery':
            self.state['values'] = dict(area='area0', z0s0=False, z0s1=False, mode='m0')
        else:
            self.state['sort'] = {'list': None}
        self.keys = ['h2', 'c0', 'c1', 'c2', 'c3', 'm1', 'm2', 'save', 'ok', 'back']
        self.rects = {k: (128*i - 10, 62, 128*i + 10, 82) for i, k in enumerate(self.keys, 1)}

    def save(self, out):
        pass

    def copy(self):
        return self

    def tobytes(self):
        return str(len(self.state['clicks'])).encode()

    async def observe(self):
        return Obs(deepcopy(self.state), self.rects), self

    async def execute(self, cmd):
        key = self.keys[round(cmd['at'][0] / 128) - 1]
        state = self.state
        state['clicks'].append(dict(id=key))
        if key == 'h2':
            state['sort']['list'] = '2'
        elif key == 'save':
            state['modal'] = 'confirm'
        elif key == 'ok':
            state['modal'] = None
            state['pressed'].append('save')
            state['submits']['save'] = state['values'].copy()
        elif key == 'back':
            state['modal'] = None
        elif key.startswith('m'):
            state['values']['mode'] = key
        else:
            state['values'][key] = not state['values'][key]
        return dict(status='succeeded')


def _batch(left):
    model = 'Qwen/Qwen3.6-27B' if left else 'tencent/UI-Mate-27B'
    version = '1cda14dd71a3f47115850eb790f416f165da1cb5' if left else '3ade2378fc84032d5017c1a9c93c4eaa77d65e57'
    a = ['h2', 'c0', 'm2', 'save', 'ok']
    b = ['h2', 'c1', 'c3', 'm1', 'save', 'ok']
    plans = ({0: ['h2', 'c3', 'c3', *a[1:]], 6: b, 1: a + ['save', 'ok'], 7: ['h2'] * 24,
              2: ['h2', 'c2', 'c3', 'm2', 'save', 'ok'], 8: ['m1', 'h2', 'c0', 'c1', 'save', 'ok'], 12: ['c2']}
             if left else {0: a, 6: [*b[:3], 'save', 'ok', *b[3:]], 1: a + ['save', 'back'], 7: ['h2'] * 18 + b})
    rows = {}
    for i, c in enumerate(SUITE):
        desk, memory = Desk(c), Memory()
        commands = [f'click {100 * (desk.keys.index(k) + 1)},{101 if i == 6 else 100}' for k in plans.get(i, [])]
        commands.append('private answer' if i == 3 else 'finish')

        def policy(*, history, **kwargs):
            truncated = not left and i == 3
            return dict(decode('' if truncated else commands[len(history)]), new_tokens=3, max_new_tokens=4096,
                        truncated=truncated, protocol='unified', config_for=model, enable_thinking=True,
                        image_grid_thw=[1, 44, 80], prompt_sha256=SHA, generation_sha256=SHA)

        asyncio.run(episode(c, desk, policy, c.task.utterance, memory))
        rows[c.task.id] = memory.row
    options = dict(arm='text', audio=None, preset_index_sha256=None, adapter='ceiling.visual_models:factory',
                   model='/private-checkpoint', model_version=version, gpu_use='exclusive', reserve_voice=['private'], recorded=[])
    run = dict(complete=True, active=None, started=1, ended=2, commit='private-commit', gpu='private-device',
               renderer=[dict(pid=12345)], options=options, audio_supported=False,
               inputs=dict(suite=LOCK, exclude=SHA, recorded=[], pilot=dict(episodes=2, sha256=SHA)),
               tasks={c.task.id: c.task.utterance for c in reversed(SUITE)}, peak_allocated_bytes=dict.fromkeys(rows, 0),
               versions=dict(python='3', torch='2', transformers='5'), summary=summarize(list(rows.values())))
    return run, rows


@pytest.fixture(scope='module')
def original():
    return {LEFT: _batch(True), RIGHT: _batch(False)}


@pytest.fixture
def batches(original, monkeypatch):
    data = deepcopy(original)

    def read(root, name, task=None):
        run, rows = data[root]
        if name == 'run.json' and task is None:
            return json.dumps(run).encode()
        assert name == 'episode.json' and task in {c.task.id for c in SUITE}
        return dump(rows[task]).encode()

    monkeypatch.setattr(pairs, '_read', read)
    monkeypatch.setattr(pairs, '_image', lambda root, task: digest(b'0'))
    return data


def test_grouping_by_locked_id_not_order_and_real_end_states(batches):
    report = pairs.compare(LEFT, RIGHT)
    full, single, dual = report['full'], report['single'], report['dual_targets']
    assert full['all'] == dict(both=1, left_only=3, right_only=2, neither=6)
    assert full['same_screen'] == dict(full['all'], incomparable=0)
    assert full['by_language']['en']['all']['left_only'] == 3
    assert full['by_language']['zh']['all']['right_only'] == 2
    assert single['all'] == dict(both=0, left_only=1, right_only=0, neither=5)
    assert single['left']['calls'] == 6 and single['left']['actions'] == 1
    assert dual['all'] == dict(both=0, left_only=2, right_only=1, neither=3)
    assert len(dual['pairs']) == 6 and sum(p['shared_sort_goal'] for p in dual['pairs']) == 4
    first = dual['pairs'][0]
    assert first['left']['first'] == first['right']['first'] == 'shared_sort'
    assert not first['left']['same_command'] and first['left']['both_done'] and not first['right']['both_done']
    assert dual['left']['both_done']['n'] == dual['right']['both_done']['n'] == 6
    assert dual['pairs'][2]['left']['first'] == 'different_controls'
    assert dual['pairs'][3]['left']['first'] == 'no_action_on_one_or_both'
    rev = pairs.compare(RIGHT, LEFT)
    assert rev['full']['all']['left_only'] == 2 and rev['dual_targets']['left'] == dual['right']


@pytest.mark.parametrize('index,change', [
    (13, lambda s: s.update(modal='confirm')), (13, lambda s: s['values'].pop('c2')),
    (13, lambda s: s['values'].update(c0=True)), (13, lambda s: s['clicks'].append(dict(id='save'))),
    (13, lambda s: s['sort'].update(list='2')), (13, lambda s: s['values'].update(mode='m1')),
    (17, lambda s: s['values'].pop('z0s0')), (17, lambda s: s['values'].update(area='area1')),
    (17, lambda s: s['values'].update(z1s0=False)),
])
def test_identical_unreset_starts_do_not_prove_comparability(batches, index, change):
    case = SUITE[index]
    for run, rows in batches.values():
        initial = rows[case.task.id]['initial']
        change(initial['state'])
        initial['progress'] = case.progress(Obs(initial['state'], initial['rects']))
        run['summary'] = summarize(list(rows.values()))
    with pytest.raises(pairs.InvalidBatch, match='initial page state was not reset'):
        pairs.compare(LEFT, RIGHT)


def test_first_control_needs_one_new_click(batches):
    rows = [batches[LEFT][1][SUITE[i].task.id] for i in (0, 6)]
    stale = rows[0]['steps'][0]['actual']
    rows[0]['initial']['state']['clicks'] = [stale]
    assert pairs._first(rows, set()) == ('unknown_target', False)
    rows[0]['initial']['state']['clicks'] = []
    rows[0]['steps'][0]['after']['state']['clicks'].append(stale)
    assert pairs._first(rows, set()) == ('unknown_target', False)


def test_wrong_repeat_recovery_active_stop_and_limits(batches):
    report = pairs.compare(LEFT, RIGHT)
    left, right = report['full']['left'], report['full']['right']
    assert left['success']['n'] == right['success']['n'] == 12
    assert left['duplicate_submit']['k'] == right['duplicate_submit']['k'] == right['wrong_submit']['k'] == 1
    assert left['first_error']['repaired_and_success']['k'] == 1
    assert left['after_first_done']['lost_final']['k'] == 1 and right['after_first_done']['acted']['k'] == 1
    assert right['after_first_done']['immediate_finish']['k'] == 1
    assert right['stop']['truncated'] == right['stop']['step_limit'] == left['stop']['parse_error'] == 1
    assert left['calls'] == left['actions'] + 11 and right['calls'] == right['actions'] + 11
    first, second = report['dual_targets']['pairs'][:2]
    assert {'first_error_repaired', 'immediate_finish'} == set(first['left']['targets'][0]['events'])
    bad = first['right']['targets'][1]
    assert not bad['success'] and {'duplicate_submit', 'wrong_submit'} <= set(bad['events'])
    assert 'acted_after_done' in second['left']['targets'][0]['events']
    assert second['right']['targets'][1] == dict(success=True, stop='step_limit', calls=24, actions=24, events=[])
    assert second['left']['targets'][1] == dict(success=False, stop='step_limit', calls=24, actions=24, events=[])


def test_pixels_state_layout_and_absent_image_do_not_change_denominators(batches, monkeypatch):
    rows = batches[RIGHT][1]
    rows[SUITE[0].task.id]['initial']['rgb_sha256'] = digest(b'1')
    rows[SUITE[1].task.id]['initial']['state']['scroll'] = 10
    rows[SUITE[2].task.id]['initial']['rects']['h2'][0] += 1
    rows[SUITE[4].task.id]['initial']['rgb_sha256'] = SHA
    images = {SUITE[0].task.id: digest(b'1'), SUITE[3].task.id: None}
    monkeypatch.setattr(pairs, '_image', lambda root, task: images.get(task, digest(b'0')) if root == RIGHT else digest(b'0'))
    report = pairs.compare(LEFT, RIGHT)
    full, dual = report['full'], report['dual_targets']
    assert full['all'] == dict(both=1, left_only=3, right_only=2, neither=6)
    assert full['mismatches'] == dict(pixels=1, state=1, rects=1, missing_image=1, unverified_rgb=1)
    assert full['same_screen']['incomparable'] == dual['same_screen']['incomparable'] == 5
    assert full['same_screen']['both'] == 0 and sum(full['same_screen'].values()) == 12
    assert dual['left']['first']['incomparable'] == 0 and dual['right']['first']['incomparable'] == 5
    assert dual['right']['both_done']['k'] == 1 and dual['right']['same_screen_both_done']['k'] == 0
    assert dual['right']['same_screen_both_done']['n'] == 6


@pytest.mark.parametrize('field', ['missing_single', 'duplicate', 'wrong_task', 'summary', 'complete', 'suite', 'same_model',
                                   'gpu_use', 'gpu', 'commit', 'exclude', 'audio', 'live', 'speech', 'version', 'xml', 'protocol',
                                   'config', 'thinking', 'raw_xml', 'execution', 'progress', 'outcome', 'snapshot', 'success', 'input'])
def test_rejects_partial_inconsistent_or_mixed_batches(batches, field):
    run, rows = batches[RIGHT]
    opts = run['options']
    row = rows[SUITE[0].task.id]
    step = row['steps'][0]
    if field == 'missing_single':
        del rows[SUITE[-1].task.id]
    elif field == 'duplicate':
        rows[SUITE[1].task.id] = row
    elif field == 'wrong_task':
        run['tasks'][row['task']] = 'private answer'
    elif field == 'summary':
        run['summary']['full']['success']['k'] += 1
    elif field == 'complete':
        run['complete'] = False
    elif field == 'suite':
        run['inputs']['suite'] = SHA
    elif field == 'same_model':
        batches[RIGHT] = batches[LEFT]
    elif field == 'gpu_use':
        opts['gpu_use'] = 'shared'
    elif field in ('gpu', 'commit'):
        run[field] = 'different'
    elif field == 'exclude':
        run['inputs']['exclude'] = 'b' * 64
    elif field in ('audio', 'live'):
        opts['arm'] = field
    elif field == 'speech':
        run['inputs']['speech'] = {}
    elif field == 'version':
        opts['model_version'] = 'private-branch'
    elif field == 'xml':
        opts['adapter'] = 'ceiling.visual_models:ui_mate_factory'
    elif field == 'protocol':
        row['steps'][-1]['output']['protocol'] = 'ui_mate_single'
    elif field == 'config':
        step['output']['config_for'] = 'Qwen/Qwen3.6-27B'
    elif field == 'thinking':
        step['output']['enable_thinking'] = False
    elif field == 'raw_xml':
        step['output']['raw'] = '<tool_call>private</tool_call>'
    elif field == 'execution':
        step['execution']['status'] = 'failed'
    elif field == 'progress':
        step['after']['progress']['done'] = True
    elif field == 'outcome':
        row['outcome']['first_done_step'] = None
    elif field == 'snapshot':
        row['steps'][-2]['after']['state']['submits']['save']['mode'] = 'm0'
    elif field == 'success':
        failed = rows[SUITE[5].task.id]
        failed.update(success=True, stop='finish')
    elif field == 'input':
        step['input'] = '../private'
    with pytest.raises(pairs.InvalidBatch) as error:
        pairs.compare(LEFT, RIGHT)
    assert 'private' not in str(error.value)


@pytest.mark.parametrize('version', [pairs.base.REVISION, pairs.OMNI_REVISION, '43c9d014b231474fa7212dbb48a762566c2b255d',
                                     '37561816e66b5b9153b1b64c10968c18c1e6f4a0'])
def test_other_pinned_candidates_and_rejected_calls(batches, version):
    run, rows = batches[RIGHT]
    model, adapter = pairs._MODELS[version]
    run['options'].update(adapter=adapter, model_version=version)
    run['audio_supported'] = adapter != pairs._VISUAL
    run['versions']['transformers'] = 'other private environment'
    for row in rows.values():
        view = row['initial']
        for step in row['steps']:
            out = step['output']
            if adapter == pairs._VISUAL:
                out.update(config_for=model, reasoning_effort='medium')
                continue
            for key in ('config_for', 'protocol', 'prompt_sha256', 'image_grid_thw'):
                del out[key]
            if adapter == pairs._MINI:
                out.update(use_tts_template=True, do_sample=False, num_beams=1, template_sha256=SHA, max_new_tokens=2048)
            elif adapter == pairs._OMNI:
                del out['enable_thinking']
                out.update(revision=version, audio_samples=0, audio_f32le_sha256=None, rgb_sha256=view['rgb_sha256'])
            else:
                out.update(thinking_tokens=1)
            view = step.get('after')
    if adapter in (pairs._OMNI, pairs._GEMMA):
        rejected = rows[SUITE[3].task.id]
        out = dict(decode(''), new_tokens=0, max_new_tokens=4096, truncated=True, unsupported=True, stop_reason='context_limit')
        if adapter == pairs._GEMMA:
            out['enable_thinking'] = True
        else:
            out['generation_sha256'] = SHA
        rejected['steps'][0]['output'] = out
        rejected['new_tokens'] = 0
        run['summary'] = summarize(list(rows.values()))
    report = pairs.compare(LEFT, RIGHT)
    assert report['models']['right'] == model and report['software_differences'] == ['transformers']
    assert report['full']['right']['stop']['truncated'] == 1
    assert 'private' not in dump(report)


def test_qwen35_pair_checks_each_step_against_its_declared_revision(batches):
    candidates = {
        LEFT: ('Qwen/Qwen3.5-4B', '851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a'),
        RIGHT: ('Qwen/Qwen3.5-9B', 'c202236235762e1c871ad0ccb60c8ee5ba337b9a'),
    }
    for side, (name, revision) in candidates.items():
        run, rows = batches[side]
        run['options']['model_version'] = revision
        for row in rows.values():
            for step in row['steps']:
                step['output']['config_for'] = name
    report = pairs.compare(LEFT, RIGHT)
    assert report['models'] == dict(left=candidates[LEFT][0], right=candidates[RIGHT][0])
    assert report['full']['n'] == 12 and report['single']['n'] == 6
    last = batches[RIGHT][1][SUITE[-1].task.id]['steps'][-1]['output']
    last['reasoning_effort'] = 'medium'
    with pytest.raises(pairs.InvalidBatch, match='visual settings mismatch'):
        pairs.compare(LEFT, RIGHT)
    del last['reasoning_effort']
    last['config_for'] = candidates[LEFT][0]
    with pytest.raises(pairs.InvalidBatch, match='protocol mismatch at this step'):
        pairs.compare(LEFT, RIGHT)


def test_only_shared_history_requires_identical_visual_prompt(batches):
    row = batches[RIGHT][1][SUITE[0].task.id]
    row['steps'][2]['output']['prompt_sha256'] = 'b' * 64
    assert pairs.compare(LEFT, RIGHT)['full']['n'] == 12
    row['steps'][1]['output']['prompt_sha256'] = 'b' * 64
    with pytest.raises(pairs.InvalidBatch, match='visual prompt digest mismatch'):
        pairs.compare(LEFT, RIGHT)


def test_same_start_within_each_candidate_but_not_between(batches, monkeypatch):
    for c in (SUITE[0], SUITE[6]):
        batches[RIGHT][1][c.task.id]['initial']['rgb_sha256'] = digest(b'1')
    monkeypatch.setattr(pairs, '_image', lambda root, task: batches[root][1][task]['initial']['rgb_sha256'])
    report = pairs.compare(LEFT, RIGHT)
    dual = report['dual_targets']
    assert report['full']['same_screen']['incomparable'] == 2 and dual['same_screen']['incomparable'] == 1
    assert dual['pairs'][0]['same_task_mismatches'] == [['pixels'], ['pixels']]
    assert dual['pairs'][0]['left']['first'] == dual['pairs'][0]['right']['first'] == 'shared_sort'


def test_cli_sanitized_success_and_duplicate_json_failure(batches, monkeypatch, capsys):
    pairs.main([str(LEFT), str(RIGHT)])
    output = capsys.readouterr().out
    assert json.loads(output)['full']['n'] == 12
    for secret in ['private', 'click ', '00.png', SHA, digest(b'0'), LOCK, *[c.task.id for c in SUITE], *[c.task.utterance for c in SUITE]]:
        assert secret not in output
    monkeypatch.setattr(pairs, '_read', lambda *_: b'{"private":true,"private":false}')
    with pytest.raises(SystemExit):
        pairs.main([str(LEFT), str(RIGHT)])
    result = capsys.readouterr()
    assert not result.out and 'private' not in result.err and 'duplicate JSON field' in result.err


def test_initial_png_requires_rgb_size_and_raw_pixel_digest(monkeypatch):
    for mode, size, valid in [('RGB', (1280, 720), True), ('RGB', (720, 1280), False), ('RGBA', (1280, 720), False)]:
        image, data = Image.new(mode, size), BytesIO()
        image.save(data, format='PNG')
        monkeypatch.setattr(pairs, '_read', lambda *_: data.getvalue())
        assert pairs._image(LEFT, 'task') == (digest(image.tobytes()) if valid else None)


def test_disk_round_trip_uses_only_expected_files(original):
    image, png = Image.new('RGB', (1280, 720)), BytesIO()
    image.save(png, format='PNG')
    rgb = digest(image.tobytes())
    with TemporaryDirectory() as tmp:
        for name, (run, rows) in deepcopy(original).items():
            root = Path(tmp) / name
            root.mkdir()
            (root / 'run.json').write_text(dump(run))
            for key, row in rows.items():
                out = root / key
                out.mkdir()
                row['initial']['rgb_sha256'] = rgb
                (out / 'episode.json').write_text(dump(row))
                if key != SUITE[0].task.id or name == RIGHT:
                    (out / '00.png').write_bytes(png.getvalue())
        report = pairs.compare(Path(tmp) / LEFT, Path(tmp) / RIGHT)
    assert report['full']['mismatches'] == {'missing_image': 1}
    assert report['full']['all']['both'] == 1 and report['full']['same_screen']['both'] == 0
    assert report['dual_targets']['same_screen']['incomparable'] == 1


def test_reader_never_follows_record_links(tmp_path):
    (tmp_path / 'source').write_bytes(b'{}')
    (tmp_path / 'run.json').symlink_to(tmp_path / 'source')
    (tmp_path / 'task').symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(OSError):
        pairs._read(tmp_path, 'run.json')
    with pytest.raises(OSError):
        pairs._read(tmp_path, 'source', 'task')
