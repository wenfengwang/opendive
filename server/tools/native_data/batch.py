import argparse
import asyncio
import fcntl
import hashlib
import json
import multiprocessing
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

if __name__ in ("__main__", "__mp_main__"):
    sys.path[:0] = [str(Path(__file__).resolve().parents[i] / name) for i, name in ((1, ""), (2, "src"))]

from closed_loop.world import SPECS
from native_data import clarify_pairs, focus_pairs, isolation
from native_data.capture import Browser, audit, record
from native_data.cues import cue_scene
from native_data.duplex_dev import duplex_scene
from native_data.episode import dump, require, samples
from native_data.feedback_pairs import feedback_scene
from native_data.isolation import Boundary, Excluded
from native_data.recordings import read_steps
from native_data.script import scenario
from native_data.sound import bank_for, clips_for, synthesize

TRAIN_PAIRS = {"feedback_pairs": feedback_scene, "focus_pairs": focus_pairs.focus_scene, "clarify_pairs": clarify_pairs.clarify_scene}
GROUPS = {"focus_pairs": focus_pairs, "clarify_pairs": clarify_pairs}
PILOT_REUSE = ("cues", "train")
PARTITION_RULES = "kokoro-identity-v1"


def train_mode(args):
    modes = [mode for mode in TRAIN_PAIRS if getattr(args, mode, None) is not None]
    require(len(modes) <= 1, "choose one dialogue generator")
    return modes[0] if modes else None


def plan_digest(exclude, report):
    policy = dict(rules=PARTITION_RULES, pilot_reuse=PILOT_REUSE,
                  identities={k: isolation.voice_identity(k) for k in isolation.KOKORO_BY_ID},
                  pool=[(v.id, v.lang) for v in isolation.VOICES])
    return hashlib.sha256(exclude.read_bytes() + dump([policy, report]).encode()).hexdigest()


def partition_seeds(args, mode):
    plan = json.loads(getattr(args, mode).read_text())
    digest = plan.pop("plan_digest", None)
    require(digest == plan_digest(args.exclude, plan), "changed partition, voice policy or exclusion manifest; recompute the plan")
    require(mode in plan, "missing dialogue partition")
    report = plan[mode]
    if args.action in ("record", "audit"):
        require("speech_passed" in report, "recheck partition with speech cache first")
    expected = sum(report.get("speech_passed", report["selected"]).values())
    seeds = []
    for start, count in report["start_count"]:
        require(type(start) is int and start >= 0 and type(count) is int and 0 < count <= expected - len(seeds), "invalid seed range")
        require(mode != "duplex_dev" or count == 1, "invalid development seed range")
        seeds.extend(range(start, start + count))
    require(seeds and seeds == sorted(set(seeds)) and len(seeds) == expected, "incomplete dialogue plan")
    if mode in GROUPS:
        require(GROUPS[mode].complete(seeds) == report["eligible_groups"], "changed training groups")
    return tuple(seeds)


def duplex_seeds(args):
    return partition_seeds(args, "duplex_dev")


def planned(args, seed, boundary):
    mode = train_mode(args)
    if mode:
        require(not args.cues and not getattr(args, "duplex_dev", None), "choose one dialogue generator")
        require(seed in getattr(args, mode), f"seed outside {mode.removesuffix('_pairs')} partition")
        return TRAIN_PAIRS[mode](seed, boundary, split=args.split)
    if getattr(args, "duplex_dev", False):
        require(not args.cues, "choose one dialogue generator")
        require(seed in args.duplex_dev, "seed outside development partition")
        return duplex_scene(seed, boundary, split=args.split)
    return (cue_scene if args.cues else scenario)(seed, boundary, split=args.split)


def scenes(args, boundary, counts, lane=0, log=None):
    mode = train_mode(args)
    seeds = getattr(args, mode) if mode else getattr(args, "duplex_dev", None) or range(args.start, args.start + args.count)
    for seed in seeds[lane::args.workers]:
        SPECS.clear()
        try:
            yield planned(args, seed, boundary)
        except Excluded as e:
            counts[str(e)] += 1
            if log is not None:
                log.write(dump(dict(seed=seed, rejected=str(e))))


def summary(scene):
    return f"{scene.task.tier}/{scene.task.lang}/{scene.tactic}"


def verify(args, boundary):
    directory = args.out / args.split
    counts = Counter()
    group = GROUPS.get(train_mode(args))
    seen, pivots, decisions = set(), {}, {}
    for root in sorted(directory.glob("native-*")):
        SPECS.clear()
        meta = json.loads((root / "meta.json").read_text())
        require(meta["id"] == root.name and meta["split"] == directory.name, "wrong directory")
        scene = planned(args, meta["seed"], boundary)
        require(meta == scene.metadata(args.seconds), "metadata mismatch; check dialogue generator and output directory")
        proof = args.out / "private" / (root.name + ".json.gz")
        steps = audit(root, proof, scene, clips_for(scene, args.clips), boundary, args.seconds, counts)
        counts["steps"] += steps
        counts["verified_clips"] += len(scene.lines)
        counts[summary(scene)] += 1
        counts["episodes"] += 1
        if group:
            group.check_recording(scene, read_steps(root), pivots, decisions)
            seen.add(scene.seed)
    if group and args.action == "audit":
        group.complete(seen)
    print(dump({"audited": counts}), flush=True)
    return counts["steps"]


