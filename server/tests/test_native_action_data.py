import json
from unittest.mock import Mock

import numpy as np
import pytest

from native_action import labels
from native_action_data import episodes
from native_data.episode import WAIT, dump, rows
from native_data.sample import sample
from native_data.script import split_for_seed
from sd_server.native.layout import Step


def recording(root, *, split='train', changes=None):
    path = sample(root / split, 'en')
    seed = next(i for i in range(100) if split_for_seed(i) == split)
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
