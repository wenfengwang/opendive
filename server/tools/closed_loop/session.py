"""One closed-loop episode: the virtual desktop as WebRTC video, the spoken task as audio, the sd engine and a backend deciding
commands, and a client that applies them to the desktop, answers them, and keeps the logs the grader needs."""

import asyncio
import fractions
import json
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import av
import numpy as np
from aiohttp.test_utils import TestServer
from aiortc import MediaStreamTrack
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parents[2] / "tests"))
sys.path.insert(0, str(Path(__file__).parents[1]))
import scene
from sd_server.app import CONFIG, SESSIONS, SIGNALING_PATH, create_app
from sd_server.engine import EngineConfig
from sd_server.media import MediaConfig
from sd_server.model.prompt import SYSTEM_PROMPT
from sd_server.model.qwen_turn import PATIENCE
from sd_server.simclient import SimClient
from swift_port import LiveActionGate, capture_unix

from .desktop import Desktop
from .executor import CLICK_DELAY_MS, SETTLE_SECONDS, Executor
from .grade import Logged, grade, obs_at
from .policy import make_backend, prompt_text
from .tasks import EDITOR_RECTS, EditorApp, FilesApp, Obs, Task, WebApp, icon_box, screen_rects
from .world import Snapshot, World, WorldClock

SID = "dev"
ACTING = ("computer.click", "computer.text", "computer.type", "computer.press", "computer.hotkey", "computer.scroll", "computer.drag", "computer.release")


@dataclass
class Config:
    backend: str = "qwen"
    unit_seconds: float = 0.25
    silence_units: int = 2
    temperature: float = 0.2
    lead: float = 4.0
    freeze: bool = False
    tempo: float = 1.0
    gate: str = "boundary"
    render_margin: float = 0.05
    quiet: float = 3.0
    no_response: float = 10.0
    max_after_speech: float = 25.0
    prompt: str = "prompt_wait.txt"
    cursor: bool = True
    reminder: bool = False
    turn: str = "silence"
    stop: str = "none"
    turn_seconds: float = 0.25
    turn_patience: float | None = PATIENCE
    scripted: dict[str, float] = field(default_factory=dict)
    cascade: dict[str, Any] = field(default_factory=dict)
    prompt_extra: str = ""
    click_delay_ms: int = CLICK_DELAY_MS
    settle_seconds: float = SETTLE_SECONDS
    result_frame_wait: float = EngineConfig.result_frame_wait
    track_lead: float | None = None
    audio_prefetch: int | None = None
    result_batch_wait: float = EngineConfig.result_batch_wait


class FreshnessGate:
    """The macOS client's gate, plus the rule the sd server's `client_action_freshness` asks of a client: once a command has been
    applied, a command decided from a frame captured before that, in an earlier decision, is dropped, because the screen it was
    decided from no longer exists. Commands of one decision share a frame and all run. Modes: `boundary` (both rules), `swift` (the
    macOS gate alone), `off`."""

    def __init__(self, mode: str, render_margin: float):
        self.mode, self.margin = mode, render_margin
        self.inner = LiveActionGate()
        self.changed_at: float | None = None
        self.frame_key: int | None = None

    def admit(self, command_id: str, captured: float | None, command: dict[str, Any], frame_key: int | None) -> str | None:
        if self.mode == "off" and command_id not in self.inner.cancelled:
            return None
        verdict = self.inner.admit(command_id, captured, command["type"] == "computer.click")
        if verdict is None and self.mode == "boundary" and command["type"] in ACTING and captured is not None and self.changed_at is not None:
            if captured < self.changed_at and frame_key != self.frame_key:
                verdict = "staleFrame"
        return verdict

    def applied(self, command: dict[str, Any], finished: float, frame_key: int | None) -> None:
        if command["type"] in ACTING:
            self.changed_at = finished + self.margin
            self.frame_key = frame_key


