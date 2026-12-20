import json
import re
from dataclasses import dataclass
from typing import Any

MAX_OFFER_BYTES = 10 * 1024 * 1024
MAX_CONTEXT_BYTES = 32_768
MAX_EVENT_BYTES = 65_536
MAX_PENDING_RESULTS = 128
DATA_CHANNEL_ID = 0
NTP_UNIX_OFFSET_SECONDS = 2_208_988_800

# A JSON-escaped SDP is at most ~7% larger than the SDP; the cap only bounds what is buffered.
MAX_BODY_BYTES = 2 * MAX_OFFER_BYTES + 4 * MAX_CONTEXT_BYTES

RESULT_STATUSES = ("succeeded", "failed", "skipped", "interrupted")

# The macOS client draws these as soon as they arrive; every other command waits its turn in one input queue.
DRAWING_COMMANDS = frozenset({
    "computer.label", "label", "computer.rect", "computer.fill", "computer.line", "computer.clear", "computer.circle",
    "computer.ellipse", "computer.arc", "computer.polyline", "computer.ink", "computer.platter",
})
POINTER_PRESS_COMMANDS = frozenset({"computer.click", "computer.drag"})
# The client refuses keyboard input (`opendive_frontmost`) while OpenDive is the active app, checked when the command
# starts. A press that brings another app forward takes effect only after the client's main run loop turns.
KEYBOARD_COMMANDS = frozenset({"computer.text", "computer.press", "computer.hotkey", "computer.hold"})
WITHDRAWABLE_INPUTS = KEYBOARD_COMMANDS | POINTER_PRESS_COMMANDS | {
    "computer.move", "computer.scroll", "computer.type", "computer.sleep", "computer.wait",
}
FOCUS_SETTLE_MS = 200
# The client reports "no reply" when no event at all arrives within 15 s of the end of the user's speech.
SILENCE_RECEIPT_SECONDS = 5.0
RESULT_CODE = re.compile(r"[a-z0-9_-]+")


class ProtocolError(Exception):
    def __init__(self, status: int, code: str, message: str, *, type: str = "invalid_request_error", param: str = ""):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.type = type
        self.param = param

    def body(self) -> dict[str, Any]:
        return {"error": {"message": self.message, "type": self.type, "code": self.code, "param": self.param}}


@dataclass(frozen=True)
class SessionRequest:
    offer_sdp: str
    context: str | None


