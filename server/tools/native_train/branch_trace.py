"""Opt-in Qwen3 diagnostics on the unmerged eval model. Not a replacement for check_branches."""

from contextlib import ExitStack
import json

from sd_server.native.layout import reference_windows, training_windows
from sd_server.native.minicpm_encoder import MiniCPMEncoder

from .data import read_steps
from .metrics import shifted
from .train import target_logits, target_states


def _observe(llm, encoder, window, embeds):
    import torch

    capture = {}
    queries = torch.tensor(shifted(window)[0], device=embeds.device)
    layers = []

    def inputs(module, args, kwargs):
        mask = kwargs['attention_mask']
        capture['mask'] = None if mask is None else mask[0, 0, :, :embeds.shape[1]]
        capture['positions'] = kwargs['position_ids'][0]
        capture['rotary'] = kwargs['position_embeddings']

    def projection(name):
        def record(module, args, result):
            capture[name] = result[0]
        return record

    def attention(module, args):
        capture['attention'] = args[0][0]

    def output(module, args, result):
        layers.append(result[0][0, queries])

    first = llm.model.layers[0]
    with ExitStack() as stack:
        stack.enter_context(first.register_forward_pre_hook(inputs, with_kwargs=True))
        for name in ('q_norm', 'k_norm', 'v_proj'):
            module = getattr(first.self_attn, name)
            stack.enter_context(module.register_forward_hook(projection(name)))
        stack.enter_context(first.self_attn.o_proj.register_forward_pre_hook(attention))
        for layer in llm.model.layers:
            stack.enter_context(layer.register_forward_hook(output))
        states, labels = target_states(llm, encoder, window, embeds=embeds)
    return dict(capture, states=states, labels=labels, layers=torch.stack(layers), queries=queries)


def _explicit(llm, embeds, positions, mask, queries):
    import torch

    with torch.autocast('cuda', dtype=torch.bfloat16):
        hidden = llm.model(inputs_embeds=embeds, position_ids=positions[None], attention_mask=mask[None, None],
                           use_cache=False, return_dict=True).last_hidden_state
    return hidden[0, queries]


def _targets(llm, states, labels):
    from torch.nn.functional import cross_entropy

    # Match Difference.compare's head projection shapes, including the last partial chunk.
    for start in range(0, len(labels), 16):
        pick = slice(start, start + 16)
        logits = {name: target_logits(llm, x[pick]).float() for name, x in states.items()}
        losses = {name: cross_entropy(x, labels[pick], reduction='none') for name, x in logits.items()}
        pairs = [('reference', 'packed', 'reference'), ('repeat_packed', 'packed', 'repeat_packed'),
                 ('repeat_reference', 'reference', 'repeat_reference'), ('isolate', 'packed', 'isolated'),
                 ('reorder', 'isolated', 'padded'), ('length', 'padded', 'compact'),
                 ('causal', 'compact', 'implicit'), ('embeddings', 'implicit', 'reference')]
        for j, label in enumerate(labels[pick]):
            row = dict(token=start + j, label=int(label))
            for name, a, b in pairs:
                x, y = logits[a][j], logits[b][j]
                diff, index = (x - y).abs().max(0)
                hidden = (states[a][start + j].float() - states[b][start + j].float()).abs().max()
                row[name] = dict(max_abs_logit=float(diff), vocab_index=int(index), max_abs_hidden=float(hidden),
                                 abs_loss=float((losses[a][j] - losses[b][j]).abs()),
                                 top1_changed=bool(x.argmax() != y.argmax()))
            worst = row['reference']['vocab_index']
            row['worst_is_label'] = worst == int(label)
            for name in ('packed', 'reference'):
                scores = logits[name][j]
                values = scores.topk(2).values
                top = int(scores.argmax())
                row[name + '_top1'] = top
                row[name + '_correct'] = top == int(label)
                row[name + '_margin'] = float(values[0] - values[1])
                row[name + '_loss'] = float(losses[name][j])
                row[name + '_worst'] = dict(logit=float(scores[worst]), rank=1 + int((scores > scores[worst]).sum()),
                                            gap_to_top=float(values[0] - scores[worst]))
            yield row


