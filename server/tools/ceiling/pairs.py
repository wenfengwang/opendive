"""Pair two complete ceiling --arm text runs without modifying their directories and emit sanitized JSON."""

import argparse
import json
import os
import re
import stat
from collections import Counter, defaultdict
from io import BytesIO
from pathlib import Path

from PIL import Image
from closed_loop.executor import clamp
from closed_loop.tasks import Obs
from native_data.capture import digest
from native_data.episode import dump, parse
from native_data.script import SCREEN
from native_eval.timing import rate
from route_c import gen
from sd_server.native import base

from .__main__ import summarize
from .cases import cases, fingerprint
from .inputs import LOCK
from .loop import classify
from .outcomes import diagnose, full_summary
from .qwen_omni import _REVISION as OMNI_REVISION

_VISUAL = 'ceiling.visual_models:factory'
_MINI = 'ceiling.minicpm:factory'
_OMNI = 'ceiling.qwen_omni:factory'
_GEMMA = 'ceiling.gemma_av:factory'
_MODELS = {
    base.REVISION: (base.MODEL_ID, _MINI),
    OMNI_REVISION: ('Qwen/Qwen3-Omni-30B-A3B-Instruct', _OMNI),
    '43c9d014b231474fa7212dbb48a762566c2b255d': ('google/gemma-4-12B-it', _GEMMA),
    '37561816e66b5b9153b1b64c10968c18c1e6f4a0': ('Qwen/Qwen3.8-27B', _VISUAL),
    '1cda14dd71a3f47115850eb790f416f165da1cb5': ('Qwen/Qwen3.6-27B', _VISUAL),
    '3ade2378fc84032d5017c1a9c93c4eaa77d65e57': ('tencent/UI-Mate-27B', _VISUAL),
}
_KINDS = {'action', 'finish', 'truncated', 'refusal', 'unsupported', 'failure', 'empty', 'parse_error',
          'malformed_thinking', 'empty_thinking', 'missing_final', 'invalid_special_token', 'empty_template',
          'embedded_eos', 'invalid_termination'}


class InvalidBatch(ValueError):
    pass


def _check(ok, message):
    if not ok:
        raise InvalidBatch(message)


def _read(root, name, task=None):
    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root, flags)
    try:
        parent = os.open(task, flags, dir_fd=directory) if task else os.dup(directory)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 8 << 20:
                    raise OSError
                return stream.read(info.st_size)
        finally:
            os.close(parent)
    finally:
        os.close(directory)


def _unique(items):
    obj = dict(items)
    _check(len(obj) == len(items), 'duplicate JSON field')
    return obj


