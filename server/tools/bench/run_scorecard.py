"""Runs the scorecard (S1, S2, S3) for one backend and writes one row of docs/plan/SCOREBOARD.md.

    python -m bench.run_scorecard OUT --backend scripted|fake|qwen|cascade [--full] [--clips DIR --clips-f DIR] [--gpu TEXT] [--note TEXT] [--scoreboard PATH]
                                  [--turn-patience 2.5|off] [--cascade JSON --label TEXT] [--s2-reps N] [--s2-tasks SPEC] [--parts s1,s2,s3]

Without --full it is a smoke run of a few minutes that checks the harness itself: S1 for 20 s plus the 10 s xdotool floor, S2 on
eight tasks (one or two per level), S3 with the smallest sample per item. With --full: S1 three runs of 60 s, S2 all tasks twice,
S3 eight cases per replay scenario and three repetitions per closed-loop task. The numbers land in OUT/scorecard.json; with
--scoreboard the row goes into that file's results table (qwen, cascade) or its harness-floor table (scripted, fake). A part already
in OUT/scorecard.json is not run again; every part resumes where it stopped.
"""

import argparse
import datetime
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path

from closed_loop.report import load as load_episodes
from closed_loop.report import wilson

from sd_server.model.qwen_turn import PATIENCE, parse_patience

from . import s3
from .s1_report import load as load_s1

SERVER = Path(__file__).parents[2]
SMOKE_S2 = ["form_send_en", "files_open_zh", "signup_form_en", "table_filter_zh", "drag_card_en", "editor_clear_en", "wait_enable_zh", "scroll_find_en"]
SCRIPTED = json.dumps({"latency": 0.2, "jitter": 0.0, "idle": "wait 100"})


def python(*argv: str) -> None:
    env = {**os.environ, "PYTHONPATH": f"{SERVER / 'tools'}:{SERVER / 'src'}"}
    subprocess.run([sys.executable, "-u", "-m", *argv], check=True, env=env, cwd=SERVER)


