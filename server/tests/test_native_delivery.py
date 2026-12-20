import asyncio
import base64
import io
import json
from dataclasses import replace
from itertools import count
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
from PIL import Image

from native_eval import osworld, osworld_client
from native_eval.timing import Live
from sd_server.engine import Engine
from sd_server.native.backend import NativeBackend
from sd_server.native.layout import CANCEL, IGNORE, WAIT, SegmentStream, Step, Stream, training_windows
from sd_server.session import Session

from test_native_backend import Encoder, setup


class Playback:
    def __init__(self, policy):
        self.policy = policy
        self.before_delivery = None
        self.decoder = policy.model.llm
        policy.model.llm = self.forward
        self.events = count()
        self.frame = Image.new("RGB", (100, 50))

    def start(self, capacity=128):
        self.policy.reset("")
        config = self.policy.config
        layout = SegmentStream if config.layout == "segments" else Stream
        self.reference = layout(Encoder(None, None, config), config.context, config.max_output)
        self.wire = []
        self.peer = Session("memory", backend=self.policy, max_pending=capacity)
        self.peer._channel.readyState = "open"
        self.peer._channel.send = lambda raw: self.wire.append(json.loads(raw))
        self.peer.media.video.push(SimpleNamespace(seq=1, width=100, height=50, received_wall=1,
                                                   capture=lambda: (1, "test"), image=lambda: self.frame))
        self.engine = self.peer.engine = Engine(self.policy, self.peer.media, self.peer._emit_updates, "",
                                                self.policy.engine_config(), withdraw_inputs=self.peer._withdraw_inputs)
        self.engine._audio_next = 0

    def submit(self, pool, work, *args):
        done = asyncio.get_running_loop().create_future()
        done.set_result(work(*args))
        if self.before_delivery:
            self.before_delivery()
        return done

    def forward(self, **inputs):
        if (embeddings := inputs.get("inputs_embeds")) is not None:
            self.observed = [*(inputs["past_key_values"] or ()), *embeddings[0]]
            stream = self.policy._stream
            self.history = [*stream.encoder.header, *(i for turn in stream._history for block in turn for i in block.ids)]
        return self.decoder(**inputs)

    async def step(self, line=WAIT, *, sent=True, before_delivery=None):
        index = len(self.engine.timings)
        end = (index + 1) * self.engine.config.unit_seconds
        pending = asyncio.Queue()
        self.engine._snapshot(pending, end)
        self.before_delivery = before_delivery
        self.decoder.tokens = ([0] if self.reference.readout else []) + [*map(ord, line), 1]
        self.observed = None
        async with asyncio.timeout(2):
            await self.engine._unit(index, end, 0, snapshot=pending.get_nowait())
        timing = self.engine.timings[-1]
        assert not timing.failed and self.engine._outbox.empty()
        step = Step(np.empty(0, np.float32), self.frame if index == 0 else None, tuple(timing.fed))
        prefix = self.reference.observe(step)
        assert self.history == self.observed == [i for b in prefix.blocks for i in b.ids]
        assert self.policy.trace[-1]["reset"] == prefix.reset
        expected = line.replace("~", "a") if sent else WAIT
        if self.reference.readout:
            self.reference.supervise(expected)
        else:
            self.reference.finish(expected)
        return timing.fed

    def message(self, kind, **fields):
        self.peer._on_message(json.dumps(dict(type=kind, event_id=str(next(self.events)), **fields)))

    def report(self, cid, status="succeeded", **fields):
        self.message("computer.command.results", results=[dict(command_id=cid, status=status, **fields)])


@pytest.fixture(params=["turns", "segments"])
async def live(request, setup, monkeypatch):
    monkeypatch.setattr("sd_server.session.RTCPeerConnection", lambda *a: MagicMock(close=AsyncMock()))
    playback = Playback(NativeBackend(layout=request.param))
    monkeypatch.setattr(asyncio.get_running_loop(), "run_in_executor", playback.submit)
    try:
        yield playback
    finally:
        await playback.peer.close()
        playback.policy.close()


