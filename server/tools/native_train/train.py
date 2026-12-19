"""Single-GPU BF16 LoRA on native recordings. Resume an interrupted run with the same arguments."""

import argparse
import json
import math
import random
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from sd_server.native.base import MODEL_ID, load_base
from sd_server.native.layout import training_windows
from sd_server.native.minicpm_encoder import LayoutConfig, MiniCPMEncoder

from .data import batches, fingerprint, read_steps, recordings
from .metrics import Accuracy, shifted


def options(argv=None):
    p = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    p.add_argument('--model', default=MODEL_ID)
    p.add_argument('--data', type=Path, required=True)
    p.add_argument('--regression', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--layout', choices=['turns', 'segments'], default='turns')
    p.add_argument('--step-seconds', type=float, default=.2)
    p.add_argument('--history-seconds', type=float, choices=[0., 1.], default=0.)
    p.add_argument('--context', type=int, default=8192)
    p.add_argument('--max-output', type=int, default=48)
    p.add_argument('--max-slice-nums', type=int, default=1)
    p.add_argument('--rank', type=int, default=32)
    p.add_argument('--lr', type=float, default=1e-4)
    p.add_argument('--epochs', type=int, default=1)
    p.add_argument('--accum', type=int, default=4, help='recordings per optimizer step')
    p.add_argument('--save-every', type=int, default=50)
    p.add_argument('--eval-every', type=int, default=100)
    p.add_argument('--eval-episodes', type=int, default=64)
    p.add_argument('--limit', type=int, help='cap training recordings for a smoke run')
    p.add_argument('--seed', type=int, default=0)
    p.add_argument('--stop-after', type=int, help='pause after this optimizer step without changing the schedule')
    p.add_argument('--final-holdout', action='store_true', help='evaluate locked settings on holdout after training')
    args = p.parse_args(argv)
    if not math.isfinite(args.lr) or min(args.lr, args.rank, args.accum, args.epochs, args.save_every,
                                         args.eval_every, args.eval_episodes, args.limit if args.limit is not None else 1) <= 0:
        p.error('training parameters must be positive')
    return args


def prepare(model, rank):
    from peft import LoraConfig, get_peft_model

    model.eval().requires_grad_(False)
    llm = model.llm
    llm.config.use_cache = False
    llm.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant': False})
    spec = LoraConfig(task_type='CAUSAL_LM', r=rank, lora_alpha=2 * rank,
                      target_modules=['q_proj', 'k_proj', 'v_proj', 'o_proj', 'up_proj', 'down_proj', 'gate_proj'])
    # PEFT patches the existing decoder. The frozen vision path still needs the original llm.model.embed_tokens.
    return get_peft_model(llm, spec).train()


def branch_attention(window, embeds):
    if not window.wait_spans:
        return {}
    import torch

    positions, expiry = window.attention_plan()
    n = len(positions)
    key = torch.arange(n, device=embeds.device)
    query = key[:, None]
    blocked = (key > query) | (query >= torch.tensor(expiry, device=embeds.device))
    mask = embeds.new_zeros((n, n)).masked_fill_(blocked, torch.finfo(embeds.dtype).min)
    return dict(position_ids=torch.tensor([positions], device=embeds.device), attention_mask=mask[None, None])


def target_states(llm, encoder, window, *, embeds=None):
    import torch

    if sum(len(block.ids) for block in window.blocks) > encoder.config.context:
        raise ValueError('physical training window exceeds context')
    if embeds is None:
        embeds = encoder.embeddings(window.blocks)
    indices, targets = shifted(window)
    positions = torch.tensor(indices, device=embeds.device)
    labels = torch.tensor(targets, device=embeds.device)
    with torch.autocast('cuda', dtype=torch.bfloat16):
        hidden = llm.model(inputs_embeds=embeds, **branch_attention(window, embeds),
                           use_cache=False, return_dict=True).last_hidden_state
    return hidden[0].index_select(0, positions), labels


def target_logits(llm, states):
    import torch

    with torch.autocast('cuda', dtype=torch.bfloat16):
        return llm.get_output_embeddings()(states)


def loss_for_window(llm, encoder, window, metrics):
    import torch

    states, labels = target_states(llm, encoder, window)
    logits = target_logits(llm, states)
    loss = torch.nn.functional.cross_entropy(logits.float(), labels, reduction='sum')
    if metrics is not None:
        metrics.teacher_forced(window, logits.argmax(-1).tolist(), encoder)
    return loss, len(labels)


def run_batch(model, processor, config, paths, *, train):
    import torch

    total = tokens = windows = 0
    metrics = None if train else Accuracy()
    model.llm.train(train)
    for path in paths:
        encoder = MiniCPMEncoder(model, processor, config)
        for window in training_windows(read_steps(path), encoder, config.context, config.max_output, layout=config.layout):
            with torch.set_grad_enabled(train):
                loss, count = loss_for_window(model.llm, encoder, window, metrics)
                if train:
                    loss.backward()
            total += loss.item()
            tokens += count
            windows += 1
    if not tokens or not math.isfinite(total):
        raise ValueError('empty or non-finite supervision')
    result = dict(episodes=len(paths), windows=windows, loss=total / tokens, target_tokens=tokens)
    if metrics is not None:
        result['teacher_forced'] = metrics.report()
    return result


def save(path, run, step, params, optimizer):
    import torch

    state = dict(run=run, step=step, weights={name: p.detach() for name, p in params.items()},
                 optimizer=optimizer.state_dict(), cpu=torch.get_rng_state(), cuda=torch.cuda.get_rng_state())
    tmp = path.with_suffix('.tmp')
    torch.save(state, tmp)
    tmp.replace(path)


def resume(path, run, params, optimizer):
    import torch

    if not path.exists():
        return 0
    state = torch.load(path, map_location='cpu', weights_only=True)
    if state['run'] != run or state['weights'].keys() != params.keys():
        raise ValueError('data, model, layout or training settings differ from checkpoint')
    with torch.no_grad():
        for name, p in params.items():
            p.copy_(state['weights'][name])
    optimizer.load_state_dict(state['optimizer'])
    torch.set_rng_state(state['cpu'])
    torch.cuda.set_rng_state(state['cuda'])
    return state['step']


def export(out, adapters, config):
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        adapters.save_pretrained(stage / 'adapter', safe_serialization=True, save_embedding_layers=False)
        config.save(stage)
        stage.rename(out / 'final')


def learning_rate(peak, step, steps):
    warm = max(1, math.ceil(steps * .03))
    if step <= warm:
        return peak * step / warm
    return peak * (.55 + .45 * math.cos(math.pi * (step - warm) / (steps - warm)))


def development_set(data, config, boundary, seed, count):
    dev = recordings(data, 'dev', config.step_seconds, boundary)
    return random.Random(seed).sample(dev, min(len(dev), count))


def fit(args, *, audit=None):
    from native_data.isolation import Boundary
    import torch

    config = LayoutConfig(layout=args.layout, step_seconds=args.step_seconds, history_seconds=args.history_seconds,
                          context=args.context, max_output=args.max_output, max_slice_nums=args.max_slice_nums)
    boundary = Boundary.load(args.regression)
    train = recordings(args.data, 'train', config.step_seconds, boundary)
    dev = development_set(args.data, config, boundary, args.seed, args.eval_episodes)
    if args.limit:
        train = random.Random(args.seed).sample(train, min(args.limit, len(train)))
    steps = args.epochs * math.ceil(len(train) / args.accum)
    if args.stop_after is not None and not 0 < args.stop_after < steps:
        raise ValueError('--stop-after must precede the final optimizer step')
    run = dict(layout=config.manifest(), model=args.model, data=fingerprint(train), seed=args.seed,
               epochs=args.epochs, accum=args.accum, rank=args.rank, lr=args.lr)
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('native training needs a BF16 CUDA device')
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    if (out / 'final').exists():
        raise FileExistsError(f'{out}/final already exported')
    checkpoint = out / 'state.pt'
    torch.manual_seed(args.seed)
    if audit is None:
        model, processor = load_base(args.model)
    else:
        run['dev'] = fingerprint(dev)
        model, processor = audit.load(config, steps, dev)
    adapters = prepare(model, args.rank)
    params = {n: p for n, p in adapters.named_parameters() if p.requires_grad}
    optim = torch.optim.AdamW(params.values(), lr=args.lr, betas=(.9, .99), weight_decay=0.)
    completed = resume(checkpoint, run, params, optim)
    if args.stop_after is not None and args.stop_after <= completed:
        raise ValueError('requested stop already reached')
    if audit is not None:
        save(out / f'entry-{completed}.pt', run, completed, params, optim)

    def log(split, step, **record):
        line = json.dumps(dict(split=split, step=step, steps=steps, **record), allow_nan=False)
        print(line, flush=True)
        with (out / 'curve.jsonl').open('a') as file:
            print(line, file=file)

    log('start', completed, run=run, trainable=sum(p.numel() for p in params.values()),
        train_episodes=len(train), dev_episodes=len(dev))
    if not completed:
        log('dev', 0, **run_batch(model, processor, config, dev, train=False))
    for step, paths in batches(train, args.epochs, args.accum, args.seed, completed):
        start = time.monotonic()
        optim.zero_grad(set_to_none=True)
        stats = run_batch(model, processor, config, paths, train=True)
        for p in params.values():
            p.grad.div_(stats['target_tokens'])
        norm = torch.nn.utils.clip_grad_norm_(params.values(), 1., error_if_nonfinite=True)
        lr = learning_rate(args.lr, step, steps)
        optim.param_groups[0]['lr'] = lr
        optim.step()
        log('train', step, **stats, batch=[p.name for p in paths], lr=lr, grad_norm=float(norm), seconds=time.monotonic() - start,
            peak_bytes=torch.cuda.max_memory_allocated())
        if audit is not None:
            audit.check_gradients(params)
        if step % args.eval_every == 0 and step < steps:
            log('dev', step, **run_batch(model, processor, config, dev, train=False))
        if step % args.save_every == 0 or step in (steps, args.stop_after):
            save(checkpoint, run, step, params, optim)
        if step == args.stop_after:
            return
        if audit is not None and step == 1:
            save(out / 'first.pt', run, step, params, optim)
    log('dev', steps, **run_batch(model, processor, config, dev, train=False))
    if args.final_holdout:
        holdout = recordings(args.data, 'holdout', config.step_seconds, boundary)
        log('holdout', steps, **run_batch(model, processor, config, holdout, train=False))
    if audit is not None:
        audit.before_export(adapters, dev)
    export(out, adapters, config)


if __name__ == '__main__':
    fit(options())
