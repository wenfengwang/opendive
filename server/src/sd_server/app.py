import asyncio
import hmac
import json
import logging
import time
import uuid
from collections.abc import Callable
from typing import Any

from aiohttp import web

from . import protocol
from .ice import announce, bind_udp_in
from .media import MediaConfig
from .engine import EngineConfig
from .grounding.base import Grounder
from .model.backend import InterleavedBackend, StreamingBackend
from .protocol import ProtocolError
from .script import Step, default_script
from .session import Session, dumps_record

log = logging.getLogger("sd_server")

SIGNALING_PATH = "/realtime/sd"
DIAGNOSTICS_PATH = "/diagnostics/media"
STALE_SESSION_SECONDS = 5.0
SESSIONS = web.AppKey("sessions", dict)
CONFIG = web.AppKey("config", dict)


def _json_error(error: ProtocolError, headers: dict[str, str] | None = None) -> web.Response:
    return web.json_response(error.body(), status=error.status, headers=headers)


def _bearer(request: web.Request) -> str | None:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    token = token.strip()
    return token if scheme.lower() == "bearer" and token else None


def _unauthorized(request: web.Request) -> web.Response | None:
    expected = request.app[CONFIG]["token"]
    token = _bearer(request)
    if token is not None and (expected is None or hmac.compare_digest(token.encode(), expected.encode())):
        return None
    return _json_error(
        ProtocolError(401, "invalid_token", "A valid bearer token is required.", type="authentication_error"),
        {"WWW-Authenticate": "Bearer"},
    )


async def _signal(request: web.Request) -> web.Response:
    config = request.app[CONFIG]
    if (refused := _unauthorized(request)) is not None:
        return refused
    try:
        if request.content_type != "application/json":
            raise ProtocolError(415, "unsupported_media_type", "The request body must be application/json.")
        try:
            body = await request.read()
        except web.HTTPRequestEntityTooLarge:
            raise ProtocolError(413, "request_too_large", "The request body is too large.") from None
        parsed = protocol.parse_session_request(body)
    except ProtocolError as error:
        return _json_error(error)

    sessions = request.app[SESSIONS]
    limit = config["max_sessions"]
    if limit is not None and len(sessions) >= limit and not config["stopping"]:
        stale = next((s for s in sessions.values() if not s.closing and s.negotiated and s.silent_for() >= STALE_SESSION_SECONDS), None)
        if stale:
            log.warning("session %s: no audio for %.1f s, closed to make room", stale.id, stale.silent_for())
            await stale.close("stale")

    # No await between checking live capacity and registering its owner, including after eviction.
    if config["stopping"] or (limit is not None and len(sessions) >= limit):
        return _busy()
    backend = config["backend"]
    session = Session(
        "rtc_" + uuid.uuid4().hex[:24],
        None if backend else config["script"](),
        backend=backend() if backend else None,
        grounder=config["grounder"]() if config["grounder"] else None,
        system_prompt=config["system_prompt"],
        engine=config["engine"],
        clock=config["clock"],
        max_pending=config["max_pending"],
        media=config["media"],
        on_close=lambda: sessions.pop(session.id, None),
    )
    sessions[session.id] = session
    accepted = False
    try:
        session.log.context = parsed.context
        if config["record"]:
            session.log.sink = lambda kind, payload: config["record"](dumps_record(session.id, kind, payload, config["clock"]))
        try:
            answer = await session.accept(parsed.offer_sdp)
        except Exception:
            log.exception("rejected offer")
            return _json_error(ProtocolError(400, "invalid_offer", "The WebRTC offer could not be applied."))
        if answer is None or session.closing or config["stopping"]:
            return _busy()
        if config["public_address"]:
            answer = announce(answer, config["public_address"])
        response = web.json_response(protocol.session_response(session.id, answer))
        session.expect_open(config["connect_timeout"])
        accepted = True
        return response
    finally:
        if not accepted:
            await session.close()


def _busy() -> web.Response:
    return _json_error(ProtocolError(503, "server_busy", "The server is already running its maximum number of sessions.", type="server_error"))


async def _diagnostics(request: web.Request) -> web.Response:
    if (refused := _unauthorized(request)) is not None:
        return refused
    sessions = request.app[SESSIONS]
    return web.json_response({sid: await s.media.stats() for sid, s in list(sessions.items()) if not s.closed.is_set()})


async def _log_media(app: web.Application):
    interval = app[CONFIG]["media_log_interval"]

    async def loop() -> None:
        while True:
            await asyncio.sleep(interval)
            for sid, session in list(app[SESSIONS].items()):
                if not session.closed.is_set():
                    log.info("media %s %s", sid, json.dumps(await session.media.stats()))

    task = asyncio.ensure_future(loop()) if interval else None
    yield
    if task:
        task.cancel()


async def _close_sessions(app: web.Application) -> None:
    app[CONFIG]["stopping"] = True
    await asyncio.gather(*(s.close("server_shutdown") for s in list(app[SESSIONS].values())))


async def _udp_ports(app: web.Application):
    ports = app[CONFIG]["udp_ports"]
    undo = bind_udp_in(asyncio.get_running_loop(), ports) if ports else None
    yield
    if undo:
        undo()


def create_app(
    *,
    token: str | None = None,
    script: Callable[[], list[Step]] = default_script,
    clock: Callable[[], float] = time.time,
    max_pending: int = protocol.MAX_PENDING_RESULTS,
    record: Callable[[str], None] | None = None,
    media: MediaConfig = MediaConfig(),
    media_log_interval: float = 0.0,
    backend: Callable[[], StreamingBackend | InterleavedBackend] | None = None,
    grounder: Callable[[], Grounder] | None = None,
    system_prompt: str = "",
    engine: EngineConfig = EngineConfig(),
    max_sessions: int | None = None,
    public_address: str | None = None,
    udp_ports: range | None = None,
    connect_timeout: float = 30.0,
) -> web.Application:
    app = web.Application(client_max_size=protocol.MAX_BODY_BYTES)
    config: dict[str, Any] = {
        "token": token, "script": script, "clock": clock, "max_pending": max_pending, "record": record, "stopping": False,
        "media": media, "media_log_interval": media_log_interval,
        "backend": backend, "grounder": grounder, "max_sessions": max_sessions, "system_prompt": system_prompt, "engine": engine,
        "public_address": public_address, "udp_ports": udp_ports, "connect_timeout": connect_timeout,
    }
    app[CONFIG] = config
    app[SESSIONS] = {}
    app.router.add_post(SIGNALING_PATH, _signal)
    app.router.add_get(DIAGNOSTICS_PATH, _diagnostics)
    app.cleanup_ctx.append(_log_media)
    app.cleanup_ctx.append(_udp_ports)
    app.on_shutdown.append(_close_sessions)
    return app
