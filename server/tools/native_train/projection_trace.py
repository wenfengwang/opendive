"""Read-only first-layer attribution for the segmented, unmerged Qwen3 SDPA diagnostic."""

from contextlib import ExitStack
import json

import torch

from sd_server.native.layout import reference_windows, training_windows
from sd_server.native.minicpm_encoder import MiniCPMEncoder

from .branch_trace import _explicit
from .data import read_steps
from .metrics import shifted
from .train import target_states


def _operators(first):
    attn = first.self_attn
    modules = {'rms': first.input_layernorm}
    for name in ('q', 'k', 'v'):
        proj = getattr(attn, name + '_proj')
        if (not hasattr(proj, 'lora_A') or proj.merged or proj.disable_adapters
                or len(proj.active_adapters) != 1 or proj.training):
            raise ValueError('need one active unmerged eval LoRA')
        adapter, = proj.active_adapters
        if adapter not in proj.lora_A or proj.use_dora[adapter]:
            raise ValueError('expected standard LoRA on each QKV projection')
        modules[name + '.base'] = proj.base_layer
        modules[name + '.A'] = proj.lora_A[adapter]
        modules[name + '.B'] = proj.lora_B[adapter]
        modules[name] = proj
        if name != 'v':
            modules[name + '_norm'] = getattr(attn, name + '_norm')
    return modules


def _capture(first, modules, forward):
    values = {}
    meta = {}

    def save(key, tensor):
        if key in values or tensor.shape[0] != 1:
            raise ValueError('expected a single first-layer call with batch size one')
        # Keep the value at the call boundary even if the caller later updates its buffer in place.
        values[key] = tensor.detach().clone()[0]

    def inputs(module, args, kwargs):
        meta['positions'] = kwargs['position_ids'][0].clone()
        meta['rotary'] = tuple(x.clone() for x in kwargs['position_embeddings'])
        mask = kwargs['attention_mask']
        meta['mask'] = None if mask is None else mask[0, 0, :, :len(meta['positions'])].clone()

    with ExitStack() as stack:
        stack.enter_context(first.register_forward_pre_hook(inputs, with_kwargs=True))
        for name, module in modules.items():
            stack.enter_context(module.register_forward_pre_hook(
                lambda m, args, name=name: save(name + '.in', args[0])))
            stack.enter_context(module.register_forward_hook(
                lambda m, args, output, name=name: save(name, output)))
        stack.enter_context(first.self_attn.o_proj.register_forward_pre_hook(
            lambda m, args: save('attention', args[0])))
        stack.enter_context(first.register_forward_hook(lambda m, args, result: save('layer', result[0])))
        states = forward()
    if len(values) != 2 * len(modules) + 2:
        raise ValueError('incomplete first-layer observation')
    return dict(meta, values=values, states=states)


def _original(llm, modules, enc, window, embeds):
    def forward():
        return target_states(llm, enc, window, embeds=embeds)[0]

    plain = forward()
    first = llm.model.layers[0]
    observed = _capture(first, modules, forward)
    repeat = _capture(first, modules, forward)
    if not torch.equal(plain, observed['states']) or not torch.equal(plain, repeat['states']):
        raise ValueError('instrumented and plain target states differ or rerun is unstable')
    return observed, repeat


def _delta(a, b):
    if a.shape != b.shape or a.dtype != b.dtype:
        raise ValueError('incomparable operator outputs')
    return (a.float() - b.float()).abs().flatten(1).amax(1)


def _stats(errors, queries, moved):
    changed = [i for i, d in enumerate(errors) if d]
    return dict(max_abs=max(errors), rows=len(changed), first=next(iter(changed), None),
                moved=sum(moved[i] for i in changed), visible=sum(i <= queries[-1] for i in changed),
                query_abs=[errors[i] for i in queries])


def _compare(a, b, left, right, queries):
    if a is b:
        raise ValueError('need independent calls')
    delta = {key: _delta(x[left], b[key][right]) for key, x in a.items()}
    matrix = torch.stack(list(delta.values()))
    if not torch.isfinite(matrix).all():
        raise ValueError('nonfinite operator comparison')
    errors = dict(zip(delta, matrix.tolist(), strict=True))
    moved = (left != right).tolist()
    result = {key: _stats(d, queries, moved) for key, d in errors.items()}
    for name, d in errors.items():
        if name + '.in' not in errors:
            continue
        inputs = [name + '.in']
        if name in ('q', 'k', 'v'):
            inputs.extend([name + '.base', name + '.B'])
        result[name]['changed_on_equal_inputs'] = sum(
            1 for i, e in enumerate(d) if e and all(not errors[k][i] for k in inputs))
    return result


