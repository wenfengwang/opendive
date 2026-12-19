"""Schedule and fail-closed reduction for the paired spatial experiment. No model required."""

import hashlib
import json
import math
import random
import re
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from functools import cache
from itertools import product
from pathlib import Path

from native_action import CONFIG, GRID, WAIT, action_ids, labels
from native_contrast_cases import RADIUS, STEPS, audit, choices, evaluation, training
from native_contrast_stats import metrics, rate, signature, verify
from sd_server.native.base import REVISION

CODE_SHA = 'f0b44a30af7926cb11bc6354db57d4c8a752f81c364816c1c3ca5042ee21e64a'
SHARDS = ('30c40b9a10386c1bc404568d8829e5aada2e3501d9de6fb46ff80451aff7e077',
          'fe0faef420aca8f771bec1f9fcfaae01206c56b8e64e4429a1ff500c962fbf96',
          '5d0b20153f9bfa88ebcd1cb6bbd5b7cac4c217b3cafb137a291a1b380d8b7821',
          'f61addf4747c94fedcaee059e5d9918ed15543beec494404139a99f2f86c9b31')


SEED = 73
HISTORIES = ('wait', 'teacher')
READOUTS = ('R2', 'spatial', 'paired')
MODES = [(name, mode) for name in READOUTS for mode in ('clean', 'mute', 'shuffle')
         if not (name == 'R2' and mode == 'shuffle')]


def point_diagnostic(episodes, lead):
    points = {t: rows[lead]['point'] for t, rows in episodes.items()}
    hits = {t: math.dist(p, t.target) <= RADIUS for t, p in points.items()}
    result = dict(hit=rate(hits.values()), yellow=rate(math.dist(p, t.points[0]) <= RADIUS for t, p in points.items()),
                  mint=rate(math.dist(p, t.points[1]) <= RADIUS for t, p in points.items()))
    for field, name in (('cue', 'same_image'), ('swap', 'same_audio')):
        result[name] = rate(hit and hits[replace(t, **{field: 1})] for t, hit in hits.items() if getattr(t, field) == 0)
    return result


def partners(trials):
    groups = defaultdict(list)
    for trial in trials:
        if trial.lead is not None:
            groups[replace(trial, cue=None)].append(trial)
    pairs = {}
    for a, b in groups.values():
        if {a.cue, b.cue} != {0, 1} or a.gold(a.lead) == b.gold(b.lead):
            raise ValueError('need both sounds and distinct clicks')
        for i, (left, right) in enumerate(zip(signature(a), signature(b), strict=True)):
            if left[1:] != right[1:] or (left[0] != right[0]) != (i == a.lead):
                raise ValueError('not a same-image sound pair')
        pairs[a], pairs[b] = b, a
    return pairs


@cache
def schedule():
    trials = choices(SEED, variable=True)
    pairs = partners(trials)
    prefixes = {}
    train = audit(training(SEED, 'variable'), prefixes)
    test = audit((((step, t.gold(i)) for i, step in enumerate(t.steps())) for t in evaluation('choice')),
                 prefixes, train=False)
    if (train['episodes'], train['steps'], train['clicks'], len(pairs), test['episodes'], STEPS,
            CONFIG.step_seconds) != (28, 168, 24, 24, 84, 6, 0.2):
        raise ValueError('changed fixtures')
    episodes = []
    for t in trials:
        rows = [dict(pcm=pcm, frame=frame, gold=t.gold(i)) for i, (pcm, frame, _) in enumerate(signature(t))]
        episodes.append(dict(trial=asdict(t), rows=rows, partner=trials.index(pairs[t]) if t in pairs else None))
    return dict(seed=SEED, layout=CONFIG.manifest(), train=train, test=test, episodes=episodes)


def order():
    trials = list(evaluation('choice'))
    random.Random(SEED).shuffle(trials)
    arms = list(product(HISTORIES, MODES))
    for t in trials:
        for history, (name, mode) in arms:
            yield t, history, name, mode
        arms = arms[1:] + arms[:1]


def delivered(t, mode):
    return signature(replace(t, cue=None, lead=None) if mode == 'mute' else t)


@cache
def repeats():
    train = {signature(t) for t in choices(SEED, variable=True)}
    counts = {m: Counter(delivered(t, m) for t in evaluation('choice')) for m in ('clean', 'mute', 'shuffle')}
    return train, counts


