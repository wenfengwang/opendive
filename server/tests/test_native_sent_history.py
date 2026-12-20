import asyncio
import json
import re
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
from PIL import Image

from sd_server.native import backend
from sd_server.native.layout import WAIT
from sd_server.session import Session

from test_native_backend import Encoder, setup


MOVE, CLICK, TYPE, TAB = "move 100,100", "click 250,500", 'type "draft"', "press tab"
COMMANDS = {
    MOVE: {"type": "computer.move", "x": {"absolute": 10}, "y": {"absolute": 5}},
    CLICK: {"type": "computer.click", "button": "left", "at": [25, 25]},
    TYPE: {"type": "computer.text", "text": "draft"},
    TAB: {"type": "computer.press", "key": "tab"},
    "finish": {"type": "computer.finish"},
}


class Markers(Encoder):
    def image(self, frame):
        return (1000 + frame.getpixel((0, 0))[0],), None

    def audio(self, samples):
        return (2000 + round(samples[-1] * 32768),), None

    def results(self, texts):
        return (3, *(3000 + b for text in texts for b in (text + "\n").encode()))


def actions(ids):
    return tuple(line for line in re.findall(r"[ -~]+", "".join(map(chr, ids))) if line != WAIT)


@dataclass(frozen=True)
class Observation:
    sent: tuple[str, ...]
    history: tuple[str, ...]
    model_input: tuple[str, ...]
    results: tuple[str, ...]

    def check(self, *sent, results=()):
        assert self.sent == sent
        assert self.results == results
        assert self.model_input == self.history == self.sent, self


@pytest.fixture(params=["turns", "segments"])
async def native(request, setup, monkeypatch):
    monkeypatch.setattr(backend, "MiniCPMEncoder", Markers)
    monkeypatch.setattr("sd_server.session.RTCPeerConnection", MagicMock(return_value=MagicMock(close=AsyncMock())))
    policy = backend.NativeBackend(layout=request.param)
    config = policy.engine_config()
    now = 0.0
    peer = Session("memory", backend=policy, clock=lambda: now, engine=config, max_pending=2)
    peer.media.wait_ready = AsyncMock()
    loop = asyncio.get_running_loop()
    sampling, advance = asyncio.Event(), asyncio.Event()
    jobs, wire = asyncio.Queue(), asyncio.Queue()
    delivered, observations = [], []

    async def tick(delay):
        nonlocal now
        sampling.set()
        await advance.wait()
        advance.clear()
        now += delay

    def submit(pool, fn, *args):
        done = loop.create_future()
        jobs.put_nowait(lambda: done.set_result(fn(*args)))
        return done

    async def work():
        job = await asyncio.wait_for(jobs.get(), 2)
        job()

    def receive(raw):
        event = json.loads(raw)
        delivered.extend(u for u in event.get("updates", ()) if u["op"] == "ready")
        wire.put_nowait(event)

    decoder = setup.llm

    def forward(**inputs):
        if (embeddings := inputs.get("inputs_embeds")) is not None:
            ids = [*(inputs["past_key_values"] or ()), *embeddings[0]]
            seq = len(observations) + 1
            assert ids[-2:] == [1000 + seq, 2000 + seq]
            sent = []
            for update in delivered:
                line, = (key for key, command in COMMANDS.items() if command == update["command"])
                sent.append(line)
            history = (i for turn in policy._stream._history for b in turn if b.kind == "target" for i in b.ids)
            results = bytes(i - 3000 for i in ids if i >= 3000).decode().splitlines()
            observations.append(Observation(tuple(sent), actions(history), actions(ids), tuple(results)))
        return decoder(**inputs)

    setup.llm = forward
    monkeypatch.setattr(asyncio, "sleep", tick)
    monkeypatch.setattr(loop, "run_in_executor", submit)
    peer._channel.readyState, peer._channel.send = "open", receive

    async def step(line=WAIT):
        seq = len(observations) + 1
        at = seq * config.unit_seconds
        peer.media.video.push(SimpleNamespace(seq=seq, received_wall=at, width=100, height=50,
            capture=lambda: (at, "test"), image=lambda: Image.new("RGB", (100, 50), (seq, 0, 0))))
        peer.media.audio_received_wall = at
        peer.media.audio._append(np.full(3200, seq, np.int16))
        decoder.tokens = ([0] if policy._stream.readout else []) + [*map(ord, line), 1]
        advance.set()
        await work()
        # The worker posts events with call_soon_threadsafe. Decode is done, but delivery cannot run until we yield.
        assert len(observations) == seq and policy.trace[-1]["line"] == line
        return observations[-1]

    async def send(line):
        observation = await step(line)
        event = await asyncio.wait_for(wire.get(), 2)
        assert event["type"] == "computer.commands"
        assert [u["command"] for u in event["updates"] if u["op"] == "ready"] == [COMMANDS[line]]
        return observation

    def message(kind, **fields):
        peer._on_message(json.dumps(dict(type=kind, event_id=f"input_{len(peer.log.received)}", **fields)))
        assert not peer.log.rejected

    def report(index, status, **fields):
        cid = delivered[index]["command_id"]
        message("computer.command.results", results=[dict(command_id=cid, status=status, **fields)])
        return cid

    try:
        peer._on_open()
        assert (await asyncio.wait_for(wire.get(), 2))["type"] == "session.created"
        await work()
        await asyncio.wait_for(sampling.wait(), 2)
        yield SimpleNamespace(step=step, send=send, wire=wire, message=message, report=report)
    finally:
        await asyncio.wait_for(peer.close(), 2)
        policy.close()


