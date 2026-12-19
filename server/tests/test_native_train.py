import json
import sys
import wave
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from native_data.sample import sample
from native_train.data import batches, fingerprint, read_steps, recordings
from native_train.evaluate import evaluate
from native_train.metrics import Accuracy, shifted
from native_train.train import export, learning_rate, resume, save
from sd_server.native.layout import WAIT, Step, Stream, training_windows
from sd_server.native.minicpm_encoder import LayoutConfig


class Markers:
    header = (1,)
    end = (2,)

    def results(self, texts):
        return tuple(map(ord, ''.join(texts)))

    def image(self, frame):
        return (3,), frame.getpixel((160, 90))

    def audio(self, samples):
        assert samples.dtype == np.float32
        return (4,), samples.tobytes()

    def target(self, line):
        return tuple(map(ord, line))


@pytest.mark.parametrize('lang', ['zh', 'en'])
def test_recorded_prefixes_against_live_markers(tmp_path, lang):
    root = sample(tmp_path, lang)
    windows = list(training_windows(read_steps(root), Markers(), 64, 16))
    prefixes = [(w.blocks[:i], b) for w in windows for i, b in enumerate(w.blocks)
                if i >= w.loss_from and b.kind == 'target']
    assert len(prefixes) == 6
    stream = Stream(Markers(), 64, 16)
    for i, (blocks, answer) in enumerate(prefixes):
        frame = None
        if i in (0, 3):
            frame = Image.new('RGB', (320, 180), '#928c86' if i == 0 else '#fcb940')
        live = Step(np.full(3200, (i + 1) / 32768, np.float32), frame, ('succeeded',) if i in (3, 5) else ())
        assert stream.observe(live).blocks == blocks
        line = {2: 'click 500,500', 4: 'say 已点亮' if lang == 'zh' else 'say Lit up'}.get(i, WAIT)
        assert stream.finish(line) == answer


def test_future_media_does_not_change_past_and_invalid_timing_fails(tmp_path):
    root = sample(tmp_path, 'zh')
    first = list(training_windows(read_steps(root), Markers(), 1024, 16))[0]
    path = root / 'audio.wav'
    with wave.open(str(path)) as audio:
        params, pcm = audio.getparams(), audio.readframes(3 * 3200)
    with wave.open(str(path), 'wb') as audio:
        audio.setparams(params)
        audio.writeframes(pcm + b'\xff\x7f' * (3 * 3200))
    (root / 'frames/601.png').write_bytes((root / 'frames/0.png').read_bytes())
    second = list(training_windows(read_steps(root), Markers(), 1024, 16))[0]
    stop = [i for i, b in enumerate(first.blocks) if b.kind == 'target'][2] + 1
    assert first.blocks[:stop] == second.blocks[:stop]
    assert first.blocks[stop:] != second.blocks[stop:]
    assert sum(b.kind == 'image' for b in second.blocks) == 1
    path = root / 'steps.jsonl'
    rows = list(map(json.loads, path.read_text().splitlines()))
    rows[2]['frame'] = 'frames/601.png'
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    with pytest.raises(ValueError, match='alignment'):
        list(read_steps(root))


def test_live_replay_does_not_credit_invalid_wait_fallback_or_send_labels(tmp_path):
    backend = Mock(config=LayoutConfig(), trace=[])
    lines = iter(['press a', WAIT, 'click 500,500', WAIT, 'say Lit up', WAIT])

    def generate():
        backend.trace.append(dict(line=next(lines), invalid=len(backend.trace) == 1, interrupted=False))
        return ()

    backend.generate.side_effect = generate
    result = evaluate(backend, [sample(tmp_path, 'en')])
    backend.reset.assert_called_once_with('')
    assert [call.args for call in backend.add_text.call_args_list] == [('succeeded',), ('succeeded',)]
    assert result['invalid'] == result['non_wait_on_wait'] == 1
    assert result['open_loop']['wait']['correct'] == 2
    assert result['open_loop']['all']['correct'] == 4


