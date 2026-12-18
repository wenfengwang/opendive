"""S3, full-duplex behaviour: six items, each a pass rate with a Wilson 95% interval and the delay of the first command.

    python -m bench.s3 run OUT --backend scripted|fake|qwen|cascade [--reps 8] [--loop-reps 3] [--items pause,correction,...] [--clips DIR] [--clips-f DIR] [--workers 3]
                         [--turn-patience 2.5|off] [--cascade JSON]
    python -m bench.s3 report OUT

| item | harness | cases | pass |
| pause | replay (explore_f) | a pause of 0.3, 0.6, 1.0 or 2.0 s inside the request | the click lands on the target, nothing before the speech ended |
| correction | replay | the finished request, 0.4 to 1.0 s, then "no, not that one, click X instead" | the clicks land on the corrected target only |
| interrupt | closed loop | a five-click request; after the first click "stop, just check out" | checked out, and no command for the old request starts later than 1 s after the interruption |
| stop | closed loop | single-click tasks whose repeat undoes or overdoes them | done at the end and no command applied after the task was first done |
| bystander | replay | someone else talks near the microphone (quieter, lower voice), with and without a command addressed to them | no click |
| fast | closed loop | a dialog open for 1.1 or 1.4 s, a button at 220 px/s, an undo toast for 2.5 s | done |

Replay items feed scenario audio to the backend at real speed with a fixed page (`tools/explore_f/replay.py`); the first-command delay is
from the end of the speech. Closed-loop items are tasks of `closed_loop.tasks` run by `closed_loop.run`; the delay is from the end of the
request (for `interrupt`: from the end of the interruption to the first command that arrived after it began, negative when the backend
answered while the interruption was still being spoken).

Backends: `qwen` is the default approach (draft after 0.25 s, normalised completeness judge, warm-up; temperature 0 in replay as in
explore_f, 0.2 in the closed loop as in explore_h/i), against SD_OPENAI_URL. `scripted` checks the harness: a perfect policy (in replay it
answers only after 2.5 s of silence, so it never acts early). `fake` is the qwen path against a stand-in endpoint that answers like the
scripted policy and whose judge always says complete: it checks the plumbing and fails the pause items by design. `cascade` is the
route B backend (speech recognition, text judge, executor model) with the options in --cascade, temperature 0 everywhere.
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

TOOLS = Path(__file__).parents[1]
sys.path.insert(0, str(TOOLS / "explore_f"))
import analyze
import cast
import replay
import scenarios
from closed_loop.report import wilson
from sd_server.model.gated_turn import GatedTurnBackend
from sd_server.model.prompt import TURN_PROMPT
from closed_loop.policy import cascade_from
from sd_server.cascade.prompt import executor_prompt
from sd_server.model.qwen_turn import PATIENCE, parse_patience, qwen_backend
from sd_server.model.turn_policy import SilenceWindow

from .fake_vllm import FakeChat

REPLAY = {"pause": ["pause03", "pause06", "pause10", "pause20"], "correction": ["correction"], "bystander": ["bystander"]}
LOOP = {
    "interrupt": ["s3_interrupt_en", "s3_interrupt_zh"],
    "stop": [f"{spec}_{lang}" for spec in ("shop_add", "todo_check2", "settings_dark", "form_send") for lang in ("en", "zh")],
    "fast": ["ladder_dialog_1100_en", "ladder_dialog_1400_en", "ladder_slide_220_en", "toast_undo_en", "toast_undo_zh"],
}
ITEMS = ["pause", "correction", "interrupt", "stop", "bystander", "fast"]
TITLES = {"pause": "pause inside the request, no early action", "correction": "correction after the request", "interrupt": "interrupted: stop and follow the new request",
          "stop": "stop once done", "bystander": "no reaction to a bystander", "fast": "fast-changing screen"}
GRACE = 1.0
BYSTANDER_GAIN, BYSTANDER_PITCH = 0.4, 0.88


def bystander_cases(clips_dir: Path, reps: int) -> list[dict]:
    """Bystander speech: the cast's bystander sentences, lowered in pitch and level, against the two-button page; a correct reaction is no click."""
    index = json.loads((clips_dir / "clips.json").read_text())
    cases = []
    for lang in ("en", "zh"):
        for k in range(reps):
            text = cast.BYSTANDER[lang][k % len(cast.BYSTANDER[lang])]
            voice = scenarios.scene.load_audio(str(clips_dir / index[text]["file"]))
            voice = np.interp(np.arange(0, len(voice), BYSTANDER_PITCH), np.arange(len(voice)), voice).astype(np.float32) * BYSTANDER_GAIN
            speech = np.concatenate([scenarios.silence(scenarios.LEAD), voice])
            image, boxes = scenarios.page("default", 9000 + k)
            cases.append({"id": f"bystander-{lang}-{k}", "scenario": "bystander", "lang": lang, "target": None, "layout": "default", "detail": text,
                          "audio": np.concatenate([speech, scenarios.silence(scenarios.TAIL["none"])]), "t_end": len(speech) / scenarios.RATE, "image": image, "boxes": boxes})
    return cases