async def test_sent_actions_precede_their_results_and_survive_a_skip(native):
    (await native.send(MOVE)).check()
    (await native.send(TYPE)).check(MOVE)
    (await native.step()).check(MOVE, TYPE)
    move = native.report(0, "skipped", code="stale_context")
    results = (f"Command results: {move} move: skipped (stale_context)",)
    (await native.send(CLICK)).check(MOVE, TYPE, results=results)
    (await native.step()).check(MOVE, TYPE, CLICK, results=results)
    text = native.report(1, "succeeded")
    (await native.step()).check(MOVE, TYPE, CLICK, results=(*results, f"Command results: {text} type 5 characters: succeeded"))


@pytest.mark.parametrize("candidate, interrupt", [(CLICK, "audio_clear"), (TYPE, "interrupted"), ("finish", "skipped")])
async def test_interrupt_after_decode_keeps_only_the_action_already_sent(native, candidate, interrupt):
    await native.send(MOVE)
    await native.step(candidate)
    if interrupt == "audio_clear":
        native.message("audio_clear")
        results = ()
    else:
        move = native.report(0, interrupt, code="user_input")
        results = (f"Command results: {move} move: {interrupt} (user_input)",)
    observation = await native.send(TAB)
    observation.check(MOVE, results=results)
    (await native.step()).check(MOVE, TAB, results=results)


@pytest.fixture
async def blocked(native):
    await native.send(MOVE)
    await native.send(TYPE)
    await native.step(CLICK)
    assert (await asyncio.wait_for(native.wire.get(), 2))["error"]["code"] == "limit_exceeded"
    return native


async def test_session_delivers_one_withdrawal_at_capacity_and_only_real_receipts(native):
    await native.send(MOVE)
    await native.send(TYPE)
    (await native.step("<cancel>")).check(MOVE, TYPE)
    event = await asyncio.wait_for(native.wire.get(), 2)
    assert event["updates"] == [{"op": "cancelled", "command_id": cid} for cid in ("cmd_1", "cmd_2")]
    native.report(0, "interrupted", code="cancelled")
    native.report(1, "skipped", code="cancelled")
    observation = await native.send(TAB)
    assert observation.sent == (MOVE, TYPE)
    assert observation.model_input == observation.history == (MOVE, TYPE, "<cancel>")
    assert observation.results == ("Command results: cmd_1 move: interrupted (cancelled)",
                                   "Command results: cmd_2 type 5 characters: skipped (cancelled)")


async def test_fresh_observation_reaches_model_without_waiting_for_capacity(blocked):
    (await blocked.step()).check(MOVE, TYPE)


async def test_takeover_frees_capacity_without_committing_the_blocked_click(blocked):
    move = blocked.report(0, "interrupted", code="user_input")
    results = (f"Command results: {move} move: interrupted (user_input)",)
    observation = await blocked.send(TAB)
    observation.check(MOVE, TYPE, results=results)
    (await blocked.step()).check(MOVE, TYPE, TAB, results=results)
