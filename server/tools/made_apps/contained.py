"""Runs one of our programs in a container without a network, next to pages that a model wrote."""

import os
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).parent
IMAGE = "localhost/opendive-made-apps:1"
LIMITS = ("--network=none", "--cap-drop=all", "--security-opt=no-new-privileges", "--read-only", "--userns=keep-id", "--pids-limit=2048", "--memory=6g", "--shm-size=1g", "--log-driver=none")
TRIES, PAUSE = 30, 10


def contained(program: str, work: Path, out: Path, *args: str, seconds: int = 600, cpus: str = "") -> str:
    """`work` can only be read and `out` can be written. The answer is empty, or what went wrong."""
    command = ["podman", "run", "--rm", "--pull=never", *LIMITS, "--tmpfs=/tmp:rw,size=2g,mode=1777", "-v", f"{HERE}:/tools:ro", "-v", f"{work}:/work:ro", "-v", f"{out}:/out:rw", "-e", "PYTHONDONTWRITEBYTECODE=1",
               IMAGE, "timeout", str(seconds), "python3", "-I", f"/tools/{program}", "/work", "/out", *args]
    for left in reversed(range(TRIES)):
        done = subprocess.run((["taskset", "-c", cpus] if cpus else []) + command, env={"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", **os.environ}, capture_output=True, text=True, errors="replace")
        # A computer allows only so many containers at the same time, and says so when one more is to start.
        if done.returncode not in (125, 126) or not left:
            break
        time.sleep(PAUSE)
    return "" if done.returncode == 0 else f"{program} ended with {done.returncode}: {done.stderr[-1500:]}"
