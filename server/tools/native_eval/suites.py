import asyncio
import gzip
import hashlib
import json
import random
import tempfile
import time
from pathlib import Path

from bench import s1, s3
from closed_loop import session
from closed_loop.tasks import S2, TASKS

from .timing import distribution, measured, rate

FROZEN = "7d72ee43fd86b766c2e75f8bc6d81f4ea9db6b9fafcd3a2f37e367334d1c30a9"
CASES = [f"RT-{i:04d}" for i in range(1, 117)]


def frozen_cases(root):
    paths = sorted(root.glob("*/case.json"))
    if [p.parent.name for p in paths] != CASES:
        raise ValueError("expected exactly RT-0001 through RT-0116")
    digest = hashlib.sha256()
    for path in paths:
        data = path.read_bytes()
        digest.update(data)
        for plan in json.loads(data)["plans"]:
            if plan["segments"]:
                wav = (path.parent / plan["audio"]).resolve()
                if not wav.is_relative_to(path.parent.resolve() / "audio"):
                    raise ValueError("missing or invalid frozen audio")
                digest.update(wav.read_bytes())
    if digest.hexdigest() != FROZEN:
        raise ValueError("find500 frozen cases or audio changed")


def append(path, row):
    with path.open("a") as f:
        print(json.dumps(row, ensure_ascii=False, allow_nan=False), file=f)


def save(out, key, timing):
    append(out / "timing.jsonl", {"episode": key, **timing})
    print(f"{out.name} {key}: {len(timing['steps'])} steps", flush=True)


async def targets(ctx, out):
    with tempfile.TemporaryDirectory() as work:
        floor = await asyncio.to_thread(s1.run_direct, ctx, "en", s1.Params(duration=10), Path(work))
    append(out / "s1.jsonl", dict(floor, cond="floor_direct", rep=0))
    rows = []
    for rep in range(3):
        with tempfile.TemporaryDirectory() as work:
            row = await s1.run_engine(ctx, "native", "en", s1.Params(seed=1 + rep), Path(work), rep,
                                      unit_seconds=ctx.native.engine.unit_seconds, waits={"result_frame_wait": 0}, task_prompt=False)
        row["cond"] = "native"
        append(out / "s1.jsonl", row)
        save(out, rep, ctx.native.last)
        if not row["finished"]:
            raise RuntimeError("S1 page ended early")
        rows.append(row)
    return {"runs": len(rows), "duration_s": sum(r["params"]["duration"] for r in rows), "floor_direct_ms": distribution(floor["reactions_ms"]),
            "reaction_ms": distribution([x for r in rows for x in r["reactions_ms"]]),
            "hits": rate(sum(r["hits"] for r in rows), sum(r["targets"] for r in rows)),
            **{k: sum(r[k] for r in rows) for k in ("missed", "open_at_end", "misclicks")}}


def loop_plan(part):
    tasks = [t.id for t in S2] if part == "s2" else [t for group in s3.LOOP.values() for t in group]
    return [(task, rep) for rep in range(3) for task in tasks]


async def closed(ctx, out, part):
    (out / "history").mkdir(parents=True)
    scores, first, done = {}, [], []
    for task, rep in loop_plan(part):
        with tempfile.TemporaryDirectory() as work:
            row = await session.run_episode(ctx, TASKS[task], ctx.native.config(), rep, Path(work))
        key = f"{task}_{rep}"
        with gzip.open(out / "history" / f"{key}.json.gz", "wt") as f:
            json.dump(row.pop("history"), f)
        row["cond"] = f"{part}_native"
        append(out / "episodes_0.jsonl", row)
        save(out, key, ctx.native.last)
        scores.setdefault(TASKS[task].level, []).append(row["success"])
        if row["commands"]:
            first.append(row["commands"][0]["received"] - row["speech_end"])
        if row["success"] and row["done_after_speech_s"] is not None:
            done.append(row["done_after_speech_s"])
    return {"tasks": len({task for task, _ in loop_plan(part)}), "success": rate(sum(map(sum, scores.values())), sum(map(len, scores.values()))),
            "first_command_s": distribution(first), "done_s": distribution(done),
            "by_level": {k: rate(sum(v), len(v)) for k, v in scores.items()}}


def replay_one(live, case):
    steps = []
    method = {"name": "native", "unit": live.engine.unit_seconds, "build": lambda _: (live.backend, "")}
    row = s3.replay.run_one(method, case, {}, steps=steps)
    return row, measured(steps, live.backend.trace, row["commands"])


