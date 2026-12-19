import asyncio
import gzip
import hashlib
import io
import json
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from closed_loop.desktop import Desktop
from closed_loop.executor import Executor
from closed_loop.tasks import Obs, screen_rects
from closed_loop.world import World, WorldClock
from sd_server.feedback import describe, format_results
from sd_server.model.commandlang import CommandParser
from sd_server.protocol import CommandResult

from .episode import RATE, WAIT, dump, parse, parse_ready, replay, require, rows, write
from .focus_pairs import FocusScene
from .isolation import Excluded
from .script import SCREEN, Script
from .sound import microphone


class Browser:
    def __init__(self, display):
        self.desktop = Desktop(display)
        self.world = World()

    def __enter__(self):
        self.world.start()
        try:
            self.desktop.start()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.desktop.close_grabber()
        self.desktop.stop()
        self.world.stop()

    async def open(self, scene):
        d = self.desktop
        d.kill_apps()
        self.executor = Executor(d.env)
        self.sid = str(scene.seed)
        self.clock = WorldClock(1, wall=lambda: 0)
        self.clock.pause()
        self.world.new_episode(self.sid, self.clock)
        subprocess.run(["xdotool", "mouseup", "1", "mousemove", "640", "360"], env=d.env, check=True)
        app = scene.task.app
        d.launch_chrome(f"--app=http://127.0.0.1:{self.world.port}/static/{app.page}?sid={self.sid}&{app.query}")
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            s = self.world.latest(self.sid)
            if s and s.geom.get("iw", 0) >= 1200 and s.geom.get("ih", 0) >= 600 and (s.state.get("ready") or s.state.get("os")):
                await asyncio.sleep(0.45)
                return
            await asyncio.sleep(0.1)
        raise RuntimeError("training page did not become ready")

    def reset(self):
        self.desktop.kill_apps()
        self.world.history.pop(self.sid, None)
        self.world.overlay.pop(self.sid, None)
        self.world.clocks.pop(self.sid, None)

    async def observe(self, now, end_request):
        if now >= end_request:
            self.clock.set_origin((end_request - now) / RATE)
            await asyncio.sleep(0.12)
        for _ in range(5):
            s = self.world.latest(self.sid)
            image = self.desktop.grab()
            if s is self.world.latest(self.sid):
                return Obs(s.state, screen_rects(s.rects, s.geom), now / RATE, s.vt), image.tobytes()
            await asyncio.sleep(0.03)
        raise Excluded("unstable snapshot")

    async def execute(self, cmd):
        result = await self.executor.run(cmd)
        if result.status != "succeeded":
            raise Excluded("failed desktop command")


def model_command(parser, target, boundary):
    update = parse_ready(target, SCREEN, parser)
    if "text" in update["command"]:
        boundary.text(update["command"]["text"])
    return update


def feedback(update, now, n):
    """Success arrives one simulated step later, not after measured execution time."""
    result = CommandResult(update["command_id"], "succeeded", None)
    return dict(t=(now + n) / RATE, text=format_results([(result, describe(update["command"]))]))


def events(script, arrivals, checks):
    require(checks.keys() == script.lengths.keys() and all(c["passed"] is True for c in checks.values()), "unchecked speech")
    return dict(success=True, label_source="script+rules", utterances=script.utterances, goals=script.goals,
                takeover=script.takeover, arrivals=arrivals, lengths=script.lengths, speech_checks=checks)


def png(raw):
    out = io.BytesIO()
    Image.frombytes("RGB", tuple(SCREEN), raw).save(out, "PNG", compress_level=2)
    return out.getvalue()


def digest(data):
    return hashlib.sha256(data).hexdigest()


class FrameDelivery:
    """During a screen stall retain the last delivered (pixels, controls) pair, then take the newest capture only."""

    def __init__(self, gap):
        self.gap = gap
        self.first = None
        self.captured = []
        self.frames = []

    def receive(self, script, tick, obs, fingerprint):
        if fingerprint is not None:
            self.captured.append([tick, fingerprint])
            self.snapshot = obs
        if script.actions and self.first is None:
            self.first = tick - 1
        if self.first is None or tick >= self.first + self.gap:
            newest = self.captured[-1][1]
            if not self.frames or self.frames[-1][1] != newest:
                self.frames.append([tick * script.n / RATE, newest])
                self.obs = self.snapshot
        return self.obs


