import asyncio
import time

import numpy as np

from sd_server.clocks import BASIS_SENDER_REPORT
from sd_server.engine import Engine, EngineConfig
from sd_server.grounding.fake import FakeGrounder
from sd_server.media import MediaConfig
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.fake import FakeBackend
from sd_server.protocol import CommandResult
from sd_server.simclient import NumberedVideoTrack, ToneAudioTrack, read_frame_number
from swift_port import LiveActionGate, capture_unix, ready_commands

from conftest import TOKEN

UNIT = 0.25
CAPTURE_TOLERANCE = 1 / 15


async def start(serve, clients, backend, *, engine=EngineConfig(unit_seconds=UNIT), grounder=None, frame_ring=8, **client_options):
    running = await serve(
        token=TOKEN, backend=lambda: backend, grounder=(lambda: grounder) if grounder else None, system_prompt="be brief", engine=engine,
        media=MediaConfig(frame_ring=frame_ring, first_frame_timeout=5, clock_sync_timeout=3),
    )
    video = NumberedVideoTrack()
    client = clients(running.url, video=video, audio=ToneAudioTrack(440.0), **client_options)
    session = running.sessions[await client.connect()]
    return session, client, video


def updates(client):
    return [u for e in client.events if e["type"] == "computer.commands" for u in e["updates"]]


async def until(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "timed out"
        await asyncio.sleep(0.02)


async def test_every_unit_prefills_one_audio_chunk_and_one_frame_then_generates(serve, clients):
    backend = FakeBackend([None, None, "click 500,500\n", None])
    session, client, _ = await start(serve, clients, backend, engine=EngineConfig(unit_seconds=UNIT, result_frame_wait=0.0))
    await until(lambda: len(backend.calls) >= 5)

    assert backend.prompt == "be brief" and backend.resets == 1
    assert all(abs(call.audio_samples - 4000) <= 640 for call in backend.calls[1:])
    assert all(call.frame_size == (1280, 720) for call in backend.calls)
    ends = [call.t for call in backend.calls]
    assert all(abs((b - a) - UNIT) < 0.05 for a, b in zip(ends, ends[1:]))
    assert [t.listened for t in session.engine.timings[:4]] == [True, True, False, True]
    assert [u["command"]["type"] for u in updates(client)] == ["computer.click"]
    assert updates(client)[0]["command"]["at"] == [640, 360]


async def test_commands_carry_the_capture_time_of_the_frame_prefilled_for_their_unit(serve, clients):
    backend = FakeBackend([f"click {100 * n},100\n" for n in range(1, 6)])
    session, client, video = await start(serve, clients, backend, frame_ring=64)
    await until(lambda: len(updates(client)) >= 5)
    arrived = session.media.video.snapshot()
    truth = sorted(video.captured.items())
    timings = {t.frame_capture_ntp_ms: t for t in session.engine.timings}
    logged = {entry["command_id"]: entry for entry in session.log.command_frames}
    assert all(entry["frame_seq"] is not None for entry in logged.values())
    decided = [update for update in updates(client)[:5] if logged[update["command_id"]]["capture_basis"] == BASIS_SENDER_REPORT]
    assert len(decided) >= 2
    for update in decided:
        ntp_ms = update["input_video_capture_ntp_ms"]
        assert ntp_ms in timings
        unix = capture_unix(update)
        nearest = min(truth, key=lambda item: abs(item[1] - unix))
        assert abs(nearest[1] - unix) < CAPTURE_TOLERANCE
        assert nearest[0] == timings[ntp_ms].frame_seq
        assert unix <= timings[ntp_ms].unit_end + 0.01
        assert nearest[0] >= max(frame.seq for frame in arrived if frame.received_wall <= timings[ntp_ms].unit_end)


async def test_a_command_finished_in_a_later_unit_keeps_the_frame_where_it_began(serve, clients):
    backend = FakeBackend(['type "he', 'llo wor', 'ld"\nclick 1,1\n'])
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: len(updates(client)) >= 6)
    typing = [u for u in updates(client) if u["command_id"] == "cmd_1"]
    assert [u["op"] for u in typing] == ["begin", "delta", "delta", "delta", "ready"]
    assert len({u["input_video_capture_ntp_ms"] for u in typing}) == 1
    assert typing[0]["input_video_capture_ntp_ms"] == session.engine.timings[0].frame_capture_ntp_ms
    click = [u for u in updates(client) if u["command_id"] == "cmd_2"][0]
    assert click["input_video_capture_ntp_ms"] == session.engine.timings[2].frame_capture_ntp_ms
    assert typing[-1]["command"]["text"] == "hello world"


