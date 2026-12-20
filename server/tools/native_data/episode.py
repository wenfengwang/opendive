"""At t1 the model has PCM samples [t0,t1), frames and results received through t1, then emits one line."""

import json
import wave
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterator

from PIL import Image
from sd_server.model.commandlang import CommandParser, FrameRef, POINT, POINT_VERBS

RATE = 16000
WAIT = "<wait>"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def samples(seconds):
    n = round(seconds * RATE)
    require(1600 <= n <= 4000 and n / RATE == seconds, "invalid step_seconds")
    return n


def parse(line, screen):
    if line == WAIT:
        return None
    return parse_ready(line, screen, CommandParser())["command"]


def parse_ready(line, screen, parser):
    require(line and line.splitlines() == [line], "one command per step")
    verb, _, rest = line.partition(" ")
    if verb.lower() in POINT_VERBS:
        match = POINT.fullmatch(rest)
        require(match and all(0 <= float(n) <= 1000 for n in match.groups()), "invalid grid point")
    updates = parser.feed(line + "\n", FrameRef(None, *screen))
    ready = [u for u in updates if u["op"] == "ready"]
    require(not parser.rejected and len(ready) == 1 and not any(u["op"] == "ground" for u in updates), "invalid command")
    return ready[0]


def dump(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n"


def rows(path):
    with path.open() as f:
        for line in f:
            yield json.loads(line)


def timeline(meta, frames, arrivals, targets):
    n = samples(meta["step_seconds"])
    require(frames and frames[0]["t"] == 0, "missing initial frame")
    last = -1
    for event in frames:
        t = event["t"]
        ms = round(t * 1000)
        require(last < t == ms / 1000 and event["path"] == f"frames/{ms}.png", "invalid frame")
        last = t
    last = 0
    for event in arrivals:
        require(last <= event["t"] and isinstance(event["text"], str), "invalid result")
        last = event["t"]
    f = r = count = 0
    for i, target in enumerate(targets):
        t0, t1 = i * n / RATE, (i + 1) * n / RATE
        while f + 1 < len(frames) and frames[f + 1]["t"] <= t1:
            f += 1
        results = []
        while r < len(arrivals) and arrivals[r]["t"] <= t1:
            results.append(arrivals[r]["text"])
            r += 1
        parse(target, meta["screen"])
        yield dict(i=i, t0=t0, t1=t1, frame=frames[f]["path"], results=results, target=target)
        count += 1
    require(count and f + 1 == len(frames) and r == len(arrivals), "events outside episode")


@dataclass(frozen=True)
class Observation:
    pcm16: bytes
    frame: Path
    results: tuple[str, ...]


def replay(root: Path) -> Iterator[tuple[Observation, str]]:
    meta = json.loads((root / "meta.json").read_text())
    episode = json.loads((root / "episode.json").read_text())
    require(episode["success"] is True and episode["label_source"] == "script+rules", "not a scripted success")
    frames = list(rows(root / "frames.jsonl"))
    steps = list(rows(root / "steps.jsonl"))
    n = samples(meta["step_seconds"])
    expected = timeline(meta, frames, episode["arrivals"], (s["target"] for s in steps))
    require(list(expected) == steps, "step alignment mismatch")
    for event in frames:
        path = root / event["path"]
        require(path.resolve().parent == root.resolve() / "frames", "unsafe path")
        with Image.open(path) as img:
            require(img.format == "PNG" and list(img.size) == meta["screen"], "invalid screen")
            img.verify()
    with wave.open(str(root / "audio.wav")) as audio:
        require(audio.getparams()[:4] == (1, 2, RATE, n * len(steps)), "invalid audio")
        for step in steps:
            pcm = audio.readframes(n)
            require(len(pcm) == 2 * n, "truncated audio")
            yield Observation(pcm, root / step["frame"], tuple(step["results"])), step["target"]


def write(root: Path, meta: dict, episode: dict, pcm16: bytes, images: list[tuple[int, bytes]], targets: list[str]):
    root.parent.mkdir(parents=True, exist_ok=True)
    frames = [dict(t=ms / 1000, path=f"frames/{ms}.png") for ms, _ in images]
    steps = list(timeline(meta, frames, episode["arrivals"], targets))
    with TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp) / "recording"
        (stage / "frames").mkdir(parents=True)
        for frame, (_, data) in zip(frames, images, strict=True):
            (stage / frame["path"]).write_bytes(data)
        with wave.open(str(stage / "audio.wav"), "wb") as audio:
            audio.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            audio.writeframes(pcm16)
        for name, records in (("steps", steps), ("frames", frames)):
            (stage / f"{name}.jsonl").write_text("".join(map(dump, records)))
        for name, data in (("episode", episode), ("meta", meta)):
            (stage / f"{name}.json").write_text(dump(data))
        for _ in replay(stage):
            pass
        stage.rename(root)
    return root
