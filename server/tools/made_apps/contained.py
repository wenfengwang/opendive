"""Runs one of our programs in a container without a network, next to pages that a model wrote."""

import fcntl
import os
import subprocess
import time
from pathlib import Path

from desktops.desktop import IMAGES, image

HERE = Path(__file__).parent
IMAGE = image(IMAGES / "made-apps")
LIMITS = ("--network=none", "--cap-drop=all", "--security-opt=no-new-privileges", "--read-only", "--userns=keep-id", "--pids-limit=2048", "--memory=6g", "--shm-size=1g", "--log-driver=none",
          "--tmpfs=/etc/chromium/policies/managed:ro,size=1m,notmpcopyup")  # the policy of the image is for exams: it forbids to drive the browser from outside
TRIES, PAUSE = 30, 10
APART = 2.0


def one_by_one() -> None:
    """Starting many containers at once makes the whole computer halt for seconds. So all programs of one user start them at least so far apart."""
    with open(Path(f"/run/user/{os.getuid()}") / "opendive-containers", "a+") as turn:
        fcntl.flock(turn, fcntl.LOCK_EX)
        turn.seek(0)
        wait = float(turn.read() or 0) + APART - time.time()
        if 0 < wait <= APART:
            time.sleep(wait)
        turn.truncate(0)
        turn.write(str(time.time()))


def contained(program: str, work: Path, out: Path, *args: str, seconds: int = 600, cpus: str = "") -> str:
    """`work` can only be read and `out` can be written. The answer is empty, or what went wrong."""
    command = ["podman", "run", "--rm", "--pull=never", *LIMITS, "--tmpfs=/tmp:rw,size=2g,mode=1777", "-v", f"{HERE}:/tools:ro", "-v", f"{work}:/work:ro", "-v", f"{out}:/out:rw", "-e", "PYTHONDONTWRITEBYTECODE=1",
               IMAGE, "timeout", str(seconds), "python3", "-I", f"/tools/{program}", "/work", "/out", *args]
    for left in reversed(range(TRIES)):
        one_by_one()
        done = subprocess.run((["taskset", "-c", cpus] if cpus else []) + command, env={"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", **os.environ}, capture_output=True, text=True, errors="replace")
        # A computer allows only so many containers at the same time, and says so when one more is to start.
        if done.returncode not in (125, 126) or not left:
            break
        time.sleep(PAUSE)
    return "" if done.returncode == 0 else f"{program} ended with {done.returncode}: {done.stderr[-1500:]}"
