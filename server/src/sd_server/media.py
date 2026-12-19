"""Decoded media from one WebRTC session: the newest video frames and a ring of mono PCM audio.

Threading. aiortc decodes in its own threads and hands frames to the event loop through the track
queue. Everything here that writes (`push`, `note_*`, the pump tasks) runs on the event loop and
never awaits anything except `track.recv()`, so it cannot fall behind the decoder; the only
backlog is aiortc's own queue. Readers (`latest`, `frame_at`, `window`, `since`, `stats`) may run on any
thread, for example a model worker: they take `_lock`, copy what they return, and published
frames are immutable.

Loss policy. Video keeps the newest `capacity` frames and drops the oldest; nothing ever waits for
a consumer. A consumer that wants the picture a command was based on asks `frame_at(capture_time)`
and gets None once that frame has been dropped. Audio is a fixed-length ring on a continuous
timeline: a gap in RTP time (packet loss, Opus DTX) is filled with silence so sample index and media
time stay proportional, and samples older than the ring are overwritten.

Time. Every frame and every audio sample has a capture time on the sender's wall clock, resolved
through `RtpClock` when it is asked for, so frames received before the first Sender Report are
corrected retroactively once it arrives.

Lost audio. Audio is never retransmitted, so a lost packet only delays the packets behind it until the
jitter buffer gives up on it, after as many newer packets as the buffer holds. aiortc's audio buffer
holds 16 (320 ms); measured at 1% to 10% loss this put 10% of audio 150 to 250 ms late. Here it holds
`AUDIO_JITTER_PACKETS` (160 ms) and keeps aiortc's prefetch of 4 packets, which absorbs reordering.
aiortc also takes a packet to be complete only once the next one is there, so it threw away the
packet before every loss as well; `AudioJitterBuffer` releases every Opus packet on its own.

Lost video. `VideoRecovery` repeats NACKs for packets still missing and, once aiortc has given up
on a frame (it sends a PLI then), holds back every decoded frame until a keyframe arrives, asking
for one again until it does: frames decoded against a lost reference show parts of older pictures.
"""

import asyncio
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import av
import numpy as np
from aiortc import RTCPeerConnection, codecs
from aiortc.jitterbuffer import JitterBuffer, JitterFrame
from aiortc.mediastreams import MediaStreamError
from aiortc.rtcrtpreceiver import RTCRtpReceiver
from aiortc.rtp import RtcpSrPacket

from .clocks import BASIS_SENDER_REPORT, RtpClock, ntp64_to_unix, unix_to_ntp_ms

log = logging.getLogger("sd_server")

VIDEO_CLOCK_RATE = 90_000
AUDIO_CLOCK_RATE = 48_000
RECOVERY_TICK = 0.02
NACK_RETRIES = 5
NACK_INTERVAL = (0.04, 0.15, 0.5)
KEYFRAME_RETRY = 0.6
AUDIO_JITTER_PACKETS = 8
AUDIO_PREFETCH = 4
VIDEO_SEND_LATENCY = 0.5
BASIS_STILL = "still_since_capture"
H264_CONSTRAINED_HIGH = "640c1f"


def accept_h264_high() -> None:
    """Lets answers pick Constrained High H.264, which the macOS client offers first.

    aiortc lists only Baseline profiles and answers with the offer's codecs it lists, in the offer's order.
    Receiving needs nothing else: its decoder is libavcodec's, which decodes every profile, and this server never
    sends video.
    """
    video = codecs.CODECS["video"]
    if any(c.parameters.get("profile-level-id") == H264_CONSTRAINED_HIGH for c in video):
        return
    base = next(c for c in video if c.mimeType == "video/H264" and c.parameters.get("packetization-mode") == "1")
    rtx = next(c for c in video if c.mimeType == "video/rtx" and c.parameters.get("apt") == base.payloadType)
    payload_type = max(c.payloadType for c in video) + 1
    video += [
        replace(base, payloadType=payload_type, parameters={**base.parameters, "profile-level-id": H264_CONSTRAINED_HIGH}),
        replace(rtx, payloadType=payload_type + 1, parameters={"apt": payload_type}),
    ]


