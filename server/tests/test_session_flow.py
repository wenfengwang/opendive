import asyncio
import json

import pytest

from sd_server import protocol
from sd_server.script import Step, commands, default_script, ready

from conftest import TOKEN


def update_ops(events):
    return [
        (u["op"], u["command_id"], (u.get("command") or {}).get("type"))
        for e in events if e["type"] == "computer.commands" for u in e["updates"]
    ]


async def run_to_completion(client, session):
    await client.connect()
    await asyncio.wait_for(session.script_finished.wait(), 10)


async def test_connect_negotiates_the_channel_and_announces_the_session(serve, clients):
    running = await serve(token=TOKEN)
    client = clients(running.url, context="Speak briefly.")
    session_id = await client.connect()

    assert client.channel.id == 0 and client.channel.negotiated and client.channel.ordered
    assert client.channel.label == ""
    assert session_id.startswith("rtc_")

    await client.wait_for(lambda events: bool(events))
    first = client.events[0]
    assert first["type"] == "session.created"
    assert first["session"]["id"] == session_id
    assert first["session"]["computer"]["platform"] == "macos"
    assert first["session"]["tools"] == []

    session = running.sessions[session_id]
    assert session._channel.id == 0 and session._channel.negotiated and session._channel.ordered
    assert session.log.context == "Speak briefly."


async def test_offer_uses_h264_and_opus_like_the_macos_client(clients):
    sdp = await clients("http://unused/").create_offer()
    lines = sdp.splitlines()
    assert any(l == "a=rtpmap:" + l.split(":")[1].split()[0] + " H264/90000" for l in lines if "H264/90000" in l)
    assert not any("VP8" in l or "VP9" in l for l in lines)
    assert any("opus/48000/2" in l for l in lines)
    assert "m=application" in sdp and sum(l.startswith("m=") for l in lines) == 3


async def test_scripted_sequence(serve, clients):
    running = await serve()
    client = clients(running.url)
    session_id = await client.connect()
    session = running.sessions[session_id]
    await asyncio.wait_for(session.script_finished.wait(), 10)
    events = client.events

    assert [e["type"] for e in events][0] == "session.created"
    assert [e["event_id"] for e in events] == [f"event_{n}" for n in range(1, len(events) + 1)]
    assert {e["type"] for e in events} == {
        "session.created", "computer.commands", "computer.label.updated",
        "computer.safety.started", "computer.safety.finished",
    }
    batches = [e["batch_seq"] for e in events if e["type"] == "computer.commands"]
    assert batches == list(range(1, len(batches) + 1))

    ops = update_ops(events)
    assert {op for op, _, _ in ops} == {"begin", "delta", "ready", "cancelled"}
    types = {t for op, _, t in ops if op == "ready"}
    assert {
        "computer.move", "computer.click", "computer.scroll", "computer.text", "computer.press", "computer.hotkey",
        "computer.sleep", "computer.label", "computer.platter", "computer.rect", "computer.fill", "computer.line",
        "computer.circle", "computer.arc", "computer.polyline", "computer.ink", "computer.clear", "computer.finish",
    } <= types
    assert ops[-1] == ("ready", "cmd_finish", "computer.finish")


async def test_updates_per_command_follow_begin_delta_ready(serve, clients):
    running = await serve()
    client = clients(running.url)
    session = running.sessions[await client.connect()]
    await asyncio.wait_for(session.script_finished.wait(), 10)

    typing = [u for e in client.events if e["type"] == "computer.commands" for u in e["updates"] if u["command_id"] == "cmd_text"]
    assert [u["op"] for u in typing] == ["begin", "delta", "delta", "delta", "ready"]
    assert typing[0]["begins_typing"] is True
    assert "".join(u["append"] for u in typing if u["op"] == "delta") == typing[-1]["command"]["text"] == "hello world"

    cancelled = [u for e in client.events if e["type"] == "computer.commands" for u in e["updates"] if u["command_id"] == "cmd_blocked"]
    assert [u["op"] for u in cancelled] == ["begin", "cancelled"]

    for event in client.events:
        for update in event.get("updates", []):
            assert isinstance(update["input_video_capture_ntp_ms"], int)


