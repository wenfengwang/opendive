"""Turns written requests into speech and says when every word is spoken.

    python -m voices.speak requests.jsonl OUT

requests.jsonl has one request per line:

    {"id": "en-01", "lang": "en", "split": "train", "text": "Open the, uh, [pause 0.7] display settings."}

  text    written with the marks explained in request.py
  split   train or test. The two share no person, no room and no part of a noise recording. For dev sessions, use train
  voice   optional: the id of one person of that split (people.py)
  seed    optional number: requests with the same seed, language and split get the same people, and the same room if their
          distance is the same. Use it for all lines of one session

OUT/clips/<id>.wav has 16,000 samples a second, one channel and 16 bits. OUT/clips.jsonl describes each clip:

    {"id": "en-01", ..., "voice": "libritts-103", "other": null, "seconds": 2.9, "intended": "Open the, uh, display settings.",
     "words": [{"t": 0.2, "end": 0.44, "text": "Open", "role": "request"}, ...],
     "sources": [{"name": "LibriTTS-R", "version": "OpenSLR 141", "license": "CC-BY-4.0", "item": "libritts-103"}, ...]}

  words      every word that is said. t and end are seconds from the start of the clip, for the voice itself: in a room its
             sound lasts a little longer. role is request, repeat, retracted, edit ("no wait"), aside or other
  intended   the request that is left without repeats, corrections and talk to other people
  heard      what the recognizer wrote down for each turn
  other      who says the words with the role other
  sources    what the sound was made from, as a session file lists it: the speech model, the people, and the rooms and
             noise if there are any. Add where the text comes from

The times differ from the edges a model (Claude) marked in the sound by 10 ms in English and 18 ms in Mandarin (median).
98.6% and 95.2% of them are within 100 ms, none is off by more than 0.22 s (issue #57).

To put a clip into a session file or an event log (docs/design/event-log.md), leave out the words with the role other and add
the moment at which the clip starts to t and end. In steps of one second, a word is finished in step int(that moment + end).
A clip has a quiet background that stops with it. If digital silence follows in the same recording, it gives away that the
user has finished. End the text with [pause S] to keep the background for S more seconds.

Every turn is transcribed and compared with its text. If it has at least 1.5 seconds of speech, its voice is also compared
with the recording it was cloned from. A turn is said again if its words or its voice do not match, if there is no stop at a
marked pause or if its words cannot be timed. After three attempts the request goes to OUT/dropped.jsonl. Both files list what
went wrong under "faults". Running the command again goes on where it stopped.

examples.jsonl has requests that use every mark. Claude wrote them, so they must not be used for training.

Setup, in server/tools on a machine with a CUDA GPU of which 18 GB are free:

    pip install torch==2.8.0 torchaudio==2.8.0 qwen-asr==0.0.6 faster-whisper==1.2.1 onnxruntime einops pypinyin
    pip install --no-deps qwen-tts==0.1.1
    python -m voices.fetch      rooms and noise
    python -m voices.people     the voices

The four models are downloaded on first use.
"""

import argparse
import json
import logging
import os
import random
import re
import sys
import time
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import audio as au
from . import people
from .acoustics import SPEECH_DBFS, record, to_level
from .align import GAP, Span, WordAligner
from .bank import VoiceSpec
from .check import Checker, WhisperChecker, verify
from .fetch import NOISE_SOURCE, ROOM_SOURCE
from .likeness import Likeness, ReferenceLikeness
from .request import LANGS, Request, RequestError, Turn, Word, join, parse

