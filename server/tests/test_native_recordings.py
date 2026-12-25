import json
import wave
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from native_data.episode import WAIT
from native_data.recordings import fingerprint, read_steps, recordings
from native_data.sample import sample


def contents(root):
    return [(step.audio.tobytes(), step.frame and step.frame.tobytes(), step.results, line) for step, line in read_steps(root)]


@pytest.mark.parametrize('lang', ['zh', 'en'])
def test_a_step_has_only_what_is_new(tmp_path, lang):
    steps, lines = zip(*read_steps(sample(tmp_path, lang)))
    for i, step in enumerate(steps):
        assert step.audio.dtype == np.float32 and np.array_equal(step.audio, np.full(3200, (i + 1) / 32768))
    assert [step.frame and step.frame.getpixel((160, 90)) for step in steps] == [(146, 140, 134), None, None, (252, 185, 64), None, None]
    assert [step.results for step in steps] == [(), (), (), ('succeeded',), (), ('succeeded',)]
    assert lines == (WAIT, WAIT, 'click 500,500', WAIT, 'say 已点亮' if lang == 'zh' else 'say Lit up', WAIT)


def test_later_media_does_not_change_earlier_steps_and_wrong_timing_fails(tmp_path):
    root = sample(tmp_path, 'zh')
    before = contents(root)
    path = root / 'audio.wav'
    with wave.open(str(path)) as audio:
        params, pcm = audio.getparams(), audio.readframes(3 * 3200)
    with wave.open(str(path), 'wb') as audio:
        audio.setparams(params)
        audio.writeframes(pcm + b'\xff\x7f' * (3 * 3200))
    (root / 'frames/601.png').write_bytes((root / 'frames/0.png').read_bytes())
    after = contents(root)
    assert [a == b for a, b in zip(before, after, strict=True)] == [True] * 3 + [False] * 3
    assert [frame is not None for _, frame, _, _ in after] == [True] + [False] * 5
    path = root / 'steps.jsonl'
    rows = list(map(json.loads, path.read_text().splitlines()))
    rows[2]['frame'] = 'frames/601.png'
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    with pytest.raises(ValueError, match='alignment'):
        contents(root)


def test_real_entry_rejects_fixtures_split_drift_and_disallowed_labels(tmp_path):
    from native_data.script import split_for_seed
    boundary = Mock()
    root = sample(tmp_path / 'train', 'zh')
    with pytest.raises(ValueError, match='wrong split'):
        recordings(tmp_path, 'train', .2, boundary)
    seed = next(s for s in range(50) if split_for_seed(s) == 'train')
    name = f'native-{seed:09d}'
    path = root.rename(root.with_name(name))
    meta = dict(id=name, seed=seed, generator='gen', task_ids=['generated'], step_seconds=.2,
                split='train', voice_id='kokoro-a')
    episode = dict(success=True, label_source='script+rules', utterances=[dict(voice_id='kokoro-b', text='hello')])
    (path / 'episode.json').write_text(json.dumps(episode))
    for changes in [dict(generator='fixture'), dict(split='dev'), dict(step_seconds=.1), dict(seed=seed+1)]:
        (path / 'meta.json').write_text(json.dumps({**meta, **changes}))
        with pytest.raises(ValueError):
            recordings(tmp_path, 'train', .2, boundary)
    (path / 'meta.json').write_text(json.dumps(meta))
    assert recordings(tmp_path, 'train', .2, boundary) == [path]
    boundary.voice.assert_any_call('kokoro-b')
    boundary.text.assert_called_once_with('hello')
    digest = fingerprint([path])
    (path / 'episode.json').write_text(json.dumps({**episode, 'label_source': 'unsupported'}))
    assert fingerprint([path]) != digest
    with pytest.raises(ValueError, match='scripted'):
        recordings(tmp_path, 'train', .2, boundary)
    (tmp_path / 'dev').mkdir()
    path = path.rename(tmp_path / 'dev' / name)
    (path / 'meta.json').write_text(json.dumps({**meta, 'split': 'dev'}))
    with pytest.raises(ValueError, match='wrong split'):
        recordings(tmp_path, 'dev', .2, boundary)


def test_the_fingerprint_depends_on_the_media_and_not_on_their_place(tmp_path):
    root = sample(tmp_path, 'zh')
    before = fingerprint([root])
    root = root.rename(tmp_path / 'elsewhere')
    assert fingerprint([root]) == before
    Image.new('RGB', (320, 180)).save(root / 'frames/0.png')
    other_frame = fingerprint([root])
    with wave.open(str(root / 'audio.wav'), 'wb') as audio:
        audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        audio.writeframes(bytes(2 * 3200 * 6))
    assert len({before, other_frame, fingerprint([root])}) == 3
