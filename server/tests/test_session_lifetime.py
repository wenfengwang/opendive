import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from sd_server import app
from sd_server.engine import EngineConfig
from sd_server.model.fake import FakeBackend
from sd_server.session import Session

from conftest import TOKEN, request_body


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


async def test_offer_closed_by_its_own_negotiation_cannot_be_published(peer, monkeypatch):
    async def negotiate(session, offer):
        await session.close()
        return "answer"

    monkeypatch.setattr(Session, "negotiate", negotiate)
    service = app.create_app(max_sessions=1)
    async with asyncio.timeout(3):
        assert (await offer(service)).status == 503
        assert not service[app.SESSIONS]


@pytest.mark.parametrize("stage", ["reset", "prefill", "generate"])
@pytest.mark.parametrize("fixed", [False, True])
async def test_cancelled_eviction_keeps_ownership_until_worker_exits(peer, monkeypatch, stage, fixed):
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
    service = app.create_app(max_sessions=1, backend=lambda: backend, engine=EngineConfig(unit_seconds=0.01, fixed_steps=fixed))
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
