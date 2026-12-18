"""Closed-loop episodes with the cascade backend: `closed_loop.worker` with the backend and the system prompt replaced.

    PYTHONPATH=tools:src python -m cascade.worker --chat-url URL --chat-model NAME --asr-url URL [cascade options] WORKER_OPTIONS
    PYTHONPATH=tools:src python -m cascade.worker --workers 3 --display-base 100 [the same]     # one worker per desktop, sharded

Every option `closed_loop.worker` knows is passed through (`--cond`, `--out`, `--clips`, `--tasks`, `--reps`, `--turn-seconds`,
`--turn-patience`, `--gate`, ...); `--backend`, `--turn`, `--stop`, `--prompt`, `--freeze` and `--reminder` have no effect or are refused.
The trace rows of every episode hold the cascade's step records.
"""

import argparse
import json
import subprocess
import sys

from closed_loop import session, worker

from sd_server.cascade.backend import cascade_backend
from sd_server.cascade.prompt import executor_prompt


def options() -> tuple[argparse.Namespace, list[str]]:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--display-base", type=int, default=100)
    p.add_argument("--chat-url", default="http://127.0.0.1:30000/v1")
    p.add_argument("--chat-model", default="qwen3.8")
    p.add_argument("--chat-extra", type=json.loads)
    p.add_argument("--asr-url", default="http://127.0.0.1:30001/v1")
    p.add_argument("--asr-model", default="Qwen/Qwen3-ASR-1.7B")
    p.add_argument("--asr-language")
    p.add_argument("--asr-pre-roll", type=float, default=0.0)
    p.add_argument("--screen-words", choices=["off", "ocr"], default="off")
    p.add_argument("--exec-lines", type=int, default=4)
    p.add_argument("--judge", choices=["text", "audio", "off"], default="text")
    p.add_argument("--judge-url")
    p.add_argument("--judge-model")
    p.add_argument("--reflex", choices=["on", "off"], default="on")
    p.add_argument("--reflex-rules")
    return p.parse_known_args()


def main() -> None:
    args, rest = options()
    if "--freeze" in rest or "--reminder" in rest:
        sys.exit("the cascade backend does not support --freeze or --reminder")
    if args.workers > 1:
        procs = [subprocess.Popen([sys.executable, "-u", "-m", "cascade.worker", *sys.argv[1:], "--workers", "1",
                                   "--display", str(args.display_base + i), "--shard", str(i), "--shards", str(args.workers)])
                 for i in range(args.workers)]
        sys.exit(max(proc.wait() for proc in procs))

    def make_backend(kind: str, **given: object):
        return cascade_backend(args.chat_url, args.chat_model, args.asr_url, args.asr_model, asr_language=args.asr_language, extra=args.chat_extra,
                               lines=args.exec_lines, judge=args.judge, judge_url=args.judge_url, judge_model=args.judge_model, reflex=args.reflex == "on",
                               reflex_rules=args.reflex_rules, seconds=given["turn_seconds"], patience=given["turn_patience"],
                               asr_pre_roll=args.asr_pre_roll, screen_words=args.screen_words)

    session.make_backend = make_backend
    session.prompt_text = lambda name: executor_prompt(args.exec_lines)
    sys.argv = [sys.argv[0], *rest]
    worker.main()


if __name__ == "__main__":
    main()
