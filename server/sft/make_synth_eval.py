"""Out-of-distribution test cases: the smoke test's rendered pages and the rendered desktop scenes (tools/ground_cases.py).

    python make_synth_eval.py DATA_ROOT [--variants 5 --seeds 3]

Writes DATA_ROOT/eval_synth.jsonl in the same schema as the data lists and the English speech (espeak-ng, 16 kHz) to
DATA_ROOT/audio. Chinese requests for the four page buttons are listed without audio; tts_kokoro.py renders them.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
import ground_cases
import scene

ZH = {"the blue Submit button": "蓝色的提交按钮", "the gray Cancel button": "灰色的取消按钮", "the blue OK button": "蓝色的确定按钮", "the gray Help button": "灰色的帮助按钮"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--variants", type=int, default=5)
    ap.add_argument("--seeds", type=int, default=3)
    args = ap.parse_args()
    root = Path(args.root)
    frames = root / "frames"
    (root / "audio").mkdir(exist_ok=True)
    work = root / "synth_tmp"
    work.mkdir(exist_ok=True)
    cases = ground_cases.synth_cases(work, args.variants) + ground_cases.desktop_cases(work, args.seeds)
    rows = []
    for c in cases:
        image = Image.open(work / c["image"]).convert("RGB")
        w, h = image.size
        scale = min(1.0, 1280 / w)
        if scale < 1:
            image = image.resize((round(w * scale), round(h * scale)), Image.LANCZOS)
        frame = f"frames/{c['id']}.jpg"
        image.save(root / frame, quality=92)
        x0, y0, x1, y1 = c["box"]
        box = [x0 / w, y0 / h, x1 / w, y1 / h]
        base = {"source": f"synth-{c['set']}", "group": c["group"], "frame": frame, "size": list(image.size), "target": c["target"], "box": box,
                "command": f"click {round((box[0] + box[2]) / 2 * 1000)},{round((box[1] + box[3]) / 2 * 1000)}", "kind": "point", "split": "eval-ood"}
        en = f"Please click {c['target']}."
        rows.append({**base, "id": c["id"], "lang": "en", "utterance": en})
        np.save(root / "audio" / f"{c['id']}.npy", scene.speak(en))
        if c["target"] in ZH:
            rows.append({**base, "id": c["id"] + "_zh", "lang": "zh", "utterance": f"请点击{ZH[c['target']]}。"})
    with open(root / "eval_synth.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(len(rows), "cases")


if __name__ == "__main__":
    main()
