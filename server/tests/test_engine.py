import asyncio
import time

import numpy as np

from sd_server.engine import EngineConfig
from sd_server.media import MediaConfig
from sd_server.model.fake import FakeBackend
from sd_server.simclient import NumberedVideoTrack, ToneAudioTrack, read_frame_number
from swift_port import LiveActionGate, capture_unix, ready_commands

from conftest import TOKEN

UNIT = 0.25
CAPTURE_TOLERANCE = 1 / 15


async def start(serve, clients, backend, *, engine=EngineConfig(unit_seconds=UNIT), **client_options):
    running = await serve(
        token=TOKEN, backend=lambda: backend, system_prompt="be brief", engine=engine,
        media=MediaConfig(first_frame_timeout=5, clock_sync_timeout=3),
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
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: len(backend.calls) >= 5)

    assert backend.prompt == "be brief" and backend.resets == 1
    assert all(call.audio_samples == 4000 for call in backend.calls)
    assert all(call.frame_size == (1280, 720) for call in backend.calls)
    ends = [call.t for call in backend.calls]
    assert all(abs((b - a) - UNIT) < 0.05 for a, b in zip(ends, ends[1:]))
    assert [t.listened for t in session.engine.timings[:4]] == [True, True, False, True]
    assert [u["command"]["type"] for u in updates(client)] == ["computer.click"]
    assert updates(client)[0]["command"]["at"] == [640, 360]


async def test_commands_carry_the_capture_time_of_the_frame_prefilled_for_their_unit(serve, clients):
    backend = FakeBackend([f"click {100 * n},100\n" for n in range(1, 6)])
    session, client, video = await start(serve, clients, backend)
    await until(lambda: len(updates(client)) >= 5)
    truth = sorted(video.captured.items())
    timings = {t.frame_capture_ntp_ms: t for t in session.engine.timings}
    for update in updates(client)[:5]:
        ntp_ms = update["input_video_capture_ntp_ms"]
        assert ntp_ms in timings
        unix = capture_unix(update)
        nearest = min(truth, key=lambda item: abs(item[1] - unix))
        assert abs(nearest[1] - unix) < CAPTURE_TOLERANCE
        assert nearest[0] == timings[ntp_ms].frame_seq
        assert unix <= timings[ntp_ms].unit_end + 0.01
        assert timings[ntp_ms].unit_end - unix < 2 * CAPTURE_TOLERANCE + 0.05
    logged = {entry["command_id"]: entry for entry in session.log.command_frames}
    assert all(entry["frame_seq"] is not None for entry in logged.values())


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
    backend = FakeBackend(["click 500,500\n"] * 12)
    session, client, _ = await start(serve, clients, backend)
    await until(lambda: len(updates(client)) >= 8)
    batch = updates(client)[:8]
    released = capture_unix(batch[3]) + 0.01

    gate = LiveActionGate()
    gate.user_took_control()
    assert {gate.admit(u["command_id"], capture_unix(u), True) for u in batch} == {"userInControl"}

    gate = LiveActionGate()
    gate.user_released_control(released)
    verdicts = [gate.admit(u["command_id"], capture_unix(u), True) for u in batch]
    before = [v for v, u in zip(verdicts, batch) if capture_unix(u) < released]
    after = [v for v, u in zip(verdicts, batch) if capture_unix(u) >= released]
    assert before and after
    assert set(before) == {"staleFrame"} and set(after) == {None}
