import asyncio
import fractions
import time

import av
import numpy as np
from aiortc.mediastreams import MediaStreamTrack

from sd_server.engine import EngineConfig
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.fake import FakeBackend
from sd_server.simclient import ToneAudioTrack

from conftest import TOKEN
from test_engine import until, updates

SPEED = 200.0
BLOCK = (150, 50)
TOP = 300


class MovingTrack(MediaStreamTrack):
    """A 150x50 button moving right at SPEED px/s from x = 100 over a fixed gradient, paced at `fps`."""

    kind = "video"

    def __init__(self, fps: int = 15):
        super().__init__()
        self.fps = fps
        self.count = 0
        self.start_wall: float | None = None
        self._start: float | None = None
        self.background = np.repeat(np.repeat(np.linspace(180, 230, 1280, dtype=np.uint8)[None, :, None], 720, 0), 3, 2)

    def left(self, wall: float) -> float:
        return 100 + SPEED * (wall - self.start_wall)

    async def recv(self) -> av.VideoFrame:
        if self._start is None:
            self._start, self.start_wall = time.monotonic(), time.time()
        delay = self._start + self.count / self.fps - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        image = self.background.copy()
        x = int(round(self.left(time.time())))
        image[TOP:TOP + BLOCK[1], x:x + BLOCK[0]] = (40, 90, 200)
        image[TOP + 18:TOP + 32, x + 30:x + 120] = 250
        image[TOP + 20:TOP + 30, x + 50:x + 62] = 30
        frame = av.VideoFrame.from_ndarray(image, format="rgb24")
        frame.pts, frame.time_base = round((time.monotonic() - self._start) * 90_000), fractions.Fraction(1, 90_000)
        self.count += 1
        return frame


class Decider(FakeBackend):
    """Clicks the button's centre as it was in the frame of unit 4, but only in unit 6, as a model that took two units would."""

    def prefill(self, audio, frame, t):
        super().prefill(audio, frame, t)
        if len(self.calls) == 4:
            pixels = np.asarray(frame)
            xs = np.flatnonzero((pixels[TOP + 5, :, 2] > 180) & (pixels[TOP + 5, :, 0] < 90))
            self.seen = (xs.min() + BLOCK[0] / 2, TOP + BLOCK[1] / 2, t)

    def generate(self):
        if len(self.calls) == 6:
            x, y, t = self.seen
            yield Text(f"click {round(x / 1280 * 1000)},{round(y / 720 * 1000)}\n", t)
            yield TurnEnd()
        else:
            yield Listening()


async def click_after_two_units(serve, clients, engine):
    from sd_server.media import MediaConfig

    backend = Decider([])
    running = await serve(token=TOKEN, backend=lambda: backend, system_prompt="be brief", engine=engine, media=MediaConfig(first_frame_timeout=5, clock_sync_timeout=3))
    video = MovingTrack()
    client = clients(running.url, video=video, audio=ToneAudioTrack(440.0))
    session = running.sessions[await client.connect()]
    await until(lambda: any(u["op"] == "ready" for u in updates(client)))
    sent = time.time()
    [update] = [u for u in updates(client) if u["op"] == "ready"]
    return backend, session, video, update, sent


async def test_a_click_on_a_moving_button_follows_it_into_the_newest_frame(serve, clients):
    backend, session, video, update, sent = await click_after_two_units(serve, clients, EngineConfig(unit_seconds=0.25, track_lead=0.0))
    x, _ = update["command"]["at"]
    stale = backend.seen[0]
    now_centre = video.left(sent) + BLOCK[0] / 2
    assert x - stale > 60
    assert abs(x - now_centre) < BLOCK[0] / 2 - 15
    [record] = session.engine.tracked
    assert record["to"] == update["command"]["at"] and record["frames"] >= 1


async def test_without_tracking_the_click_keeps_the_point_of_its_frame(serve, clients):
    backend, session, _, update, _ = await click_after_two_units(serve, clients, EngineConfig(unit_seconds=0.25))
    assert abs(update["command"]["at"][0] - backend.seen[0]) <= 2
    assert session.engine.tracked == []
