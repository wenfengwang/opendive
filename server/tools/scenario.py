"""Scripted sessions against the live pipeline on a GPU machine: a simulated client with a timeline of speech,
interrupts and page changes, sent over WebRTC to a server running MiniCPM-o (and optionally a grounder).

    python scenario.py MODEL_DIR REPORT.json single|interrupt|long|multistep|concurrent [options]

Speech comes from clips made by tts_clips.py (--audio-dir) when the text has one, otherwise from espeak-ng.
"""

import argparse
import asyncio
import json
import logging
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from aiohttp.test_utils import TestServer
from aiortc import MediaStreamTrack
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1] / "tests"))
import scene
import smoke
from sd_server.app import SIGNALING_PATH, SESSIONS, create_app
from sd_server.engine import EngineConfig
from sd_server.media import MediaConfig
from sd_server.model.prompt import GROUNDED_PROMPT, SYSTEM_PROMPT
from sd_server.simclient import SimClient

TOTAL_SECONDS = 400


class TimelineAudio(MediaStreamTrack):
    """48 kHz stereo audio that plays silence except where speech has been put into its buffer."""

    kind = "audio"

    def __init__(self, seconds: int = TOTAL_SECONDS):
        super().__init__()
        self.buffer = np.zeros(seconds * 48_000, np.float32)
        self.samples = 0
        self.started: float | None = None
        self._start: float | None = None

    @property
    def position(self) -> float:
        return self.samples / 48_000

    def put(self, speech: np.ndarray, at: float) -> float:
        """Writes 16 kHz speech to start `at` seconds into the stream and returns when it ends."""
        wave = np.repeat(speech, 3)
        start = int(at * 48_000)
        self.buffer[start:start + len(wave)] = wave[:len(self.buffer) - start]
        return at + len(speech) / 16_000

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


class Clips:
    def __init__(self, directory: str | None):
        self.directory = Path(directory) if directory else None
        self.index = json.loads((self.directory / "clips.json").read_text()) if directory and (self.directory / "clips.json").exists() else {}

    def speech(self, text: str, voice: str) -> np.ndarray:
        if text in self.index:
            return scene.load_audio(str(self.directory / self.index[text]))
        return scene.speak(text, voice=voice)


@dataclass
class Rig:
    server: TestServer
    client: SimClient
    video: smoke.PageVideoTrack
    audio: TimelineAudio
    session: object
    backend: object
    clips: Clips
    voice: str
    log: list = field(default_factory=list)
    seen: int = 0
    hooks: list = field(default_factory=list)
    samples: list = field(default_factory=list)
    interrupts: list = field(default_factory=list)
    speeches: list = field(default_factory=list)

    def now(self) -> float:
        return time.time() - self.audio.started

    def say(self, text: str, at: float | None = None) -> tuple[float, float]:
        start = max(self.audio.position + 0.3, at if at is not None else 0.0)
        end = self.audio.put(self.clips.speech(text, self.voice), start)
        self.speeches.append({"text": text, "start": start, "end": end})
        return start, end

    async def engine_ready(self, units: int = 2) -> float:
        """Waits until the engine has run `units` units and returns the audio position at which speech may start without being lost."""
        await self.sleep(120, until=lambda: self.session.engine is not None and len(self.session.engine.timings) >= units)
        return self.audio.position

    def interrupt(self) -> float:
        at = self.now()
        self.interrupts.append(at)
        self.client.send("audio_clear")
        return at

    def poll(self) -> None:
        while self.seen < len(self.client.events):
            event = self.client.events[self.seen]
            self.seen += 1
            at = self.now()
            self.log.append((at, event))
            if event["type"] == "computer.commands":
                for update in event["updates"]:
                    for hook in self.hooks:
                        hook(at, update)

    def updates(self) -> list[tuple[float, dict]]:
        return [(at, u) for at, e in self.log if e["type"] == "computer.commands" for u in e["updates"]]

    def sample_memory(self) -> None:
        torch = self.backend._torch
        self.samples.append({"t": self.now(), "mem_gb": torch.cuda.memory_allocated() / 2**30, "cache_tokens": self.backend.cache_tokens()})

    async def sleep(self, seconds: float, until=None, sample_every: float = 0.0) -> bool:
        end = time.monotonic() + seconds
        next_sample = 0.0
        while time.monotonic() < end:
            await asyncio.sleep(0.05)
            self.poll()
            if sample_every and self.now() >= next_sample:
                self.sample_memory()
                next_sample = self.now() + sample_every
            if until and until():
                return True
        return False

    async def close(self) -> None:
        await self.client.close()
        await self.server.close()


