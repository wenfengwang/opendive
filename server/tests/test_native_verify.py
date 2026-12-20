import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock

import numpy as np
import pytest

from native_data.isolation import Boundary
from native_train import evaluate, train, verify
from sd_server.native import backend


def test_pause_does_not_shorten_schedule_export_or_touch_holdout(tmp_path, monkeypatch):
    torch = Mock()
    torch.cuda.max_memory_allocated.return_value = 0
    torch.nn.utils.clip_grad_norm_.return_value = .5
    torch.optim.AdamW.return_value.param_groups = [{}]
    monkeypatch.setitem(sys.modules, 'torch', torch)
    monkeypatch.setattr(Boundary, 'load', Mock())
    seen = []

    def paths(root, split, seconds, boundary):
        seen.append(split)
        return [root / split / str(i) for i in range(2)]

    monkeypatch.setattr(train, 'recordings', paths)
    monkeypatch.setattr(train, 'fingerprint', lambda paths: 'test')
    monkeypatch.setattr(train, 'load_base', lambda model: (None, None))
    param = Mock(requires_grad=True)
    param.numel.return_value = 5
    monkeypatch.setattr(train, 'prepare', lambda model, rank: Obj(named_parameters=lambda: [('lora_A', param)]))
    monkeypatch.setattr(train, 'run_batch', lambda *a, **kw: dict(target_tokens=4, loss=1., windows=1))
    monkeypatch.setattr(train, 'save', lambda path, run, step, params, opt: path.write_text(str(step)))
    monkeypatch.setattr(train, 'resume', lambda path, *args: int(path.read_text()) if path.exists() else 0)
    export = Mock()
    monkeypatch.setattr(train, 'export', export)
    args = ['--data', str(tmp_path), '--regression', 'unused', '--out', str(tmp_path), '--accum', '1']
    with pytest.raises(ValueError, match='precede'):
        train.fit(train.options([*args, '--stop-after', '2']))
    train.fit(train.options([*args, '--stop-after', '1']))
    export.assert_not_called()
    assert (tmp_path / 'state.pt').read_text() == '1'
    train.fit(train.options(args))
    assert 'holdout' not in seen
    export.assert_called_once()
    rows = list(map(json.loads, (tmp_path / 'curve.jsonl').read_text().splitlines()))
    assert [r['step'] for r in rows if r['split'] == 'start'] == [0, 1]
    updates = [r for r in rows if r['split'] == 'train']
    assert [r['step'] for r in updates] == [1, 2]
    assert updates[0]['batch'] != updates[1]['batch']
    assert [r['lr'] for r in updates] == [train.learning_rate(.0001, step, 2) for step in (1, 2)]
    train.fit(train.options([*args, '--out', str(tmp_path / 'final-run'), '--final-holdout']))
    assert seen.count('holdout') == 1 and seen[-1] == 'holdout'


@pytest.mark.parametrize('extra, expected, layout', [([], 'dev', 'turns'),
                                                    (['--split', 'holdout', '--layout', 'segments'], 'holdout', 'segments')])
def test_autonomous_evaluation_split_is_explicit(monkeypatch, extra, expected, layout):
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--regression', 'unused', '--data', 'unused', *extra])
    monkeypatch.setattr(Boundary, 'load', Mock())
    paths = Mock(return_value=[])
    monkeypatch.setattr(evaluate, 'recordings', paths)
    policy = Mock()
    policy.config.manifest.return_value = {}
    monkeypatch.setattr(backend, 'NativeBackend', Mock(return_value=policy))
    monkeypatch.setattr(evaluate, 'evaluate', Mock(return_value={}))
    evaluate.main()
    assert paths.call_args.args[1] == expected
    assert backend.NativeBackend.call_args.kwargs['layout'] == layout


def test_verification_propagates_layout_to_training_and_both_live_policies(tmp_path, monkeypatch):
    args = Obj(phase='pause', out=tmp_path, data=tmp_path, regression=tmp_path, history_seconds=0.,
               context=1024, layout='segments', step_seconds=.2, max_output=48)
    monkeypatch.setitem(sys.modules, 'torch', Mock())
    monkeypatch.setattr(train, 'fit', Mock())
    verify.worker(args)
    opts = train.fit.call_args.args[0]
    assert opts.layout == 'segments' and not opts.final_holdout
    monkeypatch.setattr(backend, 'NativeBackend', Mock())
    audit = train.fit.call_args.kwargs['audit']
    audit.load(train.LayoutConfig(layout=opts.layout), 2, ['a', 'b'])
    assert backend.NativeBackend.call_args.kwargs['layout'] == 'segments'
    monkeypatch.setattr(Boundary, 'load', Mock())
    monkeypatch.setattr(train, 'development_set', Mock())
    monkeypatch.setattr(verify, 'replay', Mock(side_effect=RuntimeError('no real data')))
    args.phase = 'reload'
    with pytest.raises(RuntimeError, match='no real data'):
        verify.worker(args)
    assert backend.NativeBackend.call_args.kwargs['layout'] == 'segments'
    assert backend.NativeBackend.call_args.kwargs['checkpoint'] == tmp_path / 'restart/final'


