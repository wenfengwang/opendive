import asyncio
import fractions
import statistics
import time
from datetime import timedelta

import aiohttp
import aiortc.clock
import av
import numpy as np
import pytest
from aiortc import MediaStreamTrack, RTCPeerConnection, RTCRtpSender
from aiortc.codecs.h264 import H264Decoder, H264Encoder
from aiortc.jitterbuffer import JitterFrame

from sd_server import clocks
from sd_server.media import AudioRing, FrameRing, MediaConfig, VideoFrame
from sd_server.script import Step, commands, ready
from sd_server.session import Session
from sd_server.simclient import NumberedVideoTrack, ToneAudioTrack, read_frame_number

from conftest import TOKEN

FRAME_INTERVAL = 1 / 15
CAPTURE_TOLERANCE = FRAME_INTERVAL / 2


def dominant_frequency(chunk) -> float:
    x = chunk.samples.astype(np.float64)
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return float(np.argmax(spectrum) * chunk.sample_rate / len(x))


async def start_media(serve, clients, *, media=None, script=None, video=None, audio=None, settle=0.0):
    options = {"media": media or MediaConfig(first_frame_timeout=5, clock_sync_timeout=3)}
    if script:
        options["script"] = script
    running = await serve(token=TOKEN, **options)
    video = video or NumberedVideoTrack()
    audio = audio or ToneAudioTrack(440.0)
    client = clients(running.url, video=video, audio=audio)
    session = running.sessions[await client.connect()]
    await session.media.wait_ready()
    await asyncio.sleep(settle)
    return running, client, session, video, audio


