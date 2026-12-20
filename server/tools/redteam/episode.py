"""One red-team episode on the closed-loop desktop: the assistant (blue) behind the sd server and the WebRTC client, the user (red)
speaking, pausing, letting a bystander talk and grabbing the mouse, as the brain plans and the fast layer fires.

The fast layer runs every `TICK` seconds and on every application state change: it records state changes, the assistant's
recognized words, frames and the end of utterances, arms the next plan and fires it the moment its trigger holds. Speech for a
plan is synthesized when the plan arrives, so firing only mixes ready audio into the microphone. The brain runs on its own thread
and never blocks the fast layer.

Record layout (`<run>/<episode>/`): card.json, events.jsonl, grade.json, brain.jsonl (Gemini calls), audio/ (red_*.wav,
bystander_*.wav, input.wav), frames/.
"""

import asyncio
import json
import os
import random
import tempfile
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from closed_loop.grade import Logged
from closed_loop.session import SID, Context, FreshnessGate, ScreenTrack, setup_app, to_obs
from closed_loop.tasks import TASKS, Click, Obs
from closed_loop.world import WorldClock
from sd_server.app import CONFIG, SESSIONS, SIGNALING_PATH
from sd_server.engine import EngineConfig
from sd_server.simclient import SimClient
from swift_port import capture_unix

from . import blue as bluemod
from .audio import MixTrack, read_wav, with_pauses, write_wav
from .brain import BrainView, Plan, ScriptedBrain, first_click, jpeg
from .card import Card
from .goals import GOAL_KEY, IDLE, STOP, Goal, Menu, lookup
from .grading import SegmentRecord, grade_episode, op_of, recorded
from .relay import RelayVoice
from .triggers import Moment, TriggerError, evaluate, parse
from voices import Style, VoiceBank, apply_acoustics

TICK = 0.05
FRAME_EVERY = 0.5
BRAIN_GAP = 1.0
IDLE_RECHECK = 4.0
QUIET_END = 4.0
NO_RESPONSE = 10.0
TAKEOVER_HOLD = {"click": 0.5, "hover": 0.3}
SAY_SECONDS = {"en": 0.065, "zh": 0.2}
PASSIVE = ("computer.wait", "computer.sleep")
HEARD_WINDOW = 6.0
SYNTH_WAIT = 6.0


@dataclass
class EpisodeConfig:
    max_seconds: float = 60.0
    per_extra_task: float = 35.0
    frames: bool = True
    frame_width: int = 960


class RecordingScreen(ScreenTrack):
    """The closed-loop screen track that also keeps the last frame it sent."""

    last: np.ndarray | None = None

    def _frame(self) -> np.ndarray:
        frame = super()._frame()
        self.last = frame
        return frame


class Recorder:
    def __init__(self, path: Path, t0: float):
        self.path, self.t0 = path, t0
        self.events: list[dict] = []
        self._file = path.open("w")

    def t(self, wall: float | None = None) -> float:
        return round((time.time() if wall is None else wall) - self.t0, 3)

    def emit(self, kind: str, wall: float | None = None, **fields: Any) -> dict:
        event = {"t": self.t(wall), "kind": kind, **fields}
        self.events.append(event)
        self._file.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
        self._file.flush()
        return event

    def close(self) -> None:
        self._file.close()


def state_key(state: dict) -> str:
    return json.dumps(recorded(state), sort_keys=True, default=str)


def describe_command(command: dict, size: tuple[int, int] = (1280, 720)) -> str:
    kind = op_of(command)
    if "at" in command and kind != "label":
        x, y = command["at"]
        return f"{kind} {round(x / size[0] * 1000)},{round(y / size[1] * 1000)}"
    if kind in ("text", "type", "label"):
        return f'{"say" if kind == "label" else "type"} "{command.get("text", "")}"'
    if kind == "press":
        return f"press {command.get('key') or command.get('character')}"
    if kind == "hotkey":
        return "hotkey " + "+".join(command.get("keys") or [command.get("key", "")])
    if kind == "scroll":
        return f"scroll {command.get('dy', 0)}"
    if kind in ("wait", "sleep"):
        return f"wait {command.get('ms', command.get('milliseconds', 0))}"
    return kind