async def test_closed_and_line_terminated_text_are_single_batches(live):
    live.start()
    for n, (verb, kind, closing) in enumerate([
        ("type", "computer.text", '"'), ("say", "computer.label", '"'),
        ("type", "computer.text", ""), ("say", "computer.label", ""),
    ], 1):
        await live.step(f'{verb} "abc\\"d{closing}')
        assert len(live.wire) == n
        begin, delta, ready = batch = live.wire[-1]["updates"]
        assert [u["op"] for u in batch] == ["begin", "delta", "ready"]
        assert {u["command_id"] for u in batch} == {f"cmd_{n}"}
        assert {u["input_video_capture_ntp_ms"] for u in batch} == {2208988801000}
        assert begin["command_type"] == ready["command"]["type"] == kind
        assert delta["append"] == ready["command"]["text"] == 'abc"d'
    await live.step()
    assert not live.engine._begun


async def test_new_media_wait_and_invalid_text_are_not_interrupts(live):
    live.start()

    def receive_more():
        live.peer.media.audio._append(np.ones(8, np.int16))
        live.peer.media.video.push(SimpleNamespace(seq=2, width=100, height=50, received_wall=2,
                                                   capture=lambda: (2, "test"), image=lambda: live.frame))

    await live.step("wait 25", before_delivery=receive_more)
    await live.step('say "bad"finish', sent=False)
    assert live.policy.trace[-1]["invalid"]
    await live.step()
    assert live.engine.generation == 0 and live.peer._pending == {"cmd_1"}
    assert live.engine.timings[1].audio_samples == 8 and live.engine.timings[1].frame_seq == 2
    event, = live.wire
    assert event["updates"][0]["command"] == {"type": "computer.sleep", "ms": 25}
    assert event["updates"][0]["input_video_capture_ntp_ms"] == 2208988801000


async def test_only_a_complete_native_withdrawal_targets_pending_inputs(live):
    live.start()
    await live.step(CANCEL, sent=False)
    assert not live.wire and not live.policy.trace[-1]["invalid"]
    await live.step("wait 25")
    live.message("input.text.append", text=CANCEL)
    assert await live.step() == [CANCEL]
    live.policy._stream.encoder.control_ids = {1, ord("~")}
    for bad in ("<cancel> cmd_1", "<cancel>\nfinish", " <cancel>", "<c~ncel>"):
        await live.step(bad, sent=False)
        assert live.policy.trace[-1]["invalid"]
    for line in ('type "<cancel>"', 'say "<cancel>"', 'drag 1,2', 'release', 'finish'):
        await live.step(line)
    assert not any(u["op"] == "cancelled" for e in live.wire for u in e.get("updates", ()))
    assert [e["updates"][-1]["command"]["text"] for e in live.wire[2:4]] == [CANCEL, CANCEL]
    await live.step(CANCEL)
    assert live.wire[-1]["updates"] == [{"op": "cancelled", "command_id": cid} for cid in ("cmd_1", "cmd_2", "cmd_4")]
    assert live.peer._pending == set(live.engine._described) == {f"cmd_{i}" for i in range(1, 7)}
    assert not live.peer.log.results and not live.peer.closing


async def test_unterminated_withdrawal_does_not_publish(live):
    live.policy.config = replace(live.policy.config, max_output=len(CANCEL))
    live.start()
    await live.step("press a")
    await live.step(CANCEL, sent=False)
    assert live.policy.trace[-1]["invalid"] and not live.policy.trace[-1]["terminated"]
    await live.step()
    assert len(live.wire) == 1


