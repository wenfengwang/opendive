"""An isolated desktop to send actions to, look at and check. README.md shows how to use it."""

import hashlib
import json
import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass
from itertools import count
from math import prod
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import numpy as np
from closed_loop import world
from closed_loop.apps import App, MadeApp, SmallPage, Ubuntu, WebApp
from closed_loop.tasks import Obs, to_obs
from sd_server.eventlog import Recorder

TOOLS = Path(__file__).parents[1]
IMAGES = Path(__file__).parent / "images"
VISIBLE = ("desktops/__init__.py", "desktops/hands.py", "desktops/inside.py", "desktops/isolation.py", "desktops/ubuntu.py", "closed_loop/__init__.py",
           "closed_loop/apps.py", "closed_loop/desktop.py", "closed_loop/executor.py", "closed_loop/world.py", "closed_loop/static")
ISOLATION = ("--network=none", "--cap-drop=all", "--security-opt=no-new-privileges", "--read-only", "--user=1000:1000")
LIMITS = ("--pids-limit", "1024", "--memory", "4g", "--cpus", "4", "--shm-size", "1g")
START_SECONDS = 60.0
ANSWER_SECONDS = 60.0
STOP_SECONDS = 10.0
# Longer than an exam waits for LibreOffice (240 s) and for OSWorld's checks (300 s). A run that ends there counts, and one that is cut off here doesn't.
PODMAN_SECONDS = 600.0
SETTLE_SECONDS = 15.0
STILL_SECONDS = 1.0
LOOK_SECONDS = 0.2
ERR_SECONDS = 0.02


def image(folder: Path, stage: str = "") -> str:
    """The name changes with every file the image is made from, so nothing starts from an outdated one. `stage` is one that the recipe names, or its last."""
    files = sorted(file for file in folder.rglob("*") if file.is_file())
    return f"localhost/opendive-{folder.name}{stage and f'-{stage}'}:{hashlib.sha256(b''.join(file.read_bytes() for file in files)).hexdigest()[:12]}"


def podman(*args: str, connection: int | None = None, **options: Any) -> subprocess.Popen:
    command = ["podman", *args]
    if connection is not None:
        # Podman passes on only the descriptors right after the standard ones, so the connection has to be number 3.
        command = ["bash", "-c", f'exec "$@" 3<&{connection}', "bash", *command]
        options["pass_fds"] = [connection]
    return subprocess.Popen(command, env={"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", **os.environ}, **options)


class CutOff(RuntimeError):
    """The machine has ended a run. Nobody knows how it would have gone on, so it doesn't count and has to start again."""


@contextmanager
def in_time(run: subprocess.Popen, container: str = "", seconds: float = 0) -> Iterator[None]:
    """Whoever waits here for a command of podman waits for PODMAN_SECONDS at most, on top of the `seconds` that what it does may take.

    Then the command is killed, with the `container` that it runs if that would outlive it, and the run is cut off.
    """

    over = threading.Event()

    def end() -> None:
        over.set()
        if container:
            with suppress(OSError, subprocess.TimeoutExpired):
                podman("kill", container, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).wait(STOP_SECONDS)
        run.kill()

    late = threading.Timer(PODMAN_SECONDS + seconds, end)
    late.start()
    try:
        yield
    finally:
        late.cancel()
        late.join()
        if over.is_set():
            run.wait()
            raise CutOff(f"a command of podman has not ended after {late.interval:.0f} s") from None


def build(folder: Path, stage: str = "") -> None:
    if podman("build", *(("--target", stage) if stage else ()), "-t", image(folder, stage), str(folder)).wait():
        raise SystemExit("the image could not be built")


@dataclass(frozen=True)
class Screen:
    """`pixels` is height x width x RGB. The picture was taken between `t` and `t + err`, in monotonic seconds."""

    id: int
    t: float
    err: float
    pixels: np.ndarray


@dataclass(frozen=True)
class Result:
    """`started` and `finished` are monotonic seconds. No input from the action comes after `finished`."""

    status: str
    code: str | None
    started: float | None
    finished: float


