"""The program in a desktop container: the screen, the applications and the input behind one socket to `desktop.py`.

Every message is one line of JSON, and the pixels of a screenshot follow its line. All times are monotonic.
"""

import json
import os
import queue
import socket
import sys
import threading
import time
from collections import deque
from itertools import pairwise
from pathlib import Path
from typing import Any

import mss
import numpy as np
from closed_loop import apps, world
from closed_loop.desktop import Desktop
from Xlib import display as xdisplay
from Xlib.ext import damage

from . import isolation
from .hands import Hands, Job
from .ubuntu import Session

PORT = 8000
LOOK_SECONDS = 0.01
QUIET_SECONDS = 0.5
READY_SECONDS = 10.0
PAGE_LOOK_SECONDS = 0.05
OS_LOOK_SECONDS = 0.4
PAGE_CLOCK_SECONDS = 0.002


class Channel:
    """Whoever has something to say never waits for the other side to read it."""

    def __init__(self, connection: socket.socket):
        self.lines = connection.makefile("rb")
        self._out = connection.makefile("wb")
        self._queue: queue.SimpleQueue[tuple[dict[str, Any], bytes]] = queue.SimpleQueue()
        threading.Thread(target=self._write, daemon=True).start()

    def send(self, message: dict[str, Any], pixels: bytes = b"") -> None:
        self._queue.put((message, pixels))

    def event(self, event: str, t: float, **fields: Any) -> None:
        self.send({"event": event, "t": t, **fields})

    def _write(self) -> None:
        while True:
            message, pixels = self._queue.get()
            self._out.write(json.dumps(message, ensure_ascii=False).encode() + b"\n" + pixels)
            self._out.flush()


