"""Builds the click-SFT sample lists (jsonl) and 16:9-or-native frames from OS-Atlas desktop/web grounding data.

    python build_data.py DATA_ROOT --linux 2500 --macos 1500 --web 2000 --eval-linux 150 --eval-macos 100 --eval-web 150 --ss2 300

DATA_ROOT holds `osatlas/` (desktop_domain/*_splited.json, web_domain/fineweb_3m.json), `img/{linux,macos}/` (extracted
zips) and `ss2/` (ScreenSpot-v2 json + extracted images). Output: DATA_ROOT/frames/*.jpg and DATA_ROOT/{train,eval}.jsonl.
Train and eval never share an image: the split is by a hash of the source image name.
"""

import argparse
import hashlib
import io
import json
import random
import re
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import templates

MAX_LONG_SIDE = 1280
INTERACTIVE_STATIC = 0.25
ASCII_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .,'&/+()#:_-]*$")


def split_of(name: str, eval_fraction: float = 0.1) -> str:
    h = int(hashlib.sha1(name.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "eval" if h < eval_fraction else "train"


def clean_label(text: str) -> str | None:
    text = " ".join(text.split())
    if not 1 <= len(text) <= 40 or len(text.split()) > 6 or not ASCII_LABEL.match(text) or not re.search(r"[A-Za-z]", text):
        return None
    return text


def usable(box: list[float], max_area: float) -> bool:
    x1, y1, x2, y2 = box
    if not (-0.001 <= x1 < x2 <= 1.001 and -0.001 <= y1 < y2 <= 1.001):
        return False
    w, h = x2 - x1, y2 - y1
    return w >= 0.008 and h >= 0.008 and w * h <= max_area


def pick_elements(elements: list[dict], rng: random.Random, per_image: int, max_area: float, static_types: set[str]) -> list[dict]:
    counts: dict[str, int] = {}
    for e in elements:
        label = clean_label(e["instruction"])
        if label:
            counts[label.lower()] = counts.get(label.lower(), 0) + 1
    good = []
    for e in elements:
        label = clean_label(e["instruction"])
        if not label or counts[label.lower()] != 1 or not usable(e["bbox"], max_area):
            continue
        if e.get("data_type") in static_types and rng.random() > INTERACTIVE_STATIC:
            continue
        good.append({"label": label, "bbox": [max(0.0, min(1.0, v)) for v in e["bbox"]], "type": e.get("data_type", "")})
    rng.shuffle(good)
    return good[:per_image]


def save_frame(image: Image.Image, path: Path) -> tuple[int, int] | None:
    try:
        image = image.convert("RGB")
    except OSError:
        return None
    scale = MAX_LONG_SIDE / max(image.size)
    if scale < 1:
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, quality=92)
    return image.size


def make_sample(sid: str, source: str, frame: str, size: tuple[int, int], label: str, box: list[float], rng: random.Random, lang: str, **extra) -> dict:
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    verb, spoken = templates.click_utterance(label, rng, lang)
    return {
        "id": sid, "source": source, "frame": frame, "size": list(size), "lang": lang, "target": label, "box": box,
        "utterance": spoken, "command": templates.point_command(verb, x, y), "kind": "point", **extra,
    }


def desktop_rows(root: Path, name: str, n_train: int, n_eval: int, rng: random.Random, out: Path) -> tuple[list[dict], list[dict]]:
    js = json.load(open(root / "osatlas" / "desktop_domain" / f"{name}_splited.json"))
    present = {p.name for p in (root / "img" / name).iterdir() if p.is_file()}
    by_image: dict[str, list[dict]] = {}
    for row in js:
        if row["img_filename"] in present:
            by_image.setdefault(row["img_filename"], []).extend(row["elements"])
    static = {"AXStaticText", "label", "table-cell", "list-item"}
    train, evals = [], []
    names = sorted(by_image)
    rng.shuffle(names)
    for img_name in names:
        split = split_of(img_name)
        want = n_train if split == "train" else n_eval
        pool = train if split == "train" else evals
        if len(pool) >= want:
            continue
        picks = pick_elements(by_image[img_name], rng, 3 if split == "train" else 2, 0.25, static)
        if not picks:
            continue
        frame_rel = f"frames/{name}_{img_name[:-4]}.jpg"
        size = save_frame(Image.open(root / "img" / name / img_name), root / frame_rel)
        if size is None:
            continue
        for i, p in enumerate(picks):
            lang = "zh" if rng.random() < 0.3 else "en"
            pool.append(make_sample(f"{name}-{img_name[:-4]}-{i}", name, frame_rel, size, p["label"], p["bbox"], rng, lang, split=split))
    return train, evals


def web_rows(root: Path, n_train: int, n_eval: int, rng: random.Random) -> tuple[list[dict], list[dict]]:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from remotezip import RemoteZip

    url = "https://huggingface.co/datasets/OS-Copilot/OS-Atlas-data/resolve/main/web_domain/fineweb_3m_s11.zip"
    names = [i.filename for i in RemoteZip(url).infolist() if i.filename.endswith("_original.png") and "__MACOSX" not in i.filename]
    rng.shuffle(names)
    wanted = {n.split("/")[-1]: n for n in names[: int((n_train + n_eval) * 1.6)]}
    ann = {r["img_filename"]: r["elements"] for r in json.load(open(root / "osatlas" / "web_domain" / "fineweb_3m.json")) if r["img_filename"] in wanted}
    jobs = []
    counts = {"train": 0, "eval": 0}
    for base, fname in wanted.items():
        split = split_of(base)
        if counts[split] >= (n_train if split == "train" else n_eval) or base not in ann:
            continue
        picks = pick_elements(ann[base], rng, 1, 0.1, set())
        if picks:
            counts[split] += 1
            jobs.append((base, fname, split, picks[0], "zh" if rng.random() < 0.3 else "en"))
    local = threading.local()

    def fetch(job):
        base, fname, split, p, lang = job
        if not hasattr(local, "rz"):
            local.rz = RemoteZip(url)
        try:
            size = save_frame(Image.open(io.BytesIO(local.rz.read(fname))), root / f"frames/web_{base[:-4]}.jpg")
        except Exception:
            return None
        return None if size is None else (base, split, p, lang, size)

    with ThreadPoolExecutor(24) as pool:
        fetched = [f for f in pool.map(fetch, jobs) if f]
    train, evals = [], []
    for base, split, p, lang, size in fetched:
        row = make_sample(f"web-{base[:-4]}", "web", f"frames/web_{base[:-4]}.jpg", size, p["label"], p["bbox"], rng, lang, split=split)
        (train if split == "train" else evals).append(row)
    return train, evals


def ss2_rows(root: Path, n: int, rng: random.Random) -> list[dict]:
    rows = []
    for kind in ("desktop", "web"):
        for r in json.load(open(root / "ss2" / f"screenspot_{kind}_v2.json")):
            rows.append((kind, r))
    rng.shuffle(rows)
    out = []
    for kind, r in rows[:n]:
        im = Image.open(root / "img" / "ss2" / "screenspotv2_image" / r["img_filename"])
        frame_rel = f"frames/ss2_{Path(r['img_filename']).stem}.jpg"
        size = save_frame(im, root / frame_rel)
        w, h = im.size
        x, y, bw, bh = r["bbox"]
        box = [x / w, y / h, (x + bw) / w, (y + bh) / h]
        out.append({
            "id": f"ss2-{Path(r['img_filename']).stem}", "source": f"ss2-{kind}", "frame": frame_rel, "size": list(size), "lang": "en",
            "target": r["instruction"], "box": box, "utterance": templates.raw_utterance(r["instruction"]), "kind": "point", "split": "eval-ood",
            "command": templates.point_command("click", (box[0] + box[2]) / 2, (box[1] + box[3]) / 2),
        })
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--linux", type=int, default=2500)
    ap.add_argument("--macos", type=int, default=1500)
    ap.add_argument("--web", type=int, default=2000)
    ap.add_argument("--eval-linux", type=int, default=150)
    ap.add_argument("--eval-macos", type=int, default=100)
    ap.add_argument("--eval-web", type=int, default=150)
    ap.add_argument("--ss2", type=int, default=300)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    root = Path(args.root)
    rng = random.Random(args.seed)
    train, evals = [], []
    for name, nt, ne in (("linux", args.linux, args.eval_linux), ("macos", args.macos, args.eval_macos)):
        t, e = desktop_rows(root, name, nt, ne, rng, root)
        train += t
        evals += e
        print(name, len(t), len(e), flush=True)
    t, e = web_rows(root, args.web, args.eval_web, rng)
    train += t
    evals += e
    print("web", len(t), len(e), flush=True)
    ood = ss2_rows(root, args.ss2, rng)
    train_frames = [r["frame"] for r in train if r["source"] in ("linux", "macos")]
    train += templates.text_command_samples(train_frames, rng, 1200)
    train += templates.silent_samples(train_frames, rng, 500)
    evals += templates.text_command_samples([r["frame"] for r in evals if r["source"] in ("linux", "macos")], rng, 100, prefix="evalcmd")
    evals += templates.silent_samples([r["frame"] for r in evals if r["source"] in ("linux", "macos")], rng, 40, prefix="evalsil")
    for name, rows in (("train", train), ("eval", evals), ("eval_ood", ood)):
        with open(root / f"{name}.jsonl", "w") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(name, len(rows))


if __name__ == "__main__":
    main()
