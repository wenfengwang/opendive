"""Two real BF16 updates: uninterrupted, paused, resumed and freshly reloaded, in separate processes."""

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path

if __name__ == '__main__':
    server = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(server / 'src'), str(server / 'tools')]

from native_train import train
from native_train.data import fingerprint
from native_train.evaluate import evaluate


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def replay(backend, dev):
    trace = []

    def record(episode, step, event):
        require(event['output_tokens'] > 0 and event['raw'].strip() and event['line'].strip(),
                f'empty output at {episode}:{step}')
        fields = ('raw', 'line', 'terminated', 'invalid', 'reset', 'input_tokens', 'output_tokens', 'cache_tokens')
        payload = json.dumps([event[k] for k in fields]).encode()
        trace.append([episode, step, hashlib.sha256(payload).hexdigest()])

    stats = evaluate(backend, dev, on_step=record)
    require(len(trace) == stats['open_loop']['all']['total'] > stats['invalid'], 'no valid generated steps')
    return dict(layout=backend.config.manifest(), data=fingerprint(dev), trace=trace, **stats)


class Audit:
    def __init__(self, out, phase):
        self.out = out
        self.phase = phase

    def load(self, config, steps, dev):
        from sd_server.native.backend import NativeBackend

        require(steps == 2 and len(dev) == 2, 'need two real train and two real dev recordings')
        self.backend = NativeBackend(layout=config.layout, step_seconds=config.step_seconds, max_new_tokens=config.max_output)
        self.backend.config = config
        return self.backend.model, self.backend.processor

    def check_gradients(self, params):
        model = self.backend.model
        expected = {id(p) for name, p in model.llm.named_parameters() if 'lora_' in name}
        require(expected and expected == {id(p) for p in params.values()}, 'expected only decoder LoRA')
        for name, param in model.named_parameters():
            active = id(param) in expected
            require(param.requires_grad == active and (param.grad is not None) == active,
                    f'unexpected trainability or gradient: {name}')

    def before_export(self, adapters, dev):
        if self.phase != 'resume':
            return
        if self.backend.config.layout == 'segments':
            from native_train.branches import check_branches

            check_branches(self.backend.model, self.backend.processor, self.backend.config, dev,
                           self.out / 'branch-differences.json')
        # Merge in place for inference, retaining the actual trained adapters for the subsequent export.
        self.adapters = adapters
        adapters.merge_adapter()
        try:
            self.backend.model.eval()
            result = replay(self.backend, dev)
            (self.out / 'before.json').write_text(json.dumps(result))
        finally:
            adapters.unmerge_adapter()


def worker(args):
    import torch

    require(torch.cuda.is_available() and torch.cuda.is_bf16_supported(), 'real BF16 CUDA required')
    torch.use_deterministic_algorithms(True)
    out = args.out / ('continuous' if args.phase == 'continuous' else 'restart')
    if args.phase == 'reload':
        from native_data.isolation import Boundary
        from sd_server.native.backend import NativeBackend

        backend = NativeBackend(checkpoint=out / 'final', layout=args.layout, step_seconds=args.step_seconds,
                                max_new_tokens=args.max_output)
        dev = train.development_set(args.data, backend.config, Boundary.load(args.regression), 0, 2)
        result = replay(backend, dev)
        (out / 'after.json').write_text(json.dumps(result))
        return
    opts = train.options(['--out', str(out), '--data', str(args.data), '--regression', str(args.regression),
                          '--layout', args.layout, '--step-seconds', str(args.step_seconds), '--max-output', str(args.max_output),
                          '--history-seconds', str(args.history_seconds), '--context', str(args.context),
                          '--limit', '2', '--accum', '1', '--epochs', '1', '--eval-episodes', '2', '--seed', '0'])
    if args.phase == 'pause':
        opts.stop_after = 1
    audit = Audit(out, args.phase)
    train.fit(opts, audit=audit)
    if args.phase == 'resume':
        from peft import get_peft_model_state_dict
        from safetensors.torch import load_file

        expected = get_peft_model_state_dict(audit.adapters, save_embedding_layers=False)
        actual = load_file(str(out / 'final/adapter/adapter_model.safetensors'))
        require(actual and actual.keys() == expected.keys(), 'missing or extra exported tensors')
        for key, tensor in actual.items():
            torch.testing.assert_close(tensor, expected[key].cpu(), rtol=0, atol=0)