async def open_rig(args, backend, grounder, image: Image.Image, prompt: str | None = None, hooks=()) -> Rig:
    prompt = prompt or (GROUNDED_PROMPT if grounder else SYSTEM_PROMPT)
    if getattr(args, "prompt_file", None):
        prompt = Path(args.prompt_file).read_text()
    server = TestServer(create_app(
        token="scn", backend=lambda: backend, grounder=(lambda: grounder) if grounder else None, system_prompt=prompt,
        engine=EngineConfig(unit_seconds=1.0), media=MediaConfig(first_frame_timeout=10, clock_sync_timeout=3),
    ))
    await server.start_server()
    video, audio = smoke.PageVideoTrack(image), TimelineAudio()

    async def provider(_: bool) -> str:
        return "scn"

    client = SimClient(str(server.make_url(SIGNALING_PATH)), provider, video=video, audio=audio)
    session_id = await client.connect()
    rig = Rig(server, client, video, audio, server.app[SESSIONS][session_id], backend, Clips(getattr(args, "audio_dir", None)), getattr(args, "voice", "en-us"))
    rig.hooks.extend(hooks)
    return rig


def summarize(rig: Rig) -> dict:
    timings = rig.session.engine.timings
    ready = [(at, u) for at, u in rig.updates() if u["op"] == "ready"]
    commands = []
    for at, u in ready:
        commands.append({"t": at, "id": u["command_id"], "command": u["command"], "capture_ntp_ms": u.get("input_video_capture_ntp_ms")})
    return {
        "speeches": rig.speeches, "interrupts": rig.interrupts, "commands": commands,
        "all_updates": [{"t": at, **u} for at, u in rig.updates() if u["op"] != "ready"],
        "timings": [{k: v for k, v in t.__dict__.items() if k in ("index", "prefill_ms", "generate_ms", "listened", "text", "behind", "audio_rms", "first_text_ms", "fed")} | {"end_rel": t.unit_end - rig.audio.started} for t in timings],
        "skipped_units": rig.session.engine.skipped_units, "grounding": rig.session.engine.grounding,
        "rejected_lines": rig.session.engine.parser.rejected, "memory": rig.samples, "trace": rig.backend.trace[-400:],
    }


def is_click_on(command: dict, box) -> bool:
    at = command.get("at")
    return bool(at) and box[0] <= at[0] <= box[2] and box[1] <= at[1] <= box[3]


class KeywordGrounder:
    """Stands in for a GUI grounding model on the test pages: the first keyword found in the description gives the position."""

    def __init__(self, table: list[tuple[str, tuple[float, float]]]):
        self.table = table

    def locate(self, image, target: str):
        from sd_server.grounding.base import Located

        text = target.lower()
        for keyword, (x, y) in self.table:
            if keyword in text:
                return Located(x, y)
        return None


def oracle_for(scenario: str, args) -> KeywordGrounder:
    def mid(box):
        return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)

    if scenario == "multistep":
        return KeywordGrounder([("submit", mid(FormEnv.SUBMIT)), ("email", mid(FormEnv.EMAIL)), ("name", mid(FormEnv.NAME))])
    _, boxes = page_with(args, args.layout, args.width, args.height)
    return KeywordGrounder([(label.lower(), mid(box)) for label, box in boxes.items()])


def page_with(args, layout="default", width=1280, height=720):
    buttons = scene.LAYOUTS[layout](width, height)
    if layout == "small" and width == 1280:
        buttons = [scene.Button(b.label, (b.box[0], b.box[1], b.box[0] + 110, b.box[1] + 44), b.fill) for b in buttons]
    return scene.render_page(width, height, buttons), {b.label: b.box for b in buttons}