async def test_a_silent_unit_finishes_the_line_the_model_left_open(serve, clients):
    backend = FakeBackend(["click 500,500", None, None])
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: len(updates(client)) >= 1)
    assert [t.listened for t in session.engine.timings[:2]] == [False, True]
    assert updates(client)[0]["input_video_capture_ntp_ms"] == session.engine.timings[0].frame_capture_ntp_ms


def test_report_preserves_batch_order_codes_and_pending_descriptions():
    engine = Engine(None, None, None, "", EngineConfig(result_frame_wait=0))
    engine._described.update(cmd_1="click at 640,360", cmd_2="type 3 characters", cmd_3="press")
    engine.report([
        CommandResult("cmd_2", "failed", "keyboard_disabled"),
        CommandResult("cmd_1", "succeeded", None),
        CommandResult("cmd_4", "interrupted", "user_took_control"),
    ])
    assert engine._texts == [
        "Command results: cmd_2 type 3 characters: failed (keyboard_disabled); "
        "cmd_1 click at 640,360: succeeded; cmd_4: interrupted (user_took_control)"
    ]
    assert engine._described == {"cmd_3": "press"}


async def test_results_come_back_as_text_in_the_next_unit(serve, clients):
    backend = FakeBackend(["click 500,500\n", None, None])
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: len(backend.calls) >= 4)
    fed = [text for call in backend.calls for text in call.texts]
    assert fed == ["Command results: cmd_1 click at 640,360: succeeded"]


async def test_failed_results_name_the_code(serve, clients):
    backend = FakeBackend(["click 500,500\n", None, None, None], delay=0)
    session, client, _ = await start(serve, clients, backend, auto_results=False)
    await until(lambda: len(updates(client)) >= 1)
    client.send_results({"command_id": "cmd_1", "status": "skipped", "code": "stale_frame"})
    await until(lambda: any(call.texts for call in backend.calls))
    assert [t for c in backend.calls for t in c.texts] == ["Command results: cmd_1 click at 640,360: skipped (stale_frame)"]


async def test_text_input_and_context_reach_the_backend(serve, clients):
    backend = FakeBackend([None] * 10)
    session, client, _ = await start(serve, clients, backend, context="Answer in English.")
    await until(lambda: len(backend.calls) >= 2)
    client.send("input.text.append", text="open the settings")
    await until(lambda: any("open the settings" in t for c in backend.calls for t in c.texts))
    fed = [t for c in backend.calls for t in c.texts]
    assert fed[0] == "User context: Answer in English." and fed[1:] == ["open the settings"]
    assert any(e["type"] == "input.accepted" for e in client.events)


async def test_an_interrupt_cancels_the_open_command_and_drops_the_rest(serve, clients):
    backend = FakeBackend(['type "hel', 'lo" and more', "click 1,1\n"], chunk=0)
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: any(u["op"] == "begin" for u in updates(client)))
    client.send("audio_clear")
    await until(lambda: any(u["op"] == "cancelled" for u in updates(client)))
    cancelled = [u for u in updates(client) if u["op"] == "cancelled"]
    assert cancelled[0]["command"] == {"type": "computer.text"}
    assert backend.interrupts == 1
    await until(lambda: len(backend.calls) >= 4)
    assert not any(u["op"] == "ready" and u["command"]["type"] == "computer.text" and u["command"]["text"].startswith("lo") for u in updates(client))


async def test_an_interrupted_result_interrupts_the_backend(serve, clients):
    backend = FakeBackend(["click 500,500\n"] + [None] * 8)
    session, client, _ = await start(serve, clients, backend, auto_results=False)
    await until(lambda: len(updates(client)) >= 1)
    client.send_results({"command_id": "cmd_1", "status": "interrupted", "code": "user_took_control"})
    await until(lambda: backend.interrupts == 1)