async def test_withdrawal_at_capacity_includes_settle_and_retains_receipts(live):
    live.start(capacity=3)
    timing = Live(live.policy, 0.2)
    timing.sent = {}
    live.peer.log.sink = lambda kind, event: timing.record(json.dumps(dict(t=1, kind=kind, payload=event)))
    await live.step("click 200,400")
    await live.step('type "draft"')
    described = live.engine._described.copy()
    await live.step(CANCEL)
    ids = ["cmd_1", "settle_1", "cmd_2"]
    assert live.wire[-1] == dict(event_id="event_3", type="computer.commands", batch_seq=3,
                                 updates=[{"op": "cancelled", "command_id": cid} for cid in ids])
    assert not live.peer.log.sent_record_failed and list(timing.sent) == ids
    decision = timing.collect(live.engine, list(timing.sent.values()))["steps"][-1]
    assert not decision["action"] and not decision["ready_ids"] and decision["emitted"] == 3
    await live.step(CANCEL, sent=False)
    assert len(live.wire) == 3 and live.engine._described == described and live.peer._pending == set(ids)
    await live.step("press tab", sent=False)
    assert live.wire[-1]["error"]["code"] == "limit_exceeded"
    live.report("settle_1", "skipped", code="cancelled")
    assert await live.step("press tab") == []
    assert live.wire[-1]["updates"][0]["command_id"] == "cmd_4"
    live.report("cmd_2", "skipped", code="cancelled")
    live.report("cmd_1", "interrupted", code="cancelled")
    assert await live.step(CANCEL) == ["Command results: cmd_2 type 5 characters: skipped (cancelled)",
                                       "Command results: cmd_1 click at 20,20: interrupted (cancelled)"]
    assert live.wire[-1]["updates"] == [{"op": "cancelled", "command_id": "cmd_4"}]
    live.report("cmd_4")
    assert await live.step() == ["Command results: cmd_4 press: succeeded"]
    assert not live.peer._pending and not live.engine._described and not live.peer.log.rejected
    assert live.engine.generation == 0


async def test_closed_loop_times_native_withdrawal_through_validated_results(live, monkeypatch):
    from functools import partial

    from closed_loop.executor import Executed
    from test_native_eval import closed_episode

    live.start()
    timing = Live(live.policy, 0.2)
    clock = SimpleNamespace(now=100.0)
    withdrawals = []

    def report(raw):
        event = json.loads(raw)
        clock.now += 1
        if event["results"][0]["command_id"] == "cmd_4":
            event["results"].append({"command_id": "cmd_3", "status": "skipped", "code": "cancelled"})
        live.peer._on_message(json.dumps(event))

    async def connect(client):
        client.channel.send = report
        for line in ("click 100,100", 'type "draft"', CANCEL, "press tab", CANCEL, "press enter", CANCEL, "press esc"):
            await live.step(line)
            clock.now += 1
            deliver = partial(client.receive, json.dumps(live.wire[-1]))
            if line == CANCEL:
                withdrawals.append(deliver)
            elif line != "press esc":
                deliver()

    async def run(command):
        start = clock.now
        clock.now += 1
        if command["type"] == "computer.click" or command.get("key") == "enter":
            withdrawals.pop(0)()
        clock.now += 1
        return Executed("succeeded", None, start, clock.now, (0, 0))

    episode = await closed_episode(monkeypatch, timing, live.peer, clock, connect, run)
    commands = timing.last["commands"]
    assert [c["id"] for c in commands] == ["cmd_1", "settle_1", "cmd_2", "cmd_3", "cmd_4", "cmd_5"]
    assert "draft" not in json.dumps(commands)
    busy, settle, queued, late, lost, unseen = commands
    assert busy["sent_wall"] == 100 and busy["received_wall"] == episode["commands"][0]["received"] == 101
    assert busy["cancel_sent_wall"] == 102 and busy["queued_at_cancel"] is False
    assert busy["started_wall"] < busy["cancel_received_wall"] == 109 < busy["finished_wall"]
    assert busy["status"] == "succeeded" and busy["result"] == dict(status="succeeded", code=None, received_wall=111)
    for c in (settle, queued):
        assert c["cancel_received_wall"] == 109 and c["queued_at_cancel"] is True
        assert c["started_wall"] is c["finished_wall"] is None
        assert (c["gate"], c["status"], c["code"]) == ("cancelledByService", "skipped", "cancelled")
        assert c["result"]["status"] == "skipped" and c["result"]["code"] == "cancelled"
    assert late["cancel_sent_wall"] == 104 and late["queued_at_cancel"] is False
    assert late["finished_wall"] < late["result"]["received_wall"] < late["cancel_received_wall"]
    assert late["status"] == late["result"]["status"] == "succeeded"
    assert lost["cancel_sent_wall"] == 106 and lost["cancel_received_wall"] is lost["queued_at_cancel"] is None
    assert lost["status"] == "succeeded" and lost["result"] is None and live.peer.log.rejected[0]["code"] == "unknown_command"
    assert unseen["sent_wall"] == 107 and unseen["received_wall"] is unseen["status"] is unseen["result"] is None
    assert live.peer._pending == {"cmd_4", "cmd_5"}
    requests = [s for s in timing.last["steps"] if s["native"]["line"] == CANCEL]
    assert [s["emitted"] for s in requests] == [3, 1, 1]
    assert not any(s["action"] or s["ready_ids"] for s in requests)


