"""The red-team judge: failure kinds, failure groups, soft metrics, the round report, the regression set and the scoreboard row.

Run from server/ with PYTHONPATH=tools:src.

    python -m redteam_judge check RUN
    python -m redteam_judge judge RUN [--archive DIR] [--soft] [--judges A:gemini-3.8-flash,...] [--main JUDGE] [--no-state] [--cap USD] [--ledger FILE]
                                      [--regression SET] [--against COMMIT] [--out DIR] [--headline FILE]
    python -m redteam_judge freeze RUN --regression SET [--min-total 50] [--max-per-group 5] --engine-commit SHA [--dry-run]   (calls redteam.modes.freeze)
    python -m redteam_judge diff --regression SET OLD NEW
    python -m redteam_judge scoreboard RUN --scoreboard ../docs/plan/SCOREBOARD.md --gpu TEXT [--note TEXT]
    python -m redteam_judge samples OUT [--regress SET]
    python -m redteam_judge convert SRC OUT --run-id ID --commit SHA --backend TEXT [--suite s2|s3]
    python -m redteam_judge voicecheck RUN [--episodes IDS] [--hearing-failures]

`judge` writes RUN/judge/ (verdicts.json, clusters.json, slices.json, soft.json, summary.json, report.md, report.html) and records the
round in the archive (default: RUN/../archive), which is where failure groups get their first round and judge answers are cached.
Every Gemini call is priced and appended to the ledger (default ~/.cache/redteam_judge/gemini_spend.jsonl); calls stop at the cap.
"""

import argparse
import json
import sys
from pathlib import Path

from . import convert, regression, report, samples, scoreboard, soft, voicecheck
from .analysis import Analysis, analyze, save
from .clusters import Archive
from .gemini import CAP_USD, LEDGER, Ledger
from .record import load_run, problems

DEFAULT_JUDGES = "A:gemini-3.8-flash,B:gemini-3.8-flash,A:gemini-3.1-pro-preview"


def run_soft(a: Analysis, archive: Archive, specs: list[soft.JudgeSpec], main: str, with_state: bool, cap: float, ledger_path: Path = LEDGER,
             workers: int = 8) -> dict:
    ledger = Ledger(ledger_path, cap)
    clients = soft.make_clients(specs, ledger)
    results = soft.judge_run(a.run.episodes, specs, clients, soft.Cache(archive.path / "judge_cache"), with_state, workers)
    truth = {ep.id: ep.success for ep in a.run.episodes}
    names = [s.name for s in specs]
    pairs = {}
    for other in names:
        if other != main:
            pairs[f"{main} vs. {other}"] = soft.agreement(results, main, other)
    errors = sum("error" in r for per in results.values() for r in per.values())
    return {"judges": names, "main": main, "with_state": with_state, "prompt_version": soft.PROMPT_VERSION, "results": results, "errors": errors,
            "summary": soft.summary(results, main), "agreement": pairs, "calibration": {n: soft.calibration(results, truth, n) for n in names},
            "to_review": soft.disagreements(results, truth, main),
            "costs": soft.costs(results), "ledger_total": ledger.total(), "cap": cap}


def summary_of(a: Analysis) -> dict:
    run = a.run
    hours = run.wall_hours
    new = sum(c.new for c in a.clusters)
    out = {"run_id": run.id, "mode": run.mode, "started": run.started, "ended": run.ended, "blue": run.blue, "sample": run.sample,
           "converted": bool(run.meta.get("converted_from")), "episodes": len(run.episodes), "success": a.overall.text(), "success_without_suspect_voices": a.overall_without_suspect_voices.text(),
           "suspect_voice_episodes": len(a.suspect_voice_episodes), "not_failed": a.not_failed.text(),
           "clusters": len(a.clusters), "new_clusters": new, "new_clusters_per_hour": new / hours if hours else None, "wall_hours": hours,
           "undecided": len(a.undecided), "fallback": len(a.fallback), "fallback_success": a.fallback_rate.text(), "red_faults": len(a.red_faults), "red_pronunciation": len(a.red_pronunciation), "crashed": len(run.crashed), "red_brain_usd": round(a.red_brain_usd, 4)}
    if a.soft:
        out["soft"] = {"main": a.soft["main"], "means": {soft.RUBRIC[k][0]: v["mean"] for k, v in a.soft["summary"].items()}, "cost": a.soft["costs"]["total"]}
    if a.regression:
        out["regression"] = {k: a.regression[k] for k in ("set", "cases", "recorded", "pass_now", "diff") if k in a.regression}
    return out