def curves():
    start = dict(step=0, steps=2, split='start', run={'lr': .001})
    dev = dict(step=0, steps=2, split='dev', teacher_forced={'all': {'total': 2}})
    first = dict(step=1, steps=2, split='train', batch=['first'], grad_norm=.4, windows=2,
                 target_tokens=10, loss=1., lr=.001)
    last = dict(first, step=2, batch=['second'], lr=train.learning_rate(.001, 2, 2))
    a = [start, dev, first, last, dict(dev, step=2)]
    return a, copy.deepcopy([*a[:3], dict(start, step=1), *a[3:]])


@pytest.mark.parametrize('change', [dict(step=1), dict(steps=1), dict(batch=['other']), dict(grad_norm=0),
                                    dict(loss=float('nan')), dict(target_tokens=0), dict(lr=.001)])
def test_resume_requires_exact_learning_order_and_valid_updates(change):
    a, b = curves()
    assert verify.compare_curves(a, b) == a[-1]['teacher_forced']
    b[4].update(change)
    with pytest.raises(RuntimeError):
        verify.compare_curves(a, b)


def test_restart_must_actually_resume_and_complete_both_steps():
    a, b = curves()
    for partial in (a, b[:4], b[1:]):
        with pytest.raises(RuntimeError):
            verify.compare_curves(a, partial)


@pytest.mark.parametrize('key', ['weights', 'optimizer', 'cpu', 'cuda'])
def test_restored_entry_matches_each_saved_component_exactly(monkeypatch, key):
    state = dict(step=1, run={}, weights={'a': 1.}, optimizer={'state': {}}, cpu=3, cuda=4)
    states = iter([state, {**state, key: 2}])

    def exact(a, b, *, rtol, atol):
        assert rtol == atol == 0
        if a != b:
            raise AssertionError('mismatched state')

    torch = Obj(load=lambda *a, **kw: next(states), testing=Obj(assert_close=exact))
    monkeypatch.setitem(sys.modules, 'torch', torch)
    with pytest.raises(AssertionError, match='mismatched state'):
        verify.compare_states('saved', 'entry', 1)


def test_gradient_boundary_is_checked_without_requiring_nonzero_grad_for_every_tensor(tmp_path):
    audit = verify.Audit(tmp_path, 'pause')
    lora = Obj(requires_grad=True, grad=0)
    vision = Obj(requires_grad=False, grad=None)
    llm = Obj(named_parameters=lambda: [('lora_A', lora)])
    model = Obj(llm=llm, named_parameters=lambda: [('llm.lora_A', lora), ('vision', vision)])
    audit.backend = Obj(model=model)
    audit.check_gradients({'lora_A': lora})
    vision.grad = 1
    with pytest.raises(RuntimeError, match='vision'):
        audit.check_gradients({'lora_A': lora})


@pytest.mark.parametrize('last', [1., float('nan')])
def test_unchanged_or_nonfinite_adapter_rejected(tmp_path, monkeypatch, last):
    vals = iter((0., 1., last))
    def load(*a, **kw):
        return {'weights': {'layer.lora_B': np.array([next(vals)])}}
    monkeypatch.setitem(sys.modules, 'torch', Obj(load=load, isfinite=np.isfinite, equal=np.array_equal))
    with pytest.raises(RuntimeError):
        verify.check_updates(tmp_path)


def test_pre_export_replay_precedes_unmerge_and_rejects_changed_step(tmp_path, monkeypatch):
    audit = verify.Audit(tmp_path, 'resume')
    audit.backend = Mock()
    calls = []
    adapter = Obj(merge_adapter=lambda: calls.append('merge'), unmerge_adapter=lambda: calls.append('unmerge'))
    teacher = {'all': {'total': 2}, 'wait': {'total': 2}}
    before = dict(trace=[['x', 1, 'a'], ['y', 1, 'b']], data='dev', layout={}, open_loop=teacher)
    monkeypatch.setattr(verify, 'replay', lambda b, d: calls.append('generate') or before)
    audit.before_export(adapter, [])
    assert calls == ['merge', 'generate', 'unmerge']
    after = json.loads((tmp_path / 'before.json').read_text())
    assert 'trace' not in verify.compare_replay(before, after, {}, teacher)
    after['trace'][1][2] = 'different'
    with pytest.raises(RuntimeError, match='changed generation'):
        verify.compare_replay(before, after, {}, teacher)


def test_empty_and_all_invalid_generation_cannot_count_as_equivalence(monkeypatch):
    event = dict(raw='', line='<wait>', output_tokens=1, terminated=True, invalid=True,
                 reset=True, input_tokens=20, cache_tokens=24)
    def evaluate(backend, paths, on_step):
        on_step('dev', 1, event)
        return dict(open_loop={'all': {'total': 1}}, invalid=1)
    monkeypatch.setattr(verify, 'evaluate', evaluate)
    with pytest.raises(RuntimeError, match='empty output'):
        verify.replay(None, [Path('dev')])
    event['raw'] = 'invalid'
    with pytest.raises(RuntimeError, match='no valid'):
        verify.replay(None, [Path('dev')])


def test_worker_failure_never_produces_a_verification_marker(tmp_path):
    launch = Mock(side_effect=[None, RuntimeError('missing data')])
    with pytest.raises(RuntimeError, match='missing data'):
        verify.verify(tmp_path / 'run', launch)
    assert [c.args[0] for c in launch.call_args_list] == ['continuous', 'pause']
    assert not (tmp_path / 'run/verified.json').exists()
    with pytest.raises(FileExistsError):
        verify.verify(tmp_path / 'run', launch)
