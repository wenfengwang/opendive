"""Where the time of one step goes, from the cascade's stage stamps and the closed loop's command records.

    python -m bench.latency DIR [DIR ...] [--json OUT] [--tasks PREFIX,...]

A DIR with `episodes_*.jsonl` (closed loop: task completion, S3 closed-loop items) gives, for the first command of every
episode that has one, the times of each stage after the end of the spoken request (the end of the clip, as the
harness counts it). A DIR with `s1.jsonl` (S1) gives the same per hit, after the target appeared.

Stages of a speech step: `heard` (the backend's end of the last loud unit), `started` (the draft starts), `transcribed`,
`judged`, `exec_started`, `first_token`, `first_line`, `committed`, `released` (the first line leaves the backend),
then the client: `received`, `input` (the input started), `done` (the input finished), and the page: `changed` (the
first page state change after the input) and `seen` (the capture time of the frame of the next command decided after
it). S1 has `captured` (the frame the click was decided from) instead of the speech stages before `started`, and `hit`.
`segments` are the differences of consecutive stages; `bound` says whether the release waited for the gate
(`committed` after `first_line`) or for the executor.
"""

import argparse
import gzip
import json
import statistics
from collections import defaultdict
from pathlib import Path

SPEECH = ("heard", "started", "transcribed", "judged", "exec_started", "first_token", "first_line", "committed", "released", "received", "input", "done", "changed", "seen")
S1 = ("captured", "started", "exec_started", "first_token", "first_line", "released", "received", "input", "hit")
SEGMENTS = {
    "speech": [("heard", "started"), ("started", "transcribed"), ("transcribed", "exec_started"), ("exec_started", "first_token"), ("first_token", "first_line"),
               ("first_line", "released"), ("released", "received"), ("received", "input"), ("input", "done"), ("input", "changed"), ("changed", "seen")],
    "s1": [("appear", "captured"), ("captured", "started"), ("started", "exec_started"), ("exec_started", "first_token"), ("first_token", "first_line"),
           ("first_line", "released"), ("released", "received"), ("received", "input"), ("input", "hit")],
}


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def steps(calls: list[dict]) -> list[dict]:
    return [c for c in calls if c.get("kind") == "step" and "released" in c.get("times", {})]


def releasing(calls: list[dict], received: float, slack: float = 0.05) -> dict | None:
    """The step whose first released line is the command that reached the client at `received`."""
    before = [s for s in steps(calls) if s["times"]["released"] <= received + slack]
    return max(before, key=lambda s: s["times"]["released"]) if before else None


def history(directory: Path, task: str, rep: int) -> list[tuple[float, dict]]:
    path = directory / "history" / f"{task}_{rep}.json.gz"
    if not path.exists():
        return []
    with gzip.open(path, "rt") as f:
        return [(row[0], row[2]) for row in json.load(f)]


def page_change(states: list[tuple[float, dict]], after: float) -> float | None:
    """The time of the first page state that differs from the state shown at `after`."""
    before = [s for t, s in states if t <= after]
    shown = before[-1] if before else None
    return next((t for t, s in states if t > after and s != shown), None)


def episode_stages(row: dict, states: list[tuple[float, dict]]) -> dict | None:
    """Stage times of the first command of a closed-loop episode, seconds after the end of the request."""
    commands = [c for c in row["commands"] if c.get("received") is not None]
    if not commands:
        return None
    first, end = commands[0], row["speech_end"]
    step = releasing(row["model_calls"], first["received"])
    out: dict = {"task": row["task"], "rep": row["rep"], "success": row.get("success")}
    if step is not None and step.get("source") != "follow":
        times = step["times"]
        for name in SPEECH[:9]:
            key = "speech_end" if name == "heard" else name
            if key in times:
                out[name] = times[key] - end
        out["source"] = step.get("source")
        out["bound"] = "gate" if times.get("committed", 0) > times.get("first_line", 0) else "executor"
    out["received"] = first["received"] - end
    if first.get("started") is not None:
        out["input"] = first["started"] - end
    if first.get("finished") is not None:
        out["done"] = first["finished"] - end
        changed = page_change(states, first["started"]) if states else None
        if changed is not None:
            out["changed"] = changed - end
            seen = next((c["captured"] for c in commands[1:] if c.get("captured") is not None and c["captured"] >= changed), None)
            if seen is not None:
                out["seen"] = seen - end
    return out


def loop_rows(directory: Path, tasks: tuple[str, ...] = ()) -> list[dict]:
    rows = []
    for file in sorted(directory.glob("episodes_*.jsonl")):
        for line in file.read_text().splitlines():
            if line:
                row = json.loads(line)
                if tasks and not row["task"].startswith(tasks):
                    continue
                stages = episode_stages(row, history(directory, row["task"], row["rep"]))
                if stages is not None:
                    rows.append(stages)
    return rows