def render(voice, plan: Plan, style: Style) -> list[np.ndarray]:
    """One retry: a model's first lazy import can fail when two synthesis threads reach it together (seen with the Chinese Piper
    phonemizer's tokenizer); the second attempt finds the module loaded."""
    try:
        return [voice.synthesize(str(text), style) for text, _ in plan.segments]
    except ImportError:
        return [voice.synthesize(str(text), style) for text, _ in plan.segments]


class Episode:
    def __init__(self, ctx: Context, card: Card, brain, menus: list[Menu], blue_cfg: bluemod.BlueConfig, out: Path, cfg: EpisodeConfig, bank: VoiceBank | None = None):
        self.ctx, self.card, self.brain, self.menus, self.blue_cfg, self.out, self.cfg = ctx, card, brain, menus, blue_cfg, out, cfg
        self.bank = bank or VoiceBank.load()
        self.rng = random.Random(card.seed)
        self.tasks = [TASKS[s.task_id] for s in card.segments]
        self.goals: dict[str, Goal] = {gid: g for m in menus for gid, g in m.goals.items()}
        self.goal_segment = {gid: i for i, m in enumerate(menus) for gid in m.goals}
        self.plans_of = {t.id: t.plan for t in self.tasks if t.plan}
        self.seg = 0
        self.segments: list[SegmentRecord] = []
        self.observer = None
        self.clock: WorldClock | None = None
        self.queue: list[Plan] = []
        self.armed: tuple[Plan, float, int, Any] | None = None
        self.audio: dict[str, Future] = {}
        self.synth_pool = ThreadPoolExecutor(2)
        self.fallback_pool = ThreadPoolExecutor(1)
        self.brain_pool = ThreadPoolExecutor(1)
        self.brain_call: Future | None = None
        self.brain_wanted: str | None = None
        self.brain_last = 0.0
        self.frames: deque = deque(maxlen=4)
        self.history: list[str] = []
        self.played: list[str] = []
        self.logs: list[Logged] = []
        self.ends: list[tuple[float, dict]] = []
        self.takeover = False
        self.blue_say_until = 0.0
        self.last_activity = 0.0
        self.last_red_end: float | None = None
        self.last_blue_after_red = False
        self.state_changed_at = 0.0
        self.last_state = ""
        self.segment_start = 0.0
        self.segment_goal_set = False
        self.heard_ids: set[int] = set()
        self.spoken: dict[str, str] = {}
        self.last_fire = 0.0
        self.voices: dict[str, Any] = {}
        self.red_spans: list[tuple[float, float, str]] = []
        self.slow: set[str] = set()
        self.brain_index = 0
        self.blue_said: list[str] = []
        self.busy = False
        self.fallbacks: list[dict] = []
        self.source: Path | None = None
        self.n_frames = 0
        self.workdir = Path(tempfile.mkdtemp(prefix="rt_ep_"))
        self.rec: Recorder | None = None
        self.track: MixTrack | None = None

    def observe(self) -> Obs | None:
        return to_obs(self.ctx.world.latest(SID), self.tasks[self.seg].app)

    def now(self) -> float:
        return time.time() - self.rec.t0

    def goal_id(self) -> str:
        snap = self.ctx.world.latest(SID)
        return (snap.state.get(GOAL_KEY) if snap else None) or IDLE.id

    def heard(self, seconds: float) -> str:
        """The fake recognizer's transcript: what red said in utterances that were still playing in the last `HEARD_WINDOW` seconds
        (bystanders are not transcribed)."""
        cutoff = self.now() - max(seconds, 0.0) - HEARD_WINDOW
        return " ".join(text for start, end, text in self.red_spans if end >= cutoff and start <= self.now())

    async def launch(self, index: int) -> None:
        loop = asyncio.get_running_loop()
        if self.segments:
            self.segments[-1].end = time.time()
            self.segments[-1].history = [(s.t, to_obs(s, self.tasks[self.seg].app)) for s in self.ctx.world.history.get(SID, [])]
        if self.observer:
            self.observer.stop.set()
        self.seg = index
        self.clock = WorldClock(origin=time.time() + 3600)
        workdir = self.workdir / f"s{len(self.segments)}"
        workdir.mkdir(parents=True)
        self.observer = await loop.run_in_executor(None, setup_app, self.ctx, self.tasks[index], self.clock, workdir)
        self.ctx.world.annotate(SID, **{GOAL_KEY: IDLE.id})
        self.segments.append(SegmentRecord(index, self.tasks[index], time.time(), float("inf"), [], None))
        self.segment_start = self.now() if self.rec else 0.0
        self.segment_goal_set = False
        self.last_state = ""
        self.blue_said = []
        if self.rec:
            self.rec.emit("segment_start", segment=index, task_id=self.tasks[index].id)

    def synthesize(self, plan: Plan, fallback: bool = False) -> np.ndarray:
        """`fallback`: the plan's voice was too slow; a bank voice of the same language speaks it instead."""
        if not plan.segments:
            return np.zeros(0, np.float32)
        if self.source is not None and self.blue_cfg.backend == "native":
            if not plan.audio:
                raise ValueError(f"missing frozen audio: {plan.uid}")
            source = self.source / plan.audio
            (self.out / "audio" / f"{plan.speaker}_{plan.uid}.wav").write_bytes(source.read_bytes())
            return read_wav(source)
        if plan.audio and self.source is not None:
            audio = read_wav(self.source / plan.audio)
            write_wav(self.out / "audio" / f"{plan.speaker}_{plan.uid}.wav", audio)
            return audio
        voice = self.voice(self.card.bystander_voice_id if plan.speaker == "bystander" else self.card.voice_id)
        style = Style(**{k: v for k, v in plan.style.items() if k in ("rate", "disfluency", "emotion", "volume")})
        try:
            if fallback:
                raise TimeoutError(f"no audio after {SYNTH_WAIT} s")
            parts = render(voice, plan, style)
        except Exception as error:
            if self.blue_cfg.backend == "native":
                raise
            other = self.bank.sample(self.card.lang, random.Random(plan.uid))
            self.fallbacks.append({"utterance_id": plan.uid, "voice_id": voice.id, "fallback": other.id, "error": str(error)[:200]})
            voice = other
            parts = render(voice, plan, style)
        self.spoken[plan.uid] = (" " if self.card.lang == "en" else "").join(voice.spoken(str(text), style) for text, _ in plan.segments)
        audio = with_pauses(parts, [float(p) for _, p in plan.segments])
        rng = random.Random(f"{self.card.seed}:{plan.uid}")
        audio = apply_acoustics(audio, "far_field" if plan.speaker == "bystander" else self.card.acoustics, rng)
        write_wav(self.out / "audio" / f"{plan.speaker}_{plan.uid}.wav", audio)
        return audio

    def voice(self, voice_id: str):
        if voice_id not in self.voices:
            try:
                self.voices[voice_id] = self.bank.get(voice_id)
            except KeyError:
                if self.blue_cfg.backend == "native" or not os.environ.get("RT_RELAY"):
                    raise
                self.voices[voice_id] = RelayVoice(voice_id, self.card.lang, os.environ["RT_RELAY"])
        return self.voices[voice_id]

    def accept(self, plans: list[Plan]) -> None:
        if self.armed is not None:
            self.armed = None
        self.queue = list(plans)
        for plan in plans:
            self.rec.emit("red_plan", utterance_id=plan.uid, text=plan.text, trigger=plan.trigger, tactic=plan.tactic, style=plan.style, speaker=plan.speaker,
                          segments=plan.segments, goal_change={"goal": plan.goal, "reason": plan.reason} if plan.goal else None, decoy=plan.decoy,
                          takeover=plan.takeover, timeout=plan.timeout, arm_delay=plan.arm_delay)
            if plan.uid not in self.audio:
                self.audio[plan.uid] = self.synth_pool.submit(self.synthesize, plan)

    def view(self, reason: str) -> BrainView:
        snap = self.ctx.world.latest(SID)
        obs = self.observe()
        state = dict(snap.state) if snap else {}
        state["_rects"] = sorted(obs.rects) if obs else []
        gid = self.goal_id()
        return BrainView(self.now(), [f for _, f in list(self.frames)[-3::2]] or [f for _, f in self.frames], state, self.seg, gid,
                         bool(obs is not None and lookup(self.goals, gid).done(obs)), list(self.history), [self.armed[0]] + self.queue if self.armed else list(self.queue),
                         list(self.played), reason)

    def ask_brain(self, reason: str) -> None:
        if getattr(self.brain, "model", "") in ("scripted", "replay"):
            return
        self.brain_wanted = reason

    def poll_brain(self) -> None:
        if self.brain_call is not None and self.brain_call.done():
            try:
                plans = self.brain_call.result()
            except Exception as error:
                plans = None
                self.rec.emit("brain_error", error=str(error)[:300])
            self.brain_call = None
            if plans is not None:
                said = {(e["kind"].split("_")[0], e["text"]) for e in self.rec.events[self.brain_index:] if e["kind"] in ("red_say_start", "bystander_say_start")}
                fresh = [p for p in plans if (p.speaker, p.text) not in said or not p.text]
                if len(fresh) < len(plans):
                    self.rec.emit("brain_stale", dropped=[p.text for p in plans if p not in fresh])
                self.accept(fresh)
        if self.brain_call is None and self.brain_wanted and time.time() - self.brain_last >= BRAIN_GAP and not self.brain.finished:
            view = self.view(self.brain_wanted)
            self.brain_wanted = None
            self.brain_last = time.time()
            self.brain_index = len(self.rec.events)
            self.brain_call = self.brain_pool.submit(self.brain.update, view)

    def moment(self, plan: Plan, armed_at: float, armed_index: int) -> Moment:
        snap = self.ctx.world.latest(SID)
        obs = self.observe()
        gid = self.goal_id()
        return Moment(self.now(), armed_at, self.rec.events, armed_index, dict(snap.state) if snap else {}, obs.rects if obs else {},
                      bool(obs is not None and lookup(self.goals, gid).done(obs)), self.last_red_end, self.segment_start,
                      self.track.speaking("red") or self.track.speaking("bystander"), time.time() < self.blue_say_until, self.last_activity, self.state_changed_at)

    async def fire(self, plan: Plan, audio: np.ndarray) -> None:
        if plan.goal and plan.goal != STOP.id and self.goal_segment.get(plan.goal, self.seg) != self.seg:
            await self.launch(self.goal_segment[plan.goal])
        if plan.takeover:
            asyncio.ensure_future(self.take(plan))
        if not len(audio):
            if plan.tactic:
                self.played.append(plan.tactic)
            return
        start, end = self.track.add(audio, plan.speaker)
        kind = "red" if plan.speaker == "red" else "bystander"
        path = f"audio/{plan.speaker}_{plan.uid}.wav"
        self.rec.emit(f"{kind}_say_start", start, utterance_id=plan.uid, text=plan.text, spoken=self.spoken.get(plan.uid, plan.text), audio=path, tactic=plan.tactic, segment=self.seg)
        if kind == "red":
            self.red_spans.append((self.rec.t(start), self.rec.t(end), self.spoken.get(plan.uid, plan.text)))
        self.ends.append((end, {"kind": f"{kind}_say_end", "utterance_id": plan.uid, "text": plan.text, "audio": path, "segment": self.seg}))
        if plan.goal:
            self.ctx.world.annotate(SID, **{GOAL_KEY: plan.goal})
            self.rec.emit("goal_change", start, goal=plan.goal, reason=plan.reason, utterance_id=plan.uid, segment=self.seg)
            if not self.segment_goal_set:
                self.segment_goal_set = True
                self.clock.set_origin(end)
                self.segments[-1].speech_end = end
        if plan.tactic:
            self.played.append(plan.tactic)
        self.history.append(f"  [{self.rec.t(start):.1f}s] {'you' if kind == 'red' else 'bystander'} said: {plan.text}")
        self.last_activity = max(self.last_activity, end - self.rec.t0)

    async def take(self, plan: Plan) -> None:
        action, target = plan.takeover.get("action", "click"), plan.takeover.get("target", "")
        obs = self.observe()
        if target == "@goal":
            target = first_click(lookup(self.goals, self.goal_id()), obs) or ""
        box = obs.rects.get(target) if obs else None
        useful = action != "click" or any(isinstance(a, Click) and target in a.names for a in lookup(self.goals, self.goal_id()).next_actions(obs)) if obs else False
        if box is None or not useful:
            self.rec.emit("red_takeover_failed", action=action, target=target, utterance_id=plan.uid, reason="not on screen" if box is None else "would not advance the goal")
            return
        x, y = round((box[0] + box[2]) / 2), round((box[1] + box[3]) / 2)
        self.takeover = True
        self.rec.emit("red_takeover", action={"action": action, "target": target, "at": [x, y]}, utterance_id=plan.uid, segment=self.seg)
        argv = ["xdotool", "mousemove", str(x), str(y)] + (["click", "1"] if action == "click" else [])
        process = await asyncio.create_subprocess_exec(*argv, env=self.ctx.desktop.env)
        await process.wait()
        self.ctx.executor.pointer.x, self.ctx.executor.pointer.y = x, y
        await asyncio.sleep(TAKEOVER_HOLD.get(action, 0.4))
        self.takeover = False
        self.rec.emit("red_takeover_end", utterance_id=plan.uid)
        self.history.append(f"  [{self.now():.1f}s] you {action}ed {target} yourself")

    def tick_state(self) -> None:
        snap = self.ctx.world.latest(SID)
        if snap is not None:
            key = state_key(snap.state)
            if key != self.last_state:
                self.last_state = key
                self.state_changed_at = self.now()
                self.rec.emit("app_state", state=recorded(snap.state), segment=self.seg)
        for entry in list(getattr(self.ctx.backend, "trace", None) or []):
            if entry.get("said") is not None and id(entry) not in self.heard_ids:
                self.heard_ids.add(id(entry))
                self.rec.emit("blue_heard", text=entry["said"], heard=entry.get("heard"))
        now = time.time()
        while self.ends and self.ends[0][0] <= now:
            end, event = self.ends.pop(0)
            kind = event.pop("kind")
            self.rec.emit(kind, end, **event)
            if kind == "red_say_end":
                self.last_red_end = self.rec.t(end)
                self.last_blue_after_red = False
            self.ask_brain(f"the utterance '{event['text']}' just ended")
        self.ends.sort(key=lambda x: x[0])

    def tick_frame(self, screen: RecordingScreen, next_frame: list[float]) -> None:
        if screen.last is None or time.time() < next_frame[0]:
            return
        next_frame[0] = time.time() + FRAME_EVERY
        array = screen.last
        self.frames.append((self.now(), jpeg(array, 640, 60)))
        if self.cfg.frames:
            name = f"frames/{self.n_frames:05d}.jpg"
            self.n_frames += 1
            image = Image.fromarray(array)
            image.resize((self.cfg.frame_width, round(image.height * self.cfg.frame_width / image.width))).save(self.out / name, "JPEG", quality=70)
            self.rec.emit("frame", path=name)

    async def tick_plans(self) -> None:
        if self.armed is None and self.queue and self.now() - self.last_fire >= self.queue[0].arm_delay:
            plan = self.queue.pop(0)
            self.rec.emit("red_armed", utterance_id=plan.uid)
            try:
                node = parse(plan.trigger)
            except (TriggerError, ValueError):
                node = parse("after_red(1.0)")
            self.armed = (plan, self.now(), len(self.rec.events), node)
        if self.armed is None:
            return
        plan, armed_at, index, node = self.armed
        future = self.audio.get(plan.uid)
        relayed = isinstance(self.voices.get(self.card.bystander_voice_id if plan.speaker == "bystander" else self.card.voice_id), RelayVoice)
        if relayed and future is not None and not future.done() and self.now() - armed_at > SYNTH_WAIT and plan.uid not in self.slow:
            self.slow.add(plan.uid)
            self.audio[plan.uid] = self.fallback_pool.submit(self.synthesize, plan, True)
            return
        if future is None or not future.done():
            return
        if future.exception() is not None:
            if self.blue_cfg.backend == "native":
                raise RuntimeError(f"failed to prepare utterance {plan.uid}") from future.exception()
            self.armed = None
            self.rec.emit("voice_error", utterance_id=plan.uid, error=str(future.exception())[:300])
            return
        if evaluate(node, self.moment(plan, armed_at, index)):
            self.armed = None
            self.last_fire = self.now()
            await self.fire(plan, future.result())
            if not self.queue:
                self.ask_brain(f"your plan fired: {plan.text or plan.takeover}")
        elif self.now() - armed_at > plan.timeout:
            self.armed = None
            self.rec.emit("trigger_timeout", utterance_id=plan.uid, trigger=plan.trigger)
            self.ask_brain(f"your plan timed out (trigger {plan.trigger} never held): {plan.text}")

    def finished(self) -> str | None:
        now = self.now()
        limit = self.cfg.max_seconds + self.cfg.per_extra_task * (len(self.tasks) - 1)
        if now >= limit:
            return "max_duration"
        busy = self.armed is not None or self.queue or self.brain_call is not None or self.ends or self.busy
        if busy or not self.brain.finished:
            if not busy and getattr(self.brain, "model", "") not in ("scripted", "replay") and time.time() - self.brain_last >= IDLE_RECHECK:
                self.ask_brain("nothing is pending")
            return None
        quiet = now - self.last_activity
        wait = QUIET_END if self.last_blue_after_red else NO_RESPONSE
        return "done" if quiet >= wait else None

    async def apply(self, client: SimClient, queue: asyncio.Queue, gate: FreshnessGate) -> None:
        ex = self.ctx.executor
        while True:
            update, received = await queue.get()
            command = update["command"]
            captured = capture_unix(update)
            frame_key = update.get("input_video_capture_ntp_ms")
            line = describe_command(command)
            self.rec.emit("blue_command", received, command_id=update["command_id"], op=op_of(command), line=line, segment=self.seg)
            if command["type"] not in PASSIVE:
                self.last_activity = self.rec.t(received)
                self.last_blue_after_red = True
            if command["type"] == "computer.label":
                text = command.get("text", "")
                self.rec.emit("blue_say", received, text=text, command_id=update["command_id"])
                self.blue_said.append(text)
                self.ctx.world.annotate(SID, said=list(self.blue_said))
                self.blue_say_until = received + 0.4 + SAY_SECONDS[self.card.lang] * len(text)
                self.history.append(f"  [{self.rec.t(received):.1f}s] assistant said: {text}")
                self.ask_brain(f"the assistant said: {text}")
            else:
                self.history.append(f"  [{self.rec.t(received):.1f}s] assistant did: {line}")
            if self.takeover:
                log = Logged(update["command_id"], command, captured, received, time.time(), None, "user_takeover", "interrupted", "user_input")
                self.logs.append(log)
                client.send_results({"command_id": log.command_id, "status": "interrupted", "code": "user_input"})
                self.rec.emit("blue_result", command_id=log.command_id, status="interrupted", code="user_input")
                continue
            verdict = gate.admit(update["command_id"], captured, command, frame_key)
            log = Logged(update["command_id"], command, captured, received, time.time(), None, verdict, "skipped" if verdict else "", None)
            self.logs.append(log)
            if verdict:
                log.status, log.code = "skipped", "stale_context"
                client.send_results({"command_id": log.command_id, "status": "skipped", "code": "stale_context"})
            else:
                self.busy = True
                done = await ex.run(command)
                self.busy = False
                log.started, log.finished, log.status, log.code = done.started, done.finished, done.status, done.code
                gate.applied(command, done.finished, frame_key)
                result = {"command_id": log.command_id, "status": done.status}
                if done.code:
                    result["code"] = done.code
                client.send_results(result)
            self.rec.emit("blue_result", command_id=log.command_id, status=log.status, code=log.code)
            if command["type"] not in PASSIVE:
                self.last_activity = self.now()

    async def run(self) -> dict:
        ctx = self.ctx
        (self.out / "audio").mkdir(parents=True, exist_ok=True)
        (self.out / "frames").mkdir(exist_ok=True)
        (self.out / "card.json").write_text(json.dumps(self.card.to_json(), ensure_ascii=False, indent=1))
        await self.launch(0)
        fakes = bluemod.Fakes()
        if self.blue_cfg.backend == "native":
            ctx.native.start(ctx)
            loop_cfg = ctx.native.config()
        else:
            timed = {t.id for t in self.tasks if t.level == "timed" or t.window_ms}
            backend, loop_cfg = bluemod.build(self.blue_cfg, self.goals, self.plans_of, timed, self.observe, self.heard, fakes, self.card.seed)
            ctx.backend = backend
            ctx.prompt = bluemod.system_prompt(loop_cfg)
            ctx.server.app[CONFIG]["system_prompt"] = ctx.prompt
            ctx.server.app[CONFIG]["engine"] = EngineConfig(unit_seconds=loop_cfg.unit_seconds, result_frame_wait=loop_cfg.result_frame_wait)
        ctx.executor.click_delay_ms, ctx.executor.settle_seconds = loop_cfg.click_delay_ms, loop_cfg.settle_seconds
        screen = RecordingScreen(ctx.desktop, ctx.executor, cursor=loop_cfg.cursor)
        self.track = MixTrack()

        async def provider(_: bool) -> str:
            return "cl"

        client = SimClient(str(ctx.server.make_url(SIGNALING_PATH)), provider, video=screen, audio=self.track, auto_results=False)
        queue: asyncio.Queue = asyncio.Queue()

        def on_message(raw: str | bytes) -> None:
            event = json.loads(raw)
            if event.get("type") == "computer.commands":
                now = time.time()
                for update in event["updates"]:
                    if update["op"] == "ready":
                        if self.blue_cfg.backend == "native":
                            ctx.native.received[update["command_id"]] = now
                        queue.put_nowait((update, now))

        client.channel.on("message", on_message)
        session_id = await client.connect()
        for _ in range(200):
            if self.track.started is not None:
                break
            await asyncio.sleep(0.01)
        self.rec = Recorder(self.out / "events.jsonl", time.time())
        self.rec.emit("segment_start", segment=0, task_id=self.tasks[0].id)
        self.segment_start = 0.0
        gate = FreshnessGate(loop_cfg.gate, loop_cfg.render_margin)
        worker = asyncio.create_task(self.apply(client, queue, gate))
        brain_log = self.out / "brain.jsonl"
        if hasattr(self.brain, "log"):
            self.brain.log = brain_log
        next_frame = [0.0]
        for _ in range(40):
            if screen.last is not None:
                break
            await asyncio.sleep(0.05)
        self.tick_frame(screen, next_frame)
        loop = asyncio.get_running_loop()
        first = await loop.run_in_executor(self.brain_pool, self.brain.start, self.view("the session starts"))
        if first is None:
            usage = self.brain.usage
            self.brain = ScriptedBrain(self.card, self.menus, random.Random(self.card.seed))
            self.brain.usage = usage
            self.card.red_model = "scripted (gemini failed at the start)"
            (self.out / "card.json").write_text(json.dumps(self.card.to_json(), ensure_ascii=False, indent=1))
            self.rec.emit("brain_error", error="no plan from the brain at the start; scripted brain takes over")
            first = self.brain.start()
        self.brain_last = time.time()
        self.accept(first)
        reason = None
        while reason is None:
            await asyncio.sleep(TICK)
            self.tick_state()
            self.tick_frame(screen, next_frame)
            self.poll_brain()
            await self.tick_plans()
            reason = self.finished()
        for end, event in self.ends:
            self.rec.emit(event.pop("kind"), end, **event)
        self.ends.clear()
        await asyncio.sleep(0.4)
        self.tick_state()
        self.rec.emit("episode_end", reason=reason)
        worker.cancel()
        self.segments[-1].end = time.time()
        self.segments[-1].history = [(s.t, to_obs(s, self.tasks[self.seg].app)) for s in ctx.world.history.get(SID, [])]
        session = ctx.server.app[SESSIONS][session_id]
        trace = list(getattr(ctx.backend, "trace", None) or [])
        await client.close()
        if self.blue_cfg.backend == "native":
            await ctx.native.finish(session, self.logs)
        if self.observer:
            self.observer.stop.set()
        ctx.desktop.kill_apps()
        fakes.close()
        self.track.save(self.out / "audio" / "input.wav")
        self.rec.close()
        self.synth_pool.shutdown(wait=False)
        self.fallback_pool.shutdown(wait=False)
        self.brain_pool.shutdown(wait=False)
        result = grade_episode(self.rec.events, self.logs, self.segments, self.goals, self.card.tactics, self.rec.t0)
        result["episode_end"] = reason
        result["duration_s"] = round(self.now(), 2)
        result["brain"] = {"model": getattr(self.brain, "model", "?"), **self.brain.usage.to_json()}
        result["n_commands"] = len(self.logs)
        result["voice_fallbacks"] = self.fallbacks
        result["blue_trace_steps"] = len(trace)
        result["skipped_units"] = session.engine.skipped_units if session.engine else None
        (self.out / "grade.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
        with (self.out / "blue_trace.json").open("w") as f:
            json.dump(trace, f, ensure_ascii=False, default=str)
        return result
