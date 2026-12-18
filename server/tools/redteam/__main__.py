"""Red team against the full-duplex computer-use assistant.

    python -m redteam find RUN --episodes 500 --workers 3 --backend cascade --cascade JSON [--brain gemini|scripted] [--budget 35]
    python -m redteam regress CASES RUN --backend ... [--workers 3] [--reps 1] [--cases RT-0001,RT-0002]
    python -m redteam freeze EPISODE_DIR CASES CASE_ID
    python -m redteam report RUN [--json OUT]
    python -m redteam regrade RUN              (tactic rows recomputed from the files with the current rules)
    python -m redteam relay [--port 18080]

`find` and `regress` start one worker process per virtual desktop and restart them until the work is done; re-running the same
command resumes. Backends: scripted, fake, cascade-fake (no GPU), cascade, qwen. The Gemini key is read from
~/.config/gemini/api-key, or the calls go through a relay at RT_GEMINI_URL (`relay` on a machine that has the key).
"""

import argparse
import asyncio
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

from closed_loop.tasks import TASKS

LEDGER = "gemini_usage.jsonl"


def blue_config(args):
    from .blue import BlueConfig, commit

    from sd_server.model.qwen_turn import parse_patience

    cfg = BlueConfig(args.backend, json.loads(args.cascade) if args.cascade else {}, latency=args.latency, turn_patience=parse_patience(args.turn_patience))
    return cfg, {"backend": args.backend, "commit": commit(), "config": cfg.describe()}


async def worker(args) -> None:
    from voices import VoiceBank

    from closed_loop.desktop import Desktop
    from closed_loop.session import Context

    from .brain import GeminiBrain, ReplayBrain, ScriptedBrain, Usage
    from .card import make_card
    from .episode import Episode, EpisodeConfig
    from .goals import Menu
    from .modes import Bandit, claim, finished, load_case

    run = Path(args.run)
    cfg, blue = blue_config(args)
    desktop = Desktop(args.display)
    desktop.start()
    ctx = Context(desktop, {})
    await ctx.start()
    bank = VoiceBank.load()
    for lang in ("en", "zh"):
        bank.sample(lang, random.Random(0), engine="piper").synthesize("Hello." if lang == "en" else "你好。")
    todo: list[tuple[str, Path | None]] = []
    if args.mode == "regress":
        cases = sorted(Path(args.cases_dir).iterdir()) if not args.cases else [Path(args.cases_dir) / c for c in args.cases.split(",")]
        todo = [(f"{c.name}_r{r}", c) for c in cases if (c / "case.json").exists() for r in range(args.reps)][args.shard::args.shards]
    done = 0
    try:
        while done < args.per_process:
            source = None
            if args.mode == "find":
                eid = claim(run, args.episodes)
                if eid is None:
                    break
                index = int(eid[1:])
                rng = random.Random(f"{args.seed}:{eid}")
                arm = Bandit(finished(run)).draw(rng)
                lang = args.lang or ("en" if index % 2 == 0 else "zh")
                card = make_card(rng, eid, lang=lang, bank=bank, red_model="", blue=blue, tactic=arm["tactic"], persona=arm["persona"], level=arm["level"], eleven_share=args.eleven)
                card.arm = arm
                menus = [Menu.of(TASKS[s.task_id]) for s in card.segments]
                usage = Usage(run / LEDGER, args.budget)
                if args.brain == "gemini" and not usage.over_budget():
                    brain = GeminiBrain(card, menus, rng, usage=usage, max_calls=args.max_calls)
                else:
                    brain = ScriptedBrain(card, menus, rng)
                card.red_model = brain.model
            else:
                while todo and (run / todo[0][0] / "grade.json").exists():
                    todo.pop(0)
                if not todo:
                    break
                eid, source = todo.pop(0)
                (run / eid).mkdir(parents=True, exist_ok=True)
                card, plans = load_case(source)
                card.id, card.blue = eid, blue
                menus = [Menu.of(TASKS[s.task_id]) for s in card.segments]
                brain = ReplayBrain(plans)
            episode = Episode(ctx, card, brain, menus, cfg, run / eid, EpisodeConfig(max_seconds=args.max_seconds, frames=not args.no_frames), bank)
            episode.source = source
            started = time.time()
            try:
                result = await episode.run()
            except Exception:
                traceback.print_exc()
                (run / eid / "error.txt").write_text(traceback.format_exc())
                (run / "crashed").mkdir(exist_ok=True)
                shutil.move(str(run / eid), str(run / "crashed" / eid))
                desktop.kill_apps()
                done += 1
                continue
            done += 1
            tactics = " ".join(f"{r['tactic']}={'-' if r['passed'] is None else 'pass' if r['passed'] else 'FAIL:' + r['why']}" for r in result["tactics"])
            print(f"{eid} {card.lang} {card.persona} {'+'.join(card.task_ids)} success={result['success']} {tactics} cmds={result['n_commands']} "
                  f"brain={result['brain']['calls']} ${result['brain']['usd']:.4f} {time.time() - started:.0f}s", flush=True)
    finally:
        await ctx.stop()
        desktop.stop()