def identity(t, history, name, mode):
    train, counts = repeats()
    inputs = delivered(t, mode)
    return dict(case='replay', history=history, readout=name, mode=mode, trial=asdict(t),
                original_in_train=signature(t) in train, input_in_train=inputs in train,
                input_multiplicity=counts[mode][inputs])


def check_steps(rows, expected):
    verify(rows, expected)
    cached = 0
    for row in rows:
        if not all(type(v) is int and 0 <= v < GRID for v in row['point']) or len(row['point']) != 2:
            raise ValueError('missing or invalid candidate')
        if row['interrupted'] is not False or type(row['invalid']) is not bool or type(row['terminated']) is not bool:
            raise ValueError('unexpected interruption or invalid flags')
        if row['line'] != (WAIT if row['invalid'] else row['raw']) or not row['invalid'] and not row['terminated']:
            raise ValueError('unvalidated action')
        codes = labels(row['line'])
        if codes[0] == 1 and list(codes[1:]) != row['point']:
            raise ValueError('click differs from candidate')
        if codes[0] == 2:
            if row['bank'] != 'text' or not row['committed'] or not row['ids']:
                raise ValueError('missing text write')
        else:
            click = codes[0] == 1
            ids = list(action_ids(codes))
            if (row['committed'] != (ids if click else []) or row['bank'] != ('action' if click else 'text')
                    or not row['invalid'] and row['ids'] != ids):
                raise ValueError('unexpected action write')
        if not cached < row['observed'] <= row['cached'] == row['observed'] + len(row['committed']) <= CONFIG.context:
            raise ValueError('cache mismatch')
        cached = row['cached']
        if not all(math.isfinite(row[key]) and row[key] >= 0 for key in
                   ('encode_ms', 'prefill_ms', 'read_ms', 'ready_ms', 'commit_ms', 'total_ms', 'finished')):
            raise ValueError('invalid timing')
        if not (math.isclose(row['ready_ms'], sum(row[k] for k in ('encode_ms', 'prefill_ms', 'read_ms')), abs_tol=1e-5)
                and math.isclose(row['commit_ms'], (row['done'] - row['ready']) * 1000, abs_tol=1e-5)
                and math.isclose(row['total_ms'], row['ready_ms'] + row['commit_ms'], abs_tol=1e-5)
                and row['total_ms'] <= row['next_ms'] - row['queue_ms'] + 1e-5):
            raise ValueError('inconsistent step timing')


def summarize_group(group, mode):
    stats = metrics(group, clocked=True)
    t = next(iter(group))
    if t.lead is not None:
        stats['point_at_cue_ignoring_kind'] = point_diagnostic(group, t.lead)
    train, _ = repeats()
    stats['original_in_train'] = sum(signature(t) in train for t in group)
    stats['input_in_train'] = sum(delivered(t, mode) in train for t in group)
    stats['distinct_inputs'] = len({delivered(t, mode) for t in group})
    return stats