def _sha(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


def _image(root, task):
    try:
        with Image.open(BytesIO(_read(root, '00.png', task)), formats=['PNG']) as image:
            if image.mode == 'RGB' and list(image.size) == SCREEN and image.n_frames == 1:
                return digest(image.tobytes())
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        pass
    return None


def _header(run, suite):
    opts, proof = run['options'], run['inputs']
    _check(run['complete'] is True and run['active'] is None and run['ended'] >= run['started']
           and run['renderer'] and run['peak_allocated_bytes'].keys() == run['tasks'].keys(), 'incomplete batch')
    _check(opts['arm'] == 'text' and opts['audio'] is None and opts['preset_index_sha256'] is None
           and 'speech' not in proof and 'native_layout' not in run and 'local_ice_candidates' not in run, 'expected a text-only arm')
    _check(proof['suite'] == LOCK and run['tasks'] == {c.task.id: c.task.utterance for c in suite}, 'task suite or request mismatch')
    _check(_sha(proof['exclude']) and isinstance(opts['reserve_voice'], list) and len(proof['recorded']) == len(opts['recorded'])
           and all(p['episodes'] > 0 and _sha(p['sha256']) for p in [proof['pilot'], *proof['recorded']]), 'incomplete evidence of data isolation')
    model, adapter = _MODELS.get(opts['model_version'], (None, None))
    _check(model and opts['model'].strip() and opts['adapter'] == adapter
           and run['audio_supported'] is (adapter != _VISUAL), 'model revision or action protocol mismatch')
    _check(run['gpu'].strip() and opts['gpu_use'] in ('shared', 'exclusive') and run['commit'].strip()
           and not run['commit'].endswith('+dirty') and all(run['versions'][k] for k in ('python', 'torch', 'transformers')),
           'incomplete run environment details')
    return model


def _decision(output, model, adapter, before):
    kind = classify(output.copy())
    _check(kind in _KINDS and type(output['new_tokens']) is type(output['max_new_tokens']) is int
           and (output['max_new_tokens'] == 4096 or adapter == _MINI), 'invalid decision or token budget')
    rejected = output['new_tokens'] == 0 and output.get('unsupported') is True
    _check(_sha(output.get('generation_sha256')) or (adapter == _GEMMA and rejected), 'missing generation record')
    _check(output.get('protocol') == ('unified' if adapter == _VISUAL else None)
           and output.get('config_for') == (model if adapter == _VISUAL else None)
           and output.get('enable_thinking') is (None if adapter == _OMNI else True)
           and output.get('audio_samples', 0) == 0 and output.get('audio_f32le_sha256') is None
           and output.get('do_sample', False) is False and output.get('num_beams', 1) == 1
           and ('template_sha256' in output) == (adapter == _MINI)
           and ('revision' not in output or adapter == _OMNI and output['revision'] == OMNI_REVISION),
           'model, thinking mode, input or action protocol mismatch at this step')
    if adapter == _VISUAL:
        _check(output['image_grid_thw'] == [1, 44, 80] and _sha(output['prompt_sha256'])
               and output.get('reasoning_effort') == ('medium' if model == 'Qwen/Qwen3.8-27B' else None), 'visual settings mismatch')
    elif adapter == _MINI:
        _check(output['use_tts_template'] is True and output['do_sample'] is False and output['num_beams'] == 1
               and _sha(output['template_sha256']), 'template or decoding settings mismatch')
    elif adapter == _OMNI and not rejected:
        _check(output['revision'] == OMNI_REVISION and output['audio_samples'] == 0
               and output['rgb_sha256'] == before.get('rgb_sha256'), 'input or snapshot revision mismatch')
    elif adapter == _GEMMA:
        _check('thinking_tokens' in output or rejected, 'inconsistent thinking mode record')
    if kind in ('action', 'finish'):
        _check(output['raw'].strip(' \r\n') == output['line'] and (output['line'] == 'finish') == (kind == 'finish')
               and not output.get('boundary_error'), 'raw output does not match the unified action format')
    else:
        _check(output['line'] is None, 'command recorded for a non-action output')
    return kind


def _view(case, view):
    state = view['state']
    _check(state['key'] == case.page.key and state['ready'] is True and isinstance(state['sort'], dict)
           and isinstance(state['pressed'], list) and isinstance(state['submits'], dict) and isinstance(view['rects'], dict)
           and state['modal'] in (None, 'confirm') and isinstance(state['removed'], list) and type(state['early']) is int
           and state['values']['mode'] in ('m0', 'm1', 'm2')
           and all(type(state['values'][k]) is type(v) for k, v in case.page.init.items() if k in state['values']),
           'page or state mismatch')
    progress = case.progress(Obs(state, view['rects']))
    _check(dump(progress) == dump(view['progress']), 'recorded progress does not match the actual state')
    return progress['done']


def _reset(page, state):
    content = page.spec['blocks'][0]['items'][0]
    values, sort = page.init, {content['id']: None}
    if content['type'] == 'tabs':
        path = [('tab', content['id'], content['active'])]
        values = {k: v for k, v in page.init.items() if k not in page.path or page.path[k] == path}
        values[content['id']] = content['active']
        sort = {}
    expected = dict(values=values, sort=sort, clicks=[], pressed=[], submits={}, removed=[], early=0, modal=None)
    return all(state[k] == v for k, v in expected.items())


def _episode(case, row, model, adapter):
    task, steps, view = case.task, row['steps'], row['initial']
    single = task.level == '1'
    limit = 1 if single else 24
    _check(row['task'] == task.id and row['lang'] == task.lang and row['group'] == ('single' if single else 'full')
           and 1 <= len(steps) <= limit and 'commands' not in row and 'timing' not in row, 'task, group or step count mismatch')
    done = _view(case, view)
    _check(not done and _reset(case.page, view['state']), 'initial page state was not reset')
    actions = 0
    for i, step in enumerate(steps, 1):
        out = step['output']
        kind = _decision(out, model, adapter, view)
        _check(kind == step['kind'] and step['input'] == view['frame'] == f'{i-1:02}.png', 'input frame or output kind mismatch')
        if kind != 'action':
            _check(i == len(steps) and not {'command', 'execution', 'after'}.intersection(step), 'execution continued after a non-action output')
            stop = 'premature_finish' if kind == 'finish' and not done else kind
            break
        cmd = parse(out['line'], SCREEN)
        if 'at' in cmd:
            cmd['at'] = [clamp(x, n) for x, n in zip(cmd['at'], SCREEN, strict=True)]
        _check(dump(cmd) == dump(step['command']) and step['execution']['status'] == 'succeeded', 'action or execution record mismatch')
        previous, view = view['state'], step['after']
        _check(view['frame'] == f'{i:02}.png' and (not view.get('rgb_sha256') or _sha(view['rgb_sha256'])), 'post-action frame record mismatch')
        done = _view(case, view)
        state = view['state']
        _check(state['values'].keys() >= previous['values'].keys(), 'previously loaded fields disappeared from the page record')
        if state['pressed'] == previous['pressed']:
            _check(dump(state['submits']) == dump(previous['submits']), 'submission snapshot changed without a new button press')
        else:
            snapshot = {k: state['values'][k] for k in case.page.init if k in state['values']}
            _check(previous['modal'] == 'confirm' and state['modal'] is None and 'at' in cmd
                   and state['pressed'] == [*previous['pressed'], 'save'] and dump(state['submits']) == dump({'save': snapshot}),
                   'confirmation count or submission snapshot mismatch')
        actions += 1
    else:
        _check(actions == limit, 'action trace ended early')
        stop = 'single_step' if single else 'step_limit'
    _check(row['success'] is done and row['stop'] == stop and row['actions'] == actions
           and row['no_legal_output'] is (not actions and kind != 'finish')
           and row['new_tokens'] == sum(s['output']['new_tokens'] for s in steps), 'final state, stop reason or call statistics mismatch')
    if not single:
        verified = diagnose(case, row)
        _check('unknown_step' not in verified and dump(row['outcome']) == dump(verified), 'behavior diagnosis does not match the trace')


def _batch(root, suite, side):
    where = 'batch'
    try:
        run = json.loads(_read(root, 'run.json'), object_pairs_hook=_unique)
        model = _header(run, suite)
        rows, images = {}, {}
        for i, case in enumerate(suite, 1):
            where = f'episode {i}'
            task = case.task.id
            row = json.loads(_read(root, 'episode.json', task), object_pairs_hook=_unique)
            _episode(case, row, model, run['options']['adapter'])
            rows[task], images[task] = row, _image(root, task)
        where = 'summary'
        _check(dump(summarize(list(rows.values()))) == dump(run['summary']), 'batch summary does not match individual episodes')
        return run, model, rows, images
    except InvalidBatch as exc:
        raise InvalidBatch(f'{side} {where}: {exc}') from None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, RecursionError):
        raise InvalidBatch(f'{side} {where}: missing or malformed data') from None


