import asyncio
import json

import pytest

import swift_port as swift
from sd_server import protocol
from sd_server.script import default_script

EVENT_TYPES = {
    "session.created", "computer.commands", "computer.label.updated", "computer.safety.started",
    "computer.safety.finished", "input.accepted", "accepted", "error", "closed", "something.new",
}
UPDATE_KEYS_FROM_CODE = {"begins_typing", "ink_preview"}


def fixtures():
    return swift.swift_fixtures()


def fixture_events():
    return [f for f in fixtures() if f["type"] in EVENT_TYPES]


def fixture_commands():
    return [f for f in fixtures() if f["type"] not in EVENT_TYPES]


def test_swift_fixtures_are_found_and_decode_with_the_port():
    events = fixture_events()
    assert len(events) >= 15 and len(fixture_commands()) >= 20
    kinds = {swift.decode(json.dumps(e))[0] for e in events}
    assert {"sessionCreated", "commands", "labelUpdated", "serviceError", "accepted", "unknown"} <= kinds


def test_swift_drawing_fixtures_agree_with_the_port():
    valid = [c for c in fixture_commands() if swift.drawing_is_valid(c)]
    assert len(valid) >= 15
    assert not swift.drawing_is_valid({"type": "computer.rect", "from": [10, 20]})
    assert not swift.drawing_is_valid({"type": "computer.circle", "center": [1, 2]})
    assert not swift.drawing_is_valid({"type": "computer.polyline", "points": [[1, 2]]})


def emitted_events() -> list[dict]:
    events = [protocol.session_created("rtc_x")]
    events += [step.event for step in default_script()]
    events += [
        protocol.accepted_event("evt_1"),
        protocol.error_event("Too many desktop commands are awaiting results.", code="limit_exceeded"),
        protocol.error_event("Expected a valid computer-profile event.", code="invalid_event", client_event_id="evt_7"),
        protocol.closed_event("server_shutdown"),
    ]
    return [{"event_id": f"event_{n}", **e} for n, e in enumerate(events, 1)]


def test_every_emitted_event_decodes_to_its_kind():
    expected = {
        "session.created": "sessionCreated", "computer.commands": "commands", "computer.label.updated": "labelUpdated",
        "computer.safety.started": "safetyStarted", "computer.safety.finished": "safetyFinished",
        "input.accepted": "accepted", "error": "serviceError", "closed": "closed",
    }
    for event in emitted_events():
        assert swift.decode(protocol.encode_event(event))[0] == expected[event["type"]]


def test_session_created_has_the_fixture_shape():
    fixture = next(e for e in fixture_events() if e["type"] == "session.created" and "computer" in e["session"])
    emitted = {"event_id": "event_1", **protocol.session_created("rtc_test")}
    assert swift.shape(emitted) == swift.shape(fixture)


def test_error_events_have_the_fixture_shape():
    fixtures_by_code = {f["error"]["code"]: f for f in fixture_events() if f["type"] == "error" and "code" in f.get("error", {})}
    for code, event in {
        "invalid_event": protocol.error_event("m", code="invalid_event", client_event_id="evt_7"),
        "limit_exceeded": protocol.error_event("m", code="limit_exceeded"),
    }.items():
        assert swift.shape(event) == swift.shape(fixtures_by_code[code])


def test_input_accepted_has_the_fixture_shape():
    fixture = next(e for e in fixture_events() if e["type"] == "input.accepted")
    assert swift.shape({"event_id": "e", **protocol.accepted_event("evt_9")}) == swift.shape(fixture)


def test_emitted_commands_use_only_fields_the_client_reads():
    fixture_update_keys = {
        key for e in fixture_events() if e["type"] == "computer.commands" for u in e["updates"] for key in u
    }
    allowed = fixture_update_keys | UPDATE_KEYS_FROM_CODE
    for event in emitted_events():
        if event["type"] != "computer.commands":
            continue
        assert set(event) == {"event_id", "type", "updates"}  # batch_seq is added on the wire
        for update in event["updates"]:
            assert set(update) <= allowed
            assert update["op"] in ("begin", "delta", "ready", "cancelled")


def test_every_ready_command_is_understood_by_the_client():
    seen = set()
    for event in emitted_events():
        if event["type"] != "computer.commands":
            continue
        for command_id, command, update in swift.ready_commands(event["updates"]):
            assert command_id
            seen.add(command["type"])
            if command["type"] in swift.DRAW_TYPES:
                assert swift.drawing_is_valid(command, update.get("points")), command
            else:
                assert swift.action_is_supported(command), command
    assert {"computer.label", "computer.ink", "computer.arc", "computer.click", "computer.text"} <= seen


def test_label_updated_is_understood_by_the_client():
    event = next(e for e in emitted_events() if e["type"] == "computer.label.updated")
    assert isinstance(event["label_id"], str) and event["text"].strip()
    assert swift.point(event.get("at")) is None or event["at"]
    assert event["style"]["text_style"] in {"headline", "body", "title1"}


def test_command_results_encoding_is_accepted_by_the_server():
    # the Swift client sends exactly these keys: LiveClientMessage.commandResults(...).encoded
    message = {"event_id": "evt_1", "type": "computer.command.results", "results": [
        {"command_id": "a", "status": "succeeded"},
        {"command_id": "b", "status": "failed", "code": "secure_field"},
    ]}
    parsed = protocol.parse_command_results(protocol.parse_client_message(json.dumps(message), set()))
    assert [(r.command_id, r.status, r.code) for r in parsed] == [("a", "succeeded", None), ("b", "failed", "secure_field")]


def test_swift_result_codes_pass_server_validation():
    import re

    source = (swift.SWIFT_TESTS.parents[1] / "Sources/OpenDiveCore/Live/LiveCommandResult.swift").read_text()
    codes = set(re.findall(r'"([a-z_]+)"', source[source.index("init(commandID: String, result"):]))
    codes -= {"command_id", "status", "code", "succeeded", "failed", "skipped", "interrupted"}
    assert {"user_input", "stale_context", "cancelled", "not_confirmed", "unsupported", "invalid_command"} <= codes
    assert all(protocol.RESULT_CODE.fullmatch(c) for c in codes)