def cmd_judge(args) -> None:
    run = load_run(Path(args.run))
    archive = Archive(Path(args.archive) if args.archive else run.dir.parent / "archive")
    a = analyze(run, archive, tuple(args.phases.split(",", 2)) if args.phases else None)
    if args.headline:
        a.headline = Path(args.headline).read_text()
    a.media = args.media
    if args.soft:
        specs = [soft.JudgeSpec.parse(x) for x in args.judges.split(",")]
        a.soft = run_soft(a, archive, specs, args.main or specs[0].name, not args.no_state, args.cap, Path(args.ledger), args.workers)
    if args.regression:
        rs = regression.RegressionSet(Path(args.regression))
        recorded = rs.record(a)
        a.regression = rs.summary(run, recorded, args.against)
    out = Path(args.out) if args.out else run.dir / "judge"
    save(a, out)
    if a.soft:
        (out / "soft.json").write_text(json.dumps(a.soft, ensure_ascii=False, indent=1))
    (out / "summary.json").write_text(json.dumps(summary_of(a), ensure_ascii=False, indent=1))
    md, page = report.write(a, out)
    print(f"{run.id}: {a.overall.text()} task success; {len(a.clusters)} failure groups ({sum(c.new for c in a.clusters)} new)")
    if a.soft:
        print(f"soft metrics: {a.soft['costs']['total']:.4f} USD for these episodes, {a.soft['costs']['spent_now']:.4f} USD spent now, ledger {a.soft['ledger_total']:.4f} USD, "
              f"{a.soft['errors']} judge errors")
    print(md)
    print(page)


def cmd_freeze(args) -> None:
    run = load_run(Path(args.run))
    a = analyze(run, None)
    rs = regression.RegressionSet(Path(args.regression))
    picks = rs.select(a, args.min_total, args.max_per_group)
    for ep, sig, key in picks:
        print(f"{ep.id}\t{sig}\t{a.verdicts[ep.id].primary.evidence}")
    print(f"{len(picks)} picks")
    if args.dry_run or not picks:
        return
    if not args.engine_commit:
        raise SystemExit("--engine-commit is required to freeze")
    from redteam.modes import freeze

    made = rs.freeze(a, picks, freeze, args.engine_commit)
    print(" ".join(made))


def cmd_check(args) -> None:
    run = load_run(Path(args.run))
    bad = 0
    for episode_id, error in run.crashed.items():
        print(f"{episode_id}: not finished by the engine: {error}")
    for ep in run.episodes:
        for line in problems(ep):
            print(f"{ep.id}: {line}")
            bad += 1
    print(f"{len(run.episodes)} episodes, {bad} problems, {len(run.crashed)} not finished")
    sys.exit(1 if bad else 0)


def main() -> None:
    p = argparse.ArgumentParser(prog="redteam_judge")
    sub = p.add_subparsers(dest="cmd", required=True)
    j = sub.add_parser("judge")
    j.add_argument("run")
    j.add_argument("--archive")
    j.add_argument("--soft", action="store_true")
    j.add_argument("--judges", default=DEFAULT_JUDGES)
    j.add_argument("--main")
    j.add_argument("--no-state", action="store_true")
    j.add_argument("--cap", type=float, default=CAP_USD)
    j.add_argument("--ledger", default=str(LEDGER))
    j.add_argument("--workers", type=int, default=8)
    j.add_argument("--regression")
    j.add_argument("--against")
    j.add_argument("--out")
    j.add_argument("--media", choices=("full", "compact"), default="full",
                   help="compact: 8 frames and 20 s of audio around the failure for failed episodes, one frame for the others (for rounds of hundreds)")
    j.add_argument("--phases", help="FIRST_ID,LABEL_BEFORE,LABEL_AFTER: slice a round whose red-team configuration changed at episode FIRST_ID")
    j.add_argument("--headline", help="a Markdown file whose text opens report.md and report.html (the round's summary in a few sentences)")
    f = sub.add_parser("freeze")
    f.add_argument("run")
    f.add_argument("--regression", required=True)
    f.add_argument("--min-total", type=int, default=0, help="top the picks up from the largest groups to at least this many")
    f.add_argument("--max-per-group", type=int, default=regression.MAX_PER_GROUP)
    f.add_argument("--engine-commit", help="the rtcore commit whose freeze is called (required unless --dry-run)")
    f.add_argument("--dry-run", action="store_true")
    d = sub.add_parser("diff")
    d.add_argument("--regression", required=True)
    d.add_argument("old")
    d.add_argument("new")
    c = sub.add_parser("check")
    c.add_argument("run")
    s = sub.add_parser("scoreboard")
    s.add_argument("run")
    s.add_argument("--scoreboard", required=True)
    s.add_argument("--gpu", required=True)
    s.add_argument("--note", default="")
    sub.add_parser("samples", add_help=False)
    sub.add_parser("convert", add_help=False)
    sub.add_parser("voicecheck", add_help=False)
    if len(sys.argv) > 1 and sys.argv[1] in ("convert", "samples", "voicecheck"):
        command = sys.argv.pop(1)
        {"convert": convert.main, "samples": samples.main, "voicecheck": voicecheck.main}[command]()
        return
    args = p.parse_args()
    if args.cmd == "judge":
        cmd_judge(args)
    elif args.cmd == "freeze":
        cmd_freeze(args)
    elif args.cmd == "diff":
        print(json.dumps(regression.RegressionSet(Path(args.regression)).diff(args.old, args.new), ensure_ascii=False, indent=1))
    elif args.cmd == "check":
        cmd_check(args)
    elif args.cmd == "scoreboard":
        print(scoreboard.write(Path(args.run) / "judge" / "summary.json", Path(args.scoreboard), args.gpu, args.note))


if __name__ == "__main__":
    main()
