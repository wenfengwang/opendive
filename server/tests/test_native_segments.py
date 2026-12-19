import json
import math
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest

from native_clock import Journal
from native_train import branches
from native_train.metrics import shifted
from native_train.train import branch_attention
from sd_server.native.layout import WAIT, SegmentStream, Step, Stream, reference_windows, training_windows
from sd_server.native.minicpm_encoder import LayoutConfig


class Codec:
    header = (2, 3)
    end = (1,)
    readout = (1, 7)
    tokenizer = SimpleNamespace(audio_start='a', audio_end='b', encode=lambda s, **kw: [ord(s)])

    def __init__(self, context=112, layout='segments'):
        self.config = LayoutConfig(layout=layout, context=context, max_output=18)
        self.samples = []
        if layout == 'turns':
            self.readout = ()

    def results(self, texts):
        return (4, *map(ord, ''.join(texts)))

    def audio(self, samples):
        self.samples.extend(samples)
        suffix = () if self.readout else Codec.readout
        return (97, *((0,) * len(samples)), 98, *suffix), ((1, tuple(samples)),) if len(samples) else ()

    def image(self, frame):
        return (0,) * 6, ((0, (frame,) * 6),)

    def target(self, line):
        return tuple(map(ord, line))


def ids(blocks):
    return tuple(t for b in blocks for t in b.ids)


def recording(n=72):
    for i in range(n):
        frame = 1000 + i if i % 13 == 0 else None
        samples = () if i % 5 == 0 else (i,) * (1 + i % 3)
        results = (f'ok{i}',) if i % 9 == 4 else ()
        yield Step(samples, frame, results), {1: 'click 23,87', 7: 'say 好'}.get(i % 9, WAIT)


def test_segment_cache_matches_clock_journal_on_rebuild_and_delayed_results():
    codec = Codec()
    stream = SegmentStream(codec, 112, 18)
    journal = Journal(Codec(layout='turns'), 'segments')
    cache = ()
    resets = 0
    for i, (step, line) in enumerate(recording()):
        p = stream.observe(step)
        delta, rebuilt = journal.observe(step)
        assert p.reset == (i == 0 or rebuilt)
        resets += rebuilt
        cache = (() if p.reset else cache) + ids(p.delta)
        assert ids(delta) == ids(p.delta)
        assert cache == ids(p.blocks) == ids(journal.blocks())
        assert len(cache) == stream.used == journal.used
        assert stream.readout == journal.readout
        raw = codec.target(line) + codec.end
        canonical, invalid = stream.finish(line, raw, False)
        assert journal.finish(line, raw, False) == (canonical, invalid)
        assert not invalid
        assert (canonical is None) == (line == WAIT)
        if canonical:
            cache += stream.readout + canonical
        assert stream.used == len(cache) == journal.used
    assert resets > 2
    assert codec.samples == [n for step, _ in recording() for n in step.audio]


def test_rollback_is_not_a_committed_wait_and_noncanonical_actions_are_canonical_once():
    enc = Codec()
    s = SegmentStream(enc, 112, 18)
    for line, raw, interrupt, invalid in [
        (WAIT, enc.target(WAIT) + enc.end, False, False), ('bad', (6, 1), False, True),
        ('press tab', (6, 1), True, False), ('say hi', (8,), False, True),
        ('say hi', (9,) * 18 + (1,), False, True), ('say hi', (6, 1, 1), False, True),
    ]:
        p = s.observe(Step(()))
        mark = s.used
        assert all(b.kind not in ('target', 'readout') for b in p.blocks)
        assert s.finish(line, raw, interrupt) == (None, invalid)
        assert s.used == mark
    s.observe(Step((5,)))
    mark = s.used
    canonical = enc.target('press tab') + enc.end
    assert s.finish('press tab', (440, 1), False) == (canonical, False)
    assert s.used == mark + len(s.readout + canonical)
    p = s.observe(Step((), results=('done',)))
    assert not p.reset and 440 not in ids(p.blocks)
    assert [b.ids for b in p.blocks if b.kind == 'target'] == [canonical]
    assert ids(p.delta) == enc.results(('done',)) + (97, 98)
    fresh = SegmentStream(Codec(), 112, 18).observe(Step(()))
    assert fresh.reset and ids(fresh.blocks) == enc.header + enc.results(()) + (97, 98)