async def test_withdrawal_selects_unanswered_inputs_at_write_even_from_older_generations(live):
    live.start()
    await live.step("move 1,2")
    await live.step("press tab")
    await live.step(CANCEL, sent=False, before_delivery=lambda: live.report("cmd_2", "interrupted", code="user_input"))
    assert live.engine.generation == 1 and len(live.wire) == 2
    assert await live.step("scroll 10") == ["Command results: cmd_2 press: interrupted (user_input)"]
    await live.step("hotkey cmd+a")
    assert await live.step(CANCEL, before_delivery=lambda: live.report("cmd_3")) == []
    assert live.wire[-1]["updates"] == [{"op": "cancelled", "command_id": cid} for cid in ("cmd_1", "cmd_4")]
    live.engine._snapshot(asyncio.Queue(), 1.1)
    live.message("audio_clear")
    live.report("cmd_1", "interrupted", code="user_input")
    live.report("cmd_4", "failed", code="secure_field")
    assert await live.step() == ["Command results: cmd_3 scroll: succeeded", "Command results: cmd_1 move: interrupted (user_input)",
                                 "Command results: cmd_4 hotkey: failed (secure_field)"]
    assert await live.step() == [] and live.engine.generation == 2


async def test_only_written_withdrawals_enter_history_and_do_not_cross_connections(live):
    live.start()
    await live.step("press tab")
    channel = live.peer._channel
    channel.readyState = "closed"
    await live.step(CANCEL, sent=False)
    channel.readyState = "open"
    send, channel.send = channel.send, MagicMock(side_effect=ConnectionError())
    await live.step(CANCEL, sent=False)
    channel.send = send
    assert len(live.wire) == 1

    def clear_after_write(kind, event):
        if kind == "sent":
            live.message("audio_clear")
            raise OSError()

    live.peer.log.sink = clear_after_write
    await live.step("<c~ncel>")
    live.peer.log.sink = None
    assert live.engine.generation == 1 and live.peer.log.sent_record_failed
    await live.step(CANCEL, sent=False)
    assert len(live.wire) == 2 and live.wire[-1]["batch_seq"] == 2
    assert live.wire[-1]["updates"] == [{"op": "cancelled", "command_id": "cmd_1"}]
    await live.step("press enter")
    await live.step(CANCEL, sent=False, before_delivery=live.peer._start_close)
    await live.peer.close()
    assert len(live.wire) == 3
    live.start()
    await live.step(CANCEL, sent=False)
    await live.step("press tab")
    assert len(live.wire) == 1 and live.wire[0]["updates"][0]["command_id"] == "cmd_1"


