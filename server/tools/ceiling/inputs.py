import json
import re
import wave
from types import SimpleNamespace

import numpy as np
from native_data.capture import digest
from native_data.episode import RATE, dump, parse, require, rows
from native_data.isolation import VOICE_IDS, Boundary, signature
from native_data.script import Line
from native_data.sound import clip_path, clips_for
from route_c.leak import evaluation_texts
from voices.bank import read_specs

from .cases import fingerprint

LOCK = '4c2c4ebdbbec3c1e0356d6342879596a0fb18c99d1c535b3c35eb43b4a7d69f4'


def reserve(root, guard, hashes, *, pilot=False):
    paths = sorted(p for p in root.glob('*/native-*') if p.is_dir())
    splits = {path.parent.name for path in paths}
    require(paths and splits <= {'train', 'dev'} and (not pilot or len(splits) == 2), 'expected audited native capture root')
    content, proofs = set(), []
    for path in paths:
        meta = json.loads((path / 'meta.json').read_text())
        episode = json.loads((path / 'episode.json').read_text())
        require(meta['split'] == path.parent.name and meta['id'] == path.name and episode['success'] is True, 'invalid recording')
        guard.ids.update(meta['task_ids'])
        turns = episode['utterances']
        require(turns and episode['speech_checks'], 'missing recorded speech metadata')
        guard.voices.update(t['voice_id'] for t in turns)
        hashes.update(check['sha256'] for check in episode['speech_checks'].values())
        for speaker in {t['speaker'] for t in turns}:
            lines = [t['text'] for t in turns if t['speaker'] == speaker]
            for i in range(len(lines)):
                content.update(' '.join(lines[i:j]) for j in range(i + 1, len(lines) + 1))
        for step in rows(path / 'steps.jsonl'):
            cmd = parse(step['target'], meta['screen'])
            if cmd and 'text' in cmd:
                content.add(cmd['text'])
        proofs.append(digest(dump([meta, episode]).encode()))
    guard.add(map(signature, content))
    return dict(episodes=len(paths), sha256=digest(dump([proofs, sorted(content)]).encode()))


def identity(spec):
    if spec.engine == 'kokoro':
        return spec.engine, spec.params['voice']
    return spec.engine, spec.params['model'], spec.params.get('speaker')


def speech(suite, root, reserved, hashes):
    index = json.loads((root / 'index.json').read_text())
    require(index.keys() == {c.task.id for c in suite}, 'need exactly one clip per case')
    voices = {v.id: v for v in read_specs() if v.engine in ('kokoro', 'piper')}
    used = {identity(voices[v]) for v in reserved if v in voices}
    sources, clips, proofs = set(), {}, {}
    for case in suite:
        task = case.task
        rec = index[task.id]
        voice = rec['voice_id']
        require(voice not in reserved, 'reserved voice')
        if voice in voices:
            spec = voices[voice]
            require(spec.lang == task.lang and spec.weight > 0 and identity(spec) not in used, 'unavailable voice')
            sources.add('synthetic')
        else:
            require(re.fullmatch('human-[a-z0-9-]+', voice) and rec.get('dedicated') is True and rec.get('consented') is True,
                    'unknown, non-dedicated or unapproved speaker')
            sources.add('human')
        line = Line(task.utterance, voice, float(rec.get('speed', 1)))
        path = clip_path(root, line)
        for file in (path, path.with_suffix('.json')):
            require(file.resolve().is_relative_to(root.resolve()), 'clip outside dedicated directory')
        with wave.open(str(path)) as f:
            require(f.getparams()[:3] == (1, 2, RATE), 'expected mono 16k PCM16')
            samples = f.getnframes()
        checked = clips_for(SimpleNamespace(lines={'request': line}, grants={}), root)
        check, pcm = checked.checks['request'], checked.tracks['request']
        require(check['sha256'] not in hashes and samples == len(pcm) and samples <= 30 * RATE, 'duplicate, truncated or long clip')
        require(check.get('error') == 0 and not check.get('missing') and check['checker'].strip().lower() not in ('', 'none', 'unchecked'),
                'need exact speech quality check')
        hashes.add(check['sha256'])
        clips[task.utterance] = np.asarray(pcm, dtype=np.float32)
        proofs[task.id] = dict(**rec, check=check, samples=samples)
    require(len(sources) == 1, 'do not mix human and synthesized voices')
    return clips, dict(source=sources.pop(), clips=proofs)


def prepare(suite, exclude, pilot, recorded, audio, reserve_voices=()):
    require(fingerprint(suite) == LOCK and exclude.is_file(), 'case drift or missing exclusion manifest')
    guard = Boundary.load(exclude)
    guard.add(map(signature, evaluation_texts()))
    guard.voices.update(VOICE_IDS)
    guard.voices.update(reserve_voices)
    hashes = set()
    proof = dict(suite=LOCK, exclude=digest(exclude.read_bytes()), pilot=reserve(pilot, guard, hashes, pilot=True),
                 recorded=[reserve(root, guard, hashes) for root in recorded])
    for case in suite:
        guard.page(case.task.id, case.task.app.page)
        guard.text(case.task.utterance)
    clips = {}
    if audio:
        clips, proof['speech'] = speech(suite, audio, guard.voices, hashes)
    return clips, proof
