"""What keeps a desktop away from the machine it runs on, checked from inside its container before anything is opened."""

import os
import socket
from collections.abc import Iterable
from pathlib import Path

CAPABILITIES = ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")


def gaps(status: str, interfaces: Iterable[str], read_only: bool) -> list[str]:
    """What a process has that no desktop may have. `status` is its /proc/self/status."""
    fields = dict(line.split(":", 1) for line in status.splitlines())
    found = {
        "a network": set(interfaces) != {"lo"},
        "capabilities": any(int(fields[name], 16) for name in CAPABILITIES),
        "a way to gain privileges": int(fields["NoNewPrivs"]) != 1,
        "unfiltered system calls": int(fields["Seccomp"]) != 2,
        "a writable root": not read_only,
    }
    return [name for name, there in found.items() if there]


def check() -> None:
    found = gaps(Path("/proc/self/status").read_text(), [name for _, name in socket.if_nameindex()], bool(os.statvfs("/").f_flag & os.ST_RDONLY))
    if found:
        raise SystemExit(f"a desktop does not start with {', '.join(found)}")
