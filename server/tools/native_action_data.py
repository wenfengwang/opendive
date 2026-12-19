"""Shared R1/R2 supervision for audited 200 ms recordings, without fitting or running a model."""

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from native_action import CONFIG, KIND, SIZES, Policy, labels
from native_data.episode import require
from native_train.data import read_steps, recordings
from sd_server.native.layout import Step


@dataclass(frozen=True)
class Target:
    """Sparse head labels and effective (kind, x, y) mask. Text bodies are history, not head loss."""

    line: str
    codes: tuple[int, ...]
    loss_mask: tuple[bool, ...]

    @property
    def kind(self):
        return KIND[self.codes[0]] if self.codes else 'unsupported'


def _codes(line):
    try:
        codes = labels(line)
    except ValueError:
        return ()
    # Policy reconstructs integer clicks before checking the forced line verbatim.
    if len(codes) == 3 and line != f'click {codes[1]},{codes[2]}':
        return ()
    return codes


@dataclass(frozen=True)
class Episode:
    path: Path
    observations: tuple[Step, ...]
    targets: tuple[Target, ...]

    @cached_property
    def eligible(self):
        return bool(self.targets) and len(self.observations) == len(self.targets) and all(t.codes for t in self.targets)

    def samples(self):
        require(self.eligible, 'unsupported action: reject the entire episode')
        return zip(self.observations, self.targets, strict=True)

    def _check_policy(self, policy):
        require(policy.route in ('R1', 'R2') and policy.cache is None and policy.forced is None
                and policy.collect is None, 'need a fresh action policy per recording and replay mode')

    def teacher_forced(self, policy: Policy):
        """Return only pre-label features and targets, never the forced lines as predictions."""
        self._check_policy(policy)
        pairs = self.samples()
        slots = [[] for _ in SIZES]
        policy.collect = slots
        try:
            for step, target in pairs:
                policy.forced = target.line
                policy.decide(step)
        finally:
            policy.forced = policy.collect = None
        for i, slot in enumerate(slots):
            expected = [t.codes[i] for t in self.targets if t.loss_mask[i]]
            require([label for _, label in slot] == expected, 'head supervision does not match mask')
        return slots

    def predict(self, policy: Policy):
        """Open loop: generated history, recorded observations and results, no label feedback."""
        self._check_policy(policy)
        require(self.eligible, 'unsupported action: reject the entire episode')
        return [policy.decide(step) for step in self.observations]


def episodes(root: Path, split: str, boundary):
    require(split in ('train', 'dev'), 'expected train or dev')
    for path in recordings(root, split, CONFIG.step_seconds, boundary):
        observations, lines = zip(*read_steps(path), strict=True)
        codes = tuple(map(_codes, lines))
        # A missing commit would corrupt every later prefix. Mask even earlier steps in this episode.
        eligible = all(codes)
        targets = tuple(Target(line, values, tuple(eligible and i < len(values) for i in range(len(SIZES))))
                        for line, values in zip(lines, codes, strict=True))
        yield Episode(path, observations, targets)
