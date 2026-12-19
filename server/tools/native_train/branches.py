"""Real decoder checks for the segmented training mask. No alternative attention implementation."""

from bisect import bisect_left
from dataclasses import asdict, dataclass
import json
import math

from sd_server.native.layout import reference_windows, training_windows
from sd_server.native.minicpm_encoder import MiniCPMEncoder

from .data import read_steps
from .metrics import shifted
from .train import target_logits, target_states


def perturbations(window):
    """Change one past wait or one future media projection; select only unaffected queries."""
    queries, _ = shifted(window)
    for start, end in window.wait_spans:
        later = bisect_left(queries, end)
        if later < len(queries):
            yield 'past_wait', start, end, slice(later, None)
            break
    offset = 0
    for block in window.blocks:
        if block.kind in ('audio', 'image') and block.payload:
            for local, vectors in block.payload:
                start = offset + local
                earlier = bisect_left(queries, start)
                if earlier and len(vectors):
                    yield 'future_media', start, start + len(vectors), slice(None, earlier)
                    return
        offset += len(block.ids)


@dataclass
class Difference:
    tokens: int = 0
    max_abs_logit: float = 0.
    max_abs_loss: float = 0.
    top1_changes: int = 0

    def compare(self, llm, first, second, labels):
        import torch
        from torch.nn.functional import cross_entropy

        if first.shape != second.shape or not len(labels) or len(labels) != len(first):
            raise ValueError('unaligned decoder states')
        for start in range(0, len(labels), 16):
            pick = slice(start, start + 16)
            a = target_logits(llm, first[pick]).float()
            b = target_logits(llm, second[pick]).float()
            la = cross_entropy(a, labels[pick], reduction='none')
            lb = cross_entropy(b, labels[pick], reduction='none')
            logits = (a - b).abs().amax().item()
            losses = (la - lb).abs().amax().item()
            if not math.isfinite(logits + losses):
                raise ValueError('nonfinite decoder comparison')
            self.max_abs_logit = max(self.max_abs_logit, logits)
            self.max_abs_loss = max(self.max_abs_loss, losses)
            self.top1_changes += int((a.argmax(-1) != b.argmax(-1)).sum().item())
            self.tokens += len(la)


def _episode(model, processor, config, path, checks):
    import torch

    llm = model.llm
    enc = MiniCPMEncoder(model, processor, config)
    ref = MiniCPMEncoder(model, processor, config)
    separate = reference_windows(read_steps(path), ref, config.context, config.max_output)
    for window in training_windows(read_steps(path), enc, config.context, config.max_output, layout=config.layout):
        embeds = enc.embeddings(window.blocks)
        states, labels = target_states(llm, enc, window, embeds=embeds)
        offset = 0
        for block in window.blocks[window.loss_from:]:
            if block.kind != 'target':
                continue
            stop = offset + len(block.ids)
            reference, targets = target_states(llm, ref, next(separate))
            if not torch.equal(labels[offset:stop], targets):
                raise ValueError('different reference labels')
            checks['reference'].compare(llm, states[offset:stop], reference, targets)
            offset = stop
        if offset != len(labels):
            raise ValueError('unmatched packed supervision')
        for name, start, end, selected in perturbations(window):
            changed = embeds.clone()
            changed[:, start:end].neg_()
            if torch.equal(changed[:, start:end], embeds[:, start:end]):
                raise ValueError('ineffective isolation perturbation')
            observed, _ = target_states(llm, enc, window, embeds=changed)
            checks[name].compare(llm, states[selected], observed[selected], labels[selected])
    if next(separate, None) is not None:
        raise ValueError('unmatched reference steps')


def check_branches(model, processor, config, paths, destination):
    import torch

    checks = {k: Difference() for k in ('reference', 'past_wait', 'future_media')}
    model.eval()
    with torch.no_grad():
        for path in paths:
            _episode(model, processor, config, path, checks)
    destination.write_text(json.dumps({k: asdict(v) for k, v in checks.items()}, indent=2) + '\n')
    if any(not check.tokens for check in checks.values()):
        raise RuntimeError('segmented mask checks lack real comparison positions')
    if any(check.max_abs_logit or check.max_abs_loss or check.top1_changes for check in checks.values()):
        raise RuntimeError(f'non-identical decoder outputs; investigate numerical differences in {destination}')