async def duplex(ctx, out, clips_f):
    for case in s3.replay_cases(clips_f, s3.ITEMS, 8):
        row, timing = await asyncio.to_thread(replay_one, ctx.native, case)
        append(out / "replay.jsonl", row)
        save(out, case["id"], timing)
    await closed(ctx, out / "loop", "s3")
    return s3.table(out, rule="v2")[1]


def local_voices(find=True):
    from importlib.util import find_spec
    from voices.bank import VoiceBank, home, read_specs
    from voices.engines.piper import Engine, available

    if not available():
        raise RuntimeError("install piper-tts (voices.engines.piper imports piper_tts, not piper)")
    modules = ["onnxruntime"] + (["g2pw", "sentence_stream", "unicode_rbnf", "transformers", "pypinyin"] if find else [])
    missing = [m for m in modules if find_spec(m) is None]
    if missing:
        raise RuntimeError(f"missing Python modules for local Piper: {', '.join(missing)}")
    ids = ["piper-lessac"] + (["piper-ryan", "piper-huayan", "piper-chaowen"] if find else [])
    voices = {v.id: v for v in read_specs() if v.engine == "piper"}
    specs = [voices[v] for v in ids]
    assets = [home() / "piper" / (v.params["model"] + suffix) for v in specs for suffix in (".onnx", ".onnx.json")]
    if find:
        root = home() / "acoustics"
        index = json.loads((root / "index.json").read_text())
        if not index["rirs"] or not {"office", "cafe", "room"} <= {r["kind"] for r in index["noises"]}:
            raise ValueError(f"incomplete acoustic assets in {root}")
        assets.extend(root / r["path"] for r in index["rirs"] + index["noises"])
    for path in assets:
        if not path.is_file() or not path.stat().st_size:
            raise FileNotFoundError(f"pre-stage local voice asset: {path}")
    return VoiceBank(specs, {"piper": Engine()})


async def red(ctx, out, part, args, blue):
    from redteam.blue import BlueConfig
    from redteam.brain import ReplayBrain, ScriptedBrain
    from redteam.card import make_card
    from redteam.episode import Episode, EpisodeConfig
    from redteam.goals import Menu
    from redteam.modes import Bandit, finished, load_case
    from redteam.report import report
    from voices import VoiceBank

    frozen = part == "regress"
    bank = VoiceBank([], {}) if frozen else local_voices()
    meta = {"run_id": part, "mode": part, "started": time.time(), "blue": blue, "red": {"brain": "replay" if frozen else "scripted"},
            "cases_dir": str(args.cases_dir.resolve()) if frozen else None}
    (out / "run.json").write_text(json.dumps(meta))
    ids = [f"{case}_r0" for case in CASES] if frozen else [f"e{i:04d}" for i in range(args.find_episodes)]
    for i, eid in enumerate(ids):
        source = None
        if frozen:
            source = args.cases_dir / CASES[i]
            card, plans = load_case(source)
            card.id, card.blue = eid, blue
        else:
            rng = random.Random(f"{args.seed}:{eid}")
            arm = Bandit(finished(out)).draw(rng)
            card = make_card(rng, eid, lang="zh" if i % 2 else "en", bank=bank, red_model="scripted", blue=blue, eleven_share=0, **arm)
            card.arm = arm
        menus = [Menu.of(TASKS[s.task_id]) for s in card.segments]
        brain = ReplayBrain(plans) if frozen else ScriptedBrain(card, menus, rng)
        cfg = BlueConfig(backend="native", unit_seconds=ctx.native.engine.unit_seconds)
        episode = Episode(ctx, card, brain, menus, cfg, out / eid, EpisodeConfig(max_seconds=60), bank)
        episode.source = source
        await episode.run()
        save(out, eid, ctx.native.last)
    meta["ended"] = time.time()
    (out / "run.json").write_text(json.dumps(meta))
    text, data = report(out)
    (out / "report.txt").write_text(text)
    if data["episodes"] != len(ids) or data["ungraded"]:
        raise RuntimeError("incomplete red-team run")
    if frozen:
        if len(data["regress"]) != len(CASES):
            raise RuntimeError("incomplete regression")
        for k in ("same_failure", "any_failure"):
            data[k] = rate(sum(r[k] for r in data["regress"]), len(CASES))
    return data
