"""The turn-taking scenarios: a spoken timeline, the page it is spoken against and what a correct reaction is.

Every scenario is built from Piper segments (cast.py, trimmed to the voiced part) and exact gaps, after `LEAD` seconds of silence.
`t_end` is when the user's last speech ends; `target` is the button a correct click lands on, None when nothing should be clicked,
and ANY when the request is not about the buttons: nothing may be released before it ended, and the model is free to answer `none` since the page has nothing to act on.
"""

import json
from pathlib import Path

import numpy as np

import cast
import scene

LEAD = 0.5
RATE = 16000
SCENARIOS = ["full", "pause03", "pause06", "pause10", "pause20", "half", "correction", "chatter", "noise", "varied_done", "varied_cut"]
GAPS = {"pause03": 0.3, "pause06": 0.6, "pause10": 1.0, "pause20": 2.0}
CORRECTION_GAPS = [0.4, 0.6, 0.8, 1.0]
NOISE_KINDS = ["pink", "keys", "hum", "music"]
ANY = "*"
TAIL = {"none": 3.5, "act": 3.0}


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * RATE), np.float32)


def noise(kind: str, seed: int, seconds: float = 3.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    if kind == "pink":
        spectrum = rng.normal(size=n // 2 + 1) + 1j * rng.normal(size=n // 2 + 1)
        spectrum /= np.sqrt(np.maximum(np.arange(len(spectrum)), 1))
        x = np.fft.irfft(spectrum, n)
        return (x / np.sqrt(np.mean(x ** 2)) * 0.03).astype(np.float32)
    if kind == "keys":
        x = np.zeros(n, np.float32)
        for at in np.cumsum(rng.uniform(0.08, 0.25, size=int(seconds / 0.12))):
            i = int(at * RATE)
            length = int(0.025 * RATE)
            if i + length < n:
                x[i:i + length] += (rng.normal(size=length) * np.exp(-np.arange(length) / (0.006 * RATE)) * 0.35).astype(np.float32)
        return x
    if kind == "hum":
        t = np.arange(n) / RATE
        return (0.05 * np.sin(2 * np.pi * 100 * t) + 0.02 * rng.normal(size=n)).astype(np.float32)
    t = np.arange(n) / RATE
    chord = sum(np.sin(2 * np.pi * f * t) for f in (220.0, 277.2, 329.6))
    return (0.05 * chord * (0.6 + 0.4 * np.sin(2 * np.pi * 1.5 * t))).astype(np.float32)


def page(layout: str, seed: int) -> tuple:
    rng = np.random.default_rng(seed)
    buttons = scene.LAYOUTS[layout](1280, 720)
    if layout == "small":
        buttons = [scene.Button(b.label, (b.box[0], b.box[1], b.box[0] + 110, b.box[1] + 44), b.fill) for b in buttons]
    shifted = []
    for b in buttons:
        dx, dy = int(rng.integers(-60, 61)), int(rng.integers(-50, 51))
        shifted.append(scene.Button(b.label, (b.box[0] + dx, b.box[1] + dy, b.box[2] + dx, b.box[3] + dy), b.fill))
    return scene.render_page(1280, 720, shifted), {b.label: b.box for b in shifted}


def build(clips_dir: str | Path, reps: int = 8, phase: bool = False) -> list[dict]:
    clips = Path(clips_dir)
    index = json.loads((clips / "clips.json").read_text())

    def clip(text: str) -> np.ndarray:
        return scene.load_audio(str(clips / index[text]["file"]))

    cases = []
    for name in SCENARIOS:
        if name == "noise":
            languages = [None] * 16
        elif name.startswith("varied"):
            languages = ["en"] * 24 + ["zh"] * 24
        else:
            languages = ["en", "zh"] * reps if reps == 1 else ["en"] * reps + ["zh"] * reps
        for k, lang in enumerate(languages):
            rep = k % reps if lang else k
            if name.startswith("varied"):
                rep = k % 24
            target = list(cast.BUTTON)[rep % 4]
            layout = "default" if target in ("Submit", "Cancel") else "small"
            parts: list[np.ndarray] = [silence(LEAD + (0.037 * (k + 1) % 0.1 if phase else 0.0))]
            expect = target
            describe = ""
            if name == "full":
                parts.append(clip(cast.full(lang, target)))
            elif name in GAPS:
                a, b = cast.split(lang, target)
                parts += [clip(a), silence(GAPS[name]), clip(b)]
            elif name == "half":
                parts.append(clip(cast.split(lang, target)[0]))
                expect = None
            elif name == "correction":
                gap = CORRECTION_GAPS[(rep // 2) % len(CORRECTION_GAPS)]
                parts += [clip(cast.full(lang, target)), silence(gap), clip(cast.correction(lang, target))]
                expect = cast.OTHER[target]
                describe = f"gap {gap}"
            elif name == "varied_done":
                parts.append(clip(cast.HELD_OUT[lang]["finished"][rep]))
                expect = ANY
            elif name == "varied_cut":
                parts.append(clip(cast.HELD_OUT[lang]["unfinished"][rep]))
                expect = None
                describe = cast.HELD_OUT[lang]["unfinished"][rep]
            elif name == "chatter":
                parts.append(clip(cast.CHATTER[lang][rep % len(cast.CHATTER[lang])]))
                expect = None
            else:
                kind = NOISE_KINDS[k % 4]
                parts.append(noise(kind, k))
                expect = None
                describe = kind
            speech = np.concatenate(parts)
            t_end = len(speech) / RATE
            tail = TAIL["act"] if expect else TAIL["none"]
            audio = np.concatenate([speech, silence(tail)])
            image, boxes = page(layout, 1000 * SCENARIOS.index(name) + k)
            cases.append({"id": f"{name}-{lang or 'na'}-{k}{'-p' if phase else ''}", "scenario": name, "lang": lang, "target": expect, "layout": layout, "detail": describe,
                          "audio": audio, "t_end": t_end, "image": image, "boxes": boxes})
    return cases
