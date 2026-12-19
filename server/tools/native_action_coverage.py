"""Read-only R1/R2 label coverage. Fractions: hits, total, Wilson 95% bounds in percent."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

if __name__ == '__main__':
    server = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(server / 'src'), str(server / 'tools')]

from native_action import KIND
from native_action_data import Episode, episodes
from native_data.episode import dump, require, rows
from native_data.isolation import Boundary
from native_data.overlap import activity, intervals
from native_head_stats import fraction
from native_train.metrics import category


def inspect_episode(ep: Episode):
    info = json.loads((ep.path / 'episode.json').read_text())
    spans = list(intervals(info['utterances']))
    window, ongoing, kinds, loss = Counter(), Counter(), Counter(), Counter()
    actions = []
    first_command = None
    for target, step in zip(ep.targets, rows(ep.path / 'steps.jsonl'), strict=True):
        require(step['target'] == target.line, 'recording changed during audit')
        active, continuing = activity(spans, step)
        kinds[target.kind] += 1
        if 'user.' in active:
            window[target.kind] += 1
        if 'user.' in continuing:
            ongoing[target.kind] += 1
        for slot, enabled in zip(('kind', 'x', 'y'), target.loss_mask, strict=True):
            loss[slot] += int(enabled)
        if target.kind == 'wait':
            continue
        if first_command is None and category(target.line) == 'command':
            first_command = step['i']
        actions.append(dict(i=step['i'], cutoff_ms=round(step['t1'] * 1000), kind=target.kind,
                            verb=target.line.partition(' ')[0], xy=target.codes[1:] or None,
                            window=active, ongoing=continuing))
    return dict(id=ep.path.name, eligible=ep.eligible, steps=len(ep.targets), kinds=kinds, loss_counts=loss,
                user_window=window, user_ongoing=ongoing, first_action_i=actions[0]['i'] if actions else None,
                first_command_i=first_command, actions=actions)


def click_fields(records):
    clicks = [a for r in records for a in r['actions'] if a['xy'] is not None]
    return dict(x=[a['xy'][0] for a in clicks], y=[a['xy'][1] for a in clicks],
                xy=[a['xy'] for a in clicks], cutoff_ms=[a['cutoff_ms'] for a in clicks])


def summary(records):
    actions = [a for r in records for a in r['actions']]
    first = [r['actions'][0] for r in records if r['actions']]
    steps = sum(r['steps'] for r in records)
    totals = {}
    for key in ('kinds', 'user_window', 'user_ongoing', 'loss_counts'):
        names = ('kind', 'x', 'y') if key == 'loss_counts' else (*KIND, 'unsupported')
        totals[key] = {k: sum(r[key][k] for r in records) for k in names}
    return dict(episodes=len(records), steps=steps, **totals,
                verbs=Counter(a['verb'] for a in actions), first_verbs=Counter(a['verb'] for a in first),
                first_cutoff_ms=Counter(a['cutoff_ms'] for a in first),
                distinct_clicks={key: len(set(values)) for key, values in click_fields(records).items()},
                all_wait=dict(step_exact=fraction(totals['kinds']['wait'], steps),
                              action_exact=fraction(0, len(actions)), first_action_exact=fraction(0, len(first)),
                              episode_exact=fraction(len(records) - len(first), len(records))))


def coverage(root: Path, boundary):
    return summarize_splits({s: episodes(root, s, boundary) for s in ('train', 'dev')})


def summarize_splits(splits):
    report, clicks = {}, {}
    for split in ('train', 'dev'):
        records = [inspect_episode(ep) for ep in splits[split]]
        eligible = [r for r in records if r['eligible']]
        report[split] = dict(recordings=records, raw=summary(records), eligible=summary(eligible))
        clicks[split] = click_fields(eligible)
    seen = {}
    for key, values in clicks['dev'].items():
        train = set(clicks['train'][key])
        seen[key] = fraction(sum(v in train for v in values), len(values))
    report['dev']['eligible']['clicks_seen_in_train'] = seen
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--regression', type=Path, required=True)
    args = parser.parse_args()
    print(dump(coverage(args.data, Boundary.load(args.regression))), end='')