async def test_withdrawal_is_supervised_with_its_terminator_and_visible_to_the_next_decision(live):
    live.start()
    lines = ("press tab", CANCEL, "press enter")
    data = []
    for i, line in enumerate(lines):
        await live.step(line)
        data.append((Step(np.empty(0, np.float32), live.frame if i == 0 else None), line))
    config = live.policy.config
    encoder = Encoder(None, None, config)
    window, = training_windows(data, encoder, config.context, config.max_output, layout=config.layout)
    assert not window.wait_spans
    assert [t for t in window.labels if t != IGNORE] == [t for line in lines for t in encoder.target(line) + encoder.end]
    last = len(encoder.readout + encoder.target(lines[-1]) + encoder.end)
    assert tuple(live.observed) == window.input_ids[:-last]


async def test_clear_either_side_of_write_and_late_takeover(live):
    live.start()
    await live.step('say "discard', sent=False, before_delivery=lambda: live.message("audio_clear"))
    assert not live.wire
    send = live.peer._send

    def clear_after_write(event):
        accepted = send(event)
        live.message("audio_clear")
        return accepted

    live.peer._send = clear_after_write
    await live.step('type "sent')
    live.peer._send = send
    assert len(live.wire) == 1 and live.engine.generation == 2
    cid = live.wire[0]["updates"][-1]["command_id"]
    live.report(cid, "interrupted", code="user_input")
    assert live.engine.generation == 2
    assert await live.step() == [f"Command results: {cid} type 4 characters: interrupted (user_input)"]
    assert not live.peer.log.rejected


async def test_focus_settle_consumes_capacity_but_is_not_a_decision_or_result(live, monkeypatch):
    monkeypatch.setattr("sd_server.session.time", SimpleNamespace(monotonic=lambda: 1.0))
    live.start(capacity=2)
    await live.step("click 200,400")
    await live.step('type "blocked', sent=False)
    assert len(live.wire) == 2 and live.wire[1]["error"]["code"] == "limit_exceeded"
    assert live.peer._pending == {"cmd_1"} and not live.peer._settles
    live.report("cmd_2")
    assert live.wire[-1]["error"]["code"] == "unknown_command"
    live.report("cmd_1")
    assert await live.step() == ["Command results: cmd_1 click at 20,20: succeeded"]
    assert len(live.wire) == 3
    await live.step('type "fresh')
    batch = live.wire[-1]
    assert batch["batch_seq"] == 2
    assert [(u["op"], u["command_id"]) for u in batch["updates"]] == [
        ("begin", "cmd_3"), ("delta", "cmd_3"), ("ready", "settle_1"), ("ready", "cmd_3")]
    assert batch["updates"][-1]["command"]["text"] == "fresh"
    assert set(live.engine._described) == {"cmd_3"}
    live.report("settle_1")
    assert await live.step("press tab") == []
    assert live.peer._pending == {"cmd_3", "cmd_4"}


async def test_failed_writes_do_not_publish_or_replay_after_a_result(live):
    live.start()
    await live.step("move 1,2")
    channel = live.peer._channel
    channel.readyState = "closed"
    await live.step('say "never', sent=False)
    channel.readyState = "open"
    send, channel.send = channel.send, MagicMock(side_effect=ConnectionError())
    await live.step('type "never"', sent=False)
    channel.send = send
    assert live.peer._pending == set(live.engine._described) == {"cmd_1"}
    live.report("cmd_1")
    assert await live.step() == ["Command results: cmd_1 move: succeeded"]
    await live.step("finish")
    assert [e["batch_seq"] for e in live.wire] == [1, 2]
    assert live.wire[-1]["updates"] == [{"op": "ready", "command_id": "cmd_4", "command": {"type": "computer.finish"},
                                        "input_video_capture_ntp_ms": 2208988801000}]
    assert await live.step() == []


