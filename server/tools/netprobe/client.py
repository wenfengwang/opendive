"""Probe client: connects like the macOS client, sends numbered video and a tone, answers every command at once, reconnects
like the client does (after 1, 2 and 4 s), then reads the server's report and writes raw data plus a summary as JSON.

Latencies across machines compare this host's wall clock with the server's; both must be NTP-synchronised.
"""

import argparse
import asyncio
import json
import time
import types
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
import av
from aiortc import RTCSessionDescription
from aiortc.codecs import h264

from sd_server.simclient import SimClient, ToneAudioTrack, encode_request

from .picture import ProbeVideoTrack
from .summary import summarize

RECONNECT_DELAYS = (1.0, 2.0, 4.0)


def ask_only_keyframes() -> None:
    """The Mac's encoder (libwebrtc with VideoToolbox) sends a keyframe only when asked (PLI) and changes its rate without
    restarting. aiortc's x264 puts one every 250 frames and restarts, with a keyframe, on every 10% rate change; make it
    behave like the Mac."""

    class Codecs:
        @staticmethod
        def create(name, mode=None):
            context = av.CodecContext.create(name, mode)
            if name == "libx264":
                context.gop_size = 100_000
            return context

    shim = types.SimpleNamespace(**{k: getattr(av, k) for k in dir(av) if not k.startswith("__")})
    shim.CodecContext = Codecs
    h264.av = shim
    h264.H264Encoder.target_bitrate = property(lambda self: self._H264Encoder__target_bitrate, lambda self, value: None)


class Run:
    def __init__(self, url: str, token: str, width: int, height: int, fps: int):
        self.url, self.token = url, token
        self.video = ProbeVideoTrack(width, height, fps)
        self.audio = ToneAudioTrack()
        self.marks: dict[str, float] = {}
        self.states: list[tuple[float, str, str]] = []
        self.received: list[tuple[float, str]] = []
        self.rtt: list[tuple[float, str, float]] = []
        self.status: int | None = None
        self.session_id: str | None = None
        self.error: str | None = None

        async def provider(_: bool) -> str:
            return token

        self.client = SimClient(url, provider, video=self.video, audio=self.audio)
        pc = self.client._pc
        pc.on("connectionstatechange", lambda: self.states.append((time.time(), "connection", pc.connectionState)))
        pc.on("iceconnectionstatechange", lambda: self.states.append((time.time(), "ice", pc.iceConnectionState)))
        self.client.channel.on("message", lambda raw: self.received.append((time.time(), raw)))
        self.client.channel.on("close", lambda: self.states.append((time.time(), "channel", "closed")))

    @property
    def broken(self) -> bool:
        return self.client._pc.connectionState in ("failed", "closed") or self.client.channel.readyState == "closed"

    async def connect(self) -> None:
        mark = lambda name: self.marks.__setitem__(name, time.time())
        mark("start")
        body = encode_request(await self.client.create_offer())
        mark("offer")
        trace = aiohttp.TraceConfig()
        trace.on_connection_create_end.append(lambda *_: _async(mark, "tls"))
        async with aiohttp.ClientSession(trace_configs=[trace]) as http:
            self.status, answer = await self.client.post(http, body, self.token)
        mark("answer")
        if self.status != 200:
            raise RuntimeError(f"signaling {self.status}: {answer}")
        self.session_id = answer["session"]["id"]
        self.client.answer_sdp = answer["transport"]["sdp"]
        await self.client._pc.setRemoteDescription(RTCSessionDescription(sdp=self.client.answer_sdp, type="answer"))
        await asyncio.wait_for(self.client._opened.wait(), 30)
        mark("open")
        await self.client.wait_for(lambda events: any(e["type"] == "session.created" for e in events), 30)
        mark("created")

    async def sample_stats(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            try:
                report = await self.client._pc.getStats()
            except Exception:
                continue
            for stats in report.values():
                if stats.type == "remote-inbound-rtp" and stats.roundTripTime is not None:
                    self.rtt.append((time.time(), stats.kind, stats.roundTripTime))

    async def server_report(self) -> dict | None:
        parts = urlsplit(self.url)
        async with aiohttp.ClientSession() as http:
            async with http.get(f"{parts.scheme}://{parts.netloc}/netprobe/report", params={"session": self.session_id or ""},
                                headers={"Authorization": f"Bearer {self.token}"}) as response:
                return await response.json() if response.status == 200 else None

    def raw(self, server: dict | None) -> dict:
        return {
            "session": self.session_id, "status": self.status, "error": self.error, "marks": self.marks, "states": self.states,
            "received": self.received, "rtt": self.rtt, "captured": self.video.captured, "frames_made": self.video.count,
            "audio_started": self.audio.started, "server": server,
        }


async def _async(function, *args):
    function(*args)


async def probe(url: str, token: str, seconds: float, width: int, height: int, fps: int, reconnect: bool) -> list[dict]:
    runs: list[Run] = []
    deadline = time.monotonic() + seconds
    attempt = 0
    while time.monotonic() < deadline:
        run = Run(url, token, width, height, fps)
        runs.append(run)
        sampler = None
        try:
            await run.connect()
            attempt = 0
            sampler = asyncio.ensure_future(run.sample_stats())
            while time.monotonic() < deadline and not run.broken:
                await asyncio.sleep(0.1)
        except Exception as error:
            run.error = f"{type(error).__name__}: {error}"
        finally:
            if sampler:
                sampler.cancel()
        run.marks["end"] = time.time()
        await run.client.close()
        if time.monotonic() >= deadline or not reconnect or attempt >= len(RECONNECT_DELAYS):
            break
        await asyncio.sleep(RECONNECT_DELAYS[attempt])
        attempt += 1
    results = []
    for run in runs:
        try:
            server = await run.server_report() if run.session_id else None
        except Exception as error:
            server, run.error = None, f"report: {type(error).__name__}: {error}"
        results.append(run.raw(server))
    return results


def main() -> None:
    parser = argparse.ArgumentParser(prog="netprobe.client")
    parser.add_argument("--url", required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--label", default="run")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--width", type=int, default=1200)
    parser.add_argument("--height", type=int, default=752)
    parser.add_argument("--fps", type=int, default=15)
    parser.add_argument("--reconnect", action="store_true")
    parser.add_argument("--aiortc-keyframes", action="store_true", help="keep aiortc's periodic keyframes and rate restarts")
    args = parser.parse_args()
    if not args.aiortc_keyframes:
        ask_only_keyframes()
    token = args.token_file.read_text().strip()
    started = time.time()
    sessions = asyncio.run(probe(args.url, token, args.seconds, args.width, args.height, args.fps, args.reconnect))
    out = {"label": args.label, "url": args.url, "started": started, "seconds": args.seconds, "fps": args.fps, "sessions": sessions}
    out["summary"] = summarize(out)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out))
    print(json.dumps({"label": args.label, **out["summary"]}, indent=1))


if __name__ == "__main__":
    main()
