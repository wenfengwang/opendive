"""NumPy geometry and history tests; no model library or weights needed."""

import sys
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest

from voxtral_stream import VoxtralStream


@pytest.fixture(autouse=True)
def inference(monkeypatch):
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(inference_mode=nullcontext))


class Tensor(np.ndarray):
    def contiguous(self):
        return np.ascontiguousarray(self).view(Tensor)

    def to(self, *, device, dtype):
        assert device == 'cpu' and dtype == self.dtype and self.flags.c_contiguous
        return self

    def float(self):
        return self.astype(np.float32)

    def cpu(self):
        return self

    def numpy(self):
        return np.asarray(self)


def spectrum(pcm):
    """Real centered STFT alignment and last-frame drop; frequency bins stand in for mel bands."""
    windows = np.lib.stride_tricks.sliding_window_view(np.pad(pcm, 200, mode='reflect'), 400)[::160][:-1]
    power = np.abs(np.fft.rfft(windows * np.hanning(401)[:-1])) ** 2
    return ((np.log10(power[:, :128].clip(min=10**-6.5)) + 4) / 4).T[None].astype(np.float32).view(Tensor)


class Frontend:
    sampling_rate, n_fft, win_length, hop_length, feature_size, global_log_mel_max = 16000, 400, 400, 160, 128, 1.5

    def __init__(self):
        self.lengths = []

    def __call__(self, wave, *, sampling_rate, center, padding, truncation, return_tensors):
        assert sampling_rate == 16000 and center and not padding and not truncation and return_tensors == 'pt'
        self.lengths.append(len(wave))
        return SimpleNamespace(input_features=spectrum(wave))


class Encoder:
    training, device, dtype = False, 'cpu', np.float32

    def __init__(self):
        self.config = SimpleNamespace(model_type='voxtral_realtime_encoder', num_mel_bins=128,
                                      hidden_size=3, sliding_window=750)
        self.calls = []

    def __call__(self, *, input_features, past_key_values, padding_cache, use_cache, use_padding_cache, return_dict):
        assert use_cache and use_padding_cache and return_dict
        assert (padding_cache is None) == (past_key_values is None)
        assert input_features.shape[-1] % 2 == 0
        history, previous = (np.zeros(2), 0.) if padding_cache is None else padding_cache
        x = np.r_[history, input_features[0, 17]]
        h = np.r_[previous, x[:-2] + 2*x[1:-1] - x[2:]]
        v = h[:-2:2] - h[1:-1:2] + h[2::2]
        kv = past_key_values or SimpleNamespace(count=0, values=np.empty(0))
        self.calls.append((kv.count, len(kv.values), len(v)))
        values = np.r_[kv.values, v]
        oldest = np.maximum(0, len(kv.values) + np.arange(len(v)) - 749)
        rows = np.column_stack((v, values[oldest], kv.count + np.arange(len(v))))
        kv.count += len(v)
        kv.values = values[-749:].copy()
        kv.get_seq_length = lambda: kv.count
        return SimpleNamespace(last_hidden_state=rows[None].view(Tensor), past_key_values=kv,
                               padding_cache=(x[-2:].copy(), h[-1]))


def reference(wave):
    mel = spectrum(wave)
    pairs = len(range(360, len(wave) + 1, 320))
    output = Encoder()(input_features=mel[..., :2*pairs], past_key_values=None, padding_cache=None,
                       use_cache=True, use_padding_cache=True, return_dict=True)
    return output.last_hidden_state[0].astype(np.float32)


def test_first_pair_empty_packets_and_odd_frames_never_flush_the_tail():
    front, tower = Frontend(), Encoder()
    stream = VoxtralStream(front, tower)
    wave = np.random.default_rng(7).uniform(-1, 1, 999).astype(np.float32)
    cursor = 0
    rows = []
    for end, covered, ends in [(0, 0, []), (201, 0, []), (320, 0, []), (359, 0, []), (360, 360, [360]),
                               (360, 360, []), (520, 360, []), (679, 360, []), (680, 680, [680]),
                               (999, 680, []), (999, 680, [])]:
        packet = wave[cursor:end].copy()
        batch = stream.push(packet)
        packet.fill(0)
        assert list(batch.sample_ends) == ends
        assert (batch.covered_samples, batch.held_samples) == (covered, end-covered)
        assert batch.states.dtype == np.float32 and batch.states.shape == (len(ends), 3)
        rows.append(batch.states)
        cursor = end
    assert front.lengths == [360, 680] and len(tower.calls) == 2
    np.testing.assert_array_equal(np.concatenate(rows), reference(wave))


