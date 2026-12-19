import json
import re
import wave
from io import BytesIO
from types import SimpleNamespace

import numpy as np
from native_data.capture import digest
from native_data.episode import RATE, dump, parse, require, rows
from native_data.isolation import VOICE_IDS, Boundary, signature
from native_data.script import Line
from native_data.sound import clip_path, clips_for
from route_c.leak import evaluation_texts
from voices.audio import read_wav, resample, write_wav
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


def inside(root, path):
    require(path.resolve().is_relative_to(root.resolve()), 'clip outside dedicated directory')
    return path


def checked_clip(root, line, hashes):
    path = inside(root, clip_path(root, line))
    inside(root, path.with_suffix('.json'))
    with wave.open(str(path)) as f:
        require(f.getparams()[:3] == (1, 2, RATE), 'expected mono 16k PCM16')
        samples = f.getnframes()
    checked = clips_for(SimpleNamespace(lines={'request': line}, grants={}), root)
    check, pcm = checked.checks['request'], checked.tracks['request']
    require(check['sha256'] not in hashes and samples == len(pcm) and samples <= 30 * RATE, 'duplicate, truncated or long clip')
    require(check.get('error') == 0 and not check.get('missing') and check['checker'].strip().lower() not in ('', 'none', 'unchecked'),
            'need exact speech quality check')
    hashes.add(check['sha256'])
    return np.asarray(pcm, dtype=np.float32), check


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
        pcm, check = checked_clip(root, line, hashes)
        clips[task.utterance] = pcm
        proofs[task.id] = dict(**rec, check=check, samples=len(pcm))
    require(len(sources) == 1, 'do not mix human and synthesized voices')
    return clips, dict(source=sources.pop(), clips=proofs)


PRESET_CONDITION = 'qwen3tts-custom-v1'
PRESETS = {
    'zh': ('qwen3tts-serena-zh', 'serena', 3066, 'Chinese'),
    'en': ('qwen3tts-aiden-en', 'aiden', 2861, 'English'),
}
PRESET_GENERATION = dict(
    model='Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice', revision='0c0e3051f131929182e2c023b9537f8b1c68adfe',
    model_sha256='38b1d5971bdbd982b561cccec982669a53b0537c3cf5e9bd4778ed07bb2f5137',
    speech_tokenizer_sha256='836b7b357f5ea43e889936a3709af68dfe3751881acefe4ecf0dbd30ba571258',
    generation_config_sha256='f1b90b4513f3b34c62851049e2492d7b4c5940daf1276f89c82b8ef04127f3aa',
    seed=0, instruct='', non_streaming_mode=True, sample_rate=24000,
)


def require_presets(reserved):
    specs = read_specs()
    bank = {v.id.lower(): v for v in specs}
    require(len(bank) == len(specs), 'ambiguous voice IDs')
    taken = {str(v).strip().lower() for v in reserved}
    for alias in tuple(taken):
        spec = bank.get(alias)
        if spec and spec.engine == 'qwen3tts' and spec.params.get('mode') == 'custom':
            taken.add(spec.params['speaker'].lower())
    names = {part for v in taken for part in re.split('[^a-z0-9]+', v)}
    for lang, (voice, speaker, sid, _) in PRESETS.items():
        spec = bank.get(voice)
        require(spec and spec.id == voice and spec.engine == 'qwen3tts' and spec.lang == lang and spec.weight > 0
                and spec.params.get('mode') == 'custom' and set(spec.params) == {'mode', 'speaker'}
                and spec.params['speaker'].lower() == speaker, 'unexpected CustomVoice preset')
        require(not {speaker, str(sid)} & names, 'reserved preset identity')


def sealed_json(root, path, expected):
    def unique(items):
        obj = dict(items)
        require(len(obj) == len(items), 'duplicate audit field')
        return obj

    raw = inside(root, path).read_bytes()
    require(digest(raw) == expected, 'preset audit digest mismatch')
    return json.loads(raw, object_pairs_hook=unique)


def preset_speech(suite, root, reserved, hashes, index_sha256):
    require(len(suite) == 18 and fingerprint(suite) == LOCK, 'need complete locked preset suite')
    require_presets(reserved)
    index = sealed_json(root, root / 'index.json', index_sha256)
    require(set(index) == {'suite', 'condition', 'source_sha256', 'checks'} and index['suite'] == LOCK
            and index['condition'] == PRESET_CONDITION, 'unexpected preset protocol')
    source = sealed_json(root, root / 'source.json', index['source_sha256'])
    require(set(source) == {'generation', 'auditor', 'clips'} and dump(source['generation']) == dump(PRESET_GENERATION),
            'unexpected preset generation')
    auditor = source['auditor'].strip().lower() if isinstance(source['auditor'], str) else ''
    require(auditor not in ('', 'none', 'unchecked', 'unknown'), 'missing source auditor')
    require(source['clips'].keys() == index['checks'].keys() == {c.task.id for c in suite}, 'incomplete preset audit')
    clips, proofs = {}, {}
    for case in suite:
        task = case.task
        voice, speaker, sid, language = PRESETS[task.lang]
        line = Line(task.utterance, voice, 1.0)
        path = clip_path(root, line)
        check = sealed_json(root, path.with_suffix('.json'), index['checks'][task.id])
        require(set(check) <= {'key', 'checker', 'passed', 'error', 'missing', 'sha256', 'keywords', 'reason'}
                and check.get('key') == line.key and check.get('passed') is True and check.get('missing') == []
                and not check.get('reason') and type(check.get('error')) in (int, float) and 'sha256' in check
                and isinstance(check.get('checker'), str) and check['checker'].strip().lower() not in (auditor, 'unknown'),
                'need independent preset quality check')
        native = inside(root, path.with_suffix('.24k.wav')).read_bytes()
        native_sha = digest(native)
        record = dict(voice_id=voice, speaker=speaker, speaker_id=sid, language=language, key=line.key,
                      native_sha256=native_sha, sha256=check['sha256'])
        require(dump(source['clips'][task.id]) == dump(record) and native_sha not in hashes, 'wrong or duplicate preset source')
        hashes.add(native_sha)
        with wave.open(BytesIO(native)) as f:
            require(f.getparams()[:3] == (1, 2, PRESET_GENERATION['sample_rate']) and f.getnframes() <= 30 * f.getframerate(),
                    'expected mono 24k PCM16 source')
            frames = f.getnframes()
        signal, rate = read_wav(BytesIO(native))
        require(len(signal) == frames, 'truncated preset source')
        converted = BytesIO()
        write_wav(converted, resample(signal, rate))
        require(digest(converted.getvalue()) == record['sha256'], 'preset resampling mismatch')
        pcm, verified = checked_clip(root, line, hashes)
        require(check == verified, 'changed preset quality check')
        clips[task.utterance] = pcm
        proofs[task.id] = dict(**record, check=check, check_sha256=index['checks'][task.id], samples=len(pcm))
    return clips, dict(source=PRESET_CONDITION, index_sha256=index_sha256, source_sha256=index['source_sha256'],
                       generation=source['generation'], auditor=source['auditor'], clips=proofs)


def prepare(suite, exclude, pilot, recorded, audio, reserve_voices=(), *, preset_index_sha256=None):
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
    if preset_index_sha256 is not None:
        require(audio is not None, 'preset condition needs audio')
        clips, proof['speech'] = preset_speech(suite, audio, guard.voices, hashes, preset_index_sha256)
    elif audio:
        clips, proof['speech'] = speech(suite, audio, guard.voices, hashes)
    return clips, proof