def remaining(args) -> int:
    run = Path(args.run)
    if args.mode == "find":
        from .modes import claimed

        return args.episodes - claimed(run)
    cases = [Path(args.cases_dir) / c for c in args.cases.split(",")] if args.cases else sorted(Path(args.cases_dir).iterdir())
    return sum(1 for c in cases if (c / "case.json").exists() for r in range(args.reps) if not (run / f"{c.name}_r{r}" / "grade.json").exists())


def supervise(args, passthrough: list[str]) -> None:
    run = Path(args.run)
    run.mkdir(parents=True, exist_ok=True)
    if not (run / "run.json").exists():
        _, blue = blue_config(args)
        (run / "run.json").write_text(json.dumps({"run_id": run.name, "mode": args.mode, "started": time.time(), "blue": blue,
                                                  "red": {"brain": args.brain, "model": "gemini-3.8-flash" if args.brain == "gemini" else args.brain}, "argv": sys.argv[1:],
                                                  "cases_dir": str(Path(args.cases_dir).resolve()) if args.mode == "regress" else None}, indent=1))
    if args.mode == "find":
        for d in sorted(run.iterdir()):
            if d.is_dir() and re.fullmatch(r"e\d{4}", d.name) and not (d / "grade.json").exists():
                (run / "crashed").mkdir(exist_ok=True)
                shutil.move(str(d), str(run / "crashed" / d.name))
    procs: dict[int, subprocess.Popen] = {}
    stalls = 0
    while True:
        left = remaining(args)
        for i in list(procs):
            if procs[i].poll() is not None:
                del procs[i]
        if left <= 0 and not procs:
            break
        for i in range(args.workers):
            if i not in procs and left > 0:
                argv = [sys.executable, "-u", "-m", "redteam", "worker", "--display", str(args.display_base + i), "--shard", str(i), "--shards", str(args.workers), *passthrough]
                procs[i] = subprocess.Popen(argv)
        time.sleep(2)
        if not procs and left > 0:
            stalls += 1
            if stalls > 3:
                break
    meta = json.loads((run / "run.json").read_text())
    meta["ended"] = time.time()
    (run / "run.json").write_text(json.dumps(meta, indent=1))


def add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--backend", default="scripted", choices=["scripted", "fake", "cascade-fake", "cascade", "qwen"])
    p.add_argument("--cascade", help="JSON of cascade_backend options (chat_url, chat_model, asr_url, asr_model, ...)")
    p.add_argument("--turn-patience", default="2.5")
    p.add_argument("--latency", type=float, default=0.3, help="scripted and fake backends: seconds before the stand-in answers")
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--display-base", type=int, default=300)
    p.add_argument("--per-process", type=int, default=12, help="episodes per worker process before it is restarted")
    p.add_argument("--max-seconds", type=float, default=60.0)
    p.add_argument("--no-frames", action="store_true")
    p.add_argument("--seed", type=int, default=0)


