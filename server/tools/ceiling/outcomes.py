"""Retrospective evidence only; never used by the policy, stop rule or scorer."""

from collections import Counter


def _deficits(case, view):
    progress = view['progress']
    missing = set(range(progress['total'])) - set(progress['reached'])
    deficits = {f'lost_goal:{i}' for i in missing} | {f'extra:{k}' for k in progress['extra']}
    mode = view['state']['values'].get('mode')
    if mode is not None and mode not in (case.page.init['mode'], case.submission['mode']):
        deficits.add('wrong_mode')
    return deficits


def _next_frame(before, step, following):
    if following is None:
        return 'no_call'
    after = step['after']
    if not (before.get('frame') and after.get('frame') and before['frame'] != after['frame']
            and step.get('input') == before['frame'] and following.get('input') == after['frame']
            and before.get('rgb_sha256') and after.get('rgb_sha256')):
        return 'unknown'
    return 'changed' if after['rgb_sha256'] != before['rgb_sha256'] else 'same_pixels'


def _recorded(view):
    return (view and {'reached', 'total', 'extra', 'done'}.issubset(view.get('progress') or {})
            and {'pressed', 'values'}.issubset(view.get('state') or {}))


def diagnose(case, row):
    steps = row['steps']
    before = row.get('initial')
    if not steps or not case.submission or case.task.id != row['task'] or not _recorded(before) or before['progress']['done']:
        return dict(unknown_step=0)
    first = None
    post, errors, unlinked = [], [], []
    for i, step in enumerate(steps, 1):
        if step['kind'] != 'action':
            if i != len(steps):
                return dict(unknown_step=i)
            break
        after = step.get('after')
        if not (step.get('command') and (step.get('execution') or {}).get('status') == 'succeeded'
                and _recorded(after)):
            return dict(unknown_step=i)
        if first is not None:
            post.append(i)
        elif after['progress']['done']:
            first = i

        deficits = _deficits(case, after)
        added = deficits - _deficits(case, before)
        state = after['state']
        saves = state['pressed'].count('save')
        if saves > before['state']['pressed'].count('save'):
            if saves > 1:
                added.add('duplicate_submit')
            if 'save' not in state.get('submits', {}):
                return dict(unknown_step=i)
            if state['submits']['save'] != case.submission:
                added.add('wrong_submit')

        unresolved = deficits | {'duplicate_submit', 'wrong_submit'}
        for error in errors:
            if error['repaired_step'] is None and unresolved.isdisjoint(error['effects']):
                error['repaired_step'] = i
                error['repair_linked'] = not unlinked or unlinked[-1] < error['step']
        following = steps[i] if i < len(steps) else None
        frame = _next_frame(before, step, following)
        if frame == 'unknown':
            unlinked.append(i)
        if added:
            errors.append(dict(step=i, effects=sorted(added), next_frame=frame,
                               next_kind=following['kind'] if following else None, repaired_step=None))
        before = after

    if before['progress']['done'] != row['success']:
        return dict(unknown_step=len(steps))
    return dict(first_done_step=first, post_done_actions=post, lost_final=first is not None and not row['success'],
                post_done_errors=[e['step'] for e in errors if e['step'] in post], errors=errors, unlinked=unlinked)


def full_summary(rows):
    from native_eval.timing import rate

    known = [(r, r['outcome']) for r in rows if 'first_done_step' in r.get('outcome', {})]
    done = [(r, o) for r, o in known if o['first_done_step'] is not None]
    errors = [(r, o['errors'][0]) for r, o in known if o['errors']]
    acted = [(r, e) for r, e in errors if e['next_frame'] == 'changed' and e['next_kind'] == 'action']
    repaired = [r for r, e in acted if e.get('repair_linked')]
    return dict(
        unknown=len(rows) - len(known),
        success_without_further_action=rate(sum(r['success'] and not o['post_done_actions'] for r, o in done), len(rows)),
        after_first_done=dict(
            reached=rate(len(done), len(rows)),
            acted=rate(sum(bool(o['post_done_actions']) for _, o in done), len(done)),
            error=rate(sum(bool(o['post_done_errors']) for _, o in done), len(done)),
            lost_final=rate(sum(o['lost_final'] for _, o in done), len(done)),
            immediate_finish=rate(sum(not o['post_done_actions'] and r['stop'] == 'finish' for r, o in done), len(done))),
        first_error=dict(
            episodes=rate(len(errors), len(rows)), next_frame=Counter(e['next_frame'] for _, e in errors),
            acted_on_changed_frame=rate(len(acted), len(errors)),
            repair_unlinked=sum(e.get('repair_linked') is False for _, e in acted),
            repaired=rate(len(repaired), len(errors)),
            repaired_and_success=rate(sum(r['success'] for r in repaired), len(errors))))


def live_summary(rows):
    from native_eval.timing import rate

    flagged = unflagged_success = unknown = 0
    for row in rows:
        commands = [c for c in row.get('commands', []) if c.get('gate') is None and c.get('status') != 'skipped'
                    and c.get('command', {}).get('type') != 'computer.finish']
        if any(c.get('status') == 'succeeded' and c.get('grade') == 'wrong' and c.get('reason') == 'after_done' for c in commands):
            flagged += 1
        elif 'commands' not in row or any(c.get('status') != 'succeeded' or not c.get('grade')
                                         or (c['grade'] == 'wrong' and not c.get('reason')) for c in commands):
            unknown += 1
        elif row['success']:
            unflagged_success += 1
    return dict(executed_wrong_after_done=rate(flagged, len(rows)),
                success_without_recorded_wrong_after_done=rate(unflagged_success, len(rows)),
                unknown_execution=unknown, recovery_unknown=len(rows))