def _mismatch(starts):
    issues = []
    for key in ('state', 'rects'):
        if not all(v[key] for v, _ in starts) or len({dump(v[key]) for v, _ in starts}) != 1:
            issues.append(key)
    if any(rgb is None for _, rgb in starts):
        issues.append('missing_image')
    if any(not _sha(v.get('rgb_sha256')) or rgb and v['rgb_sha256'] != rgb for v, rgb in starts):
        issues.append('unverified_rgb')
    if len({rgb for _, rgb in starts if rgb}) > 1:
        issues.append('pixels')
    return issues


def _matrix(pairs):
    all_pairs = dict.fromkeys(('both', 'left_only', 'right_only', 'neither'), 0)
    same_screen = dict(all_pairs, incomparable=0)
    reasons = Counter()
    for left, right, issues in pairs:
        result = ('both' if right else 'left_only') if left else ('right_only' if right else 'neither')
        all_pairs[result] += 1
        same_screen['incomparable' if issues else result] += 1
        reasons.update(issues)
    return dict(n=len(pairs), all=all_pairs, same_screen=same_screen, mismatches=reasons)


def _by_language(pairs):
    return dict(**_matrix([p for _, p in pairs]),
                by_language={lang: _matrix([p for l, p in pairs if l == lang]) for lang in ('en', 'zh')})