async def test_a_slow_backend_skips_units_instead_of_falling_behind(serve, clients):
    backend = FakeBackend(["click 1,1\n"] * 30, delay=0.6)
    config = EngineConfig(unit_seconds=0.1, max_lag_units=2)
    session, client, _ = await start(serve, clients, backend, engine=config)
    await until(lambda: len(backend.calls) >= 4, timeout=15)
    assert session.engine.skipped_units > 0
    assert max(t.behind for t in session.engine.timings) < 0.1 * 2 + 0.6 + 0.2
    assert [t.index for t in session.engine.timings] == list(range(len(session.engine.timings)))


async def test_the_client_freshness_gate_refuses_commands_from_before_the_user_let_go(serve, clients):
    backend = FakeBackend(["click 500,500\n"] * 60)
    session, client, video = await start(serve, clients, backend)

    def decided():
        frames = {entry["command_id"]: entry["frame_seq"] for entry in session.log.command_frames if entry["capture_basis"] == BASIS_SENDER_REPORT}
        return [(u, video.captured[frames[u["command_id"]]]) for u in updates(client) if u["command_id"] in frames]

    await until(lambda: len({captured for _, captured in decided()}) >= 4)
    batch = decided()
    _, last_before, first_after, *_ = sorted({captured for _, captured in batch})

    gate = LiveActionGate()
    gate.user_took_control()
    assert {gate.admit(u["command_id"], capture_unix(u), True) for u, _ in batch} == {"userInControl"}

    gate = LiveActionGate()
    gate.user_released_control((last_before + first_after) / 2)
    verdicts = [gate.admit(u["command_id"], capture_unix(u), True) for u, _ in batch]
    assert verdicts == ["staleFrame" if captured <= last_before else None for _, captured in batch]


async def test_a_described_click_is_grounded_on_the_frame_of_the_unit_that_wrote_it(serve, clients):
    backend = FakeBackend(['click "the Submit button"\n', None, None])
    grounder = FakeGrounder({"the Submit button": (900.4, 500.6)})
    session, client, _ = await start(serve, clients, backend, grounder=grounder)
    await until(lambda: len(updates(client)) >= 1)
    click = updates(client)[0]
    assert click["op"] == "ready" and click["command"] == {"type": "computer.click", "button": "left", "at": [900, 501]}
    assert grounder.calls == [((1280, 720), "the Submit button")]
    unit = session.engine.timings[0]
    assert read_frame_number(np.asarray(grounder.images[0])) == unit.frame_seq
    assert click["input_video_capture_ntp_ms"] == unit.frame_capture_ntp_ms


async def test_the_model_keeps_listening_while_a_slow_grounder_works_and_the_command_keeps_its_old_frame(serve, clients):
    backend = FakeBackend(['click "the Submit button"\n'] + [None] * 8)
    grounder = FakeGrounder({"the Submit button": (10, 20)}, delay=1.0)
    session, client, _ = await start(serve, clients, backend, grounder=grounder)
    await until(lambda: len(backend.calls) >= 4)
    assert updates(client) == []
    await until(lambda: len(updates(client)) >= 1)
    assert len(backend.calls) >= 4
    assert updates(client)[0]["input_video_capture_ntp_ms"] == session.engine.timings[0].frame_capture_ntp_ms
    assert session.engine.grounding[0]["ms"] >= 1000


async def test_commands_after_a_grounded_one_wait_for_it(serve, clients):
    backend = FakeBackend(['click "the OK button"\n', "press enter\n", 'click 500,500\n', None, None])
    grounder = FakeGrounder({"the OK button": (100, 100)}, delay=0.8)
    session, client, _ = await start(serve, clients, backend, grounder=grounder)
    await until(lambda: len(updates(client)) >= 4)
    assert [u["command_id"] for u in updates(client)[:4]] == ["cmd_1", "settle_1", "cmd_2", "cmd_3"]
    assert [u["command"]["type"] for u in updates(client)[:4]] == ["computer.click", "computer.sleep", "computer.press", "computer.click"]


