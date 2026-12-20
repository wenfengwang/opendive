"""Deterministic forward boundaries, no model dependencies or live media."""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from native_train import qwen35 as q, qwen35_interleave as qi
from sd_server.native.layout import WAIT, Block, Step
from test_native_train_qwen35 import Bytes, VISION_IDS


def packet(n=0, *, screen=False, results=()):
    frame = None
    if screen:
        frame = Mock(spec=Image.Image, mode='RGB', size=(1280, 720))
        frame.copy.return_value = frame
    return Step(np.zeros(n, np.float32), frame, results)


class Script:
    def __init__(self, bridge):
        self.bridge = bridge
        self.blocks, self.reads = [], []
        self.line = 'press tab'
        self.during_push = self.during_read = lambda: None

    def push(self, events):
        self.blocks.append(tuple(e.kind if e else 'internal' for e in events))
        self.during_push()

    def fork(self):
        draft = None

        def push(events, keep):
            nonlocal draft
            ids = events[0].ids
            if draft is None:
                header = self.bridge.text.readout
                assert ids[:len(header)] == header
                draft = ids[len(header):]
                assert keep == len(draft) + 1
            else:
                assert len(ids) == keep == 1
                draft += ids
            self.reads.append((bytes(draft), keep))
            target = self.bridge.text.encode(self.line) + (256,) * keep
            picks = target[len(draft) + 1 - keep:len(draft) + 1]
            self.during_read()
            return picks

        return SimpleNamespace(push=push)


@pytest.fixture
def bridge(monkeypatch):
    cfg = SimpleNamespace(text_config=SimpleNamespace(vocab_size=272), **VISION_IDS)
    bridge = object.__new__(q.Bridge)
    bridge.text, bridge.budget = q._Text(Bytes(), cfg, 256, 16), 4096
    bridge.frontend = SimpleNamespace(sampling_rate=16000, hop_length=160, n_fft=400, win_length=400, feature_size=128,
                                      global_log_mel_max=1.5)
    encoder = SimpleNamespace(model_type='voxtral_realtime_encoder', num_mel_bins=128, sliding_window=750, hidden_size=1)
    bridge.encoder = SimpleNamespace(config=encoder, training=False)
    bridge.image_processor = SimpleNamespace(get_number_of_image_patches=lambda height, width: 4, merge_size=2)
    bridge._image = lambda image, remaining: Block('image', (259, 258, 260))
    monkeypatch.setattr(q.VoxtralStream, '_encode', lambda self, wave, start, end: np.zeros((end - start, 1)))
    monkeypatch.setattr(qi, '_Cursor', Script)
    return bridge


@pytest.fixture
def run(bridge):
    s = bridge.interleave()
    s.observe(packet(360, screen=True))
    return s, s._trunk


def test_backlog_is_one_prefix_and_feedback_survives_arrival(run):
    s, trace = run

    def during_push():
        if trace.blocks[-1] == ('internal',):
            first = packet(319)
            s.observe(first)
            first.audio.fill(np.nan)
            s.observe(packet(1, screen=True, results=('ok',)))
            s.observe(packet(320))
            with pytest.raises(RuntimeError, match='one consumer'):
                s.read()

    trace.during_push = during_push
    assert s.internal()
    ticket = s.read()
    assert trace.blocks == [('header', 'image', 'audio'), ('internal',), ('results', 'image', 'audio', 'audio')]
    assert ticket.passes == len(trace.line) + 1 == len(trace.reads)
    assert ticket.arrived_samples == ticket.streamed_samples == ticket.covered_samples == 1000
    assert s.write(ticket, lambda line: line == trace.line)
    s.observe(packet(results=('applied',)))
    s.interrupt()
    assert s.internal()
    assert trace.blocks[-2:] == [('target', 'results'), ('internal',)]
    assert sum(b.count('target') for b in trace.blocks) == 1


def test_stable_draft_progresses_under_audio_without_claiming_the_tail(run):
    s, trace = run
    trace.during_read = lambda: s.observe(packet(320 if len(trace.reads) <= len(trace.line) else 1))
    ticket = s.read()
    n = len(trace.line)
    assert ticket.status == 'candidate' and ticket.passes == n + 1
    assert ticket.corrections == 0 and ticket.rechecked_tokens == n * (n + 1) // 2
    assert ticket.streamed_samples == ticket.covered_samples == 360 + n * 320
    assert ticket.arrived_samples == ticket.streamed_samples + 1
    s.observe(packet(1))
    assert not s.write(ticket, lambda _: pytest.fail('stale ticket'))
    trace.during_read = lambda: None
    new = s.read()
    assert new.arrived_samples == new.streamed_samples == ticket.arrived_samples + 1
    assert new.covered_samples == ticket.covered_samples
    assert s.write(new, lambda _: True)


@pytest.mark.parametrize('arrival', [packet(320), packet(screen=True), packet(results=('changed',))])
def test_final_pass_arrival_rechecks_and_rebuilds_from_first_disagreement(run, arrival):
    s, trace = run

    def replace():
        if len(trace.reads) == len('press tab') + 1:
            s.observe(arrival)
            trace.line = 'press enter'

    trace.during_read = replace
    ticket = s.read()
    assert ticket.status == 'candidate' and ticket.corrections == 1
    assert trace.reads[10:12] == [(b'press tab', 10), (b'press e', 8)]
    assert s.write(ticket, lambda line: line == 'press enter')


