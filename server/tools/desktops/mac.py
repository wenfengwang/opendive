"""A Mac as a desktop. The program in `mac_program` shows its screen and moves its mouse, and one connection to it carries everything."""

import json
import secrets
import subprocess
import time
import zlib
from concurrent.futures import Future
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from closed_loop.apps import App, Mac
from sd_server.eventlog import clock_offset

from .desktop import ANSWER_SECONDS, ERR_SECONDS, LOOK_SECONDS, PODMAN_SECONDS, CutOff, Desktop

LIBREOFFICE = "/Applications/LibreOffice.app"
FRESH = (Path(__file__).parent / "mac_program" / "fresh.sh").read_text(encoding="utf-8")
KEPT_SCREEN = "Library/MacDesktop/screen"
PINGS = 8
RESTORE_SECONDS = 900.0
SAME_SECONDS = 60.0
# The clock is above this row.
BELOW_THE_CLOCK = 40
FEW_PIXELS = 200
# What LibreOffice has on a Mac for keys that don't only have command in the place of control.
SHORTCUTS = {("ctrl", "h"): ["cmd", "alt", "f"]}


def described(path: Path) -> Mac:
    """The Mac in this file, which has the fields of `closed_loop.apps.Mac` as JSON. It says where a computer is and how to get in, so it isn't for the repository."""
    return Mac(**{name: tuple(value) if isinstance(value, list) else value for name, value in json.loads(path.read_text(encoding="utf-8")).items()})


def open_desktop(app: App, **options: Any) -> Desktop:
    """The desktop for this application, wherever that is."""
    return (MacDesktop if isinstance(app, Mac) else Desktop)(app, **options)


@dataclass(frozen=True)
class Window:
    """`program` is what the program is called in Applications, and `shown` whether the window is on the screen."""

    id: int
    process: int
    shown: bool
    program: str
    title: str