def test_layout_cannot_be_silently_changed_at_load_or_stream_construction(tmp_path):
    opt = dict(step_seconds=.2, max_output=48)
    assert LayoutConfig().layout == 'turns'
    for layout, other in [('turns', 'segments'), ('segments', 'turns')]:
        cfg = LayoutConfig(layout=layout)
        cfg.save(tmp_path)
        assert LayoutConfig.load(tmp_path, layout=layout, **opt) == cfg
        with pytest.raises(ValueError):
            LayoutConfig.load(tmp_path, layout=other, **opt)
    with pytest.raises(ValueError):
        LayoutConfig.load(tmp_path, **opt)
    with pytest.raises(ValueError):
        Stream(Codec(), 112, 18)
    with pytest.raises(ValueError):
        SegmentStream(Codec(layout='turns'), 112, 18)


def values(blocks):
    out = []
    for b in blocks:
        row = list(b.ids)
        for left, vectors in b.payload or ():
            row[left:left + len(vectors)] = vectors
        out.extend(row)
    return tuple(out)


class Array(np.ndarray):
    def masked_fill_(self, blocked, fill):
        self[blocked] = fill
        return self


def scores(prefix, positions, target):
    # A deterministic logit fixture sensitive to both media contents and logical positions.
    signature = sum((i + 1) * t for i, t in zip(positions, prefix, strict=True))
    logits = np.array([signature % 13, signature % 11, len(prefix) % 17], dtype=np.float64)
    return math.log(np.exp(logits).sum()) - logits[target % 3]


def visible_predictions(windows):
    embeds = SimpleNamespace(dtype=np.float32, device=None, new_zeros=lambda size: np.zeros(size).view(Array))
    for window in windows:
        sequence = values(window.blocks)
        n = len(sequence)
        kw = branch_attention(window, embeds)
        if window.wait_spans:
            assert kw['attention_mask'].shape == (1, 1, n, n)
            assert kw['position_ids'].shape == (1, n)
            allowed = kw['attention_mask'][0, 0] == 0
            positions = kw['position_ids'][0]
        else:
            assert not kw
            allowed = np.tri(n, dtype=bool)
            positions = np.arange(n)
        assert not np.any(np.triu(allowed, k=1))
        durable = []
        after_wait = {right: right - left for left, right in window.wait_spans}
        for q, mask in enumerate(allowed):
            durable.append(q)
            assert np.flatnonzero(mask).tolist() == durable
            assert positions[mask].tolist() == list(range(len(durable)))
            if q + 1 in after_wait:
                del durable[-after_wait[q + 1]:]
        for q, target in zip(*shifted(window), strict=True):
            prefix = tuple(np.asarray(sequence)[allowed[q]].tolist())
            logical = tuple(positions[allowed[q]].tolist())
            yield target, prefix, logical, scores(prefix, logical, target)


def live_predictions(rows, context):
    codec = Codec(context)
    stream = SegmentStream(codec, context, 18)
    cache = ()
    for step, line in rows:
        prefix = stream.observe(step)
        cache = (() if prefix.reset else cache) + values(prefix.delta)
        query = cache + stream.readout
        answer = codec.target(line) + codec.end
        for target in answer:
            pos = tuple(range(len(query)))
            yield target, query, pos, scores(query, pos, target)
            query += (target,)
        commit, invalid = stream.finish(line, answer, False)
        assert not invalid
        if commit:
            cache = query
        assert len(cache) == stream.used


@pytest.fixture
def array_masks(monkeypatch):
    torch = SimpleNamespace(arange=lambda n, device: np.arange(n), tensor=lambda x, device: np.array(x),
                            finfo=np.finfo)
    monkeypatch.setitem(sys.modules, 'torch', torch)


