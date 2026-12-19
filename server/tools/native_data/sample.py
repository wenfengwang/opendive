"""Deterministic I/O fixture only. The PCM is a per-step marker, not speech."""

import argparse
import io
from pathlib import Path

from PIL import Image, ImageDraw

from .episode import WAIT, write


def sample(root: Path, lang: str):
    name = f"fixture-{lang}"
    meta = dict(id=name, task_ids=[name], lang=lang, voice_id="tone", acoustics="clean", tactics=[],
                generator="fixture", seed=1, step_seconds=0.2, screen=[320, 180])
    targets = [WAIT, WAIT, "click 500,500", WAIT, "say 已点亮" if lang == "zh" else "say Lit up", WAIT]
    episode = dict(success=True, label_source="script+rules", utterances=[], goals=[dict(t=0, goal="light")],
                   arrivals=[dict(t=0.8, text="succeeded"), dict(t=1.001, text="succeeded")])
    images = []
    for ms, color in [(0, "#928c86"), (601, "#fcb940")]:
        im = Image.new("RGB", meta["screen"], "#142732")
        ImageDraw.Draw(im).ellipse((136, 66, 184, 114), color)
        out = io.BytesIO()
        im.save(out, "PNG")
        images.append((ms, out.getvalue()))
    pcm = b"".join((i + 1).to_bytes(2, "little") * 3200 for i in range(len(targets)))
    return write(root / name, meta, episode, pcm, images, targets)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    args = p.parse_args()
    for lang in ("zh", "en"):
        print(sample(args.out, lang))