async def single(args, backend, grounder) -> dict:
    image, boxes = page_with(args, args.layout, args.width, args.height)
    rig = await open_rig(args, backend, grounder, image)
    rig.say(args.utterance, at=await rig.engine_ready() + args.lead)
    await rig.sleep(args.seconds)
    report = summarize(rig)
    box = boxes.get(args.target) if args.target else None
    clicks = [c for c in report["commands"] if c["command"]["type"] == "computer.click"]
    report["expect"] = {"target": args.target, "clicks": len(clicks), "hit": [is_click_on(c["command"], box) for c in clicks] if box else None}
    await rig.close()
    return report


async def interrupt(args, backend, grounder) -> dict:
    image, boxes = page_with(args)
    rig = await open_rig(args, backend, grounder, image)
    first = "Please type the following text: the quick brown fox jumps over the lazy dog near the river bank by the old mill"
    rig.say(first, at=await rig.engine_ready() + 3.0)

    started = await rig.sleep(30, until=lambda: any(u["op"] == "begin" for _, u in rig.updates()))
    await rig.sleep(args.after)
    old_ids = {u["command_id"] for _, u in rig.updates() if u["op"] == "begin"}
    at = rig.interrupt()
    if args.mode == "speech":
        rig.say("Stop that. Please click the blue Submit button.")
    await rig.sleep(args.seconds)
    report = summarize(rig)
    after = [(t, u) for t, u in rig.updates() if t > at + 0.05]
    clicks = [u for t, u in after if u["op"] == "ready" and u["command"]["type"] == "computer.click"]
    report["interrupt"] = {
        "mode": args.mode, "typing_started": started, "interrupted_at": at, "old_ids": sorted(old_ids),
        "old_updates_after": [{"t": t, **u} for t, u in after if u["command_id"] in old_ids and u["op"] != "cancelled"],
        "cancelled": [{"t": t, **u} for t, u in rig.updates() if u["op"] == "cancelled"],
        "new_commands_after": [{"t": t, **u} for t, u in after if u["command_id"] not in old_ids and u["op"] == "ready"],
        "new_click_hits_submit": [is_click_on(u["command"], boxes["Submit"]) for u in clicks],
        "first_new_command_s": next((t - at for t, u in after if u["command_id"] not in old_ids and u["op"] == "ready"), None),
    }
    await rig.close()
    return report


LONG_PLAN = [
    (5, "Please click the blue Submit button.", "click", "Submit"),
    (35, "Please click the gray Cancel button.", "click", "Cancel"),
    (65, "Please type hello world.", "text", None),
    (95, "Please press the enter key.", "press", None),
    (125, "Please scroll down.", "scroll", None),
    (155, "Please click the blue Submit button.", "click", "Submit"),
]


async def long(args, backend, grounder) -> dict:
    image, boxes = page_with(args)
    warnings: list[dict] = []

    class Capture(logging.Handler):
        def emit(self, record):
            message = record.getMessage()
            if "reset" in message or "exceed" in message:
                warnings.append({"t": time.time(), "message": message})

    handler = Capture()
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.WARNING)
    rig = await open_rig(args, backend, grounder, image)
    for at, text, _, _ in LONG_PLAN:
        if at < args.duration - 10:
            rig.say(text, at=at)
    await rig.sleep(args.duration, sample_every=2.0)
    report = summarize(rig)
    outcomes = []
    for (at, text, kind, target), speech in zip(LONG_PLAN, rig.speeches):
        window = [c for c in report["commands"] if speech["start"] <= c["t"] <= speech["start"] + 14]
        want = {"click": "computer.click", "text": "computer.text", "press": "computer.press", "scroll": "computer.scroll"}[kind]
        matching = [c for c in window if c["command"]["type"] == want]
        outcomes.append({
            "at": at, "text": text, "kind": kind, "answered": bool(matching),
            "hit": None if target is None or not matching else is_click_on(matching[0]["command"], boxes[target]),
            "latency_s": None if not matching else matching[0]["t"] - speech["end"], "commands": [c["command"] for c in window],
        })
    stray = [c for c in report["commands"] if not any(s["start"] <= c["t"] <= s["start"] + 14 for s in rig.speeches)]
    report["outcomes"], report["stray_commands"], report["warnings"] = outcomes, stray, warnings
    logging.getLogger().removeHandler(handler)
    await rig.close()
    return report


