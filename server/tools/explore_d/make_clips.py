"""Speech clips with Piper voices for every utterance the hit-rate and behaviour checks speak.

    python make_clips.py VOICES_DIR OUT_DIR [SCREENSPOT_DIR]

Writes OUT_DIR/clips.json mapping each text to a 16 kHz wav file. Run with the Piper environment; the checks load the clips with --clips.
"""

import hashlib
import json
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
import behaviour
import hit_duplex


def texts(screenspot: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for target in ("the blue Submit button", "the gray Cancel button", "the blue OK button", "the gray Help button"):
        out[f"Please click {target}."] = "en"
    for label in hit_duplex.ZH:
        out[f"请点击{hit_duplex.ZH_COLOR[label]}的{hit_duplex.ZH[label]}按钮。"] = "zh"
    for text, voice, *_ in behaviour.CHECKS.values():
        out[text] = "zh" if voice == "cmn" else "en"
    import tempfile

    work = Path(tempfile.mkdtemp())
    for kind in ("desktop", "screenspot"):
        for case in hit_duplex.build_cases(kind, work, 6, 12, screenspot, False):
            out[hit_duplex.utterance(case, False)[0]] = "en"
    out["Please type this long sentence: the quick brown fox jumps over the lazy dog, and then the same sentence again and again."] = "en"
    return out


def main() -> None:
    from piper import PiperVoice

    voices_dir, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
    screenspot = sys.argv[3] if len(sys.argv) > 3 else str(Path.home() / "work/trackD/ss2")
    out_dir.mkdir(parents=True, exist_ok=True)
    voices = {"en": PiperVoice.load(voices_dir / "en_US-lessac-medium.onnx"), "zh": PiperVoice.load(voices_dir / "zh_CN-huayan-medium.onnx")}
    index = {}
    for text, lang in texts(screenspot).items():
        name = hashlib.sha1(text.encode()).hexdigest()[:12] + ".wav"
        with wave.open(str(out_dir / name), "wb") as w:
            voices[lang].synthesize_wav(text, w)
        index[text] = name
        print(lang, text, name, flush=True)
    (out_dir / "clips.json").write_text(json.dumps(index, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
