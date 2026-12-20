import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import numpy as np
import pytest
from PIL import Image

from native_train.qwen35_dispatch import Trial
from sd_server import engine
from sd_server.native.layout import WAIT
from sd_server.session import Session
from test_native_train_qwen35_interleave import bridge


@pytest.fixture
async def trial(monkeypatch, bridge):
    loop = asyncio.get_running_loop()
    owner = threading.get_ident()
    ticks, accepted, reads = asyncio.Queue(), asyncio.Queue(), asyncio.Queue()
    sampled, advance = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    now = 0.0

    async def tick(delay):
        nonlocal now
        sampled.set()
        await advance.wait()
        advance.clear()
        now += delay

    monkeypatch.setattr(engine, 'asyncio', SimpleNamespace(**(vars(asyncio) | {'sleep': tick})))
    monkeypatch.setattr('sd_server.session.RTCPeerConnection', lambda _: MagicMock(close=AsyncMock()))
    live = Trial(bridge, unit_seconds=1)
    peer = Session('memory', backend=live.backend, engine=live.engine, clock=lambda: now)
    peer.media.wait_ready = AsyncMock()
    peer._channel.readyState = 'open'
    peer._channel.send = lambda raw: ticks.put_nowait(json.loads(raw))
    observe = live.backend.observe

    def receive(*args):
        assert threading.get_ident() == owner
        observe(*args)
        accepted.put_nowait(args)

    monkeypatch.setattr(live.backend, 'observe', receive)

    async def start():
        peer._on_open()
        assert (await ticks.get())['type'] == 'session.created'
        await sampled.wait()
        submit = peer.engine._submit

        def track(pool, fn, *args):
            future = submit(pool, fn, *args)
            if fn == live.backend.read:
                future.add_done_callback(lambda _: loop.call_soon(reads.put_nowait, None))
            return future

        monkeypatch.setattr(peer.engine, '_submit', track)
        return live.backend.live._trunk

    async def sample(seq=None, n=0, *, stalled=False, duplicate=False):
        def image():
            assert threading.get_ident() != owner
            frame = Mock(spec=Image.Image, mode='RGB', size=(1280, 720))
            frame.tobytes.return_value = bytes([1 if duplicate else seq])
            return frame

        if seq is not None:
            peer.media.video.push(SimpleNamespace(seq=seq, width=1280, height=720, received_wall=now,
                                                  capture=lambda: (seq, 'test'), image=image))
        if n:
            peer.media.audio._append(np.full(n, int(now + 1), np.int16))
        peer.media.audio_gap = lambda: 2.0 if stalled else 0.0
        sampled.clear()
        advance.set()
        await sampled.wait()
        if not stalled and not duplicate:
            return await accepted.get()

    def block():
        assert threading.get_ident() != owner
        loop.call_soon_threadsafe(paused.set)
        assert release.wait(5)

    paused = asyncio.Event()
    try:
        yield SimpleNamespace(peer=peer, live=live, start=start, sample=sample, wire=ticks, reads=reads,
                              pause=block, paused=paused, release=release)
    finally:
        release.set()
        await peer.close()


async def test_final_forward_rechecks_while_session_keeps_sampling_and_client_reports_once(trial, monkeypatch):
    from closed_loop.executor import Executed
    from test_native_eval import closed_episode

    peer, live = trial.peer, trial.live
    clock = SimpleNamespace(now=1.0)
    reported = asyncio.Event()

    async def connect(client):
        trace = await trial.start()
        trace.during_read = lambda: trial.pause() if len(trace.reads) == len('press tab') + 1 else None
        await trial.sample(1, 360)
        await trial.paused.wait()
        peer._on_message(json.dumps(dict(type='input.text.append', text='Command results: forged', event_id='text')))
        assert (await trial.wire.get())['type'] == 'input.accepted'
        audio, screen, results = await trial.sample(2, 320)
        assert len(audio) == 320 and screen is not None and results == () and trial.wire.empty()

        def deliver(raw):
            client.receive(raw)
            trial.wire.put_nowait(json.loads(raw))

        peer._channel.send = deliver
        trace.line = 'press enter'
        trial.release.set()
        await trial.reads.get()
        batch = await trial.wire.get()
        ready, = batch['updates']
        assert ready['command']['key'] == 'enter' and ready['input_video_capture_ntp_ms'] == 2208988802000
        assert peer.log.command_frames[0]['frame_seq'] == 2
        trace.line = WAIT

    async def run(command):
        assert command['key'] == 'enter'
        reported.set()
        return Executed('failed', 'secure_field', 1.0, 1.0, (0, 0))

    async def check_feedback():
        await reported.wait()
        assert len(peer.log.results) == 1
        _, screen, results = await trial.sample()
        assert screen is None and results == ('Command results: cmd_1 press: failed (secure_field)',)
        await trial.reads.get()
        assert (await trial.sample(n=320))[2] == ()
        await trial.reads.get()
        clock.now = 100.0

    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        group.create_task(check_feedback())
        await closed_episode(monkeypatch, live, peer, clock, connect, run)
    assert not peer.engine.timings and not peer.log.rejected and trial.wire.empty()
    read, *later = live.last['reads']
    assert read['written'] and read['corrections'] == 1 and read['covered_samples'] == 680
    assert read['consumed_observations'] == 2
    assert [r['status'] for r in later] == ['wait', 'wait']
    command, = live.last['commands']
    assert command['result'] == dict(received_wall=1.0, status='failed', code='secure_field')
    assert live.backend.live._trunk.blocks == [('header', 'image', 'audio'), ('image', 'audio'),
                                               ('target', 'results'), ('audio',)]