def version() -> str:
    if os.environ.get("SD_VERSION"):
        return os.environ["SD_VERSION"]
    sha = subprocess.run(["git", "-C", str(SERVER), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(SERVER), "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True).stdout.strip()
    return sha + ("+dirty" if dirty else "")


BACKENDS = {
    "scripted": "scripted policy (harness check, no model)",
    "fake": "qwen path against a stand-in endpoint (plumbing check, no model)",
    "qwen": "Qwen3-Omni-30B-A3B, draft 0.25 s + judge, stop none",
    "cascade": "cascade",
}


def patience_arg(patience: float | None) -> str:
    return "off" if patience is None else f"{patience:g}"


def backend_args(backend: str, patience: float | None, cascade: dict | None) -> list[str]:
    if backend == "cascade":
        return ["--cascade", json.dumps(cascade), "--turn-seconds", "0.25", "--turn-patience", patience_arg(patience)]
    return ["--turn", "draft", "--prompt", "turn", "--turn-seconds", "0.25", "--turn-patience", patience_arg(patience)]


def run_s1(out: Path, backend: str, full: bool, clips: str | None, cascade: dict | None = None) -> dict:
    driver = backend
    reps, duration = (3, 60) if full else (1, 20)
    extra = (["--clips", clips] if clips else []) + (["--cascade", json.dumps(cascade)] if cascade else [])
    python("bench.s1", "--driver", "direct", "--out", str(out / "s1"), "--cond", "floor_direct", "--duration", "10", "--display", "211")
    python("bench.s1", "--driver", driver, "--out", str(out / "s1"), "--cond", driver, "--reps", str(reps), "--duration", str(duration), "--display", "212", *extra)
    rows = load_s1([str(out / "s1")])
    out_ = {}
    for cond in ("floor_direct", driver):
        g = [r for r in rows if r["cond"] == cond]
        reactions = [x for r in g for x in r["reactions_ms"]]
        out_[cond] = {"runs": len(g), "targets": sum(r["targets"] for r in g), "hits": sum(r["hits"] for r in g), "missed": sum(r["missed"] for r in g),
                      "misclicks": sum(r["misclicks"] for r in g), "mean_ms": statistics.fmean(reactions) if reactions else None,
                      "median_ms": statistics.median(reactions) if reactions else None, "p90_ms": sorted(reactions)[int(0.9 * len(reactions))] if reactions else None,
                      "seconds": sum(r["params"]["duration"] for r in g)}
    return out_


def run_s2(out: Path, backend: str, full: bool, clips: str, patience: float | None = PATIENCE, cascade: dict | None = None, reps: int | None = None, tasks: str | None = None) -> dict:
    tasks = tasks or ("s2" if full else ",".join(SMOKE_S2))
    argv = ["closed_loop.run", "--workers", "3", "--display-base", "214", "--cond", f"s2_{backend}", "--out", str(out / "s2"), "--clips", clips,
            "--tasks", tasks, "--reps", str(reps or (2 if full else 1)), "--backend", backend]
    argv += ["--scripted", SCRIPTED] if backend == "scripted" else backend_args(backend, patience, cascade)
    python(*argv)
    rows = load_episodes(out / "s2")
    k, n = sum(r["success"] for r in rows), len(rows)
    by_level: dict[str, list[bool]] = {}
    from closed_loop.tasks import TASKS

    for r in rows:
        by_level.setdefault(TASKS[r["task"]].level, []).append(r["success"])
    done = [r["done_after_speech_s"] for r in rows if r["success"] and r["done_after_speech_s"] is not None]
    return {"n": n, "success": k, "ci": wilson(k, n), "by_level": {lv: [sum(v), len(v)] for lv, v in sorted(by_level.items())},
            "median_done_s": statistics.median(done) if done else None, "tasks": len({r["task"] for r in rows})}


def run_s3(out: Path, backend: str, full: bool, clips: str | None, clips_f: str | None, patience: float | None = PATIENCE, cascade: dict | None = None) -> dict:
    argv = ["bench.s3", "run", str(out / "s3"), "--backend", backend, "--reps", "8" if full else "1", "--loop-reps", "3" if full else "1", "--display-base", "220",
            "--turn-patience", patience_arg(patience)]
    argv += (["--clips", clips] if clips else []) + (["--clips-f", clips_f] if clips_f else []) + (["--cascade", json.dumps(cascade)] if cascade else [])
    python(*argv)
    return s3.table(out / "s3")[1]


def fmt_ms(v: float | None) -> str:
    return "-" if v is None else f"{v:.0f}"


def s3_count(cell: dict) -> str:
    """pass/n, then the first suite's cases alone (`s3.ORIGINAL`) when the run had more."""
    kept = cell.get("original")
    extra = f" (first suite {kept['pass']}/{kept['n']})" if kept and kept["n"] != cell["n"] else ""
    return f"{cell['pass']}/{cell['n']}{extra}"


def row(card: dict) -> str:
    s1 = card["s1"][card["s1_driver"]]
    floor = card["s1"]["floor_direct"]
    s1_cell = (f"mean {fmt_ms(s1['mean_ms'])} / median {fmt_ms(s1['median_ms'])} / p90 {fmt_ms(s1['p90_ms'])} ms, {s1['hits']}/{s1['targets']} hits, "
               f"{s1['missed']} missed, {s1['misclicks']} misclicks, {s1['seconds']:g} s (floor {fmt_ms(floor['median_ms'])} ms)")
    s2 = card["s2"]
    lo, hi = s2["ci"]
    s2_cell = f"{s2['success']}/{s2['n']} = {s2['success'] / s2['n']:.0%} [{lo:.0%}, {hi:.0%}], {s2['tasks']} tasks; " + ", ".join(f"{lv}: {a}/{b}" for lv, (a, b) in s2["by_level"].items())
    marks = "①②③④⑤⑥"
    s3_cell = " ".join(f"{marks[i]} {s3_count(card['s3'][item])}" for i, item in enumerate(s3.ITEMS))
    return f"| {card['date']} | {card['version']} | {s1_cell} | {s2_cell} | {s3_cell} | {card['gpu']} | {card['note']} |"


def insert_row(path: Path, heading: str, line: str) -> None:
    """Appends `line` to the table that follows `heading` (a `## ` line) in the scoreboard file."""
    lines = path.read_text().splitlines()
    at = lines.index(heading)
    end = at + 1
    while end < len(lines) and not lines[end].startswith("|"):
        end += 1
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    lines.insert(end, line)
    path.write_text("\n".join(lines) + "\n")


HEADINGS = {
    "qwen": "## Results",
    "cascade": "## Results",
    "scripted": "## Harness floor (scripted control, not model performance)",
    "fake": "## Harness floor (scripted control, not model performance)",
}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("out")
    p.add_argument("--backend", choices=list(BACKENDS), default="qwen")
    p.add_argument("--turn-patience", type=parse_patience, default=PATIENCE)
    p.add_argument("--cascade", type=json.loads, help="JSON of cascade_backend options for --backend cascade")
    p.add_argument("--label", help="the backend's description in the row (default: a fixed text per backend)")
    p.add_argument("--s2-reps", type=int, help="repetitions per S2 task (default 2 with --full, 1 without)")
    p.add_argument("--s2-tasks", help="S2 task list (closed_loop.worker --tasks; default all of S2 with --full)")
    p.add_argument("--parts", default="s1,s2,s3")
    p.add_argument("--full", action="store_true")
    p.add_argument("--clips", help="closed-loop clips (python -m closed_loop.tts); needed for qwen, also used for the S2 runs of the others")
    p.add_argument("--clips-f", help="replay clips (tools/explore_f/make_clips.py); needed for qwen")
    p.add_argument("--gpu", default="none")
    p.add_argument("--note", default="")
    p.add_argument("--scoreboard")
    args = p.parse_args()
    if args.backend in ("qwen", "cascade") and not (args.clips and args.clips_f):
        raise SystemExit(f"--backend {args.backend} needs --clips and --clips-f")
    if args.backend == "cascade" and not args.cascade:
        raise SystemExit("--backend cascade needs --cascade JSON with chat_url and chat_model")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    clips = args.clips or str(s3.stand_in_clips(out / "stand_in_clips"))
    saved = out / "scorecard.json"
    card = json.loads(saved.read_text()) if saved.exists() else {}
    card.update({"date": datetime.date.today().isoformat(), "version": f"{version()} {args.label or BACKENDS[args.backend]}", "backend": args.backend, "full": args.full,
                 "gpu": args.gpu, "note": ("full" if args.full else "smoke") + (f"; {args.note}" if args.note else ""), "s1_driver": args.backend,
                 "turn_patience": args.turn_patience, "cascade": args.cascade})
    parts = args.parts.split(",")

    def save() -> None:
        saved.write_text(json.dumps(card, ensure_ascii=False, indent=1))

    if "s1" in parts and "s1" not in card:
        card["s1"] = run_s1(out, args.backend, args.full, args.clips, args.cascade)
        save()
    if "s2" in parts and "s2" not in card:
        card["s2"] = run_s2(out, args.backend, args.full, clips, args.turn_patience, args.cascade, args.s2_reps, args.s2_tasks)
        save()
    if "s3" in parts and "s3" not in card:
        card["s3"] = run_s3(out, args.backend, args.full, args.clips, args.clips_f, args.turn_patience, args.cascade)
        save()
    if not all(k in card for k in ("s1", "s2", "s3")):
        return
    card["row"] = row(card)
    save()
    print(card["row"])
    if args.scoreboard:
        insert_row(Path(args.scoreboard), HEADINGS[args.backend], card["row"])


if __name__ == "__main__":
    main()
