"""Shared frozen-backbone readout fitting, export checks and synthetic smoke test."""

import hashlib
import json

import numpy as np
from PIL import Image, ImageDraw

from native_action import CONFIG, KIND, SIZES, Policy, labels, make_head
from sd_server.native.layout import RATE, WAIT, Step


def synthetic():
    for i, (x, y) in enumerate(((132, 227), (351, 663), (606, 148), (843, 805))):
        image = Image.new("RGB", (1000, 1000), "#241530")
        ImageDraw.Draw(image).ellipse((x - 30, y - 30, x + 30, y + 30), fill="#ffd150")
        t = np.arange(round(RATE * CONFIG.step_seconds)) / RATE
        tone = (0.18 * np.sin(2 * np.pi * (410 + 90 * i) * t)).astype(np.float32)
        quiet = np.zeros_like(tone)
        yield ((Step(quiet, image), WAIT), (Step(tone), f"click {x},{y}"), (Step(quiet, results=("ok",)), WAIT))


def checked_norms(tensors, what, *, allow_zero=False):
    norms = {}
    for name, tensor in tensors.items():
        if tensor is None:
            raise RuntimeError(f"missing {what}: {name}")
        value = tensor.norm().item()
        if not 0 <= value < float("inf") or (not allow_zero and value == 0):
            raise RuntimeError(f"invalid {what}: {name}")
        norms[name] = value
    return norms


def optimize(head, data):
    import torch

    if len(data) != len(SIZES) or not all(data):
        raise ValueError("missing head supervision")
    params = dict(head.named_parameters())
    expected = {f"rows.{i}.{name}" for i in range(len(SIZES)) for name in ("weight", "bias")}
    if params.keys() != expected or not all(p.requires_grad for p in params.values()):
        raise RuntimeError("expected only trainable readout weights and biases")
    initial = {name: p.detach().clone() for name, p in params.items()}
    device = head.table.device
    features = [torch.stack([h for h, y in slot]).float() for slot in data]
    targets = [torch.tensor([y for h, y in slot], device=device) for slot in data]
    for i, h in enumerate(features):
        head.center[i].copy_(h.mean(0))
    optim = torch.optim.AdamW(head.parameters(), lr=0.04)
    trace = []
    for n in range(101):
        scores = [head(i, h) for i, h in enumerate(features)]
        losses = [torch.nn.functional.cross_entropy(s, y) for s, y in zip(scores, targets, strict=True)]
        optim.zero_grad(set_to_none=True)
        sum(losses).backward()
        if n in (0, 1, 10, 50, 100):
            norms = checked_norms({k: p.grad for k, p in params.items()}, "gradient", allow_zero=n > 0)
            trace.append(dict(step=n, losses=[x.item() for x in losses], gradients=norms,
                              grad_norm=[norms[f"rows.{i}.weight"] for i in range(len(SIZES))],
                              correct=[(s.argmax(1) == y).sum().item() for s, y in zip(scores, targets, strict=True)]))
        if n < 100:
            optim.step()
    delta = checked_norms({k: p.detach() - initial[k] for k, p in params.items()}, "update")
    return dict(trace=trace, counts=list(map(len, data)), update_norm=delta)


def roundtrip(enc, head, route, file, **metadata):
    import torch
    from safetensors.torch import load_file, save_file

    spec = dict(layout=CONFIG.manifest(), route=route, kind=list(KIND), sizes=list(SIZES), feedback="none", version=1,
                **metadata)
    manifest = file.with_suffix(".json")
    manifest.write_text(json.dumps(spec, indent=2) + "\n")
    save_file(head.state_dict(), str(file))
    if json.loads(manifest.read_text()) != spec:
        raise RuntimeError("layout mismatch")
    restored = make_head(enc)
    restored.load_state_dict(load_file(str(file), device=str(head.table.device)), strict=True)
    actual = restored.state_dict()
    if not all(torch.equal(t, actual[k]) for k, t in head.state_dict().items()):
        raise RuntimeError("weight round trip failed")
    return restored, hashlib.sha256(file.read_bytes()).hexdigest()


def fit(model, processor, enc, route, out):
    import torch

    torch.manual_seed(73)
    head = make_head(enc)
    data = [[], [], []]
    tasks = list(synthetic())
    with torch.no_grad():
        teachers = []
        for episode in tasks:
            teacher = Policy(model, processor, head, route)
            teacher.collect = data
            for step, line in episode:
                teacher.forced = line
                teachers.append(teacher.decide(step))
    info = optimize(head, data)

    def greedy(current):
        rows = []
        with torch.no_grad():
            for episode in tasks:
                policy = Policy(model, processor, current, route)
                for step, line in episode:
                    row = policy.decide(step)
                    row["gold"] = line
                    row["match"] = not row["invalid"] and row["line"] == line
                    if line != WAIT and not row["invalid"] and row["line"].startswith("click "):
                        row["errors"] = [abs(x - y) for x, y in zip(labels(line)[1:], labels(row["line"])[1:], strict=True)]
                    rows.append(row)
        return rows

    before = greedy(head)
    restored, digest = roundtrip(enc, head, route, out / (route + ".safetensors"))
    after = greedy(restored)
    keys = ("ids", "invalid", "committed", "observed", "cached", "line")
    identical = all(a[k] == b[k] for a, b in zip(before, after, strict=True) for k in keys)
    matched_layout = all(a[k] == b[k] for a, b in zip(teachers, after, strict=True) for k in keys)
    return restored, dict(**info, same_weights=True, same_replay=identical, same_teacher=matched_layout,
                          sha256=digest, before=before, after=after)
