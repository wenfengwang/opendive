"""End-to-end smoke test on a GPU machine: a simulated client streams a rendered page and synthetic speech over
WebRTC to a server running MiniCPM-o, and the commands that come back are timed and checked.

    python smoke.py MODEL_DIR REPORT.json --utterance "click the blue Submit button" [--seconds 14] [--lead 1]
"""

import argparse
import asyncio
import fractions
import json
import random
import sys
import time
from pathlib import Path

import av
import numpy as np
from aiohttp.test_utils import TestServer
from aiortc import MediaStreamTrack

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1] / "tests"))
import scene
from gpu_peers import GpuPeers
from sd_server.app import SIGNALING_PATH, SESSIONS, create_app
from sd_server.engine import EngineConfig
from sd_server.media import MediaConfig
from sd_server.model.minicpm import MiniCPMBackend
from sd_server.model.prompt import GROUNDED_PROMPT, SYSTEM_PROMPT
from sd_server.simclient import SimClient
from swift_port import LiveActionGate, capture_unix


class PageVideoTrack(MediaStreamTrack):
    kind = "video"

    def __init__(self, image, fps: int = 15):
        super().__init__()
        self.array = np.asarray(image.convert("RGB"))
        self.fps = fps
        self.count = 0
        self.captured: list[float] = []
        self._start: float | None = None

    async def recv(self) -> av.VideoFrame:
        if self._start is None:
            self._start = time.monotonic()
        delay = self._start + self.count / self.fps - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        self.captured.append(time.time())
        frame = av.VideoFrame.from_ndarray(self.array, format="rgb24")
        frame.pts, frame.time_base = round((time.monotonic() - self._start) * 90_000), fractions.Fraction(1, 90_000)
        self.count += 1
        return frame


class TimelineAudio(MediaStreamTrack):
    """48 kHz stereo audio that plays silence except where speech has been put into its buffer."""

    kind = "audio"

    def __init__(self, seconds: int = 700):
        super().__init__()
        self.buffer = np.zeros(seconds * 48_000, np.float32)
        self.samples = 0
        self.started: float | None = None
        self._start: float | None = None
        self.speech_at: float | None = None
        self.speech_until: float | None = None

    @property
    def position(self) -> float:
        return self.samples / 48_000

    @property
    def speech_start(self) -> float | None:
        return None if self.started is None or self.speech_at is None else self.started + self.speech_at

    @property
    def speech_end(self) -> float | None:
        return None if self.started is None or self.speech_until is None else self.started + self.speech_until

    def put(self, speech: np.ndarray, at: float) -> float:
        """Writes 16 kHz speech to start `at` seconds into the stream and returns when it ends."""
        wave = np.repeat(speech, 3)
        start = int(at * 48_000)
        self.buffer[start:start + len(wave)] = wave[:len(self.buffer) - start]
        self.speech_at, self.speech_until = at, at + len(speech) / 16_000
        return self.speech_until

    async def recv(self):
        import av
        import fractions

        if self._start is None:
            self._start = time.monotonic()
            self.started = time.time()
        delay = self._start + self.samples / 48_000 - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        chunk = self.buffer[self.samples:self.samples + 960]
        chunk = np.pad(chunk, (0, 960 - len(chunk)))
        pcm = (np.clip(chunk, -1, 1) * 32767).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(np.stack([pcm, pcm], axis=1).reshape(1, -1), format="s16", layout="stereo")
        frame.sample_rate = 48_000
        frame.pts, frame.time_base = self.samples, fractions.Fraction(1, 48_000)
        self.samples += 960
        return frame


def jittered(buttons: list, seed: int | None) -> list:
    if seed is None:
        return buttons
    rng = random.Random(seed)
    moved = []
    for b in buttons:
        dx, dy = rng.randint(-60, 60), rng.randint(-50, 50)
        moved.append(scene.Button(b.label, (b.box[0] + dx, b.box[1] + dy, b.box[2] + dx, b.box[3] + dy), b.fill, b.text_fill))
    return moved


