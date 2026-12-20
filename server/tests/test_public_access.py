import asyncio
import errno
import socket
import subprocess
import sys
from pathlib import Path

import aiohttp
import pytest

from sd_server.app import DIAGNOSTICS_PATH
from sd_server.ice import announce, bind_udp_in, parse_ports

from conftest import TOKEN

ANSWER = "\r\n".join([
    "v=0",
    "o=- 1 1 IN IP4 0.0.0.0",
    "m=video 50001 UDP/TLS/RTP/SAVPF 102",
    "c=IN IP4 10.164.0.5",
    "a=candidate:a 1 udp 2130706431 10.164.0.5 50001 typ host",
    "a=candidate:b 1 udp 2130706431 172.17.0.1 50002 typ host",
    "a=candidate:c 1 udp 2130706431 127.0.0.1 50003 typ host",
    "a=candidate:d 1 udp 2130706431 2001:db8::1 50004 typ host",
    "a=candidate:e 1 udp 1694498815 198.51.100.9 50001 typ srflx raddr 10.164.0.5 rport 50001",
    "a=end-of-candidates",
]) + "\r\n"


def candidates(sdp: str) -> list[list[str]]:
    return [line.split(" ") for line in sdp.splitlines() if line.startswith("a=candidate:")]


def test_announce_replaces_private_ipv4_host_candidates_and_the_connection_line():
    out = announce(ANSWER, "203.0.113.7")
    assert [(c[4], c[5], c[7]) for c in candidates(out)] == [
        ("203.0.113.7", "50001", "host"),
        ("203.0.113.7", "50002", "host"),
        ("127.0.0.1", "50003", "host"),
        ("2001:db8::1", "50004", "host"),
        ("198.51.100.9", "50001", "srflx"),
    ]
    assert "c=IN IP4 203.0.113.7" in out.splitlines()
    assert out.endswith("a=end-of-candidates\r\n")


@pytest.mark.parametrize("text, ports", [("50000-50099", range(50000, 50100)), ("6000", range(6000, 6001))])
def test_parse_ports(text, ports):
    assert parse_ports(text) == ports


@pytest.mark.parametrize("text", ["5-3", "0-10", "65000-70000", "a-b"])
def test_parse_ports_rejects(text):
    with pytest.raises(ValueError):
        parse_ports(text)


def free_ports(count: int) -> range:
    for start in range(42000, 60000, 97):
        ports = range(start, start + count)
        sockets = []
        try:
            for port in ports:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sockets.append(s)
                s.bind(("127.0.0.1", port))
            return ports
        except OSError:
            continue
        finally:
            for s in sockets:
                s.close()
    raise RuntimeError("no free port block")


async def test_any_port_requests_get_a_port_from_the_range_and_skip_busy_ones():
    loop = asyncio.get_running_loop()
    ports = free_ports(2)
    busy = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    busy.bind(("127.0.0.1", ports[0]))
    undo = bind_udp_in(loop, ports)
    transports = []
    try:
        transport, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0))
        transports.append(transport)
        assert transport.get_extra_info("sockname")[1] == ports[1]
        with pytest.raises(OSError) as info:
            await loop.create_datagram_endpoint(asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0))
        assert info.value.errno == errno.EADDRINUSE
        transport, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, remote_addr=("127.0.0.1", ports[1]))
        transports.append(transport)
        assert transport.get_extra_info("sockname")[1] not in ports
    finally:
        undo()
        busy.close()
        for transport in transports:
            transport.close()
    transport, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0))
    assert transport.get_extra_info("sockname")[1] not in ports
    transport.close()


async def test_media_sockets_stay_in_the_port_range_end_to_end(serve, clients):
    ports = free_ports(16)
    running = await serve(token=TOKEN, script=lambda: [], udp_ports=ports)
    client = clients(running.url)
    session = running.sessions[await client.connect()]
    assert {int(c[5]) for c in candidates(client.answer_sdp)} <= set(ports)
    for _ in range(100):
        if session.log.media_frames["video"] and session.log.media_frames["audio"]:
            break
        await asyncio.sleep(0.1)
    assert session.log.media_frames["video"] > 0 and session.log.media_frames["audio"] > 0


async def test_the_answer_announces_the_public_address(serve, clients):
    running = await serve(token=TOKEN, script=lambda: [], public_address="203.0.113.7")
    client = clients(running.url)
    await client.connect()
    found = candidates(client.answer_sdp)
    assert found and all(c[4] == "203.0.113.7" for c in found if c[7] == "host" and ":" not in c[4])


async def test_diagnostics_need_the_configured_token(serve):
    running = await serve(token=TOKEN)
    url = str(running.server.make_url(DIAGNOSTICS_PATH))
    async with aiohttp.ClientSession() as http:
        for token, status in [("wrong", 401), (TOKEN, 200)]:
            async with http.get(url, headers={"Authorization": f"Bearer {token}"}) as response:
                assert response.status == status


async def test_closed_sessions_are_forgotten(serve, clients):
    running = await serve(token=TOKEN, script=lambda: [])
    client = clients(running.url)
    session = running.sessions[await client.connect()]
    await client.close()
    await asyncio.wait_for(session.closed.wait(), 10)
    assert running.sessions == {}


def test_a_public_host_without_a_token_is_refused():
    server = Path(__file__).parents[1]
    done = subprocess.run([sys.executable, "-m", "sd_server", "--host", "0.0.0.0"], cwd=server, env={"PYTHONPATH": str(server / "src")},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 2 and "needs --token" in done.stderr


@pytest.mark.parametrize("silent, admitted", [(10.0, True), (0.0, False)])
async def test_at_the_session_limit_a_session_without_audio_makes_room(serve, clients, silent, admitted):
    from sd_server.simclient import SignalingError

    running = await serve(token=TOKEN, script=lambda: [], max_sessions=1)
    first = running.sessions[await clients(running.url).connect()]
    first.media.audio_gap = lambda: silent
    second = clients(running.url)
    if admitted:
        await second.connect()
        assert first.closed.is_set() and list(running.sessions) == [second.session_id]
    else:
        with pytest.raises(SignalingError) as info:
            await second.connect()
        assert info.value.status == 503 and not first.closed.is_set()


async def test_a_session_whose_client_never_connects_is_closed(serve, clients, offer_sdp):
    from conftest import request_body

    running = await serve(token=TOKEN, script=lambda: [], connect_timeout=0.5)
    async with aiohttp.ClientSession() as http:
        async with http.post(running.url, data=request_body(offer_sdp), headers={"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"}) as response:
            assert response.status == 200
            session_id = (await response.json())["session"]["id"]
    session = running.sessions[session_id]
    await asyncio.wait_for(session.closed.wait(), 5)
    assert running.sessions == {}


async def test_a_connected_session_outlives_the_connect_deadline(serve, clients):
    running = await serve(token=TOKEN, script=lambda: [], connect_timeout=0.5)
    session = running.sessions[await clients(running.url).connect()]
    await asyncio.sleep(1.0)
    assert not session.closed.is_set()
