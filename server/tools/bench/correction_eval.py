"""Corrections and pauses replayed against the cascade backend with stand-in models, to compare ways of letting a correction in
without a GPU. The cases are S3's replay cases (`pause`, `correction`) plus explore-f's `full` requests, which price the waiting.

    python -m bench.correction_eval run OUT [--clips-f DIR] [--reps 8] [--methods base,hold1.25,window1.25] [--workers 8] [--unit 0.25]
    python -m bench.correction_eval report OUT

The stand-ins: speech recognition returns the text of every segment of the case that overlaps the stretch of the case's
audio the utterance holds by at least 0.1 s (40 ms); the text judge (230 ms) calls the first half of a paused request unfinished and anything else complete; the executor
(300 ms to its line) clicks the button the transcript asks for last: the corrected one once the correction is heard, the
named one for a whole request, nothing for half a request. They model when each part of the speech can be known, not
how well a model understands it.

Methods: `base` is the default gate (draft after 0.25 s of silence, judge, commit after 0.25 s); `holdS` commits only after S
seconds of silence; `windowS` commits like `base` but holds clicks, keys and typing until S seconds after the speech ended
(their target shown with a move at once) and takes speech before then as a correction (`correction_window`).
"""

import argparse
import json
import statistics
import sys
import threading
import time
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
from sd_server.cascade.backend import CascadeBackend
from sd_server.cascade.executor import Executor
from sd_server.cascade.asr import Buffered
from sd_server.cascade.calls import Cancelled, Token
from sd_server.cascade.fake import FakeOpenAI
from sd_server.cascade.judge import TextJudge
from sd_server.cascade.prompt import TEXT_JUDGE_PROMPT, executor_prompt
from sd_server.model.turn_policy import DraftGate

from .s3 import stand_in_clips_f

SCENARIOS = {"full": ["full"], "pause": ["pause03", "pause06", "pause10", "pause20"], "correction": ["correction"]}
ASR_SECONDS, JUDGE_SECONDS, EXECUTOR_SECONDS = 0.04, 0.23, 0.30
HEARD_AFTER = 0.1


def segments(case: dict, seconds: dict[str, float]) -> list[tuple[float, str, str | None]]:
    """(onset after the first word, text, button it asks for) of each spoken segment of a case."""
    lang, name = case["lang"], case["scenario"]
    if name == "full":
        return [(0.0, cast.full(lang, case["target"]), case["target"])]
    if name == "correction":
        first = cast.OTHER[case["target"]]
        gap = float(case["detail"].split()[-1])
        said = cast.full(lang, first)
        return [(0.0, said, first), (seconds[said] + gap, cast.correction(lang, first), case["target"])]
    a, b = cast.split(lang, case["target"])
    return [(0.0, a, None), (seconds[a] + scenarios.GAPS[name], b, case["target"])]


class Locating:
    """Speech recognition for one replayed case. The replay feeds unit `u` (media time `u * unit` to `(u + 1) * unit`) right
    after `(u + 1) * unit` seconds of wall time, so an utterance knows from the wall clock which stretch of the case it holds;
    its text is that of the segments heard in it, from its first to its last unit with speech."""

    def __init__(self, case: dict, parts: list, seconds: dict[str, float], unit: float):
        self.unit, self.started = unit, time.perf_counter()
        audio = case["audio"]
        first = np.flatnonzero(np.abs(audio) > 0.005)[0] / scenarios.RATE
        self.onsets = [(first + onset, first + onset + seconds[text], text) for onset, text, _ in parts]

    def open(self) -> "Located":
        return Located(self)


class Located(Buffered):
    def __init__(self, owner: Locating):
        super().__init__(self.transcribe)
        self.owner = owner
        self.span: list[float] = []

    def feed(self, audio: np.ndarray, speech: bool) -> None:
        if speech:
            end = round((time.perf_counter() - self.owner.started) / self.owner.unit) * self.owner.unit
            self.span = [self.span[0] if self.span else end - len(audio) / scenarios.RATE, end]
        super().feed(audio, speech)

    def transcribe(self, audio: np.ndarray, token: Token) -> str:
        done = threading.Event()
        unbind = token.bind(done.set)
        done.wait(ASR_SECONDS)
        unbind()
        if token.cancelled:
            raise Cancelled(token.reason)
        start, end = self.span or (0.0, 0.0)
        return " ".join(text for onset, until, text in self.owner.onsets if onset <= end - HEARD_AFTER and until >= start + HEARD_AFTER)


def stand_ins(case: dict, seconds: dict[str, float], unit: float) -> tuple[FakeOpenAI, Locating]:
    parts = segments(case, seconds)

    def chat(body: dict) -> list:
        said = body["messages"][-1]["content"]
        said = said if isinstance(said, str) else said[-1]["text"]
        known = [p for p in parts if p[1] in said]
        if body["messages"][0]["content"] == TEXT_JUDGE_PROMPT:
            return [JUDGE_SECONDS, "complete" if known and known[-1][2] is not None else "unfinished"]
        if not known or known[-1][2] is None:
            return [EXECUTOR_SECONDS, "none"]
        x1, y1, x2, y2 = case["boxes"][known[-1][2]]
        return [EXECUTOR_SECONDS, f"click {(x1 + x2) / 2 / 1280 * 1000:.0f},{(y1 + y2) / 2 / 720 * 1000:.0f}\n"]

    return FakeOpenAI(chat), Locating(case, parts, seconds, unit)


