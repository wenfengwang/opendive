"""Builds a grounding test set as a directory of PNGs and a cases.jsonl.

    python ground_cases.py OUT_DIR [--screenspot DIR --screenspot-n 10]

Sets: `synth` (the smoke test's page: large Submit, Cancel, small OK and Help, positions jittered), `desktop`
(editor, browser and desktop scenes from desktop_scenes.py) and, if given, `screenspot` (ScreenSpot-v2 samples
scaled down to fit a 1280x720 frame). Every case holds the image, the target text and the target box in pixels.
"""

import argparse
import json
import random
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import desktop_scenes
import scene


def synth_cases(out: Path, variants: int) -> list[dict]:
    cases = []
    rng = random.Random(7)
    setups = [
        ("default", 1280, 720, "Submit", "the blue Submit button"),
        ("default", 1280, 720, "Cancel", "the gray Cancel button"),
        ("small", 1280, 720, "OK", "the blue OK button"),
        ("small", 1280, 720, "Help", "the gray Help button"),
        ("small", 1920, 1080, "OK", "the blue OK button"),
        ("small", 1920, 1080, "Help", "the gray Help button"),
    ]
    for layout, width, height, label, target in setups:
        for v in range(variants):
            buttons = scene.LAYOUTS[layout](width, height)
            if layout == "small" and width == 1280:
                buttons = [scene.Button(b.label, (b.box[0], b.box[1], b.box[0] + 110, b.box[1] + 44), b.fill) for b in buttons]
            shifted = []
            for b in buttons:
                dx, dy = rng.randint(-60, 60), rng.randint(-50, 50)
                shifted.append(scene.Button(b.label, (b.box[0] + dx, b.box[1] + dy, b.box[2] + dx, b.box[3] + dy), b.fill))
            image = scene.render_page(width, height, shifted)
            box = next(b.box for b in shifted if b.label == label)
            name = f"synth_{layout}{width}_{label}_{v}.png"
            image.save(out / name)
            cases.append({"id": name[:-4], "set": "synth", "group": f"{layout}{width}-{label}", "image": name, "target": target, "box": list(box), "size": [width, height]})
    return cases


def desktop_cases(out: Path, seeds: int) -> list[dict]:
    cases = []
    for kind, render in desktop_scenes.RENDERERS.items():
        for seed in range(seeds):
            image, targets = render(seed)
            name = f"desktop_{kind}_{seed}.png"
            image.save(out / name)
            for k, (target, box) in enumerate(targets):
                cases.append({"id": f"{name[:-4]}_{k}", "set": "desktop", "group": kind, "image": name, "target": target, "box": list(box), "size": list(image.size)})
    return cases


def screenspot_cases(out: Path, source: Path, per_group: int, native: bool) -> list[dict]:
    rng = random.Random(11)
    rows = []
    for split in ("desktop", "web"):
        for row in json.loads((source / f"screenspot_{split}_v2.json").read_text()):
            rows.append({**row, "split": split})
    groups: dict[tuple, list] = {}
    for row in rows:
        groups.setdefault((row["split"], row["data_source"] if row["split"] == "desktop" else "web", row["data_type"]), []).append(row)
    cases = []
    for key in sorted(groups):
        pool = groups[key]
        rng.shuffle(pool)
        for row in pool[:per_group]:
            image = Image.open(source / "img" / row["img_filename"]).convert("RGB")
            x, y, w, h = row["bbox"]
            scale = 1.0 if native else min(1.0, 1280 / image.width, 720 / image.height)
            if scale < 1.0:
                image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
            name = f"ss_{Path(row['img_filename']).stem}.png"
            image.save(out / name)
            box = [round(x * scale), round(y * scale), round((x + w) * scale), round((y + h) * scale)]
            cases.append({"id": name[:-4] + f"_{len(cases)}", "set": "screenspot", "group": "-".join(key), "image": name, "target": row["instruction"], "box": box, "size": list(image.size)})
    return cases


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--variants", type=int, default=5)
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--screenspot")
    parser.add_argument("--screenspot-n", type=int, default=10)
    parser.add_argument("--native", action="store_true", help="keep ScreenSpot images at their own resolution")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cases = synth_cases(out, args.variants) + desktop_cases(out, args.seeds)
    if args.screenspot:
        cases += screenspot_cases(out, Path(args.screenspot), args.screenspot_n, args.native)
    (out / "cases.jsonl").write_text("".join(json.dumps(c) + "\n" for c in cases))
    counts: dict[str, int] = {}
    for c in cases:
        counts[c["set"]] = counts.get(c["set"], 0) + 1
    print(counts)


if __name__ == "__main__":
    main()