accept_h264_high()


@dataclass(frozen=True)
class MediaConfig:
    audio_sample_rate: int = 16_000
    frame_ring: int = 8
    audio_ring_seconds: float = 30.0
    first_frame_timeout: float = 5.0
    clock_sync_timeout: float = 2.0
    audio_prefetch: int | None = None


class VideoFrame:
    """A decoded frame. `pts` counts 90 kHz ticks since the first frame of the stream."""

    __slots__ = ("seq", "pts", "received_at", "received_wall", "_av", "_clock", "_rgb")

    def __init__(self, seq: int, pts: int, received_at: float, received_wall: float, frame: av.VideoFrame, clock: RtpClock):
        self.seq = seq
        self.pts = pts
        self.received_at = received_at
        self.received_wall = received_wall
        self._av = frame
        self._clock = clock
        self._rgb: np.ndarray | None = None

    @property
    def width(self) -> int:
        return self._av.width

    @property
    def height(self) -> int:
        return self._av.height

    @property
    def media_time(self) -> float:
        return self.pts / VIDEO_CLOCK_RATE

    def capture(self) -> tuple[float, str] | None:
        return self._clock.capture_unix(self.pts)

    @property
    def capture_unix(self) -> float | None:
        resolved = self.capture()
        return resolved[0] if resolved else None

    @property
    def capture_basis(self) -> str | None:
        resolved = self.capture()
        return resolved[1] if resolved else None

    @property
    def capture_ntp_ms(self) -> int | None:
        unix = self.capture_unix
        return None if unix is None else unix_to_ntp_ms(unix)

    def ndarray(self) -> np.ndarray:
        """Height x width x 3 uint8 RGB, converted on first use and then shared: treat it as read-only."""
        if self._rgb is None:
            self._rgb = self._av.to_ndarray(format="rgb24")
        return self._rgb

    def image(self):
        return self._av.to_image()


class StillFrame:
    """How long the newest frame is known to have stayed the picture on the Mac.

    The client captures on change: a frame is sent only when the screen changes, so a still screen sends no video.
    Two consecutive RTCP Sender Reports of the video stream with the same packet count mean the Mac sent no video
    between them, and if the newest frame had arrived before the earlier report did, no newer frame was sent before
    it. Then the frame still showed the screen up to the later report's sender time, less `VIDEO_SEND_LATENCY`, the
    bound assumed on capture to first packet sent (encoder and pacer). `LiveActionGate` only compares capture times
    with its boundaries (the user's release, drawings, a display switch), never with the current time, so a frame of
    a still screen counts as captured at that later time.
    """

    def __init__(self) -> None:
        self._reports: dict[int, tuple[int, float]] = {}
        self._still: tuple[int, float] | None = None

    def note_report(self, ssrc: int, packet_count: int, sender_unix: float, arrival: float, newest: "VideoFrame | None") -> None:
        previous = self._reports.get(ssrc)
        self._reports[ssrc] = (packet_count, arrival)
        if newest is None or previous is None or previous[0] != packet_count or newest.received_at >= previous[1]:
            self._still = None
            return
        self._still = (newest.seq, sender_unix - VIDEO_SEND_LATENCY)

    def shown_until(self, frame: "VideoFrame") -> tuple[float, str] | None:
        captured = frame.capture()
        still = self._still
        if captured is None or still is None or still[0] != frame.seq or still[1] <= captured[0]:
            return captured
        return still[1], BASIS_STILL


class AudioJitterBuffer(JitterBuffer):
    """aiortc's jitter buffer, with every RTP packet a whole frame, which an Opus packet is (RFC 7587 section 4.2).

    Overrides aiortc 1.17's `_remove_frames`, using its `_packets`, `_origin` and `remove`.
    """

    def _remove_frames(self, keep: int) -> list[JitterFrame]:
        count = 0
        while count < self.capacity and self._packets[(self._origin + count) % self.capacity] is not None:
            count += 1
        packets = [self._packets[(self._origin + i) % self.capacity] for i in range(max(count - keep, 0))]
        self.remove(len(packets))
        return [JitterFrame(data=p._data, timestamp=p.timestamp) for p in packets]


