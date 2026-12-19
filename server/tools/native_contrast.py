"""Isolated 200 ms sound-gate experiment, not a speech or desktop benchmark.

python -I server/tools/native_contrast.py check --seed 73
python -I server/tools/native_contrast.py run --model DIR --out NEW_DIR --revision SHA --gpu-use exclusive
python -I server/tools/native_contrast.py stats NEW_DIR/evidence.jsonl

Single: one yellow disk, either tone clicks it. Original 4x3 vs redistributed lead-in.
Choice: low/high selects yellow/mint; compare only fixed vs variable within this task.
Lead counts whole silent steps; 1 is the fixed reference, 3 and 4 unseen by both arms.
Recombined uses seen axes in unseen pairs; novel uses neither axis. No feedback in free replay.
"""

import argparse
import hashlib
import json
import random
import sys
from dataclasses import asdict
from pathlib import Path

if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "src")]

from native_action import CONFIG, KIND, SIZES, Policy, make_head
from native_contrast_cases import ARMS, SAMPLES, Trial, audit, evaluation, training
from native_contrast_stats import summarize
from native_head_stats import fraction
from sd_server.native.base import REVISION, load_base
from sd_server.native.minicpm_encoder import MiniCPMEncoder

ROUTES = ("R1", "R2")


def check(seed):
    if CONFIG.step_seconds != 0.2 or SAMPLES != 3200:
        raise ValueError("unexpected layout")
    report = {}
    for task, arms in ARMS.items():
        prefixes = {}
        train = {arm: audit(training(seed, arm), prefixes) for arm in arms}
        a, b = train.values()
        if any(a[k] != b[k] for k in ("episodes", "steps", "clicks", "silent")) or a["lead_1"] != a["clicks"]:
            raise ValueError("unmatched training arms")
        episodes = (((step, t.gold(i)) for i, step in enumerate(t.steps())) for t in evaluation(task))
        test = audit(episodes, prefixes, train=False)
        report[task] = dict(train=train, test=test, distinct_prefixes=len(prefixes))
    return report


def wait_control(task):
    slices = summarize(task).values()
    result = {}
    for key in ("silent_click", "early", "no_postcue_click", "strict"):
        cells = [s[key] for s in slices if key in s]
        result[key] = fraction(sum(cell[0] for cell in cells), sum(cell[1] for cell in cells))
    return result


def fit(model, processor, enc, route, seed, arm, file):
    import torch
    from safetensors.torch import load_file, save_file

    torch.manual_seed(seed)
    head = make_head(enc)
    data = [[], [], []]
    with torch.no_grad():
        for episode in training(seed, arm):
            teacher = Policy(model, processor, head, route)
            teacher.collect = data
            for step, line in episode:
                teacher.forced = line
                teacher.decide(step)
    features = [torch.stack([h for h, _ in slot]).float() for slot in data]
    targets = [torch.tensor([y for _, y in slot], device=head.table.device) for slot in data]
    for i, h in enumerate(features):
        head.center[i].copy_(h.mean(0))
    optim = torch.optim.AdamW(head.parameters(), lr=0.04)
    trace = []
    for n in range(101):
        losses = [torch.nn.functional.cross_entropy(head(i, h), targets[i]) for i, h in enumerate(features)]
        if n in (0, 1, 10, 50, 100):
            trace.append(dict(step=n, losses=[x.item() for x in losses]))
        if n < 100:
            optim.zero_grad(set_to_none=True)
            sum(losses).backward()
            optim.step()
    save_file(head.state_dict(), str(file))
    restored = make_head(enc)
    restored.load_state_dict(load_file(str(file), device=str(head.table.device)), strict=True)
    if not all(torch.equal(x, restored.state_dict()[k]) for k, x in head.state_dict().items()):
        raise RuntimeError("weight round trip failed")
    return restored, dict(trace=trace, counts=list(map(len, data)), sha256=hashlib.sha256(file.read_bytes()).hexdigest())


def conditions(task):
    return [(arm, route) for arm in ARMS[task] for route in ROUTES]


