import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from voices import audio
from voices.acoustics import SETTINGS, limit

from voices.bank import Cache, VoiceBank
from voices.check import run
from voices.style import Style

from .episode import RATE, dump, require
from .isolation import VOICES, Excluded


@dataclass(frozen=True)
class CheckedClips:
    tracks: dict
    checks: dict


def bank_for(directory, engine):
    require(engine.name == "kokoro", "open Kokoro engine required")
    return VoiceBank(list(VOICES), {"kokoro": engine}, cache=Cache(directory / ".raw"))


def clip_path(directory, line):
    return directory / line.key[:2] / (line.key + ".wav")


def synthesize(scene, directory: Path, bank, checker):
    for line in scene.lines.values():
        path = clip_path(directory, line)
        report = path.with_suffix(".json")
        if report.exists():
            require(json.loads(report.read_text())["checker"] == checker.name, "changed checker; use a fresh clip directory")
            continue
        voice = bank.get(line.voice)
        require(voice.engine == "kokoro", "open Kokoro engine required")
        signal = voice.synthesize(line.text, Style(rate=line.speed))
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / path.name
            valid = np.isfinite(signal).all() and len(signal) >= RATE // 10 and np.max(np.abs(signal)) > 0.01
            result = dict(key=line.key, checker=checker.name, passed=False, reason="empty TTS")
            if valid:
                audio.write_wav(staged, signal)
                decoded, _ = audio.read_wav(staged)
                check = run(checker, decoded, line.text, voice.lang)
                result.update(passed=check.passed, error=check.error, missing=check.missing, keywords=check.keywords,
                              reason=None if check.passed else "missing keywords" if check.missing else "speech mismatch")
                if check.passed:
                    result["sha256"] = hashlib.sha256(staged.read_bytes()).hexdigest()
                    staged.replace(path)
            proof = Path(tmp) / report.name
            proof.write_text(dump(result))
            proof.replace(report)


def clips_for(scene, directory):
    clips, checks = {}, {}
    for key, line in scene.lines.items():
        path = clip_path(directory, line)
        check = json.loads(path.with_suffix(".json").read_text())
        require(check["key"] == line.key and check["checker"], "invalid speech check")
        if check["passed"] is not True:
            raise Excluded(check["reason"] or "unchecked speech")
        if scene.grants and (line.speaker == "user" or scene.same_distance) and key not in ("aside", "hurry") and check.get("error") != 0:
            raise Excluded("unclear instruction or permission")
        require(check["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest(), "clip changed after speech check")
        x, rate = audio.read_wav(path)
        require(rate == RATE and len(x) >= RATE // 10 and np.max(np.abs(x)) > 0.01, "bad clip")
        clips[key], checks[key] = x, check
    return CheckedClips(clips, checks)


def room(signal, profile, rng):
    if profile == "clean":
        return signal
    p = SETTINGS[profile]
    gain = 10 ** (rng.uniform(*p.gain_db) / 20)
    wet = signal * gain
    distance = rng.uniform(*p.distance)
    for i in range(1, 9):
        delay = round(RATE * (i + rng.random()) * 0.009)
        wet[delay:] += signal[:-delay] * gain * rng.choice((-1, 1)) * min(0.3, distance / 5) / i
    return wet


def microphone(script, clips, length):
    """No whole-episode normalization, centered filters, or noise scaled with future speech."""
    scene = script.scene
    mix = np.zeros(length, dtype=np.float32)
    if scene.profile != "clean":
        snr = random.Random(scene.sound_seed).uniform(*SETTINGS[scene.profile].snr_db)
        mix += np.random.default_rng(scene.sound_seed).normal(0, 10 ** ((-26 - snr) / 20), length).astype(np.float32)
    for i, u in enumerate(script.utterances):
        start, end = round(u["t0"] * RATE), round(u["t1"] * RATE)
        clip = clips[u["key"]]
        require(0 <= start < end <= length and end - start == len(clip), "misaligned speech")
        profile = "far_field" if u["speaker"] == "bystander" and not scene.same_distance else scene.profile
        dry = np.pad(clip, (0, min(length - end, RATE // 10)))
        mix[start:start + len(dry)] += room(dry, profile, random.Random((scene.sound_seed << 16) + i))
    return (limit(mix) * 32767).astype("<i2").tobytes()
