import json
import sys
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import native_head_replay as replay
from native_action_data import episodes
from native_head_replay_stats import metrics
from sd_server.native.layout import WAIT
from test_native_action import Encoder
from test_native_action_data import PolicySpy, recording


def rows(ep, lines):
    return [dict(line=lines.get(i, WAIT), invalid=False, interrupted=False) for i in range(len(ep.observations))]


def test_strict_first_action_and_variable_lengths(tmp_path):
    recording(tmp_path)
    template, = episodes(tmp_path, 'train', Mock())
    cases = [({2: 'click 500,500'}, 6), ({0: 'say early', 2: 'click 500,500'}, 4),
             ({3: 'click 500,500'}, 5), ({2: 'click 498,510'}, 3), ({}, 6), ({}, 2)]
    selected, runs = [], {}
    for i, (prediction, length) in enumerate(cases):
        ep = replace(template, path=tmp_path / str(i), observations=template.observations[:length],
                     targets=template.targets[:length])
        selected.append(ep)
        runs[str(i)] = rows(ep, prediction)
    stats = metrics(selected, runs)
    for k in ('first_action_exact', 'first_early', 'first_late', 'first_wrong', 'first_missing'):
        assert stats[k][:2] == [1, 5]
    assert stats['episode_exact'][:2] == [1, 6]
    assert stats['action_exact'][:2] == [2, 8]
    assert stats['missing_action'][:2] == [5, 8]
    assert stats['wrong_action'][:2] == [1, 8]
    assert stats['non_wait_on_wait'][:2] == [2, 18]
    assert stats['first_action_abs_xy'][0] == dict(n=3, p50_p90=[0, 2])
    assert stats['same_step_abs_xy'][1] == dict(n=3, p50_p90=[0, 10])
    with pytest.raises(ValueError, match='cohort'):
        metrics(selected[::-1], runs)
    runs['0'].pop()
    with pytest.raises(ValueError, match='shorter'):
        metrics(selected, runs)


def test_text_exact_invalid_is_not_wait_and_no_second_chance(tmp_path):
    path = recording(tmp_path, changes={0: 'say hi', 2: 'type 你好'})
    ep, = episodes(tmp_path, 'train', Mock())
    result = rows(ep, {0: 'type hi', 1: 'say hi', 2: 'type 你好'})
    result[3]['invalid'] = True
    stats = metrics([ep], {path.name: result})
    assert stats['first_wrong'][:2] == [1, 1]
    assert stats['verb_exact']['type'][:2] == [1, 1]
    assert stats['verb_exact']['say'][:2] == [0, 2]
    assert stats['verb_exact']['click'] is None
    assert stats['invalid'][:2] == [1, 6] and stats['step_exact'][:2] == [2, 6]
    assert stats['first_action_abs_xy'][0] == dict(n=0, p50_p90=None)
    result[1]['forced'] = WAIT
    with pytest.raises(ValueError, match='autonomous'):
        metrics([ep], {path.name: result})


def encoder():
    enc = Encoder()
    enc.config = SimpleNamespace(context=1024, max_output=32)
    enc.tokenizer = SimpleNamespace(decode=lambda ids, **kw: ''.join(map(chr, ids)))
    return enc


def test_preflight_fails_before_policy_on_text_overflow_mismatch_or_long_context(tmp_path):
    recording(tmp_path, changes={4: 'type 你好'})
    ep, = episodes(tmp_path, 'train', Mock())
    enc = encoder()
    replay.preflight(enc, ep)
    enc.config.context = 150
    with pytest.raises(ValueError, match='context'):
        replay.preflight(enc, ep)
    enc = encoder()
    enc.config.max_output = len('type 你好')
    with pytest.raises(ValueError, match='round-trip'):
        replay.preflight(enc, ep)
    enc = encoder()
    enc.tokenizer.decode = lambda ids, **kw: 'type 不同'
    with pytest.raises(ValueError, match='round-trip'):
        replay.preflight(enc, ep)


