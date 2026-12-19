"""S1, reaction speed: a page keeps putting up targets for a fixed time and records, on its own clock, when each one appeared and when it
was clicked. Reaction time = hit time - appearance time (both `performance.now()` of the page: the appearance is the animation frame
that first draws the target, the hit is the `mousedown` event's time stamp).

    python -m bench.s1 --driver direct|scripted|fake|qwen|cascade --out DIR [--reps N] [--lang en|zh] [--size 64 --max-live 1 --respawn 0 --interval 0 --life 6000 --duration 60]
                       [--unit-seconds 0.25 --click-delay-ms 40 --settle-seconds 0.1] [--task-prompt on|off] [--cascade JSON]

Drivers:
  direct    a loop that reads the page's own state and clicks with xdotool, no server: the floor of the page, X and xdotool
  scripted  the closed loop (WebRTC video and speech, engine, client, executor) with a policy that reads the page state and answers at once:
            the floor of the whole pipeline
  fake      the `qwen` path (draft, completeness judge, warm-up, follow-ups) against a stand-in chat endpoint that answers like `scripted`
  qwen      the default backend against the chat endpoint in SD_OPENAI_URL (Qwen3-Omni on vLLM)
  cascade   the route B backend (speech recognition, text judge, executor model), options in --cascade

The model drivers get TASK_PROMPT appended to their system prompt (--task-prompt off: the prompt as it is), the same text for
every backend: the default prompts end a request once a command succeeded, and this test is one request that goes on.

For every driver but `direct` the user first says "Start, and click the dots as fast as they appear." and targets start when the speech ends.
Rows go to DIR/s1.jsonl; `python -m bench.s1_report DIR` prints the tables.
"""

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from sd_server.engine import EngineConfig

from closed_loop.desktop import Desktop
from closed_loop.executor import CLICK_DELAY_MS, SETTLE_SECONDS
from closed_loop.policy import ScriptedPolicy, cascade_prompt
from closed_loop.session import SID, Config, Context, run_episode, setup_app, to_obs
from closed_loop.tasks import Task
from closed_loop.tasks_more import S1_UTTERANCE, target_task
from closed_loop.world import WorldClock

from .fake_vllm import FakeChat

TASK_PROMPT = """
This request is a continuing test, not a single action: red dots keep appearing one after another until the time is up.
Each time command results arrive, look at the new picture: if a red dot is on the screen, click its center; if there is none, answer: wait 100.
A click that succeeded does not end this request. Answer none only when the page says the time is up.
"""


@dataclass(frozen=True)
class Params:
    """Defaults: one 64 px target at a time, the next one as soon as the last is hit, 6 s to hit it, 60 s in all (see docs/plan/bench-s1.md)."""

    size: int = 64
    max_live: int = 1
    respawn: int = 0
    interval: int = 0
    life: int = 6000
    duration: float = 60.0
    seed: int = 1

    def query(self) -> str:
        return f"size={self.size}&max_live={self.max_live}&respawn={self.respawn}&interval={self.interval}&life={self.life}&duration={self.duration:g}&seed={self.seed}"


def task(lang: str, params: Params) -> Task:
    return target_task(lang, params.query())


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def summarize(state: dict) -> dict:
    """The S1 numbers of one run from the page's final state. `missed`: targets whose life ran out before they were hit; `open_at_end`: still up when the time ran out."""
    log = state["log"]
    reactions = [e["hit"] - e["appear"] for e in log if e["hit"] is not None]
    return {
        "targets": len(log), "hits": len(reactions), "missed": sum(e["expired"] is not None for e in log), "open_at_end": sum(e["hit"] is None and e["expired"] is None for e in log),
        "misclicks": len(state["misclicks"]), "mean_ms": statistics.fmean(reactions) if reactions else None, "median_ms": statistics.median(reactions) if reactions else None,
        "p90_ms": pct(reactions, 0.9), "min_ms": min(reactions) if reactions else None, "finished": state["finished"], "reactions_ms": [round(r, 1) for r in reactions],
        "log": log,
    }


def page_to_wall(state: dict) -> float | None:
    """Offset from the page clock (ms) to wall time (s), from the clicks the page logged with both."""
    hits = {f"t{e['id']}": e["hit"] for e in state["log"] if e["hit"] is not None}
    offsets = [c["t"] - hits[c["id"]] / 1000 for c in state.get("clicks", []) if c.get("id") in hits]
    return statistics.median(offsets) if offsets else None


def breakdown(state: dict, commands: list[dict]) -> dict:
    """Where the reaction time of the closed loop goes, per hit (medians, ms): appearance to the capture of the frame the click was decided from,
    capture to the command reaching the client, waiting in the client, and the input until the page saw the click."""
    offset = page_to_wall(state)
    if offset is None:
        return {}
    clicks = [c for c in commands if c["command"]["type"] == "computer.click" and c["started"] is not None and c["status"] == "succeeded"]
    parts: dict[str, list[float]] = {"to_frame": [], "decide": [], "queue": [], "input": []}
    for e in state["log"]:
        if e["hit"] is None:
            continue
        hit, appear = offset + e["hit"] / 1000, offset + e["appear"] / 1000
        c = next((c for c in clicks if c["started"] <= hit <= (c["finished"] or c["started"]) + 0.05), None)
        if c is None or c["captured"] is None:
            continue
        for key, value in (("to_frame", c["captured"] - appear), ("decide", c["received"] - c["captured"]), ("queue", c["started"] - c["received"]), ("input", hit - c["started"])):
            parts[key].append(value * 1000)
    return {k: round(statistics.median(v), 1) for k, v in parts.items() if v} | {"n": len(parts["input"])}


