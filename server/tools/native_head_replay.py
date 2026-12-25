"""Paired 200 ms readouts on recorded inputs. Open loop, never desktop success or latency."""

import argparse
import hashlib
import os
import sys
from copy import deepcopy
from pathlib import Path

if __name__ == '__main__':
    server = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(server / 'src'), str(server / 'tools')]

from native_action import CONFIG, SIZES, Layout, Policy, make_head
from native_action_coverage import summarize_splits
from native_action_data import episodes
from native_contrast import ROUTES
from native_contrast_cases import fingerprint as step_signature
from native_data.episode import dump, require
from native_data.isolation import Boundary
from native_data.recordings import fingerprint
from native_head_fit import optimize, roundtrip
from native_head_replay_stats import metrics, wait_control
from sd_server.native.base import load_base
from sd_server.native.layout import WAIT, check_target
from sd_server.native.minicpm_encoder import MiniCPMEncoder

SEED = 73
SPLITS = ('train', 'dev')
PREDICTION = ('raw', 'line', 'invalid', 'interrupted', 'terminated', 'ids', 'bank', 'committed', 'observed', 'cached')


def observations(ep):
    return hashlib.sha256(dump(list(map(step_signature, ep.observations))).encode()).hexdigest()


def prepare(data, regression):
    require(CONFIG.step_seconds == 0.2, 'expected 200 ms layout')
    require(regression.is_file(), 'need exclusion manifest')
    boundary = Boundary.load(regression)
    raw = {s: tuple(episodes(data, s, boundary)) for s in SPLITS}
    coverage = summarize_splits(raw)
    cohort = {s: tuple(ep for ep in raw[s] if ep.eligible) for s in SPLITS}
    for split, selected in cohort.items():
        require(selected, f'no eligible {split} recordings')
        report = coverage[split]
        report['raw_sha256'] = fingerprint([ep.path for ep in raw[split]])
        report['eligible_sha256'] = fingerprint([ep.path for ep in selected])
        report['observations_sha256'] = {ep.path.name: observations(ep) for ep in selected}
        report['wait_control'] = wait_control(selected, report['eligible']['all_wait'])
    return cohort, dict(seed=SEED, routes=ROUTES, layout=CONFIG.manifest(),
                        regression_sha256=hashlib.sha256(regression.read_bytes()).hexdigest(), coverage=coverage,
                        protocol='open_loop_recorded_results', train_role='memorization', dev_role='diagnostic')


def preflight(enc, episode):
    layout = Layout(enc, 'R2', 'none')
    used = 0
    for step, target in episode.samples():
        if target.kind == 'text':
            ids = check_target(target.line, enc)
            decoded = enc.tokenizer.decode(ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
            require(decoded == target.line and len(ids + enc.end) <= enc.config.max_output,
                    'text cannot round-trip within output budget')
        used += sum(len(b.ids) for b in layout.observe(step))
        require(used + len(enc.readout) + enc.config.max_output <= enc.config.context,
                'insufficient context for worst-case autonomous replay')
        layout.commit(WAIT)
        used += max(3, enc.config.max_output)


def frozen(model):
    count = 0
    for name, p in model.named_parameters():
        require(not p.requires_grad and p.grad is None, f'unexpected backbone gradient or trainability: {name}')
        count += p.numel()
    require(count, 'missing backbone parameters')
    return count


def fit(model, processor, initial, route, train, counts):
    import torch

    head = deepcopy(initial)
    data = [[] for _ in SIZES]
    with torch.no_grad():
        for episode in train:
            require(episode.path.parent.name == 'train', 'only train may enter fitting')
            slots = episode.teacher_forced(Policy(model, processor, head, route))
            for dst, src in zip(data, slots, strict=True):
                dst.extend(src)
    require(list(map(len, data)) == [counts[k] for k in ('kind', 'x', 'y')], 'incorrect loss denominators')
    frozen(model)
    info = optimize(head, data)
    info['frozen_backbone_parameters'] = frozen(model)
    require(torch.equal(head.table, initial.table), 'input embeddings changed')
    return head, info


def predict(model, processor, head, route, cohort):
    predictions = {}
    for ep in cohort:
        rows = ep.predict(Policy(model, processor, head, route))
        predictions[ep.path.name] = [{k: row[k] for k in PREDICTION} for row in rows]
    return predictions


def compare(model, processor, initial, trained, restored, route, cohort, hashes):
    control = deepcopy(initial)
    control.center.copy_(trained.center)
    before = predict(model, processor, trained, route, cohort)
    after = predict(model, processor, restored, route, cohort)
    require(before == after, 'reloaded predictions or cache history differ')
    zero = predict(model, processor, control, route, cohort)
    require({ep.path.name: observations(ep) for ep in cohort} == hashes, 'replay observations changed')
    return (dict(untrained=metrics(cohort, zero), trained=metrics(cohort, after), same_replay=True),
            dict(untrained=zero, trained=after))


def run(args, cohort, report):
    os.environ['HF_HUB_OFFLINE'] = '1'
    import torch
    import transformers

    require(args.model.is_dir(), 'local model directory required')
    require(not args.out.resolve().is_relative_to(args.data.resolve()), 'output inside recordings')
    train = report['coverage']['train']
    counts = train['eligible']['loss_counts']
    require(counts['x'] >= 2, 'need multiple train clicks for centered coordinate gradients')
    args.out.mkdir()
    torch.manual_seed(SEED)
    model, processor = load_base(args.model.resolve())
    model.eval().requires_grad_(False)
    frozen(model)
    report.update(revision=args.revision, torch=torch.__version__, transformers=transformers.__version__,
                  gpu=torch.cuda.get_device_name(), gpu_use=args.gpu_use, runs={})
    with torch.no_grad():
        for selected in cohort.values():
            for ep in selected:
                preflight(MiniCPMEncoder(model, processor, CONFIG), ep)
    enc = MiniCPMEncoder(model, processor, CONFIG)
    torch.manual_seed(SEED)
    initial = make_head(enc)
    heads = {}
    for route in ROUTES:
        head, info = fit(model, processor, initial, route, cohort['train'], counts)
        heads[route] = head
        report['runs'][route] = dict(fit=info)
    for route, head in heads.items():
        restored, digest = roundtrip(enc, head, route, args.out / f'{route}.safetensors', seed=SEED,
                                     revision=args.revision, train_sha256=train['eligible_sha256'])
        result = report['runs'][route]
        result.update(sha256=digest, same_weights=True)
        with torch.no_grad():
            for split in SPLITS:
                result[split], trace = compare(model, processor, initial, head, restored, route, cohort[split],
                                               report['coverage'][split]['observations_sha256'])
                (args.out / f'{route}-{split}.json').write_text(dump(trace))
    frozen(model)
    (args.out / 'report.json').write_text(dump(report))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_subparsers(dest='mode', required=True)
    check = modes.add_parser('check', allow_abbrev=False)
    experiment = modes.add_parser('run', allow_abbrev=False)
    for sub in (check, experiment):
        sub.add_argument('--data', type=Path, required=True)
        sub.add_argument('--regression', type=Path, required=True)
    experiment.add_argument('--out', type=Path, required=True)
    experiment.add_argument('--model', type=Path, required=True)
    experiment.add_argument('--revision', required=True)
    experiment.add_argument('--gpu-use', choices=('exclusive', 'shared'), required=True)
    args = parser.parse_args()
    cohort, report = prepare(args.data, args.regression)
    if args.mode == 'run':
        run(args, cohort, report)
    print(dump(report), end='')


if __name__ == '__main__':
    main()