def _step(llm, window, x, packed, pick, ref, single):
    import torch

    z = ref.embeddings(single.blocks)
    reference = _observe(llm, ref, single, z)
    q, r = packed['queries'][pick], reference['queries']
    n, k = x.shape[1], z.shape[1]
    # Keep this answer (including its terminator) and the durable prefix, not previous wait branches.
    end = int(q[-1]) + 2
    rows = torch.arange(n, device=x.device)
    active = rows < end
    for left, right in window.wait_spans:
        if right < end:
            active[left:right] = False
    keep = rows[active]
    ids = window.input_ids
    if (len(keep) != k or not torch.equal(keep[r], q)
            or tuple(ids[i] for i in keep.tolist()) != single.input_ids
            or not torch.equal(packed['labels'][pick], reference['labels'])):
        raise ValueError('misaligned reference prefix, queries or labels')
    positions = packed['positions']
    if not torch.equal(positions[keep], rows[:k]) or not torch.equal(reference['positions'], rows[:k]):
        raise ValueError('different logical positions')
    rotary = max(float((a[:, keep] - b).abs().max())
                 for a, b in zip(packed['rotary'], reference['rotary'], strict=True))
    projected = x[:, keep]
    error = (projected.float() - z.float()).abs().amax(-1)[0]
    changed = torch.nonzero(error).flatten().tolist()
    kinds = [b.kind for b in single.blocks for _ in b.ids]
    inputs = [dict(position=i, kind=kinds[i], max_abs=float(error[i])) for i in changed]

    floor = torch.finfo(x.dtype).min
    causal = x.new_full((k, k), floor).triu_(1)
    isolated = x.new_full((n, n), floor).fill_diagonal_(0)
    isolated[keep[:, None], keep] = causal
    packed_mask = packed['mask']
    if packed_mask is None:
        packed_mask = x.new_full((n, n), floor).triu_(1)
    mask_errors = int((packed_mask[keep] != isolated[keep]).sum())
    ref_mask = reference['mask']
    ref_errors = 0 if ref_mask is None else int((ref_mask != causal).sum())

    states = dict(packed=packed['states'][pick], reference=reference['states'],
                  repeat_packed=packed['repeat'][pick], repeat_reference=target_states(llm, ref, single, embeds=z)[0])
    states['isolated'] = _explicit(llm, x, positions, isolated, q)
    order = torch.cat((keep, rows[~active]))
    states['padded'] = _explicit(llm, x[:, order], positions[order], isolated[order[:, None], order], r)
    states['compact'] = _explicit(llm, projected, rows[:k], causal, r)
    states['implicit'] = (target_states(llm, ref, single, embeds=projected)[0] if inputs else states['reference'])
    layer_diff = (packed['layers'][:, pick] - reference['layers']).abs().amax(-1).T.tolist()
    first_layer = {name: float((packed[name][keep] - reference[name]).abs().max())
                   for name in ('q_norm', 'k_norm', 'v_proj', 'attention')}
    attention_diff = (packed['attention'][q] - reference['attention'][r]).abs().amax(-1).tolist()
    targets = list(_targets(llm, states, reference['labels']))
    for i, target in enumerate(targets):
        target.update(packed_query=int(q[i]), reference_query=int(r[i]), first_attention_abs=attention_diff[i],
                      first_different_layer=next((j for j, d in enumerate(layer_diff[i]) if d), None),
                      layer_max_abs=layer_diff[i])
    return dict(packed_length=n, reference_length=k, input_changes=inputs, rotary_max_abs=rotary,
                packed_mask_errors=mask_errors, reference_mask_errors=ref_errors,
                packed_implicit_causal=packed['mask'] is None, implicit_causal=ref_mask is None,
                first_layer_max_abs=first_layer, targets=targets)


def trace_branches(model, processor, config, paths, destination):
    """Trace an unmerged model to a new JSONL file, in path order, with zero-based indices.

    Each step compares packed vs standalone, then isolates the step, moves unrelated
    rows to the end, removes them, restores native causality and swaps in independently
    encoded inputs. Check masks and rotary values before attributing numerical drift.
    """
    _trace(model, config, paths, destination, lambda: MiniCPMEncoder(model, processor, config), read_steps)


def _trace(model, config, paths, destination, encoder, steps):
    import torch

    llm = model.llm
    if config.layout != 'segments' or model.training or llm.training:
        raise ValueError('expected segmented eval model')
    with torch.no_grad(), destination.open('x') as out:
        for episode, path in enumerate(paths):
            enc, ref = encoder(), encoder()
            separate = reference_windows(steps(path), ref, config.context, config.max_output)
            windows = training_windows(steps(path), enc, config.context, config.max_output, layout=config.layout)
            step = 0
            for index, window in enumerate(windows):
                x = enc.embeddings(window.blocks)
                packed = _observe(llm, enc, window, x)
                packed['repeat'] = target_states(llm, enc, window, embeds=x)[0]
                offset = 0
                for block in window.blocks[window.loss_from:]:
                    if block.kind != 'target':
                        continue
                    pick = slice(offset, offset + len(block.ids))
                    row = _step(llm, window, x, packed, pick, ref, next(separate))
                    row.update(episode=episode, window=index, step=step, dtype=str(x.dtype),
                               attention=llm.config._attn_implementation, sliding_window=llm.config.sliding_window)
                    print(json.dumps(row, allow_nan=False), file=out, flush=True)
                    step += 1
                    offset = pick.stop
                if offset != len(packed['labels']):
                    raise ValueError('unmatched packed supervision')
            if not step or next(separate, None) is not None:
                raise ValueError('empty or unmatched reference steps')
