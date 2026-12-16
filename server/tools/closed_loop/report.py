"""Tables from the episode files of one or more conditions.

    python -m closed_loop.report DIR [DIR ...] [--pair DIR_A DIR_B] [--json out.json]

Each DIR holds episodes_*.jsonl. Rates carry a Wilson 95% interval and their sample size; a paired comparison lists the discordant pairs
(same task and repetition in both conditions) and the exact McNemar p-value.
"""

import argparse
import gzip
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path

TIERS = ("single", "multi", "scroll", "dynamic", "diag")
GRADES = ("correct", "wrong", "late", "missed", "after_done")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def rate(k: int, n: int) -> str:
    if n == 0:
        return "-"
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {k / n:.0%} [{lo:.0%}, {hi:.0%}]"


def mcnemar(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(0, min(b, c) + 1)) / 2**n
    return min(1.0, 2 * tail)


def load(source: Path) -> list[dict]:
    """The rows of a directory of episodes_*.jsonl files, or of one .jsonl.gz file written by `pack`."""
    if source.is_file():
        with gzip.open(source, "rt") as f:
            return [json.loads(line) for line in f if line]
    rows = []
    for file in sorted(source.glob("episodes_*.jsonl")):
        rows += [json.loads(line) for line in file.read_text().splitlines() if line]
    return rows


def pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def failure_mode(row: dict) -> str:
    counts = row["grade"]["counts"]
    reasons = row["grade"]["reasons"]
    if row["n_commands"] == 0:
        return "no command (missed)"
    if row["grade"]["loop"]:
        return "repeat loop"
    if reasons.get("off_target"):
        return "wrong click target"
    for key, name in (("wrong_text", "wrong text"), ("wrong_key", "wrong key"), ("wrong_scroll", "wrong scroll")):
        if reasons.get(key):
            return name
    if counts["late"]:
        return "late (window closed or dropped stale)"
    if reasons.get("after_done") or reasons.get("no_action_needed"):
        return "acted when nothing was needed"
    return "stopped early (correct commands, task not done)"


def command_rows(rows: list[dict]) -> list[dict]:
    return [c for r in rows for c in r["commands"]]


def grade_shares(rows: list[dict]) -> dict[str, int]:
    total = {k: 0 for k in GRADES}
    for r in rows:
        after = r["grade"]["reasons"].get("after_done", 0)
        total["correct"] += r["grade"]["counts"]["correct"]
        total["late"] += r["grade"]["counts"]["late"]
        total["wrong"] += r["grade"]["counts"]["wrong"] - after
        total["after_done"] += after
        total["missed"] += r["grade"]["missed_windows"]
    return total


def first_command_table(rows: list[dict], key, order=None) -> list[str]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    out = ["| group | episodes | first graded command correct | wrong | late | no graded command |", "|---|---|---|---|---|---|"]
    for name in order or sorted(groups):
        g = groups.get(name, [])
        if not g:
            continue
        firsts = Counter(next((c["grade"] for c in r["commands"] if c["grade"] in ("correct", "wrong", "late")), "none") for r in g)
        out.append(f"| {name} | {len(g)} | " + " | ".join(rate(firsts[k], len(g)) for k in ("correct", "wrong", "late", "none")) + " |")
    return out


def success_table(rows: list[dict], key, order=None) -> list[str]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    names = order or sorted(groups)
    out = ["| group | episodes | success (Wilson 95%) | median time to done (s) | commands/episode | episodes with repeat | loop episodes | gate drops / commands |", "|---|---|---|---|---|---|---|---|"]
    for name in names:
        g = groups.get(name, [])
        if not g:
            continue
        ok = [r for r in g if r["success"]]
        times = [r["done_after_speech_s"] for r in ok if r["done_after_speech_s"] is not None]
        cmds = sum(r["n_commands"] for r in g)
        drops = sum(r["n_dropped"] for r in g)
        out.append(f"| {name} | {len(g)} | {rate(len(ok), len(g))} | {statistics.median(times) if times else float('nan'):.1f} | {cmds / len(g):.2f} | {rate(sum(r['grade']['repeats'] > 0 for r in g), len(g))} | "
                   f"{rate(sum(r['grade']['loop'] for r in g), len(g))} | {rate(drops, cmds) if cmds else '-'} |")
    return out


def grade_table(rows: list[dict], key, order=None) -> list[str]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    out = ["| group | graded items | correct | wrong | late | missed windows | acted after the task was done |", "|---|---|---|---|---|---|---|"]
    for name in order or sorted(groups):
        g = groups.get(name, [])
        if not g:
            continue
        s = grade_shares(g)
        n = sum(s.values())
        out.append(f"| {name} | {n} | " + " | ".join(rate(s[k], n) for k in GRADES) + " |")
    return out


def latency_table(rows: list[dict]) -> list[str]:
    calls = [m["total_ms"] for r in rows for m in r["model_calls"] if m.get("total_ms") and m.get("audio_s", 0) > 0]
    follow = [m["total_ms"] for r in rows for m in r["model_calls"] if m.get("total_ms") and m.get("audio_s", 0) == 0]
    first = [r["commands"][0]["received"] - r["speech_end"] for r in rows if r["commands"]]
    age = [c["age_ms"] for c in command_rows(rows) if c["age_ms"] is not None and c["gate"] is None]
    out = ["| quantity | n | p50 | p95 |", "|---|---|---|---|"]
    for name, values, unit in (("model call with speech (ms)", calls, 1), ("model call for results (ms)", follow, 1), ("first command after speech end (s)", first, 1), ("frame age when a command lands (ms)", age, 1)):
        if values:
            out.append(f"| {name} | {len(values)} | {pct(values, .5):.0f} | {pct(values, .95):.0f} |" if "(ms)" in name else f"| {name} | {len(values)} | {pct(values, .5):.2f} | {pct(values, .95):.2f} |")
    return out


