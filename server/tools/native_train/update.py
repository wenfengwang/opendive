"""One token-normalized update over caller-audited training recordings."""

import json


def train_recordings(params, paths, optimizer, losses, name):
    import torch

    selected = [p for group in optimizer.param_groups for p in group['params']]
    if not params or len(selected) != len(params) or set(selected) != set(params):
        raise ValueError('optimizer must select exactly the trainable model parameters')
    total = 0.
    episodes = steps = tokens = 0
    optimizer.zero_grad(set_to_none=True)
    try:
        with torch.enable_grad():
            for path in paths:
                if path.parent.name != 'train' or json.loads((path / 'meta.json').read_text()).get('split') != 'train':
                    raise ValueError('expected an audited train recording')
                before = steps
                for loss, count in losses(path):
                    if not torch.isfinite(loss):
                        raise FloatingPointError(f'non-finite {name} loss')
                    loss.backward()
                    total += loss.item()
                    tokens += count
                    steps += 1
                    del loss
                if steps == before:
                    raise ValueError('empty recording')
                episodes += 1
        if not tokens:
            raise ValueError('empty batch')
        for p in params:
            if p.grad is None or not torch.isfinite(p.grad).all():
                raise FloatingPointError(f'missing or non-finite {name} gradient')
            p.grad.div_(tokens)
        optimizer.step()
    except BaseException:
        optimizer.zero_grad(set_to_none=True)
        raise
    return dict(episodes=episodes, steps=steps, tokens=tokens, loss=total/tokens)
