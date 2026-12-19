import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
from PIL import Image

from sd_server.engine import Engine, EngineConfig, UnitTiming
from sd_server.media import MediaConfig, MediaIngest
from sd_server.model.commandlang import FrameRef
from sd_server.model.fake import FakeBackend
from sd_server.session import Session


def make_engine(ring_seconds=30):
    media = MediaIngest(MediaConfig(audio_ring_seconds=ring_seconds))
    engine = Engine(FakeBackend([]), media, AsyncMock(), "", EngineConfig(unit_seconds=0.2, result_frame_wait=0, fixed_steps=True))
    engine._audio_next = 0
    return engine


def sample(engine, queue, seq, pcm):
    if len(pcm):
        engine.media.audio_received_wall = seq * 0.2 - 0.01
    frame = SimpleNamespace(seq=seq, received_wall=seq * 0.2 - 0.02, width=10, height=5, capture=lambda: None, image=lambda: Image.new("RGB", (10, 5)))
    engine.media.video.push(frame)
    engine.media.audio._append(pcm)
    engine.add_text(f"result {seq}")
    engine._snapshot(queue, seq * 0.2)


async def test_decode_lag_cannot_expose_later_audio_frame_or_result():
    engine = make_engine()
    pending = asyncio.Queue()
    for i, size in enumerate((2900, 0, 6700)):
        sample(engine, pending, i, np.full(size, i + 1, np.int16))
    for i in range(3):
        step = pending.get_nowait()
        await engine._unit(i, step.end, 0.4, snapshot=step)
    assert [t.frame_seq for t in engine.timings] == [0, 1, 2]
    assert [t.latest_audio_received_wall for t in engine.timings] == [-0.01, -0.01, 0.39]
    assert [t.audio_samples for t in engine.timings] == [2900, 0, 6700]
    assert [c.texts for c in engine.backend.calls] == [["result 0"], ["result 1"], ["result 2"]]
    assert [c.audio_samples for c in engine.backend.calls] == [2900, None, 6700]
    assert [round(t.audio_rms * 32768) for t in engine.timings] == [1, 0, 3]


def test_many_variable_packets_and_queue_overflow_preserve_every_sample_and_result_once():
    engine = make_engine()
    pending = asyncio.Queue(maxsize=3)
    sizes = [3200, 2560, 0, 7040, 3520, 2880] * 100
    pcm = np.arange(sum(sizes), dtype=np.int16)
    heard, results = [], []
    offset = 0
    for i, size in enumerate(sizes):
        sample(engine, pending, i, pcm[offset:offset + size])
        offset += size
        if i % 6 == 5:
            while not pending.empty():
                step = pending.get_nowait()
                results.extend(step.texts)
                heard.append(engine._audio_until(step.audio_end))
            assert engine._audio_next == offset
    assert engine.folded_units == engine.skipped_units == 300 and engine.overwritten_samples == 0
    np.testing.assert_array_equal(np.concatenate(heard), pcm.astype(np.float32) / 32768)
    assert results == [f"result {i}" for i in range(600)]


def test_audio_overrun_is_counted_even_for_completely_overwritten_step():
    engine = make_engine(ring_seconds=0.2)
    pending = asyncio.Queue()
    for i in range(3):
        sample(engine, pending, i, np.ones(2400, np.int16))
    chunks = [engine._audio_until(pending.get_nowait().audio_end) for _ in range(3)]
    assert chunks[0] is None
    assert len(chunks[1]) == 800 and len(chunks[2]) == 2400
    assert engine.overwritten_samples == 4000


@pytest.fixture
async def command_session(monkeypatch):
    monkeypatch.setattr("sd_server.session.RTCPeerConnection", MagicMock())
    config = EngineConfig(unit_seconds=0.2, result_frame_wait=0, fixed_steps=True)
    backend = FakeBackend([])
    session = Session("fixed", backend=backend, engine=config, max_pending=2)
    session._pc.close = AsyncMock()
    session._channel.readyState = "open"
    sent = asyncio.Queue()
    session._channel.send = lambda raw: sent.put_nowait(json.loads(raw))
    engine = session.engine = Engine(backend, session.media, session._emit_updates, "", config)
    delivery = asyncio.create_task(engine._deliver())
    try:
        yield session, sent
    finally:
        delivery.cancel()
        async with asyncio.timeout(2):
            await asyncio.gather(delivery, return_exceptions=True)
            await session.close()


async def enqueue(session, line):
    engine = session.engine
    ref = FrameRef(12345, 10, 5)
    updates = engine.parser.feed(line, ref) + engine.parser.finish_line()
    await engine._send(updates, UnitTiming(0, 0, 0, 12345), ref, Image.new("RGB", (10, 5)))


def clear(session, event_id="clear"):
    session._on_message(json.dumps({"type": "audio_clear", "event_id": event_id}))


async def test_clear_precedes_delivery_of_an_already_queued_action(command_session):
    session, sent = command_session
    await enqueue(session, "press enter")
    clear(session)
    await asyncio.sleep(0)
    await enqueue(session, "press tab")
    first = await asyncio.wait_for(sent.get(), 1)
    assert first["batch_seq"] == 1
    assert [u["command"]["key"] for u in first["updates"]] == ["tab"]


@pytest.mark.parametrize("interrupt", ["audio_clear", "interrupted", None])
async def test_result_releasing_capacity_must_not_resume_a_cancelled_action(command_session, interrupt):
    session, sent = command_session
    for _ in range(2):
        await enqueue(session, "move 50,50")
        batch = await asyncio.wait_for(sent.get(), 1)
    await enqueue(session, "press enter")
    assert (await asyncio.wait_for(sent.get(), 1))["error"]["code"] == "limit_exceeded"
    if interrupt == "audio_clear":
        clear(session)
        await asyncio.sleep(0)
    result = {"command_id": batch["updates"][0]["command_id"], "status": "succeeded"}
    if interrupt == "interrupted":
        result.update(status="interrupted", code="user_input")
    session._on_message(json.dumps({"type": "computer.command.results", "event_id": "result", "results": [result]}))
    assert not session.log.rejected
    if interrupt:
        await asyncio.sleep(0)
        await enqueue(session, "press tab")
    next_batch = await asyncio.wait_for(sent.get(), 1)
    assert next_batch["batch_seq"] == 3
    assert [u["command"]["key"] for u in next_batch["updates"]] == ["tab" if interrupt else "enter"]


async def test_clear_unblocks_new_action_without_waiting_for_a_click_result(command_session):
    session, sent = command_session
    await enqueue(session, "click 50,50")
    click = await asyncio.wait_for(sent.get(), 1)
    await enqueue(session, "press enter")
    assert (await asyncio.wait_for(sent.get(), 1))["error"]["code"] == "limit_exceeded"
    clear(session)
    clear(session, "again")
    await asyncio.sleep(0)
    await enqueue(session, "move 100,100")
    move = await asyncio.wait_for(sent.get(), 1)
    assert move["batch_seq"] == click["batch_seq"] + 1
    assert [u["command"]["type"] for u in move["updates"]] == ["computer.move"]
