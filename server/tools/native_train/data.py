import hashlib
import json
import random
import re
from collections.abc import Iterator
from pathlib import Path

import numpy as np
from PIL import Image

from native_data.episode import replay
from sd_server.native.layout import Step


def recordings(root: Path, split: str, step_seconds: float, boundary) -> list[Path]:
    from native_data.script import split_for_seed

    if split not in ('train', 'dev', 'holdout'):
        raise ValueError(f"unknown split {split}")
    paths = []
    for path in sorted((root / split).iterdir()):
        if not path.is_dir():
            continue
        meta = json.loads((path / 'meta.json').read_text())
        seed = meta['seed']
        if not (type(seed) is int and path.name == meta['id'] == f'native-{seed:09d}'
                and meta.get('split') == split == split_for_seed(seed) and meta['step_seconds'] == step_seconds):
            raise ValueError(f"wrong split, recording ID or step size: {path}")
        kind = meta['generator']
        if kind not in ('world', 'gen') or (kind == 'world' and split != 'train'):
            raise ValueError(f"unexpected generator: {path}")
        if not meta['task_ids']:
            raise ValueError(f"missing tasks: {path}")
        for task in meta['task_ids']:
            boundary.page(task, 'world/os.html' if kind == 'world' else 'gen/app.html')
        boundary.voice(meta['voice_id'])
        episode = json.loads((path / 'episode.json').read_text())
        if episode['success'] is not True or episode['label_source'] != 'script+rules' or not episode['utterances']:
            raise ValueError(f"not a successful scripted recording: {path}")
        for turn in episode['utterances']:
            boundary.voice(turn['voice_id'])
            boundary.text(turn['text'])
        paths.append(path)
    if not paths:
        raise ValueError(f"no {split} recordings in {root}")
    return paths


def fingerprint(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        steps = (path / 'steps.jsonl').read_bytes()
        episode = hashlib.sha256(hashlib.sha256(steps).digest())
        frames = sorted({json.loads(line)['frame'] for line in steps.splitlines()})
        directory = path.resolve() / 'frames'
        for name in frames:
            if not re.fullmatch(r'frames/[0-9]+\.png', name) or (path / name).resolve().parent != directory:
                raise ValueError(f'unsafe frame path: {name}')
        for name in ('meta.json', 'episode.json', 'frames.jsonl', 'audio.wav', *frames):
            episode.update(name.encode() + b'\0')
            with (path / name).open('rb') as source:
                episode.update(hashlib.file_digest(source, 'sha256').digest())
        digest.update(episode.digest())
    return digest.hexdigest()


def batches(paths: list[Path], epochs: int, accum: int, seed: int, completed: int):
    per_epoch = (len(paths) + accum - 1) // accum
    for epoch in range(completed // per_epoch, epochs):
        order = paths.copy()
        random.Random(seed + epoch).shuffle(order)
        for i in range(0, len(paths), accum):
            step = epoch * per_epoch + i // accum + 1
            if step > completed:
                yield step, order[i:i + accum]


def read_steps(root: Path) -> Iterator[tuple[Step, str]]:
    previous_path = previous_rgb = None
    for obs, target in replay(root):
        audio = np.frombuffer(obs.pcm16, dtype="<i2").astype(np.float32) / 32768
        frame = None
        if obs.frame != previous_path:
            with Image.open(obs.frame) as image:
                rgb = image.convert("RGB")
            key = (rgb.size, rgb.tobytes())
            if key != previous_rgb:
                frame = rgb
            previous_path, previous_rgb = obs.frame, key
        yield Step(audio, frame, obs.results), target