def check_fit(record, history, root, reference):
    if record['case'] != 'fit' or record['history'] != history:
        raise ValueError('missing fit')
    file = root / f'{history}.safetensors'
    if not file.stat().st_size or record['sha256'] != hashlib.sha256(file.read_bytes()).hexdigest():
        raise ValueError('checkpoint mismatch')
    if (record['before'] != record['after'] or set(record['before']) != set(READOUTS)
            or not all(re.fullmatch('[0-9a-f]{64}', v) for v in record['before'].values())):
        raise ValueError('no matching reload probe')
    episodes = schedule()['episodes']
    if len(record['observations']) != len(episodes):
        raise ValueError('incomplete training observations')
    cells = []
    for i, (episode, obs) in enumerate(zip(episodes, record['observations'], strict=True)):
        ref = reference[i] if reference else obs
        if (obs['patches'] != ref['patches'] or not re.fullmatch('[0-9a-f]{64}', obs['patches'])
                or obs['shape'] != ref['shape'] or obs['shape'][:2] != [32, 32]):
            raise ValueError('mismatched patch observations')
        previous = delta = 0
        for step, row, base in zip(episode['rows'], obs['steps'], ref['steps'], strict=True):
            if not re.fullmatch('[0-9a-f]{64}', row['hidden']) or not delta and row['hidden'] != base['hidden']:
                raise ValueError('changed features before teacher commit')
            codes = labels(step['gold'])
            commit = []
            if codes[0] == 1:
                if obs['patches'] != record['observations'][episode['partner']]['patches']:
                    raise ValueError('paired image changed')
                other = episodes[episode['partner']]['rows'][episode['trial']['lead']]
                cells.append([(y * 32 // 1000) * 32 + x * 32 // 1000
                              for _, x, y in (codes, labels(other['gold']))])
                if history == 'teacher':
                    commit = list(action_ids(codes))
            if (row['committed'] != commit or row['observed'] != base['observed'] + delta
                    or row['observed'] <= previous or row['cached'] != row['observed'] + len(commit)):
                raise ValueError('incorrect training history')
            previous = row['cached']
            delta += len(commit)
    heads = record['heads']
    if (set(heads) != set(READOUTS) or heads['R2']['counts'] != [168, 24, 24]
            or [v['step'] for v in heads['R2']['trace']] != [0, 1, 10, 50, 100]):
        raise ValueError('incomplete coordinate fit')
    for step in heads['R2']['trace']:
        if (len(step['losses']) != 3 or not all(math.isfinite(v) and v >= 0 for v in step['losses'])
                or len(step['gradients']) != 6 or len(step['correct']) != 3):
            raise ValueError('missing fit trace')
    for name, width in (('spatial', 2), ('paired', 3)):
        head = heads[name]
        first, final = head['spatial_losses']
        if (len(first) != width or len(final) != width or first[:2] != heads['spatial']['spatial_losses'][0]
                or not all(math.isfinite(x) and x >= 0 for x in first + final)
                or set(head['spatial_gradients']) != {'query.weight', 'query.bias', 'key.weight', 'offset.weight', 'offset.bias'}):
            raise ValueError('missing or unmatched spatial fit')
        terms = []
        for (a, b, own, rival), expected in zip(head['scores'], cells, strict=True):
            if [a, b] != expected or not math.isfinite(own - rival):
                raise ValueError('wrong paired click')
            terms.append(max(0, rival - own) + math.log1p(math.exp(-abs(own - rival))))
        if name == 'paired' and not math.isclose(sum(terms) / len(terms), final[2], rel_tol=1e-5, abs_tol=1e-6):
            raise ValueError('pair loss inconsistent with scores')


def reduce_log(root: Path):
    groups = defaultdict(dict)
    digest = hashlib.sha256()
    with (root / 'evidence.jsonl').open('rb') as stream:
        def take():
            line = stream.readline()
            if not line:
                raise ValueError('incomplete run')
            digest.update(line)
            return json.loads(line)

        env = take()
        if (env['case'] != 'environment' or env['schedule'] != schedule() or env['model'] != REVISION
                or env['code_sha256'] != CODE_SHA or env['shards'] != list(SHARDS) or not env['cuda']
                or not re.fullmatch('[0-9a-f]{40}', env['revision']) or not env['gpu']
                or env['gpu_use'] not in ('shared', 'exclusive') or env['torch'].split('+')[0] != '2.8.0'
                or env['transformers'] != '4.51.0'):
            raise ValueError('wrong environment or fixtures')
        fits = {}
        reference = None
        for history in HISTORIES:
            record = take()
            check_fit(record, history, root, reference)
            reference = record.pop('observations')
            fits[history] = record
        for t, history, name, mode in order():
            record = take()
            rows = record.pop('records')
            if record != identity(t, history, name, mode):
                raise ValueError('unexpected condition, duplicate or missing replay')
            check_steps(rows, delivered(t, mode))
            timing = 'silent' if t.lead is None else f'lead_{t.lead}'
            groups[history, name, mode, t.positions, timing][t] = rows
        checksum = digest.hexdigest()
        end = take()
        if (end['case'] != 'complete' or end['sha256'] != checksum or not end['peak_bytes'] > 0 or stream.read(1)):
            raise ValueError('incomplete or altered evidence')
    result = {'/'.join(key): summarize_group(group, key[2]) for key, group in groups.items()}
    return dict(environment=env, fits=fits, groups=result, complete=end)