def test_recording_pair_no_train_leak_or_teacher_feedback(tmp_path, monkeypatch):
    data = tmp_path / 'recordings'
    train = recording(data, changes={1: 'click 3,4', 4: 'type train'})
    dev = recording(data, split='dev', changes={4: 'say private'})
    rejected = recording(data, split='dev', changes={5: 'scroll 5'})
    regression = tmp_path / 'regression'
    regression.write_bytes(b'manifest')
    monkeypatch.setattr(replay.Boundary, 'load', Mock(return_value=Mock()))
    cohort, report = replay.prepare(data, regression)
    assert tuple(ep.path for ep in cohort['dev']) == (dev,)
    assert report['coverage']['dev']['raw']['steps'] == 12
    assert report['coverage']['dev']['eligible']['steps'] == 6
    assert report['coverage']['dev']['raw_sha256'] != report['coverage']['dev']['eligible_sha256']
    assert 'private' not in json.dumps(report)
    assert [r['id'] for r in report['coverage']['dev']['recordings'] if not r['eligible']] == [rejected.name]
    assert report['coverage']['train']['wait_control']['first_missing'][:2] == [1, 1]
    assert report['routes'] == ('R1', 'R2') and report['seed'] == 73
    policies, updates, seeds = [], [], []

    class Spy(PolicySpy):
        def __init__(self, model, processor, head, route):
            super().__init__(route)
            self.head = head
            policies.append(self)

        def decide(self, step):
            row = super().decide(step)
            if self.forced is None:
                assert self.collect is None and len(updates) == 2
                assert self.head.center.value == 'train'
                if self.head.trained and len(self.history) == 3:
                    row['line'] = 'click 500,500'
            return dict(dict.fromkeys(replay.PREDICTION, False), **row, cached=len(self.history))

    class Center:
        def copy_(self, center):
            self.value = center.value

    def optimize(head, slots):
        assert not head.trained and head.table == 'same'
        assert [len(s) for s in slots] == [6, 2, 2]
        updates.append(slots)
        head.trained = True
        head.center.value = 'train'
        return {}

    def export(enc, head, route, file, **metadata):
        assert metadata['train_sha256'] == report['coverage']['train']['eligible_sha256']
        return deepcopy(head), 'sha'

    model = Mock()
    model.named_parameters.return_value = [('p', SimpleNamespace(requires_grad=False, grad=None, numel=lambda: 1))]
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(__version__='stub', no_grad=nullcontext,
                        manual_seed=seeds.append, equal=lambda a, b: a == b, cuda=SimpleNamespace(get_device_name=str)))
    monkeypatch.setitem(sys.modules, 'transformers', SimpleNamespace(__version__='stub'))
    monkeypatch.setenv('HF_HUB_OFFLINE', '1')
    monkeypatch.setattr(replay, 'Policy', Spy)
    monkeypatch.setattr(replay, 'MiniCPMEncoder', lambda *args: encoder())
    monkeypatch.setattr(replay, 'make_head', lambda enc: SimpleNamespace(table='same', center=Center(), trained=False))
    monkeypatch.setattr(replay, 'load_base', lambda path: (model, None))
    monkeypatch.setattr(replay, 'optimize', optimize)
    monkeypatch.setattr(replay, 'roundtrip', export)
    args = SimpleNamespace(data=data, out=tmp_path / 'out', model=tmp_path, revision='test', gpu_use='stub')
    replay.run(args, cohort, report)
    result = json.loads((args.out / 'report.json').read_text())
    assert set(seeds) == {73} and updates[0] == updates[1]
    for route in replay.ROUTES:
        teacher, *others = [p for p in policies if p.route == route]
        assert teacher.history == [(s, t.line) for s, t in cohort['train'][0].samples()]
        assert len(others) == 6
        for i, p in enumerate(others):
            ep = cohort['train' if i < 3 else 'dev'][0]
            assert len(p.history) == len(ep.observations)
            assert all(s is obs and line is None for (s, line), obs in zip(p.history, ep.observations, strict=True))
            assert p.history[3][0].results == ('succeeded',)
        for split, path in [('train', train), ('dev', dev)]:
            scores = result['runs'][route][split]
            assert scores['same_replay']
            assert scores['trained']['first_action_exact'][:2] == [int(split == 'dev'), 1]
            assert scores['untrained']['first_action_exact'][:2] == [0, 1]
            trace = json.loads((args.out / f'{route}-{split}.json').read_text())
            assert list(trace['trained']) == [path.name]
    with pytest.raises(ValueError, match='only train'):
        replay.fit(model, None, None, 'R2', cohort['dev'], {})
    with pytest.raises(ValueError, match='reloaded'):
        replay.compare(model, None, others[2].head, others[0].head, others[2].head, 'R2', cohort['dev'], {})
    model.named_parameters.return_value[0][1].grad = 1
    with pytest.raises(ValueError, match='backbone'):
        replay.frozen(model)
