"""PYTHONPATH=src:tools python -m ceiling --arm check --exclude FILE --pilot DIR"""

import argparse
import asyncio
import importlib
import importlib.metadata
import json
import os
import platform
import re
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from native_data.episode import dump, require

from . import visual_models
from .cases import cases
from .inputs import PRESET_CONDITION, prepare
from .loop import Desk, episode
from .outcomes import full_summary, live_summary


def arguments(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('--arm', required=True, choices=('check', 'preflight', 'text', 'audio', 'live'))
    p.add_argument('--exclude', type=Path, required=True)
    p.add_argument('--pilot', type=Path, required=True)
    p.add_argument('--recorded', type=Path, action='append', default=[])
    p.add_argument('--reserve-voice', action='append', default=[])
    p.add_argument('--audio', type=Path)
    p.add_argument('--preset-index-sha256', help='select the separate CustomVoice condition with the independently audited index digest')
    p.add_argument('--out', type=Path)
    p.add_argument('--adapter')
    p.add_argument('--model', type=Path)
    p.add_argument('--model-version')
    p.add_argument('--gpu-use', choices=('exclusive', 'shared'))
    p.add_argument('--display', type=int, default=292)
    args = p.parse_args(argv)
    if args.arm not in ('check', 'preflight') and not (args.out and args.model and args.model.is_dir() and args.model_version and args.gpu_use):
        p.error('need --out, local --model, --model-version and --gpu-use')
    if args.arm in ('live', 'audio') and not args.audio:
        p.error('need --audio, not a transcript')
    if args.preset_index_sha256 is not None and not (args.audio and args.arm in ('check', 'audio', 'live')
                                                      and re.fullmatch('[0-9a-f]{64}', args.preset_index_sha256)):
        p.error('need audited --preset-index-sha256 with --audio in check, audio or live')
    if args.arm == 'text' and args.audio:
        p.error('no --audio in text arm')
    if args.adapter and args.arm not in ('text', 'audio'):
        p.error('--adapter is only for full inputs')
    visual_adapter = args.adapter in (visual_models.ADAPTER, visual_models.UI_MATE_ADAPTER)
    visual_revision = any(args.model_version == pin.revision for pin in visual_models.PINS.values())
    if args.arm in ('text', 'audio', 'live') and (visual_adapter or visual_revision):
        if args.arm != 'text' or not visual_adapter:
            p.error('pinned visual models require --arm text and an explicit visual --adapter')
        try:
            name = visual_models.config_for(args.model, ui_mate=args.adapter == visual_models.UI_MATE_ADAPTER)
        except (OSError, ValueError):
            p.error('expected a pinned local visual configuration for this adapter')
        if args.model_version != visual_models.PINS[name].revision:
            p.error('--model-version does not match the local visual configuration')
    if args.arm in ('text', 'audio'):
        args.adapter = args.adapter or 'ceiling.minicpm:factory'
    return args


def adapter(name, arm):
    module, entry = name.split(':')
    factory = getattr(importlib.import_module(module), entry)
    if arm == 'audio' and getattr(factory, 'audio', False) is not True:
        raise ValueError('audio not applicable to this adapter')
    return factory


def versions():
    result = {'python': platform.python_version()}
    for name in ('torch', 'torchaudio', 'transformers', 'minicpmo-utils', 'peft'):
        try:
            result[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            result[name] = None
    return result


def summarize(rows, *, speech=None):
    from native_eval.timing import distribution, rate

    result = {}
    for group in ('full', 'single'):
        subset = [r for r in rows if r['group'] == group]
        if not subset:
            continue
        result[group] = dict(success=rate(sum(r['success'] for r in subset), len(subset)),
                             stop=Counter(r['stop'] for r in subset), wall_s=distribution([r['wall_s'] for r in subset]))
        if speech and speech['source'] == PRESET_CONDITION:
            result[group].update(speech_condition=PRESET_CONDITION, preset_index_sha256=speech['index_sha256'])
        if 'steps' in subset[0]:
            steps = [s for r in subset for s in r['steps']]
            result[group].update(no_legal_output=rate(sum(r['no_legal_output'] for r in subset), len(subset)),
                                 outputs=Counter(s['kind'] for s in steps), policy_s=distribution([s['policy_s'] for s in steps]),
                                 tokens=sum(r['new_tokens'] for r in subset))
            if group == 'full':
                result[group]['outcomes'] = full_summary(subset)
        else:
            result[group]['live_observations'] = live_summary(subset)
    return result


async def live(ctx, case, out, work):
    from closed_loop.session import run_episode
    from native_data.capture import digest

    start = time.perf_counter()
    row = await run_episode(ctx, case.task, ctx.native.config(), 0, work)
    row.update(wall_s=time.perf_counter() - start, group='full', timing=ctx.native.last)

    for record in [*row.get('model_calls', []), *(s['native'] for s in row['timing']['steps'])]:
        if 'raw' in record:
            record['raw_sha256'] = digest(record.pop('raw').encode())
    cfg = row['config']
    row['stop'] = ('deadline' if row['duration_after_speech_s'] >= cfg['max_after_speech'] else
                   'quiet' if row['commands'] else 'no_response')
    (out / 'episode.json').write_text(dump(row))
    return row


async def run(args, suite, clips, proof):
    os.environ['HF_HUB_OFFLINE'] = '1'
    from bench.run_scorecard import version
    from closed_loop.session import Context
    from closed_loop.worker import ignore_double_close
    from .isolation import Desktop, local_ice, verify_browser, worker

    worker()
    info = dict(complete=False, commit=version(), inputs=proof, options=json.loads(json.dumps(vars(args), default=str)),
                started=time.time(), tasks={c.task.id: c.task.utterance for c in suite})

    def save():
        tmp = args.out / 'run.tmp'
        tmp.write_text(dump(info))
        tmp.replace(args.out / 'run.json')

    if args.arm == 'live':
        info['local_ice_candidates'] = await local_ice()
    if args.arm != 'preflight':
        args.out.mkdir(parents=True, exist_ok=False)
        save()
    asyncio.get_running_loop().set_exception_handler(ignore_double_close)
    desktop = Desktop(args.display)
    ctx = Context(desktop, clips)
    policy = None
    rows = []
    try:
        desktop.start()
        await ctx.start()
        with TemporaryDirectory() as tmp:
            obs, _ = await Desk(ctx, suite[0].task, Path(tmp)).observe()
            require(obs.state['key'] == suite[0].page.key and obs.rects, 'no development page')
        info['renderer'] = verify_browser(desktop._procs['chrome'].pid)
        require(info['renderer'], 'no protected renderer after page load')
        desktop.kill_apps()
        if args.arm == 'preflight':
            print(dump(dict(renderer=info['renderer'])), end='')
            return
        from torch import cuda

        info.update(versions=versions(), gpu=cuda.get_device_name())
        start = time.perf_counter()
        if args.adapter:
            factory = adapter(args.adapter, args.arm)
            policy = factory(args.model.resolve())
            info['audio_supported'] = getattr(factory, 'audio', False) is True
        else:
            from native_eval.timing import Live
            from sd_server.native.backend import NativeBackend

            policy = NativeBackend(str(args.model.resolve()), step_seconds=.2, layout='segments')
            require(policy.config.layout == 'segments', 'unexpected live layout')
            info['native_layout'] = policy.config.layout
            ctx.native = Live(policy, .2)
        info['load_s'] = time.perf_counter() - start
        for case in suite:
            task = case.task
            info['active'] = task.id
            save()
            out = args.out / task.id
            out.mkdir()
            cuda.reset_peak_memory_stats()
            with TemporaryDirectory() as tmp:
                if ctx.native:
                    row = await live(ctx, case, out, Path(tmp))
                else:
                    request = task.utterance if args.arm == 'text' else clips[task.utterance]
                    row = await episode(case, Desk(ctx, task, Path(tmp)), policy, request, out)
            rows.append(row)
            print(task.id, row['stop'], row['success'], flush=True)
            info.setdefault('peak_allocated_bytes', {})[task.id] = cuda.max_memory_allocated()
    finally:
        try:
            if ctx.server:
                await ctx.stop()
        finally:
            desktop.stop()
            if hasattr(policy, 'close'):
                policy.close()
    info.update(ended=time.time(), active=None, complete=True, summary=summarize(rows, speech=proof.get('speech')))
    save()
    print(dump(info['summary']), end='')


def main():
    args = arguments()
    suite = cases()
    clips, proof = prepare(suite, args.exclude, args.pilot, args.recorded, args.audio, args.reserve_voice,
                           preset_index_sha256=args.preset_index_sha256)
    if args.arm == 'check':
        print(dump(dict(inputs=proof, tasks={c.task.id: c.task.utterance for c in suite})), end='')
        return
    if args.arm == 'live':
        suite = [c for c in suite if c.task.level != '1']
    require(not Path(f'/tmp/.X11-unix/X{args.display}').exists(), 'need unused isolated display')
    asyncio.run(run(args, suite, clips, proof))


if __name__ == '__main__':
    main()
