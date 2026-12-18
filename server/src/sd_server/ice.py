"""Reaching the server from the internet: the address it announces and the UDP ports its ICE sockets use."""

import asyncio
import errno
import ipaddress
import random
from collections.abc import Callable


def parse_ports(text: str) -> range:
    first, _, last = text.partition("-")
    ports = range(int(first), int(last or first) + 1)
    if not ports or ports.start < 1 or ports.stop > 65536:
        raise ValueError(f"invalid port range {text!r}")
    return ports


def announce(sdp: str, address: str) -> str:
    """Puts `address` in place of the IPv4 address of every host candidate and connection line.

    For a server behind one-to-one NAT, such as a cloud VM with an external IP: its sockets are bound to the private
    address, and the NAT forwards the public address and the same port to them. IPv6 and loopback are left alone.
    """
    out = []
    for line in sdp.splitlines():
        if line.startswith("a=candidate:"):
            fields = line.split(" ")
            if len(fields) > 7 and fields[6] == "typ" and fields[7] == "host" and _private_v4(fields[4]):
                fields[4] = address
                line = " ".join(fields)
        elif line.startswith("c=IN IP4 ") and _private_v4(line[len("c=IN IP4 "):]):
            line = "c=IN IP4 " + address
        out.append(line)
    return "\r\n".join(out) + "\r\n"


def _private_v4(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    return ip.version == 4 and not ip.is_loopback


def bind_udp_in(loop: asyncio.AbstractEventLoop, ports: range) -> Callable[[], None]:
    """Makes UDP endpoints that ask this loop for any port (port 0) bind a free port of `ports` instead; returns the undo.

    aioice binds every ICE host socket that way, so this confines the server's media to ports a firewall can open.
    """
    original = loop.create_datagram_endpoint

    async def create_datagram_endpoint(protocol_factory, local_addr=None, **kwargs):
        if local_addr is None or local_addr[1] != 0:
            return await original(protocol_factory, local_addr=local_addr, **kwargs)
        for port in random.sample(ports, len(ports)):
            try:
                return await original(protocol_factory, local_addr=(local_addr[0], port, *local_addr[2:]), **kwargs)
            except OSError as error:
                if error.errno != errno.EADDRINUSE:
                    raise
        raise OSError(errno.EADDRINUSE, f"no free UDP port in {ports.start}-{ports.stop - 1}")

    loop.create_datagram_endpoint = create_datagram_endpoint
    return lambda: vars(loop).pop("create_datagram_endpoint", None)
