"""A stand-in for the OpenDive macOS client's WebRTC session, for tests and for checking a running server."""

import argparse
import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp
from aiortc import (
    AudioStreamTrack,
    RTCConfiguration,
    RTCPeerConnection,
    RTCRtpSender,
    RTCSessionDescription,
    VideoStreamTrack,
)

from . import protocol

TokenProvider = Callable[[bool], Awaitable[str]]


class SignalingError(Exception):
    def __init__(self, status: int, message: str, body: Any = None):
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message
        self.body = body


def encode_request(offer_sdp: str, context: str | None = None) -> bytes:
    session: dict[str, Any] = {
        "type": "skydive",
        "computer": {"platform": "macos", "timing": {"client_action_freshness": True}},
    }
    if context:
        session["context"] = context
    body = {
        "transport": {"type": "webrtc", "sdp": offer_sdp, "dcid": protocol.DATA_CHANNEL_ID},
        "session": session,
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def encode_message(kind: str, **fields: Any) -> dict[str, Any]:
    return {"event_id": "evt_" + uuid.uuid4().hex, "type": kind, **fields}


class SimClient:
    def __init__(
        self,
        url: str,
        token_provider: TokenProvider,
        *,
        context: str | None = None,
        auto_results: bool = True,
        result_delay: float = 0.0,
    ):
        self.url = url
        self.context = context
        self.auto_results = auto_results
        self.result_delay = result_delay
        self._token_provider = token_provider
        self.session_id: str | None = None
        self.answer_sdp: str | None = None
        self.offer_sdp: str | None = None
        self.events: list[dict[str, Any]] = []
        self.sent: list[dict[str, Any]] = []
        self.signaling_statuses: list[int] = []
        self._changed = asyncio.Event()
        self._pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.channel = self._pc.createDataChannel("", ordered=True, negotiated=True, id=protocol.DATA_CHANNEL_ID)
        self._opened = asyncio.Event()
        self._tasks: set[asyncio.Task] = set()
        self.channel.on("open", self._opened.set)
        self.channel.on("message", self._on_message)

        video = self._pc.addTransceiver(VideoStreamTrack(), direction="sendrecv")
        video.setCodecPreferences([c for c in RTCRtpSender.getCapabilities("video").codecs if c.mimeType == "video/H264"])
        audio = self._pc.addTransceiver(AudioStreamTrack(), direction="sendrecv")
        audio.setCodecPreferences([c for c in RTCRtpSender.getCapabilities("audio").codecs if c.mimeType == "audio/opus"])

    async def create_offer(self) -> str:
        await self._pc.setLocalDescription(await self._pc.createOffer())
        self.offer_sdp = self._pc.localDescription.sdp
        return self.offer_sdp

    async def post(self, session: aiohttp.ClientSession, body: bytes, token: str) -> tuple[int, dict[str, Any]]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "OpenDive/0.1.1 (macOS)",
        }
        async with session.post(self.url, data=body, headers=headers) as response:
            self.signaling_statuses.append(response.status)
            try:
                return response.status, await response.json(content_type=None)
            except ValueError:
                return response.status, {}

    async def connect(self, *, open_timeout: float = 12.0) -> str:
        token = await self._token_provider(False)
        body = encode_request(await self.create_offer(), self.context)
        async with aiohttp.ClientSession() as http:
            status, answer = await self.post(http, body, token)
            if status in (401, 403):
                status, answer = await self.post(http, body, await self._token_provider(True))
        if not 200 <= status < 300:
            message = (answer.get("error") or {}).get("message") or "The session request was rejected."
            raise SignalingError(status, message, answer)
        sdp = (answer.get("transport") or {}).get("sdp")
        if not sdp:
            raise SignalingError(status, "The session service returned an invalid WebRTC answer.", answer)
        self.session_id = (answer.get("session") or {}).get("id")
        self.answer_sdp = sdp
        await self._pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="answer"))
        await asyncio.wait_for(self._opened.wait(), open_timeout)
        return self.session_id or ""

    def send(self, kind: str, **fields: Any) -> dict[str, Any]:
        message = encode_message(kind, **fields)
        self.send_raw(json.dumps(message, sort_keys=True, separators=(",", ":")))
        self.sent.append(message)
        return message

    def send_raw(self, text: str) -> None:
        self.channel.send(text)

    def send_results(self, *results: dict[str, Any]) -> dict[str, Any]:
        return self.send("computer.command.results", results=list(results))

    def _on_message(self, raw: str | bytes) -> None:
        event = json.loads(raw)
        self.events.append(event)
        self._changed.set()
        if self.auto_results and event.get("type") == "computer.commands":
            ids = [u["command_id"] for u in event["updates"] if u["op"] == "ready"]
            if ids:
                task = asyncio.ensure_future(self._answer(ids))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)

    async def _answer(self, ids: list[str]) -> None:
        for command_id in ids:
            if self.result_delay:
                await asyncio.sleep(self.result_delay)
            self.send_results({"command_id": command_id, "status": "succeeded"})

    async def wait_for(self, predicate: Callable[[list[dict[str, Any]]], bool], timeout: float = 10.0) -> None:
        async def loop() -> None:
            while not predicate(self.events):
                self._changed.clear()
                if predicate(self.events):
                    return
                await self._changed.wait()

        await asyncio.wait_for(loop(), timeout)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await self._pc.close()


async def _run(url: str, token: str, until_idle: float) -> None:
    async def provider(_: bool) -> str:
        return token

    client = SimClient(url, provider)
    session_id = await client.connect()
    print(f"session {session_id}")
    seen = 0
    idle = 0.0
    while idle < until_idle:
        await asyncio.sleep(0.1)
        if len(client.events) > seen:
            for event in client.events[seen:]:
                print(json.dumps(event, ensure_ascii=False))
            seen, idle = len(client.events), 0.0
        else:
            idle += 0.1
    print(f"{len(client.events)} events received, {len(client.sent)} results/messages sent")
    await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="sd_server.simclient")
    parser.add_argument("--url", default="http://127.0.0.1:8080/realtime/sd")
    parser.add_argument("--token", default="local")
    parser.add_argument("--idle", type=float, default=3.0, help="stop after this many seconds without events")
    args = parser.parse_args()
    asyncio.run(_run(args.url, args.token, args.idle))


if __name__ == "__main__":
    main()
