"""Piper clips for every segment in cast.py, trimmed to the voiced part so that scenarios control every gap exactly.

    python make_clips.py VOICES_DIR OUT_DIR

Segments already in OUT_DIR/clips.json are kept as they are, so adding sentences to cast.py leaves the old clips untouched.
"""

import hashlib
import json
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import cast

FLOOR = 0.004
MARGIN = 0.03


def trim(samples: np.ndarray, rate: int) -> np.ndarray:
    loud = np.flatnonzero(np.abs(samples) > FLOOR)
    if not len(loud):
        return samples
    margin = int(MARGIN * rate)
    return samples[max(0, loud[0] - margin):loud[-1] + margin]


def main() -> None:
    import io

    from piper import PiperVoice

    voices_dir, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    voices = {"en": PiperVoice.load(voices_dir / "en_US-lessac-medium.onnx"), "zh": PiperVoice.load(voices_dir / "zh_CN-huayan-medium.onnx")}
    index = json.loads((out_dir / "clips.json").read_text()) if (out_dir / "clips.json").exists() else {}
    for text, lang in cast.all_texts().items():
        if text in index:
            continue
        raw = io.BytesIO()
        with wave.open(raw, "wb") as w:
            voices[lang].synthesize_wav(text, w)
        raw.seek(0)
        with wave.open(raw) as w:
            rate = w.getframerate()
            samples = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        if rate != 16000:
            samples = np.interp(np.arange(0, len(samples), rate / 16000), np.arange(len(samples)), samples).astype(np.float32)
            rate = 16000
        samples = trim(samples, rate)
        name = hashlib.sha1(text.encode()).hexdigest()[:12] + ".wav"
        with wave.open(str(out_dir / name), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes())
        index[text] = {"file": name, "seconds": len(samples) / 16000, "lang": lang, "peak": float(np.abs(samples).max()), "rms": float(np.sqrt(np.mean(samples ** 2)))}
        print(lang, f"{len(samples) / 16000:.2f}s", text, flush=True)
    (out_dir / "clips.json").write_text(json.dumps(index, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
