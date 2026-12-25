from types import SimpleNamespace

import pytest

from native_clock import Journal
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


def test_bad_training_labels_are_not_converted_to_wait():
    for windows in (reference_windows, training_windows):
        kwargs = {'layout': 'segments'} if windows is training_windows else {}
        for line in ('say hi\nfinish', 'unknown', 'type ' + 'x' * 20):
            with pytest.raises(ValueError):
                list(windows([(Step(()), line)], Codec(), 112, 18, **kwargs))