def run_direct(ctx: Context, lang: str, params: Params, workdir: Path, poll: float = 0.002) -> dict:
    t = task(lang, params)
    clock = WorldClock(origin=time.time() + 3600)
    setup_app(ctx, t, clock, workdir)
    clock.set_origin(time.time())
    clicked: set[str] = set()
    end = time.time() + params.duration + 5
    while time.time() < end:
        obs = to_obs(ctx.world.latest(SID), t.app)
        if obs is not None and obs.state["finished"]:
            break
        names = [f"t{i}" for i in obs.state["live"] if f"t{i}" not in clicked and f"t{i}" in obs.rects] if obs else []
        if names:
            x1, y1, x2, y2 = obs.rects[names[0]]
            subprocess.run(["xdotool", "mousemove", str((x1 + x2) // 2), str((y1 + y2) // 2), "click", "--delay", "0", "1"], env=ctx.desktop.env, check=False)
            clicked.add(names[0])
        else:
            time.sleep(poll)
    time.sleep(0.3)
    final = ctx.world.latest(SID).state
    ctx.desktop.kill_apps()
    return {"driver": "direct", "lang": lang, "params": asdict(params), **summarize(final)}


def episode_config(driver: str, params: Params, temperature: float = 0.2, unit_seconds: float = 0.25, waits: dict | None = None, task_prompt: bool = True,
                   cascade: dict | None = None) -> Config:
    span = params.duration + 2.5
    common = {"max_after_speech": span, "quiet": span + 10, "no_response": span, "unit_seconds": unit_seconds, **(waits or {})}
    if driver == "native":
        if task_prompt:
            raise ValueError("native S1 takes only the spoken instruction")
        return Config(backend=driver, prompt="", **common)
    if driver == "scripted":
        return Config(backend="scripted", scripted={"latency": 0.0, "jitter": 0.0, "idle": "wait 30"}, **common)
    extra = TASK_PROMPT if task_prompt else ""
    if driver == "cascade":
        assert cascade
        return Config(backend="cascade", turn="draft", prompt=cascade_prompt(cascade), turn_seconds=0.25, cascade=cascade, prompt_extra=extra, **common)
    return Config(backend="qwen", turn="draft", prompt="turn", turn_seconds=0.25, stop="none", temperature=temperature, prompt_extra=extra, **common)


def oracle(holder: dict):
    def answer(body: dict) -> str:
        policy = holder.get("policy")
        return "none" if policy is None else "".join(policy("", None, None, [], []))

    return answer


async def run_engine(ctx: Context, driver: str, lang: str, params: Params, workdir: Path, rep: int, holder: dict | None = None, unit_seconds: float = 0.25,
                     waits: dict | None = None, task_prompt: bool = True, cascade: dict | None = None) -> dict:
    t = task(lang, params)
    if holder is not None:
        holder["policy"] = ScriptedPolicy(t, lambda: to_obs(ctx.world.latest(SID), t.app), latency=0.0, jitter=0.0, idle="wait 30")
    cfg = episode_config(driver, params, unit_seconds=unit_seconds, waits=waits, task_prompt=task_prompt, cascade=cascade)
    row = await run_episode(ctx, t, cfg, rep, workdir)
    last = row["history"][-1][2] if row["history"] else {}
    final = {**row["final_state"], "clicks": last.get("clicks", [])}
    first = next((c["received"] - row["speech_end"] for c in row["commands"]), None)
    return {"driver": driver, "lang": lang, "rep": rep, "params": asdict(params), "unit_seconds": unit_seconds, "click_delay_ms": cfg.click_delay_ms, "settle_seconds": cfg.settle_seconds, "result_frame_wait": cfg.result_frame_wait, "track_lead": cfg.track_lead, "audio_prefetch": cfg.audio_prefetch,
            "task_prompt": task_prompt, "cascade": cascade, **summarize(final), "breakdown": breakdown(final, row["commands"]), "page_offset": page_to_wall(final),
            "n_commands": row["n_commands"], "n_dropped": row["n_dropped"], "first_command_s": first, "grade": row["grade"]["counts"],
            "model_calls": len(row["model_calls"]), "skipped_units": row["skipped_units"], "speech_end": row["speech_end"],
            "commands": [{k: c[k] for k in ("command", "captured", "received", "started", "finished", "status", "grade")} for c in row["commands"]],
            "answers": [(m.get("text") or m.get("reply") or "")[:80] for m in row["model_calls"]], "model_calls_trace": row["model_calls"]}


def stand_in_speech(seconds: float = 1.6) -> np.ndarray:
    """A voiced-looking stand-in for a request, for drivers that do not listen (scripted, fake): 220 Hz with a slow envelope."""
    n = int(seconds * 16000)
    t = np.arange(n) / 16000
    return (0.2 * np.sin(2 * np.pi * 220 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)


def load_clips(directory: str | None) -> dict[str, np.ndarray]:
    if directory:
        from closed_loop.tts import load

        return load(Path(directory))
    return {}


async def run(args: argparse.Namespace) -> list[dict]:
    from closed_loop.worker import ignore_double_close

    asyncio.get_running_loop().set_exception_handler(ignore_double_close)
    params = Params(args.size, args.max_live, args.respawn, args.interval, args.life, args.duration, args.seed)
    clips = load_clips(args.clips)
    for text in S1_UTTERANCE.values():
        if text not in clips:
            if args.driver in ("qwen", "cascade"):
                raise SystemExit(f"no clip for {text!r}: pass --clips (python -m closed_loop.tts VOICES CLIPS)")
            clips[text] = stand_in_speech()
    desktop = Desktop(args.display)
    desktop.start()
    ctx = Context(desktop, clips)
    await ctx.start()
    fake = holder = None
    if args.driver == "fake":
        holder = {}
        fake = FakeChat(oracle(holder))
        os.environ["SD_OPENAI_URL"] = fake.url
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    try:
        for rep in range(args.reps):
            p = Params(**{**asdict(params), "seed": params.seed + rep})
            workdir = Path(tempfile.mkdtemp(prefix="s1_"))
            if args.driver == "direct":
                row = await asyncio.get_running_loop().run_in_executor(None, run_direct, ctx, args.lang, p, workdir)
                row["rep"] = rep
            else:
                waits = {"click_delay_ms": args.click_delay_ms, "settle_seconds": args.settle_seconds, "result_frame_wait": args.result_frame_wait, "track_lead": args.track_lead,
                         "audio_prefetch": args.audio_prefetch}
                row = await run_engine(ctx, args.driver, args.lang, p, workdir, rep, holder, args.unit_seconds, waits, args.task_prompt == "on",
                                       json.loads(args.cascade) if args.cascade else None)
            row["cond"] = args.cond or args.driver
            rows.append(row)
            with (out / "s1.jsonl").open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"s1 {row['cond']} rep{rep}: {row['hits']}/{row['targets']} hits, mean {row['mean_ms'] and round(row['mean_ms'])} ms, misclicks {row['misclicks']}", flush=True)
    finally:
        if fake:
            fake.close()
        await ctx.stop()
        desktop.stop()
    return rows


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser()
    p.add_argument("--driver", choices=["direct", "scripted", "fake", "qwen", "cascade"], default="direct")
    p.add_argument("--out", required=True)
    p.add_argument("--cond", help="label of the condition in the rows (default: the driver)")
    p.add_argument("--reps", type=int, default=1)
    p.add_argument("--lang", choices=["en", "zh"], default="en")
    p.add_argument("--display", type=int, default=120)
    p.add_argument("--clips", help="the directory `python -m closed_loop.tts` wrote; needed for --driver qwen")
    p.add_argument("--unit-seconds", type=float, default=0.25, help="the engine's unit (closed-loop drivers)")
    p.add_argument("--click-delay-ms", type=int, default=CLICK_DELAY_MS, help="xdotool's delay after a click (closed-loop drivers)")
    p.add_argument("--settle-seconds", type=float, default=SETTLE_SECONDS, help="the executor's wait after an input before it reports the result (closed-loop drivers)")
    p.add_argument("--result-frame-wait", type=float, default=EngineConfig.result_frame_wait, help="engine: seconds command results may wait for a frame captured after they arrived; 0: the next unit's frame")
    p.add_argument("--track-lead", type=float, help="engine: move clicks with a target that moved since their frame (see EngineConfig.track_lead); default off")
    p.add_argument("--audio-prefetch", type=int, help="media: audio jitter buffer prefetch (see MediaConfig.audio_prefetch); default aiortc's 4")
    p.add_argument("--task-prompt", choices=["on", "off"], default="on", help="append TASK_PROMPT to the system prompt of the model drivers")
    p.add_argument("--cascade", help="JSON of cascade_backend options for --driver cascade (chat_url, chat_model, asr_url, ...)")
    defaults = Params()
    p.add_argument("--size", type=int, default=defaults.size, help="target diameter in pixels of the 1280x720 screen")
    p.add_argument("--max-live", type=int, default=defaults.max_live, help="targets on screen at once")
    p.add_argument("--respawn", type=int, default=defaults.respawn, help="ms after a hit or an expiry before the next target")
    p.add_argument("--interval", type=int, default=defaults.interval, help="ms between targets on a fixed cadence (0: the next one when a slot is free)")
    p.add_argument("--life", type=int, default=defaults.life, help="ms a target stays before it counts as missed")
    p.add_argument("--duration", type=float, default=defaults.duration, help="seconds of the test")
    p.add_argument("--seed", type=int, default=defaults.seed)
    return p


def main() -> None:
    asyncio.run(run(parser().parse_args()))


if __name__ == "__main__":
    main()
