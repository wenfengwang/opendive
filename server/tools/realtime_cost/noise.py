"""Background noise for live runs: a café, somebody typing next to an air conditioner, or somebody nearby who talks to somebody else.

noise.tsv lists the recordings. They come from the test half of MS-SNSD, which took them from Freesound, where they are in the public domain (CC0).
They are for tests only. None of them is in the training half as well, so models may learn from that half.
"""

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from functools import cache
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np
from voices.acoustics import SPEECH_DBFS, to_level
from voices.audio import RATE, read_wav
from voices.fetch import download

from .nearby import talks

SOURCE = "https://raw.githubusercontent.com/microsoft/MS-SNSD/fe61c4ba0d9ac8dd7e23d719cc79f8947e1dc742/noise_test"
FADE_SECONDS = 0.5


def listed() -> list[list[str]]:
    """The scene, the name and the checksum of every recording."""
    return [line.split("\t") for line in Path(__file__).with_name("noise.tsv").read_text(encoding="utf-8").splitlines()]


def fetch(folder: Path) -> None:
    for _, name, checksum in listed():
        if sha256(download(f"{SOURCE}/{name}.wav", folder / f"{name}.wav").read_bytes()).hexdigest() != checksum:
            raise ValueError(f"{name}.wav is not the recording that noise.tsv means")


def number(*what: str) -> int:
    return int(sha256(" ".join(what).encode()).hexdigest(), 16)


def kind(task: str) -> str:
    """The name of a task without its language."""
    return task[:-3]


def scenes(lengths: Mapping[str, int]) -> dict[str, str]:
    """The scene for every kind of task. Every scene gets as many short and as many long ones as the others."""
    names = [*dict.fromkeys(scene for scene, _, _ in listed())]
    kinds = {kind(task): length for task, length in lengths.items()}
    return {one: names[n % len(names)] for n, one in enumerate(sorted(kinds, key=lambda one: (kinds[one], number(one))))}


def alone(where: Mapping[str, str], tasks: Iterable[str], each: int = 4) -> list[str]:
    """Some of these tasks, to show their first screens while nobody speaks: `each` for every scene and language, and no kind twice."""
    found = defaultdict(list)
    for one, task in {kind(task): task for task in sorted(tasks, key=lambda task: number("alone", task))}.items():
        found[where[one], task[-2:]].append(task)
    return [task for group in found.values() for task in group[:each]]


def loop(sound: np.ndarray) -> np.ndarray:
    """The start is faded into the end, so nothing clicks when the sound starts again."""
    n = int(FADE_SECONDS * RATE)
    turn = np.linspace(0, math.pi / 2, n, dtype=np.float32)
    return np.concatenate([sound[n:-n], sound[-n:] * np.cos(turn) + sound[:n] * np.sin(turn)])


@cache
def track(path: Path) -> np.ndarray:
    return to_level(loop(read_wav(path)[0]), SPEECH_DBFS)


def background(folder: Path, task: str, scene: str, below: float, same_language: bool = False) -> tuple[np.ndarray, dict[str, Any]]:
    """What can be heard while this task is done, `below` dB quieter than the user's voice, and what to write down about it.

    One recording of each sort plays, from a moment that differs from task to task. Both languages of a task get the same, so people
    nearby speak English, unless they are to speak the `same_language` as the user.
    """
    language = {"language": task[-2:] if same_language else "en"} if scene == "talk" else {}
    sorts: dict[str, list[str]] = defaultdict(list)
    for name in talks() if language.get("language") == "zh" else [name for where, name, _ in listed() if where == scene]:
        sorts[name.split("_")[0]].append(name)
    chosen = [names[number(kind(task), sort) % len(names)] for sort, names in sorts.items()]
    tracks = [track(folder / f"{name}.wav") for name in chosen]
    length = max(map(len, tracks))
    sound = to_level(np.sum([np.resize(one, length) for one in tracks], axis=0), SPEECH_DBFS - below)
    start = number(kind(task), "start") % length
    return np.roll(sound, -start), {"scene": scene, "recordings": chosen, "start": round(start / RATE, 1), "below": below} | language
