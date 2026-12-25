"""Streams the ProCUA-SFT shards without storing them.

`scan` keeps the text of every trajectory with the size and hash of its images. `collect` goes through the shards again
and keeps the images that were asked for.
"""

import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from public_data.remote import RemoteStream, save, tar_folders
from public_data.sources import PROCUA

SHARDS = 50


def open_shard(index: int):
    import zstandard

    packed = RemoteStream(PROCUA.url(f"shards/procua_sft_{index:05d}.tar.zst"))
    return zstandard.ZstdDecompressor(max_window_size=2**31).stream_reader(packed, read_size=1 << 20, read_across_frames=True)


def scan_shard(index: int, out: Path) -> dict:
    import zstandard

    done = out / "records" / f"{index:05d}.jsonl.zst"
    counts = {"shard": index, "folders": 0, "records": 0, "images": 0}
    if done.exists():
        return counts | {"skipped": True}
    part = done.with_suffix(".part")
    with zstandard.open(part, "wt", encoding="utf-8") as sink:
        for folder, files in tar_folders(open_shard(index)):
            record = files.pop("trajectory.json", None)
            images = {name: [len(data), hashlib.sha256(data).hexdigest()] for name, data in sorted(files.items())}
            sink.write(json.dumps({"folder": folder, "images": images, "record": record and json.loads(record)}, ensure_ascii=False) + "\n")
            counts["folders"] += 1
            counts["records"] += record is not None
            counts["images"] += len(images)
    part.rename(done)
    return counts


def scan(out: Path, shards: list[int], jobs: int):
    (out / "records").mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(jobs) as pool:
        for future in [pool.submit(scan_shard, index, out) for index in shards]:
            print(json.dumps(future.result()), flush=True)


def collect_shard(index: int, out: Path, images: set[str]) -> int:
    wanted, kept = {}, 0
    for image in images:
        folder, _, name = image.rpartition("/")
        if not (out / "images" / image).exists():
            wanted.setdefault(folder, []).append(name)
    if not wanted:
        return 0
    for folder, files in tar_folders(open_shard(index)):
        for name in wanted.pop(folder, ()):
            save(out / "images", f"{folder}/{name}", files[name])
            kept += 1
        if not wanted:
            break
    if wanted:
        raise ValueError(f"shard {index} lacks {sorted(wanted)}")
    return kept


def collect(out: Path, wanted: dict[int, set[str]], jobs: int):
    with ProcessPoolExecutor(jobs) as pool:
        for index, future in [(index, pool.submit(collect_shard, index, out, images)) for index, images in sorted(wanted.items())]:
            print(json.dumps({"shard": index, "images": future.result()}), flush=True)