VOICE_MODEL = {"name": "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "version": "fd4b254389122332181a7c3db7f27e918eec64e3", "license": "Apache-2.0"}
WORD_MODEL = {"name": "Qwen/Qwen3-ForcedAligner-0.6B", "version": "c7cbfc2048c462b0d63a45797104fc9db3ad62b7", "license": "Apache-2.0"}
TEXT_MODEL = {"name": "deepdml/faster-whisper-large-v3-turbo-ct2", "version": "4df90f75321148c3a29a9e2351b7ddf8f5b115a8", "license": "MIT"}
ATTEMPTS = 3
CHUNK = 256
SAME_VOICE, SAME_VOICE_SECONDS = 0.5, 1.5
START, END = 0.2, 0.25
BETWEEN_TURNS = (0.2, 0.6)
ASIDE_QUIETER_DB = (4.0, 8.0)
LONG = 0.3
FADE = 0.1
FIELDS = {"id", "lang", "split", "text"}


@dataclass(frozen=True)
class Job:
    id: str
    split: str
    seed: int
    request: Request
    voice: VoiceSpec
    other: VoiceSpec | None

    def says(self, turn: Turn) -> VoiceSpec:
        return self.other if turn.who == "other" else self.voice

    @property
    def sources(self) -> list[dict]:
        sources = [VOICE_MODEL, *(people.source(v.id) for v in (self.voice, self.other) if v)]
        if self.other or self.request.distance:
            sources.append(ROOM_SOURCE)
        if self.request.noise:
            sources.append(NOISE_SOURCE)
        return sources


@dataclass(frozen=True)
class Take:
    audio: np.ndarray
    spans: list[Span]
    heard: str = ""


@dataclass(frozen=True)
class Clip:
    audio: np.ndarray
    words: list[dict]
    heard: list[str]


def cast(row: dict, pools: dict[tuple[str, str], list[VoiceSpec]]) -> Job:
    if not FIELDS <= row.keys() <= FIELDS | {"voice", "seed"}:
        raise RequestError(f"a request has {sorted(FIELDS)} and optionally voice and seed, not {sorted(row)}")
    if not re.fullmatch(r"[\w.-]+", row["id"]):
        raise RequestError(f"id {row['id']!r} is used as a file name: letters, digits, _, . and - only")
    if row["split"] not in people.SPLITS:
        raise RequestError(f"unknown split {row['split']!r}; one of {people.SPLITS}")
    request = parse(row["text"], row["lang"])
    pool = pools[row["lang"], row["split"]]
    seed = row.get("seed", zlib.crc32(row["id"].encode()))
    if "voice" in row:
        voice = next((v for v in pool if v.id == row["voice"]), None)
        if voice is None:
            raise RequestError(f"{row['voice']} is not one of the {row['split']} voices for {row['lang']}")
    else:
        voice = _anyone(pool, random.Random(f"{seed} voice"))
    other = None
    if any(t.who == "other" for t in request.turns):
        other = _anyone([v for v in pool if v.id != voice.id], random.Random(f"{seed} other"))
    return Job(row["id"], row["split"], seed, request, voice, other)


def _anyone(pool: list[VoiceSpec], rng: random.Random) -> VoiceSpec:
    gender = rng.choice(sorted({v.gender for v in pool}))
    return rng.choice([v for v in pool if v.gender == gender])


def read(path: Path) -> list[Job]:
    pools = {(lang, split): people.voices(lang, split) for lang in LANGS for split in people.SPLITS}
    jobs: dict[str, Job] = {}
    wrong = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            job = cast(json.loads(line), pools)
            if job.id in jobs:
                raise RequestError(f"id {job.id!r} is used twice")
            jobs[job.id] = job
        except ValueError as error:
            wrong.append(f"{path.name}, line {number}: {error}")
    if wrong:
        raise RequestError("\n".join(wrong))
    return list(jobs.values())


class Speaker:
    def __init__(self, engine, aligner, checker: Checker, likeness: Callable[[VoiceSpec, np.ndarray], float], batch: int = 24, assets: Path | None = None):
        self.engine, self.aligner, self.checker, self.likeness, self.batch, self.assets = engine, aligner, checker, likeness, batch, assets

    def __call__(self, jobs: list[Job]) -> list[tuple[Clip | None, list[str]]]:
        """A clip for each job, or None if one of its turns failed every attempt, and what went wrong on the way."""
        turns = [(j, t) for j, job in enumerate(jobs) for t in range(len(job.request.turns))]
        takes: dict[tuple[int, int], Take] = {}
        faults: list[list[str]] = [[] for _ in jobs]
        for attempt in range(ATTEMPTS):
            left = [key for key in turns if key not in takes]
            for key, take in zip(left, self._takes([(jobs[j], jobs[j].request.turns[t]) for j, t in left], attempt)):
                if isinstance(take, Take):
                    takes[key] = take
                else:
                    faults[key[0]].append(take)
        return [(self._clip(job, [takes.get((j, t)) for t in range(len(job.request.turns))]), faults[j]) for j, job in enumerate(jobs)]

    def _clip(self, job: Job, takes: list[Take | None]) -> Clip | None:
        if None in takes:
            return None
        rng = random.Random(f"{job.seed} {job.id}")
        user, other, words = arrange(job.request, takes, rng)
        place = random.Random(f"{job.seed} place")
        sound = record(user, other, job.request.distance, job.request.noise, job.split, place, rng, self.assets)
        return Clip(sound, words, [take.heard for take in takes])

    def _takes(self, turns: list[tuple[Job, Turn]], attempt: int) -> Iterator[Take | str]:
        texts = [job.request.spoken(turn) for job, turn in turns]
        langs = [job.request.lang for job, _ in turns]
        limits = [self.engine.time_limit(text, lang) for text, lang in zip(texts, langs)]
        order = sorted(range(len(turns)), key=limits.__getitem__)
        audio: dict[int, np.ndarray] = {}
        for k in range(0, len(order), self.batch):
            part = order[k : k + self.batch]
            said = [texts[i] for i in part]
            audio |= zip(part, self.engine.render_voices([job.says(turn) for job, turn in (turns[i] for i in part)], said, zlib.crc32(repr((attempt, said)).encode())))
        sounds = [audio[i] for i in range(len(turns))]
        spans = self.aligner(sounds, [[unit for w in turn.words for unit in w.units] for _, turn in turns], langs)
        for (job, turn), limit, sound, found in zip(turns, limits, sounds, spans):
            yield self._judged(job, turn, limit, sound, found and _whole_words(turn.words, found))

    def _judged(self, job: Job, turn: Turn, limit: float, sound: np.ndarray, spans: list[Span] | None) -> Take | str:
        text, lang, voice = job.request.spoken(turn), job.request.lang, job.says(turn)
        if len(sound) > limit * au.RATE:
            return f"length: over {limit:.1f} s for {text!r}"
        if spans is None:
            return f"timing: no time for every word of {text!r}"
        for word, before, span in zip(turn.words[1:], spans, spans[1:]):
            if word.pause is not None and span[0] - before[1] < GAP:
                return f"pause: no stop before {word.text!r} in {text!r}"
        heard = self.checker.transcribe(sound, lang)
        if not any(verify(said, heard, lang).passed for said in (text, join(turn.words, lang))):
            return f"text: heard {heard!r} for {text!r}"
        said = sound[round(spans[0][0] * au.RATE) : round(spans[-1][1] * au.RATE)]
        if len(said) >= SAME_VOICE_SECONDS * au.RATE and (alike := self.likeness(voice, said)) < SAME_VOICE:
            return f"voice: only {alike:.2f} like {voice.id} in {text!r}"
        return Take(sound, spans, heard)


def _whole_words(words: tuple[Word, ...], spans: list[Span]) -> list[Span]:
    """One span for each word, from the spans of the units it is read as."""
    parts = iter(spans)
    found = [[next(parts) for _ in word.units] for word in words]
    return [(part[0][0], part[-1][1]) for part in found]


def arrange(request: Request, takes: list[Take], rng: random.Random) -> tuple[np.ndarray, np.ndarray | None, list[dict]]:
    """Puts the turns on one timeline: the user's sound, the other person's sound, and every word with its times."""
    waits = [turn.words[0].pause or rng.uniform(*BETWEEN_TURNS) for turn in request.turns]
    waits[0] = request.turns[0].words[0].pause or START
    waits.append(request.trailing or END)
    pieces, words, now = [], [], 0.0
    for turn, take, first, last in zip(request.turns, takes, waits, waits[1:]):
        sound = to_level(take.audio, SPEECH_DBFS - (rng.uniform(*ASIDE_QUIETER_DB) if turn.who == "aside" else 0.0))
        starts, ends = zip(*take.spans)
        have = [starts[0], *(b - a for a, b in zip(ends, starts[1:])), len(sound) / au.RATE - ends[-1]]
        want = [first, *(h if w.pause is None else w.pause for w, h in zip(turn.words[1:], have[1:])), last]
        cuts = [0, *(i for i in range(1, len(starts)) if turn.words[i].pause is not None or have[i] > LONG), len(starts)]
        for i, j in zip(cuts, cuts[1:]):
            before = min(FADE, have[i] * (0.5 if i else 1.0), want[i] / 2)
            after = min(FADE, have[j] * (0.5 if j < len(starts) else 1.0), want[j] / 2)
            shift = now + want[i] - starts[i]
            cut = sound[round((starts[i] - before) * au.RATE) : round((ends[j - 1] + after) * au.RATE)]
            pieces.append((turn.who, starts[i] - before + shift, _faded(cut, before, after)))
            words += [
                {"t": round(start + shift, 3), "end": round(end + shift, 3), "text": word.text, "role": word.role}
                for start, end, word in zip(starts[i:j], ends[i:j], turn.words[i:j])
            ]
            now = ends[j - 1] + shift
    user, other = np.zeros((2, round((now + waits[-1]) * au.RATE)), np.float32)
    for who, at, cut in pieces:
        track = (other if who == "other" else user)[round(at * au.RATE) :]
        track[: len(cut)] += cut[: len(track)]
    return user, other if other.any() else None, words


def _faded(sound: np.ndarray, before: float, after: float) -> np.ndarray:
    out = sound.copy()
    for edge, seconds in ((out, before), (out[::-1], after)):
        n = round(seconds * au.RATE)
        edge[:n] *= np.sin(np.linspace(0, np.pi / 2, n, endpoint=False)) ** 2
    return out


def speak(jobs: list[Job], out: Path, speaker: Speaker) -> tuple[int, int]:
    """Writes a clip for every job that was not dealt with before. Returns how many clips and dropped requests `out` has."""
    (out / "clips").mkdir(parents=True, exist_ok=True)
    files = (out / "clips.jsonl", out / "dropped.jsonl")
    done = [[json.loads(line)["id"] for line in f.read_text(encoding="utf-8").splitlines()] if f.exists() else [] for f in files]
    for k in range(0, len(jobs), CHUNK):
        chunk = [job for job in jobs[k : k + CHUNK] if job.id not in {*done[0], *done[1]}]
        if not chunk:
            continue
        began, seconds, rows = time.monotonic(), 0.0, ([], [])
        for job, (clip, faults) in zip(chunk, speaker(chunk)):
            r = job.request
            row = {
                "id": job.id, "lang": r.lang, "split": job.split, "seed": job.seed, "voice": job.voice.id, "other": job.other and job.other.id,
                "distance": r.distance, "noise": r.noise, "text": r.text, "faults": faults,
            }
            if clip:
                au.write_wav(out / "clips" / f"{job.id}.wav", clip.audio)
                length = len(clip.audio) / au.RATE
                seconds += length
                row |= {"seconds": round(length, 3), "intended": r.intended, "heard": clip.heard, "words": clip.words, "sources": job.sources}
            rows[clip is None].append(row)
        for path, ids, new in zip(files, done, rows):
            with path.open("a", encoding="utf-8") as f:
                f.write("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in new))
            ids += [row["id"] for row in new]
        print(f"{min(k + CHUNK, len(jobs))}/{len(jobs)}: {seconds:.0f} s of speech in {time.monotonic() - began:.0f} s, {len(done[1])} dropped so far", flush=True)
    return len(done[0]), len(done[1])


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m voices.speak", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("requests", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--batch", type=int, default=24, help="how many turns are synthesized at the same time")
    args = parser.parse_args()
    try:
        jobs = read(args.requests)
    except RequestError as error:
        sys.exit(str(error))
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    from huggingface_hub import snapshot_download

    from .engines.qwen3tts import Engine

    voice, word, text = (snapshot_download(m["name"], revision=m["version"]) for m in (VOICE_MODEL, WORD_MODEL, TEXT_MODEL))
    os.environ["QWEN3TTS_CLONE"] = voice
    clips, dropped = speak(jobs, args.out, Speaker(Engine(), WordAligner(word), WhisperChecker(text), ReferenceLikeness(Likeness()), args.batch))
    print(f"{clips} clips and {dropped} dropped requests in {args.out}")


if __name__ == "__main__":
    main()
