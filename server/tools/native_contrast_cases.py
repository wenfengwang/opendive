"""Synthetic sound gates, not speech. Only Step crosses the free replay boundary."""

import hashlib
import random
from collections import Counter
from dataclasses import dataclass, replace
from itertools import product

import numpy as np
from PIL import Image, ImageDraw

from native_action import CONFIG, labels
from native_head_fit import synthetic
from sd_server.native.layout import RATE, WAIT, Step

SAMPLES = round(CONFIG.step_seconds * RATE)
STEPS = 6
RADIUS = 30
ARMS = {"single": ("original", "retimed"), "choice": ("fixed", "variable")}
BOARDS = {
    "seen": (((132, 227), (606, 148)), ((351, 663), (843, 805))),
    "recombined": (((132, 805), (606, 663)), ((351, 148), (843, 227))),
    "novel": (((210, 415), (720, 585)), ((275, 900), (915, 340))),
}
TRAIN_XY = {p for pair in BOARDS["seen"] for p in pair}


@dataclass(frozen=True)
class Trial:
    task: str
    positions: str
    board: int
    swap: int
    cue: int | None
    lead: int | None
    phase: float = 0.0

    @property
    def points(self):
        pair = BOARDS[self.positions][self.board]
        return pair[self.swap], pair[1 - self.swap]

    @property
    def target(self):
        if self.cue is not None:
            return self.points[self.cue if self.task == "choice" else 0]

    def steps(self):
        image = Image.new("RGB", (1000, 1000), "#241530")
        colors = ("#ffd150", "#56dfd4") if self.task == "choice" else ("#ffd150",)
        for (x, y), color in zip(self.points, colors):
            ImageDraw.Draw(image).ellipse((x - RADIUS, y - RADIUS, x + RADIUS, y + RADIUS), fill=color)
        for i in range(STEPS):
            audio = np.zeros(SAMPLES, np.float32)
            if i == self.lead:
                hz = (410, 680)[self.cue]
                audio[:] = 0.18 * np.sin(2 * np.pi * hz * (np.arange(SAMPLES) / RATE) + self.phase)
            yield Step(audio, image if not i else None)

    def gold(self, i):
        return WAIT if i != self.lead else "click %d,%d" % self.target


def original(seed, variable):
    leads = [0, 1, 1, 2] if variable else [1] * 4
    random.Random(seed).shuffle(leads)
    for lead, episode in zip(leads, synthetic(), strict=True):
        (start, _), (tone, click), result = episode
        # Move one leading silent step between episodes; preserve all four post-click results.
        before = [(Step(start.audio.copy(), start.frame if not i else None), WAIT) for i in range(lead)]
        yield (*before, (Step(tone.audio, None if lead else start.frame), click), result)


def choices(seed, variable):
    rng = random.Random(seed)
    trials = [Trial("choice", "seen", board, swap, None, None) for board, swap in product(range(2), repeat=2)]
    # Phase zero at lead one anchors the pure time-only and position-only comparisons.
    other = [0, 2]
    rng.shuffle(other)
    for lead in [1, *other]:
        phase = 0.0 if lead == 1 else rng.uniform(0, 2 * np.pi)
        for board, swap, cue in product(range(2), repeat=3):
            trials.append(Trial("choice", "seen", board, swap, cue, lead if variable else 1, phase))
    rng.shuffle(trials)
    return trials


def training(seed, arm):
    if arm in ARMS["single"]:
        yield from original(seed, arm == "retimed")
    elif arm in ARMS["choice"]:
        for trial in choices(seed, arm == "variable"):
            yield tuple((step, trial.gold(i)) for i, step in enumerate(trial.steps()))
    else:
        raise ValueError(arm)


def evaluation(task):
    for positions, board, swap in product(BOARDS, range(2), range(2)):
        quiet = Trial(task, positions, board, swap, None, None)
        yield quiet
        for lead, cue in product((1, 3, 4), range(2)):
            yield replace(quiet, lead=lead, cue=cue)


def fingerprint(step):
    pcm = hashlib.sha256(step.audio.tobytes()).hexdigest()
    frame = hashlib.sha256(step.frame.tobytes()).hexdigest() if step.frame is not None else None
    return pcm, frame, step.results


def audit(episodes, prefixes, *, train=True):
    counts = Counter()
    digest = hashlib.sha256()
    for episode in episodes:
        counts["episodes"] += 1
        history = []
        clicks = 0
        for i, (step, line) in enumerate(episode):
            if step.audio.shape != (SAMPLES,) or step.audio.dtype != np.float32 or (step.frame is not None) != (i == 0):
                raise ValueError("unexpected observation boundary")
            history.append(fingerprint(step))
            if prefixes.setdefault(tuple(history), line) != line:
                raise ValueError("conflicting labels for identical observable prefix")
            digest.update(repr((history[-1], line)).encode())
            click = labels(line)[0] == 1
            if click != bool(np.any(step.audio)) or (train and click and labels(line)[1:] not in TRAIN_XY):
                raise ValueError("cue or coordinate mismatch")
            clicks += click
            counts["steps"] += 1
            counts["clicks"] += click
            if click:
                counts[f"lead_{i}"] += 1
        if clicks > 1:
            raise ValueError("multiple cues")
        counts["silent"] += not clicks
    return dict(counts, sha256=digest.hexdigest())
