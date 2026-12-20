"""Tables and the training-curve figure for docs/plan/route-c.md.

    python -I -m route_c.report collection RUN_DIR [RUN_DIR ...]       per task family: episodes, successes, Wilson interval
    python -I -m route_c.report curve RUN_DIR [RUN_DIR ...] --out FIG.png   training loss and dev loss/accuracy per step
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from .offline import wilson


def collection(runs: list[Path]) -> None:
    n: Counter = Counter()
    k: Counter = Counter()
    lang: Counter = Counter()
    lang_k: Counter = Counter()
    for run in runs:
        for file in run.glob("episodes_*.jsonl"):
            for line in file.read_text().splitlines():
                r = json.loads(line)
                n[r["spec"]] += 1
                k[r["spec"]] += r["success"]
                lang[r["lang"]] += 1
                lang_k[r["lang"]] += r["success"]
    print("| Task family | Episodes | Successes | Success rate [95% Wilson CI] |")
    print("| --- | --- | --- | --- |")
    for fam in sorted(n, key=lambda f: -k[f] / n[f]):
        lo, hi = wilson(k[fam], n[fam])
        print(f"| {fam} | {n[fam]} | {k[fam]} | {k[fam] / n[fam]:.0%} [{lo:.0%}, {hi:.0%}] |")
    total, ok = sum(n.values()), sum(k.values())
    lo, hi = wilson(ok, total)
    print(f"| Total | {total} | {ok} | {ok / total:.0%} [{lo:.0%}, {hi:.0%}] |")
    for lg in sorted(lang):
        lo, hi = wilson(lang_k[lg], lang[lg])
        print(f"| {lg} | {lang[lg]} | {lang_k[lg]} | {lang_k[lg] / lang[lg]:.0%} [{lo:.0%}, {hi:.0%}] |")


def curve(runs: list[Path], out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
    for run in runs:
        rows = [json.loads(line) for line in (run / "log.jsonl").read_text().splitlines() if line.strip()]
        train = [r for r in rows if r.get("loss") is not None and "lr" in r]
        dev = [r for r in rows if "dev_loss" in r]
        name = run.name
        if train:
            steps = [r["step"] for r in train]
            losses = [r["loss"] for r in train]
            axes[0].plot(steps, losses, label=name, linewidth=1)
        if dev:
            axes[1].plot([r["step"] for r in dev], [r["dev_token_acc"] for r in dev], marker="o", label=f"{name} token accuracy")
            axes[1].plot([r["step"] for r in dev], [r["dev_exact"] for r in dev], marker="s", linestyle="--", label=f"{name} whole answer exact")
    axes[0].set_title("training loss per answer token")
    axes[0].set_xlabel("optimizer step")
    axes[1].set_title("dev split, teacher forced")
    axes[1].set_xlabel("optimizer step")
    axes[1].set_ylim(0, 1)
    for ax in axes:
        ax.grid(alpha=0.3)
        ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out, dpi=110)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=["collection", "curve"])
    p.add_argument("runs", nargs="+")
    p.add_argument("--out")
    args = p.parse_args()
    runs = [Path(r) for r in args.runs]
    if args.what == "collection":
        collection(runs)
    else:
        curve(runs, Path(args.out))


if __name__ == "__main__":
    main()