class FormEnv:
    """A form whose state follows the commands the model sends: click a field to focus it, type into it, tab to the next, submit."""

    NAME, EMAIL, SUBMIT = (120, 220, 1160, 300), (120, 360, 1160, 440), (760, 520, 1160, 640)

    def __init__(self):
        self.focus: str | None = None
        self.values = {"name": "", "email": ""}
        self.submitted = False
        self.steps: list[str] = []

    def apply(self, at: float, update: dict) -> None:
        if update["op"] != "ready":
            return
        command = update["command"]
        kind = command["type"]
        if kind == "computer.click" and command.get("at"):
            x, y = command["at"]
            inside = lambda b: b[0] <= x <= b[2] and b[1] <= y <= b[3]
            if inside(self.NAME):
                self.focus = "name"
                self.steps.append("click name")
            elif inside(self.EMAIL):
                self.focus = "email"
                self.steps.append("click email")
            elif inside(self.SUBMIT):
                self.submitted = bool(self.values["name"] and self.values["email"])
                self.steps.append("click submit")
            else:
                self.steps.append("click elsewhere")
        elif kind == "computer.text" and self.focus:
            self.values[self.focus] += command["text"]
            self.steps.append(f"type {self.focus}")
        elif kind == "computer.press" and command["key"] == "tab":
            self.focus = "email" if self.focus == "name" else self.focus
            self.steps.append("tab")
        elif kind == "computer.press" and command["key"] == "enter":
            self.submitted = bool(self.values["name"] and self.values["email"])
            self.steps.append("enter")

    def render(self, width: int = 1280, height: int = 720) -> Image.Image:
        if self.submitted:
            image = Image.new("RGB", (width, height), "#e6f4ea")
            ImageDraw.Draw(image).text((width / 2, height / 2), "Thank you! Form submitted.", fill="#137333", font=ImageFont.load_default(size=56), anchor="mm")
            return image
        image = Image.new("RGB", (width, height), "#f4f5f7")
        d = ImageDraw.Draw(image)
        d.text((120, 70), "Sign up", fill="#202124", font=ImageFont.load_default(size=56))
        for key, label, box in (("name", "Name", self.NAME), ("email", "Email", self.EMAIL)):
            d.text((box[0], box[1] - 36), label, fill="#5f6368", font=ImageFont.load_default(size=26))
            d.rectangle(box, fill="white", outline="#1f6feb" if self.focus == key else "#bdc1c6", width=5 if self.focus == key else 2)
            d.text((box[0] + 20, (box[1] + box[3]) / 2), self.values[key] + ("|" if self.focus == key else ""), fill="#202124", font=ImageFont.load_default(size=40), anchor="lm")
        d.rounded_rectangle(self.SUBMIT, radius=18, fill="#1f6feb")
        d.text(((self.SUBMIT[0] + self.SUBMIT[2]) / 2, (self.SUBMIT[1] + self.SUBMIT[3]) / 2), "Submit", fill="white", font=ImageFont.load_default(size=44), anchor="mm")
        return image


MULTI_TASKS = {
    "three": ("Click the Name field, type John, then press tab.", lambda env: env.values["name"].lower() == "john" and env.focus == "email" and "tab" in env.steps),
    "five": ("Click the Name field, type John, press tab, type Mary, then click the Submit button.", lambda env: env.values["name"].lower() == "john" and env.values["email"].lower() == "mary" and env.submitted),
    "six": ("First click the Name field and type John. Then click the Email field and type Mary. Finally click the Submit button.", lambda env: env.values["name"].lower() == "john" and env.values["email"].lower() == "mary" and env.submitted),
}


