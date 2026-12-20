"""sd_server with a probe script and per-session measurements, read back with GET /netprobe/report?session=ID.

The script sends one `computer.sleep` command every --command-interval seconds once media is ready. For every
decoded video frame it records the frame number the probe client drew into it, the arrival time and how far the
picture is from what was drawn; for audio, holes and late packets; and the times of commands, results and
connection state changes.
"""

import argparse
import asyncio
import hmac
import json
import logging
import sys
import time
from collections import OrderedDict
from pathlib import Path

from aiohttp import web

from sd_server.app import CONFIG, SESSIONS, SIGNALING_PATH, create_app
from sd_server.ice import parse_ports
from sd_server.media import AUDIO_CLOCK_RATE, MediaConfig
from sd_server.script import commands, ready

from .picture import band_error, damage, read_number, texture

REPORTS = web.AppKey("reports", OrderedDict)
KEEP_REPORTS = 64


def probe_script(interval: float, count: int):
    return lambda: [commands(ready(f"p{i}", {"type": "computer.sleep", "ms": 0.0}), delay=interval) for i in range(count)]


class Probe:
    def __init__(self, session):
        self.session = session
        self.frames: list[tuple[int, float, float, float]] = []
        self._texture: dict[int, object] = {}
        self.audio_holes: list[tuple[float, float]] = []
        self.audio_late = 0
        self.audio_frames = 0
        self.audio_latency: list[float] = []
        self.states: list[tuple[float, str, str]] = []
        self.sent: list[tuple[float, list[str]]] = []
        self.results: list[tuple[float, list[str], list[str]]] = []
        self.rejected: list[tuple[float, str]] = []
        self.closed_at: float | None = None
        self.started = time.time()
        self._tap()

    def _tap(self) -> None:
        media = self.session.media
        push_frame, push_audio = media.video.push, media.audio.push

        def on_frame(frame) -> None:
            arrived = time.time()
            rgb = frame.ndarray()
            number = read_number(rgb)
            drawn = self._texture.setdefault(rgb.shape[1], texture(rgb.shape[1]))
            self.frames.append((number, arrived, damage(rgb), band_error(rgb, number, drawn)))
            push_frame(frame)

        def on_audio(frame, pts) -> None:
            ring = media.audio
            expected = ring._next_pts
            if expected is not None and pts > expected:
                self.audio_holes.append((time.time(), (pts - expected) / AUDIO_CLOCK_RATE))
            elif expected is not None and pts < expected:
                self.audio_late += 1
            self.audio_frames += 1
            if self.audio_frames % 50 == 0:
                captured = media.audio_clock.capture_unix(pts + frame.samples)
                if captured:
                    self.audio_latency.append(time.time() - captured[0])
            push_audio(frame, pts)

        media.video.push = on_frame
        media.audio.push = on_audio
        pc = self.session._pc
        pc.on("connectionstatechange", lambda: self.states.append((time.time(), "connection", pc.connectionState)))
        pc.on("iceconnectionstatechange", lambda: self.states.append((time.time(), "ice", pc.iceConnectionState)))

    def record(self, t: float, kind: str, payload: dict) -> None:
        if kind == "sent" and payload.get("type") == "computer.commands":
            self.sent.append((t, [u["command_id"] for u in payload["updates"] if u["op"] == "ready"]))
        elif kind == "received" and payload.get("type") == "computer.command.results":
            self.results.append((t, [r["command_id"] for r in payload["results"]], [r["status"] for r in payload["results"]]))
        elif kind == "rejected":
            self.rejected.append((t, payload.get("code")))

    def report(self) -> dict:
        return {
            "session": self.session.id, "started": self.started, "closed_at": self.closed_at,
            "frames": self.frames, "audio_holes": self.audio_holes, "audio_late": self.audio_late,
            "audio_frames": self.audio_frames, "audio_latency": self.audio_latency, "states": self.states,
            "sent": self.sent, "results": self.results, "rejected": self.rejected,
        }


def authorized(request: web.Request) -> bool:
    expected = request.app[CONFIG]["token"]
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    return scheme.lower() == "bearer" and bool(token) and (expected is None or hmac.compare_digest(token.strip().encode(), expected.encode()))


@web.middleware
async def attach(request: web.Request, handler):
    response = await handler(request)
    if request.path == SIGNALING_PATH and response.status == 200:
        session_id = json.loads(response.body)["session"]["id"]
        session = request.app[SESSIONS][session_id]
        probe = Probe(session)
        reports = request.app[REPORTS]
        reports[session_id] = probe
        while len(reports) > KEEP_REPORTS:
            reports.popitem(last=False)

        async def closed() -> None:
            await session.closed.wait()
            probe.closed_at = time.time()

        asyncio.ensure_future(closed())
    return response


async def report(request: web.Request) -> web.Response:
    if not authorized(request):
        raise web.HTTPUnauthorized()
    probe = request.app[REPORTS].get(request.query.get("session", ""))
    if probe is None:
        raise web.HTTPNotFound()
    return web.json_response(probe.report())


def main() -> None:
    parser = argparse.ArgumentParser(prog="netprobe.serve")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--token")
    parser.add_argument("--token-file", type=Path)
    parser.add_argument("--public-address")
    parser.add_argument("--udp-ports", type=parse_ports)
    parser.add_argument("--command-interval", type=float, default=0.2)
    parser.add_argument("--commands", type=int, default=20_000)
    args = parser.parse_args()
    token = args.token_file.read_text().strip() if args.token_file else args.token
    logging.basicConfig(level=logging.INFO)
    reports: OrderedDict = OrderedDict()

    def sink(line: str) -> None:
        entry = json.loads(line)
        probe = reports.get(entry["session"])
        if probe:
            probe.record(entry["t"], entry["kind"], entry["payload"])

    app = create_app(token=token, script=probe_script(args.command_interval, args.commands), record=sink,
                     media=MediaConfig(), public_address=args.public_address, udp_ports=args.udp_ports)
    app[REPORTS] = reports
    app.middlewares.append(attach)
    app.router.add_get("/netprobe/report", report)
    print(f"listening on http://{args.host}:{args.port}{SIGNALING_PATH}", file=sys.stderr)
    web.run_app(app, host=args.host, port=args.port, print=None, access_log=None)


if __name__ == "__main__":
    main()