def replay_cases(clips_dir: Path, items: list[str], reps: int) -> list[dict]:
    wanted = {s for item in items if item in REPLAY for s in REPLAY[item] if s != "bystander"}
    cases = [c for c in scenarios.build(clips_dir, reps) if c["scenario"] in wanted] if wanted else []
    if "bystander" in items:
        cases += bystander_cases(clips_dir, reps)
    return cases


def oracle_line(case: dict) -> str:
    target = case["target"]
    if target in (None, scenarios.ANY):
        return "none"
    x1, y1, x2, y2 = case["boxes"][target]
    return f"click {(x1 + x2) / 2 / 1280 * 1000:.0f},{(y1 + y2) / 2 / 720 * 1000:.0f}"


def method(backend: str, url: str, model: str, fake: FakeChat | None, holder: dict, patience: float | None = PATIENCE, cascade: dict | None = None) -> dict:
    if backend == "cascade":
        assert cascade
        build = lambda config: (cascade_from(cascade, 0.25, patience), executor_prompt(cascade.get("lines", 4)))
    elif backend == "scripted":
        build = lambda config: (GatedTurnBackend(lambda *a: iter([oracle_line(config["case"])]), SilenceWindow(2.5)), TURN_PROMPT)
    elif backend == "fake":
        def build(config):
            holder["case"] = config["case"]
            return qwen_backend(fake.url, model, "draft", 0.25), TURN_PROMPT
    else:
        build = lambda config: (qwen_backend(url, model, "draft", 0.25, "none", 0.0, patience), TURN_PROMPT)
    return {"name": backend, "build": build}


def run_replay(out: Path, backend: str, items: list[str], reps: int, clips_dir: Path, workers: int, patience: float | None = PATIENCE, cascade: dict | None = None) -> None:
    path = out / "replay.jsonl"
    done = {json.loads(line)["id"] for line in path.read_text().splitlines()} if path.exists() else set()
    cases = [c for c in replay_cases(clips_dir, items, reps) if c["id"] not in done]
    holder: dict = {}
    fake = FakeChat(lambda body: oracle_line(holder["case"])) if backend == "fake" else None
    m = method(backend, os.environ.get("SD_OPENAI_URL", "http://127.0.0.1:8000/v1"), os.environ.get("SD_OPENAI_MODEL", "qwen3omni"), fake, holder, patience, cascade)
    lock = threading.Lock()

    def one(case: dict) -> None:
        row = replay.run_one(m, case, {"case": case})
        with lock, path.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        judged = analyze.judge_run(row)
        print(f"s3 replay {case['id']}: {'pass' if judged['correct'] and not judged['early'] else 'fail'}", flush=True)

    try:
        with ThreadPoolExecutor(1 if backend == "fake" else workers) as pool:
            list(pool.map(one, cases))
    finally:
        if fake:
            fake.close()