def run_lane(args, lane, progress):
    boundary = Boundary.load(args.exclude)
    counts = Counter()
    display = args.display_base + lane
    require(not Path(f"/tmp/.X11-unix/X{display}").exists(), "display already in use")
    log = args.out / "private" / f"{args.split}-{display}.jsonl"
    with Browser(display) as driver, asyncio.Runner() as loop, log.open("a") as f:
        for scene in scenes(args, boundary, counts, lane, f):
            if args.steps and progress.value >= args.steps:
                break
            meta = scene.metadata(args.seconds)
            if (args.out / args.split / meta["id"]).exists():
                continue
            require(shutil.disk_usage(args.out).free > 5 * 1024**3, "less than 5 GiB free")
            try:
                clips = clips_for(scene, args.clips)
                loop.run(driver.open(scene))
                try:
                    steps = loop.run(record(driver, scene, clips, boundary, args.seconds, args.out))
                finally:
                    driver.reset()
            except Excluded as e:
                counts[str(e)] += 1
                f.write(dump(dict(seed=scene.seed, rejected=str(e))))
            else:
                with progress.get_lock():
                    progress.value += steps
                    total = progress.value
                counts[summary(scene)] += 1
                f.write(dump(dict(seed=scene.seed, steps=steps, total=total)))
                print(f"{meta['id']} {steps} steps, total {total}", flush=True)
            finally:
                f.flush()
    print(dump({f"lane-{lane}": counts}), flush=True)


def collect(args, previous):
    if args.steps and previous >= args.steps:
        return
    context = multiprocessing.get_context("spawn")
    progress = context.Value("q", previous)
    workers = [context.Process(target=run_lane, args=(args, lane, progress)) for lane in range(args.workers)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    require(all(p.exitcode == 0 for p in workers), "recording lane failed")
    require(progress.value > 0 and progress.value >= args.steps, "not enough steps; extend seed range")


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("action", choices=("exclude", "plan", "speech", "record", "audit"))
    parser.add_argument("--exclude", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--clips", type=Path)
    parser.add_argument("--split", choices=("train", "dev", "holdout"), default="train")
    parser.add_argument("--start", type=int)
    parser.add_argument("--count", type=int)
    parser.add_argument("--steps", type=int, default=0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--display-base", type=int, default=150)
    parser.add_argument("--seconds", type=float, default=0.2)
    parser.add_argument("--cues", action="store_true", help="matched listening dialogues; use a separate train output root")
    parser.add_argument("--duplex-dev", type=Path, metavar="PLAN", help="private partition --ranges report; separate dev output root")
    pairs = parser.add_mutually_exclusive_group()
    for mode in TRAIN_PAIRS:
        pairs.add_argument("--" + mode.replace("_", "-"), type=Path, metavar="PLAN",
                           help="private partition --ranges report; separate training root")
    args = parser.parse_args()
    mode = train_mode(args)
    if mode:
        if mode in GROUPS and args.steps:
            parser.error("record whole groups without --steps")
        if args.split != "train" or args.action == "exclude" or args.cues or args.duplex_dev or args.seconds != .2:
            parser.error(f"--{mode.replace('_', '-')} requires train, 0.2 s steps and no other dialogue generator or exclude")
        if args.start is not None or args.count is not None or not args.exclude.is_file():
            parser.error("use the frozen manifest and partition ranges only, not --start or --count")
        setattr(args, mode, partition_seeds(args, mode))
    if args.duplex_dev:
        if args.split != "dev" or args.action == "exclude" or args.cues or args.seconds != .2:
            parser.error("--duplex-dev requires --split dev, 0.2 s steps and no --cues or exclude")
        if args.start is not None or args.count is not None or not args.exclude.is_file():
            parser.error("use the frozen manifest and partition ranges only, not --start or --count")
        args.duplex_dev = duplex_seeds(args)
    args.start = 0 if args.start is None else args.start
    args.count = 100 if args.count is None else args.count
    if args.cues and (args.split != "train" or args.action == "exclude"):
        parser.error("--cues is for training plan/speech/record/audit only")
    require(args.start >= 0 and args.count > 0 and args.steps >= 0, "invalid range")
    require(args.workers == 1 or (args.action == "record" and 1 <= args.workers <= len(os.sched_getaffinity(0)) // 2), "invalid worker count")
    require(samples(args.seconds) % 16 == 0, "record at whole milliseconds")
    if args.action in ("speech", "record", "audit") and args.clips is None:
        parser.error("--clips required")
    if args.action in ("exclude", "record", "audit") and args.out is None:
        parser.error("--out required")
    boundary = Boundary.load(args.exclude)
    if args.action == "exclude":
        boundary.export(args.out)
        return
    if args.action in ("record", "audit"):
        if args.action == "record":
            (args.out / "private").mkdir(parents=True, exist_ok=True)
        with (args.out / "private" / f"{args.split}.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            previous = verify(args, boundary)
            if args.action == "record":
                collect(args, previous)
            else:
                require(previous > 0 and previous >= args.steps, "step target not met")
        return
    if args.action == "speech":
        from voices.check import WhisperChecker
        from voices.engines.kokoro import Engine
        bank = bank_for(args.clips, Engine())
        checker = WhisperChecker()
    counts = Counter()
    unique = set()
    for scene in scenes(args, boundary, counts):
        counts[summary(scene)] += 1
        counts["episodes"] += 1
        unique.update(line.key for line in scene.lines.values())
        if args.action == "speech":
            synthesize(scene, args.clips, bank, checker)
            try:
                clips_for(scene, args.clips)
            except Excluded as e:
                counts[str(e)] += 1
            else:
                counts["speech_passed_episodes"] += 1
    print(dump(dict(counts=counts, unique_clips=len(unique))))


if __name__ == "__main__":
    main()
