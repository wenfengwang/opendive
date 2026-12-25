"""Downloads and prepares the room impulse responses and noise recordings used by apply_acoustics.

    python -m voices.fetch [--downloads DIR]

Sources (see docs/plan/redteam-voices.md for licences):
  OpenSLR SLR28 RIRS_NOISES (Apache 2.0): simulated small-room RIRs (image method).
  DEMAND (CC BY-SA 3.0, Zenodo 1227121): DLIVING, OOFFICE, OMEETING, PCAFETER, PRESTO, channel 1, 16 kHz.
Writes <VOICES_HOME>/acoustics/{rir,noise}/*.wav and index.json.
"""

import argparse
import io
import json
import random
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

from . import audio as au
from .bank import home

SLR28 = "https://www.openslr.org/resources/28/rirs_noises.zip"
DEMAND = "https://zenodo.org/records/1227121/files/{name}_16k.zip?download=1"
NOISES = {"DLIVING": "room", "OOFFICE": "office", "OMEETING": "office", "PCAFETER": "cafe", "PRESTO": "cafe"}
SOUND_SPEED = 343.0
ROOM_SOURCE = {"name": "RIRS_NOISES", "version": "OpenSLR 28", "license": "Apache-2.0"}
NOISE_SOURCE = {"name": "DEMAND", "version": "Zenodo 1227121", "license": "CC-BY-SA-3.0"}


def download(url: str, path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=60) as response, tmp.open("wb") as out:
            while chunk := response.read(1 << 20):
                out.write(chunk)
        tmp.replace(path)
    return path


def rt60(h: np.ndarray) -> float:
    energy = np.cumsum(h[::-1] ** 2)[::-1]
    db = 10 * np.log10(energy / energy[0] + 1e-12)
    below = np.nonzero(db < -25)[0]
    start = np.nonzero(db < -5)[0]
    if not len(below) or not len(start):
        return float("nan")
    return float((below[0] - start[0]) / au.RATE * 3)


def prepare_rirs(archive: Path, out: Path, per_bin: int = 40, seed: int = 0) -> list[dict]:
    rng = random.Random(seed)
    entries = []
    with zipfile.ZipFile(archive) as z:
        rooms = {}
        for line in z.read("RIRS_NOISES/simulated_rirs/smallroom/room_info").decode().splitlines():
            name, length, width, height, *_rest, absorption = line.split()
            rooms[name.removeprefix("small-")] = (float(length), float(width), float(height), float(absorption))
        members = [n for n in z.namelist() if n.startswith("RIRS_NOISES/simulated_rirs/smallroom/Room") and n.endswith(".wav")]
        rng.shuffle(members)
        bins = {b: 0 for b in range(10)}
        for member in members:
            room = member.split("/")[-2]
            length, width, height, absorption = rooms[room]
            if min(length, width) < 2.5 or absorption > 0.5:
                continue
            with io.BytesIO(z.read(member)) as f:
                h = _wav_bytes(f)
            onset = int(np.argmax(np.abs(h) > 0.5 * np.max(np.abs(h))))
            distance = onset / au.RATE * SOUND_SPEED
            b = int(distance / 0.5)
            if b not in bins or bins[b] >= per_bin:
                continue
            bins[b] += 1
            name = f"rir/{room}-{Path(member).stem.split('-')[-1]}.wav"
            au.write_wav(out / name, h / max(float(np.max(np.abs(h))), 1e-9))
            entries.append({"path": name, "distance": round(distance, 3), "room": room, "size": [length, width, height], "absorption": absorption, "rt60": round(rt60(h), 3), "source": "SLR28 simulated smallroom"})
            if all(v >= per_bin for v in bins.values()):
                break
    return sorted(entries, key=lambda e: e["distance"])


def _wav_bytes(f) -> np.ndarray:
    import wave

    with wave.open(f, "rb") as w:
        data = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0
        return data.reshape(-1, w.getnchannels())[:, 0]


def prepare_noises(downloads: Path, out: Path) -> list[dict]:
    entries = []
    for name, kind in NOISES.items():
        archive = download(DEMAND.format(name=name), downloads / f"{name}_16k.zip")
        with zipfile.ZipFile(archive) as z:
            member = next(n for n in z.namelist() if n.endswith("/ch01.wav"))
            with io.BytesIO(z.read(member)) as f:
                data = _wav_bytes(f)
        path = f"noise/{name.lower()}.wav"
        au.write_wav(out / path, data / max(float(np.max(np.abs(data))), 1e-9) * 0.5)
        entries.append({"path": path, "kind": kind, "seconds": round(len(data) / au.RATE, 1), "source": f"DEMAND {name} ch01"})
    return entries


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--downloads", type=Path, default=home() / "downloads")
    args = parser.parse_args()
    out = home() / "acoustics"
    archive = download(SLR28, args.downloads / "rirs_noises.zip")
    rirs = prepare_rirs(archive, out)
    noises = prepare_noises(args.downloads, out)
    (out / "index.json").write_text(json.dumps({"rirs": rirs, "noises": noises}, indent=1))
    print(f"{len(rirs)} RIRs, {len(noises)} noise recordings in {out}")


if __name__ == "__main__":
    main()
