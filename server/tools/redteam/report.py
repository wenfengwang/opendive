"""Summary of a run: tactic pass rates, success by language, acoustics, persona and voice engine, failure types and how fast new
ones appeared, Gemini cost; for a regression run, how many frozen failures reproduced."""

import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from closed_loop.report import wilson

from .modes import finished, hourly, read_events, reproduced, signatures
from .tactics import TACTICS


def rate(k: int, n: int) -> str:
    if not n:
        return "-"
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {k / n:.0%} [{lo:.0%}, {hi:.0%}]"


def episodes(run: Path, brain: str | None = None) -> list[tuple[Path, dict, dict, list[dict]]]:
    out = []
    for d in sorted(p for p in run.iterdir() if p.is_dir()):
        if (d / "grade.json").exists():
            grade = json.loads((d / "grade.json").read_text())
            if brain is None or grade.get("brain", {}).get("model") == brain:
                out.append((d, json.loads((d / "card.json").read_text()), grade, read_events(d)))
    return out


def report(run: Path, brain: str | None = None) -> tuple[str, dict[str, Any]]:
    """`brain`: only the episodes whose red team ran on that brain (the scripted brain takes over when Gemini cannot be reached)."""
    meta = json.loads((run / "run.json").read_text()) if (run / "run.json").exists() else {}
    eps = episodes(run, brain)
    errors = sum(1 for d in run.iterdir() if d.is_dir() and d.name != "crashed" and not (d / "grade.json").exists()) + \
        (sum(1 for _ in (run / "crashed").iterdir()) if (run / "crashed").exists() else 0)
    lines = [f"# Red team run {run.name} ({meta.get('mode', '?')})", "",
             f"Blue: {json.dumps(meta.get('blue', {}), ensure_ascii=False)}", f"Red brain: {meta.get('red', {})}",
             f"Episodes graded: {len(eps)}; without a grade (crashed or running): {errors}", ""]
    data: dict[str, Any] = {"run": run.name, "meta": meta, "episodes": len(eps), "ungraded": errors}
    by: dict[str, dict[str, list[bool]]] = defaultdict(lambda: defaultdict(list))
    for d, card, grade, _ in eps:
        if grade["success"] is None:
            continue
        ok = bool(grade["success"])
        by["all"]["all"].append(ok)
        by["language"][card["lang"]].append(ok)
        by["acoustics"][card["acoustics"]].append(ok)
        by["persona"][card["persona"]].append(ok)
        by["tasks in the session"][str(len(card["task_ids"]))].append(ok)
        by["voice engine"]["elevenlabs" if card["voice_id"].startswith("elevenlabs") else card["voice_id"].split("-")[0]].append(ok)
        by["red brain"][grade.get("brain", {}).get("model", "?")].append(ok)
    lines += ["## Session success (every task's final goal met; sessions whose only task was stopped midway are left out)", "", "| split | value | success [95% CI] |", "|---|---|---|"]
    data["success"] = {}
    for split, groups in by.items():
        for value, oks in sorted(groups.items()):
            lines.append(f"| {split} | {value} | {rate(sum(oks), len(oks))} |")
            data["success"][f"{split}:{value}"] = [sum(oks), len(oks)]
    tactic_rows: dict[str, Counter] = defaultdict(Counter)
    tactic_by_acoustics: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for d, card, grade, _ in eps:
        for row in grade["tactics"]:
            key = "pass" if row["passed"] else "fail" if row["passed"] is False else row["why"]
            tactic_rows[row["tactic"]][key] += 1
            if row["passed"] is not None:
                tactic_by_acoustics[(row["tactic"], card["acoustics"])]["pass" if row["passed"] else "fail"] += 1
    lines += ["", "## Tactics (pass = the assistant coped; rules in docs/plan/redteam.md)", "",
              "| tactic ID | tactic | judged | pass rate [95% CI] | not played | not testable |", "|---|---|---|---|---|---|"]
    data["tactics"] = {}
    for t in TACTICS:
        c = tactic_rows.get(t, Counter())
        n = c["pass"] + c["fail"]
        lines.append(f"| {t} | {TACTICS[t].label} | {n} | {rate(c['pass'], n)} | {c['not_played']} | {c['not_tested']} |")
        data["tactics"][t] = dict(c)
    sigs = Counter()
    examples: dict[str, list[str]] = defaultdict(list)
    for d, card, grade, events in eps:
        for s in signatures(grade, events):
            sigs[s] += 1
            if len(examples[s]) < 3:
                examples[s].append(d.name)
    lines += ["", "## Failure types (tactic:check[:cause])", "", "| type | episodes | examples |", "|---|---|---|"]
    lines += [f"| {s} | {n} | {', '.join(examples[s])} |" for s, n in sigs.most_common()]
    data["failure_types"] = {s: {"n": n, "examples": examples[s]} for s, n in sigs.items()}
    if meta.get("mode") == "find" and eps:
        rows = [r for r in finished(run) if brain is None or r.episode in {d.name for d, _, _, _ in eps}]
        hours = hourly(rows, meta.get("started", rows[0].ended))
        lines += ["", "## New failure types per hour", "", "| hour | episodes | failed | new types |", "|---|---|---|---|"]
        lines += [f"| {h['hour']} | {h['episodes']} | {h['failed']} | {h['new_types']} |" for h in hours]
        data["hourly"] = hours
    if meta.get("mode") == "regress":
        rep = []
        for d, card, grade, events in eps:
            case_dir = Path(meta.get("cases_dir", "")) / d.name.rsplit("_r", 1)[0]
            case_file = case_dir / "case.json"
            if case_file.exists():
                rep.append(reproduced(json.loads(case_file.read_text()), grade, events))
        same = sum(r["same_failure"] for r in rep)
        anyf = sum(r["any_failure"] for r in rep)
        lines += ["", "## Regression", "", f"Same failure as frozen: {rate(same, len(rep))}; any failure: {rate(anyf, len(rep))}"]
        data["regress"] = rep
    calls = sum(g.get("brain", {}).get("calls", 0) for _, _, g, _ in eps)
    usd = sum(g.get("brain", {}).get("usd", 0.0) for _, _, g, _ in eps)
    ledger = run / "gemini_usage.jsonl"
    ledger_usd = sum(json.loads(line)["usd"] for line in ledger.read_text().splitlines() if line.strip()) if ledger.exists() else 0.0
    tin = sum(g.get("brain", {}).get("tokens_in", 0) for _, _, g, _ in eps)
    tout = sum(g.get("brain", {}).get("tokens_out", 0) + g.get("brain", {}).get("tokens_thought", 0) for _, _, g, _ in eps)
    firsts = [x for _, _, g, _ in eps for x in g["latency"]["first_command_after_request_s"]]
    lines += ["", "## Cost and latency", "",
              f"Gemini: {calls} calls in graded episodes, {tin} input and {tout} output tokens, ${usd:.2f}; the run's ledger (every call, any episode): ${ledger_usd:.2f}",
              f"Red request end to the assistant's first command: median {statistics.median(firsts):.2f} s over {len(firsts)} requests" if firsts else "No commands."]
    data["cost"] = {"calls": calls, "usd_graded": round(usd, 4), "usd_ledger": round(ledger_usd, 4), "tokens_in": tin, "tokens_out": tout}
    return "\n".join(lines), data
