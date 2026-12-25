import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from sd_server import app
from sd_server.engine import Engine, EngineConfig, UnitTiming
from sd_server.model.commandlang import FrameRef
from sd_server.model.fake import FakeBackend
from sd_server.session import Session

from conftest import TOKEN, request_body

REF = FrameRef(123, 10, 5)


@pytest.fixture
def peer(monkeypatch):
    def make(*args):
        return MagicMock(close=AsyncMock())

    monkeypatch.setattr("sd_server.session.RTCPeerConnection", make)
    monkeypatch.setattr(Session, "negotiate", AsyncMock(return_value="answer"))


async def offer(service):
    body = request_body("m=video mock\r\nm=application mock\r\n")
    return await app._signal(SimpleNamespace(app=service, headers={"Authorization": f"Bearer {TOKEN}"},
                                             content_type="application/json", read=AsyncMock(return_value=body)))


async def test_shutdown_and_cancellation_during_independent_negotiations(peer, monkeypatch):
    negotiating = asyncio.Queue()

    async def negotiate(session, offer):
        negotiating.put_nowait(session)
        await asyncio.Future()

    monkeypatch.setattr(Session, "negotiate", negotiate)
    service = app.create_app(max_sessions=2, backend=lambda: FakeBackend([]))
    async with asyncio.timeout(3):
        a = asyncio.create_task(offer(service))
        first = await negotiating.get()
        first.media.audio_gap = lambda: 100.0
        b = asyncio.create_task(offer(service))
        second = await negotiating.get()
        assert first._backend is not second._backend
        assert (await offer(service)).status == 503
        a.cancel()
        with pytest.raises(asyncio.CancelledError):
            await a
        assert list(service[app.SESSIONS].values()) == [second]
        await app._close_sessions(service)
        assert (await b).status == 503
        assert (await offer(service)).status == 503
        assert not service[app.SESSIONS]
        for session in (first, second):
            session._pc.close.assert_awaited_once()
            session._on_open()
            assert not session.opened.is_set()


async def test_failed_offer_releases_the_slot_before_reply(peer):
    service = app.create_app(max_sessions=1)
    Session.negotiate.side_effect = [ValueError("bad SDP"), "answer"]
    assert (await offer(service)).status == 400
    assert not service[app.SESSIONS]
    assert (await offer(service)).status == 200
    await app._close_sessions(service)


async def test_offer_closed_by_its_own_negotiation_cannot_be_published(peer, monkeypatch):
    async def negotiate(session, offer):
        await session.close()
        return "answer"

    monkeypatch.setattr(Session, "negotiate", negotiate)
    service = app.create_app(max_sessions=1)
    async with asyncio.timeout(3):
        assert (await offer(service)).status == 503
        assert not service[app.SESSIONS]


async def test_one_backend_accepts_only_one_of_two_offers_at_once(peer):
    service = app.create_app(max_sessions=1, backend=lambda: FakeBackend([]))
    async with asyncio.timeout(3):
        replies = await asyncio.gather(offer(service), offer(service))
        assert sorted(reply.status for reply in replies) == [200, 503]
        await app._close_sessions(service)


@pytest.mark.parametrize("stage", ["reset", "prefill", "generate"])
async def test_cancelled_eviction_keeps_ownership_until_worker_exits(peer, monkeypatch, stage):
    loop = asyncio.get_running_loop()
    started, interrupted = asyncio.Event(), asyncio.Event()
    release, exited = threading.Event(), threading.Event()
    backend = FakeBackend(["press enter\n"])
    original = getattr(backend, stage)

    def block(*args):
        loop.call_soon_threadsafe(started.set)
        assert release.wait(5)
        exited.set()
        return original(*args)

    monkeypatch.setattr(backend, stage, block)
    monkeypatch.setattr(backend, "interrupt", interrupted.set)
    service = app.create_app(max_sessions=1, backend=lambda: backend, engine=EngineConfig(unit_seconds=0.01))
    async with asyncio.timeout(4):
        assert (await offer(service)).status == 200
        old, = service[app.SESSIONS].values()
        old.media.wait_ready = AsyncMock()
        old.media.video.push(SimpleNamespace(seq=1, received_wall=0, capture=lambda: None, capture_unix=None,
                                             width=10, height=5, image=lambda: Image.new("RGB", (10, 5))))
        old._channel.readyState = "open"
        old._on_open()
        try:
            await started.wait()
            old.media.audio_gap = lambda: 100.0
            eviction = asyncio.create_task(offer(service))
            await interrupted.wait()
            eviction.cancel()
            with pytest.raises(asyncio.CancelledError):
                await eviction
            assert (await offer(service)).status == 503
            assert not exited.is_set() and not old.closed.is_set()
            assert list(service[app.SESSIONS].values()) == [old]
        finally:
            release.set()
            await asyncio.gather(old.close(), old.close())
        assert exited.is_set() and not service[app.SESSIONS]
        old._pc.close.assert_awaited_once()
        assert not old.log.command_frames
        assert (await offer(service)).status == 200
        await app._close_sessions(service)


def put(session, text):
    engine = session.engine
    engine._send(engine.parser.feed(text, REF), UnitTiming(0, 0, 0, 123), REF, Image.new("RGB", (10, 5)))


