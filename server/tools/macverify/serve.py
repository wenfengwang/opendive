import argparse
import json
import logging
import sys
import wave
from pathlib import Path

import numpy as np
from aiohttp import web

from sd_server.app import SESSIONS, SIGNALING_PATH, create_app
from sd_server.media import MediaConfig


def newest_session(app: web.Application):
    sessions = [s for s in app[SESSIONS].values() if not s.closed.is_set()]
    if not sessions:
        raise web.HTTPConflict(text="no open session")
    return sessions[-1]


async def send_commands(request: web.Request) -> web.Response:
    session = newest_session(request.app)
    body = await request.json()
    await session._emit({"type": "computer.commands", "updates": body["updates"]})
    return web.json_response({"session": session.id, "sent": [u["command_id"] for u in body["updates"]]})


async def send_event(request: web.Request) -> web.Response:
    session = newest_session(request.app)
    await session._emit(await request.json())
    return web.json_response({"session": session.id})


async def save_audio(request: web.Request) -> web.Response:
    session = newest_session(request.app)
    ring = session.media.audio
    seconds = float(request.query.get("seconds", "10"))
    chunk = ring.since(max(ring.start_index, ring.end_index - int(seconds * ring.sample_rate)))
    if chunk is None:
        raise web.HTTPConflict(text="no audio yet")
    path = Path(request.query["path"])
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(chunk.sample_rate)
        out.writeframes(chunk.samples.astype("<i2").tobytes())
    samples = chunk.samples.astype(np.float64)
    return web.json_response({
        "path": str(path), "seconds": round(len(samples) / chunk.sample_rate, 2),
        "rms": round(float(np.sqrt(np.mean(samples ** 2))), 1), "peak": int(np.abs(samples).max()),
        "source_format": ring.source_format, "gap_samples": ring.gap_samples,
    })


async def save_frame(request: web.Request) -> web.Response:
    session = newest_session(request.app)
    frame = session.media.video.latest()
    if frame is None:
        raise web.HTTPConflict(text="no frame yet")
    frame.image().save(request.query["path"])
    return web.json_response({"path": request.query["path"], "width": frame.width, "height": frame.height, "seq": frame.seq})


async def session_log(request: web.Request) -> web.Response:
    session = newest_session(request.app)
    log = session.log
    return web.json_response({
        "session": session.id,
        "results": [r.__dict__ if hasattr(r, "__dict__") else r for r in log.results],
        "received_types": [m.get("type") if isinstance(m, dict) else type(m).__name__ for m in log.received],
        "rejected": log.rejected, "audio_clears": log.audio_clears, "text_appends": log.text_appends,
        "media_frames": log.media_frames, "media": await session.media.stats(),
        "offer": sdp_summary(session._pc.remoteDescription), "answer": sdp_summary(session._pc.localDescription),
    }, dumps=lambda o: json.dumps(o, default=str))


def sdp_summary(description) -> list[str]:
    if description is None:
        return []
    keep = ("m=", "a=rtpmap", "a=fmtp", "a=sctp", "a=sendrecv", "a=sendonly", "a=recvonly", "a=mid")
    return [line for line in description.sdp.splitlines() if line.startswith(keep)]


def main() -> None:
    parser = argparse.ArgumentParser(prog="macverify.serve")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--token")
    parser.add_argument("--record")
    parser.add_argument("--media-log", type=float, default=5.0)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    sink = None
    if args.record:
        file = open(args.record, "a", buffering=1, encoding="utf-8")
        sink = lambda line: print(line, file=file)
    app = create_app(token=args.token, script=lambda: [], record=sink, media=MediaConfig(audio_ring_seconds=60.0), media_log_interval=args.media_log)
    app.router.add_post("/macverify/commands", send_commands)
    app.router.add_post("/macverify/event", send_event)
    app.router.add_get("/macverify/audio", save_audio)
    app.router.add_get("/macverify/frame", save_frame)
    app.router.add_get("/macverify/log", session_log)
    print(f"listening on http://{args.host}:{args.port}{SIGNALING_PATH}", file=sys.stderr)
    web.run_app(app, host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
