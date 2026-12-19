"""Post-hoc agreement with recorded lines, not desktop success. Indices are 200 ms input steps."""

from native_action import labels
from native_contrast_stats import distribution, rate
from native_data.episode import require
from sd_server.native.layout import WAIT


def metrics(episodes, predictions):
    require([ep.path.name for ep in episodes] == list(predictions), 'different replay cohort or order')
    steps, first, complete = [], [], []
    for ep in episodes:
        require(ep.eligible, 'unsupported episode')
        rows = predictions[ep.path.name]
        local = []
        for target, row in zip(ep.targets, rows, strict=True):
            require(row.get('forced') is None and not row['interrupted'], 'expected autonomous replay')
            line = None if row['invalid'] else row['line']
            issued = line not in (None, WAIT)
            xy = labels(line)[1:] if issued else ()
            local.append(dict(gold=target.line, line=line, exact=line == target.line, issued=issued,
                              action=target.line != WAIT, xy=xy, target_xy=target.codes[1:]))
        steps.extend(local)
        complete.append(all(r['exact'] for r in local))
        i = next((i for i, r in enumerate(local) if r['action']), None)
        j = next((i for i, r in enumerate(local) if r['issued']), None)
        if i is not None:
            first.append(dict(exact=i == j and local[i]['exact'], missing=j is None,
                              early=j is not None and j < i, late=j is not None and j > i,
                              wrong=i == j and not local[i]['exact'], target_xy=local[i]['target_xy'],
                              xy=local[j]['xy'] if j is not None else ()))

    def errors(records):
        pairs = [(r['xy'], r['target_xy']) for r in records if r['xy'] and r['target_xy']]
        return [distribution(abs(xy[k] - target[k]) for xy, target in pairs) for k in (0, 1)]

    actions = [r for r in steps if r['action']]
    return dict(episodes=len(episodes), steps=len(steps), episode_exact=rate(complete),
                step_exact=rate(r['exact'] for r in steps), action_exact=rate(r['exact'] for r in actions),
                first_action_exact=rate(r['exact'] for r in first),
                **{'first_' + k: rate(r[k] for r in first) for k in ('early', 'late', 'wrong', 'missing')},
                invalid=rate(r['line'] is None for r in steps),
                non_wait_on_wait=rate(r['issued'] for r in steps if not r['action']),
                missing_action=rate(not r['issued'] for r in actions),
                wrong_action=rate(r['issued'] and not r['exact'] for r in actions),
                verb_exact={v: rate(r['exact'] for r in actions if r['gold'].startswith(v + ' '))
                            for v in ('click', 'type', 'say')},
                first_action_abs_xy=errors(first), same_step_abs_xy=errors(actions))


def wait_control(episodes, expected):
    wait = dict(line=WAIT, invalid=False, interrupted=False)
    result = metrics(episodes, {ep.path.name: [wait] * len(ep.observations) for ep in episodes})
    require(all(result[k] == v for k, v in expected.items()), 'all-wait baseline differs from coverage')
    return result
