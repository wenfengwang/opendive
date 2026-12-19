"""Markdown table of verdict_eval.py outputs: share of utterances treated as the right kind (unfinished or finished) per set, with Wilson 95% intervals.

    python verdict_table.py FILE.json [FILE.json ...]
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from stats import fmt

KINDS = ["held-out unfinished", "held-out finished", "full click request", "chatter", "scenario prefix"]


def main() -> None:
    paths = sys.argv[1:]
    print("| prompt | " + " | ".join(f"{k} {lang}" for k in KINDS for lang in ("en", "zh")) + " | p50 ms |")
    print("|---|" + "---|" * (len(KINDS) * 2 + 1))
    for path in paths:
        rows = json.loads(Path(path).read_text())
        cells = []
        for kind in KINDS:
            for lang in ("en", "zh"):
                group = [r for r in rows if r["kind"] == kind and r["lang"] == lang]
                cells.append(fmt(sum(r["waited"] == r["wants_wait"] for r in group), len(group)))
        ms = sorted(r["ms"] for r in rows)[len(rows) // 2]
        print(f"| {Path(path).stem.removeprefix('verdict_')} | " + " | ".join(cells) + f" | {ms:.0f} |")


if __name__ == "__main__":
    main()