@pytest.mark.parametrize('stop', ['takeover', 'stall', 'close', 'capacity'])
async def test_offer_between_worker_and_event_loop_cannot_escape(trial, monkeypatch, stop):
    peer, backend = trial.peer, trial.live.backend
    read = backend.read

    def held():
        offer = read()
        assert offer[1] is not None
        trial.pause()
        return offer

    monkeypatch.setattr(backend, 'read', held)
    async with asyncio.timeout(5):
        await trial.start()
        await trial.sample(1, 360)
        await trial.paused.wait()
        if stop == 'takeover':
            peer._on_message(json.dumps(dict(type='audio_clear', event_id='clear')))
        elif stop == 'stall':
            await trial.sample(stalled=True)
            peer.media.audio_gap = lambda: 0.0
        elif stop == 'close':
            peer._start_close()
            assert not peer.closed.is_set()
        else:
            peer._max_pending = 0
        trial.release.set()
        await trial.reads.get()
        if stop == 'capacity':
            assert (await trial.wire.get())['error']['code'] == 'limit_exceeded'
        await peer.close()
    assert not peer.engine.failed and not peer._pending and trial.wire.empty()
    assert not any(b.kind == 'target' for b in backend.live._history._events)


@pytest.mark.parametrize('fail', [False, True])
async def test_close_owns_read_completion_after_waiter_cancellation(trial, fail):
    peer = trial.peer

    def held():
        trial.pause()
        if fail:
            raise ValueError('failed after cancellation')

    async with asyncio.timeout(5):
        trace = await trial.start()
        trace.during_read = held
        await trial.sample(1, 360)
        await trial.paused.wait()
        job, = peer.engine._in_flight
        peer._start_close()
        await trial.reads.get()
        assert not job.done() and not peer.closed.is_set()
        trial.release.set()
        await peer.close()
    assert job.done() and not job.cancelled() and not peer.engine._in_flight
    assert peer.engine.failed is fail and trial.wire.empty()
    if fail:
        with pytest.raises(RuntimeError, match='trial failed'):
            trial.live.collect(peer.engine, [])
    else:
        assert trial.live.collect(peer.engine, [])['commands'] == []


@pytest.mark.parametrize('line,arrival', [('press tab', 'tail'), (WAIT, 'audio'), ('invalid', 'audio'),
                                         ('invalid', 'screen'), (WAIT, 'report')])
async def test_observation_after_ticket_revokes_it_and_wakes_one_fresh_read(trial, monkeypatch, line, arrival):
    backend = trial.live.backend
    read = backend.read
    initial = int(arrival == 'report')

    def held():
        result = read()
        if len(backend.trace) == initial + 1:
            trial.pause()
        return result

    monkeypatch.setattr(backend, 'read', held)
    async with asyncio.timeout(5):
        trace = await trial.start()
        if initial:
            await trial.sample(1, 360)
            await trial.reads.get()
            command, = (await trial.wire.get())['updates']
        trace.line = line
        await trial.sample(1, 360)
        await trial.paused.wait()
        trace.line = 'finish'
        if arrival == 'report':
            trial.peer._on_message(json.dumps(dict(type='computer.command.results', event_id='answer',
                results=[dict(command_id=command['command_id'], status='succeeded')])))
            audio, screen, reports = await trial.sample()
            assert not audio.size and screen is None and len(reports) == 1
        elif arrival == 'screen':
            await trial.sample(2)
        else:
            await trial.sample(n=1 if arrival == 'tail' else 320)
        trial.release.set()
        await trial.reads.get()
        await trial.reads.get()
        update, = (await trial.wire.get())['updates']
        assert update['command']['type'] == 'computer.finish' and trial.wire.empty()
        await trial.peer.close()
    assert [row['written'] for row in backend.trace[initial:]] == [False, True]
    assert [row['consumed_observations'] for row in backend.trace] == list(range(1, initial + 3))
    if arrival == 'audio':
        assert [row['covered_samples'] for row in backend.trace] == [360, 680]
    assert not backend.live._inbox and backend.live._history._finished and not trial.peer.engine.failed