def _object(value: Any, param: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ProtocolError(400, "invalid_request", f"`{param}` must be an object.", param=param)
    return value


def parse_session_request(body: bytes) -> SessionRequest:
    try:
        root = json.loads(body)
    except (ValueError, RecursionError):
        raise ProtocolError(400, "invalid_json", "The request body is not valid JSON.") from None
    root = _object(root, "")
    transport = _object(root.get("transport"), "transport")
    if transport.get("type") != "webrtc":
        raise ProtocolError(400, "invalid_request", "`transport.type` must be \"webrtc\".", param="transport.type")
    sdp = transport.get("sdp")
    if not isinstance(sdp, str) or not sdp:
        raise ProtocolError(400, "invalid_request", "`transport.sdp` must be a non-empty string.", param="transport.sdp")
    if len(sdp.encode()) > MAX_OFFER_BYTES:
        raise ProtocolError(413, "offer_too_large", "The WebRTC offer is too large.", param="transport.sdp")
    dcid = transport.get("dcid", DATA_CHANNEL_ID)
    if isinstance(dcid, bool) or dcid != DATA_CHANNEL_ID:
        raise ProtocolError(400, "invalid_request", "`transport.dcid` must be 0.", param="transport.dcid")

    session = _object(root.get("session"), "session")
    if session.get("type") != "skydive":
        raise ProtocolError(400, "invalid_request", "`session.type` must be \"skydive\".", param="session.type")
    computer = _object(session.get("computer"), "session.computer")
    if computer.get("platform") != "macos":
        raise ProtocolError(400, "invalid_request", "`session.computer.platform` must be \"macos\".", param="session.computer.platform")
    timing = computer.get("timing")
    if timing is not None and not isinstance(timing, dict):
        raise ProtocolError(400, "invalid_request", "`session.computer.timing` must be an object.", param="session.computer.timing")
    context = session.get("context")
    if context is not None:
        if not isinstance(context, str):
            raise ProtocolError(400, "invalid_request", "`session.context` must be a string.", param="session.context")
        if len(context.encode()) > MAX_CONTEXT_BYTES:
            raise ProtocolError(413, "context_too_large", "The session context is too large.", param="session.context")

    lines = [line.strip() for line in sdp.splitlines()]
    if not any(line.startswith("m=video ") for line in lines):
        raise ProtocolError(400, "invalid_offer", "A video track is required.")
    if not any(line.startswith("m=application ") for line in lines):
        raise ProtocolError(400, "invalid_offer", "A data channel is required.")
    return SessionRequest(offer_sdp=sdp, context=context)


def session_response(session_id: str, answer_sdp: str) -> dict[str, Any]:
    return {"session": {"id": session_id}, "transport": {"type": "webrtc", "sdp": answer_sdp}}


def encode_event(event: dict[str, Any]) -> str:
    text = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    if len(text.encode()) > MAX_EVENT_BYTES:
        raise ValueError("event exceeds the 65,536 byte data channel limit")
    return text


def session_created(session_id: str) -> dict[str, Any]:
    return {
        "type": "session.created",
        "session": {
            "id": session_id,
            "computer": {
                "platform": "macos",
                "keyboard": {"layout": "en-US", "keys": ["space", "cmd"]},
                "drawing": {"supported": ["label", "fill", "clear"]},
                "timing": {"sleep_mode": "elapsed_credit"},
                "capabilities": ["pointer", "keyboard", "drawing", "timing"],
            },
            "tools": [],
        },
    }


def error_event(
    message: str,
    *,
    code: str,
    type: str = "invalid_request_error",
    client_event_id: str | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"type": type, "code": code, "message": message, "param": None}
    if client_event_id is not None:
        error["client_event_id"] = client_event_id
    return {"type": "error", "error": error}


def accepted_event(client_event_id: str) -> dict[str, Any]:
    return {"type": "input.accepted", "client_event_id": client_event_id, "delivery": "inference_transport"}


def audio_accepted_event() -> dict[str, Any]:
    return {"type": "input.accepted", "input": "audio", "delivery": "inference_transport"}


def closed_event(reason: str) -> dict[str, Any]:
    return {"type": "closed", "reason": reason}


class ClientEventError(Exception):
    def __init__(self, message: str, *, code: str = "invalid_event", client_event_id: str | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.client_event_id = client_event_id

    def event(self) -> dict[str, Any]:
        return error_event(self.message, code=self.code, client_event_id=self.client_event_id)


@dataclass(frozen=True)
class CommandResult:
    command_id: str
    status: str
    code: str | None


def parse_client_message(raw: str | bytes, seen_event_ids: set[str]) -> dict[str, Any]:
    """Every client message needs a unique `event_id`; errors name it so the client keeps the session."""
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError):
        raise ClientEventError("The event is not valid JSON.", code="invalid_json") from None
    if not isinstance(message, dict):
        raise ClientEventError("Expected a JSON object event.", code="invalid_json")
    event_id = message.get("event_id")
    if not isinstance(event_id, str) or not event_id:
        raise ClientEventError("Expected a unique event_id.", code="invalid_event")
    if event_id in seen_event_ids:
        raise ClientEventError("Duplicate event_id.", code="duplicate_event_id", client_event_id=event_id)
    seen_event_ids.add(event_id)
    return message


def parse_command_results(message: dict[str, Any]) -> list[CommandResult]:
    event_id = message["event_id"]

    def invalid(text: str) -> ClientEventError:
        return ClientEventError(text, client_event_id=event_id)

    items = message.get("results")
    if not isinstance(items, list) or not items:
        raise invalid("Expected a non-empty results array.")
    results = []
    for item in items:
        if not isinstance(item, dict):
            raise invalid("Expected a valid computer-profile event.")
        command_id, status, code = item.get("command_id"), item.get("status"), item.get("code")
        if not isinstance(command_id, str) or not command_id or status not in RESULT_STATUSES:
            raise invalid("Expected a valid computer-profile event.")
        if status == "succeeded":
            if set(item) - {"command_id", "status"}:
                raise invalid("A succeeded result carries no other field.")
        elif not isinstance(code, str) or not RESULT_CODE.fullmatch(code):
            raise invalid("A result that did not succeed needs a code of lowercase letters, digits, _ or -.")
        results.append(CommandResult(command_id, status, code))
    return results