async def test_capture_time_is_ntp_milliseconds(serve, clients):
    running = await serve(clock=lambda: 1_700_000_000.5, script=lambda: [commands(ready("c", {"type": "computer.clear"}))])
    client = clients(running.url)
    await client.connect()
    await client.wait_for(lambda events: len(events) >= 2)
    assert client.events[1]["updates"][0]["input_video_capture_ntp_ms"] == (1_700_000_000 + 2_208_988_800) * 1000 + 500


async def test_command_results_round_trip(serve, clients):
    running = await serve()
    client = clients(running.url)
    session = running.sessions[await client.connect()]
    await asyncio.wait_for(session.script_finished.wait(), 10)

    issued = [cid for op, cid, _ in update_ops(client.events) if op == "ready"]
    assert [r.command_id for r in session.log.results] == issued
    assert all(r.status == "succeeded" and r.code is None for r in session.log.results)
    assert session._pending == set()
    assert all(m["type"] == "computer.command.results" for m in session.log.received)
    assert not session.log.rejected


async def test_non_succeeded_results_are_recorded_with_their_code(serve, clients):
    running = await serve(script=lambda: [commands(
        ready("a", {"type": "computer.click", "at": [1, 2]}),
        ready("b", {"type": "computer.click", "at": [3, 4]}),
        ready("c", {"type": "computer.click", "at": [5, 6]}),
        ready("d", {"type": "computer.click", "at": [7, 8]}),
    )])
    client = clients(running.url, auto_results=False)
    session = running.sessions[await client.connect()]
    await client.wait_for(lambda events: len(events) >= 2)
    client.send_results(
        {"command_id": "a", "status": "failed", "code": "secure_field"},
        {"command_id": "b", "status": "skipped", "code": "stale_context"},
        {"command_id": "c", "status": "interrupted", "code": "user_input"},
        {"command_id": "d", "status": "succeeded"},
    )
    await asyncio.wait_for(session.script_finished.wait(), 10)
    assert [(r.command_id, r.status, r.code) for r in session.log.results] == [
        ("a", "failed", "secure_field"), ("b", "skipped", "stale_context"),
        ("c", "interrupted", "user_input"), ("d", "succeeded", None),
    ]


@pytest.mark.parametrize("results", [
    [{"command_id": "a", "status": "succeeded", "code": "ok"}],
    [{"command_id": "a", "status": "failed"}],
    [{"command_id": "a", "status": "failed", "code": "Bad Code"}],
    [{"command_id": "a", "status": "done"}],
    [{"command_id": "", "status": "succeeded"}],
    [{"status": "succeeded"}],
    [],
    [{"command_id": "nope", "status": "succeeded"}],
    [{"command_id": "a", "status": "succeeded"}, {"command_id": "a", "status": "succeeded"}],
    [{"command_id": "a", "status": "succeeded"}, {"command_id": "nope", "status": "succeeded"}],
])
async def test_invalid_results_are_rejected_and_keep_the_command_pending(serve, clients, results):
    running = await serve(script=lambda: [commands(ready("a", {"type": "computer.clear"}))], )
    client = clients(running.url, auto_results=False)
    session = running.sessions[await client.connect()]
    await client.wait_for(lambda events: len(events) >= 2)
    message = client.send_results(*results)
    await client.wait_for(lambda events: any(e["type"] == "error" for e in events))

    error = next(e for e in client.events if e["type"] == "error")["error"]
    assert error["client_event_id"] == message["event_id"]
    assert error["code"] in ("invalid_event", "unknown_command")
    assert session._pending == {"a"} and session.log.results == []
    assert not session.script_finished.is_set()