async def run(args, backend=None, grounder=None) -> dict:
    width, height = args.width, args.height
    buttons = scene.LAYOUTS[args.layout](width, height)
    if args.layout == "small" and width == 1280:
        buttons = [scene.Button(b.label, (b.box[0], b.box[1], b.box[0] + 110, b.box[1] + 44), b.fill) for b in buttons]
    buttons = jittered(buttons, getattr(args, "seed", None))
    image = scene.render_page(width, height, buttons)
    target = next((b for b in buttons if b.label.lower() == (args.target or "").lower()), None)
    speech = scene.speak(args.utterance, voice=args.voice) if args.utterance else np.zeros(0, np.float32)
    backend = backend or MiniCPMBackend(args.model, lora=getattr(args, "lora", None))
    peers = GpuPeers().start()
    prompt = GROUNDED_PROMPT if grounder else SYSTEM_PROMPT
    server = TestServer(create_app(
        token="smoke", backend=lambda: backend, grounder=(lambda: grounder) if grounder else None, system_prompt=prompt, engine=EngineConfig(unit_seconds=args.unit_seconds),
        media=MediaConfig(first_frame_timeout=10, clock_sync_timeout=3),
    ))
    await server.start_server()
    video, audio = PageVideoTrack(image), TimelineAudio()
    received: list[tuple[float, dict]] = []

    async def provider(_: bool) -> str:
        return "smoke"

    client = SimClient(str(server.make_url(SIGNALING_PATH)), provider, video=video, audio=audio)
    connect_started = time.time()
    session = server.app[SESSIONS]
    session_id = await client.connect()
    connected = time.time()
    session = session[session_id]
    seen = 0
    while session.engine is None or len(session.engine.timings) < 2:
        await asyncio.sleep(0.05)
    audio.put(speech, audio.position + args.lead)
    deadline = time.monotonic() + args.seconds
    interrupt_at = None if args.interrupt_after is None else time.monotonic() + args.interrupt_after
    interrupted_at = None
    while time.monotonic() < deadline:
        await asyncio.sleep(0.05)
        if interrupt_at and time.monotonic() >= interrupt_at:
            interrupt_at = None
            interrupted_at = time.time()
            client.send("audio_clear")
        while seen < len(client.events):
            received.append((time.time(), client.events[seen]))
            seen += 1

    updates = [(at, u) for at, e in received if e["type"] == "computer.commands" for u in e["updates"]]
    ready = [(at, u) for at, u in updates if u["op"] == "ready"]
    gate = LiveActionGate()
    admitted = []
    for at, u in ready:
        captured = capture_unix(u)
        verdict = gate.admit(u["command_id"], captured, u["command"]["type"] in ("computer.click",))
        at_pixel = u["command"].get("at")
        inside = None if not (target and at_pixel) else target.box[0] <= at_pixel[0] <= target.box[2] and target.box[1] <= at_pixel[1] <= target.box[3]
        admitted.append({"hit_target": inside, "target_box": target.box if target else None,
            "command_id": u["command_id"], "command": u["command"], "received_at": at - audio.started,
            "frame_age_ms": None if captured is None else (at - captured) * 1000,
            "capture_ntp_ms": u.get("input_video_capture_ntp_ms"), "gate": verdict or "admitted",
            "capture_error_ms": None if captured is None else min(abs(captured - sent) for sent in video.captured) * 1000,
        })
    timings = [t.__dict__ for t in session.engine.timings]
    report = {
        "utterance": args.utterance, "size": [width, height], "unit_seconds": args.unit_seconds,
        "connect_ms": (connected - connect_started) * 1000,
        "speech_start_s": audio.speech_at, "speech_end_s": audio.speech_until,
        "first_ready_after_speech_end_ms": None if not ready else (ready[0][0] - audio.speech_end) * 1000,
        "first_update_after_speech_start_ms": None if not updates else (updates[0][0] - audio.speech_start) * 1000,
        "commands": admitted, "timings": timings, "skipped_units": session.engine.skipped_units,
        "rejected_lines": session.engine.parser.rejected,
        "interrupted_at_s": None if interrupted_at is None else interrupted_at - audio.started,
        "grounding": session.engine.grounding, "grounded": grounder is not None, "trace": backend.trace, "frames_sent": video.count, "command_frames": session.log.command_frames,
        "events": [e for _, e in received if e["type"] != "computer.commands"],
        "gpu_peers": peers.stop(), "mem_gb": backend._torch.cuda.max_memory_allocated() / 2**30 if hasattr(backend, "_torch") else None,
    }
    await client.close()
    await server.close()
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("report")
    parser.add_argument("--utterance", default="Please click the blue Submit button.")
    parser.add_argument("--seconds", type=float, default=14, help="seconds to watch after the speech starts")
    parser.add_argument("--lead", type=float, default=1.0, help="seconds between the engine running and the speech starting")
    parser.add_argument("--unit-seconds", type=float, default=1.0)
    parser.add_argument("--layout", choices=list(scene.LAYOUTS), default="default")
    parser.add_argument("--target", help="label of the button a click should land in")
    parser.add_argument("--voice", default="en-us")
    parser.add_argument("--interrupt-after", type=float, help="seconds after connecting at which the client sends audio_clear")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--seed", type=int, help="jitter the button positions with this seed")
    parser.add_argument("--grounder-url", help="grounding server (sd_server.grounding.serve): the model writes descriptions and that server finds them")
    parser.add_argument("--lora", help="PEFT adapter directory merged into the MiniCPM language model")
    args = parser.parse_args()
    grounder = None
    if args.grounder_url:
        from sd_server.grounding.remote import RemoteGrounder

        grounder = RemoteGrounder(args.grounder_url)
    report = asyncio.run(run(args, grounder=grounder))
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    print(json.dumps({k: report[k] for k in ("utterance", "connect_ms", "first_ready_after_speech_end_ms", "skipped_units", "mem_gb")}))
    for c in report["commands"]:
        print(c["command_id"], c["command"], f"recv@{c['received_at']:.2f}s", f"frame_age={c['frame_age_ms']:.0f}ms", c["gate"], "hit" if c["hit_target"] else ("miss" if c["hit_target"] is False else ""))
    for t in report["timings"]:
        print(f"unit {t['index']} rms={t['audio_rms']:.3f} prefill={t['prefill_ms']:.0f} gen={t['generate_ms']:.0f} behind={t['behind']*1000:.0f}ms listen={t['listened']} {t['text']!r}")


if __name__ == "__main__":
    main()