def parse_method(name: str) -> dict:
    if name == "base":
        return {"release": 0.25, "window": None}
    if name.startswith("hold"):
        return {"release": float(name[4:]), "window": None}
    if name.startswith("window"):
        return {"release": 0.25, "window": float(name[6:])}
    raise ValueError(name)


def method(name: str, seconds: dict[str, float], unit: float) -> dict:
    options = parse_method(name)

    def build(config: dict):
        server, asr = stand_ins(config["case"], seconds, unit)
        config["server"] = server
        backend = CascadeBackend(asr, Executor(server.url, "fake"), DraftGate(0.25, options["release"], use_judge=True, patience=2.5),
                                 judge=TextJudge(server.url, "fake"), correction_window=options["window"])
        return backend, executor_prompt(4)

    return {"name": name, "build": build, "unit": unit}


def run(out: Path, names: list[str], reps: int, clips_dir: Path, workers: int, unit: float, items: list[str] = list(SCENARIOS)) -> None:
    index = json.loads((clips_dir / "clips.json").read_text())
    seconds = {text: entry["seconds"] for text, entry in index.items()}
    wanted = {s for item in items for s in SCENARIOS[item]}
    cases = [c for c in scenarios.build(clips_dir, reps) if c["scenario"] in wanted]
    path = out / "replay.jsonl"
    done = {(r["method"], r["id"]) for r in map(json.loads, path.read_text().splitlines())} if path.exists() else set()
    lock = threading.Lock()

    def one(job: tuple[str, dict]) -> None:
        name, case = job
        config = {"case": case}
        try:
            row = replay.run_one(method(name, seconds, unit), case, config)
        finally:
            if "server" in config:
                config["server"].close()
        with lock, path.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    jobs = [(name, case) for name in names for case in cases if (name, case["id"]) not in done]
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, jobs))


def summary(out: Path) -> dict:
    rows = [json.loads(line) for line in (out / "replay.jsonl").read_text().splitlines()]
    table: dict = {}
    for name in dict.fromkeys(r["method"] for r in rows):
        mine = [r for r in rows if r["method"] == name]
        entry = {}
        for item, group in SCENARIOS.items():
            judged = [analyze.judge_run(r) for r in mine if r["scenario"] in group]
            passed = sum(j["correct"] and not j["early"] for j in judged)
            clicks = [j["latency"] for j in judged if j["latency"] is not None]
            visible = [j["first_visible"] for j in judged if j["correct"] and j["first_visible"] is not None and j["first_visible"] >= 0]
            entry[item] = {"n": len(judged), "pass": passed, "ci": wilson(passed, len(judged)) if judged else None,
                           "click_p50": statistics.median(clicks) if clicks else None, "click_p90": sorted(clicks)[int(0.9 * len(clicks))] if clicks else None,
                           "visible_p50": statistics.median(visible) if visible else None}
        table[name] = entry
    return table


def report(out: Path) -> list[str]:
    lines = ["| method | full: pass | full: first click p50 / p90 s | full: first visible p50 s | pause: pass | correction: pass | correction: click after the correction p50 s |",
             "|---|---|---|---|---|---|---|"]
    for name, entry in summary(out).items():
        cell = lambda item: f"{entry[item]['pass']}/{entry[item]['n']} [{entry[item]['ci'][0]:.0%}, {entry[item]['ci'][1]:.0%}]" if entry[item]["n"] else "-"
        num = lambda value: "-" if value is None else f"{value:.2f}"
        full = entry["full"]
        lines.append(f"| {name} | {cell('full')} | {num(full['click_p50'])} / {num(full['click_p90'])} | {num(full['visible_p50'])} | {cell('pause')} | {cell('correction')} | "
                     f"{num(entry['correction']['click_p50'])} |")
    return lines


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("out")
    r.add_argument("--clips-f", help="replay clips (tools/explore_f/make_clips.py); tones of the same lengths if omitted")
    r.add_argument("--reps", type=int, default=8)
    r.add_argument("--methods", default="base,hold0.75,hold1.25,window0.75,window1.0,window1.25")
    r.add_argument("--workers", type=int, default=8)
    r.add_argument("--unit", type=float, default=0.25)
    rep = sub.add_parser("report")
    rep.add_argument("out")
    args = p.parse_args()
    out = Path(args.out)
    if args.cmd == "run":
        out.mkdir(parents=True, exist_ok=True)
        clips = Path(args.clips_f) if args.clips_f else stand_in_clips_f(out / "tones")
        run(out, args.methods.split(","), args.reps, clips, args.workers, args.unit)
    print("\n".join(report(out)))


if __name__ == "__main__":
    main()
