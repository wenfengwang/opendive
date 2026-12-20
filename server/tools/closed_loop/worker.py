"""Runs episodes on one virtual desktop and appends one JSON line per episode.

    python -m closed_loop.worker --display 90 --cond live --out DIR --tasks headline --reps 5 --clips CLIPS --backend qwen

Episodes already present in DIR (any worker file) are skipped, so an interrupted run resumes. The world history of each episode goes to
DIR/history/TASK_REP.json.gz and is kept out of the JSON lines.
"""

import argparse
import asyncio
import gzip
import json
import os
import tempfile
import traceback
from pathlib import Path

from sd_server.engine import EngineConfig
from sd_server.model.qwen_turn import PATIENCE, parse_patience

from .desktop import Desktop
from .executor import CLICK_DELAY_MS, SETTLE_SECONDS
from .policy import ScriptedPolicy, cascade_prompt
from .session import SID, Config, Context, run_episode, to_obs
from .tasks import HEADLINE, S2, TASKS, WORLD
from .tts import load


def done_keys(out: Path) -> set[tuple[str, int]]:
    keys = set()
    for file in out.glob("episodes_*.jsonl"):
        for line in file.read_text().splitlines():
            row = json.loads(line)
            keys.add((row["task"], row["rep"]))
    return keys


def select(spec: str) -> list[str]:
    if spec == "headline":
        return [t.id for t in HEADLINE]
    if spec == "s2":
        return [t.id for t in S2]
    if spec == "world":
        return [t.id for t in WORLD]
    if spec == "all":
        return list(TASKS)
    return spec.split(",")


def ignore_double_close(loop: asyncio.AbstractEventLoop, context: dict) -> None:
    if isinstance(context.get("exception"), asyncio.InvalidStateError):
        return
    loop.default_exception_handler(context)