def test_arbitrary_packets_match_one_shot_across_window_rollover_and_hold_only_bounded_overlap():
    rng = np.random.default_rng(12731)
    wave = rng.uniform(-0.4, 0.4, 2*266440).astype(np.float32)[::2]
    wave.flags.writeable = False
    expected = reference(wave)
    edges = [360, 8960, 9000, 9160, 10280, 10440, 239720, 240000, 240040, 240360]
    for cuts in ([], edges, sorted(rng.integers(0, len(wave), 91).tolist())):
        front, tower = Frontend(), Encoder()
        stream = VoxtralStream(front, tower)
        start = emitted = 0
        for end in [*cuts, len(wave)]:
            batch = stream.push(wave[start:end])
            ends = list(range(360, end+1, 320))
            assert list(batch.sample_ends) == ends[emitted:]
            assert batch.covered_samples == (ends[-1] if ends else 0)
            assert batch.held_samples + batch.covered_samples == end
            np.testing.assert_array_equal(batch.states, expected[emitted:len(ends)])
            assert stream._pcm.size <= 679 and stream._pcm.flags.owndata
            start, emitted = end, len(ends)
        assert emitted == 832 and max(front.lengths) <= 128*320+360
        assert all(retained == min(offset, 749) for offset, retained, _ in tower.calls)
        if cuts == edges:
            assert (749, 749, 1) in tower.calls and (750, 749, 1) in tower.calls
    np.testing.assert_array_equal(expected[749:, 1], expected[:-749, 0])


@pytest.mark.parametrize('cut', [360, 8960, 9000, 9160, 10280])
def test_changing_unarrived_samples_changes_the_next_row_not_the_committed_prefix(cut):
    wave = np.random.default_rng(8).uniform(-0.2, 0.2, 12000).astype(np.float32)
    other = wave.copy()
    other[cut:] = 0.8
    prefix = VoxtralStream(Frontend(), Encoder()).push(wave[:cut])
    n = len(prefix.states)
    a, b = [VoxtralStream(Frontend(), Encoder()).push(x).states for x in (wave, other)]
    np.testing.assert_array_equal(a[:n], prefix.states)
    np.testing.assert_array_equal(b[:n], prefix.states)
    assert a[n, 0] != b[n, 0]
    if cut == 8960:
        assert n == 27 and spectrum(wave[:cut]).shape[-1] == 56
        assert not np.array_equal(spectrum(wave[:cut])[..., -1], spectrum(wave)[..., 55])


def test_invalid_packet_is_not_consumed_and_incompatible_components_are_rejected():
    front, tower = Frontend(), Encoder()
    stream = VoxtralStream(front, tower)
    stream.push(np.zeros(359, np.float32))
    for bad in ([0.], np.zeros(1), np.zeros((1, 2), np.float32), np.array([np.inf, np.nan], np.float32)):
        with pytest.raises(ValueError):
            stream.push(bad)
    assert list(stream.push(np.zeros(1, np.float32)).sample_ends) == [360]
    for field, value in [('global_log_mel_max', None), ('sampling_rate', 48000), ('n_fft', 512), ('hop_length', 80)]:
        f = Frontend()
        setattr(f, field, value)
        with pytest.raises(ValueError):
            VoxtralStream(f, tower)
    tower.training = True
    with pytest.raises(ValueError):
        VoxtralStream(front, tower)


def test_missing_history_after_mutation_is_terminal():
    class Broken(Encoder):
        def __call__(self, **kwargs):
            result = super().__call__(**kwargs)
            if len(self.calls) == 2:
                result.padding_cache = None
            return result

    stream = VoxtralStream(Frontend(), Broken())
    stream.push(np.zeros(360, np.float32))
    with pytest.raises(RuntimeError, match='history'):
        stream.push(np.zeros(320, np.float32))
    with pytest.raises(RuntimeError, match='discard'):
        stream.push(np.zeros(320, np.float32))