async def test_repeated_action_credits_real_ids_in_result_order_even_if_recording_fails(live):
    live.start()
    await live.step("press tab")
    live.peer.log.sink = MagicMock(side_effect=OSError())
    await live.step("press tab")
    live.peer.log.sink = None
    assert [e["updates"][0]["command_id"] for e in live.wire] == ["cmd_1", "cmd_2"]
    live.report("cmd_2", "failed", code="secure_field")
    live.report("cmd_1", "skipped", code="stale_context")
    assert await live.step() == ["Command results: cmd_2 press: failed (secure_field)",
                                 "Command results: cmd_1 press: skipped (stale_context)"]
    assert not live.peer._pending and not live.engine._described
    assert await live.step() == []
    with pytest.raises(RuntimeError, match="refusing to grade"):
        await Live(live.policy, 0.2).finish(live.peer, [])


async def test_non_command_record_and_command_encoding_errors_surface(live, monkeypatch):
    live.start()
    live.peer.log.sink = MagicMock(side_effect=OSError())
    with pytest.raises(OSError):
        live.peer._send({"type": "input.accepted"})
    live.peer.log.sink = None
    monkeypatch.setattr("sd_server.session.protocol.encode_event", MagicMock(side_effect=ValueError("bad event")))
    with pytest.raises(ValueError, match="bad event"):
        await live.step("finish")
    assert live.engine.timings[-1].failed and not live.peer._pending
    assert len(live.wire) == 1


async def test_canonical_tokens_and_screen_survive_rebuild_but_failed_proposals_do_not(live):
    live.policy.config = replace(live.policy.config, context=56, max_output=14)
    live.start()
    for _ in range(5):
        await live.step("s~y ok")
        live.peer._channel.readyState = "closed"
        await live.step("s~y no", sent=False)
        live.peer._channel.readyState = "open"
    await live.step()
    assert [e["updates"][-1]["command"]["text"] for e in live.wire] == ["ok"] * 5
    assert sum(row["vision_encoded"] for row in live.policy.trace) == 1
    assert any(row["reset"] and row["vision_tokens"] for row in live.policy.trace[1:])


async def test_close_with_outstanding_decode_cannot_affect_reused_weights(live):
    live.start()
    await live.step('say "stale', sent=False, before_delivery=live.peer._start_close)
    await live.peer.close()
    assert not live.wire and not live.peer._pending
    live.start()
    await live.step("finish")
    assert live.peer._pending == {"cmd_1"}
    await live.peer.close()
    live.start()
    assert not live.peer._pending
    await live.step("press tab")
    assert live.wire[0]["updates"][0]["command_id"] == "cmd_1"
    assert await live.step() == []