def reduce_log(log):
    if not log or log[0]["case"] != "environment" or log[-1]["case"] != "complete":
        raise ValueError("incomplete run")
    env = log[0]
    if env["schedule"] != check(env["seed"]):
        raise ValueError("different fixtures")
    stats = {"environment": env, "wait": {task: summarize(task) for task in ARMS}, "runs": {}}
    expected = {(arm, route): task for task in ARMS for arm, route in conditions(task)}
    fits = {}
    trials = {key: {} for key in expected}
    for record in log[1:-1]:
        key = record["arm"], record["route"]
        if record["case"] == "fit" and key not in fits:
            data = env["schedule"][expected[key]]["train"][key[0]]
            if record["counts"] != [data["steps"], data["clicks"], data["clicks"]]:
                raise ValueError("incorrect training denominators")
            fits[key] = record
        elif record["case"] == "replay" and key in fits:
            t = Trial(**record["trial"])
            if t in trials[key]:
                raise ValueError("duplicate trial")
            trials[key][t] = record["records"]
        else:
            raise ValueError("unexpected record")
    if fits.keys() != expected.keys():
        raise ValueError("missing condition")
    for key, task in expected.items():
        stats["runs"]["/".join(key)] = dict(fit=fits[key], slices=summarize(task, trials[key]))
    return stats


def run(args):
    import torch
    import transformers
    from native_head import PERIOD, clock

    if not args.model.is_dir() or PERIOD != CONFIG.step_seconds:
        raise ValueError("need local model and matched clock")
    schedule = check(args.seed)
    args.out.mkdir()
    model, processor = load_base(args.model.resolve())
    model.requires_grad_(False)
    enc = MiniCPMEncoder(model, processor, CONFIG)
    evidence = args.out / "evidence.jsonl"
    with evidence.open("x", buffering=1) as log:
        def save(**record):
            print(json.dumps(record, allow_nan=False), file=log)

        save(case="environment", seed=args.seed, schedule=schedule, model=REVISION, revision=args.revision,
             gpu=torch.cuda.get_device_name(), gpu_use=args.gpu_use, torch=torch.__version__,
             transformers=transformers.__version__, layout=CONFIG.manifest(), kind=KIND, sizes=SIZES)
        for task in ARMS:
            heads = {}
            order = conditions(task)
            for key in order:
                arm, route = key
                file = args.out / f"{arm}-{route}.safetensors"
                heads[key], info = fit(model, processor, enc, route, args.seed, arm, file)
                save(case="fit", arm=arm, route=route, **info)
            trials = list(evaluation(task))
            random.Random(args.seed).shuffle(trials)
            with torch.inference_mode():
                for trial in trials:
                    for arm, route in order:
                        policy = Policy(model, processor, heads[arm, route], route)
                        stream = [(step, None) for step in trial.steps()]
                        rows = clock(policy, stream)
                        save(case="replay", arm=arm, route=route, trial=asdict(trial), records=rows)
                    order = order[1:] + order[:1]
        save(case="complete", peak_bytes=torch.cuda.max_memory_allocated())
    return reduce_log(read_log(evidence))


def read_log(path):
    with path.open() as f:
        return [json.loads(line) for line in f]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    modes = parser.add_subparsers(dest="mode", required=True)
    cpu = modes.add_parser("check")
    gpu = modes.add_parser("run")
    for sub in (cpu, gpu):
        sub.add_argument("--seed", type=int, default=73)
    gpu.add_argument("--model", type=Path, required=True)
    gpu.add_argument("--out", type=Path, required=True)
    gpu.add_argument("--revision", required=True)
    gpu.add_argument("--gpu-use", choices=("exclusive", "shared"), required=True)
    modes.add_parser("stats").add_argument("evidence", type=Path)
    args = parser.parse_args()
    if args.mode == "check":
        result = dict(seed=args.seed, schedule=check(args.seed), wait={task: wait_control(task) for task in ARMS})
    elif args.mode == "stats":
        result = reduce_log(read_log(args.evidence))
    else:
        result = run(args)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