@pytest.mark.parametrize('mode', ['always-changing', 'no-final-gap', 'input-overload'])
def test_bounded_stale_without_waiting_for_silence(run, mode):
    s, trace = run

    def update():
        if mode == 'always-changing':
            trace.line = 'finish' if trace.line != 'finish' else 'press tab'
        if mode != 'no-final-gap' or trace.reads[-1][0] == trace.line.encode():
            s.observe(packet(320))

    if mode == 'input-overload':
        trace.during_push = update
    else:
        trace.during_read = update
    ticket = s.read()
    assert ticket.status == 'stale'
    assert max(len(trace.blocks), ticket.passes) == 2 * trace.bridge.text.limit
    assert ticket.arrived_samples == ticket.streamed_samples + 320
    assert not s.write(ticket, lambda _: pytest.fail('stale action'))
    trace.during_read = trace.during_push = lambda: None
    assert s.read().covered_samples == ticket.arrived_samples


def test_interrupt_and_replacement_never_lose_received_observations(run):
    s, trace = run
    for invalidate in (s.read, s.internal, s.interrupt):
        ticket = s.read()
        invalidate()
        assert not s.write(ticket, lambda _: pytest.fail('old offer'))

    def stop():
        s.observe(packet(320, results=('new',)))
        s.interrupt()

    trace.during_read = stop
    ticket = s.read()
    assert ticket.status == 'interrupted' and ticket.arrived_samples == 680
    trace.during_read = lambda: None
    assert s.internal()
    assert trace.blocks[-2:] == [('results', 'audio'), ('internal',)]
    assert all('target' not in b for b in trace.blocks)


def test_offer_identity_one_attempt_and_confirmed_intent_only(run):
    s, trace = run
    ticket = s.read()
    writer = Mock(return_value=False)
    assert not s.write(qi.Readout(**vars(ticket)), writer)
    writer.assert_not_called()
    assert not s.write(ticket, writer)
    assert not s.write(ticket, writer)
    writer.assert_called_once_with(trace.line)
    assert all(e.kind != 'target' for e in s._history._events)
    trace.line = 'finish'
    assert s.write(s.read(), lambda line: line == 'finish')
    assert s._history._events[-1] == trace.bridge.text.past('finish')
    with pytest.raises(RuntimeError, match='finished'):
        s.read()


@pytest.mark.parametrize('outcome', [None, 1, 'exception', 'reentry'])
def test_uncertain_write_is_terminal(run, outcome):
    s, _ = run
    ticket = s.read()

    def write(line):
        if outcome == 'exception':
            raise OSError('unknown')
        if outcome == 'reentry':
            s.observe(packet(1))
        return outcome

    with pytest.raises((OSError, RuntimeError, TypeError)):
        s.write(ticket, write)
    for attempt in (lambda: s.write(ticket, write), s.read, s.internal, s.interrupt, lambda: s.observe(packet(1))):
        with pytest.raises(RuntimeError, match='failed'):
            attempt()
    assert all(e.kind != 'target' for e in s._history._events)


def test_wait_invalid_and_missing_media(run):
    s, trace = run
    empty = trace.bridge.interleave()
    empty.observe(packet(359, screen=True))
    assert empty.read().status == 'missing_media'
    assert empty._trunk.reads == []
    for trace.line, status in [(WAIT, 'wait'), ('bad command', 'invalid'), ('<think>', 'invalid'), ('x' * 20, 'invalid')]:
        ticket = s.read()
        assert ticket.status == status
        assert not s.write(ticket, lambda _: pytest.fail('not an action'))
    assert trace.blocks == [('header', 'image', 'audio')]


@pytest.mark.parametrize('overflow', [packet(1), packet(screen=True), packet(results=('ok',))])
def test_backlog_charged_before_copy_and_across_packet_boundaries(run, overflow):
    s, trace = run
    trace.bridge.budget = len(trace.bridge.text.header) + 8
    s.observe(packet(319, screen=True))
    s.observe(packet(1))
    s.observe(packet(319))
    with pytest.raises(ValueError, match='context'):
        s.observe(overflow)
    if overflow.frame is not None:
        overflow.frame.copy.assert_not_called()
    assert s._arrived == 999 and len(s._inbox) == 4
    assert not trace.blocks


def test_no_double_charge_for_input_in_flight(run):
    s, trace = run
    trace.bridge.budget = len(trace.bridge.text.header) + 8

    def add_second():
        if len(trace.blocks) == 1:
            s.observe(packet(320, screen=True))

    trace.during_push = add_second
    ticket = s.read()
    assert ticket.status == 'candidate' and ticket.covered_samples == 680
    assert trace.blocks == [('header', 'image', 'audio'), ('image', 'audio')]
    assert s._history._used == trace.bridge.budget


def test_report_tokenization_still_checks_actual_budget_before_forward(run):
    s, trace = run
    trace.bridge.budget = len(trace.bridge.text.header) + 5
    s.observe(packet(results=('applied',)))
    with pytest.raises(ValueError, match='context'):
        s.read()
    assert not trace.blocks


@pytest.mark.parametrize('next_step', ['finish', 'read', 'internal', 'observe'])
def test_last_action_does_not_need_another_turn(run, next_step):
    s, trace = run
    trace.line = 'finish' if next_step == 'finish' else 'press tab'
    ref = trace.bridge.session()
    ref.observe(packet(360, screen=True))
    trace.bridge.budget = ref._used
    ref._pending = q.Candidate(trace.line)
    ref.commit(ref._pending)
    assert s.write(s.read(), lambda line: line == trace.line)
    assert s._history._events[-1] == ref._events[-1]
    assert s._history._used == ref._used > trace.bridge.budget
    if next_step == 'finish':
        assert s._history._finished and ref._finished
    else:
        with pytest.raises(ValueError, match='context'):
            {'read': s.read, 'internal': s.internal, 'observe': lambda: s.observe(packet(1))}[next_step]()
        with pytest.raises(RuntimeError, match='failed'):
            s.internal()
    assert trace.blocks == [('header', 'image', 'audio')]
    assert s._history._events[-1] == ref._events[-1]
