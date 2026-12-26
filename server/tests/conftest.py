import json
import time
from dataclasses import dataclass
from pathlib import Path

import pytest
import pytest_asyncio
from aiohttp.test_utils import TestServer

from sd_server.app import SIGNALING_PATH, SESSIONS, create_app
from sd_server.media import MediaConfig
from sd_server.script import default_script
from sd_server.simclient import SimClient

TOKEN = "tok_test"


@dataclass
class Running:
    server: TestServer

    @property
    def url(self) -> str:
        return str(self.server.make_url(SIGNALING_PATH))

    @property
    def sessions(self) -> dict:
        return self.server.app[SESSIONS]


@pytest_asyncio.fixture
async def serve():
    started: list[TestServer] = []

    async def start(**options) -> Running:
        options.setdefault("script", default_script)
        options.setdefault("media", MediaConfig(clock_sync_timeout=0))
        server = TestServer(create_app(**options))
        await server.start_server()
        started.append(server)
        return Running(server)

    yield start
    for server in started:
        await server.close()


@pytest_asyncio.fixture
async def clients():
    made: list[SimClient] = []

    def make(url: str, token: str | None = TOKEN, **options) -> SimClient:
        async def provider(refresh: bool) -> str:
            return token or ""

        client = SimClient(url, provider, **options)
        made.append(client)
        return client

    yield make
    for client in made:
        await client.close()


@pytest_asyncio.fixture
async def offer_sdp(clients):
    client = clients("http://unused/")
    return await client.create_offer()


def wait_for_listeners(*addresses: str) -> None:
    """A socket file is there a moment before anybody listens to it, and whoever connects in between is turned away."""
    while not {*addresses} <= {line.split()[-1] for line in Path("/proc/net/unix").read_text().splitlines() if " 00010000 " in line}:
        time.sleep(0.01)


def request_body(sdp: str, **overrides) -> bytes:
    body = {
        "transport": {"type": "webrtc", "sdp": sdp, "dcid": 0},
        "session": {"type": "skydive", "computer": {"platform": "macos", "timing": {"client_action_freshness": True}}},
    }
    for path, value in overrides.items():
        target = body
        *parents, leaf = path.split("__")
        for key in parents:
            target = target[key]
        if value is ...:
            del target[leaf]
        else:
            target[leaf] = value
    return json.dumps(body).encode()