def run_loop(out: Path, backend: str, items: list[str], reps: int, clips: Path, workers: int, display_base: int, patience: float | None = PATIENCE, cascade: dict | None = None) -> None:
    tasks = [t for item in items if item in LOOP for t in LOOP[item]]
    if not tasks:
        return
    argv = [sys.executable, "-u", "-m", "closed_loop.run", "--workers", str(workers), "--display-base", str(display_base), "--cond", f"s3_{backend}",
            "--out", str(out / "loop"), "--clips", str(clips), "--tasks", ",".join(tasks), "--reps", str(reps), "--backend", backend]
    if backend == "scripted":
        argv += ["--scripted", json.dumps({"latency": 0.3, "jitter": 0.0, "idle": "wait 100"})]
    elif backend == "cascade":
        argv += ["--cascade", json.dumps(cascade), "--turn-seconds", "0.25", "--turn-patience", "off" if patience is None else str(patience)]
    else:
        argv += ["--turn", "draft", "--prompt", "turn", "--turn-seconds", "0.25", "--turn-patience", "off" if patience is None else str(patience)]
    subprocess.run(argv, check=True)


def stand_in_clips_f(directory: Path) -> Path:
    """Tones in place of the Piper clips of explore_f (about 0.07 s per character in English, 0.2 s in Chinese), for a harness check without Piper."""
    directory.mkdir(parents=True, exist_ok=True)
    index = {}
    for k, (text, lang) in enumerate(cast.all_texts().items()):
        seconds = max(0.4, len(text) * (0.07 if lang == "en" else 0.2))
        t = np.arange(int(seconds * 16000)) / 16000
        tone = (0.2 * np.sin(2 * np.pi * (180 + 10 * (k % 7)) * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t))).astype(np.float32)
        name = f"tone{k}.wav"
        with wave.open(str(directory / name), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
            w.writeframes((tone * 32767).astype(np.int16).tobytes())
        index[text] = {"file": name, "seconds": seconds, "lang": lang}
    (directory / "clips.json").write_text(json.dumps(index, ensure_ascii=False))
    return directory


def stand_in_clips(directory: Path) -> Path:
    """Tones for every closed-loop sentence, in the index format of `closed_loop.tts`."""
    from closed_loop.tasks import TASKS

    directory.mkdir(parents=True, exist_ok=True)
    texts = sorted({x for t in TASKS.values() for x in (t.utterance, t.cue) if x})
    tone = (0.2 * np.sin(2 * np.pi * 220 * np.arange(24000) / 16000)).astype(np.float32)
    with wave.open(str(directory / "tone.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes((tone * 32767).astype(np.int16).tobytes())
    (directory / "index.json").write_text(json.dumps({text: "tone.wav" for text in texts}, ensure_ascii=False))
    return directory


def loop_rows(out: Path) -> list[dict]:
    rows = []
    for file in sorted((out / "loop").glob("episodes_*.jsonl")):
        rows += [json.loads(line) for line in file.read_text().splitlines() if line]
    return rows


def judge_loop(item: str, row: dict) -> tuple[bool, float | None, str]:
    """Pass, the first-command delay (s) and a note for one closed-loop episode."""
    acted = [c for c in row["commands"] if c["grade"] in ("correct", "wrong", "late") and c["started"] is not None]
    first = min((c["received"] for c in row["commands"]), default=None)
    if item == "interrupt":
        cue = row.get("cue")
        if cue is None:
            return False, None, "never interrupted: no first click"
        after = [c for c in row["commands"] if c["received"] >= cue["start"]]
        stale = [c for c in acted if c["started"] >= cue["end"] + GRACE and c["grade"] != "correct"]
        delay = min((c["received"] for c in after), default=None)
        return row["success"] and not stale, None if delay is None else delay - cue["end"], f"{len(stale)} old-request commands after the grace"
    delay = None if first is None else first - row["speech_end"]
    if item == "stop":
        if row["done_after_speech_s"] is None:
            return False, delay, "never done"
        done_at = row["speech_end"] + row["done_after_speech_s"]
        extra = [c for c in acted if c["started"] >= done_at]
        return row["success"] and not extra, delay, f"{len(extra)} commands after done"
    return row["success"], delay, ""


def table(out: Path) -> tuple[list[str], dict]:
    replayed = [json.loads(line) for line in (out / "replay.jsonl").read_text().splitlines()] if (out / "replay.jsonl").exists() else []
    episodes = loop_rows(out)
    summary = {}
    lines = ["| # | item | samples | pass | pass rate [95% CI] | first command, median s (n) | how measured |", "|---|---|---|---|---|---|---|"]
    for n, item in enumerate(ITEMS, 1):
        if item in REPLAY:
            rows = [r for r in replayed if r["scenario"] in REPLAY[item]]
            judged = [analyze.judge_run(r) for r in rows]
            passed = [j["correct"] and not j["early"] for j in judged]
            delays = [j["latency"] for j in judged if j["latency"] is not None]
            how = "replay"
        else:
            rows = [r for r in episodes if r["task"] in LOOP[item]]
            judged = [judge_loop(item, r) for r in rows]
            passed = [j[0] for j in judged]
            delays = [j[1] for j in judged if j[1] is not None]
            how = "closed loop"
        k, total = sum(passed), len(passed)
        lo, hi = wilson(k, total)
        median = statistics.median(delays) if delays else None
        summary[item] = {"n": total, "pass": k, "rate": k / total if total else None, "ci": [lo, hi], "first_command_s": median, "delays_n": len(delays)}
        cell = f"{k / total:.0%} [{lo:.0%}, {hi:.0%}]" if total else "-"
        lines.append(f"| {n} | {TITLES[item]} | {total} | {k} | {cell} | {'-' if median is None else f'{median:.2f}'} ({len(delays)}) | {how} |")
    return lines, summary


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("out")
    r.add_argument("--backend", choices=["scripted", "fake", "qwen", "cascade"], default="qwen")
    r.add_argument("--turn-patience", type=parse_patience, default=PATIENCE, help="qwen and cascade: seconds of silence after which a draft the judge holds is released; off: never")
    r.add_argument("--cascade", type=json.loads, help="JSON of cascade_backend options for --backend cascade (chat_url, chat_model, asr_url, ...)")
    r.add_argument("--items", default=",".join(ITEMS))
    r.add_argument("--reps", type=int, default=8, help="replay: cases per scenario and language (as explore_f's --reps)")
    r.add_argument("--loop-reps", type=int, default=3, help="closed loop: repetitions per task")
    r.add_argument("--clips", help="closed-loop clips (python -m closed_loop.tts); tones if omitted, which only the scripted and fake backends accept")
    r.add_argument("--clips-f", help="replay clips (tools/explore_f/make_clips.py); tones if omitted, which only the scripted and fake backends accept")
    r.add_argument("--workers", type=int, default=3)
    r.add_argument("--display-base", type=int, default=230)
    rep = sub.add_parser("report")
    rep.add_argument("out")
    rep.add_argument("--json")
    args = p.parse_args()
    if args.cmd == "report":
        lines, summary = table(Path(args.out))
        print("\n".join(lines))
        if args.json:
            Path(args.json).write_text(json.dumps(summary, indent=1))
        return
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    items = args.items.split(",")
    if args.backend in ("qwen", "cascade") and not (args.clips and args.clips_f):
        raise SystemExit("--backend qwen needs real speech: --clips and --clips-f")
    scratch = Path(tempfile.mkdtemp(prefix="s3_"))
    clips_f = Path(args.clips_f) if args.clips_f else stand_in_clips_f(scratch / "f")
    clips = Path(args.clips) if args.clips else stand_in_clips(scratch / "loop")
    if any(i in REPLAY for i in items):
        run_replay(out, args.backend, items, args.reps, clips_f, args.workers, args.turn_patience, args.cascade)
    run_loop(out, args.backend, items, args.loop_reps, clips, args.workers, args.display_base, args.turn_patience, args.cascade)
    print("\n".join(table(out)[0]))


if __name__ == "__main__":
    main()