def test_shifted_supervision_and_per_kind_exact_match(tmp_path):
    root = sample(tmp_path, 'en')
    enc = Markers()
    enc.tokenizer = SimpleNamespace(decode=lambda ids, **kw: ''.join(map(chr, ids)))
    accuracy = Accuracy()
    for window in training_windows(read_steps(root), enc, 72, 16):
        pos, targets = shifted(window)
        assert targets == tuple(window.input_ids[i + 1] for i in pos)
        preds = [0 if token == ord('L') else token for token in targets]
        accuracy.teacher_forced(window, preds, enc)
    stats = accuracy.report()
    assert stats['wait']['correct'] == 4 and stats['command']['correct'] == 1
    assert stats['say']['correct'] == 0 and stats['say']['total'] == 1
    assert stats['all'] == {'correct': 5, 'total': 6, 'exact': 5 / 6}
    assert stats['tokens']['total'] == sum(len(line) + 1 for _, line in read_steps(root))
    assert stats['tokens']['correct'] == stats['tokens']['total'] - 1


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


def test_resume_recreates_order_across_partial_batches_and_epochs():
    paths = list(range(7))
    whole = list(batches(paths, 3, 3, 42, 0))
    assert len(whole) == 9
    for i in range(0, 9, 3):
        assert sorted(p for _, group in whole[i:i+3] for p in group) == paths
    for i in range(10):
        assert list(batches(paths, 3, 3, 42, i)) == whole[i:]
    assert learning_rate(1., 1, 1) == 1.
    assert learning_rate(1., 9, 9) == pytest.approx(.1)


@pytest.fixture
def checkpoint_io(monkeypatch):
    torch = Mock()
    torch.no_grad = nullcontext
    torch.cuda.get_rng_state.return_value = 123
    torch.get_rng_state.return_value = 456
    torch.save.side_effect = lambda obj, path: path.write_text(json.dumps(obj))
    torch.load.side_effect = lambda path, **kw: json.loads(path.read_text())
    monkeypatch.setitem(sys.modules, 'torch', torch)
    optimizer = Mock()
    optimizer.state_dict.return_value = {'moment': 5}
    param = Mock()
    param.detach.return_value = 3
    return torch, optimizer, param


@pytest.mark.parametrize('media', ['audio', 'frame', 'relocate'])
def test_resume_is_bound_to_recorded_media_not_absolute_location(tmp_path, checkpoint_io, media):
    _, optimizer, param = checkpoint_io
    params = {'a': param}
    path = tmp_path / 'state.pt'
    root = sample(tmp_path, 'zh')
    save(path, dict(data=fingerprint([root])), 2, params, optimizer)
    if media == 'relocate':
        moved = root.rename(tmp_path / 'elsewhere')
        assert resume(path, dict(data=fingerprint([moved])), params, optimizer) == 2
        return
    if media == 'audio':
        with wave.open(str(root / 'audio.wav'), 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            audio.writeframes(bytes(2 * 3200 * 6))
        assert not next(read_steps(root))[0].audio.any()
    else:
        Image.new('RGB', (320, 180)).save(root / 'frames/0.png')
        assert next(read_steps(root))[0].frame.getbbox() is None
    with pytest.raises(ValueError, match='differ'):
        resume(path, dict(data=fingerprint([root])), params, optimizer)
    param.copy_.assert_not_called()
    optimizer.load_state_dict.assert_not_called()


def test_checkpoint_commits_weights_optimizer_rng_together_and_exports(tmp_path, checkpoint_io):
    torch, optimizer, param = checkpoint_io
    path = tmp_path / 'state.pt'
    config = LayoutConfig()
    run = config.manifest()
    save(path, run, 2, {'a': param}, optimizer)
    torch.save.side_effect = OSError('interrupted')
    with pytest.raises(OSError):
        save(path, run, 3, {'a': param}, optimizer)
    with pytest.raises(ValueError, match='differ'):
        resume(path, {**run, 'data': 'changed'}, {'a': param}, optimizer)
    assert resume(path, run, {'a': param}, optimizer) == 2
    param.copy_.assert_called_once_with(3)
    optimizer.load_state_dict.assert_called_once_with({'moment': 5})
    torch.cuda.set_rng_state.assert_called_once_with(123)
    torch.set_rng_state.assert_called_once_with(456)
    adapter = Mock()
    adapter.save_pretrained.side_effect = lambda path, **kw: path.mkdir()
    export(tmp_path, adapter, config)
    assert (tmp_path / 'final/adapter').is_dir()
    assert LayoutConfig.load(tmp_path / 'final', step_seconds=.2, max_output=48) == config
