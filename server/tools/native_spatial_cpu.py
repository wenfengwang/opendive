"""Offline, random-weight MiniCPM-o wiring check on the existing two-disk tone fixtures."""

import argparse
import hashlib
import json
import math
import os
import sys
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from types import ModuleType

if __name__ == '__main__':
    server = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(server / 'src'), str(server / 'tools')]

import numpy as np
import torch

from native_action import CONFIG, Policy, make_head
from native_contrast_cases import RADIUS, choices, evaluation
from native_contrast_stats import metrics, rate
from native_spatial import Pointer, SpatialPolicy, fit_pair
from sd_server.native.base import REVISION
from sd_server.native.minicpm_encoder import END, MiniCPMEncoder

SEED = 73
FILES = ('configuration_minicpmo.py', 'modeling_minicpmo.py', 'modeling_navit_siglip.py', 'preprocessor_config.json',
         'processing_minicpmo.py', 'tokenization_minicpmo_fast.py', 'tokenizer.json', 'utils.py')
DIGEST = '7502aa5fa144d04a6485fd1fa264ea1fab20a300ec42008d102a0c411ae232db'


def tiny(root):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '' or os.environ.get('HF_HUB_OFFLINE') != '1':
        raise RuntimeError('CPU offline experiment only')
    if hashlib.sha256(b''.join((root / name).read_bytes() for name in FILES)).hexdigest() != DIGEST:
        raise ValueError(f'expected local MiniCPM-o source and processor at {REVISION}')
    package = ModuleType('_spatial_minicpmo')
    package.__path__ = [str(root.resolve())]
    sys.modules[package.__name__] = package
    from _spatial_minicpmo.modeling_minicpmo import MiniCPMO, MiniCPMOConfig
    from _spatial_minicpmo.processing_minicpmo import MiniCPMAAudioProcessor, MiniCPMOProcessor, MiniCPMVImageProcessor
    from _spatial_minicpmo.tokenization_minicpmo_fast import MiniCPMOTokenizerFast

    tokenizer = MiniCPMOTokenizerFast(tokenizer_file=str(root / 'tokenizer.json'), eos_token=END)
    image = MiniCPMVImageProcessor(**json.loads((root / 'preprocessor_config.json').read_text()))
    processor = MiniCPMOProcessor(image, MiniCPMAAudioProcessor(), tokenizer)
    config = MiniCPMOConfig(
        init_tts=False, hidden_size=128, intermediate_size=192, num_hidden_layers=1, num_attention_heads=4,
        num_key_value_heads=2, head_dim=32, vocab_size=len(tokenizer), tie_word_embeddings=True,
        eos_token_id=tokenizer.eos_token_id, max_position_embeddings=CONFIG.context, attn_implementation='sdpa',
        vision_config=dict(hidden_size=32, intermediate_size=64, num_hidden_layers=1, num_attention_heads=4,
                           patch_size=image.patch_size, image_size=980), drop_vision_last_layer=False,
        audio_config=dict(d_model=32, encoder_attention_heads=4, encoder_layers=1, encoder_ffn_dim=128))
    torch.manual_seed(SEED)
    return MiniCPMO(config).eval().requires_grad_(False), processor


def observations(model, processor, head):
    for trial in choices(SEED, variable=True):
        policy = SpatialPolicy(model, processor, head, None)
        for i, step in enumerate(trial.steps()):
            policy.decide(step)
            yield policy.hidden, policy.patches, trial.gold(i)


class R2Probe(Policy):
    def _parallel(self, h):
        codes = super()._parallel(h)
        self.xy = tuple(codes[1:])
        return codes


def point_diagnostic(episodes, lead):
    points = {t: rows[lead]['point'] for t, rows in episodes.items()}
    hits = {t: math.dist(p, t.target) <= RADIUS for t, p in points.items()}
    result = dict(hit=rate(hits.values()), yellow=rate(math.dist(p, t.points[0]) <= RADIUS for t, p in points.items()),
                  mint=rate(math.dist(p, t.points[1]) <= RADIUS for t, p in points.items()))
    for field, name in (('cue', 'same_image'), ('swap', 'same_audio')):
        result[name] = rate(hit and hits[replace(t, **{field: 1})] for t, hit in hits.items() if getattr(t, field) == 0)
    return result


@torch.no_grad()
def replay(model, processor, head, pointer, mode):
    groups = defaultdict(dict)
    for trial in evaluation('choice'):
        if mode == 'R2':
            policy = R2Probe(model, processor, head, 'R2')
        else:
            policy = SpatialPolicy(model, processor, head, pointer, shuffle=mode == 'shuffle')
        rows = []
        for step in trial.steps():
            if mode == 'mute':
                step = replace(step, audio=np.zeros_like(step.audio))
            row = policy.decide(step)
            row['point'] = policy.xy
            rows.append(row)
        groups[trial.positions, trial.lead][trial] = rows
    result = {}
    for (positions, lead), episodes in groups.items():
        stats = metrics(episodes, clocked=False)
        if lead is not None:
            stats['point_at_cue_ignoring_kind'] = point_diagnostic(episodes, lead)
        result[f'{positions}/{lead if lead is not None else "silent"}'] = stats
    return result


def experiment(root):
    model, processor = tiny(root)
    torch.manual_seed(SEED)
    head = make_head(MiniCPMEncoder(model, processor, CONFIG))
    pointer = Pointer(model.embed_dim, model.vision_dim)
    fit = fit_pair(head, pointer, observations(model, processor, head))
    runs = {mode: replay(model, processor, head, pointer, mode) for mode in ('R2', 'spatial', 'mute', 'shuffle')}
    if any(p.grad is not None or p.requires_grad for p in model.parameters()):
        raise RuntimeError('backbone changed')
    return dict(base_code=REVISION, seed=SEED, torch=torch.__version__, device='cpu', random_weights=True,
                fit=fit, runs=runs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--objects', type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    print(json.dumps(experiment(args.objects), allow_nan=False))