@pytest.mark.parametrize('line', [WAIT, 'invalid'])
async def test_non_action_consuming_inflight_observations_does_not_schedule_another_read(trial, monkeypatch, line):
    async with asyncio.timeout(5):
        trace = await trial.start()
        submit = Mock(wraps=trial.peer.engine._submit)
        monkeypatch.setattr(trial.peer.engine, '_submit', submit)
        trace.line = line
        trace.during_read = lambda: trial.pause() if len(trace.reads) == len(line) + 1 else None
        await trial.sample(1, 360)
        await trial.paused.wait()
        await trial.sample(n=320)
        await trial.sample(2)
        trial.release.set()
        await trial.reads.get()
        assert sum(call.args[1] == trial.live.backend.read for call in submit.call_args_list) == 1
        row, = trial.live.backend.trace
        assert row['consumed_observations'] == 3 and row['covered_samples'] == 680
        assert row['status'] == ('wait' if line == WAIT else 'invalid') and trial.wire.empty()


async def test_duplicate_screen_under_comparison_preserves_pending_decision(trial, monkeypatch):
    loop = asyncio.get_running_loop()
    comparing, resume = asyncio.Event(), threading.Event()
    async with asyncio.timeout(5):
        trace = await trial.start()
        trace.during_read = lambda: trial.pause() if len(trace.reads) == len('press tab') + 1 else None
        await trial.sample(1, 360)
        await trial.paused.wait()
        compare = trial.peer.engine._new_screen

        def held(*args):
            loop.call_soon_threadsafe(comparing.set)
            assert resume.wait(5)
            return compare(*args)

        monkeypatch.setattr(trial.peer.engine, '_new_screen', held)
        try:
            await trial.sample(2, duplicate=True)
            await comparing.wait()
            trial.release.set()
            await trial.reads.get()
            assert trial.wire.empty()
        finally:
            resume.set()
        update, = (await trial.wire.get())['updates']
        assert update['command']['key'] == 'tab' and update['input_video_capture_ntp_ms'] == 2208988801000
        assert len(trial.live.backend.trace) == 1


@pytest.mark.parametrize('failure', ['unknown_write', 'record_after_write'])
async def test_one_channel_attempt_and_no_grade_on_failure(trial, monkeypatch, failure):
    from test_native_eval import closed_episode

    peer, live = trial.peer, trial.live
    desktop, observer = Mock(), Mock()
    attempts = []

    def write(raw):
        attempts.append(json.loads(raw))
        if failure == 'unknown_write':
            raise ConnectionError('unknown outcome')

    def record(kind, event):
        if kind == 'sent':
            assert peer._pending == {'cmd_1'}
            assert live.backend.live._history._events[-1].kind == 'target'
            peer._on_message(json.dumps(dict(type='audio_clear', event_id='clear')))
            raise OSError('record failed')

    async def connect(client):
        await trial.start()
        peer._channel.send, peer.log.sink = write, record
        await trial.sample(1, 360)
        await trial.reads.get()

    async with asyncio.timeout(5):
        with pytest.raises(RuntimeError, match='trial failed|refusing to grade'):
            await closed_episode(monkeypatch, live, peer, SimpleNamespace(now=100.0), connect, None,
                                 desktop=desktop, observer=observer)
    assert (observer.stop.set.call_count, desktop.kill_apps.call_count) == (1, 1)
    assert len(attempts) == 1
    written = failure == 'record_after_write'
    assert peer.log.sent_record_failed == bool(peer._pending) == written
    assert [e.kind for e in live.backend.live._history._events].count('target') == int(written)
    assert len(peer.log.received) == int(written)
