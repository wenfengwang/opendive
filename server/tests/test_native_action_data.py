import json
from unittest.mock import Mock

import numpy as np
import pytest

from native_action import labels
from native_action_coverage import coverage
from native_action_data import episodes
from native_data.episode import WAIT, dump, rows
from native_data.sample import sample
from native_data.script import split_for_seed
from sd_server.native.layout import Step


def recording(root, *, split='train', changes=None):
    path = sample(root / split, 'en')
    seed = next(i for i in range(100) if split_for_seed(i) == split
                and not path.with_name(f'native-{i:09d}').exists())
    path = path.rename(path.with_name(f'native-{seed:09d}'))
    meta = json.loads((path / 'meta.json').read_text())
    meta.update(id=path.name, generator='gen', seed=seed, split=split)
    (path / 'meta.json').write_text(dump(meta))
    info = json.loads((path / 'episode.json').read_text())
    info['utterances'] = [dict(t0=.3, t1=.6, speaker='user', key='request', voice_id='tone', text='light')]
    (path / 'episode.json').write_text(dump(info))
    steps = list(rows(path / 'steps.jsonl'))
    for i, line in (changes or {}).items():
        steps[i]['target'] = line
    (path / 'steps.jsonl').write_text(''.join(map(dump, steps)))
    return path


class PolicySpy:
    forced = collect = cache = None

    def __init__(self, route):
        self.route = route
        self.history = []

    def decide(self, step):
        assert isinstance(step, Step) and not hasattr(step, 'target')
        self.cache = True
        self.history.append((step, self.forced))
        if self.collect is not None:
            for i, value in enumerate(labels(self.forced)):
                self.collect[i].append((len(self.history), value))
        return dict(line=self.forced or WAIT, invalid=False)


@pytest.mark.parametrize('route', ['R1', 'R2'])
def test_recorded_observations_masks_and_separate_histories(tmp_path, route):
    recording(tmp_path, changes={2: 'click 0,1000', 3: 'type ok'})
    boundary = Mock()
    ep, = episodes(tmp_path, 'train', boundary)
    boundary.text.assert_called_once_with('light')
    assert [t.codes for t in ep.targets] == [(0,), (0,), (1, 0, 1000), (2,), (2,), (0,)]
    assert [t.loss_mask for t in ep.targets] == [(True, i == 2, i == 2) for i in range(6)]
    assert [s.frame is not None for s in ep.observations] == [True, False, False, True, False, False]
    assert [s.results for s in ep.observations] == [(), (), (), ('succeeded',), (), ('succeeded',)]
    for i, step in enumerate(ep.observations, 1):
        np.testing.assert_array_equal(step.audio, np.full(3200, i / 32768, np.float32))
    teacher = PolicySpy(route)
    kinds, xs, ys = ep.teacher_forced(teacher)
    assert teacher.history == [(s, t.line) for s, t in ep.samples()]
    assert len(kinds) == 6 and xs == [(3, 0)] and ys == [(3, 1000)]
    with pytest.raises(ValueError, match='fresh'):
        ep.predict(teacher)
    free = PolicySpy(route)
    assert [r['line'] for r in ep.predict(free)] == [WAIT] * 6
    assert free.history == [(s, None) for s in ep.observations]


@pytest.mark.parametrize('line', ['scroll 80', 'double 1,2', 'click 01,2', 'press enter', 'finish'])
def test_unsupported_command_rejects_even_the_prefix(tmp_path, line):
    recording(tmp_path, changes={3: line})
    ep, = episodes(tmp_path, 'train', Mock())
    assert not ep.eligible and ep.targets[3].kind == 'unsupported'
    assert all(not any(t.loss_mask) for t in ep.targets)
    policy = PolicySpy('R2')
    with pytest.raises(ValueError, match='entire episode'):
        ep.teacher_forced(policy)
    with pytest.raises(ValueError, match='entire episode'):
        ep.predict(policy)
    assert not policy.history


def test_no_holdout_or_misaligned_recordings(tmp_path):
    with pytest.raises(ValueError, match='train or dev'):
        list(episodes(tmp_path, 'holdout', Mock()))
    path = recording(tmp_path, split='dev')
    steps = list(rows(path / 'steps.jsonl'))
    steps[2]['results'] = ['future']
    (path / 'steps.jsonl').write_text(''.join(map(dump, steps)))
    with pytest.raises(ValueError, match='alignment'):
        list(episodes(tmp_path, 'dev', Mock()))


def test_coverage_separates_raw_eligible_and_all_wait(tmp_path):
    recording(tmp_path, changes={1: 'say secret'})
    recording(tmp_path, split='dev', changes={1: 'scroll 10'})
    audit = coverage(tmp_path, Mock())
    assert 'secret' not in dump(audit) and str(tmp_path) not in dump(audit)
    train, dev = audit['train'], audit['dev']
    assert train['raw'] == train['eligible']
    first, = train['recordings']
    assert (first['first_action_i'], first['first_command_i']) == (1, 2)
    assert first['actions'][1]['xy'] == (500, 500)
    assert first['actions'][1]['cutoff_ms'] == 600
    assert first['user_window'] == {'text': 1, 'click': 1}
    assert first['user_ongoing'] == {'text': 1}
    assert first['loss_counts'] == {'kind': 6, 'x': 1, 'y': 1}
    assert dev['raw']['first_verbs'] == {'scroll': 1}
    assert dev['raw']['kinds'] == dict(wait=3, click=1, text=1, unsupported=1)
    assert dev['raw']['all_wait']['step_exact'][:2] == [3, 6]
    assert dev['raw']['all_wait']['first_action_exact'][:2] == [0, 1]
    assert dev['raw']['loss_counts'] == dict(kind=0, x=0, y=0)
    assert dev['eligible']['steps'] == 0 and dev['eligible']['all_wait']['step_exact'] is None


def test_seen_axis_is_not_a_seen_point_or_time(tmp_path):
    recording(tmp_path)
    recording(tmp_path, split='dev', changes={1: 'click 500,1', 2: 'click 1,500'})
    seen = coverage(tmp_path, Mock())['dev']['eligible']['clicks_seen_in_train']
    assert seen['x'][:2] == seen['y'][:2] == seen['cutoff_ms'][:2] == [1, 2]
    assert seen['xy'][:2] == [0, 2]


def test_no_action_has_no_first_hit_denominator(tmp_path):
    for split in ('train', 'dev'):
        recording(tmp_path, split=split, changes={2: WAIT, 4: WAIT})
    stats = coverage(tmp_path, Mock())['train']['eligible']
    assert stats['loss_counts'] == dict(kind=6, x=0, y=0)
    assert stats['user_window']['wait'] == 2
    assert stats['all_wait']['first_action_exact'] is None
    assert stats['all_wait']['episode_exact'][:2] == [1, 1]