async def test_an_interrupt_drops_a_command_still_being_grounded_and_what_waited_behind_it(serve, clients):
    backend = FakeBackend(['click "the OK button"\npress enter\n'] + [None] * 12)
    grounder = FakeGrounder({"the OK button": (100, 100)}, delay=1.0)
    session, client, _ = await start(serve, clients, backend, grounder=grounder)
    await until(lambda: grounder.calls)
    client.send("audio_clear")
    await until(lambda: backend.interrupts == 1)
    await asyncio.sleep(1.6)
    assert updates(client) == []


async def test_after_an_interrupt_the_next_request_is_grounded_and_sent(serve, clients):
    backend = FakeBackend(['click "the OK button"\n'] + [None] * 3 + ['click "the Cancel button"\n'] + [None] * 8)
    grounder = FakeGrounder({"the OK button": (100, 100), "the Cancel button": (300, 300)}, delay=0.6)
    session, client, _ = await start(serve, clients, backend, grounder=grounder)
    await until(lambda: grounder.calls)
    client.send("audio_clear")
    await until(lambda: len(updates(client)) >= 1, timeout=15)
    assert [u["command"]["at"] for u in updates(client)] == [[300, 300]]


async def test_a_description_the_grounder_cannot_find_sends_nothing_and_tells_the_model(serve, clients):
    backend = FakeBackend(['click "the unicorn"\n', None, None, None])
    session, client, _ = await start(serve, clients, backend, grounder=FakeGrounder())
    await until(lambda: len(backend.calls) >= 4)
    assert updates(client) == []
    fed = [text for call in backend.calls for text in call.texts]
    assert fed == ['Command results: cmd_1 click "the unicorn": failed (target not found on the screen)']
    assert session.engine.grounding[0]["found"] is False


async def test_a_description_without_a_grounder_is_reported_not_found(serve, clients):
    backend = FakeBackend(['click "the OK button"\n', None, None])
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: len(backend.calls) >= 3)
    assert updates(client) == []


async def test_a_grounder_that_fails_does_not_stop_later_commands(serve, clients):
    class Broken(FakeGrounder):
        def locate(self, image, target):
            raise OSError("connection refused")

    backend = FakeBackend(['click "the OK button"\n', "press enter\n", None, None])
    session, client, _ = await start(serve, clients, backend, grounder=Broken())
    await until(lambda: len(updates(client)) >= 1)
    assert [u["command"]["type"] for u in updates(client)] == ["computer.press"]
    assert session.engine.grounding[0]["found"] is False


async def test_a_server_with_one_loaded_model_refuses_a_second_session_until_the_first_ends(serve, clients):
    import pytest

    from sd_server.simclient import SignalingError

    backend = FakeBackend([None] * 40)
    running = await serve(token=TOKEN, backend=lambda: backend, system_prompt="x", engine=EngineConfig(unit_seconds=UNIT), max_sessions=1,
        media=MediaConfig(first_frame_timeout=5, clock_sync_timeout=3))
    first = clients(running.url, video=NumberedVideoTrack(), audio=ToneAudioTrack(440.0))
    await first.connect()
    second = clients(running.url, video=NumberedVideoTrack(), audio=ToneAudioTrack(440.0))
    with pytest.raises(SignalingError) as refused:
        await second.connect()
    assert refused.value.status == 503 and refused.value.body["error"]["code"] == "server_busy"
    await first.close()
    for session in list(running.sessions.values()):
        await session.close()
    third = clients(running.url, video=NumberedVideoTrack(), audio=ToneAudioTrack(440.0))
    await third.connect()


class LateBackend(FakeBackend):
    def prefill(self, audio, frame, t):
        super().prefill(audio, frame, t)
        self.ends = [call.t for call in self.calls]

    def generate(self):
        if len(self.calls) == 4:
            yield Text("click 500,500\n", self.ends[1])
            yield TurnEnd()
        else:
            yield Listening()


async def test_text_decided_on_an_earlier_frame_keeps_that_frames_capture_time(serve, clients):
    backend = LateBackend([])
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: len(updates(client)) >= 1)
    [update] = [u for u in updates(client) if u["op"] == "ready"]
    assert update["input_video_capture_ntp_ms"] == session.engine.timings[1].frame_capture_ntp_ms
    assert update["input_video_capture_ntp_ms"] != session.engine.timings[3].frame_capture_ntp_ms