@pytest.fixture
async def commands(peer):
    session = Session("commands", max_pending=3)
    session._channel.readyState = "open"
    sent = asyncio.Queue()
    session._channel.send = lambda raw: sent.put_nowait(json.loads(raw))
    engine = session.engine = Engine(FakeBackend([]), session.media, session._emit_updates, "")

    async def feed(text):
        put(session, text)
        return await asyncio.wait_for(sent.get(), 2)

    session._spawn(engine._deliver())
    try:
        yield session, feed, sent
    finally:
        await session.close()


async def test_a_clear_drops_an_action_that_is_already_queued(commands):
    session, feed, sent = commands
    put(session, "press enter\n")
    session._handle({"type": "audio_clear", "event_id": "clear"})
    batch = await feed("press tab\n")
    assert batch["batch_seq"] == 1 and [u["command"]["key"] for u in batch["updates"]] == ["tab"]


@pytest.mark.parametrize("interrupt", ["audio_clear", "interrupted", None])
async def test_a_result_that_makes_room_does_not_bring_back_a_cancelled_action(commands, interrupt):
    session, feed, sent = commands
    await feed("move 0,0\nmove 1,1\nmove 2,2\n")
    assert (await feed("press enter\n"))["error"]["code"] == "limit_exceeded"
    if interrupt == "audio_clear":
        session._handle({"type": "audio_clear", "event_id": "clear"})
        await asyncio.sleep(0)
    result = {"command_id": "cmd_3", "status": "succeeded"} | ({"status": "interrupted", "code": "user_input"} if interrupt == "interrupted" else {})
    session._handle({"type": "computer.command.results", "event_id": "results", "results": [result]})
    if interrupt:
        await asyncio.sleep(0)
        put(session, "press tab\n")
    batch = await asyncio.wait_for(sent.get(), 2)
    assert batch["batch_seq"] == 2 and [u["command"]["key"] for u in batch["updates"]] == ["tab" if interrupt else "enter"]


async def test_a_clear_lets_new_actions_through_without_the_result_of_a_click(commands):
    session, feed, sent = commands
    await feed("move 0,0\nclick 2,2\n")
    assert (await feed("press enter\n"))["error"]["code"] == "limit_exceeded"
    for event in ["clear", "again"]:
        session._handle({"type": "audio_clear", "event_id": event})
    await asyncio.sleep(0)
    batch = await feed("move 3,3\n")
    assert batch["batch_seq"] == 2 and [u["command"]["type"] for u in batch["updates"]] == ["computer.move"]


@pytest.mark.parametrize("current, interrupted", [
    ([("skipped", "stale_context"), ("skipped", "stale_context")], False),
    ([("skipped", "stale_context"), ("skipped", "user_input")], True),
    ([("skipped", "user_input"), ("skipped", "user_input")], True),
    ([("interrupted", "cancelled"), ("skipped", "cancelled")], False),
    ([("interrupted", "cancelled"), ("interrupted", "user_input")], True),
    ([("interrupted", "other"), ("skipped", "cancelled")], True),
])
async def test_only_current_takeover_results_invalidate_a_blocked_click(commands, current, interrupted):
    session, feed, sent = commands
    await feed("move 0,0\n")
    session._handle({"event_id": "clear", "type": "audio_clear"})
    await feed("move 1,1\nmove 2,2\n")
    assert (await feed("click 3,3\n"))["error"]["code"] == "limit_exceeded"
    assert session._last_press is None
    assert set(session.engine._described) == {"cmd_1", "cmd_2", "cmd_3"}
    results = [{"command_id": "cmd_1", "status": "interrupted", "code": "user_input"}]
    results.extend({"command_id": f"cmd_{n}", "status": status, "code": code} for n, (status, code) in enumerate(current, 2))
    session._handle({"type": "computer.command.results", "event_id": "results", "results": results})
    assert session.engine.backend.interrupts == 1 + interrupted
    assert [r.command_id for r in session.log.results] == ["cmd_1", "cmd_2", "cmd_3"]
    assert not session.engine._described
    batch = await feed("press tab\n") if interrupted else await asyncio.wait_for(sent.get(), 2)
    expected = "cmd_5" if interrupted else "cmd_4"
    assert [u["command_id"] for u in batch["updates"]] == [expected]
    assert session._pending == set(session.engine._described) == {expected}
    assert [u["command_id"] for u in session.log.command_frames] == ["cmd_1", "cmd_2", "cmd_3", expected]


@pytest.mark.parametrize("published", [False, True])
async def test_only_a_published_begin_gets_cancelled_when_ready_is_blocked(commands, published):
    session, feed, sent = commands
    await feed("move 0,0\nclick 1,1\n")
    if published:
        assert (await feed('type "h'))["updates"][0]["op"] == "begin"
    blocked = await feed('i"\n' if published else 'type "hi"\n')
    assert blocked["error"]["code"] == "limit_exceeded"
    for event in ["clear", "again"]:
        session._handle({"type": "audio_clear", "event_id": event})
    if published:
        cancel = await asyncio.wait_for(sent.get(), 2)
        assert cancel["updates"] == [{"op": "cancelled", "command_id": "cmd_3", "command": {"type": "computer.text"},
                                      "input_video_capture_ntp_ms": 123}]
    assert session._last_press == "cmd_2" and not session._settles
    assert (await feed("move 2,2\n"))["updates"][0]["command_id"] == "cmd_4"
    assert session._pending == set(session.engine._described) == {"cmd_1", "cmd_2", "cmd_4"}
    assert [u["op"] for u in session.log.command_frames if u["command_id"] == "cmd_3"] == (["begin", "delta", "cancelled"] if published else [])


