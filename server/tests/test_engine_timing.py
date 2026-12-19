import asyncio
import time
from dataclasses import dataclass, field

import numpy as np

from sd_server.engine import EngineConfig
from sd_server.media import MediaConfig
from sd_server.model.fake import FakeBackend
from sd_server.simclient import NumberedVideoTrack, ToneAudioTrack

from conftest import TOKEN

NTP_UNIX = 2_208_988_800


@dataclass
class Recording(FakeBackend):
    audio: list[np.ndarray] = field(default_factory=list)
    ends: list[float] = field(default_factory=list)

    def prefill(self, audio, frame, t):
        super().prefill(audio, frame, t)
        if audio is not None:
            self.audio.append(audio)
            self.ends.append(t)


class StillAfter(NumberedVideoTrack):
    """Sends `count` frames and then none, like a client that captures on change looking at a still screen."""

    def __init__(self, count: int):
        super().__init__()
        self.limit = count

    async def recv(self):
        if self.count >= self.limit:
            await asyncio.sleep(3600)
        return await super().recv()


async def start(serve, clients, backend, engine, video=None, **client_options):
    running = await serve(token=TOKEN, backend=lambda: backend, system_prompt="", engine=engine, media=MediaConfig(first_frame_timeout=5, clock_sync_timeout=3))
    client = clients(running.url, video=video or NumberedVideoTrack(), audio=ToneAudioTrack(440.0, 0.5), **client_options)
    session = running.sessions[await client.connect()]
    return session, client