@pytest.fixture(params=["turns", "segments"])
async def world(request, setup, monkeypatch, tmp_path):
    playback = Playback(NativeBackend(layout=request.param))

    def png(color):
        buf = io.BytesIO()
        Image.new("RGB", playback.frame.size, color).save(buf, "PNG")
        return buf.getvalue()

    first = png("black")
    samples, completed, replies = asyncio.Queue(), asyncio.Queue(), asyncio.Queue()
    started, observed = asyncio.Event(), asyncio.Event()
    writes, grades = [], []

    def write(data):
        payload = json.loads(data)
        if payload["op"] == "reset":
            initial = dict(revision=osworld.REVISION, instruction="", screen=base64.b64encode(first).decode(), proxy_requested=False)
            replies.put_nowait(json.dumps(initial).encode())
        elif payload["op"] == "grade":
            grades.append(payload)
            replies.put_nowait(b'{"score":0.375}')
        else:
            writes.append(payload)

    stdin = SimpleNamespace(is_closing=lambda: False, write=write, drain=AsyncMock(), close=MagicMock())
    proc = SimpleNamespace(stdin=stdin, stdout=SimpleNamespace(readline=replies.get), wait=AsyncMock(), returncode=0)
    clock = SimpleNamespace(now=0.0, sleep=MagicMock())
    clock.monotonic = clock.time = lambda: clock.now
    original_unit, original_screen = Engine._unit, osworld.screen

    async def sample(engine, pending):
        engine._audio_next = 0
        started.set()
        while True:
            line = await samples.get()
            playback.decoder.tokens = ([0] if playback.policy._stream.readout else []) + [*map(ord, line), 1]
            engine.media.audio._append(np.ones(8, np.int16))
            engine._snapshot(pending, (len(engine.timings) + 1) * 0.2)

    async def unit(engine, *args, **kwargs):
        await original_unit(engine, *args, **kwargs)
        completed.put_nowait(engine.timings[-1])

    def screen(media, data, seq):
        original_screen(media, data, seq)
        if seq:
            assert media.video.latest().seq == seq
            observed.set()

    async def step(line):
        samples.put_nowait(line)
        timing = await asyncio.wait_for(completed.get(), 2)
        assert not timing.failed and timing.audio_samples == 8
        assert playback.observed == playback.history
        return "".join(map(chr, playback.observed))

    def reply(done, *, changed=True):
        observed.clear()
        obs = {"screenshot": png("red") if changed else first}
        env = SimpleNamespace(step=MagicMock(return_value=(obs, 0, done, {})))
        response = osworld_client.request(env, {}, writes[-1])
        replies.put_nowait(json.dumps(response).encode())
        return env.step.call_args.args[0]

    async def run():
        manifest = SimpleNamespace(read_text=lambda: '{"app":["fixture"]}')
        args = SimpleNamespace(osworld_manifest=manifest, osworld_command=["in-memory"])
        result = await osworld.run(Live(playback.policy, 0.2), tmp_path, args)
        trial = json.loads((tmp_path / "tasks.jsonl").read_text())
        timing = json.loads((tmp_path / "timing.jsonl").read_text())
        assert grades == [{"op": "grade"}] and result["mean_score"] == trial["score"] == 0.375
        assert all(c["status"] is None for c in timing["commands"])
        assert not any(s["fed"] for s in timing["steps"])
        assert not any(playback.policy._stream.encoder.results_seen)
        return trial["end"], timing

    speaker = SimpleNamespace(id="fixture", synthesize=lambda _: np.zeros(0))
    monkeypatch.setattr(osworld, "local_voices", lambda **kw: {"piper-lessac": speaker})
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))
    monkeypatch.setattr(osworld_client, "time", clock)
    monkeypatch.setattr(osworld, "time", clock)
    monkeypatch.setattr(osworld, "screen", screen)
    monkeypatch.setattr(osworld, "MAX_COMMANDS", 2)
    monkeypatch.setattr(osworld, "microphone", AsyncMock())
    monkeypatch.setattr(Engine, "_sample_steps", sample)
    monkeypatch.setattr(Engine, "_unit", unit)
    monkeypatch.setattr(Engine, "report", MagicMock(side_effect=AssertionError("no OSWorld execution receipt")))
    monkeypatch.setattr(asyncio.get_running_loop(), "run_in_executor", playback.submit)
    task = asyncio.create_task(run())
    try:
        await asyncio.wait_for(started.wait(), 2)
        yield SimpleNamespace(step=step, writes=writes, reply=reply, observed=observed, task=task, grades=grades,
                              samples=samples, clock=clock, stdin=stdin, replies=replies, playback=playback)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        playback.policy.close()


async def test_osworld_has_no_session_to_publish_or_commit_withdrawals(world):
    await world.step("press tab")
    await world.step(CANCEL)
    assert len(world.writes) == 1
    world.reply(False)
    await asyncio.wait_for(world.observed.wait(), 2)
    assert CANCEL not in await world.step("finish")
    world.reply(True)
    reason, timing = await asyncio.wait_for(world.task, 2)
    assert reason == "done" and [c["id"] for c in timing["commands"]] == ["cmd_1", "cmd_2"]


