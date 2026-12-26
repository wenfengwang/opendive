"""People nearby who speak Mandarin. In the recordings that noise.tsv lists, they only speak English.

nearby.jsonl has their four conversations. Claude wrote them, so they are for tests only. The voices belong to nobody real (voices/design.py).
"""

import json
import random
from collections.abc import Iterator, Mapping, Sequence
from functools import cache
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
from voices.acoustics import SPEECH_DBFS, record, to_level
from voices.audio import RATE, load, write_wav

NEAREST_METRES = (1.5, 3.0)
BETWEEN_TURNS, OVERLAP, LONGEST_BREAK = (0.2, 0.3), 0.3, 1.0
LISTENS_SECONDS = (1.0, 3.0)
BEFORE, AFTER, FADE = 0.05, 0.1, 0.01
PAUSE, SHORTER = 0.2, 0.3


@cache
def talks() -> dict[str, dict[str, Any]]:
    rows = map(json.loads, Path(__file__).with_name("nearby.jsonl").read_text(encoding="utf-8").splitlines())
    return {row["name"]: row for row in rows}


def requests() -> Iterator[dict[str, Any]]:
    """Every sentence for python -m voices.speak. People take turns. Of a phone call, only one side can be heard."""
    for name, talk in talks().items():
        for n, line in enumerate(talk["lines"]):
            yield {"id": f"{name}.{n:02}", "lang": "zh", "split": "test", "voice": talk["people"][n % len(talk["people"])], "text": line}


def cut(sound: np.ndarray, words: Sequence[Mapping[str, Any]]) -> np.ndarray:
    """The sentence without the quiet before and after it, and with shorter pauses. These voices stop at every comma, and people who talk to each other rarely do."""
    edges = [max(0.0, words[0]["t"] - BEFORE)]
    for one, other in pairwise(words):
        pause = other["t"] - one["end"]
        if pause > PAUSE:
            edges += [one["end"] + pause * SHORTER / 2, other["t"] - pause * SHORTER / 2]
    edges.append(words[-1]["end"] + AFTER)
    pieces, n = [sound[round(start * RATE) : round(end * RATE)].copy() for start, end in zip(edges[::2], edges[1::2])], round(FADE * RATE)
    for piece in pieces:
        piece[:n] *= np.linspace(0, 1, n)
        piece[-n:] *= np.linspace(1, 0, n)
    return to_level(np.concatenate(pieces), SPEECH_DBFS)


def join(name: str, clips: Path) -> np.ndarray:
    """The whole conversation as a microphone in the same room picks it up. Whoever is on the phone stops to listen."""
    people, rng = talks()[name]["people"], random.Random(name)
    words = {row["id"]: row["words"] for row in map(json.loads, (clips / "clips.jsonl").read_text(encoding="utf-8").splitlines())}
    turns, end = [], 0.0
    for n in range(len(talks()[name]["lines"])):
        clip = f"{name}.{n:02}"
        said = cut(load(clips / "clips" / f"{clip}.wav"), words[clip])
        rest = rng.uniform(*LISTENS_SECONDS) if len(people) == 1 else min(LONGEST_BREAK, max(-OVERLAP, rng.gauss(*BETWEEN_TURNS)))
        start = max(0.0, end + rest) if turns else 0.0
        turns.append((round(start * RATE), n % len(people), said))
        end = start + len(said) / RATE
    tracks = np.zeros((2, max(start + len(said) for start, _, said in turns)), np.float32)
    for start, who, said in turns:
        tracks[who, start : start + len(said)] += said
    return record(tracks[0], tracks[1] if len(people) > 1 else None, rng.uniform(*NEAREST_METRES), None, "test", rng, rng)


def save(clips: Path, folder: Path) -> None:
    for name in talks():
        write_wav(folder / f"{name}.wav", join(name, clips))
