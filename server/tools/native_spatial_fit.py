"""Train matched readouts on one frozen observation pass per history; replay only loaded heads."""

import copy
import hashlib
import json

import torch
from safetensors.torch import load_file, save_file

from native_action import CONFIG, labels, make_head
from native_contrast_cases import STEPS, choices
from native_spatial import Pointer, SpatialPolicy, fit_head, fit_pointer, locate
from native_spatial_cpu import R2Probe
from native_spatial_stats import HISTORIES, READOUTS, SEED, partners
from sd_server.native.minicpm_encoder import MiniCPMEncoder


class Teacher(SpatialPolicy):
    def _parallel(self, h):
        super()._parallel(h)
        return labels(next(self.answers))


def tensor_digest(tensor):
    return hashlib.sha256(tensor.detach().contiguous().view(torch.uint8).cpu().numpy().tobytes()).hexdigest()


def collect(model, processor, head, history, trials):
    if history not in HISTORIES:
        raise ValueError('unknown training history')
    samples, rivals, records = [], [], []
    pairs = partners(trials)
    for trial in trials:
        if history == 'teacher':
            policy = Teacher(model, processor, head, None)
            policy.answers = (trial.gold(i) for i in range(STEPS))
        else:
            policy = SpatialPolicy(model, processor, head, None)
        steps = []
        for i, step in enumerate(trial.steps()):
            row = policy.decide(step)
            line = trial.gold(i)
            samples.append((policy.hidden, policy.patches, line))
            if labels(line)[0] == 1:
                rivals.append(labels(pairs[trial].gold(i))[1:])
            steps.append(dict(hidden=tensor_digest(policy.hidden), observed=row['observed'], cached=row['cached'],
                              committed=list(row['committed'])))
        records.append(dict(patches=tensor_digest(policy.patches), shape=list(policy.patches.shape), steps=steps))
    return samples, rivals, records


class Free:
    def __init__(self, model, processor, heads, name, *, shuffle=False):
        if name == 'R2':
            if shuffle:
                raise ValueError('independent coordinates have no patch order')
            self.policy = R2Probe(model, processor, heads['R2'], 'R2')
        else:
            self.policy = SpatialPolicy(model, processor, heads['R2'], heads[name], shuffle=shuffle)
        self.forced = None

    def decide(self, step):
        if self.forced is not None or self.policy.forced is not None or self.policy.collect is not None or step.results:
            raise ValueError('expected unlabelled replay')
        row = self.policy.decide(step)
        row['point'] = self.policy.xy
        return row


def initialize(model, processor):
    torch.manual_seed(SEED)
    head = make_head(MiniCPMEncoder(model, processor, CONFIG))
    pointer = Pointer(model.embed_dim, model.vision_dim).to(head.table.device)
    return torch.nn.ModuleDict(dict(R2=head, spatial=pointer, paired=copy.deepcopy(pointer)))


@torch.no_grad()
def margins(pointer, pairs):
    values = []
    for h, patches, xy, rival in pairs:
        logits, _ = pointer(h, pointer.project(patches))
        a, b = (locate(p, patches.shape[:2])[0] for p in (xy, rival))
        values.append([a, b, *logits[[a, b]].tolist()])
    return values


@torch.inference_mode()
def probe(model, processor, heads, trials):
    result = {}
    for name in READOUTS:
        checks = []
        for trial in trials:
            policy = Free(model, processor, heads, name)
            for step in trial.steps():
                row = policy.decide(step)
                checks.append([row[k] for k in ('ids', 'point', 'line', 'invalid', 'observed', 'committed', 'cached')])
        result[name] = hashlib.sha256(json.dumps(checks).encode()).hexdigest()
    return result


def fit(model, processor, history, file):
    heads = initialize(model, processor)
    trials = choices(SEED, variable=True)
    samples, rivals, records = collect(model, processor, heads['R2'], history, trials)
    baseline, clicks = fit_head(heads['R2'], samples)
    paired = [(*click, rival) for click, rival in zip(clicks, rivals, strict=True)]
    info = {'R2': baseline}
    for name in ('spatial', 'paired'):
        pointer = heads[name]
        info[name] = fit_pointer(pointer, heads['R2'], paired if name == 'paired' else clicks)
        info[name]['scores'] = margins(pointer, paired)
    heads.eval().requires_grad_(False)
    checks = [t for t in trials if t.board == t.swap == 0 and t.lead == 1]
    before = probe(model, processor, heads, checks)
    save_file(heads.state_dict(), str(file))
    restored = initialize(model, processor).eval().requires_grad_(False)
    restored.load_state_dict(load_file(str(file), device=str(heads['R2'].table.device)), strict=True)
    actual = restored.state_dict()
    if not all(torch.equal(t, actual[k]) for k, t in heads.state_dict().items()):
        raise RuntimeError('changed readout after reload')
    after = probe(model, processor, restored, checks)
    if before != after:
        raise RuntimeError('changed free replay after reload')
    return restored, dict(case='fit', history=history, observations=records, heads=info,
                          sha256=hashlib.sha256(file.read_bytes()).hexdigest(), before=before, after=after)