async def test_text_append_is_recorded_and_accepted(serve, clients):
    running = await serve(script=lambda: [])
    client = clients(running.url)
    session = running.sessions[await client.connect()]
    message = client.send("input.text.append", text="open Safari")
    await client.wait_for(lambda events: any(e["type"] == "input.accepted" for e in events))

    accepted = next(e for e in client.events if e["type"] == "input.accepted")
    assert accepted["client_event_id"] == message["event_id"]
    assert accepted["delivery"] == "inference_transport"
    assert session.log.text_appends == ["open Safari"]
    assert session.log.received == [message]

    client.send("audio_clear")
    await asyncio.sleep(0.2)
    assert session.log.audio_clears == 1


@pytest.mark.parametrize("payload", [
    {"type": "input.text.append"},
    {"type": "input.text.append", "text": ""},
    {"type": "input.text.append", "text": 3},
    {"type": "computer.nonsense"},
    {},
])
async def test_invalid_client_events_get_an_error_that_keeps_the_session(serve, clients, payload):
    running = await serve(script=lambda: [])
    client = clients(running.url)
    session = running.sessions[await client.connect()]
    event_id = "evt_bad"
    client.send_raw(json.dumps({"event_id": event_id, **payload}))
    await client.wait_for(lambda events: any(e["type"] == "error" for e in events))
    error = next(e for e in client.events if e["type"] == "error")["error"]
    assert error["client_event_id"] == event_id
    assert error["type"] == "invalid_request_error"
    assert session.log.text_appends == [] and len(session.log.rejected) == 1


@pytest.mark.parametrize("raw,code", [
    ("not json", "invalid_json"),
    ("[]", "invalid_json"),
    ('{"type":"audio_clear"}', "invalid_event"),
    ('{"event_id":"","type":"audio_clear"}', "invalid_event"),
    ('{"event_id":7,"type":"audio_clear"}', "invalid_event"),
])
async def test_events_without_a_usable_event_id_get_an_error_without_client_event_id(serve, clients, raw, code):
    running = await serve(script=lambda: [])
    client = clients(running.url)
    await client.connect()
    client.send_raw(raw)
    await client.wait_for(lambda events: any(e["type"] == "error" for e in events))
    error = next(e for e in client.events if e["type"] == "error")["error"]
    assert error["code"] == code and "client_event_id" not in error


async def test_duplicate_event_ids_are_rejected(serve, clients):
    running = await serve(script=lambda: [])
    client = clients(running.url)
    session = running.sessions[await client.connect()]
    client.send_raw('{"event_id":"evt_1","type":"input.text.append","text":"a"}')
    client.send_raw('{"event_id":"evt_1","type":"input.text.append","text":"b"}')
    await client.wait_for(lambda events: any(e["type"] == "error" for e in events))
    error = next(e for e in client.events if e["type"] == "error")["error"]
    assert error["code"] == "duplicate_event_id" and error["client_event_id"] == "evt_1"
    assert session.log.text_appends == ["a"]


async def test_pending_limit_holds_commands_and_reports_limit_exceeded(serve, clients):
    ids = [f"c{n}" for n in range(3)]
    running = await serve(
        max_pending=2,
        script=lambda: [
            commands(*(ready(i, {"type": "computer.click", "at": [1, 1]}) for i in ids[:2])),
            commands(ready(ids[2], {"type": "computer.click", "at": [1, 1]})),
        ],
    )
    client = clients(running.url, auto_results=False)
    session = running.sessions[await client.connect()]
    await client.wait_for(lambda events: any(e["type"] == "error" for e in events))

    error = next(e for e in client.events if e["type"] == "error")["error"]
    assert error["code"] == "limit_exceeded" and "client_event_id" not in error
    assert [e["type"] for e in client.events] == ["session.created", "computer.commands", "error"]

    client.send_results({"command_id": "c0", "status": "succeeded"})
    await client.wait_for(lambda events: len([e for e in events if e["type"] == "computer.commands"]) == 2)
    assert [e["type"] for e in client.events].count("error") == 1
    client.send_results({"command_id": "c1", "status": "succeeded"}, {"command_id": "c2", "status": "succeeded"})
    await asyncio.wait_for(session.script_finished.wait(), 10)


