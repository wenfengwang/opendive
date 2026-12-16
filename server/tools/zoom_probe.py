"""Measures what a unit costs in language-model tokens and time for different pictures, on the duplex path.

    python zoom_probe.py MODEL_DIR CASES_DIR OUT.json

For each variant it feeds one unit (one second of silence plus the pictures) into a fresh context and records the growth of the
language model cache, the vision costs reported by `streaming_prefill`, and the slice grid the processor chose.
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

from sd_server.model.minicpm import MiniCPMBackend
from sd_server.model.prompt import SYSTEM_PROMPT


def main() -> None:
    model_dir, cases_dir, out = sys.argv[1:4]
    import torch

    cases = [json.loads(line) for line in (Path(cases_dir) / "cases.jsonl").read_text().splitlines()]
    case = next(c for c in cases if c["set"] == "desktop" and c["group"] == "editor")
    frame = Image.open(Path(cases_dir) / case["image"]).convert("RGB")
    backend = MiniCPMBackend(model_dir)
    processor = backend.duplex.processor.image_processor
    audio = np.zeros(16000, np.float32)
    results = []

    def measure(label: str, frames: list[Image.Image], slices: list[int]) -> None:
        backend.reset(SYSTEM_PROMPT)
        base = backend.cache_tokens()
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        timings = []
        for _ in range(4):
            before = backend.cache_tokens()
            t0 = time.perf_counter()
            r = backend.duplex.streaming_prefill(audio_waveform=audio, frame_list=frames, max_slice_nums=slices, batch_vision_feed=False)
            torch.cuda.synchronize()
            timings.append({"wall_ms": (time.perf_counter() - t0) * 1000, **{k: v * 1000 for k, v in r.items() if k.startswith("cost_")}, "tokens": backend.cache_tokens() - before})
            backend.duplex.current_turn_ended = True
        sizes = []
        for img, n in zip(frames, slices):
            source, patches, grid = processor.slice_image(img, n, 448, 14)
            sizes.append({"in": list(img.size), "source": list(source.size), "grid": grid, "patch": [list(p.size) for row in patches for p in row][:1]})
        results.append({"label": label, "pictures": sizes, "unit_tokens": timings[-1]["tokens"], "timings_last3": timings[1:], "peak_gb": torch.cuda.max_memory_allocated() / 2**30})
        print(label, sizes, timings[-1]["tokens"], f"{sorted(t['wall_ms'] for t in timings[1:])[1]:.0f} ms", flush=True)

    measure("frame, 1 slice", [frame], [1])
    for n in (2, 4, 6, 9):
        measure(f"frame, up to {n} slices", [frame], [n])
    for side in (192, 256, 384, 512, 720):
        crop = frame.crop((300, 0, 300 + side, side))
        measure(f"frame + crop {side}", [frame, crop], [1, 1])
    measure("frame + 2 crops 384", [frame, frame.crop((0, 0, 384, 384)), frame.crop((500, 0, 884, 384))], [1, 1, 1])
    measure("frame + 640x360 half", [frame, frame.crop((0, 0, 640, 360))], [1, 1])
    Path(out).write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
