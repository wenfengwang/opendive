"""Run from server with PYTHONPATH=src:tools python -m native_eval OUT ..."""

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import platform
import time
from dataclasses import asdict
from pathlib import Path

from bench.run_scorecard import version
from closed_loop.desktop import Desktop
from closed_loop.session import Context
from closed_loop.tts import load
from closed_loop.worker import ignore_double_close
from sd_server.native.minicpm_encoder import LayoutConfig

from . import suites
from .timing import Live, summary

DEFAULT = ("s1", "s2", "s3", "regress", "find")


def arguments(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--parts", nargs="+", choices=(*DEFAULT, "osworld"), default=DEFAULT)
    p.add_argument("--backend", choices=["native"], default="native")
    p.add_argument("--model", type=Path, required=True)
    p.add_argument("--model-version", required=True)
    p.add_argument("--native-checkpoint", type=Path)
    p.add_argument("--native-layout", choices=("turns", "segments"), default="turns")
    p.add_argument("--unit-seconds", type=float, default=0.2)
    p.add_argument("--native-max-output", type=int, default=48)
    p.add_argument("--gpu-use", choices=("exclusive", "shared"), required=True)
    p.add_argument("--display", type=int, default=281)
    p.add_argument("--clips", type=Path)
    p.add_argument("--clips-f", type=Path)
    p.add_argument("--cases-dir", type=Path)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--find-episodes", type=int, default=500)
    p.add_argument("--osworld-manifest", type=Path)
    p.add_argument("--osworld-command", type=json.loads, help="JSON argv for the OSWorld stdio client")
    args = p.parse_args(argv)
    parts = set(args.parts)
    if len(parts) != len(args.parts) or not 0.1 <= args.unit_seconds <= 0.25 or args.native_max_output < 1 or not 1 <= args.find_episodes <= 10000:
        p.error("invalid parts, step, token or episode count")
    if (parts.intersection(DEFAULT[:3]) and not args.clips) or ("s3" in parts and not args.clips_f) or ("regress" in parts and not args.cases_dir):
        p.error("S1–S3 need --clips, S3 needs --clips-f, regress needs --cases-dir")
    if "osworld" in parts and not (args.osworld_manifest and isinstance(args.osworld_command, list) and args.osworld_command and all(isinstance(x, str) for x in args.osworld_command)):
        p.error("OSWorld needs --osworld-manifest and --osworld-command (JSON argv)")
    return args


def fingerprint(root, files):
    h = hashlib.sha256()
    for path in sorted(files):
        h.update(str(path.relative_to(root)).encode() + b"\0")
        with path.open("rb") as f:
            h.update(hashlib.file_digest(f, "sha256").digest())
    return h.hexdigest()


def inputs(args):
    if not args.model.is_dir():
        raise ValueError("--model must point at a local model directory")
    info = {}
    if args.native_checkpoint:
        root = args.native_checkpoint
        LayoutConfig.load(root, layout=args.native_layout, step_seconds=args.unit_seconds, max_output=args.native_max_output)
        weights = root / "adapter" / "adapter_model.safetensors"
        info["checkpoint_sha256"] = fingerprint(root, [weights, *root.rglob("*.json")])
    for root, key in ((args.clips, "index.json"), (args.clips_f, "clips.json")):
        if root is None:
            continue
        index = root / key
        clips = json.loads(index.read_text())
        files = [root / (v if key == "index.json" else v["file"]) for v in clips.values()]
        if not files or any(f.name.startswith("tone") for f in files):
            raise ValueError("empty or stand-in clips are not evaluation data")
        if key == "clips.json":
            required = set(suites.s3.cast.all_texts())
        else:
            required = {suites.s1.S1_UTTERANCE["en"]} if "s1" in args.parts else set()
            for part in {"s2", "s3"}.intersection(args.parts):
                for task, _ in suites.loop_plan(part):
                    t = suites.TASKS[task]
                    required.update(x for x in (t.utterance, t.cue) if x)
        if required - clips.keys():
            raise ValueError(f"{index}: {len(required - clips.keys())} required clips missing")
        info[key + "_and_wavs_sha256"] = fingerprint(root, [index, *files])
    if "regress" in args.parts:
        suites.frozen_cases(args.cases_dir)
        info["regress_sha256"] = suites.FROZEN
    if "find" in args.parts or "osworld" in args.parts:
        voices = suites.local_voices(find="find" in args.parts).voices
        for v in voices:
            try:
                v.synthesize("Hello." if v.lang == "en" else "你好。")
            except Exception as exc:
                raise RuntimeError(f"failed to preflight {v.id} before loading the native backend") from exc
        info["piper"] = [v.id for v in voices]
    return info


def make_backend(args):
    from sd_server.native.backend import NativeBackend

    return NativeBackend(str(args.model.resolve()), checkpoint=args.native_checkpoint, layout=args.native_layout,
                         step_seconds=args.unit_seconds, max_new_tokens=args.native_max_output)


def versions():
    result = {"python": platform.python_version()}
    for name in ("torch", "torchaudio", "transformers", "minicpmo-utils", "peft", "aiortc", "piper-tts"):
        try:
            result[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            result[name] = None
    return result


def timings(path, unit, episodes):
    with path.open() as f:
        result = summary((json.loads(line) for line in f), unit)
    if result["episodes"] != episodes:
        raise RuntimeError(f"{path}: {result['episodes']} timed episodes but {episodes} scored")
    return result


async def run_part(ctx, part, args, blue):
    out = args.out / part
    out.mkdir()
    if part == "s1":
        score = await suites.targets(ctx, out)
        episodes = score["runs"]
    elif part == "s2":
        score = await suites.closed(ctx, out, part)
        episodes = score["success"]["n"]
    elif part == "s3":
        score = await suites.duplex(ctx, out, args.clips_f)
        replay = sum(score[item]["n"] for item in suites.s3.REPLAY)
        loop = sum(score[item]["n"] for item in suites.s3.LOOP)
        return {"score": score, "replay_timing": timings(out / "timing.jsonl", args.unit_seconds, replay),
                "loop_timing": timings(out / "loop" / "timing.jsonl", args.unit_seconds, loop)}
    elif part == "osworld":
        from .osworld import run

        score = await run(ctx.native, out, args)
        episodes = score["n"]
    else:
        score = await suites.red(ctx, out, part, args, blue)
        episodes = score["episodes"]
    return {"score": score, "timing": timings(out / "timing.jsonl", args.unit_seconds, episodes)}


async def main(args):
    info = inputs(args)
    args.out.mkdir(parents=True, exist_ok=False)
    run = {"started_wall": time.time(), "commit": version(), "versions": versions(), "inputs": info, "workers": 1,
           "options": {k: v for k, v in vars(args).items() if k != "osworld_command"}, "results": {}, "complete": False}

    def save():
        tmp = args.out / "run.tmp"
        tmp.write_text(json.dumps(run, default=str, allow_nan=False, indent=1, ensure_ascii=False))
        tmp.replace(args.out / "run.json")

    save()
    backend = make_backend(args)
    try:
        run["native_layout"] = backend.config.layout
        if run["native_layout"] != args.native_layout:
            raise ValueError(f"requested native layout {args.native_layout}, backend loaded {run['native_layout']}")
        from torch import cuda

        live = Live(backend, args.unit_seconds)
        run.update(engine=asdict(live.engine), gpu=cuda.get_device_name(), device=cuda.current_device(), total_bytes=cuda.mem_get_info()[1])
        blue = {"backend": "native", "commit": run["commit"], "model": args.model_version, "checkpoint": info.get("checkpoint_sha256"),
                "native_layout": run["native_layout"], "engine": run["engine"]}
        asyncio.get_running_loop().set_exception_handler(ignore_double_close)
        for part in args.parts:
            run["active"] = part
            save()
            cuda.reset_peak_memory_stats()
            started = time.time()
            desktop = None if part == "osworld" else Desktop(args.display)
            ctx = Context(desktop, load(args.clips) if part in DEFAULT[:3] else {}) if desktop else None
            try:
                if desktop:
                    desktop.start()
                    await ctx.start()
                else:
                    from types import SimpleNamespace
                    ctx = SimpleNamespace()
                ctx.native = live
                result = await run_part(ctx, part, args, blue)
                result.update(started_wall=started, ended_wall=time.time(), peak_allocated_bytes=cuda.max_memory_allocated(),
                              peak_reserved_bytes=cuda.max_memory_reserved(), free_bytes_at_end=cuda.mem_get_info()[0])
                run["results"][part] = result
            finally:
                if desktop:
                    try:
                        await ctx.stop()
                    finally:
                        desktop.stop()
            save()
        run.update(complete=True, active=None)
    finally:
        if hasattr(backend, "close"):
            backend.close()
        run["ended_wall"] = time.time()
        save()


if __name__ == "__main__":
    asyncio.run(main(arguments()))
