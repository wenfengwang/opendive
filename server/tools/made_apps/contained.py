"""Runs our programs in containers without a network, next to pages that a model wrote."""

import atexit
import contextlib
import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections import defaultdict
from pathlib import Path

from desktops.desktop import IMAGES, CutOff, image, in_time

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


class Closed(RuntimeError):
    """The container has ended. `code` is what podman says, which is 125 or 126 if there are too many containers."""

    def __init__(self, code: int):
        super().__init__(f"the container ended with {code}")
        self.code = code


def called(place: Path) -> str:
    return f"opendive{place.name}"


def command(place: Path) -> list[str]:
    return ["podman", "run", "--rm", "-i", "--name", called(place), "--pull=never", *LIMITS, "--tmpfs=/tmp:rw,size=2g,mode=1777", "-v", f"{HERE}:/tools:ro", "-v", f"{place / 'work'}:/work:ro", "-v", f"{place / 'out'}:/out:rw", "-e", "PYTHONDONTWRITEBYTECODE=1", IMAGE, "python3", "-I", "/tools/room.py"]


class Room:
    """A container that runs one program after the other. It sees nothing but our programs and the files of the application whose turn it is."""

    def __init__(self, beside: Path, cpus: str):
        self.place = Path(tempfile.mkdtemp(prefix=".room-", dir=beside))
        for name in ("work", "out"):
            (self.place / name).mkdir()
        one_by_one()
        self.process = subprocess.Popen((["taskset", "-c", cpus] if cpus else []) + command(self.place), env={"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", **os.environ}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self._answer()

    def _answer(self, seconds: float = 0) -> list:
        try:
            with in_time(self.process, called(self.place), seconds):
                line = self.process.stdout.readline()
        except CutOff:
            self.close()
            raise
        if not line:
            code = self.process.wait()
            self.close()
            raise Closed(code)
        return json.loads(line)

    def run(self, program: str, work: Path, out: Path, args: tuple[str, ...], seconds: int) -> tuple[int, str]:
        inside = self.place / "work"
        for path in work.iterdir():
            if path.is_file():
                shutil.copyfile(path, inside / path.name)
        with contextlib.suppress(OSError):  # the answer says what has happened
            self.process.stdin.write(json.dumps([program, seconds, args]) + "\n")
            self.process.stdin.flush()
        code, said = self._answer(seconds)
        for path in inside.iterdir():
            path.unlink()
        for path in sorted((self.place / "out").rglob("*")):
            there = out / path.relative_to(self.place / "out")
            if path.is_symlink():
                path.unlink()
            elif path.is_dir():
                there.mkdir(exist_ok=True)
            else:
                path.replace(there)
        for path in (self.place / "out").iterdir():
            shutil.rmtree(path)
        return code, said

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.process.stdin.close()
        try:
            with in_time(self.process, called(self.place)):
                self.process.wait()
        finally:
            shutil.rmtree(self.place, ignore_errors=True)


FREE: dict[tuple[Path, str], list[Room]] = defaultdict(list)
TURN = threading.Lock()


@atexit.register
def close_all() -> None:
    with TURN:
        rooms = [room for each in FREE.values() for room in each]
        FREE.clear()
    for room in rooms:
        room.close()


def contained(program: str, work: Path, out: Path, *args: str, seconds: int = 600, cpus: str = "") -> str:
    """The program sees the files in `work` and leaves its own in `out`. The answer is empty, or what went wrong. A container that is free is used again, so there are as many as programs at the same time."""
    for left in reversed(range(TRIES)):
        with TURN:
            free = FREE[work.parent, cpus]
            room = free.pop() if free else None
        try:
            room = room or Room(work.parent, cpus)
            code, said = room.run(program, work, out, args, seconds)
        except Closed as closed:
            # A computer allows only so many containers at the same time, and says so when one more is to start.
            if closed.code not in (125, 126) or not left:
                return f"{program}: {closed}"
            time.sleep(PAUSE)
            continue
        with TURN:
            free.append(room)
        return "" if code == 0 else f"{program} ended with {code}: {said}"
    raise AssertionError
