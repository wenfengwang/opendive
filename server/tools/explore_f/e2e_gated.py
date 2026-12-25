"""smoke.py's WebRTC loop with a turn-taking method of methods.py behind the real engine: the simulated client speaks a scenario of scenarios.py.

    python e2e_gated.py REPORT.json METHOD SCENARIO CASE_INDEX [--url URL]

Checks, from the client's side, that commands released from a draft carry the capture time of the frame the draft was started from and that
the client's action gate admits them. `basis_ok` lists, for every committed draft, whether the command's capture time is that of the unit it names.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
import methods
import scenarios
import smoke


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("report")
    parser.add_argument("method")
    parser.add_argument("scenario")
    parser.add_argument("index", type=int)
    parser.add_argument("--url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--clips", default=str(Path.home() / "work/trackF/clips"))
    args = parser.parse_args()
    cases = [c for c in scenarios.build(args.clips) if c["scenario"] == args.scenario]
    case = cases[args.index]
    speech = case["audio"][int(scenarios.LEAD * 16000):int(case["t_end"] * 16000)]
    smoke.scene.speak = lambda text, **kw: speech
    backend, prompt = methods.METHODS[args.method]["build"]({"url": args.url})
    smoke.SYSTEM_PROMPT = prompt
    layout = case["layout"]
    run = argparse.Namespace(width=1280, height=720, layout=layout, target=case["target"], utterance="scripted", voice="en-us", model=None, seed=None,
                             seconds=case["t_end"] + 5.0, lead=2.0, unit_seconds=methods.METHODS[args.method].get("unit", 0.25), interrupt_after=None)
    report = asyncio.run(smoke.run(run, backend=backend))
    ends = {round(t["unit_end"], 3): t["frame_capture_ntp_ms"] for t in report["timings"]}
    basis_ok = []
    drafts = [t for t in report["trace"] if t["kind"] == "draft" and t["outcome"] == "committed"]
    for draft, command in zip(drafts, report["commands"]):
        basis_ok.append(ends.get(round(draft["basis"], 3)) == command["capture_ntp_ms"])
    report["basis_ok"] = basis_ok
    report["case"] = {"id": case["id"], "t_end": case["t_end"], "target": case["target"]}
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    print(json.dumps({k: report[k] for k in ("connect_ms", "first_ready_after_speech_end_ms", "skipped_units", "basis_ok", "case")}, default=str))
    for c in report["commands"]:
        print(c["command_id"], c["command"], f"recv@{c['received_at']:.2f}s", f"frame_age={c['frame_age_ms']:.0f}ms", c["gate"], "hit" if c["hit_target"] else ("miss" if c["hit_target"] is False else ""))


if __name__ == "__main__":
    main()