class ScreenTrack(MediaStreamTrack):
    kind = "video"

    def __init__(self, desktop: Desktop, executor: Executor, fps: int = 15, cursor: bool = True):
        super().__init__()
        self.desktop, self.executor, self.fps, self.cursor = desktop, executor, fps, cursor
        self.count = 0
        self.captured: list[float] = []
        self._start: float | None = None

    def _frame(self) -> np.ndarray:
        array = self.desktop.grab()
        if not self.cursor:
            return np.ascontiguousarray(array)
        image = Image.fromarray(array)
        x, y = self.executor.pointer.x, self.executor.pointer.y
        ImageDraw.Draw(image).polygon([(x, y), (x, y + 17), (x + 4, y + 13), (x + 8, y + 20), (x + 10, y + 19), (x + 6, y + 12), (x + 12, y + 12)], fill="white", outline="black")
        return np.asarray(image)

    async def recv(self) -> av.VideoFrame:
        if self._start is None:
            self._start = time.monotonic()
        delay = self._start + self.count / self.fps - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        self.captured.append(time.time())
        frame = av.VideoFrame.from_ndarray(self._frame(), format="rgb24")
        frame.pts, frame.time_base = round((time.monotonic() - self._start) * 90_000), fractions.Fraction(1, 90_000)
        self.count += 1
        return frame


class SpeechTrack(MediaStreamTrack):
    kind = "audio"

    def __init__(self, speech: np.ndarray, lead: float):
        super().__init__()
        self.wave = np.concatenate([np.zeros(int(lead * 48_000), np.float32), np.repeat(speech, 3), np.zeros(48_000 * 2, np.float32)])
        self.lead, self.seconds = lead, len(speech) / 16_000
        self.started: float | None = None
        self._samples = 0
        self._start: float | None = None

    @property
    def speech_end(self) -> float | None:
        return None if self.started is None else self.started + self.lead + self.seconds

    def say(self, speech: np.ndarray) -> tuple[float, float]:
        """Speaks `speech` from the next audio frame on; returns its wall-clock start and end."""
        at = self._samples
        self.wave = np.concatenate([self.wave[:at], np.zeros(max(0, at - len(self.wave)), np.float32), np.repeat(speech, 3), np.zeros(48_000 * 2, np.float32)])
        start = (self.started or time.time()) + at / 48_000
        return start, start + len(speech) / 16_000

    async def recv(self) -> av.AudioFrame:
        if self._start is None:
            self._start = time.monotonic()
            self.started = time.time()
        delay = self._start + self._samples / 48_000 - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        chunk = np.pad(self.wave[self._samples:self._samples + 960], (0, max(0, 960 - len(self.wave[self._samples:self._samples + 960]))))
        pcm = (np.clip(chunk, -1, 1) * 32767).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(np.stack([pcm, pcm], axis=1).reshape(1, -1), format="s16", layout="stereo")
        frame.sample_rate = 48_000
        frame.pts, frame.time_base = self._samples, fractions.Fraction(1, 48_000)
        self._samples += 960
        return frame


def to_obs(snap: Snapshot | None, app: WebApp | EditorApp | FilesApp) -> Obs | None:
    if snap is None:
        return None
    if isinstance(app, EditorApp):
        rects = EDITOR_RECTS
    elif isinstance(app, FilesApp):
        shown = app.listing(snap.state["title"])
        rects = {f"icon:{name}": icon_box(i) for i, name in enumerate(shown)}
        if snap.state["target"] in shown:
            rects["icon"] = icon_box(shown.index(snap.state["target"]))
    else:
        rects = screen_rects(snap.rects, snap.geom)
    return Obs(snap.state, rects, snap.t, snap.vt)


class AppObserver(threading.Thread):
    """Polls the state of a desktop application that has no page to report it, and records a snapshot whenever it changes."""

    def __init__(self, world: World, read):
        super().__init__(daemon=True)
        self.world, self.read = world, read
        self.stop = threading.Event()

    def run(self) -> None:
        last = None
        while not self.stop.is_set():
            state = self.read()
            if state != last:
                self.world.record(SID, Snapshot(time.time(), 0.0, state, {}, {}))
                last = state
            time.sleep(0.1)