async def test_default_pending_limit_is_128():
    assert protocol.MAX_PENDING_RESULTS == 128


async def test_expired_token_is_refreshed_once(serve):
    from sd_server.simclient import SimClient

    running = await serve(token="fresh")
    calls = []

    async def provider(refresh: bool) -> str:
        calls.append(refresh)
        return "fresh" if refresh else "stale"

    client = SimClient(running.url, provider)
    try:
        session_id = await client.connect()
    finally:
        await client.close()
    assert calls == [False, True]
    assert client.signaling_statuses == [401, 200]
    assert session_id in running.sessions


async def test_signaling_error_surfaces_the_service_message(serve, clients):
    from sd_server.simclient import SignalingError

    running = await serve(token=TOKEN)
    client = clients(running.url, token="wrong")
    with pytest.raises(SignalingError) as info:
        await client.connect()
    assert info.value.status == 401
    assert client.signaling_statuses == [401, 401]


async def test_oversized_context_is_refused_end_to_end(serve, clients):
    from sd_server.simclient import SignalingError

    running = await serve()
    client = clients(running.url, context="a" * (protocol.MAX_CONTEXT_BYTES + 1))
    with pytest.raises(SignalingError) as info:
        await client.connect()
    assert info.value.status == 413 and "too large" in info.value.message


async def test_media_flows_to_the_server(serve, clients):
    running = await serve(script=lambda: [])
    client = clients(running.url)
    session = running.sessions[await client.connect()]
    for _ in range(100):
        if session.log.media_frames["video"] and session.log.media_frames["audio"]:
            break
        await asyncio.sleep(0.1)
    assert session.log.media_frames["video"] > 0
    assert session.log.media_frames["audio"] > 0


async def test_shutdown_sends_closed(serve, clients):
    running = await serve(script=lambda: [])
    client = clients(running.url)
    await client.connect()
    await client.wait_for(lambda events: bool(events))
    await running.server.close()
    await client.wait_for(lambda events: any(e["type"] == "closed" for e in events))
    closed = next(e for e in client.events if e["type"] == "closed")
    assert closed["reason"] == "server_shutdown"


async def test_sessions_are_independent(serve, clients):
    running = await serve()
    a, b = clients(running.url), clients(running.url)
    ids = await asyncio.gather(a.connect(), b.connect())
    assert ids[0] != ids[1]
    sessions = [running.sessions[i] for i in ids]
    await asyncio.gather(*(asyncio.wait_for(s.script_finished.wait(), 15) for s in sessions))
    assert all(len(s.log.results) == len(sessions[0].log.results) > 0 for s in sessions)
    assert a.events[0]["session"]["id"] == ids[0] and b.events[0]["session"]["id"] == ids[1]


async def test_event_size_limit():
    from sd_server.protocol import encode_event

    with pytest.raises(ValueError):
        encode_event({"type": "x", "pad": "a" * protocol.MAX_EVENT_BYTES})


async def test_close_racing_the_peer_connections_own_close_leaves_both_clean(serve, clients):
    running = await serve(script=lambda: [])
    client = clients(running.url)
    session = running.sessions[await client.connect()]
    own = asyncio.ensure_future(session._pc.close())
    await asyncio.sleep(0)
    session._spawn(session.close())
    await asyncio.wait_for(own, 5)
    await asyncio.wait_for(session.closed.wait(), 5)
    assert own.exception() is None


async def test_client_going_away_closes_the_session_once_without_loop_errors(serve, clients):
    errors = []
    loop = asyncio.get_running_loop()
    previous = loop.get_exception_handler()
    loop.set_exception_handler(lambda _, context: errors.append(context))
    try:
        running = await serve(script=lambda: [])
        client = clients(running.url)
        session = running.sessions[await client.connect()]
        await client.close()
        await asyncio.wait_for(session.closed.wait(), 10)
        await asyncio.sleep(0.5)
        await session.close()
    finally:
        loop.set_exception_handler(previous)
    assert errors == []