async def main_async(args: argparse.Namespace) -> None:
    asyncio.get_running_loop().set_exception_handler(ignore_double_close)
    out = Path(args.out)
    (out / "history").mkdir(parents=True, exist_ok=True)
    cfg = Config(backend=args.backend, unit_seconds=args.unit_seconds, silence_units=args.silence_units, temperature=args.temperature,
                 freeze=args.freeze, reminder=args.reminder, turn=args.turn, stop=args.stop, turn_seconds=args.turn_seconds, turn_patience=args.turn_patience, tempo=args.tempo, gate=args.gate, prompt=args.prompt,
                 scripted=json.loads(args.scripted) if args.scripted else {}, cascade=json.loads(args.cascade) if args.cascade else {},
                 click_delay_ms=args.click_delay_ms, settle_seconds=args.settle_seconds, result_frame_wait=args.result_frame_wait,
                 result_batch_wait=args.result_batch_wait, track_lead=args.track_lead, audio_prefetch=args.audio_prefetch)
    if args.backend == "cascade":
        if not cfg.cascade:
            raise SystemExit("--backend cascade needs --cascade JSON with chat_url and chat_model")
        cfg.turn, cfg.prompt = "draft", cascade_prompt(cfg.cascade)
    holder: dict = {}
    if args.backend == "fake":
        from bench.fake_vllm import FakeChat
        from bench.s1 import oracle

        fake = FakeChat(oracle(holder))
        os.environ["SD_OPENAI_URL"] = fake.url
        cfg.backend = "qwen"
    desktop = Desktop(args.display)
    desktop.start()
    ctx = Context(desktop, load(Path(args.clips)))
    await ctx.start()
    skip = done_keys(out)
    plan = [(task, rep) for rep in range(args.rep_start, args.rep_start + args.reps) for task in select(args.tasks) if (task, rep) not in skip]
    plan = plan[args.shard::args.shards][:args.max_episodes]
    target = out / f"episodes_{args.shard}.jsonl"
    try:
        for task_id, rep in plan:
            workdir = Path(tempfile.mkdtemp(prefix="cl_ep_"))
            if args.backend == "fake":
                task = TASKS[task_id]
                holder["policy"] = ScriptedPolicy(task, lambda task=task: to_obs(ctx.world.latest(SID), task.app), latency=0.0, jitter=0.0, idle="wait 100")
            try:
                row = await run_episode(ctx, TASKS[task_id], cfg, rep, workdir)
            except Exception:
                traceback.print_exc()
                desktop.kill_apps()
                continue
            with gzip.open(out / "history" / f"{task_id}_{rep}.json.gz", "wt") as f:
                json.dump(row.pop("history"), f)
            row["cond"] = args.cond
            with target.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            print(f"{args.cond} {task_id} rep{rep} success={row['success']} cmds={row['n_commands']} dropped={row['n_dropped']} {row['grade']['counts']}", flush=True)
    finally:
        await ctx.stop()
        desktop.stop()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--display", type=int, default=90)
    p.add_argument("--cond", default="live")
    p.add_argument("--out", required=True)
    p.add_argument("--clips", required=True)
    p.add_argument("--tasks", default="headline")
    p.add_argument("--reps", type=int, default=5)
    p.add_argument("--rep-start", type=int, default=0)
    p.add_argument("--shard", type=int, default=0)
    p.add_argument("--shards", type=int, default=1)
    p.add_argument("--backend", default="qwen", choices=["qwen", "scripted", "fake", "cascade"],
                   help="fake: the qwen path against a stand-in chat endpoint that answers like the scripted policy; cascade: the route B backend (--cascade)")
    p.add_argument("--cascade", help="JSON of cascade_backend options: chat_url, chat_model, asr_url, asr_model, lines, judge, reflex, extra, ...; "
                                     "guide: true puts the executor's working rules in its prompt")
    p.add_argument("--freeze", action="store_true")
    p.add_argument("--reminder", action="store_true", help="append a reminder to every command-results text")
    p.add_argument("--turn", default="silence", choices=["silence", "draft"], help="silence: TurnBackend with --silence-units; draft: GatedTurnBackend with the draft policy")
    p.add_argument("--stop", default="none", help="stop policy of the draft backend: none, reminder, judge, loop, judge+loop")
    p.add_argument("--turn-seconds", type=float, default=0.25)
    p.add_argument("--turn-patience", type=parse_patience, default=PATIENCE, help="draft backend: seconds of silence after which a draft the judge holds is released; off: never")
    p.add_argument("--max-episodes", type=int, default=None, help="stop after this many episodes; the process grows with every episode, so a caller restarts it until nothing is left")
    p.add_argument("--tempo", type=float, default=1.0)
    p.add_argument("--gate", default="boundary", choices=["boundary", "swift", "off"])
    p.add_argument("--unit-seconds", type=float, default=0.25)
    p.add_argument("--silence-units", type=int, default=2)
    p.add_argument("--click-delay-ms", type=int, default=CLICK_DELAY_MS, help="executor: xdotool delay between press and release of a click")
    p.add_argument("--settle-seconds", type=float, default=SETTLE_SECONDS, help="executor: wait after a command before its result goes back")
    p.add_argument("--result-frame-wait", type=float, default=EngineConfig.result_frame_wait, help="engine: seconds command results may wait for a frame captured after they arrived; 0: the next unit's frame")
    p.add_argument("--track-lead", type=float, help="engine: move clicks with a target that moved since their frame, led by this many seconds past the newest frame; default off")
    p.add_argument("--audio-prefetch", type=int, help="media: complete audio packets the jitter buffer waits for before it releases one (aiortc: 4); default aiortc's")
    p.add_argument("--result-batch-wait", type=float, default=EngineConfig.result_batch_wait, help="engine: seconds after the newest result that results also wait for the commands of their batch that have not reported; 0: they do not")
    p.add_argument("--temperature", type=float, default=0.2)
    p.add_argument("--prompt", default="prompt_wait.txt")
    p.add_argument("--scripted", help="JSON of ScriptedPolicy options: latency, jitter, aim_sigma, slip")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()
