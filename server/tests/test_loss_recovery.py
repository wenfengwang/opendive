import asyncio
import types

import pytest

import av

from sd_server import media
from sd_server.media import NACK_RETRIES, VideoRecovery
from sd_server.simclient import NumberedVideoTrack, read_frame_number

from conftest import TOKEN


class FakeReceiver:
    def __init__(self):
        self.nacks: list[list[int]] = []
        self.plis = 0
        setattr(self, "_RTCRtpReceiver__nack_generator", types.SimpleNamespace(missing=set()))

    @property
    def missing(self) -> set[int]:
        return getattr(self, "_RTCRtpReceiver__nack_generator").missing

    async def _send_rtcp_nack(self, ssrc, lost):
        self.nacks.append(list(lost))

    async def _send_rtcp_pli(self, ssrc):
        self.plis += 1


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def frame(key: bool) -> av.VideoFrame:
    f = av.VideoFrame(16, 16, "yuv420p")
    f.key_frame = key
    return f


async def test_missing_packets_are_asked_for_again_until_they_arrive_or_the_retries_run_out():
    receiver, clock = FakeReceiver(), Clock()
    recovery = VideoRecovery(receiver, clock)
    receiver.missing.update({10, 11})
    await receiver._send_rtcp_nack(1, [10, 11])
    assert receiver.nacks == [[10, 11]]
    await recovery.tick()
    assert len(receiver.nacks) == 1
    clock.now += recovery.interval
    await recovery.tick()
    assert receiver.nacks[-1] == [10, 11]
    receiver.missing.discard(10)
    for _ in range(NACK_RETRIES + 3):
        clock.now += 1.0
        await recovery.tick()
    assert [n for n in receiver.nacks[2:]] == [[11]] * (NACK_RETRIES - 1)
    assert recovery.nack_retries == 2 + NACK_RETRIES - 1


async def test_the_retry_interval_follows_how_long_retransmissions_take():
    receiver, clock = FakeReceiver(), Clock()
    recovery = VideoRecovery(receiver, clock)
    for seq in range(5):
        receiver.missing.add(seq)
        await receiver._send_rtcp_nack(1, [seq])
        clock.now += 0.1
        receiver.missing.discard(seq)
        await recovery.tick()
    assert abs(recovery.interval - 0.12) < 1e-9


async def test_after_a_picture_loss_frames_wait_for_a_keyframe_which_is_asked_for_again():
    receiver, clock = FakeReceiver(), Clock()
    recovery = VideoRecovery(receiver, clock)
    assert recovery.admit(frame(False))
    await receiver._send_rtcp_pli(1)
    assert receiver.plis == 1 and recovery.awaiting_keyframe
    assert not recovery.admit(frame(False))
    clock.now += media.KEYFRAME_RETRY + 0.01
    await recovery.tick()
    assert receiver.plis == 2
    assert recovery.admit(frame(True)) and recovery.admit(frame(False))
    clock.now += 10
    await recovery.tick()
    assert receiver.plis == 2 and recovery.held == 1


async def test_a_lost_frame_never_shows_an_older_picture(serve, clients):
    """Every packet of one frame, retransmissions included, is dropped on its way into the server."""
    running = await serve(token=TOKEN, script=lambda: [])
    video = NumberedVideoTrack(640, 360, 15)
    client = clients(running.url, video=video)
    session = running.sessions[await client.connect()]
    for _ in range(100):
        if session.media.recovery:
            break
        await asyncio.sleep(0.05)
    receiver = next(r for r in session._pc.getReceivers() if r.track and r.track.kind == "video")
    handle = receiver._handle_rtp_packet
    seen: list[int] = []
    lost: dict[str, int] = {}

    async def lossy(packet, arrival_time_ms):
        if packet.timestamp not in seen and packet.payload_type in receiver_payloads(receiver):
            seen.append(packet.timestamp)
        if len(seen) >= 20 and "timestamp" not in lost:
            lost["timestamp"] = seen[19]
        if packet.timestamp == lost.get("timestamp"):
            return
        await handle(packet, arrival_time_ms)

    receiver._handle_rtp_packet = lossy
    shown: list[int] = []
    push = session.media.video.push

    def record(f) -> None:
        shown.append(read_frame_number(f.ndarray()))
        push(f)

    session.media.video.push = record
    for _ in range(200):
        if session.media.recovery.keyframe_requests and len(shown) > 40:
            break
        await asyncio.sleep(0.05)
    assert session.media.recovery.keyframe_requests >= 1
    assert shown == sorted(set(shown)), "a frame number repeated or went back"
    assert shown[-1] > 30


def receiver_payloads(receiver) -> set[int]:
    return {c.payloadType for c in getattr(receiver, "_RTCRtpReceiver__codecs").values() if c.mimeType.lower() != "video/rtx"}


async def test_a_lost_command_is_sent_again_after_a_fraction_of_a_second(serve, clients):
    from aiortc.rtcsctptransport import DataChunk

    running = await serve(token=TOKEN, script=lambda: [])
    client = clients(running.url)
    session = running.sessions[await client.connect()]
    await client.wait_for(lambda events: any(e["type"] == "session.created" for e in events))
    sctp = session._pc.sctp
    send = sctp._send_chunk
    dropped: list[float] = []

    async def lossy(chunk):
        if isinstance(chunk, DataChunk) and b"lost_one" in chunk.user_data and not dropped:
            dropped.append(asyncio.get_running_loop().time())
            return
        await send(chunk)

    sctp._send_chunk = lossy
    await session._emit({"type": "computer.commands", "updates": [{"op": "ready", "command_id": "lost_one", "command": {"type": "computer.sleep", "ms": 0.0}}]})
    await client.wait_for(lambda events: any(e["type"] == "computer.commands" for e in events), 5)
    took = asyncio.get_running_loop().time() - dropped[0]
    assert took < 0.7


@pytest.mark.parametrize("lost", [{10}, {10, 11}, {10, 12}, set(range(10, 25))])
def test_a_lost_audio_packet_costs_only_itself_and_holds_back_at_most_the_buffer_behind_it(lost):
    from aiortc.rtp import RtpPacket

    from sd_server.media import AUDIO_JITTER_PACKETS, AUDIO_PREFETCH, AudioJitterBuffer

    buffer = AudioJitterBuffer(capacity=AUDIO_JITTER_PACKETS, prefetch=AUDIO_PREFETCH)
    released: list[tuple[int, int]] = []
    for seq in range(60):
        if seq in lost:
            continue
        packet = RtpPacket(payload_type=111, sequence_number=seq, timestamp=seq * 960)
        packet._data = b"x"
        _, frames = buffer.add(packet)
        released += [(f.timestamp // 960, seq) for f in frames]
    waited = {frame: arrival - frame for frame, arrival in released}
    assert [f for f, _ in released] == sorted(set(range(60 - AUDIO_PREFETCH + 1)) - lost)
    assert max(w for f, w in waited.items() if f > max(lost)) <= AUDIO_JITTER_PACKETS
    assert waited[5] == AUDIO_PREFETCH - 1


async def test_the_audio_receiver_uses_the_shorter_buffer(serve, clients):
    from sd_server.media import AUDIO_JITTER_PACKETS

    running = await serve(token=TOKEN, script=lambda: [])
    session = running.sessions[await clients(running.url).connect()]
    receiver = next(r for r in session._pc.getReceivers() if r.track and r.track.kind == "audio")
    assert getattr(receiver, "_RTCRtpReceiver__jitter_buffer").capacity == AUDIO_JITTER_PACKETS