def _effects(row):
    return {effect for e in row['outcome']['errors'] for effect in e['effects']}


def _stats(rows):
    stats = dict(success=rate(sum(r['success'] for r in rows), len(rows)), stop=Counter(r['stop'] for r in rows),
                 calls=sum(len(r['steps']) for r in rows), actions=sum(r['actions'] for r in rows))
    if rows[0]['group'] == 'full':
        stats.update(full_summary(rows))
        for effect in ('duplicate_submit', 'wrong_submit'):
            stats[effect] = rate(sum(effect in _effects(r) for r in rows), len(rows))
    return stats


def _first(rows, sorts):
    steps = [r['steps'][0] for r in rows]
    if any(s['kind'] != 'action' for s in steps):
        return 'no_action_on_one_or_both', None
    same = steps[0]['command'] == steps[1]['command']
    if any('at' not in s['command'] for s in steps):
        return ('same_scroll' if same else 'different_actions'), same
    ids = []
    for row, s in zip(rows, steps):
        clicks = s['after']['state'].get('clicks')
        event = s.get('actual')
        if not (isinstance(event, dict) and event.get('id') and clicks == row['initial']['state']['clicks'] + [event]):
            return 'unknown_target', same
        ids.append(event['id'])
    if ids[0] != ids[1]:
        return 'different_controls', same
    if any(g.sid == ids[0] and all(s['after']['state']['sort'].get(g.table) == g.key for s in steps) for g in sorts):
        return 'shared_sort', same
    return 'same_control', same


def _target(row):
    outcome = row['outcome']
    flags = sorted(_effects(row) & {'duplicate_submit', 'wrong_submit'})
    if outcome['post_done_actions']:
        flags.append('acted_after_done')
    elif row['stop'] == 'finish':
        flags.append('immediate_finish')
    if outcome['errors']:
        repaired = full_summary([row])['first_error']['repaired']['k']
        flags.append('first_error_repaired' if repaired else 'first_error_without_verified_repair')
    return dict(success=row['success'], stop=row['stop'], calls=len(row['steps']), actions=row['actions'], events=flags)