async def multistep(args, backend, grounder) -> dict:
    env = FormEnv()
    rig = await open_rig(args, backend, grounder, env.render())

    def on_update(at: float, update: dict) -> None:
        before = len(env.steps)
        env.apply(at, update)
        if len(env.steps) != before or env.submitted:
            rig.video.array = np.asarray(env.render().convert("RGB"))

    rig.hooks.append(on_update)
    text, check = MULTI_TASKS[args.task]
    rig.say(text, at=await rig.engine_ready() + args.lead)
    await rig.sleep(args.seconds)
    report = summarize(rig)
    report["multistep"] = {"task": args.task, "success": bool(check(env)), "steps": env.steps, "values": env.values, "submitted": env.submitted}
    await rig.close()
    return report


async def concurrent(args, backends, grounder) -> dict:
    image, boxes = page_with(args)
    rigs = [await open_rig(args, b, grounder, image) for b in backends]
    for k, rig in enumerate(rigs):
        rig.say("Please click the blue Submit button.", at=args.lead + 0.5 * k)

    async def watch(rig: Rig) -> None:
        await rig.sleep(args.seconds, sample_every=2.0)

    await asyncio.gather(*(watch(r) for r in rigs))
    reports = []
    for rig in rigs:
        report = summarize(rig)
        clicks = [c for c in report["commands"] if c["command"]["type"] == "computer.click"]
        report["expect"] = {"clicks": len(clicks), "hit": [is_click_on(c["command"], boxes["Submit"]) for c in clicks]}
        reports.append(report)
    for rig in rigs:
        await rig.close()
    return {"sessions": reports, "shared_backend": backends[0] is backends[-1] and len(backends) > 1}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("report")
    parser.add_argument("scenario", choices=["single", "interrupt", "long", "multistep", "concurrent"])
    parser.add_argument("--grounder")
    parser.add_argument("--oracle", action="store_true", help="ground descriptions with a keyword table of the test page instead of a model")
    parser.add_argument("--lora", help="PEFT adapter directory merged into the MiniCPM language model")
    parser.add_argument("--window", default="off")
    parser.add_argument("--window-high", type=int, default=8000)
    parser.add_argument("--window-low", type=int, default=6000)
    parser.add_argument("--audio-dir")
    parser.add_argument("--prompt-file")
    parser.add_argument("--voice", default="en-us")
    parser.add_argument("--utterance", default="Please click the blue Submit button.")
    parser.add_argument("--target")
    parser.add_argument("--layout", default="default")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--lead", type=float, default=3.0)
    parser.add_argument("--seconds", type=float, default=16)
    parser.add_argument("--reps", type=int, default=1)
    parser.add_argument("--mode", choices=["takeover", "speech"], default="speech")
    parser.add_argument("--after", type=float, default=0.5, help="interrupt scenario: seconds after the first typing update")
    parser.add_argument("--duration", type=float, default=170)
    parser.add_argument("--task", choices=list(MULTI_TASKS), default="five")
    parser.add_argument("--sessions", type=int, default=2)
    parser.add_argument("--share", action="store_true", help="concurrent scenario: both sessions share one loaded model")
    args = parser.parse_args()

    from sd_server.model.minicpm import MiniCPMBackend

    def load() -> MiniCPMBackend:
        return MiniCPMBackend(args.model, window=args.window, window_high_tokens=args.window_high, window_low_tokens=args.window_low, lora=args.lora)

    grounder = None
    if args.grounder:
        from sd_server.grounding.holo import HoloGrounder

        grounder = HoloGrounder(args.grounder)
    if args.oracle:
        grounder = oracle_for(args.scenario, args)
    reports = []
    if args.scenario == "concurrent":
        first = load()
        backends = [first] + [first if args.share else load() for _ in range(args.sessions - 1)]
        reports.append(asyncio.run(concurrent(args, backends, grounder)))
    else:
        backend = load()
        run = {"single": single, "interrupt": interrupt, "long": long, "multistep": multistep}[args.scenario]
        for _ in range(args.reps):
            reports.append(asyncio.run(run(args, backend, grounder)))
            print(json.dumps({k: v for k, v in reports[-1].items() if k in ("expect", "interrupt", "multistep", "outcomes")}, default=str)[:1500], flush=True)
    Path(args.report).write_text(json.dumps({"args": vars(args), "runs": reports}, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
