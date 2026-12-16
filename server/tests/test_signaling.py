import json

import aiohttp
import pytest

from sd_server import protocol

from conftest import TOKEN, request_body

JSON = {"Content-Type": "application/json"}


def auth(token: str = TOKEN) -> dict:
    return {**JSON, "Authorization": f"Bearer {token}"}


async def post(url: str, body: bytes | str, headers: dict) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as http:
        async with http.post(url, data=body, headers=headers) as response:
            return response.status, await response.json(content_type=None)


def assert_error(body: dict, code: str, param: str | None = None) -> None:
    error = body["error"]
    assert set(error) == {"message", "type", "code", "param"}
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    if param is not None:
        assert error["param"] == param


async def test_success_shape(serve, offer_sdp):
    running = await serve(token=TOKEN)
    status, body = await post(running.url, request_body(offer_sdp), auth())
    assert status == 200
    assert set(body) == {"session", "transport"}
    assert body["session"]["id"].startswith("rtc_")
    assert body["transport"]["type"] == "webrtc"
    answer = body["transport"]["sdp"]
    assert answer.startswith("v=0") and "m=video" in answer and "m=application" in answer
    assert list(running.sessions) == [body["session"]["id"]]


async def test_context_is_recorded(serve, offer_sdp):
    running = await serve()
    _, body = await post(running.url, request_body(offer_sdp, session__context="Speak briefly."), auth())
    assert running.sessions[body["session"]["id"]].log.context == "Speak briefly."


async def test_dcid_is_optional(serve, offer_sdp):
    running = await serve()
    status, _ = await post(running.url, request_body(offer_sdp, transport__dcid=...), auth())
    assert status == 200


@pytest.mark.parametrize("headers", [
    JSON,
    {**JSON, "Authorization": "Bearer"},
    {**JSON, "Authorization": "Bearer   "},
    {**JSON, "Authorization": "Basic abc"},
    {**JSON, "Authorization": "Bearer wrong"},
])
async def test_rejects_bad_credentials(serve, offer_sdp, headers):
    running = await serve(token=TOKEN)
    status, body = await post(running.url, request_body(offer_sdp), headers)
    assert status == 401
    assert_error(body, "invalid_token")
    assert running.sessions == {}


async def test_any_bearer_accepted_without_configured_token(serve, offer_sdp):
    running = await serve()
    status, _ = await post(running.url, request_body(offer_sdp), auth("anything"))
    assert status == 200


async def test_auth_is_checked_before_the_body(serve):
    running = await serve(token=TOKEN)
    status, _ = await post(running.url, b"not json", JSON)
    assert status == 401


async def test_rejects_other_content_types(serve, offer_sdp):
    running = await serve()
    status, body = await post(running.url, request_body(offer_sdp), {"Authorization": f"Bearer {TOKEN}", "Content-Type": "text/plain"})
    assert status == 415
    assert_error(body, "unsupported_media_type")


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b"null", b"\xff\xfe"])
async def test_rejects_malformed_json(serve, raw):
    running = await serve()
    status, body = await post(running.url, raw, auth())
    assert status == 400
    assert body["error"]["code"] in ("invalid_json", "invalid_request")
    assert running.sessions == {}


@pytest.mark.parametrize("override,param", [
    ({"transport__type": "websocket"}, "transport.type"),
    ({"transport__sdp": ""}, "transport.sdp"),
    ({"transport__sdp": 5}, "transport.sdp"),
    ({"transport__sdp": ...}, "transport.sdp"),
    ({"transport__dcid": 1}, "transport.dcid"),
    ({"transport__dcid": "0"}, "transport.dcid"),
    ({"transport": "x"}, "transport"),
    ({"session": []}, "session"),
    ({"session__type": "realtime"}, "session.type"),
    ({"session__computer__platform": "windows"}, "session.computer.platform"),
    ({"session__computer": None}, "session.computer"),
    ({"session__context": 12}, "session.context"),
])
async def test_rejects_invalid_request_fields(serve, offer_sdp, override, param):
    running = await serve()
    status, body = await post(running.url, request_body(offer_sdp, **override), auth())
    assert status == 400
    assert_error(body, "invalid_request", param)
    assert running.sessions == {}


async def test_offer_without_video_is_rejected(serve, offer_sdp):
    running = await serve()
    sdp = "\r\n".join(line for line in offer_sdp.splitlines() if not line.startswith("m=video"))
    status, body = await post(running.url, request_body(sdp), auth())
    assert status == 400
    assert_error(body, "invalid_offer")
    assert body["error"]["message"] == "A video track is required."


async def test_offer_without_data_channel_is_rejected(serve, offer_sdp):
    running = await serve()
    sdp = "\r\n".join(line for line in offer_sdp.splitlines() if not line.startswith("m=application"))
    status, body = await post(running.url, request_body(sdp), auth())
    assert status == 400
    assert_error(body, "invalid_offer")


async def test_unparseable_offer_is_rejected(serve):
    running = await serve()
    status, body = await post(running.url, request_body("m=video 9 UDP/TLS/RTP/SAVPF 96\r\nm=application 9 x\r\n"), auth())
    assert status == 400
    assert_error(body, "invalid_offer")
    assert running.sessions == {}


async def test_offer_size_limit(serve, offer_sdp):
    running = await serve()
    padding = "a=x:" + "y" * (protocol.MAX_OFFER_BYTES - len(offer_sdp.encode()) - 6)
    at_limit = offer_sdp + "\r\n" + padding
    assert len(at_limit.encode()) == protocol.MAX_OFFER_BYTES
    status, body = await post(running.url, request_body(at_limit + "z"), auth())
    assert status == 413
    assert_error(body, "offer_too_large", "transport.sdp")
    assert running.sessions == {}


async def test_context_size_limit(serve, offer_sdp):
    running = await serve()
    status, _ = await post(running.url, request_body(offer_sdp, session__context="a" * protocol.MAX_CONTEXT_BYTES), auth())
    assert status == 200
    status, body = await post(running.url, request_body(offer_sdp, session__context="a" * (protocol.MAX_CONTEXT_BYTES + 1)), auth())
    assert status == 413
    assert_error(body, "context_too_large", "session.context")
    status, _ = await post(running.url, request_body(offer_sdp, session__context="é" * (protocol.MAX_CONTEXT_BYTES // 2 + 1)), auth())
    assert status == 413


async def test_request_body_cap(serve):
    running = await serve()
    status, body = await post(running.url, b" " * (protocol.MAX_BODY_BYTES + 1), auth())
    assert status == 413
    assert_error(body, "request_too_large")


async def test_only_post_on_the_signaling_path(serve):
    running = await serve()
    async with aiohttp.ClientSession() as http:
        assert (await http.get(running.url, headers=auth())).status == 405
        assert (await http.post(running.url.replace("/realtime/sd", "/nope"), headers=auth())).status == 404


def test_request_encoding_matches_the_swift_client():
    from sd_server.simclient import encode_request

    body = json.loads(encode_request("v=0\r\n", "Speak briefly."))
    assert body == {
        "transport": {"type": "webrtc", "sdp": "v=0\r\n", "dcid": 0},
        "session": {
            "type": "skydive",
            "computer": {"platform": "macos", "timing": {"client_action_freshness": True}},
            "context": "Speak briefly.",
        },
    }
    assert "context" not in json.loads(encode_request("v=0\r\n"))["session"]
