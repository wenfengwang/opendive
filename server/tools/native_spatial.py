"""Single-frame spatial alternative to the two experimental R2 coordinate classifiers."""

import torch
from torch import nn
from torch.nn import functional as F

from native_action import GRID, Policy, labels
from native_head_fit import checked_norms, optimize
from sd_server.native.layout import RATE

EDGE = GRID - 1


def locate(xy, shape):
    rows, cols = shape
    x, y = xy
    if min(rows, cols) < 1 or not (0 <= x <= EDGE and 0 <= y <= EDGE):
        raise ValueError('outside frame')
    u, v = x * cols / EDGE, y * rows / EDGE
    col, row = min(int(u), cols - 1), min(int(v), rows - 1)
    return row * cols + col, (u - col, v - row)


def point(index, offset, shape):
    rows, cols = shape
    dx, dy = offset
    if not (0 <= index < rows * cols and 0 <= dx <= 1 and 0 <= dy <= 1):
        raise ValueError('outside patch')
    row, col = divmod(index, cols)
    return round((col + dx) * EDGE / cols), round((row + dy) * EDGE / rows)


class Pointer(nn.Module):
    def __init__(self, hidden, vision, width=64):
        super().__init__()
        self.query = nn.Linear(hidden, width)
        self.key = nn.Linear(vision, width, bias=False)
        self.offset = nn.Linear(2 * width, 2)
        self.register_buffer('center', torch.zeros(hidden))

    def project(self, patches):
        return self.key(patches.flatten(0, 1).float())

    def forward(self, h, keys):
        q = self.query(F.normalize(h.float() - self.center, dim=-1))
        logits = (keys @ q) / q.numel() ** 0.5
        local = torch.cat((F.normalize(keys, dim=-1), F.normalize(q, dim=-1).expand_as(keys)), dim=-1)
        offsets = self.offset(local).sigmoid()
        return logits, offsets

    def loss(self, h, patches, xy, rival=None):
        logits, offsets = self(h, self.project(patches))
        index, delta = locate(xy, patches.shape[:2])
        cell = F.cross_entropy(logits, torch.tensor(index, device=h.device))
        local = F.mse_loss(offsets[index], offsets.new_tensor(delta))
        if rival is None:
            return torch.stack((cell, local))
        other, _ = locate(rival, patches.shape[:2])
        if index == other:
            raise ValueError('paired clicks must occupy distinct patches')
        return torch.stack((cell, local, F.softplus(logits[other] - logits[index])))


class SpatialPolicy(Policy):
    """One instance per episode. With no pointer, collect observations with an empty action history."""

    def __init__(self, model, processor, head, pointer, *, shuffle=False):
        super().__init__(model, processor, head, 'R2')
        if self.enc.config.max_slice_nums != 1 or not processor.image_processor.slice_mode:
            raise ValueError('expected a single resized full frame')
        self.pointer = pointer
        self.shuffle = shuffle
        self.patches = self.keys = self.hidden = self.xy = None

    def _capture(self, module, args):
        # MiniCPM-o feeds vpm.last_hidden_state and [rows, cols] to the resampler, before learned queries.
        tokens, sizes = args
        if self.patches is not None or sizes.shape != (1, 2) or tokens.ndim != 3:
            raise ValueError('expected one unpadded image')
        rows, cols = sizes[0].tolist()
        if min(rows, cols) < 1 or tokens.shape[:2] != (1, rows * cols):
            raise ValueError('patch count does not match processor layout')
        flat = tokens[0].detach()
        if self.shuffle:
            order = torch.randperm(len(flat), generator=torch.Generator().manual_seed(73))
            flat = flat[order]
        self.patches = flat.reshape(rows, cols, -1)
        if self.pointer is not None:
            self.keys = self.pointer.project(self.patches)

    @torch.no_grad()
    def decide(self, step):
        if self.forced is not None or self.collect is not None:
            raise ValueError('no label feedback in spatial experiment')
        if step.audio.shape != (round(RATE * self.enc.config.step_seconds),):
            raise ValueError('expected one audio step')
        self._expect_frame = step.frame is not None
        if not self._expect_frame:
            return super().decide(step)
        self.patches = self.keys = None
        with self.enc.model.resampler.register_forward_pre_hook(self._capture):
            return super().decide(step)

    def _parallel(self, h):
        self.hidden = h.detach().clone()
        self.xy = None
        if self.patches is None:
            if self._expect_frame:
                raise RuntimeError('missing resampler input')
            return (0,)
        if self.pointer is None:
            return (0,)
        logits, offsets = self.pointer(h, self.keys)
        index = logits.argmax().item()
        self.xy = point(index, offsets[index].tolist(), self.patches.shape[:2])
        return self.head(0, h).argmax().item(), *self.xy


def fit_head(head, samples):
    slots = [[], [], []]
    clicks = []
    for h, patches, line in samples:
        codes = labels(line)
        for i, code in enumerate(codes):
            slots[i].append((h, code))
        if codes[0] == 1:
            if patches is None:
                raise ValueError('click before first image')
            clicks.append((h, patches, codes[1:]))
    return optimize(head, slots), clicks


def fit_pointer(pointer, head, clicks):
    pointer.center.copy_(head.center[1])
    optim = torch.optim.AdamW(pointer.parameters(), lr=0.04)
    trace = []
    for i in range(101):
        losses = torch.stack([pointer.loss(*sample) for sample in clicks]).mean(0)
        if not torch.isfinite(losses).all():
            raise RuntimeError('nonfinite spatial loss')
        if i in (0, 100):
            trace.append(losses.detach().tolist())
        if i < 100:
            optim.zero_grad(set_to_none=True)
            losses.sum().backward()
            if not i:
                gradients = checked_norms({k: p.grad for k, p in pointer.named_parameters()}, 'gradient')
            optim.step()
    return dict(spatial_losses=trace, spatial_gradients=gradients)


def fit_pair(head, pointer, samples):
    baseline, clicks = fit_head(head, samples)
    return dict(counts=baseline['counts'], r2_losses=[baseline['trace'][i]['losses'] for i in (0, -1)],
                **fit_pointer(pointer, head, clicks))