def _linear_replay(modules, packed, order, k, queries, dense_call, short_call):
    from torch.nn.functional import linear

    result = {}
    keep = order[:k]
    for name, module in modules.items():
        if not name.endswith(('.base', '.A', '.B')):
            continue
        x = packed[name + '.in'][None]
        weight, bias = module.weight, module.bias
        if not x.is_contiguous() or not isinstance(module, torch.nn.Linear):
            raise ValueError('expected contiguous input to a dense linear')
        runs = {}
        for mode in ('native', 'float32'):
            native = mode == 'native'
            if not native:
                x, weight = x.float(), weight.float()
                bias = None if bias is None else bias.float()
            ordered = x[:, order]
            compact = ordered[:, :k].clone()
            padded = torch.zeros_like(ordered)
            padded[:, :k] = compact
            with torch.autocast('cuda', dtype=torch.bfloat16, enabled=native and x.is_cuda):
                original = linear(x, weight, bias)[0]
                dense = linear(ordered, weight, bias)[0, :k]
                short = linear(compact, weight, bias)[0]
                fixed = linear(padded, weight, bias)[0, :k]
            diffs = dict(reorder=_delta(original[keep], dense), length=_delta(dense, short),
                         fixed_shape=_delta(dense, fixed))
            if native:
                diffs['vs_observed'] = _delta(original[keep], packed[name][keep])
                if torch.equal(ordered[0], dense_call[name + '.in']):
                    diffs['vs_dense'] = _delta(dense, dense_call[name][:k])
                if torch.equal(compact[0], short_call[name + '.in']):
                    diffs['vs_short'] = _delta(short, short_call[name])
            else:
                dtype = packed[name].dtype
                diffs['length_rounded'] = _delta(dense.to(dtype), short.to(dtype))
            matrix = torch.stack(list(diffs.values()))
            if not torch.isfinite(matrix).all():
                raise ValueError('nonfinite linear replay')
            runs[mode] = dict(dtype=str(original.dtype), **dict(zip(diffs, matrix.amax(1).tolist(), strict=True)),
                              length_query_abs=diffs['length'][list(queries)].tolist())
        result[name] = dict(weight=str(module.weight.dtype), shape=list(module.weight.shape), **runs)
    return result


def _attention_replay(attn, packed, order, k, isolated, padded, causal, queries):
    from transformers.integrations.sdpa_attention import sdpa_attention_forward
    from transformers.models.qwen3.modeling_qwen3 import apply_rotary_pos_emb

    values = packed['values']
    q, key = (values[name][None].transpose(1, 2) for name in ('q_norm', 'k_norm'))
    v = values['v'].view(1, len(order), -1, attn.head_dim).transpose(1, 2)

    def run(indices, mask):
        args = [x[:, :, indices] for x in (q, key, v)]
        out, _ = sdpa_attention_forward(attn, *args, None if mask is None else mask[None, None],
                                        scaling=attn.scaling)
        return out[0].flatten(1)

    with torch.autocast('cuda', dtype=torch.bfloat16, enabled=v.is_cuda):
        q, key = apply_rotary_pos_emb(q, key, *packed['rotary'])
        keep = order[:k]
        all_rows = torch.arange(len(order), device=order.device)
        original = run(all_rows, packed['mask'])[keep]
        alone = run(all_rows, isolated)[keep]
        dense = run(order, padded)[:k]
        short = run(keep, causal)
        implicit = run(keep, None)
    diffs = dict(vs_observed=_delta(original, values['attention'][keep]), isolate=_delta(original, alone),
                 reorder=_delta(alone, dense), length=_delta(dense, short), causal=_delta(short, implicit))
    moved = (keep != all_rows[:k]).tolist()
    return {key: _stats(d.tolist(), queries, moved if key == 'reorder' else [False] * k)
            for key, d in diffs.items()}


def _aligned(run, indices, expected, rotary):
    positions = run['positions'][indices]
    if not torch.equal(positions, torch.arange(len(indices), device=indices.device)):
        raise ValueError('logical position mismatch')
    mask = run['mask']
    if mask is None:
        n = len(run['positions'])
        mask = expected.new_full((n, n), torch.finfo(expected.dtype).min).triu_(1)
    if not torch.equal(mask[indices], expected):
        raise ValueError('visible keys differ')
    if any(not torch.equal(x[:, indices], y) for x, y in zip(run['rotary'], rotary, strict=True)):
        raise ValueError('rotary mismatch')