async def until(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "timed out"
        await asyncio.sleep(0.01)


def updates(client):
    return [u for e in client.events if e["type"] == "computer.commands" for u in e["updates"]]


def longest_quiet_run(audio: np.ndarray) -> int:
    quiet = np.abs(audio) < 0.01
    best = run = 0
    for q in quiet:
        run = run + 1 if q else 0
        best = max(best, run)
    return best


async def check_every_sample_arrives(serve, clients, unit):
    backend = Recording([None] * 200)
    session, client = await start(serve, clients, backend, EngineConfig(unit_seconds=unit))
    await until(lambda: len(backend.audio) >= 3 + round(1.5 / unit))
    chunks = list(backend.audio[2:])
    assert max(longest_quiet_run(c) for c in chunks) < 80
    joined = np.concatenate(chunks)
    assert longest_quiet_run(joined) < 80
    assert abs(len(joined) / 16000 - (backend.ends[-1] - backend.ends[1])) < 0.08


async def test_unit_records_media_arrivals_and_worker_times():
    from types import SimpleNamespace
    from sd_server.engine import Engine

    frame = SimpleNamespace(seq=7, received_wall=9.8, width=128, height=72, image=lambda: None)
    media = SimpleNamespace(video=SimpleNamespace(frame_at=lambda end: frame), audio_received_wall=9.9, stamp=lambda f: (None, None))
    engine = Engine(Recording(["click 500,500\n"]), media, None, "", clock=iter([10.1, 10.2]).__next__)
    engine._audio = lambda end: np.zeros(3200, np.float32)
    await engine._unit(0, 10, 0)
    unit, = engine.timings
    assert unit.ready_ids == ["cmd_1"]
    assert (unit.frame_received_wall, unit.latest_audio_received_wall, unit.audio_samples) == (9.8, 9.9, 3200)
    assert (unit.unit_end, unit.started_wall, unit.finished_wall, unit.failed) == (10, 10.1, 10.2, False)


async def test_quarter_second_units_carry_every_audio_sample_once(serve, clients):
    await check_every_sample_arrives(serve, clients, 0.25)


async def test_tenth_second_units_carry_every_audio_sample_once(serve, clients):
    await check_every_sample_arrives(serve, clients, 0.1)


def fed_units(session):
    return [t for t in session.engine.timings if any(text.startswith("Command results") for text in t.fed)]


async def test_results_wait_for_a_frame_captured_after_they_arrived_and_start_a_unit_at_once(serve, clients):
    backend = FakeBackend(["click 500,500\n"] + [None] * 100)
    session, client = await start(serve, clients, backend, EngineConfig(unit_seconds=0.25), auto_results=False)
    await until(lambda: updates(client))
    await asyncio.sleep(0.4)
    sent = time.time()
    client.send_results({"command_id": "cmd_1", "status": "succeeded"})
    await until(lambda: fed_units(session))
    unit = fed_units(session)[0]
    assert unit.frame_capture_ntp_ms / 1000 - NTP_UNIX >= sent - 0.01
    assert unit.early
    assert unit.unit_end - sent < 0.2


async def test_without_a_new_frame_results_are_held_at_most_the_wait(serve, clients):
    backend = FakeBackend(["click 500,500\n"] + [None] * 100)
    session, client = await start(serve, clients, backend, EngineConfig(unit_seconds=0.1, result_frame_wait=0.3), video=StillAfter(8), auto_results=False)
    await until(lambda: updates(client))
    await asyncio.sleep(0.8)
    sent = time.time()
    client.send_results({"command_id": "cmd_1", "status": "succeeded"})
    await until(lambda: fed_units(session))
    waited = fed_units(session)[0].unit_end - sent
    assert 0.25 <= waited < 0.3 + 0.1 + 0.08


async def test_a_zero_wait_feeds_results_at_the_next_unit_boundary(serve, clients):
    backend = FakeBackend(["click 500,500\n"] + [None] * 100)
    session, client = await start(serve, clients, backend, EngineConfig(unit_seconds=0.25, result_frame_wait=0.0), video=StillAfter(8), auto_results=False)
    await until(lambda: updates(client))
    await asyncio.sleep(0.8)
    sent = time.time()
    client.send_results({"command_id": "cmd_1", "status": "succeeded"})
    await until(lambda: fed_units(session))
    unit = fed_units(session)[0]
    assert not unit.early and unit.unit_end - sent < 0.25 + 0.06


async def test_at_tenth_second_units_the_cascade_transcribes_the_request_whole_and_once(serve, clients):
    from sd_server.cascade.asr import Buffered
    from sd_server.cascade.backend import CascadeBackend
    from sd_server.cascade.executor import Executor
    from sd_server.cascade.fake import FakeOpenAI
    from sd_server.cascade.judge import TextJudge
    from sd_server.cascade.prompt import TEXT_JUDGE_PROMPT
    from sd_server.model.turn_policy import DraftGate
    from test_cascade_e2e import SpokenTrack

    heard = []

    class Recorder:
        def open(self):
            return Buffered(lambda audio, token: heard.append(audio) or "click the send button")

    models = FakeOpenAI(lambda body: ["complete"] if body["messages"][0]["content"] == TEXT_JUDGE_PROMPT else ["none"])
    backend = CascadeBackend(Recorder(), Executor(models.url, "m"), DraftGate(0.25, 0.25, use_judge=True, patience=2.5), judge=TextJudge(models.url, "m"))
    try:
        running = await serve(token=TOKEN, backend=lambda: backend, system_prompt="", engine=EngineConfig(unit_seconds=0.1),
                              media=MediaConfig(first_frame_timeout=5, clock_sync_timeout=3))
        client = clients(running.url, video=NumberedVideoTrack(), audio=SpokenTrack([(2.0, 3.2)]))
        await client.connect()
        await until(lambda: heard, timeout=15)
        await asyncio.sleep(1.0)
        assert len(heard) == 1
        loud = np.flatnonzero(np.abs(heard[0]) > 0.02)
        speech = heard[0][loud[0]:loud[-1] + 1]
        assert abs(len(speech) / 16000 - 1.2) < 0.06
        assert longest_quiet_run(speech) < 80
    finally:
        models.close()


async def test_a_smaller_audio_prefetch_replaces_the_receivers_jitter_buffer(serve, clients):
    backend = Recording([None] * 200)
    running = await serve(token=TOKEN, backend=lambda: backend, system_prompt="", engine=EngineConfig(unit_seconds=0.1),
                          media=MediaConfig(first_frame_timeout=5, clock_sync_timeout=3, audio_prefetch=1))
    client = clients(running.url, video=NumberedVideoTrack(), audio=ToneAudioTrack(440.0, 0.5))
    session = running.sessions[await client.connect()]
    await until(lambda: len(backend.audio) >= 8)
    receiver = session.media._receivers["audio"]
    assert receiver._RTCRtpReceiver__jitter_buffer._keep == 0
    assert longest_quiet_run(np.concatenate(backend.audio[2:])) < 80


async def test_with_a_batch_wait_results_wait_for_the_rest_of_their_batch(serve, clients):
    backend = FakeBackend(["click 100,100\nclick 200,200\n"] + [None] * 100)
    session, client = await start(serve, clients, backend, EngineConfig(unit_seconds=0.1, result_frame_wait=0.0, result_batch_wait=1.0), video=StillAfter(8),
                                  auto_results=False)
    await until(lambda: len([u for u in updates(client) if u["op"] == "ready"]) == 2)
    await asyncio.sleep(0.5)
    client.send_results({"command_id": "cmd_1", "status": "succeeded"})
    await asyncio.sleep(0.5)
    assert not fed_units(session)
    client.send_results({"command_id": "cmd_2", "status": "succeeded"})
    await until(lambda: fed_units(session))
    assert fed_units(session)[0].fed == ["Command results: cmd_1 click at 128,72: succeeded", "Command results: cmd_2 click at 256,144: succeeded"]


async def test_a_batch_wait_gives_up_on_a_command_that_never_reports(serve, clients):
    backend = FakeBackend(["click 100,100\nclick 200,200\n"] + [None] * 100)
    session, client = await start(serve, clients, backend, EngineConfig(unit_seconds=0.1, result_frame_wait=0.0, result_batch_wait=0.4), video=StillAfter(8),
                                  auto_results=False)
    await until(lambda: len([u for u in updates(client) if u["op"] == "ready"]) == 2)
    await asyncio.sleep(0.5)
    sent = time.time()
    client.send_results({"command_id": "cmd_1", "status": "succeeded"})
    await until(lambda: fed_units(session))
    assert 0.35 <= fed_units(session)[0].unit_end - sent < 0.4 + 0.1 + 0.08
