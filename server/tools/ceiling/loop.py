import asyncio
import time
from dataclasses import asdict

from PIL import Image
from closed_loop.executor import clamp
from closed_loop.tasks import Click, contains, good
from native_data.capture import digest
from native_data.episode import dump, parse, require
from native_data.script import SCREEN

from .commands import LINE
from .outcomes import diagnose


class Desk:
    def __init__(self, ctx, task, work):
        from closed_loop import session

        self.ctx, self.task = ctx, task
        session.setup_app(ctx, task, session.WorldClock(time.time()), work)
        self.video = session.ScreenTrack(ctx.desktop, ctx.executor)

    async def observe(self):
        from closed_loop import session

        for _ in range(10):
            await asyncio.sleep(.12)
            snap = self.ctx.world.latest(session.SID)
            image = Image.fromarray(self.video._frame())
            if snap and snap.state.get('ready') and snap is self.ctx.world.latest(session.SID):
                return session.to_obs(snap, self.task.app), image
        raise RuntimeError('no stable page snapshot')

    async def execute(self, cmd):
        result = await self.ctx.executor.run(cmd)
        if result.status != 'succeeded':
            raise RuntimeError(f'desktop command failed: {result.code}')
        return asdict(result)


def classify(reply):
    require(isinstance(reply['raw'], str) and isinstance(reply['truncated'], bool)
            and 0 <= reply['new_tokens'] <= reply['max_new_tokens'] <= 4096, 'invalid adapter result')
    if reply['truncated']:
        reply.update(raw='', line=None)
        return 'truncated'
    if '<think' in reply['raw'].lower() or '</think' in reply['raw'].lower():
        reply.update(raw='', line=None, boundary_error='malformed_thinking')
    for k in ('refusal', 'unsupported', 'failure'):
        if reply.get(k):
            return k
    if reply.get('boundary_error'):
        return reply['boundary_error']
    line = reply['line']
    if not reply['raw'].strip():
        return 'empty'
    if not isinstance(line, str) or not LINE.fullmatch(line):
        return 'parse_error'
    return 'finish' if line == 'finish' else 'action'


def inspect_action(task, cmd, before, after):
    result = dict(reference_match=good(cmd, before, task))
    if 'at' in cmd:
        expected = [name for action in task.next_actions(before) if isinstance(action, Click) for name in action.names]
        boxes = before.rects
        hits = [k for k, box in boxes.items() if contains(box, cmd['at'])]
        clicks = after.state.get('clicks', [])
        event = clicks[-1] if clicks and clicks != before.state.get('clicks') else None
        result.update(expected=expected, boxes_hit=hits, actual=event, target_hit=event['id'] in expected if event else None)
    return result


async def episode(case, desk, policy, request, out):
    task = case.task
    single = task.level == '1'
    started = time.perf_counter()
    obs, image = await desk.observe()
    require(not task.done(obs) and obs.state['key'] == case.page.key, 'wrong start state')
    history, steps, lost = [], [], set()

    def save():
        require(list(image.size) == SCREEN and image.mode == 'RGB' and obs.state['key'] == case.page.key, 'unexpected view')
        name = f'{len(history):02}.png'
        image.save(out / name)
        return dict(frame=name, rgb_sha256=digest(image.tobytes()), state=obs.state, rects=obs.rects, progress=case.progress(obs))

    initial = view = save()
    for _ in range(1 if single else 24):
        begin = time.perf_counter()
        reply = policy(image=image.copy(), request=request if isinstance(request, str) else request.copy(), history=tuple(history))
        elapsed = time.perf_counter() - begin
        kind = classify(reply)
        step = dict(input=view['frame'], output=reply, policy_s=elapsed, kind=kind)
        steps.append(step)
        if kind != 'action':
            stop = 'premature_finish' if kind == 'finish' and not task.done(obs) else kind
            break
        cmd = parse(reply['line'], SCREEN)
        if 'at' in cmd:
            cmd['at'] = [clamp(value, size) for value, size in zip(cmd['at'], SCREEN, strict=True)]
        step.update(command=cmd, execution=await desk.execute(cmd))
        history.append(reply['line'])
        before, prior = obs, view['progress']
        obs, image = await desk.observe()
        view = save()
        now = view['progress']
        lost.update(set(prior['reached']) - set(now['reached']))
        regained = lost.intersection(now['reached'])
        lost -= regained
        step.update(after=view, **inspect_action(task, cmd, before, obs), regained=sorted(regained),
                    undone_extra=sorted(set(prior['extra']) - set(now['extra'])), after_done=prior['done'])
    else:
        stop = 'single_step' if single else 'step_limit'
    row = dict(task=task.id, lang=task.lang, group='single' if single else 'full', initial=initial, steps=steps,
               success=task.done(obs), stop=stop, no_legal_output=not history and steps[-1]['kind'] != 'finish',
               actions=len(history), new_tokens=sum(s['output']['new_tokens'] for s in steps),
               policy_s=sum(s['policy_s'] for s in steps), wall_s=time.perf_counter() - started)
    if not single:
        row['outcome'] = diagnose(case, row)
    (out / 'episode.json').write_text(dump(row))
    return row