def _step(llm, modules, window, x, packed, repeat, pick, ref, single):
    z = ref.embeddings(single.blocks)
    n, k = x.shape[1], z.shape[1]
    rows = torch.arange(n, device=x.device)
    queries, labels = shifted(single)
    q, targets = shifted(window)
    end = q[pick][-1] + 2
    active = rows < end
    for left, right in window.wait_spans:
        if right < end:
            active[left:right] = False
    keep, front = rows[active], rows[:k]
    ids = window.input_ids
    if (len(keep) != k or tuple(ids[i] for i in keep.tolist()) != single.input_ids
            or targets[pick] != labels or keep[list(queries)].tolist() != list(q[pick])
            or not torch.equal(x[:, keep], z)):
        raise ValueError('different prefix, queries, labels or embeddings')
    reference, repeat_ref = _original(llm, modules, ref, single, z)
    floor = torch.finfo(x.dtype).min
    causal = x.new_full((k, k), floor).triu_(1)
    isolated = x.new_full((n, n), floor).fill_diagonal_(0)
    isolated[keep[:, None], keep] = causal
    order = torch.cat((keep, rows[~active]))
    padded = isolated[order[:, None], order]
    positions = packed['positions']
    first = llm.model.layers[0]

    def explicit(embeds, pos, mask, indices):
        return _capture(first, modules, lambda: _explicit(llm, embeds, pos, mask, indices[list(queries)]))

    alone = explicit(x, positions, isolated, keep)
    dense = explicit(x[:, order], positions[order], padded, front)
    short = explicit(x[:, keep], front, causal, front)
    for run, indices, expected in ((packed, keep, isolated[keep]), (repeat, keep, isolated[keep]),
                                   (reference, front, causal), (repeat_ref, front, causal),
                                   (alone, keep, isolated[keep]), (dense, front, padded[:k]), (short, front, causal)):
        rotary = tuple(x[:, keep] for x in packed['rotary']) if run is reference else reference['rotary']
        _aligned(run, indices, expected, rotary)
        if not torch.equal(run['values']['rms.in'][indices], z[0]):
            raise ValueError('different first-layer inputs')
    if reference['mask'] is not None or short['mask'] is None:
        raise ValueError('expected native implicit versus explicit causal SDPA')

    def compare(a, b, left=front, right=front):
        return _compare(a['values'], b['values'], left, right, queries)

    actual = dict(reference=compare(packed, reference, keep), repeat_packed=compare(packed, repeat, keep, keep),
                  repeat_reference=compare(reference, repeat_ref), isolate=compare(packed, alone, keep, keep),
                  reorder=compare(alone, dense, keep), length=compare(dense, short), causal=compare(short, reference))
    return dict(packed_length=n, reference_length=k, moved_rows=int((keep != front).sum()),
                packed_queries=q[pick], reference_queries=queries,
                dtypes={name: str(v.dtype) for name, v in packed['values'].items()}, actual=actual,
                fixed_linear_inputs=_linear_replay(modules, packed['values'], order, k, queries,
                                                   dense['values'], short['values']),
                fixed_qkv=_attention_replay(first.self_attn, packed, order, k, isolated, padded, causal, queries))


def trace_projections(model, processor, config, paths, destination):
    """Trace independent forwards to a new JSONL file; no checkpoint loading or acceptance decision."""
    llm = model.llm
    if (config.layout != 'segments' or model.training or llm.training
            or llm.config._attn_implementation != 'sdpa' or llm.config.sliding_window is not None):
        raise ValueError('expected segmented eval model with full SDPA')
    if any(getattr(module, 'merged', False) for module in llm.modules()):
        raise ValueError('merged adapters are not safe to trace')
    if torch.get_float32_matmul_precision() != 'highest':
        raise ValueError('FP32 control requires highest matmul precision')
    modules = _operators(llm.model.layers[0])
    with torch.no_grad(), destination.open('x') as out:
        for episode, path in enumerate(paths):
            enc, ref = (MiniCPMEncoder(model, processor, config) for _ in range(2))
            separate = reference_windows(read_steps(path), ref, config.context, config.max_output)
            windows = training_windows(read_steps(path), enc, config.context, config.max_output, layout=config.layout)
            step = 0
            for index, window in enumerate(windows):
                x = enc.embeddings(window.blocks)
                packed, repeat = _original(llm, modules, enc, window, x)
                offset = 0
                for block in window.blocks[window.loss_from:]:
                    if block.kind != 'target':
                        continue
                    pick = slice(offset, offset + len(block.ids))
                    row = _step(llm, modules, window, x, packed, repeat, pick, ref, next(separate))
                    row.update(episode=episode, window=index, step=step, device=x.device.type)
                    print(json.dumps(row, allow_nan=False), file=out, flush=True)
                    step += 1
                    offset = pick.stop
                if offset != len(shifted(window)[0]):
                    raise ValueError('unmatched packed supervision')
            if not step or next(separate, None) is not None:
                raise ValueError('empty or unmatched reference steps')
        if not out.tell():
            raise ValueError('no episodes')