def _report(suite, batches):
    report, pages = {}, defaultdict(list)
    for group in ('full', 'single'):
        selected = [c for c in suite if (c.task.level == '1') == (group == 'single')]
        pairs = []
        for c in selected:
            task = c.task.id
            if group == 'full':
                pages[c.page.key].append(c)
            a, b = [rows[task] for rows, _ in batches.values()]
            issues = _mismatch([(rows[task]['initial'], images[task]) for rows, images in batches.values()])
            pairs.append((c.task.lang, (a['success'], b['success'], issues)))
        report[group] = _by_language(pairs)
        for side, (rows, _) in batches.items():
            report[group][side] = _stats([rows[c.task.id] for c in selected])

    details, pairs = [], []
    for a, b in pages.values():
        _check(a.page.spec == b.page.spec and a.submission != b.submission, 'inconsistent dual-target definitions')
        sorts = set.intersection(*({g for stage in c.page.stages for g in stage if isinstance(g, gen.Sort)} for c in (a, b)))
        detail = dict(lang=a.task.lang, shared_sort_goal=bool(sorts))
        starts, solved = [], []
        for side, (rows, images) in batches.items():
            two = [rows[c.task.id] for c in (a, b)]
            initial = [(r['initial'], images[r['task']]) for r in two]
            starts.extend(initial)
            issues = _mismatch(initial)
            first, same = ('incomparable', None) if issues else _first(two, sorts)
            solved.append(all(r['success'] for r in two))
            detail[side] = dict(both_done=solved[-1], mismatches=issues, first=first, same_command=same,
                                targets=[_target(r) for r in two])
        detail['mismatches'] = _mismatch(starts)
        detail['same_task_mismatches'] = [_mismatch(starts[i::2]) for i in (0, 1)]
        details.append(detail)
        pairs.append((a.task.lang, (*solved, detail['mismatches'])))
    dual = report['dual_targets'] = dict(**_by_language(pairs), pairs=details)
    for side in batches:
        records = [d[side] for d in details]
        dual[side] = dict(both_done=rate(sum(r['both_done'] for r in records), len(records)),
                          same_screen_both_done=rate(sum(r['both_done'] and not r['mismatches'] for r in records), len(records)),
                          first=Counter(r['first'] for r in records))
    return report


def compare(left: Path, right: Path) -> dict:
    """Compare candidates in directory order. Raise InvalidBatch for incomplete batch evidence or a protocol mismatch."""
    suite = cases()
    _check(fingerprint(suite) == LOCK, 'local task suite does not match the locked fingerprint')
    a, left_model, left_rows, left_images = _batch(left, suite, 'left')
    b, right_model, right_rows, right_images = _batch(right, suite, 'right')
    _check(left_model != right_model, 'expected two distinct candidate base models')
    _check(all(a[k] == b[k] for k in ('gpu', 'commit', 'inputs'))
           and all(a['options'][k] == b['options'][k] for k in ('gpu_use', 'reserve_voice')), 'experimental conditions or data isolation evidence differ')
    if a['options']['adapter'] == b['options']['adapter'] == _VISUAL:
        for task, row in left_rows.items():
            for x, y in zip(row['steps'], right_rows[task]['steps']):
                _check(x['output']['prompt_sha256'] == y['output']['prompt_sha256'], 'visual prompt digest mismatch for identical requests and histories')
                if x['output']['line'] != y['output']['line']:
                    break
    differences = [k for k in ('python', 'torch', 'transformers', 'torchaudio', 'minicpmo-utils', 'peft', 'aiortc', 'piper-tts')
                   if a['versions'].get(k) != b['versions'].get(k)]
    return dict(models=dict(left=left_model, right=right_model), gpu_use=a['options']['gpu_use'], software_differences=differences,
                **_report(suite, dict(left=(left_rows, left_images), right=(right_rows, right_images))))


def main(argv=None):
    parser = argparse.ArgumentParser(prog='ceiling.pairs', description=__doc__, allow_abbrev=False)
    parser.add_argument('left', type=Path, help='batch directory for the left candidate (contains run.json)')
    parser.add_argument('right', type=Path, help='batch directory for the right candidate (contains run.json)')
    args = parser.parse_args(argv)
    try:
        print(dump(compare(args.left, args.right)), end='')
    except InvalidBatch as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