@pytest.mark.parametrize('context', [48, 112, 512])
def test_packed_wait_mask_matches_reference_and_live_at_every_predicted_token(array_masks, context):
    rows = list(recording())
    packed = list(training_windows(rows, Codec(context), context, 18, layout='segments'))
    reference = list(reference_windows(rows, Codec(context), context, 18))
    assert len(reference) == len(rows)
    assert any(len(w.wait_spans) > 1 for w in packed)
    assert all(len(w.input_ids) <= context for w in (*reference, *packed))
    expected = list(live_predictions(rows, context))
    assert len(expected) == sum(len(line) + 1 for _, line in rows)
    assert list(visible_predictions(reference)) == expected
    assert list(visible_predictions(packed)) == expected


def test_later_step_changes_never_affect_earlier_predictions(array_masks):
    rows = list(recording(12))
    prefix = rows[:7]
    changed = [*prefix, (Step((999,), 888, ('future',)), 'type wrong')]
    def predictions(steps):
        return list(visible_predictions(training_windows(steps, Codec(), 112, 18, layout='segments')))
    expected = predictions(prefix)
    assert predictions(rows)[:len(expected)] == predictions(changed)[:len(expected)] == expected
    assert all(999 not in seq and 888 not in seq for _, seq, _, _ in expected)


def test_physical_budget_splits_dense_waits_before_persistent_context_fills():
    context = 76
    rows = [(Step(()), WAIT)] * 120
    packed = list(training_windows(rows, Codec(context), context, 18, layout='segments'))
    assert sum(len(w.wait_spans) for w in packed) == len(rows)
    assert max(len(w.input_ids) for w in packed) <= context
    assert all(len(w.input_ids) - len(Codec().target(WAIT)) - 1 + 18 <= context for w in packed)
    stream = SegmentStream(Codec(context), context, 18)
    resets = 0
    for step, line in rows:
        resets += stream.observe(step).reset
        stream.supervise(line)
    assert len(packed) > resets > 1
    assert all(b.kind not in ('target', 'readout') for w in packed for b in w.blocks[:w.loss_from-1])


def test_isolation_checks_perturb_only_invisible_vectors(array_masks):
    window = next(training_windows(recording(5), Codec(), 112, 18, layout='segments'))
    original = np.asarray(values(window.blocks))
    embeds = SimpleNamespace(dtype=np.float32, device=None, new_zeros=lambda size: np.zeros(size).view(Array))
    visible = branch_attention(window, embeds)['attention_mask'][0, 0] == 0
    queries = np.array(shifted(window)[0])
    probes = list(branches.perturbations(window))
    assert [name for name, *_ in probes] == ['past_wait', 'future_media']
    for name, start, end, selected in probes:
        changed = original.copy()
        changed[start:end] *= -1
        assert not np.array_equal(changed, original)
        assert len(queries[selected])
        assert not visible[queries[selected], start:end].any()
        for q in queries[selected]:
            np.testing.assert_array_equal(original[visible[q]], changed[visible[q]])
        if name == 'past_wait':
            assert min(queries[selected]) >= end
        else:
            assert max(queries[selected]) < start


def test_decoder_differences_are_reported_without_passing_empty_or_inexact_checks(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(no_grad=nullcontext))
    out = tmp_path / 'diff.json'
    model = SimpleNamespace(eval=lambda: None)
    with pytest.raises(RuntimeError, match='lack'):
        branches.check_branches(model, None, None, [], out)

    def synthetic_drift(model, processor, config, path, checks):
        for check in checks.values():
            check.tokens = 1
        checks['reference'].max_abs_logit = .001

    monkeypatch.setattr(branches, '_episode', synthetic_drift)
    with pytest.raises(RuntimeError, match='numerical'):
        branches.check_branches(model, None, None, [None], out)
    stats = json.loads(out.read_text())
    assert stats['reference']['max_abs_logit'] == .001
    assert stats['future_media']['max_abs_logit'] == stats['past_wait']['max_abs_logit'] == 0.


def test_bad_training_labels_are_not_converted_to_wait():
    for windows in (reference_windows, training_windows):
        kwargs = {'layout': 'segments'} if windows is training_windows else {}
        for line in ('say hi\nfinish', 'unknown', 'type ' + 'x' * 20):
            with pytest.raises(ValueError):
                list(windows([(Step(()), line)], Codec(), 112, 18, **kwargs))