class Eyes(threading.Thread):
    """Looks at the screen all the time, so changes are noticed and screenshots keep coming while an action runs."""

    def __init__(self, name: str, size: tuple[int, int], pointer: bool, channel: Channel):
        super().__init__(daemon=True)
        self.size, self.pointer = size, pointer
        self.grabber = mss.MSS(display=name, with_cursor=False)
        self.x = xdisplay.Display(name)
        self.x.xfixes_query_version()
        self.x.damage_query_version()
        self.paint = self.x.screen().root.damage_create(damage.DamageReportNonEmpty)
        self.channel = channel
        self.wanted: queue.SimpleQueue[int] = queue.SimpleQueue()
        self.wake = threading.Event()
        self.started: deque[tuple[str, float]] = deque()
        self.changed = time.monotonic()

    def screenshot(self, name: int) -> None:
        self.wanted.put(name)
        self.wake.set()

    def run(self) -> None:
        picture, previous = None, time.monotonic()
        while True:
            self.wake.wait(LOOK_SECONDS)
            self.wake.clear()
            wanted = [self.wanted.get() for _ in range(self.wanted.qsize())]
            begun, last = time.monotonic(), picture
            if self.painted():
                picture = np.frombuffer(self.grabber.grab(self.grabber.monitors[0]).raw, np.uint32)
            ended = time.monotonic()
            if last is None or picture is not last and not np.array_equal(picture, last):
                self.changed = begun
                for _ in range(len(self.started)):
                    action, t = self.started.popleft()
                    if t < ended:
                        self.channel.event("action.visible", begun, err=max(begun - previous, ended - begun), action=action)
                    else:
                        self.started.append((action, t))
            for name in wanted:
                pixels = self.shown(picture)
                self.channel.send({"event": "screen", "t": begun, "err": ended - begun, "id": name, "size": self.size}, pixels)
            previous = begun

    def painted(self) -> bool:
        """Whether a program has painted on the screen since the last call. The first call says yes, and what was painted can look the same."""
        # The server works in order, so after its answer every event of what it painted before is here.
        self.x.sync()
        if not self.x.pending_events():
            return False
        while self.x.pending_events():
            self.x.next_event()
        # From here on the server reports again, so what it paints while the screen is copied counts for the next call.
        self.x.damage_subtract(self.paint)
        self.x.sync()
        return True

    def shown(self, picture: np.ndarray) -> bytes:
        width, height = self.size
        rgb = picture.view(np.uint8).reshape(height, width, 4).take((2, 1, 0), axis=2)
        if self.pointer:
            self.draw_pointer(rgb)
        return rgb.tobytes()

    def draw_pointer(self, rgb: np.ndarray) -> None:
        cursor = self.x.xfixes_get_cursor_image(self.x.screen().root)
        image = np.array(cursor.cursor_image, np.uint32).reshape(cursor.height, cursor.width)
        left, top = cursor.x - cursor.xhot, cursor.y - cursor.yhot
        x, y = max(left, 0), max(top, 0)
        image = image[y - top:rgb.shape[0] - top, x - left:rgb.shape[1] - left]
        under = rgb[y:y + image.shape[0], x:x + image.shape[1]]
        # The pointer's colours are already multiplied by its opacity.
        see_through = 255 - (image >> 24)
        for i, shift in enumerate((16, 8, 0)):
            under[..., i] = np.minimum((image >> shift & 255) + under[..., i] * see_through // 255, 255)


class PageClock(world.WorldClock):
    """Remembers when the page asked for the time, which it does about every 27 ms unless it is held up."""

    def __init__(self, origin: float):
        super().__init__(origin, wall=time.monotonic)
        self.asked: deque[float] = deque(maxlen=64)

    def now(self) -> float:
        self.asked.append(time.monotonic())
        return super().now()

    def longest_wait(self) -> float:
        return max((b - a for a, b in pairwise([*self.asked, time.monotonic()])), default=0.0)


class World(world.World):
    """Passes every new state on, with how long ago the application may have changed."""

    def __init__(self, channel: Channel, look: float):
        super().__init__(PORT, wall=time.monotonic)
        self.channel, self.look = channel, look
        self.clock = PageClock(time.monotonic() + 3600)
        self.new_episode(apps.SID, self.clock)

    def record(self, sid: str, snap: world.Snapshot) -> None:
        with self._lock:
            last = self.history[sid][-1] if self.history[sid] else None
            unseen = self.look + (self.clock.longest_wait() + PAGE_CLOCK_SECONDS if snap.geom else snap.err)
            if last:
                # A page knows the time only to the millisecond, and a log is read in the order of its times.
                snap.t = max(snap.t, last.t)
            err = min(unseen, max(snap.t - last.t, PAGE_CLOCK_SECONDS)) if snap.geom and last else snap.err or unseen
            self.history[sid] = [snap]
            self.channel.send({"state": snap.state, "t": snap.t, "err": err, "unseen": unseen, "rects": snap.rects, "geom": snap.geom, "vt": snap.vt})


def tuples(value: Any) -> Any:
    return tuple(map(tuples, value)) if isinstance(value, list) else value


def die(args: Any) -> None:
    sys.__excepthook__(args.exc_type, args.exc_value, args.exc_traceback)
    os._exit(1)


def main() -> None:
    isolation.check()
    threading.excepthook = die
    # A thread that holds the interpreter would otherwise delay the time stamps of the others by up to 5 ms.
    sys.setswitchinterval(0.0005)
    channel = Channel(socket.socket(fileno=3))
    asked = json.loads(channel.lines.readline())
    app = getattr(apps, asked["app"])(**{k: tuples(v) for k, v in asked["fields"].items()})
    world.SPECS.update(asked["specs"])

    work = Path.home() / "work"
    pages = World(channel, OS_LOOK_SECONDS if isinstance(app, apps.WebApp) and app.page.startswith("world/") else PAGE_LOOK_SECONDS)
    if isinstance(app, apps.Ubuntu):
        desktop = Session(1, app.size)
    else:
        desktop = Desktop(1, app.size, Path.home() / ".desktop")
        work.mkdir()
        pages.start()
    desktop.start()
    eyes = Eyes(desktop.display, app.size, asked["pointer"], channel)
    eyes.start()
    apps.open_app(desktop, pages, app, work)

    def emit(event: str, t: float, **fields: Any) -> None:
        if event == "action.started":
            eyes.started.append((fields["action"], t))
        channel.event(event, t, **fields)

    hands = Hands(xdisplay.Display(desktop.display), app.size, emit)
    hands.start()
    end = time.monotonic() + READY_SECONDS
    while time.monotonic() < min(end, eyes.changed + QUIET_SECONDS):
        time.sleep(LOOK_SECONDS)
    channel.send({"ready": time.monotonic()})

    jobs: dict[str, Job] = {}
    for line in channel.lines:
        t = time.monotonic()
        message = json.loads(line)
        if "command" in message:
            job = jobs[message["action"]] = Job(message["action"], message["command"])
            emit("action.received", t, action=job.id)
            hands.jobs.put(job)
        elif "cancel" in message:
            # The last one first, so that nothing queued can start when the running one stops.
            for action in reversed(message["cancel"]):
                jobs[action].cancelled.set()
            for action in message["cancel"]:
                emit("cancel.received", t, action=action)
        elif "screen" in message:
            eyes.screenshot(message["screen"])
        elif "clock" in message:
            pages.clock.set_origin(message["clock"])
    os._exit(0)