class Action:
    def __init__(self, name: str, command: dict[str, Any]):
        self.id, self.command = name, command
        self.started: float | None = None
        self.cancelled = False
        self.result: Future[Result] = Future()

    @property
    def open(self) -> bool:
        return not self.result.done()

    def wait(self, timeout: float = ANSWER_SECONDS) -> Result:
        return self.result.result(timeout)


class Desktop:
    """One application on its own screen, in a container without a network. Any thread may call any method.

    `facts` turns the state of the application into what the log keeps of it. `pointer` is whether the screenshots show the mouse pointer.
    """

    home = "/home/user"
    python: tuple[str, ...] = ("python3", "-I")
    folder_opener: tuple[str, ...] = ("nautilus",)
    office_opener: tuple[str, ...] = ("soffice",)
    err = ERR_SECONDS
    Stopped: type[Exception] = RuntimeError

    def __init__(self, app: App, facts: Callable[[dict[str, Any]], dict[str, Any]] = dict, *, pointer: bool = False):
        self.app, self.facts, self.pointer = app, facts, pointer
        self._lock = threading.Lock()
        self._start()

    def __enter__(self) -> "Desktop":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _start(self) -> None:
        self._log: Recorder | None = None
        self._logged: dict[str, Any] | None = None
        self._notes: dict[str, Any] = {}
        self._snap: world.Snapshot | None = None
        self._unseen = 0.0
        self._numbers = count(1)
        self._actions: dict[str, Action] = {}
        self._screens: dict[int, Future[Screen]] = {}
        self._ready: Future[float] = Future()
        self._broken: Exception | None = None

        self._stderr = tempfile.TemporaryFile()
        self._socket, theirs = socket.socketpair()
        self._process = self._open(theirs)
        theirs.close()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()
        try:
            self._greet()
            self._ready.result(START_SECONDS)
        except BaseException:
            self.close()
            raise

    def _open(self, connection: socket.socket) -> subprocess.Popen:
        """Starts the desktop with this connection to its program. What the process says goes into `_stderr`."""
        self.name = f"opendive-desktop-{secrets.token_hex(4)}"
        folders = [(TOOLS / name, f"/tools/{name}") for name in VISIBLE]
        if isinstance(self.app, WebApp) and self.app.data:
            folders += [(self.app.data, "/tools/closed_loop/static/world/data")]
        if isinstance(self.app, SmallPage):
            folders += [(self.app.pages, "/tools/closed_loop/static/miniwob")]
        kind, stage, writable = "desktop", "", ("/tmp", "/user")
        if isinstance(self.app, Ubuntu):
            kind, stage, writable = self.app.image, "training" if self.app.for_training else "", ("/tmp", "/home", "/run/user")
            folders += self.app.folders
        if isinstance(self.app, MadeApp):
            kind, writable = "made-apps", ("/tmp",)
            folders += [(self.app.page, "/tools/closed_loop/static/made.html")]
        mounts = [arg for here, there in folders for arg in ("-v", f"{here}:{there}:ro")]
        mounts += [arg for place in writable for arg in ("--tmpfs", f"{place}:rw,size=1g,mode=1777")]
        run = ["run", "--rm", "--pull", "never", "--name", self.name, "--hostname", "desktop", *ISOLATION, *LIMITS,
               "--log-driver", "none", "--preserve-fds=1", *mounts, image(IMAGES / kind, stage), "python3", "-I", "-c", "import sys; sys.path.insert(0, '/tools'); from desktops.inside import main; main()"]
        return podman(*run, connection=connection.fileno(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=self._stderr)

    def _greet(self) -> None:
        specs = {}
        if isinstance(self.app, WebApp):
            specs = {key: world.SPECS[key] for key in parse_qs(self.app.query).get("s", []) if key in world.SPECS}
        with self._lock:
            self._tell({"app": type(self.app).__name__, "fields": asdict(self.app), "specs": specs, "pointer": self.pointer})

    def kill(self) -> subprocess.Popen:
        """Ends the desktop at once. Whoever waits for something from it gets an error."""
        return podman("kill", self.name, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def run(self, *command: str, data: bytes = b"") -> bytes:
        """What a command prints that gets `data` as its input and is run by the user in the home folder. For setting a task up and checking it, never for a model."""
        run = podman("exec", "-i", "--workdir", self.home, self.name, *command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        with in_time(run):
            out, err = run.communicate(data)
        if run.returncode:
            raise RuntimeError(f"{command[0]} failed: {err.decode(errors='replace')[-800:]}")
        return out

    def shortcut(self, *keys: str) -> list[str]:
        """The keys that do here what these do on Ubuntu."""
        return [*keys]

    def reset(self) -> None:
        """Throws the desktop away and starts a new one, so nothing of what was done stays."""
        self.close()
        self._start()

    def close(self) -> None:
        try:
            if self._log:
                self.end("error")
        finally:
            self._stop()

    def _stop(self) -> None:
        with suppress(OSError):
            self._socket.shutdown(socket.SHUT_WR)
        try:
            self._process.wait(STOP_SECONDS)
        except subprocess.TimeoutExpired:
            killing = self.kill()
            with in_time(self._process), in_time(killing):
                killing.wait()
                self._process.wait()
        finally:
            self._process.kill()
            with suppress(OSError):
                self._socket.shutdown(socket.SHUT_RDWR)
            self._reader.join()
            self._socket.close()
            self._stderr.close()

    def screen(self) -> Screen:
        """The screen as it is now."""
        with self._lock:
            number = next(self._numbers)
            wanted = self._screens[number] = Future()
            self._tell({"screen": number})
        return wanted.result(ANSWER_SECONDS)

    def settle(self) -> None:
        """Returns once the screen has stayed the same for a second, or after 15 seconds if something on it always moves."""
        end = time.monotonic() + SETTLE_SECONDS
        last, since = self.screen().pixels, time.monotonic()
        while time.monotonic() < min(end, since + STILL_SECONDS):
            time.sleep(LOOK_SECONDS)
            now = self.screen().pixels
            if not (now == last).all():
                last, since = now, time.monotonic()

    def send(self, command: dict[str, Any], *, requested: float | None = None, step: int | None = None) -> Action:
        """Sends a command and returns at once. `requested` is when the agent had written it, and `step` in which of its steps."""
        with self._lock:
            action = Action(f"cmd_{next(self._numbers)}", command)
            line = {"action": action.id, "command": command}
            json.dumps(line)
            self._actions[action.id] = action
            self._note("action.requested", requested or time.monotonic(), action=action.id, command=command, **({} if step is None else {"step": step}))
            self._note("action.sent", time.monotonic(), action=action.id)
            self._tell(line)
        return action

    def act(self, command: dict[str, Any], **options: Any) -> Result:
        return self.send(command, **options).wait()

    def cancel(self, *, requested: float | None = None, step: int | None = None) -> list[Action]:
        """Stops every open action. Each of them still gets a result, and no input arrives after it. The rest is as for `send`."""
        with self._lock:
            stopping = [a for a in self._actions.values() if a.open and not a.cancelled]
            for action in stopping:
                action.cancelled = True
                self._note("cancel.requested", requested or time.monotonic(), action=action.id, **({} if step is None else {"step": step}))
            now = time.monotonic()
            for action in stopping:
                self._note("cancel.sent", now, action=action.id)
            if stopping:
                self._tell({"cancel": [a.id for a in stopping]})
        return stopping

    def observe(self) -> Obs:
        """The application's state and where its elements are. For checkers and reference solutions, never for a model."""
        with self._lock:
            if self._broken:
                raise self._broken
            return self._observe()

    def annotate(self, **notes: Any) -> None:
        """Adds to what `observe` returns something the application cannot know, such as how many lines the user has said. The log leaves it out."""
        with self._lock:
            self._notes.update(notes)

    def start_clock(self, zero: float) -> None:
        """Pages that change with time count from `zero`. Until then nothing in them is due."""
        with self._lock:
            self._tell({"clock": zero})

    def record(self, path: str | Path, *, episode: str, task: str, agent: str, **extra: Any) -> Recorder:
        """Logs everything that happens from now on, until `end`. The caller adds what the desktop cannot know."""
        with self._lock:
            if any(a.open for a in self._actions.values()):
                raise RuntimeError("an action is still running")
            self._actions.clear()
            self._logged = None
            self._log = Recorder(path, episode=episode, task=task, agent=agent, err=self.err, pointer=self.pointer, **extra)
            self._log_state(time.monotonic(), self._unseen)
            return self._log

    def end(self, reason: str) -> Obs:
        """Stops what still runs, closes the log and returns the state it ends with."""
        self.cancel()
        for action in list(self._actions.values()):
            action.result.exception(ANSWER_SECONDS)
        with self._lock:
            if self._broken and reason != "error":
                raise self._broken
            self._note("end", time.monotonic(), reason=reason)
            self._log.close()
            self._log = None
            return self._observe()

    def _observe(self) -> Obs:
        snap = self._snap
        return to_obs(world.Snapshot(snap.t, snap.vt, snap.state | self._notes, snap.rects, snap.geom), self.app)

    def _log_state(self, t: float, err: float) -> None:
        value = self.facts(self._snap.state)
        if value != self._logged:
            self._note("state", t, value=value, err=err)
            self._logged = value

    def _note(self, event: str, t: float, err: float | None = None, **fields: Any) -> None:
        if self._log:
            self._log.write(event, self._log.at(t), **fields, **({} if err is None else {"err": round(err, 6)}))

    def _tell(self, message: dict[str, Any], data: bytes = b"") -> None:
        if self._broken:
            raise self._broken
        # When the container has just died, the reader finds out why and tells everyone who waits.
        with suppress(OSError):
            self._socket.sendall(json.dumps(message, ensure_ascii=False).encode() + b"\n" + data)

    def _read(self) -> None:
        error = None
        with self._socket.makefile("rb") as lines:
            try:
                while line := lines.readline():
                    message = json.loads(line)
                    data = lines.read(self._follows(message))
                    with self._lock:
                        self._handle(message, data)
            except ConnectionError:
                pass
            except Exception as problem:
                error = problem
        self._process.wait()
        self._stderr.seek(0)
        with self._lock:
            self._broken = error or self.Stopped(f"the desktop has stopped\n{self._stderr.read()[-2000:].decode(errors='replace')}")
            for waiting in self._awaited():
                if not waiting.done():
                    waiting.set_exception(self._broken)

    def _awaited(self) -> list[Future]:
        return [self._ready, *self._screens.values(), *(a.result for a in self._actions.values())]

    @staticmethod
    def _follows(message: dict[str, Any]) -> int:
        """How many bytes come after the line of this message."""
        return 3 * prod(message["size"]) if "size" in message else 0

    def _handle(self, message: dict[str, Any], pixels: bytes) -> None:
        now = time.monotonic()
        if "state" in message:
            self._snap = world.Snapshot(message["t"], message["vt"], message["state"], message["rects"], message["geom"])
            self._unseen = message["unseen"]
            self._log_state(message["t"], message["err"])
        elif "ready" in message:
            self._ready.set_result(message["ready"])
        elif message["event"] == "screen":
            width, height = message["size"]
            picture = np.frombuffer(pixels, np.uint8).reshape(height, width, 3)
            self._note(**message)
            self._screens.pop(message["id"]).set_result(Screen(message["id"], message["t"], message["err"], picture))
        elif action := self._actions.get(message["action"]):
            self._note(**message)
            if message["event"] == "action.started":
                action.started = message["t"]
            elif message["event"] == "action.finished":
                self._note("action.result", now, action=action.id)
                action.result.set_result(Result(message["status"], message.get("code"), action.started, message["t"]))