def compare_curves(a, b):
    def events(rows, name):
        return [r for r in rows if r['split'] == name]

    for rows, starts in [(a, [0]), (b, [0, 1])]:
        require([r['step'] for r in events(rows, 'start')] == starts, 'wrong resume step')
        require(all(r['steps'] == 2 and r['split'] in ('start', 'train', 'dev') for r in rows), 'wrong schedule')
        updates = events(rows, 'train')
        require([r['step'] for r in updates] == [1, 2], 'missing or duplicate optimizer step')
        require(len({p for r in updates for p in r['batch']}) == 2, 'missing distinct recordings')
        for r in updates:
            require(len(r['batch']) == 1 and r['target_tokens'] > 0 and math.isfinite(r['loss'])
                    and 0 < r['grad_norm'] < math.inf, 'invalid supervision or gradients')
            rate = train.learning_rate(events(rows, 'start')[0]['run']['lr'], r['step'], 2)
            require(r['lr'] == rate, 'learning rate does not follow two-step schedule')
    for left, right in zip(events(a, 'train'), events(b, 'train'), strict=True):
        for key in ('batch', 'windows', 'target_tokens', 'lr', 'loss', 'grad_norm'):
            require(left[key] == right[key], f'step {left["step"]}: {key} differs')
    dev = events(a, 'dev')
    require(dev == events(b, 'dev') and [r['step'] for r in dev] == [0, 2], 'dev metrics differ')
    return dev[-1]['teacher_forced']


def compare_states(first, second, step):
    import torch

    def load(path):
        state = torch.load(path, map_location='cpu', weights_only=True)
        require(state['step'] == step and state['weights'], f'wrong checkpoint: {path}')
        return state

    a, b = load(first), load(second)
    require(a['run'] == b['run'], 'different initial settings or recordings')
    for key in ('weights', 'optimizer', 'cpu', 'cuda'):
        torch.testing.assert_close(a[key], b[key], rtol=0, atol=0)
    if step:
        states = a['optimizer']['state'].values()
        require(len(states) == len(a['weights']) and all(v['step'].item() == step for v in states),
                'optimizer state missing or wrong step')
        require(any(v['exp_avg'].count_nonzero().item() for v in states), 'no optimizer update')
    return a['run']


def check_updates(out):
    import torch

    last = None
    for filename in ('entry-0.pt', 'first.pt', 'state.pt'):
        weights = torch.load(out / filename, map_location='cpu', weights_only=True)['weights']
        require(all('lora_' in k and torch.isfinite(p).all().item() for k, p in weights.items()),
                'nonfinite or non-LoRA trainable weights')
        if last is not None:
            require(weights.keys() == last.keys() and any(not torch.equal(p, last[k]) for k, p in weights.items()),
                    f'no LoRA weight changed at {filename}')
        last = weights


def compare_replay(before, after, layout, teacher):
    require(before['layout'] == layout and before['data'] == after['data'], 'wrong layout or dev media')
    trace = before['trace']
    require(len(trace) == teacher['all']['total'] > 0 and len({row[0] for row in trace}) == 2,
            'missing generated steps or episodes')
    for left, right in zip(trace, after['trace'], strict=True):
        require(left == right, f'changed generation at {left[0]}:{left[1]}')
    require(before == after, 'reloaded evaluation differs')
    for kind in ('wait', 'command', 'say', 'all'):
        require(teacher.get(kind, {}).get('total') == before['open_loop'].get(kind, {}).get('total'),
                f'different {kind} coverage')
    return {k: v for k, v in after.items() if k != 'trace'}


def verify(out, launch):
    out.mkdir(parents=True, exist_ok=False)
    a, b = out / 'continuous', out / 'restart'
    launch('continuous')
    launch('pause')
    require(not (b / 'final').exists(), 'pause exported too early')
    run = compare_states(a / 'entry-0.pt', b / 'entry-0.pt', 0)
    require(compare_states(a / 'first.pt', b / 'state.pt', 1) == run, 'pause run changed')
    launch('resume')
    require(compare_states(a / 'first.pt', b / 'entry-1.pt', 1) == run, 'checkpoint was not restored')
    require(compare_states(a / 'state.pt', b / 'state.pt', 2) == run, 'resumed run changed')
    check_updates(a)
    teacher = compare_curves(*[list(map(json.loads, (d / 'curve.jsonl').read_text().splitlines())) for d in (a, b)])
    launch('reload')
    before, after = [json.loads((b / name).read_text()) for name in ('before.json', 'after.json')]
    require(before['data'] == run['dev'], 'dev recordings changed before export')
    generated = compare_replay(before, after, run['layout'], teacher)
    result = dict(run=run, teacher_forced=teacher, generated=generated,
                  uncovered=[k for k in ('wait', 'command', 'say') if k not in teacher])
    (out / 'verified.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))


def main():
    p = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    p.add_argument('--data', type=Path, required=True)
    p.add_argument('--regression', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--layout', choices=['turns', 'segments'], default='turns')
    p.add_argument('--step-seconds', type=float, default=.2)
    p.add_argument('--max-output', type=int, default=48)
    p.add_argument('--context', type=int, default=8192)
    p.add_argument('--history-seconds', type=float, choices=[0., 1.], default=0.)
    p.add_argument('--phase', choices=['continuous', 'pause', 'resume', 'reload'], help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.phase:
        worker(args)
        return

    def launch(phase):
        subprocess.run([sys.executable, '-I', str(Path(__file__).resolve()), *sys.argv[1:], '--phase', phase],
                       check=True, env={**os.environ, 'CUBLAS_WORKSPACE_CONFIG': ':4096:8'})

    verify(args.out, launch)


if __name__ == '__main__':
    main()