class TestRtpClock:
    def test_sender_report_maps_media_time_to_sender_clock(self):
        clock = clocks.RtpClock(90_000)
        clock.set_origin(1_000_000)
        ntp = (int(1_700_000_000 + clocks.NTP_UNIX_OFFSET_SECONDS) << 32) | (1 << 31)
        clock.note_sender_report(ntp, 1_000_000 + 90_000)
        unix, basis = clock.capture_unix(45_000)
        assert basis == clocks.BASIS_SENDER_REPORT
        assert unix == pytest.approx(1_700_000_000.5 - 0.5)
        assert clock.capture_unix(90_000 + 9_000)[0] == pytest.approx(1_700_000_000.5 + 0.1)

    def test_rtp_timestamp_wraparound(self):
        clock = clocks.RtpClock(90_000)
        clock.set_origin(0xFFFFFFFF - 4_499)
        clock.note_sender_report(clocks.unix_to_ntp_ms(1_000.0) * (1 << 32) // 1000, 1_000)
        assert clock.capture_unix(5_000)[0] == pytest.approx(1_000.0 - 500 / 90_000)
        assert clock.capture_unix(9_000)[0] - clock.capture_unix(0)[0] == pytest.approx(0.1)

    def test_estimate_uses_the_smallest_arrival_offset_and_is_labelled(self):
        clock = clocks.RtpClock(90_000)
        clock.set_origin(0)
        assert clock.capture_unix(0) is None
        for pts, wall in [(0, 100.30), (90_000, 101.25), (180_000, 102.31)]:
            clock.note_arrival(pts, wall)
        unix, basis = clock.capture_unix(270_000)
        assert basis == clocks.BASIS_ESTIMATE
        assert unix == pytest.approx(100.25 + 3.0)

    def test_a_late_report_corrects_earlier_frames(self):
        clock = clocks.RtpClock(90_000)
        clock.set_origin(500)
        clock.note_arrival(0, 10.0)
        before = clock.capture_unix(0)
        clock.note_sender_report(clocks.unix_to_ntp_ms(5_000.0) * (1 << 32) // 1000, 500)
        after = clock.capture_unix(0)
        assert before[1] == clocks.BASIS_ESTIMATE and after[1] == clocks.BASIS_SENDER_REPORT
        assert after[0] == pytest.approx(5_000.0)


def synthetic_frame(seq, clock, tick=6_000):
    frame = av.VideoFrame(16, 16, "rgb24")
    return VideoFrame(seq, seq * tick, float(seq), 0.0, frame, clock)


class TestFrameRing:
    def make(self, capacity=3):
        clock = clocks.RtpClock(90_000)
        clock.set_origin(0)
        clock.note_sender_report(clocks.unix_to_ntp_ms(1_000.0) * (1 << 32) // 1000, 0)
        return FrameRing(capacity), clock

    async def test_keeps_the_newest_and_counts_drops(self):
        ring, clock = self.make(3)
        for seq in range(7):
            ring.push(synthetic_frame(seq, clock))
        assert [f.seq for f in ring.snapshot()] == [4, 5, 6]
        assert ring.latest().seq == 6
        assert ring.pushed == 7 and ring.dropped == 4

    async def test_frame_at_returns_the_frame_shown_at_that_time(self):
        ring, clock = self.make(4)
        for seq in range(4):
            ring.push(synthetic_frame(seq, clock))
        captured = [f.capture_unix for f in ring.snapshot()]
        assert ring.frame_at(captured[2]).seq == 2
        assert ring.frame_at(captured[2] + 0.05).seq == 2
        assert ring.frame_at(captured[2] - 0.001).seq == 1
        assert ring.frame_at(captured[3] + 100).seq == 3

    async def test_frame_at_is_none_once_the_frame_was_dropped(self):
        ring, clock = self.make(2)
        for seq in range(5):
            ring.push(synthetic_frame(seq, clock))
        assert ring.frame_at(ring.snapshot()[0].capture_unix - 0.01) is None
        assert FrameRing(2).latest() is None and FrameRing(2).frame_at(0.0) is None


def pcm_frame(samples, start, rate=48_000):
    frame = av.AudioFrame.from_ndarray(np.zeros((1, samples * 2), dtype=np.int16), format="s16", layout="stereo")
    frame.sample_rate = rate
    frame.pts = start
    frame.time_base = fractions.Fraction(1, rate)
    return frame


class TestAudioRing:
    def make(self, seconds=1.0, rate=16_000):
        clock = clocks.RtpClock(48_000)
        clock.set_origin(0)
        clock.note_sender_report(clocks.unix_to_ntp_ms(2_000.0) * (1 << 32) // 1000, 0)
        return AudioRing(clock, rate, seconds)

    def test_resamples_to_the_configured_rate_and_keeps_the_timeline(self):
        ring = self.make()
        for n in range(10):
            ring.push(pcm_frame(960, n * 960), n * 960)
        assert ring.end_index == pytest.approx(3_200, abs=64)
        chunk = ring.window(2_000.05, 2_000.1)
        assert chunk.sample_rate == 16_000
        assert chunk.start_unix == pytest.approx(2_000.05, abs=1 / 16_000 + 1e-6)
        assert len(chunk.samples) == pytest.approx(800, abs=1)

    def test_a_gap_in_rtp_time_is_filled_with_silence(self):
        ring = self.make()
        ring.push(pcm_frame(960, 0), 0)
        ring.push(pcm_frame(960, 960 * 4), 960 * 4)
        assert ring.gap_samples == 960 * 3 // 3
        assert ring.end_index == pytest.approx(5 * 320, abs=64)

    def test_old_samples_are_overwritten_and_reads_clip_to_what_remains(self):
        ring = self.make(seconds=0.1)
        for n in range(50):
            ring.push(pcm_frame(960, n * 960), n * 960)
        assert ring.end_index - ring.start_index == 1_600
        chunk = ring.read(0, ring.end_index)
        assert chunk.start_index == ring.start_index and len(chunk.samples) == 1_600
        assert ring.window(2_000.0, 2_000.05) is None


async def test_decoded_video_matches_what_was_sent(serve, clients):
    _, _, session, video, _ = await start_media(serve, clients, settle=1.5)
    frames = session.media.video.snapshot()
    assert len(frames) >= 5
    assert {(f.width, f.height) for f in frames} == {(1280, 720)}
    numbers = [read_frame_number(f.ndarray()) for f in frames]
    assert numbers == sorted(numbers) and len(set(numbers)) == len(numbers)
    assert numbers == [f.seq for f in frames]
    green = frames[-1].ndarray()[200:220, :, 1].astype(float).mean(axis=0)
    assert abs(green[100] - np.linspace(40, 200, 1280)[100]) < 12 and abs(green[1000] - np.linspace(40, 200, 1280)[1000]) < 12
    assert frames[-1].image().size == (1280, 720)
    assert all(f.ndarray().shape == (720, 1280, 3) and f.ndarray().dtype == np.uint8 for f in frames)


async def test_timestamps_are_monotonic_and_frame_rate_is_15(serve, clients):
    _, _, session, video, _ = await start_media(serve, clients, settle=2.0)
    frames = session.media.video.snapshot()
    assert [f.pts for f in frames] == sorted({f.pts for f in frames})
    captures = [f.capture_unix for f in frames]
    assert all(b > a for a, b in zip(captures, captures[1:]))
    assert all(b.received_at > a.received_at for a, b in zip(frames, frames[1:]))
    gaps = [b - a for a, b in zip(captures, captures[1:])]
    assert statistics.mean(gaps) == pytest.approx(FRAME_INTERVAL, abs=0.01)
    stats = await session.media.stats()
    assert stats["video"]["fps"] == pytest.approx(15, abs=1.5)
    assert (stats["video"]["width"], stats["video"]["height"]) == (1280, 720)


async def test_capture_time_matches_the_senders_clock(serve, clients):
    _, _, session, video, _ = await start_media(serve, clients, media=MediaConfig(frame_ring=64), settle=3.0)
    frames = session.media.video.snapshot()
    errors = []
    for frame in frames:
        number = read_frame_number(frame.ndarray())
        assert frame.capture_basis == clocks.BASIS_SENDER_REPORT
        errors.append((frame.capture_unix - video.captured[number]) * 1000)
    print(f"\ncapture time error vs sender clock over {len(errors)} frames: "
          f"min {min(errors):.2f} ms, median {statistics.median(errors):.2f} ms, max {max(errors):.2f} ms")
    assert max(abs(e) for e in errors) < CAPTURE_TOLERANCE * 1000
    assert session.media.video_clock.reports >= 1


async def test_a_slow_encoder_does_not_make_capture_times_late(serve, clients, monkeypatch):
    encode = H264Encoder.encode

    def slowly(self, frame, force_keyframe=False):
        time.sleep(0.1)
        return encode(self, frame, force_keyframe)

    monkeypatch.setattr(H264Encoder, "encode", slowly)
    _, _, session, video, _ = await start_media(serve, clients, media=MediaConfig(frame_ring=64), settle=2.0)
    frames = session.media.video.snapshot()
    errors = [(f.capture_unix - video.captured[read_frame_number(f.ndarray())]) * 1000 for f in frames]
    print(f"\nwith 100 ms to encode a frame: max error {max(abs(e) for e in errors):.2f} ms")
    assert frames[-1].capture_basis == clocks.BASIS_SENDER_REPORT
    assert max(abs(e) for e in errors) < CAPTURE_TOLERANCE * 1000


async def test_capture_time_follows_the_senders_clock_not_the_servers(serve, clients, monkeypatch):
    skew = timedelta(hours=1)
    real = aiortc.clock.current_datetime
    monkeypatch.setattr(aiortc.clock, "current_datetime", lambda: real() + skew)
    video = NumberedVideoTrack(wall=lambda: time.time() + skew.total_seconds())
    _, _, session, video, _ = await start_media(serve, clients, video=video, media=MediaConfig(frame_ring=64), settle=3.0)
    frames = session.media.video.snapshot()
    errors = [(f.capture_unix - video.captured[read_frame_number(f.ndarray())]) * 1000 for f in frames]
    print(f"\nwith a +1 h sender clock: max error {max(abs(e) for e in errors):.2f} ms")
    assert max(abs(e) for e in errors) < CAPTURE_TOLERANCE * 1000
    assert frames[-1].capture_unix - time.time() == pytest.approx(3600, abs=1.0)
    offset = (await session.media.stats())["clock"]["client_minus_server_ms"]
    assert offset == pytest.approx(3_600_000, abs=100)


async def test_audio_is_16khz_mono_with_the_right_frequency(serve, clients):
    _, _, session, _, tone = await start_media(serve, clients, audio=ToneAudioTrack(1000.0), settle=2.5)
    audio = session.media.audio
    chunk = audio.read(audio.end_index - 16_000, audio.end_index)
    assert chunk.sample_rate == 16_000 and chunk.samples.dtype == np.int16 and chunk.samples.ndim == 1
    assert len(chunk.samples) == 16_000
    assert dominant_frequency(chunk) == pytest.approx(1000.0, abs=2.0)
    assert 0.3 < np.abs(chunk.float32()).max() < 1.0
    assert audio.source_format == "48000 Hz stereo s16"
    assert audio.gap_samples == 0
    error = (session.media.audio_clock.capture_unix(0)[0] - tone.started) * 1000
    print(f"\naudio sample 0 capture time error: {error:.2f} ms")
    assert abs(error) < 20


async def test_audio_rate_is_configurable_and_windows_follow_capture_time(serve, clients):
    media = MediaConfig(audio_sample_rate=8_000, clock_sync_timeout=3)
    _, _, session, _, tone = await start_media(serve, clients, media=media, audio=ToneAudioTrack(700.0), settle=2.5)
    end = session.media.audio.end_index / 8_000 + session.media.audio_clock.capture_unix(0)[0]
    chunk = session.media.audio.window(end - 1.5, end - 0.5)
    assert chunk.sample_rate == 8_000 and len(chunk.samples) == pytest.approx(8_000, abs=2)
    assert chunk.start_unix == pytest.approx(end - 1.5, abs=0.001)
    assert dominant_frequency(chunk) == pytest.approx(700.0, abs=2.0)


async def test_slow_consumers_get_the_newest_frames(serve, clients):
    _, _, session, _, _ = await start_media(serve, clients, media=MediaConfig(frame_ring=4, clock_sync_timeout=3), settle=2.5)
    ring = session.media.video
    frames = ring.snapshot()
    numbers = [read_frame_number(f.ndarray()) for f in frames]
    assert len(frames) == 4 and ring.dropped > 20
    assert numbers == list(range(numbers[0], numbers[0] + 4))
    assert frames[-1].seq == ring.pushed - 1 and numbers[0] > 20
    assert ring.frame_at(frames[0].capture_unix - 0.01) is None
    assert ring.frame_at(frames[1].capture_unix + 0.01).seq == frames[1].seq


async def test_script_commands_carry_the_capture_time_of_the_frame_they_were_decided_from(serve, clients):
    script = lambda: [commands(ready(f"c{n}", {"type": "computer.move", "x": {"absolute": n}, "y": {"absolute": n}}), delay=0.4) for n in range(6)]
    media = MediaConfig(frame_ring=128, first_frame_timeout=5, clock_sync_timeout=3)
    running, client, session, video, _ = await start_media(serve, clients, media=media, script=script)
    await asyncio.wait_for(session.script_finished.wait(), 15)
    batches = [e for e in client.events if e["type"] == "computer.commands"]
    assert len(batches) == 6
    logged = {entry["command_id"]: entry for entry in session.log.command_frames if entry["capture_basis"] == clocks.BASIS_SENDER_REPORT}
    decided = [batch["updates"][0] for batch in batches if batch["updates"][0]["command_id"] in logged]
    assert len(decided) >= 3
    truth = sorted(video.captured.items())
    chosen = []
    for update in decided:
        ntp_ms = update["input_video_capture_ntp_ms"]
        assert ntp_ms == logged[update["command_id"]]["capture_ntp_ms"]
        unix = ntp_ms / 1000 - clocks.NTP_UNIX_OFFSET_SECONDS
        nearest = min(truth, key=lambda item: abs(item[1] - unix))[0]
        assert abs(truth[nearest][1] - unix) < CAPTURE_TOLERANCE
        assert nearest == logged[update["command_id"]]["frame_seq"]
        chosen.append(nearest)
    arrived = {frame.seq: frame.received_wall for frame in session.media.video.snapshot()}
    for before, after in zip(chosen, chosen[1:]):
        assert after >= max(seq for seq, at in arrived.items() if at <= arrived[before] + 0.4)
    newest = video.count - 1
    assert newest - chosen[-1] < 15


class SilentVideoTrack(MediaStreamTrack):
    kind = "video"

    async def recv(self):
        await asyncio.sleep(3600)


async def test_commands_without_any_frame_omit_the_capture_time(serve, clients):
    script = lambda: [commands(ready("c", {"type": "computer.clear"}))]
    media = MediaConfig(first_frame_timeout=0.4, clock_sync_timeout=0)
    _, client, session, _, _ = await start_media(serve, clients, media=media, script=script, video=SilentVideoTrack())
    await client.wait_for(lambda events: len(events) >= 2)
    update = client.events[1]["updates"][0]
    assert "input_video_capture_ntp_ms" not in update
    assert session.log.command_frames[0]["frame_seq"] is None


async def test_diagnostics_endpoint_reports_the_media_state(serve, clients):
    running, _, session, _, _ = await start_media(serve, clients, settle=2.0)
    url = str(running.server.make_url("/diagnostics/media"))
    async with aiohttp.ClientSession() as http:
        async with http.get(url) as response:
            assert response.status == 401
        async with http.get(url, headers={"Authorization": f"Bearer {TOKEN}"}) as response:
            body = await response.json()
    report = body[session.id]
    assert (report["video"]["width"], report["video"]["height"]) == (1280, 720)
    assert report["video"]["fps"] == pytest.approx(15, abs=1.5)
    assert report["video"]["bitrate_bps"] > 0
    assert report["audio"]["source"] == "48000 Hz stereo s16" and report["audio"]["output_rate"] == 16_000
    assert report["clock"]["basis"] == clocks.BASIS_SENDER_REPORT
    assert abs(report["clock"]["client_minus_server_ms"]) < 50
    print("\ndiagnostics:", report)


def video_payloads(sdp: str) -> list[tuple[str, str]]:
    lines = sdp.splitlines()
    section = lines[next(i for i, l in enumerate(lines) if l.startswith("m=video ")):]
    section = section[:next((i for i, l in enumerate(section[1:], 1) if l.startswith("m=")), len(section))]
    order = section[0].split()[3:]
    fmtp = {l.split()[0].removeprefix("a=fmtp:"): l.split(" ", 1)[1] for l in section if l.startswith("a=fmtp:")}
    rtpmap = {l.split()[0].removeprefix("a=rtpmap:"): l.split()[1] for l in section if l.startswith("a=rtpmap:")}
    return [(rtpmap[pt], fmtp.get(pt, "")) for pt in order]


async def offer_like_the_macos_client() -> tuple[RTCPeerConnection, str]:
    pc = RTCPeerConnection()
    pc.createDataChannel("", negotiated=True, id=0)
    h264 = [c for c in RTCRtpSender.getCapabilities("video").codecs if c.mimeType == "video/H264"]
    by_profile = {c.parameters["profile-level-id"]: c for c in h264}
    pc.addTransceiver("video", direction="sendonly").setCodecPreferences([by_profile["640c1f"], by_profile["42e01f"]])
    pc.addTransceiver("audio", direction="sendrecv")
    await pc.setLocalDescription(await pc.createOffer())
    return pc, pc.localDescription.sdp


async def test_answer_takes_constrained_high_h264_when_the_offer_prefers_it():
    pc, offer = await offer_like_the_macos_client()
    assert "profile-level-id=640c1f" in video_payloads(offer)[0][1]
    session = Session("s")
    try:
        answer = await session.negotiate(offer)
    finally:
        await session.close()
        await pc.close()
    first = video_payloads(answer)[0]
    assert first[0] == "H264/90000" and "profile-level-id=640c1f" in first[1] and "packetization-mode=1" in first[1]


def test_constrained_high_h264_decodes_like_the_receiver_does():
    encoder = av.CodecContext.create("libx264", "w")
    encoder.width, encoder.height, encoder.pix_fmt = 320, 192, "yuv420p"
    encoder.time_base = fractions.Fraction(1, 15)
    encoder.options = {"profile": "high", "tune": "zerolatency"}
    image = np.zeros((192, 320, 3), dtype=np.uint8)
    packets = []
    for index in range(5):
        image[:, : 64 * (index + 1)] = 255
        frame = av.VideoFrame.from_ndarray(image, format="rgb24").reformat(format="yuv420p")
        frame.pts = index
        packets += encoder.encode(frame)
    packets += encoder.encode(None)
    decoder = H264Decoder()
    decoded = [f for i, p in enumerate(packets) for f in decoder.decode(JitterFrame(bytes(p), i))]
    assert decoder.codec.profile == "High"
    assert len(decoded) == 5 and (decoded[0].width, decoded[0].height) == (320, 192)


class Shown:
    def __init__(self, seq, received_at, captured):
        self.seq, self.received_at, self._captured = seq, received_at, captured

    def capture(self):
        return None if self._captured is None else (self._captured, clocks.BASIS_SENDER_REPORT)


def test_a_still_screen_keeps_its_frame_shown_until_a_report_that_saw_no_new_video():
    from sd_server.media import BASIS_STILL, VIDEO_SEND_LATENCY, StillFrame
    from swift_port import LiveActionGate

    frame = Shown(7, received_at=10.0, captured=1000.0)
    still = StillFrame()
    still.note_report(1, 50, 1000.4, 10.4, frame)
    assert still.shown_until(frame) == (1000.0, clocks.BASIS_SENDER_REPORT)
    still.note_report(1, 50, 1003.0, 13.0, frame)
    assert still.shown_until(frame) == (1003.0 - VIDEO_SEND_LATENCY, BASIS_STILL)

    gate = LiveActionGate()
    gate.user_released_control(at=1001.5)
    assert gate.admit("a", 1000.0) == "staleFrame"
    assert gate.admit("b", still.shown_until(frame)[0]) is None


@pytest.mark.parametrize("reports, newest", [
    ([(1, 50, 1000.4, 10.4), (1, 51, 1003.0, 13.0)], Shown(7, 10.0, 1000.0)),
    ([(1, 50, 1000.4, 10.4), (1, 50, 1003.0, 13.0)], Shown(7, 10.5, 1000.0)),
    ([(1, 50, 1000.4, 10.4), (2, 50, 1003.0, 13.0)], Shown(7, 10.0, 1000.0)),
    ([(1, 50, 1000.1, 10.1), (1, 50, 1000.3, 10.3)], Shown(7, 10.0, 1000.0)),
])
def test_a_frame_is_only_its_capture_time_old_without_proof_that_nothing_newer_was_sent(reports, newest):
    from sd_server.media import StillFrame

    still = StillFrame()
    for ssrc, count, sender, arrival in reports:
        still.note_report(ssrc, count, sender, arrival, newest)
    assert still.shown_until(newest) == (1000.0, clocks.BASIS_SENDER_REPORT)


def test_only_the_frame_the_reports_vouched_for_is_extended():
    from sd_server.media import StillFrame

    old, new = Shown(7, 10.0, 1000.0), Shown(8, 13.5, 1003.2)
    still = StillFrame()
    still.note_report(1, 50, 1000.4, 10.4, old)
    still.note_report(1, 50, 1003.0, 13.0, old)
    assert still.shown_until(new) == (1003.2, clocks.BASIS_SENDER_REPORT)


class StillVideoTrack(NumberedVideoTrack):
    def __init__(self, frames: int):
        super().__init__(width=320, height=192)
        self.frames = frames

    async def recv(self):
        if self.count >= self.frames:
            await asyncio.Event().wait()
        return await super().recv()


async def test_commands_on_a_still_screen_carry_the_time_its_picture_was_last_known_current(serve, clients):
    from sd_server.media import BASIS_STILL

    running = await serve(script=lambda: [], media=MediaConfig(clock_sync_timeout=3))
    video = StillVideoTrack(frames=5)
    client = clients(running.url, video=video, audio=ToneAudioTrack(440.0))
    session = running.sessions[await client.connect()]
    media = session.media
    deadline = time.monotonic() + 8
    while media.stamp(media.video.latest())[1] != BASIS_STILL if media.video.latest() else True:
        assert time.monotonic() < deadline, "no pair of quiet sender reports"
        await asyncio.sleep(0.05)
    frame = media.video.latest()
    stamped, _ = media.stamp(frame)
    assert frame.seq == 4
    assert frame.capture_ntp_ms < stamped <= clocks.unix_to_ntp_ms(time.time())


async def test_only_a_stream_that_never_showed_a_frame_is_reported_as_missing_video(serve, clients, caplog):
    media = MediaConfig(first_frame_timeout=0.6, clock_sync_timeout=0)
    with caplog.at_level("WARNING", logger="sd_server"):
        await start_media(serve, clients, media=media, video=StillVideoTrack(frames=3))
        await asyncio.sleep(1.5)
        assert [r for r in caplog.records if "no video frame" in r.getMessage()] == []
        await start_media(serve, clients, media=media, video=SilentVideoTrack())
        await asyncio.sleep(0.9)
    assert [r for r in caplog.records if "no video frame" in r.getMessage()]