class VideoRecovery:
    """Retransmission requests and keyframe requests of one video receiver, beyond what aiortc does by itself.

    aiortc sends one NACK when it first sees packets missing and, after a frame has waited a second of newer media
    for them, drops it and sends one PLI. A lost NACK, a lost retransmission or a lost PLI is never repeated, and
    the macOS client's encoder sends keyframes only when asked, so the picture then stays broken. Here every missing
    packet is asked for again every `interval` (1.2 times the median time retransmissions took, within
    `NACK_INTERVAL`) up to `NACK_RETRIES` times, and after a PLI frames are held back until a keyframe arrives, with
    the PLI repeated every `KEYFRAME_RETRY` seconds until then.

    Uses aiortc 1.17's receiver internals: `_send_rtcp_nack`, `_send_rtcp_pli` and the NACK generator's `missing` set.
    """

    def __init__(self, receiver: RTCRtpReceiver, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._send_nack = receiver._send_rtcp_nack
        self._send_pli = receiver._send_rtcp_pli
        self._missing: set[int] = receiver._RTCRtpReceiver__nack_generator.missing
        receiver._send_rtcp_nack = self._nack
        receiver._send_rtcp_pli = self._pli
        self._ssrc: int | None = None
        self._asked: dict[int, tuple[float, float, int]] = {}
        self._took: deque[float] = deque(maxlen=32)
        self._pli_at = 0.0
        self.awaiting_keyframe = False
        self.held = 0
        self.nack_retries = 0
        self.keyframe_requests = 0

    @property
    def interval(self) -> float:
        low, default, high = NACK_INTERVAL
        if not self._took:
            return default
        return min(high, max(low, 1.2 * float(np.median(self._took))))

    async def _nack(self, media_ssrc: int, lost: list[int]) -> None:
        self._ssrc = media_ssrc
        now = self._clock()
        for seq in lost:
            first, _, count = self._asked.get(seq, (now, now, 0))
            self._asked[seq] = (first, now, count)
        await self._send_nack(media_ssrc, lost)

    async def _pli(self, media_ssrc: int) -> None:
        self._ssrc = media_ssrc
        self.awaiting_keyframe = True
        self._pli_at = self._clock()
        self.keyframe_requests += 1
        await self._send_pli(media_ssrc)

    def admit(self, frame: av.VideoFrame) -> bool:
        if frame.key_frame:
            self.awaiting_keyframe = False
        elif self.awaiting_keyframe:
            self.held += 1
            return False
        return True

    async def tick(self) -> None:
        now = self._clock()
        for seq in [s for s in self._asked if s not in self._missing]:
            first, _, _ = self._asked.pop(seq)
            self._took.append(now - first)
        interval = self.interval
        due = [seq for seq, (_, last, count) in self._asked.items() if count < NACK_RETRIES and now - last >= interval]
        if due and self._ssrc is not None:
            for seq in due:
                first, _, count = self._asked[seq]
                self._asked[seq] = (first, now, count + 1)
            self.nack_retries += len(due)
            await self._send_nack(self._ssrc, sorted(due))
        if self.awaiting_keyframe and self._ssrc is not None and now - self._pli_at >= KEYFRAME_RETRY:
            await self._pli(self._ssrc)

    async def run(self) -> None:
        while True:
            await asyncio.sleep(RECOVERY_TICK)
            await self.tick()


class FrameRing:
    def __init__(self, capacity: int):
        self._frames: deque[VideoFrame] = deque(maxlen=capacity)
        self._lock = threading.Lock()
        self._first = asyncio.Event()
        self.pushed = 0
        self.dropped = 0

    def push(self, frame: VideoFrame) -> None:
        with self._lock:
            if len(self._frames) == self._frames.maxlen:
                self.dropped += 1
            self._frames.append(frame)
            self.pushed += 1
        self._first.set()

    async def wait_first(self, timeout: float) -> bool:
        try:
            await asyncio.wait_for(self._first.wait(), timeout)
        except asyncio.TimeoutError:
            return False
        return True

    def latest(self) -> VideoFrame | None:
        with self._lock:
            return self._frames[-1] if self._frames else None

    def frame_at(self, capture_unix: float) -> VideoFrame | None:
        """The newest retained frame captured at or before `capture_unix` on the sender's clock.

        None when every retained frame is newer, which means the wanted frame was dropped.
        """
        with self._lock:
            frames = list(self._frames)
        for frame in reversed(frames):
            captured = frame.capture_unix
            if captured is not None and captured <= capture_unix:
                return frame
        return None

    def snapshot(self) -> list[VideoFrame]:
        with self._lock:
            return list(self._frames)


@dataclass(frozen=True)
class AudioChunk:
    samples: np.ndarray
    sample_rate: int
    start_index: int
    start_unix: float | None

    @property
    def end_index(self) -> int:
        return self.start_index + len(self.samples)

    @property
    def duration(self) -> float:
        return len(self.samples) / self.sample_rate

    def float32(self) -> np.ndarray:
        return self.samples.astype(np.float32) / 32768.0


class AudioRing:
    """Mono int16 PCM at `sample_rate`. Sample `i` was captured at `capture_unix(0) + i / sample_rate`."""

    def __init__(self, clock: RtpClock, sample_rate: int, seconds: float):
        self._clock = clock
        self.sample_rate = sample_rate
        self._buffer = np.zeros(int(sample_rate * seconds), dtype=np.int16)
        self._end = 0
        self._lock = threading.Lock()
        self._resampler: av.AudioResampler | None = None
        self._source_rate = 0
        self._next_pts: int | None = None
        self.gap_samples = 0
        self.source_format = ""

    @property
    def end_index(self) -> int:
        return self._end

    @property
    def start_index(self) -> int:
        return max(0, self._end - len(self._buffer))

    def push(self, frame: av.AudioFrame, pts: int) -> None:
        if self._resampler is None:
            self._source_rate = frame.sample_rate
            self.source_format = f"{frame.sample_rate} Hz {frame.layout.name} {frame.format.name}"
            self._resampler = av.AudioResampler(format="s16", layout="mono", rate=self.sample_rate)
        if self._next_pts is not None and pts < self._next_pts:
            return
        if self._next_pts is not None and pts > self._next_pts:
            gap = round((pts - self._next_pts) * self.sample_rate / self._source_rate)
            self.gap_samples += gap
            self._append(np.zeros(gap, dtype=np.int16))
        self._next_pts = pts + frame.samples
        for out in self._resampler.resample(frame):
            self._append(out.to_ndarray().reshape(-1))

    def _append(self, samples: np.ndarray) -> None:
        capacity = len(self._buffer)
        with self._lock:
            skipped = max(0, len(samples) - capacity)
            samples = samples[skipped:]
            self._end += skipped
            position = self._end % capacity
            first = min(len(samples), capacity - position)
            self._buffer[position:position + first] = samples[:first]
            self._buffer[:len(samples) - first] = samples[first:]
            self._end += len(samples)

    def read(self, start_index: int, end_index: int) -> AudioChunk | None:
        with self._lock:
            start = max(start_index, self.start_index)
            end = min(end_index, self._end)
            if end <= start:
                return None
            capacity = len(self._buffer)
            indices = np.arange(start, end) % capacity
            samples = self._buffer[indices]
        return AudioChunk(samples, self.sample_rate, start, self._time_of(start))

    def since(self, index: int) -> AudioChunk | None:
        return self.read(index, self._end)

    def window(self, start_unix: float, end_unix: float) -> AudioChunk | None:
        origin = self._clock.capture_unix(0)
        if origin is None:
            return None
        base = origin[0]
        return self.read(
            int(np.ceil((start_unix - base) * self.sample_rate)),
            int(np.ceil((end_unix - base) * self.sample_rate)),
        )

    def _time_of(self, index: int) -> float | None:
        origin = self._clock.capture_unix(0)
        return None if origin is None else origin[0] + index / self.sample_rate


class MediaIngest:
    def __init__(self, config: MediaConfig = MediaConfig(), wall: Callable[[], float] = time.time):
        self.config = config
        self._wall = wall
        self.video_clock = RtpClock(VIDEO_CLOCK_RATE, wall)
        self.audio_clock = RtpClock(AUDIO_CLOCK_RATE, wall)
        self.video = FrameRing(config.frame_ring)
        self.still = StillFrame()
        self.audio = AudioRing(self.audio_clock, config.audio_sample_rate, config.audio_ring_seconds)
        self.frames_decoded = {"video": 0, "audio": 0}
        self._receivers: dict[str, RTCRtpReceiver] = {}
        self.recovery: VideoRecovery | None = None
        self._tasks: list[asyncio.Task] = []
        self._byte_samples: dict[str, tuple[float, int]] = {}
        self._arrivals: deque[float] = deque(maxlen=512)
        self._first_report = asyncio.Event()
        self._started_at = time.monotonic()
        self._audio_at: float | None = None
        self.audio_received_wall: float | None = None

    def attach(self, pc: RTCPeerConnection, track) -> None:
        """`audio_prefetch`, when set, holds audio until that many packets are in instead of `AUDIO_PREFETCH` (4, about 60 ms at 20 ms
        packets): less delay, less room for reordering."""
        receiver = next(r for r in pc.getReceivers() if r.track is track)
        clock = self.video_clock if track.kind == "video" else self.audio_clock
        self._receivers[track.kind] = receiver
        self._tap_sender_reports(receiver, clock, track.kind == "video")
        if track.kind == "video":
            self.recovery = VideoRecovery(receiver)
            self._tasks.append(asyncio.ensure_future(self.recovery.run()))
        else:
            prefetch = AUDIO_PREFETCH if self.config.audio_prefetch is None else self.config.audio_prefetch
            receiver._RTCRtpReceiver__jitter_buffer = AudioJitterBuffer(capacity=AUDIO_JITTER_PACKETS, prefetch=prefetch)
        pump = self._pump_video if track.kind == "video" else self._pump_audio
        self._tasks.append(asyncio.ensure_future(pump(track, receiver)))

    def stop(self) -> None:
        for task in self._tasks:
            task.cancel()

    async def wait_ready(self) -> None:
        """Waits for the first video frame, then for a Sender Report so capture times are real.

        Both waits are bounded; commands sent after a timeout carry estimated capture times.
        """
        if not await self.video.wait_first(self.config.first_frame_timeout):
            log.warning("no video frame yet after %.1f s; the client sends frames only when its screen changes", self.config.first_frame_timeout)
            return
        if self.config.clock_sync_timeout <= 0:
            return
        try:
            await asyncio.wait_for(self._first_report.wait(), self.config.clock_sync_timeout)
        except asyncio.TimeoutError:
            log.warning("no RTCP Sender Report within %.1f s; capture times are estimates", self.config.clock_sync_timeout)

    def stamp(self, frame: VideoFrame) -> tuple[int | None, str | None]:
        """The capture time to put on a command decided from `frame`, NTP milliseconds on the Mac's clock, and its basis."""
        shown = self.still.shown_until(frame)
        return (None, None) if shown is None else (unix_to_ntp_ms(shown[0]), shown[1])

    def _tap_sender_reports(self, receiver: RTCRtpReceiver, clock: RtpClock, video: bool) -> None:
        original = receiver._handle_rtcp_packet
        retransmissions = receiver._RTCRtpReceiver__rtx_ssrc

        async def handle(packet) -> None:
            if isinstance(packet, RtcpSrPacket):
                info = packet.sender_info
                clock.note_sender_report(info.ntp_timestamp, info.rtp_timestamp)
                if video:
                    self._first_report.set()
                    if packet.ssrc not in retransmissions:
                        self.still.note_report(packet.ssrc, info.packet_count, ntp64_to_unix(info.ntp_timestamp), time.monotonic(), self.video.latest())
            await original(packet)

        receiver._handle_rtcp_packet = handle

    @staticmethod
    def _rtp_origin(receiver: RTCRtpReceiver) -> int:
        return receiver._RTCRtpReceiver__timestamp_mapper._origin

    async def _pump_video(self, track, receiver: RTCRtpReceiver) -> None:
        clock = self.video_clock
        seq = 0
        try:
            while True:
                frame = await track.recv()
                if self.recovery and not self.recovery.admit(frame):
                    continue
                now, wall = time.monotonic(), self._wall()
                clock.set_origin(self._rtp_origin(receiver))
                clock.note_arrival(frame.pts, wall)
                self.video.push(VideoFrame(seq, frame.pts, now, wall, frame, clock))
                self._arrivals.append(now)
                seq += 1
                self.frames_decoded["video"] += 1
        except MediaStreamError:
            return

    async def _pump_audio(self, track, receiver: RTCRtpReceiver) -> None:
        clock = self.audio_clock
        try:
            while True:
                frame = await track.recv()
                clock.set_origin(self._rtp_origin(receiver))
                self.audio_received_wall = self._wall()
                clock.note_arrival(frame.pts, self.audio_received_wall)
                self.audio.push(frame, frame.pts)
                self._audio_at = time.monotonic()
                self.frames_decoded["audio"] += 1
        except MediaStreamError:
            return

    def audio_gap(self) -> float | None:
        """Seconds since the last audio frame arrived; None before the first."""
        return None if self._audio_at is None else time.monotonic() - self._audio_at

    def _fps(self) -> float | None:
        recent = [t for t in self._arrivals if t >= time.monotonic() - 5]
        if len(recent) < 2 or recent[-1] == recent[0]:
            return None
        return (len(recent) - 1) / (recent[-1] - recent[0])

    async def _bitrate(self, kind: str) -> float | None:
        receiver = self._receivers.get(kind)
        if receiver is None:
            return None
        total = sum(s.bytesReceived for s in (await receiver.getStats()).values() if s.type == "inbound-rtp")
        now = time.monotonic()
        previous = self._byte_samples.get(kind, (self._started_at, 0))
        self._byte_samples[kind] = (now, total)
        elapsed = now - previous[0]
        return (total - previous[1]) * 8 / elapsed if elapsed > 0 else None

    async def stats(self) -> dict[str, Any]:
        latest = self.video.latest()
        offset = self.video_clock.offset_estimate()
        capture = latest.capture() if latest else None
        return {
            "video": {
                "width": latest.width if latest else None,
                "height": latest.height if latest else None,
                "fps": self._fps(),
                "bitrate_bps": await self._bitrate("video"),
                "decoded": self.frames_decoded["video"],
                "dropped_from_ring": self.video.dropped,
                "capture_basis": capture[1] if capture else None,
                "latest_age_s": (time.monotonic() - latest.received_at) if latest else None,
                "held_until_keyframe": self.recovery.held if self.recovery else 0,
                "keyframe_requests": self.recovery.keyframe_requests if self.recovery else 0,
                "nack_retries": self.recovery.nack_retries if self.recovery else 0,
            },
            "audio": {
                "source": self.audio.source_format or None,
                "output_rate": self.audio.sample_rate,
                "bitrate_bps": await self._bitrate("audio"),
                "decoded": self.frames_decoded["audio"],
                "buffered_s": (self.audio.end_index - self.audio.start_index) / self.audio.sample_rate,
                "gap_s": self.audio.gap_samples / self.audio.sample_rate,
            },
            "clock": {
                "sender_reports": {"video": self.video_clock.reports, "audio": self.audio_clock.reports},
                "client_minus_server_ms": None if offset is None else round(offset * 1000, 1),
                "basis": BASIS_SENDER_REPORT if self.video_clock.has_report else "estimate",
            },
        }