class MacDesktop(Desktop):
    """The same for a Mac. It is always the same one, so when it opens, everything on it is put back as it was when `Keeping` kept it.

    All times are converted into those of this machine. If the connection breaks, the run is cut off.
    """

    python = (f"{LIBREOFFICE}/Contents/Resources/python",)
    folder_opener = ("open",)
    office_opener = ("open", "-a", LIBREOFFICE)

    def __init__(self, app: Mac, *args: Any, pointer: bool = False, **options: Any):
        if pointer:
            raise ValueError("the pictures of a Mac never show the pointer")
        super().__init__(app, *args, **options)

    def _start(self) -> None:
        self._ahead, self._pong = 0.0, Future()
        self._runs: dict[int, Future[tuple[int, bytes, bytes]]] = {}
        self._picture = np.empty((0, 0, 3), np.uint8)
        self.Stopped = CutOff
        if self.app.restore and subprocess.run(self.app.restore, timeout=RESTORE_SECONDS).returncode:
            raise CutOff("the Mac could not be restored")
        super()._start()
        try:
            self._begin()
        except BaseException:
            self.close()
            raise

    def _begin(self) -> None:
        if not self.app.restore:
            self._fresh("put")
        kept = np.frombuffer(zlib.decompress(self.run("cat", KEPT_SCREEN)), np.uint8).reshape(self.screen().pixels.shape)
        end = time.monotonic() + SAME_SECONDS
        while np.count_nonzero((self.screen().pixels != kept)[BELOW_THE_CLOCK:].any(2)) > FEW_PIXELS:
            if time.monotonic() > end:
                raise CutOff("the screen of the Mac doesn't look as it did when its state was kept")
            time.sleep(LOOK_SECONDS)

    def _fresh(self, what: str) -> None:
        try:
            self.run("sh", "-c", FRESH, "fresh.sh", what)
        except RuntimeError as problem:
            raise CutOff(f"the state of the Mac could not be {what}: {problem}") from None

    def _open(self, connection: Any) -> subprocess.Popen:
        self.name = f"mac-{secrets.token_hex(4)}"
        return subprocess.Popen(self.app.to(self.app.port), stdin=connection, stdout=connection, stderr=self._stderr)

    def _greet(self) -> None:
        exchanges = []
        for number in range(PINGS):
            self._pong, asked = Future(), time.monotonic()
            with self._lock:
                self._tell({"ping": number})
            exchanges.append((asked, *self._pong.result(ANSWER_SECONDS)))
        self._ahead, unsure = clock_offset(exchanges)
        self.err = ERR_SECONDS + unsure
        with self._lock:
            self._tell({"app": "Mac", "fields": {"command_for_control": self.app.command_for_control}})

    def kill(self) -> subprocess.Popen:
        # Whoever ends it has a reason, such as a program that hangs. Then the run counts.
        self.Stopped = RuntimeError
        self._process.kill()
        return self._process

    def run(self, *command: str, data: bytes = b"") -> bytes:
        status, out, err = self.ended(*command, data=data)
        if status:
            raise RuntimeError(f"{command[0]} failed: {err.decode(errors='replace')[-800:]}")
        return out

    def ended(self, *command: str, data: bytes = b"") -> tuple[int, bytes, bytes]:
        """As `run`, but for a command that may fail: its status, what it prints and what it complains about."""
        with self._lock:
            number = next(self._numbers)
            done = self._runs[number] = Future()
            self._tell({"run": number, "command": command, "bytes": len(data)}, data)
        try:
            return done.result(PODMAN_SECONDS)
        except TimeoutError:
            raise CutOff(f"{command[0]} has not ended after {PODMAN_SECONDS:.0f} s") from None

    def ask(self, *words: str) -> str:
        """What the program on the Mac answers when it is started with these words."""
        return self.run("sh", "-c", 'exec "$MAC_DESKTOP" "$@"', "sh", *words).decode()

    def windows(self) -> list[Window]:
        """The windows of all programs, the front one first."""
        lines = [line.split("\t", 4) for line in self.ask("windows").splitlines()]
        return [Window(int(number), int(process), shown == "shown", program, title) for number, process, shown, program, title in lines]

    def shortcut(self, *keys: str) -> list[str]:
        return SHORTCUTS.get(keys) or ["cmd" if key == "ctrl" else key for key in keys]

    def _awaited(self) -> list[Future]:
        return [*super()._awaited(), self._pong, *self._runs.values()]

    @staticmethod
    def _follows(message: dict[str, Any]) -> int:
        return sum(message["bytes"]) if isinstance(message.get("bytes"), list) else message.get("bytes", 0)

    def _handle(self, message: dict[str, Any], data: bytes) -> None:
        if "ping" in message:
            return self._pong.set_result((message["t"], time.monotonic()))
        if "run" in message:
            out = message["bytes"][0]
            return self._runs.pop(message["run"]).set_result((message["status"], data[:out], data[out:]))
        if "ready" in message:
            self.app, self.home = replace(self.app, size=tuple(message["size"])), message["home"]
        here = {key: message[key] - self._ahead for key in ("t", "ready") if key in message}
        if message.get("event") == "screen":
            data = self._whole(message["size"], message.pop("rows"), data)
            del message["bytes"]
            here["behind"] = round(time.monotonic() - here["t"], 3)
        super()._handle(message | here, data)

    def _whole(self, size: list[int], rows: list[int], packed: bytes) -> bytes:
        """The picture from the rows in which it is different from the one before."""
        width, height = size
        if self._picture.shape[:2] != (height, width):
            self._picture = np.zeros((height, width, 3), np.uint8)
        if packed:
            self._picture[slice(*rows)] = np.frombuffer(zlib.decompress(packed), np.uint8).reshape(-1, width, 3)
        return self._picture.tobytes()


class Keeping(MacDesktop):
    """Keeps how the files, the settings and the screen are now, as what comes back before every task. The programs should be closed."""

    def _begin(self) -> None:
        self._fresh("keep")
        self._fresh("put")
        self.settle()
        self.run("tee", KEPT_SCREEN, data=zlib.compress(self.screen().pixels.tobytes()))
