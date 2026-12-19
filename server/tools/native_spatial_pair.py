"""Paired pre-resampler readout, one offline GPU, original choice schedule and clock."""

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import replace
from pathlib import Path

if __name__ == '__main__':
    server = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(server / 'src'), str(server / 'tools')]

import numpy as np

from native_spatial_stats import CODE_SHA, HISTORIES, SEED, SHARDS, check_fit, identity, order, reduce_log, schedule
from sd_server.native.base import REVISION, load_base

SNAPSHOT = ('added_tokens.json', 'config.json', 'configuration_minicpmo.py', 'generation_config.json', 'merges.txt',
            'model.safetensors.index.json', 'modeling_minicpmo.py', 'modeling_navit_siglip.py', 'preprocessor_config.json',
            'processing_minicpmo.py', 'special_tokens_map.json', 'tokenization_minicpmo_fast.py', 'tokenizer.json',
            'tokenizer_config.json', 'utils.py', 'vocab.json')


def check_snapshot(root):
    if hashlib.sha256(b''.join((root / name).read_bytes() for name in SNAPSHOT)).hexdigest() != CODE_SHA:
        raise ValueError(f'expected local source and processor for {REVISION}')
    index = json.loads((root / 'model.safetensors.index.json').read_bytes())
    names = sorted(set(index['weight_map'].values()))
    if set(root.glob('*.safetensors')) != {root / name for name in names} or (root / 'adapter_config.json').exists():
        raise ValueError('expected only the indexed base weights')
    for name, expected in zip(names, SHARDS, strict=True):
        with (root / name).open('rb') as file:
            if hashlib.file_digest(file, 'sha256').hexdigest() != expected:
                raise ValueError(f'unexpected shard for {REVISION}')


def stream(steps, mode):
    for step in steps:
        if mode == 'mute':
            step = replace(step, audio=np.zeros_like(step.audio))
        yield step, None


def experiment(model, processor, root, environment):
    import torch
    from native_head import PERIOD, clock
    from native_spatial_fit import Free, fit

    if PERIOD != 0.2 or model.training or any(p.requires_grad for p in model.parameters()):
        raise ValueError('expected 200 ms and a frozen backbone')
    digest = hashlib.sha256()
    with (root / 'evidence.jsonl').open('xb') as file:
        def save(record):
            data = (json.dumps(record, allow_nan=False) + '\n').encode()
            digest.update(data)
            file.write(data)
            file.flush()

        save(environment)
        heads = {}
        reference = None
        for history in HISTORIES:
            heads[history], record = fit(model, processor, history, root / f'{history}.safetensors')
            save(record)
            check_fit(record, history, root, reference)
            reference = record['observations']
        with torch.inference_mode():
            for trial, history, name, mode in order():
                policy = Free(model, processor, heads[history], name, shuffle=mode == 'shuffle')
                steps = list(stream(trial.steps(), mode))
                rows = clock(policy, steps)
                save(dict(**identity(trial, history, name, mode), records=rows))
        if any(p.grad is not None or p.requires_grad for p in model.parameters()):
            raise RuntimeError('unexpected backbone gradient')
        save(dict(case='complete', peak_bytes=torch.cuda.max_memory_allocated(), sha256=digest.hexdigest()))
    return reduce_log(root)


def run(args):
    if os.environ.get('HF_HUB_OFFLINE') != '1' or os.environ.get('TRANSFORMERS_OFFLINE') != '1':
        raise ValueError('offline mode required')
    import torch
    import transformers

    if (not re.fullmatch('[0-9a-f]{40}', args.revision) or torch.__version__.split('+')[0] != '2.8.0'
            or transformers.__version__ != '4.51.0' or torch.cuda.device_count() != 1 or not torch.cuda.is_bf16_supported()):
        raise ValueError('expected full code revision, pinned dependencies and one visible BF16 GPU')
    env = dict(case='environment', revision=args.revision, model=REVISION, schedule=schedule(),
               torch=torch.__version__, transformers=transformers.__version__, gpu=torch.cuda.get_device_name(),
               gpu_use=args.gpu_use, cuda=torch.version.cuda, code_sha256=CODE_SHA, shards=SHARDS)
    check_snapshot(args.model)
    args.out.mkdir()
    torch.manual_seed(SEED)
    model, processor = load_base(args.model.resolve())
    return experiment(model.requires_grad_(False), processor, args.out, env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    modes.add_parser('check')
    gpu = modes.add_parser('run')
    gpu.add_argument('--model', required=True, type=Path)
    gpu.add_argument('--out', required=True, type=Path)
    gpu.add_argument('--revision', required=True)
    gpu.add_argument('--gpu-use', required=True, choices=('shared', 'exclusive'))
    modes.add_parser('stats').add_argument('directory', type=Path)
    args = parser.parse_args()
    if args.mode == 'check':
        result = schedule()
    elif args.mode == 'stats':
        result = reduce_log(args.directory)
    else:
        result = run(args)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
