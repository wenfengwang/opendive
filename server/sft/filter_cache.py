"""Writes valid.json into a cache directory of behaviour trajectories: drops interrupts in which the model had written nothing before the
interrupt note (the typed text fitted in no unit, so there was nothing to interrupt).

    python filter_cache.py CACHE_DIR
"""

import json
import sys
from pathlib import Path


def main() -> None:
    import torch

    directory = Path(sys.argv[1])
    speak = 151706
    keep, dropped = [], 0
    for path in sorted(directory.glob("*.pt")):
        row = torch.load(path)
        if row["kind"].startswith("interrupt"):
            note = next((i for i, t in enumerate(row["text"]) if t), None)
            if note is None or not any(target[0] == speak for target in row["targets"][:note]):
                dropped += 1
                continue
        keep.append(path.name)
    (directory / "valid.json").write_text(json.dumps(keep))
    print(len(keep), "kept,", dropped, "dropped")


if __name__ == "__main__":
    main()
