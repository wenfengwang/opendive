"""Side-by-side table from a results directory written by hit_duplex.py and behaviour.py: python report.py RESULTS_DIR [tag ...]"""

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hit_duplex import load
from stats import fmt

COLUMNS = [("synth_en", "{tag}_en_piper"), ("synth_zh", "{tag}_zh_piper"), ("desktop", "{tag}_desktop"), ("screenspot", "{tag}_ss"), ("screenspot_native", "{tag}_ssnative")]


def cell(path: Path) -> str:
    if not path.exists():
        return "-"
    _, rows = load(str(path))
    if not rows:
        return "-"
    text = fmt(sum(1 for r in rows if r["hit"]), len(rows))
    px = sum(1 for r in rows if r["clicked"] and r["first_click"].get("hit_if_pixels"))
    return text + (f" (read as pixels: {fmt(px, len(rows))})" if px > sum(1 for r in rows if r["hit"]) else "")


def clicked(path: Path) -> str:
    if not path.exists():
        return "-"
    _, rows = load(str(path))
    return f"{sum(1 for r in rows if r['clicked'])}/{len(rows)}" if rows else "-"


def latency(path: Path) -> str:
    if not path.exists():
        return "-"
    _, rows = load(str(path))
    active = [u["generate_ms"] + u["prefill_ms"] for r in rows for u in r["units"] if not u["listen"]]
    idle = [u["generate_ms"] + u["prefill_ms"] for r in rows for u in r["units"] if u["listen"]]
    if not active:
        return "-"
    return f"active unit p50 {statistics.median(active):.0f} ms (n={len(active)}), idle unit p50 {statistics.median(idle):.0f} ms"


def behaviour(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    out = {}
    for check in dict.fromkeys(r["check"] for r in rows):
        group = [r for r in rows if r["check"] == check]
        if check == "interrupt":
            began = [r for r in group if r["began_unit"] is not None]
            out[check] = fmt(sum(1 for r in began if r["units_with_text_after"] == 0), len(began))
        else:
            out[check] = fmt(sum(r["ok"] for r in group), len(group))
    return out


def counts(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    out = {}
    for check in dict.fromkeys(r["check"] for r in rows):
        group = [r for r in rows if r["check"] == check]
        if check == "interrupt":
            began = [r for r in group if r["began_unit"] is not None]
            out[check] = f"{sum(1 for r in began if r['units_with_text_after'] == 0)}/{len(began)}"
        else:
            out[check] = f"{sum(r['ok'] for r in group)}/{len(group)}"
    return out


BEHAVIOUR_COLUMNS = ["type_en", "scroll_en", "press_en", "multi_en", "chatter_en", "type_zh", "scroll_zh", "press_zh", "silence_20s", "interrupt"]


def behaviour_table(root: Path, tags: list[str]) -> None:
    print("| model, prompt | " + " | ".join(BEHAVIOUR_COLUMNS) + " |")
    print("|" + "---|" * (len(BEHAVIOUR_COLUMNS) + 1))
    for tag in tags:
        for suffix, label in (("beh_piper", "step 4 prompt"), ("beh_none", "`none` prompt")):
            c = counts(root / f"{tag}_{suffix}.jsonl")
            if c:
                print(f"| {tag}, {label} | " + " | ".join(c.get(col, "-") for col in BEHAVIOUR_COLUMNS) + " |")


def main() -> None:
    if sys.argv[1] == "--behaviour":
        behaviour_table(Path(sys.argv[2]), sys.argv[3:])
        return
    root = Path(sys.argv[1])
    tags = sys.argv[2:]
    print("| model | " + " | ".join(name for name, _ in COLUMNS) + " |")
    print("|" + "---|" * (len(COLUMNS) + 1))
    for tag in tags:
        print(f"| {tag} | " + " | ".join(cell(root / (pattern.format(tag=tag) + ".jsonl")) for _, pattern in COLUMNS) + " |")
    print()
    for tag in tags:
        print(f"{tag}: clicked (synth_en) {clicked(root / (tag + '_en_piper.jsonl'))}; latency {latency(root / (tag + '_en_piper.jsonl'))}")
        for suffix in ("beh_piper", "beh_none"):
            b = behaviour(root / f"{tag}_{suffix}.jsonl")
            if b:
                print(f"  {suffix}: " + "; ".join(f"{k} {v}" for k, v in b.items()))


if __name__ == "__main__":
    main()