class Context:
    def __init__(self, desktop: Desktop, clips: dict[str, np.ndarray]):
        self.desktop, self.clips = desktop, clips
        self.world = World()
        self.executor = Executor(desktop.env, desktop.size)
        self.backend = None
        self.native = None
        self.server: TestServer | None = None
        self.prompt = SYSTEM_PROMPT

    async def start(self) -> None:
        self.world.start()
        self.server = TestServer(create_app(token="cl", backend=lambda: self.backend, system_prompt=self.prompt, engine=EngineConfig(unit_seconds=0.25),
                                            media=MediaConfig(first_frame_timeout=10, clock_sync_timeout=3)))
        await self.server.start_server()

    async def stop(self) -> None:
        if self.server:
            await self.server.close()
        self.world.stop()
        self.desktop.close_grabber()


def clip_for(ctx: Context, task: Task) -> np.ndarray:
    return ctx.clips[task.utterance]


def setup_app(ctx: Context, task: Task, clock: WorldClock, workdir: Path) -> AppObserver | None:
    d = ctx.desktop
    d.kill_apps()
    ctx.world.new_episode(SID, clock)
    subprocess.run(["xdotool", "mousemove", "640", "360"], env=d.env, check=False)
    ctx.executor.pointer.x, ctx.executor.pointer.y = 640, 360
    app = task.app
    if isinstance(app, WebApp):
        d.launch_chrome(f"http://127.0.0.1:{ctx.world.port}/static/{app.page}?{app.query}")
        end = time.time() + 25
        while time.time() < end:
            snap = ctx.world.latest(SID)
            if snap and snap.geom.get("iw", 0) >= 1200 and snap.geom.get("ih", 0) >= 600:
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("page did not load")
        time.sleep(0.8)
        return None
    if isinstance(app, FilesApp):
        root = workdir / "fm"
        for name in app.folders:
            (root / name).mkdir(parents=True)
        for name, children in app.tree:
            for child in children:
                (root / name / child).mkdir(parents=True)
        for name in app.files:
            (root / name).touch()
        d.launch_files(root)
        if not d.wait_window("fm", 20):
            raise RuntimeError("file manager did not start")
        d.maximize("fm")
        known = {"fm", *app.folders, *(c for _, children in app.tree for c in children)}

        def read_files() -> dict:
            titles = d.windows()
            title = next((t for t in titles if t in known), "")
            steps = ("fm",) + app.path
            target = steps[steps.index(title) + 1] if title in steps[:-1] else ""
            return {"title": title, "target": target, "root": sorted(e.name for e in root.iterdir()), "dialogs": sorted(t for t in titles if t and t not in known)}

        observer = AppObserver(ctx.world, read_files)
    else:
        path = workdir / "note.txt"
        path.write_text(app.content)
        d.launch_mousepad(path)
        if not d.wait_window("Mousepad", 20):
            raise RuntimeError("editor did not start")
        d.maximize("Mousepad")
        observer = AppObserver(ctx.world, lambda: {"content": path.read_text() if path.exists() else "", "modified": "*" in d.window_titles()})
    time.sleep(1.0)
    observer.start()
    time.sleep(0.4)
    return observer