async def test_the_focus_settle_sleep_reaches_the_client_but_not_the_model(serve, clients):
    backend = FakeBackend(['click 500,500\ntype "hi"\n'] + [None] * 6)
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: len(session.log.results) >= 3)
    await until(lambda: any("Command results" in text for call in backend.calls for text in call.texts))
    ready = [(u["command_id"], u["command"]["type"]) for u in updates(client) if u["op"] == "ready"]
    assert ready == [("cmd_1", "computer.click"), ("settle_1", "computer.sleep"), ("cmd_2", "computer.text")]
    fed = [text for call in backend.calls for text in call.texts if text.startswith("Command results")]
    assert "settle" not in " ".join(fed) and "cmd_1" in " ".join(fed)


def receipts(client):
    return [e for e in client.events if e["type"] == "input.accepted" and e.get("input") == "audio"]


async def longest_quiet(client, seconds):
    count, changed, longest = len(client.events), time.monotonic(), 0.0
    deadline = changed + seconds
    while time.monotonic() < deadline:
        await asyncio.sleep(0.02)
        if len(client.events) != count:
            count, longest, changed = len(client.events), max(longest, time.monotonic() - changed), time.monotonic()
    return max(longest, time.monotonic() - changed)


async def test_a_silent_model_still_gets_an_event_to_the_client_well_inside_its_reply_watchdog(serve, clients, monkeypatch):
    from sd_server import protocol

    monkeypatch.setattr(protocol, "SILENCE_RECEIPT_SECONDS", 0.5)
    backend = FakeBackend([None] * 40)
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: receipts(client))
    assert await longest_quiet(client, 3.0) <= 0.5 + 3 * UNIT
    first = receipts(client)[0]
    assert first == {"event_id": first["event_id"], "type": "input.accepted", "input": "audio", "delivery": "inference_transport"}
    assert {e["type"] for e in client.events} == {"session.created", "input.accepted"}


async def test_no_receipt_while_the_model_writes_commands_or_is_still_working(serve, clients, monkeypatch):
    from sd_server import protocol

    monkeypatch.setattr(protocol, "SILENCE_RECEIPT_SECONDS", 0.0)
    backend = FakeBackend(["click 1,1\n"] * 40)
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: session.engine is not None and len(session.engine.timings) >= 6)
    assert receipts(client) == []

    class Working(FakeBackend):
        def generate(self):
            return iter(())

    working = Working([])
    session, client, _ = await start(serve, clients, working)
    await until(lambda: session.engine is not None and len(session.engine.timings) >= 6)
    assert receipts(client) == []


def test_the_receipt_interval_plus_the_engines_lag_stays_inside_the_clients_15_s_watchdog():
    from sd_server import protocol

    config = EngineConfig()
    assert protocol.SILENCE_RECEIPT_SECONDS + (config.max_lag_units + 1) * config.unit_seconds < 15


async def test_units_stop_while_no_audio_comes_in_and_resume_with_only_their_own_audio(serve, clients):
    backend = FakeBackend([None] * 400)
    session, client, _ = await start(serve, clients, backend, engine=EngineConfig(unit_seconds=UNIT, result_frame_wait=0.0))
    await until(lambda: len(backend.calls) >= 4)
    receiver = next(r for r in session._pc.getReceivers() if r.track and r.track.kind == "audio")
    handle = receiver._handle_rtp_packet
    cut = {"on": True}

    async def lossy(packet, arrival_time_ms):
        if not cut["on"]:
            await handle(packet, arrival_time_ms)

    receiver._handle_rtp_packet = lossy
    cut_at = time.time()
    await asyncio.sleep(2.5)
    during = [c for c in backend.calls if c.t > cut_at + session.engine.config.stall_seconds + 2 * UNIT]
    cut["on"] = False
    restored = time.time()
    await until(lambda: any(c.t > restored + 2 * UNIT for c in backend.calls))
    assert during == []
    assert session.engine.stalled_units >= 4
    resumed = next(c for c in backend.calls if c.t > cut_at + 2.5)
    assert resumed.audio_samples is None or resumed.audio_samples <= 2 * 4000
