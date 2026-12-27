"""Runs inside the container as its first process: one program after the other, and nothing of one is left for the next."""

import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path


def clear() -> None:
    try:
        os.kill(-1, signal.SIGKILL)  # everybody but the first process of the container
    except ProcessLookupError:
        pass
    try:
        while True:
            os.waitpid(-1, 0)
    except ChildProcessError:
        pass
    for place in (Path("/tmp"), Path("/dev/shm")):
        for each in place.iterdir():
            shutil.rmtree(each, ignore_errors=True) if each.is_dir() and not each.is_symlink() else each.unlink(missing_ok=True)


def run(program: str, seconds: float, args: list[str]) -> list:
    try:
        done = subprocess.run([sys.executable, "-I", f"/tools/{program}", "/work", "/out", *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace", timeout=seconds)
        return [done.returncode, done.stderr[-1500:]]
    except subprocess.TimeoutExpired:
        return [124, "it takes too long"]


if __name__ == "__main__":
    if os.getpid() != 1:
        sys.exit("only as the first process of a container")
    print(json.dumps("ready"), flush=True)
    for line in sys.stdin:
        answer = run(*json.loads(line))
        clear()
        print(json.dumps(answer), flush=True)
