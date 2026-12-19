import asyncio
import json
from contextlib import asynccontextmanager
from itertools import count
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from sd_server.engine import EngineConfig
from sd_server.media import MediaConfig
from sd_server.model.fake import FakeBackend
from sd_server.session import Session


FIRST = "Command results: cmd_1 press: skipped (stale_context)"
SECOND = "Command results: cmd_2 press: skipped (stale_context)"


class Playback:
    def __init__(self, monkeypatch, old_action):
        self.now = 0.0
        self.events = count()
        self.advance, self.sampled = asyncio.Event(), asyncio.Event()
        self.blocked, self.resume, self.ran = asyncio.Event(), asyncio.Event(), asyncio.Event()
        self.resume.set()
        self.sent, self.commands = [], asyncio.Queue()
        self.backend = FakeBackend(["press left\npress right\n", old_action, "press tab\n"])
        monkeypatch.setattr("sd_server.session.RTCPeerConnection", MagicMock())
        monkeypatch.setattr(asyncio, "sleep", self.sleep)
        monkeypatch.setattr(asyncio.get_running_loop(), "run_in_executor", self.submit)
        self.session = Session("feedback", backend=self.backend, clock=lambda: self.now,
                               engine=EngineConfig(fixed_steps=True, unit_seconds=1), media=MediaConfig(clock_sync_timeout=0))
        self.session._pc.close = AsyncMock()
        self.session._channel.readyState = "open"
        self.session._channel.send = self.record
        self.session.media.video.push(SimpleNamespace(seq=1, received_wall=0, width=10, height=5,
                                                      capture=lambda: None, image=lambda: Image.new("RGB", (10, 5))))

    async def sleep(self, delay):
        self.sampled.set()
        await self.advance.wait()
        self.advance.clear()
        self.now += delay

    async def sample(self, *, stalled=False):
        self.session.media.audio_gap = lambda: 2.0 if stalled else 0.0
        self.sampled.clear()
        self.advance.set()
        await self.sampled.wait()

    def submit(self, pool, fn, *args):
        async def run():
            if not self.resume.is_set():
                self.blocked.set()
                await self.resume.wait()
            result = fn(*args)
            self.ran.set()
            return result

        return asyncio.create_task(run())

    def record(self, raw):
        event = json.loads(raw)
        self.sent.append(event)
        if event["type"] == "computer.commands":
            self.commands.put_nowait(event["updates"])

    def send(self, kind, **fields):
        event = {"type": kind, "event_id": str(next(self.events)), **fields}
        self.session._on_message(json.dumps(event))
        assert not [e for e in self.sent if e["type"] == "error"]
        if kind == "input.text.append":
            assert self.sent[-1]["type"] == "input.accepted" and self.sent[-1]["client_event_id"] == event["event_id"]

    def report(self, command_id):
        result = {"command_id": command_id, "status": "skipped", "code": "stale_context"}
        self.send("computer.command.results", results=[result])

    async def catch_up(self):
        while self.backend.calls[-1].t < self.now:
            self.ran.clear()
            await self.ran.wait()

    async def check(self, *expected, clear_after=False):
        self.resume.set()
        await self.commands.get()
        await self.catch_up()
        if clear_after:
            self.send("audio_clear")
        await self.sample()
        await self.catch_up()
        updates = [u for event in self.sent for u in event.get("updates", [])]
        assert [(u["command_id"], u["op"], u["command"]["key"]) for u in updates] == [
            ("cmd_1", "ready", "left"), ("cmd_2", "ready", "right"), ("cmd_3", "ready", "tab")]
        assert [(call.t, call.texts) for call in self.backend.calls] == [(1, []), (2, []), *expected, (self.now, [])]


@asynccontextmanager
async def paused_decode(monkeypatch, old_action=None):
    stream = Playback(monkeypatch, old_action)
    async with asyncio.timeout(3):
        try:
            stream.session._on_open()
            await stream.sampled.wait()
            await stream.sample()
            assert [u["command_id"] for u in await stream.commands.get()] == ["cmd_1", "cmd_2"]
            stream.resume.clear()
            await stream.sample()
            await stream.blocked.wait()
            yield stream
        finally:
            stream.resume.set()
            await stream.session.close()


@pytest.mark.parametrize("fold", [False, True])
async def test_receipts_wait_for_their_own_sample_and_survive_folding(monkeypatch, fold):
    async with paused_decode(monkeypatch) as stream:
        await stream.sample()
        stream.report("cmd_1")
        await stream.sample()
        stream.report("cmd_2")
        await stream.sample()
        if fold:
            await stream.sample()
            await stream.check((6, [FIRST, SECOND]))
        else:
            await stream.check((3, []), (4, [FIRST]), (5, [SECOND]))


@pytest.mark.parametrize("drop", ["stall", "audio_clear"])
async def test_dropped_sample_recovers_receipt_but_not_identical_client_text(monkeypatch, drop):
    async with paused_decode(monkeypatch, "press enter\n" if drop == "audio_clear" else None) as stream:
        stream.send("input.text.append", text=FIRST)
        stream.report("cmd_1")
        await stream.sample()
        if drop == "stall":
            await stream.sample(stalled=True)
        else:
            stream.send("audio_clear")
        await stream.sample()
        stream.report("cmd_2")
        await stream.sample()
        recovered = 5 if drop == "stall" else 4
        await stream.check((recovered, [FIRST]), (recovered + 1, [SECOND]))


async def test_clear_before_sampling_and_after_delivery_preserves_only_real_receipts(monkeypatch):
    async with paused_decode(monkeypatch, "press enter\n") as stream:
        stream.send("input.text.append", text=SECOND)
        await stream.sample()
        stream.report("cmd_1")
        stream.send("audio_clear")
        await stream.sample()
        stream.report("cmd_2")
        await stream.sample()
        await stream.check((4, [FIRST]), (5, [SECOND]), clear_after=True)


async def test_repeated_clear_and_resampling_deliver_both_batches_once_in_order(monkeypatch):
    async with paused_decode(monkeypatch, "press enter\n") as stream:
        stream.report("cmd_1")
        await stream.sample()
        stream.send("audio_clear")
        await stream.sample()
        stream.report("cmd_2")
        await stream.sample()
        stream.send("audio_clear")
        await stream.sample()
        await stream.sample()
        await stream.check((6, [FIRST, SECOND]), (7, []))
