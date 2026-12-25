"""Start and end of every word in a clip whose words are known.

Qwen3-ForcedAligner places words on an 80 ms grid. Each clip is aligned four times, shifted by a quarter of the grid
each time, and the times are averaged. Where the aligner leaves a gap between two words, their edges are then moved to
where the sound stops and starts.
"""

import logging

import numpy as np

from . import audio as au

LANGUAGES = {"en": "English", "zh": "Chinese"}
SHIFTS = (0.0, 0.02, 0.04, 0.06)
GAP = 0.08
HOP = 0.005
WINDOW = 256
LOW_CUT = 150.0
SOUND, QUIET = -20.0, -35.0

Span = tuple[float, float]


class WordAligner:
    def __init__(self, model: str, batch: int = 64):
        self.name, self.batch = model, batch
        self._model = None

    def __call__(self, clips: list[np.ndarray], words: list[list[str]], langs: list[str]) -> list[list[Span] | None]:
        """Spans in seconds for each clip's words, or None where the aligner did not return one span per word."""
        rounds = [self._round(clips, words, langs, shift) for shift in SHIFTS]
        out = []
        for i, clip in enumerate(clips):
            found = [r[i] for r in rounds]
            if any(len(f) != len(words[i]) for f in found):
                out.append(None)
            else:
                out.append(settle(clip, [tuple(s) for s in np.mean(found, axis=0).tolist()]))
        return out

    def _round(self, clips, words, langs, shift: float) -> list[list[Span]]:
        if self._model is None:
            import torch
            from qwen_asr import Qwen3ForcedAligner

            logging.getLogger("qwen_asr").setLevel(logging.WARNING)
            self._model = Qwen3ForcedAligner.from_pretrained(self.name, device_map="cuda:0", dtype=torch.bfloat16)
        lead = np.zeros(round(shift * au.RATE), np.float32)
        out = []
        for k in range(0, len(clips), self.batch):
            part = slice(k, k + self.batch)
            found = self._model.align(
                audio=[(np.concatenate([lead, c]), au.RATE) for c in clips[part]], text=[" ".join(w) for w in words[part]], language=[LANGUAGES[lang] for lang in langs[part]],
            )
            out += [[(w.start_time - shift, w.end_time - shift) for w in clip] for clip in found]
        return out


def loudness(audio: np.ndarray) -> np.ndarray:
    """Level every HOP seconds without hum below LOW_CUT, in dB relative to the loud parts of the clip."""
    hop = round(HOP * au.RATE)
    padded = np.pad(np.asarray(audio, np.float32), WINDOW // 2)
    frames = np.lib.stride_tricks.sliding_window_view(padded, WINDOW)[::hop] * np.hanning(WINDOW)
    power = np.abs(np.fft.rfft(frames)) ** 2
    level = 10 * np.log10(power[:, np.fft.rfftfreq(WINDOW, 1 / au.RATE) >= LOW_CUT].sum(axis=1) + 1e-9)
    return level - np.percentile(level, 90)


def settle(audio: np.ndarray, spans: list[Span]) -> list[Span]:
    """Moves word edges next to a gap to where the sound stops and starts, and closes gaps that are full of sound."""
    level = loudness(audio)
    last = len(level) - 1
    edges = [[min(max(0, round(t / HOP)), last) for t in span] for span in spans]
    for i in range(len(edges) + 1):
        before, after = edges[i - 1] if i else None, edges[i] if i < len(edges) else None
        lo, hi = before[1] if before else 0, after[0] if after else last
        if before and after:
            if hi - lo < round(GAP / HOP):
                continue
            if level[lo : hi + 1].min() > SOUND:
                before[1] = after[0] = (lo + hi) // 2
                continue
        if before:
            before[1] = _stop(level, sum(before) // 2, lo, hi)
        if after:
            after[0] = last - _stop(level[::-1], last - sum(after) // 2, last - hi, last - (before[1] if before else 0))
    return [(round(a * HOP, 3), round(b * HOP, 3)) for a, b in edges]


def _stop(level: np.ndarray, middle: int, at: int, limit: int) -> int:
    if level[at] > SOUND:
        while at < limit and level[at] > SOUND:
            at += 1
    else:
        while at > middle and level[at - 1] < QUIET:
            at -= 1
    return at
