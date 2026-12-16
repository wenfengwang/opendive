"""Summary of e2e_gated.py reports: per method and scenario, whether the first click landed on the target, was early, was admitted by the client's gate and carried the draft's frame time.

    python e2e_table.py RESULTS_DIR
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

LEAD_SEEN_BY_CLIENT = 1.5


def main() -> None:
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for path in sorted(Path(sys.argv[1]).glob("*.json")):
        method, scenario, _ = path.stem.split("_", 2)
        groups[(method, scenario)].append(json.loads(path.read_text()))
    print("| method | scenario | runs | first click on target | early click | no click | gate admitted all | frame time of every committed draft correct | skipped units | first click after speech end (s) |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for (method, scenario), runs in sorted(groups.items()):
        hit = early = none = admitted = basis = skipped = 0
        times = []
        for r in runs:
            clicks = [c for c in r["commands"] if c["command"]["type"] == "computer.click"]
            end = r["case"]["t_end"] + LEAD_SEEN_BY_CLIENT
            target = r["case"]["target"]
            if clicks:
                first = clicks[0]
                times.append(round(first["received_at"] - end, 2))
                hit += bool(first["hit_target"]) if target else 0
                early += first["received_at"] < end
            else:
                none += 1
            admitted += all(c["gate"] == "admitted" for c in clicks)
            basis += all(r["basis_ok"])
            skipped += r["skipped_units"]
        print(f"| {method} | {scenario} | {len(runs)} | {hit} | {early} | {none} | {admitted} | {basis} | {skipped} | {sorted(times)} |")


if __name__ == "__main__":
    main()
