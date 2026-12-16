"""Table of the WebRTC runs written by e2e_turn.py: python report_e2e.py RESULTS_DIR [PREFIX ...]

For each group of runs (same name up to the seed): how many first commands were a click inside the target, when the first
command reached the client relative to the end of the speech clip, and how many commands the run produced in total.
"""

import glob
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from stats import fmt


def main() -> None:
    root = Path(sys.argv[1])
    groups: dict[str, list[dict]] = {}
    for path in sorted(glob.glob(str(root / "*.json"))):
        name = Path(path).stem
        if "e2e" not in name or (len(sys.argv) > 2 and not any(name.startswith(p) for p in sys.argv[2:])):
            continue
        groups.setdefault(re.sub(r"_\d+$", "", name), []).append(json.loads(Path(path).read_text()))
    print("| Run | Runs | First command is a click on the target | First command after speech end | Commands per run |")
    print("| --- | --- | --- | --- | --- |")
    for name, runs in groups.items():
        first = [r["commands"][0] for r in runs if r["commands"]]
        hits = sum(1 for c in first if c["command"]["type"] == "computer.click" and c["hit_target"])
        after = [(c["received_at"] - r["speech_end_s"]) * 1000 for r in runs for c in r["commands"][:1]]
        spread = f"{statistics.median(after):.0f} ms ({min(after):.0f} to {max(after):.0f})" if after else "none"
        print(f"| {name} | {len(runs)} | {fmt(hits, len(runs))} | {spread} | {', '.join(str(len(r['commands'])) for r in runs)} |")


if __name__ == "__main__":
    main()