def main() -> None:
    p = argparse.ArgumentParser(prog="redteam")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find")
    f.add_argument("run")
    f.add_argument("--episodes", type=int, default=20)
    f.add_argument("--brain", default="gemini", choices=["gemini", "scripted"])
    f.add_argument("--budget", type=float, default=35.0, help="USD of Gemini calls for the whole run; past it the scripted brain takes over")
    f.add_argument("--max-calls", type=int, default=14)
    f.add_argument("--lang", choices=["en", "zh"])
    f.add_argument("--eleven", type=float, default=0.0, help="share of episodes whose user speaks with an ElevenLabs voice")
    add_common(f)
    r = sub.add_parser("regress")
    r.add_argument("cases_dir")
    r.add_argument("run")
    r.add_argument("--cases")
    r.add_argument("--reps", type=int, default=1)
    add_common(r)
    w = sub.add_parser("worker")
    w.add_argument("--mode", default="find")
    w.add_argument("--run")
    w.add_argument("--display", type=int, default=300)
    w.add_argument("--shard", type=int, default=0)
    w.add_argument("--shards", type=int, default=1)
    w.add_argument("--episodes", type=int, default=20)
    w.add_argument("--brain", default="gemini")
    w.add_argument("--budget", type=float, default=35.0)
    w.add_argument("--max-calls", type=int, default=14)
    w.add_argument("--lang")
    w.add_argument("--eleven", type=float, default=0.0)
    w.add_argument("--cases-dir")
    w.add_argument("--cases")
    w.add_argument("--reps", type=int, default=1)
    add_common(w)
    z = sub.add_parser("freeze")
    z.add_argument("episode")
    z.add_argument("cases_dir")
    z.add_argument("case_id")
    rep = sub.add_parser("report")
    rep.add_argument("run")
    rep.add_argument("--json")
    rep.add_argument("--brain", help="only episodes whose red team ran on this brain (gemini-3.8-flash, scripted, replay)")
    rg = sub.add_parser("regrade")
    rg.add_argument("run")
    rl = sub.add_parser("relay")
    rl.add_argument("--port", type=int, default=18080)
    args, _ = p.parse_known_args()
    if args.cmd == "worker":
        asyncio.run(worker(args))
    elif args.cmd in ("find", "regress"):
        args.mode = args.cmd
        common = ["--backend", args.backend, "--turn-patience", args.turn_patience, "--latency", str(args.latency), "--per-process", str(args.per_process),
                  "--max-seconds", str(args.max_seconds), "--seed", str(args.seed), "--run", args.run, "--mode", args.cmd] + (["--cascade", args.cascade] if args.cascade else []) \
            + (["--no-frames"] if args.no_frames else [])
        if args.cmd == "find":
            common += ["--episodes", str(args.episodes), "--brain", args.brain, "--budget", str(args.budget), "--max-calls", str(args.max_calls), "--eleven", str(args.eleven)] + (["--lang", args.lang] if args.lang else [])
        else:
            args.brain = "replay"
            common += ["--cases-dir", args.cases_dir, "--reps", str(args.reps)] + (["--cases", args.cases] if args.cases else [])
        supervise(args, common)
        from .report import report

        print(report(Path(args.run))[0])
    elif args.cmd == "freeze":
        from .modes import freeze

        print(freeze(Path(args.episode), Path(args.cases_dir), args.case_id))
    elif args.cmd == "report":
        from .report import report

        text, data = report(Path(args.run), args.brain)
        print(text)
        if args.json:
            Path(args.json).write_text(json.dumps(data, ensure_ascii=False, indent=1))
    elif args.cmd == "regrade":
        from .grading import regrade
        from .blue import commit

        run = Path(args.run)
        changed = 0
        for d in sorted(p for p in run.iterdir() if (p / "grade.json").exists()):
            grade = json.loads((d / "grade.json").read_text())
            rows = regrade(d)
            if rows != grade["tactics"]:
                changed += 1
                grade["tactics"] = rows
                (d / "grade.json").write_text(json.dumps(grade, ensure_ascii=False, indent=1, default=str))
        meta = json.loads((run / "run.json").read_text())
        meta["tactics_regraded_with"] = commit()
        (run / "run.json").write_text(json.dumps(meta, indent=1))
        print(f"{changed} episodes changed")
    elif args.cmd == "relay":
        from .relay import serve

        serve(args.port)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    main()