def answer_table(rows: list[dict]) -> list[str]:
    answers = [m["text"].strip() for r in rows for m in r["model_calls"]]
    lines = [[l.strip() for l in a.splitlines() if l.strip()] for a in answers]
    commands = [l for l in lines if l and l != ["none"]]
    repeated = [l for l in commands if len(l) != len(set(l))]
    waiting = [l for l in commands if any(x.split()[0] in ("wait", "say") for x in l)]
    out = ["| answers | n | share |", "|---|---|---|"]
    out.append(f"| `none` | {sum(l == ['none'] for l in lines)} | {sum(l == ['none'] for l in lines) / len(lines):.0%} |")
    out.append(f"| with commands | {len(commands)} | {len(commands) / len(lines):.0%} |")
    out.append(f"| ... with the same line twice inside one answer (first 160 characters) | {len(repeated)} | {len(repeated) / max(1, len(commands)):.0%} of those |")
    out.append(f"| ... with wait or say lines | {len(waiting)} | {len(waiting) / max(1, len(commands)):.0%} of those |")
    return out


def failure_table(rows: list[dict]) -> list[str]:
    failed = [r for r in rows if not r["success"]]
    counts = Counter(failure_mode(r) for r in failed)
    out = ["| failure mode | episodes | share of failures |", "|---|---|---|"]
    for name, n in counts.most_common():
        out.append(f"| {name} | {n} | {n / len(failed):.0%} |")
    return out if failed else ["no failed episodes"]


def reason_table(rows: list[dict]) -> list[str]:
    counts = Counter()
    for c in command_rows(rows):
        if c["reason"]:
            counts[(c["grade"], c["reason"])] += 1
    out = ["| grade | reason | commands |", "|---|---|---|"]
    for (g, why), n in counts.most_common():
        out.append(f"| {g} | {why} | {n} |")
    return out


def pair_table(a: list[dict], b: list[dict], names: tuple[str, str], key=lambda r: r["tier"], order=TIERS) -> list[str]:
    index = {(r["task"], r["rep"]): r for r in b}
    groups: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
    for r in a:
        other = index.get((r["task"], r["rep"]))
        if other:
            groups[key(r)].append((r, other))
    out = [f"| group | pairs | {names[0]} | {names[1]} | only {names[0]} succeeds | only {names[1]} succeeds | McNemar p |", "|---|---|---|---|---|---|---|"]
    for name in list(order) + ["all"]:
        pairs = [p for k, g in groups.items() for p in g if name == "all" or k == name]
        if not pairs:
            continue
        ka, kb = sum(p[0]["success"] for p in pairs), sum(p[1]["success"] for p in pairs)
        only_a = sum(p[0]["success"] and not p[1]["success"] for p in pairs)
        only_b = sum(p[1]["success"] and not p[0]["success"] for p in pairs)
        out.append(f"| {name} | {len(pairs)} | {rate(ka, len(pairs))} | {rate(kb, len(pairs))} | {only_a} | {only_b} | {mcnemar(only_a, only_b):.3f} |")
    return out


def summarize(directory: Path) -> list[str]:
    rows = load(directory)
    head = [r for r in rows if r["tier"] != "diag"]
    lines = [f"## {directory.name.removesuffix('.jsonl.gz')}: {len(rows)} episodes ({len(head)} headline)", "", "### Success by tier", ""]
    lines += success_table(head, lambda r: r["tier"], TIERS[:4]) + [""]
    lines += success_table(head, lambda r: r["lang"]) + [""]
    lines += success_table(head, lambda r: "all headline tasks") + ["", "### Success by task", ""]
    lines += success_table(head, lambda r: f"{r['tier']}/{r['spec']}/{r['lang']}") + ["", "### Diagnostic tasks", ""]
    lines += success_table([r for r in rows if r["tier"] == "diag"], lambda r: r["spec"] + "/" + r["lang"]) + ["", "### Command grades (headline)", ""]
    lines += grade_table(head, lambda r: r["tier"], TIERS[:4]) + [""] + grade_table(head, lambda r: "all headline tasks") + ["", "### First graded command of each episode", ""]
    lines += first_command_table(head, lambda r: r["tier"], TIERS[:4]) + [""] + first_command_table(head, lambda r: "all headline tasks") + ["", "### Wrong and late reasons", ""]
    lines += reason_table(head) + ["", "### Failure modes (failed headline episodes)", ""] + failure_table(head) + ["", "### Model answers", ""] + answer_table(head) + ["", "### Latency (shared GPU)", ""] + latency_table(head) + [""]
    return lines


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("dirs", nargs="*")
    p.add_argument("--pair", nargs=2)
    args = p.parse_args()
    for d in args.dirs:
        print("\n".join(summarize(Path(d))))
    if args.pair:
        a, b = Path(args.pair[0]), Path(args.pair[1])
        ra, rb = [r for r in load(a) if r["tier"] != "diag"], [r for r in load(b) if r["tier"] != "diag"]
        print(f"\n## paired: {a.name} vs {b.name}\n")
        print("\n".join(pair_table(ra, rb, (a.name, b.name))))


if __name__ == "__main__":
    main()