async def test_osworld_keeps_sent_click_and_new_screen_without_inventing_feedback_or_replaying_busy_steps(world):
    await world.step("click 250,500")
    assert world.writes == [{"op": "step", "command": {"type": "computer.click", "at": [25, 25], "button": "left"}}]
    assert (await world.step('type "busy')).count("click 250,500") == 1
    assert "busy" not in await world.step("press enter")
    assert len(world.writes) == 1
    world.reply(False)
    await asyncio.wait_for(world.observed.wait(), 2)
    visible = await world.step("finish")
    assert visible.count("click 250,500") == 1 and "busy" not in visible and "press enter" not in visible
    assert world.writes[1] == {"op": "step", "command": {"type": "computer.finish"}}
    world.reply(True)
    reason, row = await asyncio.wait_for(world.task, 2)
    assert reason == "done" and [c["id"] for c in row["commands"]] == ["cmd_1", "cmd_4"]
    assert [s["frame_seq"] for s in row["steps"]] == [0, 0, 0, 1]
    assert [s["native"]["vision_encoded"] for s in row["steps"]] == [True, False, False, True]
    assert [s["action"] for s in row["steps"]] == [True, False, False, True]


@pytest.mark.parametrize("line", ["wait 25", 'say "hello"'])
async def test_osworld_wait_and_label_get_no_receipt_even_on_normal_return(world, line):
    await world.step(line)
    assert world.reply(False, changed=False) == "WAIT"
    await asyncio.wait_for(world.observed.wait(), 2)
    assert (await world.step("finish")).count(line) == 1
    assert world.reply(True) == "DONE"
    end, row = await asyncio.wait_for(world.task, 2)
    assert end == "done" and len(row["commands"]) == 2
    assert row["steps"][1]["frame_seq"] == 1 and not row["steps"][1]["native"]["vision_encoded"]
    assert [s["action"] for s in row["steps"]] == [False, True]


@pytest.mark.parametrize("done, reason", [(True, "done"), (False, "limit")])
async def test_osworld_drains_last_step_beyond_deadline_without_issuing_a_third(world, done, reason):
    await world.step("press tab")
    world.reply(False)
    await asyncio.wait_for(world.observed.wait(), 2)
    await world.step("click 250,500")
    world.clock.now = osworld.DISPATCH_WINDOW + 1
    assert "click 250,500" in await world.step("finish")
    world.reply(done)
    end, row = await asyncio.wait_for(world.task, 2)
    assert end == reason and len(world.writes) == len(row["commands"]) == 2
    world.playback.policy.prefill(None, None, 0.8)
    assert "finish" not in "".join(map(chr, world.playback.observed))


async def test_osworld_refuses_a_decision_completed_at_the_deadline(world):
    world.playback.before_delivery = lambda: setattr(world.clock, "now", osworld.DISPATCH_WINDOW)
    world.samples.put_nowait("finish")
    reason, row = await asyncio.wait_for(world.task, 2)
    assert reason == "dispatch_deadline" and not world.writes and not row["commands"]
    assert not row["steps"][0]["action"]
    world.playback.policy.prefill(None, None, 0.4)
    assert "finish" not in "".join(map(chr, world.playback.observed))


@pytest.mark.parametrize("failure", ["write", "read", "timeout"])
async def test_osworld_rpc_failure_invalidates_trial_without_retry(world, monkeypatch, failure):
    if failure == "write":
        world.stdin.write = MagicMock(side_effect=BrokenPipeError())
        error = BrokenPipeError
    elif failure == "read":
        world.replies.put_nowait(b"")
        error = json.JSONDecodeError
    else:
        monkeypatch.setattr(osworld, "RPC_TIMEOUT", 0)
        error = TimeoutError
    world.samples.put_nowait("finish")
    with pytest.raises(ExceptionGroup) as failed:
        await asyncio.wait_for(world.task, 2)
    assert failed.value.subgroup(error) is not None
    assert not world.grades
    if failure == "write":
        world.stdin.write.assert_called_once()
    else:
        assert len(world.writes) == 1