def audit(root, trace, scene, clips, boundary, seconds, counts=None):
    meta = json.loads((root / "meta.json").read_text())
    require(meta == scene.metadata(seconds), "metadata mismatch")
    boundary.page(scene.task.id, scene.task.app.page)
    for line in scene.lines.values():
        boundary.voice(line.voice)
        boundary.text(line.text)
    with gzip.open(trace, "rt") as f:
        record = json.load(f)
    frames = list(rows(root / "frames.jsonl"))
    require(record["frames"] == [[r["t"], digest((root / r["path"]).read_bytes())] for r in frames], "wrong frame")
    changes = {i: Obs(**o) for i, o in record["states"]}
    script = Script(scene, {k: len(c) for k, c in clips.tracks.items()}, seconds)
    parser = CommandParser()
    obs = changes[0]
    if scene.frame_gap:
        captured = dict(record["captured"])
        require(captured.get(0), "missing initial capture")
        delivery = FrameDelivery(scene.frame_gap)
        delivery.receive(script, 0, obs, captured[0])
    script.begin(obs)
    arrivals = []
    audio = bytearray()
    success = False
    previous_frame = None
    for i, (view, target) in enumerate(replay(root)):
        require(not success, "steps after terminal state")
        now = (i + 1) * script.n
        obs = changes.get(i + 1, obs)
        visible = obs
        if scene.frame_gap:
            visible = delivery.receive(script, i + 1, obs, captured.get(i + 1))
        if isinstance(scene, FocusScene) and (view.frame != previous_frame or i + 1 in changes):
            with Image.open(view.frame) as frame:
                scene.check(obs, frame.convert("RGB").tobytes(), initial=not script.actions)
            previous_frame = view.frame
        require(script.step(i, visible) == target, "policy mismatch")
        if target != WAIT:
            update = model_command(parser, target, boundary)
            arrivals.append(feedback(update, now, script.n))
        success = script.success(now)
        if counts is not None:
            kind = "wait" if target == WAIT else "say" if target.startswith("say ") else "command"
            counts[kind] += 1
            power = np.mean(np.square(np.frombuffer(view.pcm16, "<i2").astype(np.float64) / 32768))
            counts["quiet_" + kind] += int(power <= 1e-5)
            speaking = any(u["t0"] < now / RATE and u["t1"] > (now - script.n) / RATE for u in script.utterances)
            counts["speech_" + kind] += int(speaking)
        audio.extend(view.pcm16)
    require(success, "checker did not pass")
    if scene.frame_gap:
        require(delivery.captured == record["captured"] and delivery.frames == record["frames"], "frame delivery mismatch")
    require(json.loads((root / "episode.json").read_text()) == events(script, arrivals, clips.checks), "event mismatch")
    require(microphone(script, clips.tracks, now) == audio, "microphone mismatch")
    return i + 1


async def record(driver, scene, clips, boundary, seconds, out: Path):
    meta = scene.metadata(seconds)
    script = Script(scene, {k: len(c) for k, c in clips.tracks.items()}, seconds)
    parser = CommandParser()
    require(script.n % 16 == 0, "record at whole milliseconds")
    images, targets, arrivals, states = [], [], [], []
    if scene.frame_gap:
        delivery = FrameDelivery(scene.frame_gap)
    if isinstance(scene, FocusScene):
        await scene.prepare(driver, script.end_request)
    previous = None
    last_obs = None
    for tick in range(180 * RATE // script.n + 1):
        now = tick * script.n
        obs, raw = await driver.observe(now, script.end_request)
        if isinstance(scene, FocusScene):
            scene.check(obs, raw, initial=not script.actions)
        fingerprint = None
        if raw != previous:
            image = png(raw)
            if scene.frame_gap:
                fingerprint = digest(image)
            else:
                images.append((now // 16, image))
            previous = raw
        if not last_obs or obs.state != last_obs.state or obs.rects != last_obs.rects:
            states.append((tick, vars(obs)))
            last_obs = obs
        if scene.frame_gap:
            obs = delivery.receive(script, tick, obs, fingerprint)
            if len(images) < len(delivery.frames):
                images.append((now // 16, image))
        if not tick:
            script.begin(obs)
            continue
        before = len(script.takeover)
        target = script.step(tick - 1, obs)
        targets.append(target)
        if len(script.takeover) > before:
            await driver.execute(parse(script.takeover[-1]["target"], SCREEN))
        elif target != WAIT:
            update = model_command(parser, target, boundary)
            await driver.execute(update["command"])
            arrivals.append(feedback(update, now, script.n))
        if script.success(now):
            break
        if len(arrivals) > 80:
            raise Excluded("command budget")
    else:
        raise Excluded("episode timeout")
    data = out / meta["split"] / meta["id"]
    trace = out / "private" / (meta["id"] + ".json.gz")
    data.parent.mkdir(parents=True, exist_ok=True)
    trace.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=trace.parent) as tmp:
        stage = Path(tmp) / meta["id"]
        proof = Path(tmp) / trace.name
        evidence = dict(states=states, frames=[[ms / 1000, digest(p)] for ms, p in images])
        if scene.frame_gap:
            evidence["captured"] = delivery.captured
        with gzip.open(proof, "wt", compresslevel=3) as f:
            f.write(dump(evidence))
        write(stage, meta, events(script, arrivals, clips.checks), microphone(script, clips.tracks, now), images, targets)
        steps = audit(stage, proof, scene, clips, boundary, seconds)
        proof.replace(trace)
        stage.rename(data)
    return steps
