import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image

from sd_server.protocol import CommandResult
from test_fixed_steps import make_engine


@pytest.fixture
async def engine(monkeypatch):
    async def inline(fn, args):
        return fn(*args)

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, 'run_in_executor', lambda pool, fn, *args: loop.create_task(inline(fn, args)))
    return make_engine()


def frame(engine):
    engine.media.video.push(SimpleNamespace(seq=1, width=10, height=5, received_wall=0, capture=lambda: None,
                                            image=lambda: Image.new('RGB', (10, 5))))


def result(cid):
    return CommandResult(cid, 'skipped', 'stale_context')


def message(cid):
    return f'Command results: {cid}: skipped (stale_context)'


async def consume(engine, pending):
    step = pending.get_nowait()
    await engine._unit(len(engine.timings), step.end, 0, snapshot=step)
    assert not engine.timings[-1].failed
    assert engine.timings[-1].fed == engine.backend.calls[-1].texts
    return engine.backend.calls[-1].texts


@pytest.mark.parametrize('discard', ['interrupt', 'stall'])
async def test_discarded_snapshots_drop_context_but_not_verified_feedback(engine, monkeypatch, discard):
    frame(engine)
    tick = 0
    resume = 4 if discard == 'interrupt' else 5
    engine.config = replace(engine.config, max_lag_units=5)
    engine.clock = lambda: tick * engine.config.unit_seconds
    engine.media.audio_gap = lambda: 2 if discard == 'stall' and tick in (2, 4) else 0
    finished = asyncio.Event()
    prefill = engine.backend.prefill

    def observe(*args):
        prefill(*args)
        if len(engine.backend.calls) == 2:
            finished.set()

    async def advance(delay):
        nonlocal tick
        tick += 1
        if tick in (1, 3):
            engine.add_text(message(str(tick)))
            engine.report([result(str(tick))])
            engine.add_text('discard')
        elif tick in (2, 4) and discard == 'interrupt':
            await engine.interrupt()
        if tick == resume:
            engine.add_text('current')
            engine.report([result('5')])
        elif tick > resume + 1:
            await asyncio.Future()

    monkeypatch.setattr(engine.backend, 'prefill', observe)
    monkeypatch.setattr(asyncio, 'sleep', advance)
    running = asyncio.create_task(engine._run_units())
    try:
        await asyncio.wait_for(finished.wait(), 2)
    finally:
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
    assert engine.skipped_units >= 2
    assert [call.texts for call in engine.backend.calls] == [[message('1'), message('3'), 'current', message('5')], []]


async def test_feedback_cutoff_order_and_batch_survive_no_frame_and_folding(engine):
    pending = asyncio.Queue(maxsize=2)
    engine.add_text('initial context')
    engine.report([result('a')])
    engine._snapshot(pending, 0)
    assert pending.empty()
    await engine.interrupt()
    frame(engine)
    engine.add_text('after')
    engine._snapshot(pending, 1)
    engine._described['b'] = 'move'
    engine.report([result('b'), result('c')])
    engine.add_text('next')
    engine._snapshot(pending, 2)
    assert await consume(engine, pending) == ['initial context', message('a'), 'after']
    engine.add_text('before d')
    engine.report([result('d')])
    engine._snapshot(pending, 3)
    engine.report([result('e')])
    engine.add_text('after e')
    engine._snapshot(pending, 4)
    engine.report([result('later')])
    assert engine.folded_units == 2
    assert await consume(engine, pending) == [
        'Command results: b move: skipped (stale_context); c: skipped (stale_context)',
        'next', 'before d', message('d'), message('e'), 'after e',
    ]
    engine._snapshot(pending, 5)
    assert await consume(engine, pending) == [message('later')]


async def test_interrupt_during_handoff_does_not_replay_delivered_feedback(engine, monkeypatch):
    frame(engine)
    pending = asyncio.Queue()
    engine.report([result('a')])
    engine._snapshot(pending, 1)
    engine.report([result('b')])
    engine._snapshot(pending, 2)
    prefill = engine.backend.prefill

    def interrupt(*args):
        prefill(*args)
        asyncio.create_task(engine.interrupt())
        engine.report([result('c')])

    with monkeypatch.context() as patch:
        patch.setattr(engine.backend, 'prefill', interrupt)
        assert await consume(engine, pending) == [message('a')]
    assert pending.get_nowait().generation != engine.generation
    engine._snapshot(pending, 3)
    assert await consume(engine, pending) == [message('b'), message('c')]
    engine._snapshot(pending, 4)
    assert await consume(engine, pending) == []


async def test_only_successful_add_text_calls_retire_feedback(engine, monkeypatch):
    frame(engine)
    pending = asyncio.Queue()
    engine.report([result('a')])
    engine.report([result('b')])
    engine._snapshot(pending, 1)
    engine.report([result('c')])
    engine._snapshot(pending, 2)
    add = engine.backend.add_text

    def fail_second(text):
        if text == message('b'):
            raise RuntimeError('not accepted')
        add(text)

    with monkeypatch.context() as patch:
        patch.setattr(engine.backend, 'add_text', fail_second)
        await engine._unit(0, 1, 0, snapshot=pending.get_nowait())
    assert engine.timings[0].failed and engine.timings[0].fed == [message('a')]
    await engine._unit(1, 2, 0, snapshot=pending.get_nowait())
    assert engine.timings[1].fed == [message('b'), message('c')]
    assert engine.backend.calls[0].texts == [message('a'), message('b'), message('c')]