async def run_episode(ctx: Context, task: Task, cfg: Config, rep: int, workdir: Path) -> dict[str, Any]:
    clock = WorldClock(origin=time.time() + 3600, rate=cfg.tempo)
    loop = asyncio.get_running_loop()
    observer = await loop.run_in_executor(None, setup_app, ctx, task, clock, workdir)
    observe = lambda: to_obs(ctx.world.latest(SID), task.app)
    ctx.executor.click_delay_ms, ctx.executor.settle_seconds = cfg.click_delay_ms, cfg.settle_seconds
    if cfg.backend == "native":
        ctx.native.start(ctx)
    else:
        ctx.prompt = (prompt_text(cfg.prompt) if cfg.prompt else SYSTEM_PROMPT) + cfg.prompt_extra
        options = {"cascade": cfg.cascade} if cfg.backend == "cascade" else cfg.scripted
        ctx.backend = make_backend(cfg.backend, silence_units=cfg.silence_units, temperature=cfg.temperature, pause=clock.pause, resume=clock.resume,
                                   freeze=cfg.freeze, reminder=cfg.reminder, turn=cfg.turn, stop=cfg.stop, turn_seconds=cfg.turn_seconds, turn_patience=cfg.turn_patience, task=task, observe=observe, seed=rep, **options)
        ctx.server.app[CONFIG]["system_prompt"] = ctx.prompt
        ctx.server.app[CONFIG]["engine"] = EngineConfig(unit_seconds=cfg.unit_seconds, result_frame_wait=cfg.result_frame_wait, result_batch_wait=cfg.result_batch_wait,
                                                        track_lead=cfg.track_lead)
    ctx.server.app[CONFIG]["media"] = MediaConfig(first_frame_timeout=10, clock_sync_timeout=3, audio_prefetch=cfg.audio_prefetch)

    speech = clip_for(ctx, task)
    video, audio = ScreenTrack(ctx.desktop, ctx.executor, cursor=cfg.cursor), SpeechTrack(speech, cfg.lead)

    async def provider(_: bool) -> str:
        return "cl"

    client = SimClient(str(ctx.server.make_url(SIGNALING_PATH)), provider, video=video, audio=audio, auto_results=False)
    gate = FreshnessGate(cfg.gate, cfg.render_margin)
    queue: asyncio.Queue[str] = asyncio.Queue()
    queued: dict[str, tuple[dict[str, Any], float]] = {}
    cancel_receipts: dict[str, tuple[float, bool]] = {}

    def on_message(raw: str | bytes) -> None:
        event = json.loads(raw)
        if event.get("type") == "computer.commands":
            now = time.time()
            for update in event["updates"]:
                if update["op"] == "ready" and (cid := update["command_id"]) not in queued:
                    if cfg.backend == "native":
                        ctx.native.received.setdefault(cid, now)
                    queued[cid] = update, now
                    queue.put_nowait(cid)
            cancelled = {u["command_id"] for u in event["updates"] if u["op"] == "cancelled"}
            if cfg.backend == "native":
                for cid in cancelled & ctx.native.received.keys():
                    cancel_receipts.setdefault(cid, (now, cid in queued))
            gate.inner.cancelled.update(cancelled & queued.keys())

    client.channel.on("message", on_message)
    session_id = await client.connect()
    for _ in range(200):
        if audio.started is not None:
            break
        await asyncio.sleep(0.01)
    speech_end = audio.speech_end
    clock.set_origin(speech_end)
    commands: list[Logged] = []
    state = {"last_activity": time.time(), "finish": None, "busy": False}
    said: list[str] = []

    async def apply() -> None:
        while True:
            cid = await queue.get()
            update, received = queued.pop(cid)
            state["busy"], state["last_activity"] = True, max(state["last_activity"], time.time())
            command = update["command"]
            captured = capture_unix(update)
            frame_key = update.get("input_video_capture_ntp_ms")
            verdict = gate.admit(cid, captured, command, frame_key)
            log = Logged(cid, command, captured, received, time.time(), None, verdict, "", None)
            commands.append(log)
            if verdict == "cancelledByService":
                log.started, log.status, log.code = None, "skipped", "cancelled"
            elif verdict:
                log.status, log.code = "skipped", "stale_context"
            else:
                done = await ctx.executor.run(command)
                log.started, log.finished, log.status, log.code = done.started, done.finished, done.status, done.code
                gate.applied(command, done.finished, frame_key)
                if command["type"] == "computer.finish":
                    state["finish"] = done.finished
                if command["type"] == "computer.label":
                    said.append(command.get("text", ""))
                    ctx.world.annotate(SID, said=list(said))
            result = {"command_id": cid, "status": log.status}
            if log.code:
                result["code"] = log.code
            client.send_results(result)
            state["busy"], state["last_activity"] = False, max(state["last_activity"], time.time())

    worker = asyncio.create_task(apply())
    hard_end = speech_end + cfg.max_after_speech
    pending = list(task.cues())
    spoken: list[dict[str, float]] = []
    while True:
        await asyncio.sleep(0.1)
        now = time.time()
        if pending and now > (spoken[-1]["end"] if spoken else speech_end + task.cue_delay):
            seen = observe()
            text, when = pending[0]
            if seen is not None and (when is None or when(seen)):
                start, end = audio.say(ctx.clips[text])
                pending.pop(0)
                spoken.append({"start": start, "end": end})
                ctx.world.annotate(SID, cue=len(spoken))
                heard = max(end, now + end - start)
                hard_end = max(hard_end, heard + cfg.max_after_speech)
                state["last_activity"] = heard
        if now >= hard_end:
            break
        if commands and queue.empty() and not state["busy"] and now - state["last_activity"] >= cfg.quiet and now > speech_end + 2:
            break
        if not commands and now >= speech_end + cfg.no_response:
            break
    await asyncio.sleep(0.4)
    ended = time.time()
    worker.cancel()
    final = observe()
    history = [(s.t, to_obs(s, task.app)) for s in ctx.world.history.get(SID, [])]
    session = ctx.server.app[SESSIONS][session_id]
    timings = [t.__dict__ for t in session.engine.timings if t.emitted or not t.listened]
    skipped_units = session.engine.skipped_units
    tracked = list(session.engine.tracked)
    trace = list(ctx.backend.trace)
    for entry in trace:
        if entry.get("kind") in ("stop", "vet"):
            seen = [o for t, o in history if t <= entry["t"] and o is not None]
            entry["done_at_t"] = bool(seen) and bool(task.done(seen[-1]))
    frames = video.count
    sent = list(video.captured)
    try:
        await client.close()
        if cfg.backend == "native":
            await ctx.native.finish(session, commands, cancel_receipts=cancel_receipts)
    finally:
        if observer:
            observer.stop.set()
        ctx.desktop.kill_apps()

    done_at = next((t for t, o in history if t >= speech_end and o is not None and task.done(o)), None)
    result = grade(task, commands, history, speech_end, ended)
    ready = len(commands)
    return {
        "task": task.id, "spec": task.spec, "lang": task.lang, "tier": task.tier, "rep": rep, "utterance": task.utterance,
        "config": {k: v for k, v in cfg.__dict__.items()}, "success": bool(final is not None and task.done(final)),
        "done_after_speech_s": None if done_at is None else done_at - speech_end, "duration_after_speech_s": ended - speech_end,
        "n_commands": ready,
        "n_dropped": sum(c.gate is not None for c in commands), "skipped_units": skipped_units, "frames_sent": frames,
        "pause_total_s": sum(b - a for a, b in clock.pause_log), "model_calls": trace,
        "commands": [{"id": c.command_id, "command": c.command, "captured": c.captured, "received": c.received, "started": c.started, "finished": c.finished,
                      "gate": c.gate, "status": c.status, "code": c.code, "grade": c.grade, "target": c.target,
                      "capture_error_ms": None if c.captured is None or not sent else min(abs(c.captured - t) for t in sent) * 1000, "reason": c.reason, "slow": c.slow, "repeat": c.repeat, "age_ms": c.age_ms}
                     for c in commands],
        "speech_end": speech_end, "cue": spoken[0] if spoken else None, "cues": spoken, "grade": result, "tracked": tracked, "unit_timings": [{k: t[k] for k in ("index", "prefill_ms", "first_text_ms", "generate_ms", "behind", "text", "early")} for t in timings if t["text"] or t["generate_ms"] > 50],
        "final_state": None if final is None else {k: v for k, v in final.state.items() if k != "clicks"},
        "history": [[t, o.vt, o.state, o.rects] for t, o in history if o is not None],
    }
