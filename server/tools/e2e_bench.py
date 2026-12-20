"""Runs smoke cases several times in one process (models loaded once) and writes one report per run.

    python e2e_bench.py MODEL_DIR OUT_DIR --mode direct|grounded [--grounder-url URL] [--lora DIR] [--reps 5] [--cases submit,cancel,ok720,ok1080]
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import smoke

CASES = {
    "submit": dict(utterance="Please click the blue Submit button.", layout="default", target="Submit", width=1280, height=720),
    "cancel": dict(utterance="Please click the gray Cancel button.", layout="default", target="Cancel", width=1280, height=720),
    "ok720": dict(utterance="Please click the blue OK button.", layout="small", target="OK", width=1280, height=720),
    "ok1080": dict(utterance="Please click the blue OK button.", layout="small", target="OK", width=1920, height=1080),
    "help720": dict(utterance="Please click the gray Help button.", layout="small", target="Help", width=1280, height=720),
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("out")
    parser.add_argument("--mode", choices=["direct", "grounded"], required=True)
    parser.add_argument("--grounder-url")
    parser.add_argument("--lora", help="PEFT adapter directory merged into the MiniCPM language model")
    parser.add_argument("--reps", type=int, default=5)
    parser.add_argument("--rep-offset", type=int, default=0, help="first repetition number, for resuming or interleaving runs")
    parser.add_argument("--cases", default=",".join(CASES))
    parser.add_argument("--no-jitter", action="store_true", help="keep the button positions of the step 4 smoke runs")
    parser.add_argument("--seconds", type=float, default=14)
    parser.add_argument("--lead", type=float, default=1.0)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    from sd_server.model.minicpm import MiniCPMBackend

    backend = MiniCPMBackend(args.model, lora=args.lora)
    grounder = None
    if args.mode == "grounded":
        from sd_server.grounding.remote import RemoteGrounder

        grounder = RemoteGrounder(args.grounder_url)
    for name in args.cases.split(","):
        for rep in range(args.rep_offset, args.rep_offset + args.reps):
            path = out / f"{args.mode}-{name}-{rep}.json"
            if path.exists():
                continue
            run_args = argparse.Namespace(
                model=args.model, seconds=args.seconds, lead=args.lead, unit_seconds=1.0, voice="en-us",
                interrupt_after=None, seed=None if args.no_jitter else rep, **CASES[name],
            )
            report = asyncio.run(smoke.run(run_args, backend=backend, grounder=grounder))
            path.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
            clicks = [c for c in report["commands"] if c["command"]["type"] == "computer.click"]
            print(name, rep, "clicks", [(c["command"]["at"], c["hit_target"]) for c in clicks], "first_ready_ms", report["first_ready_after_speech_end_ms"], flush=True)


if __name__ == "__main__":
    main()
