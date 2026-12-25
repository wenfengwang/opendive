"""The local web server behind the browser tasks: static pages, the world clock the pages follow, and the state they report.

A page asks `/vt` for the world time and reports its state and element rectangles to `/state`; the harness reads both back
as the ground truth for checkers and for grading commands. A generated page reads its layout from `/spec/KEY` (`SPECS[KEY]`). World time is zero at `origin` and runs at `rate` world seconds per
wall second except while paused, so freezing the world stops every page-side schedule at once.
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
from pathlib import Path
from urllib.parse import parse_qs, urlparse

STATIC = Path(__file__).parent / "static"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css"}
SPECS: dict[str, dict] = {}


class WorldClock:
    def __init__(self, origin: float, rate: float = 1.0, wall=time.time):
        self._wall = wall
        self._lock = threading.Lock()
        self._rate = rate
        self._paused = False
        self._base_wall = wall()
        self._base_vt = (self._base_wall - origin) * rate
        self.pause_log: list[tuple[float, float]] = []
        self._pause_started: float | None = None

    def set_origin(self, origin: float) -> None:
        with self._lock:
            wall = self._wall()
            self._base_wall = wall
            self._base_vt = (wall - origin) * self._rate

    def now(self) -> float:
        with self._lock:
            return self._vt(self._wall())

    def _vt(self, wall: float) -> float:
        return self._base_vt if self._paused else self._base_vt + (wall - self._base_wall) * self._rate

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def rate(self) -> float:
        return self._rate

    def pause(self) -> None:
        with self._lock:
            if self._paused:
                return
            wall = self._wall()
            self._base_vt, self._base_wall, self._paused = self._vt(wall), wall, True
            self._pause_started = wall

    def resume(self) -> None:
        with self._lock:
            if not self._paused:
                return
            wall = self._wall()
            self._base_wall, self._paused = wall, False
            if self._pause_started is not None:
                self.pause_log.append((self._pause_started, wall))
                self._pause_started = None


class Snapshot:
    """`t` is when the application was looked at, and `err` the time since the look before that."""

    __slots__ = ("t", "vt", "state", "rects", "geom", "err")

    def __init__(self, t: float, vt: float, state: dict, rects: dict, geom: dict, err: float = 0.0):
        self.t, self.vt, self.state, self.rects, self.geom, self.err = t, vt, state, rects, geom, err


class World:
    def __init__(self, port: int = 0, wall=time.time):
        self.wall = wall
        self.clocks: dict[str, WorldClock] = {}
        self.history: dict[str, list[Snapshot]] = {}
        self.overlay: dict[str, dict] = {}
        self._newest: dict[str, int] = {}
        self._lock = threading.RLock()
        world, numbers = self, count(1)

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def get_request(self):
                connection, address = super().get_request()
                return connection, (*address, next(numbers))

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def _send(self, status: int, body: bytes, kind: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                url = urlparse(self.path)
                sid = parse_qs(url.query).get("sid", ["dev"])[0]
                if url.path == "/vt":
                    clock = world.clocks.get(sid)
                    if clock is None:
                        self._send(200, json.dumps({"vt": -1e9, "rate": 1, "paused": True}).encode(), "application/json")
                    else:
                        self._send(200, json.dumps({"vt": clock.now() * 1000, "rate": clock.rate, "paused": clock.paused}).encode(), "application/json")
                    return
                if url.path.startswith("/spec/"):
                    spec = SPECS.get(url.path.removeprefix("/spec/"))
                    self._send(200 if spec is not None else 404, json.dumps(spec, ensure_ascii=False).encode(), "application/json")
                    return
                name = url.path.removeprefix("/static/").lstrip("/") or "index.html"
                file = (STATIC / name).resolve()
                if STATIC not in file.parents or not file.is_file():
                    self._send(404, b"not found", "text/plain")
                    return
                self._send(200, file.read_bytes(), TYPES.get(file.suffix, "application/octet-stream"))

            def do_POST(self) -> None:
                url = urlparse(self.path)
                sid = parse_qs(url.query).get("sid", ["dev"])[0]
                if url.path != "/state":
                    self._send(404, b"", "text/plain")
                    return
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                age = time.time() - body.get("t", time.time())
                world.report(sid, self.client_address[-1], Snapshot(world.wall() - age, body.get("vt", 0.0), body["state"], body.get("rects", {}), body.get("geom", {})))
                self._send(204, b"", "text/plain")

        self.server = Server(("127.0.0.1", port), Handler)
        self.port = self.server.server_address[1]
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def report(self, sid: str, number: int, snap: Snapshot) -> None:
        """A page connects for its reports in order, but the threads that read them can overtake each other."""
        with self._lock:
            if number > self._newest.get(sid, 0):
                self._newest[sid] = number
                self.record(sid, snap)

    def record(self, sid: str, snap: Snapshot) -> None:
        with self._lock:
            if self.overlay.get(sid):
                snap.state = {**snap.state, **self.overlay[sid]}
            self.history.setdefault(sid, []).append(snap)

    def annotate(self, sid: str, **fields) -> None:
        """Adds `fields` to the state of every snapshot from now on, starting with a copy of the latest one."""
        with self._lock:
            self.overlay.setdefault(sid, {}).update(fields)
            history = self.history.setdefault(sid, [])
            if history:
                last = history[-1]
                history.append(Snapshot(self.wall(), last.vt, {**last.state, **fields}, last.rects, last.geom))

    def latest(self, sid: str) -> Snapshot | None:
        with self._lock:
            history = self.history.get(sid)
            return history[-1] if history else None

    def at(self, sid: str, wall: float) -> Snapshot | None:
        with self._lock:
            history = self.history.get(sid, [])
            found = None
            for snap in history:
                if snap.t <= wall:
                    found = snap
                else:
                    break
            return found

    def new_episode(self, sid: str, clock: WorldClock) -> None:
        with self._lock:
            self.clocks[sid] = clock
            self.history[sid] = []
            self.overlay[sid] = {}
