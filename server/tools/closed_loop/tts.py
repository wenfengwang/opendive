"""Speech for every task sentence with Piper voices (en_US-lessac-medium, zh_CN-huayan-medium).

    python -m closed_loop.tts VOICES_DIR OUT_DIR

Writes OUT_DIR/index.json mapping each sentence to a wav file. Run it in an environment that has `piper-tts`.
"""

import hashlib
import json
import sys
import wave
from pathlib import Path

from .tasks import TASKS


def main() -> None:
    from piper import PiperVoice

    voices_dir, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    voices = {"en": PiperVoice.load(voices_dir / "en_US-lessac-medium.onnx"), "zh": PiperVoice.load(voices_dir / "zh_CN-huayan-medium.onnx")}
    index = {}
    for task in TASKS.values():
        if task.utterance in index:
            continue
        name = hashlib.sha1(task.utterance.encode()).hexdigest()[:12] + ".wav"
        with wave.open(str(out / name), "wb") as w:
            voices[task.lang].synthesize_wav(task.utterance, w)
        index[task.utterance] = name
        print(task.lang, task.utterance, name, flush=True)
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1))


def load(directory: Path) -> dict:
    sys.path.insert(0, str(Path(__file__).parents[1]))
    import scene

    index = json.loads((directory / "index.json").read_text())
    return {text: scene.load_audio(str(directory / name), 16_000) for text, name in index.items()}


if __name__ == "__main__":
    main()