def s1_rows(path: Path) -> list[dict]:
    """Stage times of every hit of the closed-loop S1 runs, seconds after the target appeared."""
    out = []
    for line in path.read_text().splitlines():
        run = json.loads(line) if line else None
        if not run or "commands" not in run:
            continue
        offset = run.get("page_offset")
        if offset is None:
            offset = s1_offset(run)
        if offset is None:
            continue
        clicks = [c for c in run["commands"] if c["command"]["type"] == "computer.click" and c.get("started") is not None]
        calls = run.get("model_calls_trace") or []
        for e in run["log"]:
            if e["hit"] is None:
                continue
            hit, appear = offset + e["hit"] / 1000, offset + e["appear"] / 1000
            c = next((c for c in clicks if c["started"] <= hit <= (c["finished"] or c["started"]) + 0.05), None)
            if c is None or c.get("captured") is None:
                continue
            row = {"run": run.get("rep"), "cond": run.get("cond"), "appear": 0.0, "captured": c["captured"] - appear, "received": c["received"] - appear,
                   "input": c["started"] - appear, "hit": hit - appear}
            step = releasing(calls, c["received"])
            if step is not None:
                for name in ("started", "exec_started", "first_token", "first_line", "released"):
                    if name in step["times"]:
                        row[name] = step["times"][name] - appear
            out.append(row)
    return out


def s1_offset(run: dict) -> float | None:
    """Page clock to wall clock from the click commands: the hit of a target lands within the click that started just before it."""
    hits = sorted(e["hit"] for e in run["log"] if e["hit"] is not None)
    starts = sorted(c["started"] for c in run["commands"] if c["command"]["type"] == "computer.click" and c.get("started") is not None)
    if not hits or not starts:
        return None
    best = None
    for start in starts[:20]:
        offset = start - hits[0] / 1000
        score = sum(any(0 <= offset + h / 1000 - s <= 0.06 for s in starts) for h in hits[:40])
        if best is None or score > best[0]:
            best = (score, offset)
    return best[1] + 0.002


def summary(rows: list[dict], kind: str) -> dict:
    names = SPEECH if kind == "speech" else ("appear",) + S1
    stages = {n: [r[n] * 1000 for r in rows if n in r] for n in names if any(n in r for r in rows)}
    segments = {}
    for a, b in SEGMENTS[kind]:
        values = [(r[b] - r[a]) * 1000 for r in rows if a in r and b in r]
        if values:
            segments[f"{a} -> {b}"] = values
    pick = lambda v: {"n": len(v), "p50": round(statistics.median(v)), "p90": round(pct(v, 0.9)), "mean": round(statistics.fmean(v))}
    out = {"n": len(rows), "stages": {k: pick(v) for k, v in stages.items()}, "segments": {k: pick(v) for k, v in segments.items()}}
    bounds = [r["bound"] for r in rows if "bound" in r]
    if bounds:
        out["gate_bound"] = sum(b == "gate" for b in bounds)
        out["executor_bound"] = sum(b == "executor" for b in bounds)
    return out


def table(title: str, result: dict) -> list[str]:
    lines = [f"## {title} (n={result['n']})", "", "| stage | n | p50 ms | p90 ms | mean ms |", "|---|---|---|---|---|"]
    lines += [f"| {k} | {v['n']} | {v['p50']} | {v['p90']} | {v['mean']} |" for k, v in result["stages"].items()]
    lines += ["", "| segment | n | p50 ms | p90 ms | mean ms |", "|---|---|---|---|---|"]
    lines += [f"| {k} | {v['n']} | {v['p50']} | {v['p90']} | {v['mean']} |" for k, v in result["segments"].items()]
    if "gate_bound" in result:
        lines += ["", f"release waited for the gate: {result['gate_bound']}, for the executor: {result['executor_bound']}"]
    return lines + [""]


def analyse(directory: Path, tasks: tuple[str, ...] = ()) -> tuple[str, list[dict]]:
    if (directory / "s1.jsonl").exists():
        return "s1", s1_rows(directory / "s1.jsonl")
    if directory.is_file() and directory.name.startswith("s1"):
        return "s1", s1_rows(directory)
    return "speech", loop_rows(directory, tasks)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("dirs", nargs="+")
    p.add_argument("--json")
    p.add_argument("--tasks", default="", help="closed loop: only tasks whose id starts with one of these comma-separated prefixes")
    args = p.parse_args()
    tasks = tuple(t for t in args.tasks.split(",") if t)
    results = {}
    for d in args.dirs:
        kind, rows = analyse(Path(d), tasks)
        results[d] = {"kind": kind, **summary(rows, kind), "rows": rows}
        print("\n".join(table(f"{d} ({kind})", results[d])))
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1, default=str))


if __name__ == "__main__":
    main()
