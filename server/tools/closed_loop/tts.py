"""Speech for every task sentence with Piper voices (en_US-lessac-medium, zh_CN-huayan-medium).

    python -m closed_loop.tts VOICES_DIR OUT_DIR

Writes OUT_DIR/index.json mapping each sentence (requests and follow-ups) to a wav file; sentences already in an existing index are kept.
Run it in an environment that has `piper-tts`.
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
    index = json.loads((out / "index.json").read_text()) if (out / "index.json").exists() else {}
    for task in TASKS.values():
        for text in (task.utterance, *(text for text, _ in task.cues())):
            if text in index:
                continue
            name = hashlib.sha1(text.encode()).hexdigest()[:12] + ".wav"
            with wave.open(str(out / name), "wb") as w:
                voices[task.lang].synthesize_wav(text, w)
            index[text] = name
            print(task.lang, text, name, flush=True)
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1))


def load(directory: Path) -> dict:
    sys.path.insert(0, str(Path(__file__).parents[1]))
    import scene

    index = json.loads((directory / "index.json").read_text())
    return {text: scene.load_audio(str(directory / name), 16_000) for text, name in index.items()}


if __name__ == "__main__":
    main()