def ready_ids(updates):
    return [(u["command_id"], u["command"]["type"]) for u in updates if u["op"] == "ready"]


async def test_keyboard_input_right_after_a_pointer_press_waits_for_focus_to_settle():
    from sd_server.script import begin, delta
    from sd_server.session import Session

    session = Session("s")
    try:
        out = session._settle_focus([
            ready("c", {"type": "computer.click", "at": [1, 2]}, input_video_capture_ntp_ms=7),
            begin("t", "computer.text", begins_typing=True, input_video_capture_ntp_ms=7),
            delta("t", field="text", append="hi", input_video_capture_ntp_ms=7),
            ready("l", {"type": "computer.label", "text": "typing"}),
            ready("t", {"type": "computer.text", "text": "hi"}, input_video_capture_ntp_ms=7),
            ready("e", {"type": "computer.press", "key": "enter"}),
        ])
    finally:
        await session.close()
    assert ready_ids(out) == [
        ("c", "computer.click"), ("l", "computer.label"), ("settle_1", "computer.sleep"), ("t", "computer.text"), ("e", "computer.press"),
    ]
    settle = next(u for u in out if u["command_id"] == "settle_1")
    assert settle == {
        "op": "ready", "command_id": "settle_1", "command": {"type": "computer.sleep", "ms": float(protocol.FOCUS_SETTLE_MS)},
        "input_video_capture_ntp_ms": 7,
    }


@pytest.mark.parametrize("between", [
    [ready("m", {"type": "computer.move", "x": {"absolute": 1}, "y": {"absolute": 2}})],
    [ready("w", {"type": "computer.sleep", "ms": 300.0})],
    [ready("s", {"type": "computer.scroll", "dy": 3, "dx": 0})],
])
async def test_other_queued_input_between_press_and_keyboard_needs_no_settle(between):
    from sd_server.session import Session

    session = Session("s")
    try:
        out = session._settle_focus([ready("c", {"type": "computer.click", "at": [1, 2]}), *between, ready("k", {"type": "computer.hotkey", "keys": ["cmd", "v"]})])
    finally:
        await session.close()
    assert not any(u["command_id"].startswith("settle_") for u in out)


async def test_the_settle_spans_batches_and_counts_time_since_the_press_was_answered(serve, clients):
    running = await serve(script=lambda: [
        commands(ready("c1", {"type": "computer.click", "at": [1, 2]})),
        commands(ready("t1", {"type": "computer.text", "text": "a"}), delay=0.4),
        commands(ready("c2", {"type": "computer.click", "at": [1, 2]})),
        commands(ready("t2", {"type": "computer.text", "text": "b"}), delay=0.1),
        commands(ready("c3", {"type": "computer.click", "at": [1, 2]})),
        commands(ready("t3", {"type": "computer.text", "text": "c"}), delay=0.1),
    ])
    client = clients(running.url, auto_results=False)
    session = running.sessions[await client.connect()]

    async def answer(command_id, status="succeeded", code=None):
        await client.wait_for(lambda events: command_id in [cid for _, cid, _ in update_ops(events)])
        client.send_results({"command_id": command_id, "status": status} | ({"code": code} if code else {}))

    await answer("c1")
    await answer("t1")
    await answer("c2", "skipped", "user_input")
    await answer("t2")
    await answer("c3")
    await client.wait_for(lambda events: "t3" in [cid for _, cid, _ in update_ops(events)])
    ids = [cid for op, cid, _ in update_ops(client.events) if op == "ready"]
    assert ids == ["c1", "t1", "c2", "t2", "c3", "settle_1", "t3"]
    sleep = next(u for e in client.events if e["type"] == "computer.commands" for u in e["updates"] if u["command_id"] == "settle_1")
    assert 0 < sleep["command"]["ms"] < protocol.FOCUS_SETTLE_MS
