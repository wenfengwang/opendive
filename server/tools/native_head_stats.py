"""Reduce a complete clocked action-head replay. Times are in ms; intervals are percentages."""

import json
import math
import random
import sys
from collections import Counter
from itertools import product
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from explore_d.stats import wilson

TIMES = ("encode_ms", "prefill_ms", "read_ms", "commit_ms", "queue_ms", "ready_ms", "total_ms", "send_ms", "next_ms")
ROUTES = ("R0", "R1", "R2")


def fraction(k, n):
    return [k, n, *[round(100 * v, 1) for v in wilson(k, n)]] if n else None


def quantiles(values, probs=(.5, .9)):
    data = sorted(values)
    return [round(data[math.ceil(p * len(data)) - 1], 2) for p in probs] if data else None


def timing(blocks):
    if len(blocks) != 6 or any(len(b) != 5 for b in blocks):
        raise ValueError("unbalanced shape schedule")
    rows = sum(blocks, [])
    times = {key: quantiles(r[key] for r in rows) for key in TIMES}
    misses = {key: fraction(sum(r[key] > 200 for r in rows), len(rows)) for key in TIMES[-4:]}
    rng = random.Random(73)
    draws = [sum(rng.choices(blocks, k=len(blocks)), []) for _ in range(1000)]
    intervals = {}
    for key in ("send_ms", "next_ms"):
        samples = [quantiles(r[key] for r in sample) for sample in draws]
        intervals[key] = [quantiles(col, (.025, .975)) for col in zip(*samples)]
    return dict(times=times, over=misses, block_intervals=intervals)


def paired(episodes):
    mapping = {(e["lang"], e["target"], e["swap"]): e for e in episodes}
    if len(episodes) != 8 or set(mapping) != set(product(("en", "zh"), range(2), range(2))):
        raise ValueError("expected four distinct requests in both layouts")
    boundary = [next(r for r in e["records"] if r["cutoff"] >= e["end"]) for e in episodes]
    first = [next((r for r in e["records"] if r["action"]), {}) for e in episodes]
    rows = [r for e in episodes for r in e["records"]]
    clicks = [r for r in rows if "errors" in r]
    early = [r for e in episodes for r in e["records"] if r["cutoff"] < e["end"]]
    if len(rows) != 118 or len(early) != 70:
        raise ValueError("unexpected recording boundaries")
    result = dict(mentions=Counter(r["mention"] for r in boundary),
                  target=fraction(sum(r["mention"] == "target" for r in boundary), 8),
                  boundary_invalid=fraction(sum(r["invalid"] for r in boundary), 8),
                  boundary_hit=fraction(sum(r["hit"] for r in boundary), 8),
                  acted=fraction(sum(bool(r) for r in first), 8),
                  strict=fraction(sum(bool(r.get("hit")) for r in first), 8),
                  early=fraction(sum(r["action"] for r in early), len(early)),
                  actions=fraction(sum(r["action"] for r in rows), len(rows)),
                  invalid=fraction(sum(r["invalid"] for r in rows), len(rows)),
                  clicks=len(clicks), hits=fraction(sum(r["hit"] for r in clicks), len(clicks)),
                  abs_error_xy=[quantiles(r["errors"][axis] for r in clicks) for axis in (0, 1)],
                  next_ms=quantiles(r["next_ms"] for r in rows),
                  over=fraction(sum(r["next_ms"] > 200 for r in rows), len(rows)))
    for key in ("target", "swap"):
        pairs = Counter((e["lang"], e[key]) for e, row in zip(episodes, boundary, strict=True) if row["mention"] == "target")
        result["fixed_" + key] = fraction(sum(count == 2 for count in pairs.values()), 4)
    return result


def summarize(log):
    if log[-1]["case"] != "complete":
        raise ValueError("incomplete run")
    result = dict(environment=log[0], fit={}, timing={}, paired={})
    expected = {}
    for e in log:
        if e["case"] == "fit":
            result["fit"][e["route"]] = dict(trace=e["trace"], same_weights=e["same_weights"], same_replay=e["same_replay"],
                                            same_teacher=e["same_teacher"], matches=sum(r["match"] for r in e["after"]),
                                            errors=[r["errors"] for r in e["after"] if "errors" in r])
        if e["case"] not in ("timing", "paired"):
            continue
        key = tuple(e.get(k) for k in ("case", "lang", "target", "swap"))
        signature = [(r["cutoff"], r["pcm"], r["frame"], r["forced"]) for r in e["records"]]
        if expected.setdefault(key, signature) != signature:
            raise ValueError("different observation or forced sequence")
        previous = 0
        for r in e["records"]:
            if not previous <= r["started"] <= r["ready"] <= r["done"] <= r["finished"]:
                raise ValueError("clock regression or overlapping steps")
            previous = r["finished"]
            if (r["forced"] is not None) != (e["case"] == "timing"):
                raise ValueError("mixed forced and free generation")
    for route in ROUTES:
        groups = sorted((e for e in log if e["case"] == "timing" and e["route"] == route), key=lambda e: e["block"])
        if [e["block"] for e in groups] != list(range(6)):
            raise ValueError("missing benchmark block")
        for image, action in product((False, True), ("wait", "click")):
            blocks = [[r for r in e["records"] if bool(r["frame"]) == image and r["forced"].startswith("click") == (action == "click")]
                      for e in groups]
            result["timing"][f"{route}-{int(image)}-{action}"] = timing(blocks)
    settings = [(r, "none") for r in ROUTES] + [("probe", f) for f in ("none", "one", "three")]
    for route, feedback in settings:
        result["paired"][f"{route}-{feedback}"] = paired([e for e in log if e["case"] == "paired"
                                                         and e["route"] == route and e["feedback"] == feedback])
    return result


if __name__ == "__main__":
    print(json.dumps(summarize([json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]), indent=2))
