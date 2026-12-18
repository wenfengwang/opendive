import argparse
import logging
import sys
from functools import partial

from aiohttp import web

from .app import SIGNALING_PATH, create_app
from .engine import EngineConfig
from .media import MediaConfig
from .model.prompt import GROUNDED_PROMPT, SYSTEM_PROMPT
from .model.qwen_turn import PATIENCE, STOPS, parse_patience
from .script import default_script


def main() -> None:
    parser = argparse.ArgumentParser(prog="sd_server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--token", help="accept only this bearer token (default: any non-empty token)")
    parser.add_argument("--step-delay", type=float, default=0.5, help="seconds between scripted events")
    parser.add_argument("--record", help="append every sent and received event to this JSONL file")
    parser.add_argument("--audio-rate", type=int, default=16000, help="sample rate of the decoded mono PCM")
    parser.add_argument("--media-log", type=float, default=0.0, help="log resolution, fps, bitrate and clock offset every N seconds")
    parser.add_argument("--backend", choices=["script", "minicpm", "qwen"], default="script")
    parser.add_argument("--model", default="openbmb/MiniCPM-o-4_5", help="MiniCPM-o weights directory or Hugging Face id")
    parser.add_argument("--grounder-url", help="grounding server (python -m sd_server.grounding.serve): the model describes targets and the grounder finds them")
    parser.add_argument("--window", choices=["off", "basic", "context"], default="basic", help="MiniCPM-o's sliding window over its context cache")
    parser.add_argument("--lora", help="PEFT adapter directory for the MiniCPM-o language model, merged at load")
    parser.add_argument("--unit-seconds", type=float, default=1.0, help="media time per model step")
    parser.add_argument("--chat-url", default="http://127.0.0.1:8000/v1", help="OpenAI-compatible endpoint of the qwen backend")
    parser.add_argument("--chat-model", default="qwen3omni")
    parser.add_argument("--turn-policy", choices=["silence", "draft"], default="draft", help="qwen backend: when a request counts as finished")
    parser.add_argument("--stop", choices=STOPS, default="none", help="qwen backend: how the model is made to stop acting once the request is done")
    parser.add_argument("--turn-seconds", type=float, default=0.5, help="qwen backend: seconds of silence before the answer may act")
    parser.add_argument("--turn-patience", type=parse_patience, default=PATIENCE, metavar="SECONDS|off",
                        help=f"qwen backend, draft policy: seconds of silence after which an answer the completeness judge holds as unfinished is released anyway (default {PATIENCE}); "
                             "off holds it until the user speaks again or the turn is given up after 8 s")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    sink = None
    if args.record:
        file = open(args.record, "a", buffering=1, encoding="utf-8")
        sink = lambda line: print(line, file=file)
    backend = None
    if args.backend == "minicpm":
        from .model.minicpm import MiniCPMBackend

        loaded = MiniCPMBackend(args.model, window=args.window, lora=args.lora)
        backend = lambda: loaded
    grounder = None
    if args.grounder_url:
        from .grounding.remote import RemoteGrounder

        remote = RemoteGrounder(args.grounder_url)
        grounder = lambda: remote
    system_prompt = GROUNDED_PROMPT if grounder else SYSTEM_PROMPT
    if args.backend == "qwen":
        from .model.qwen_turn import SYSTEM_PROMPT as QWEN_PROMPT, qwen_backend

        system_prompt = QWEN_PROMPT
        backend = lambda: qwen_backend(args.chat_url, args.chat_model, args.turn_policy, args.turn_seconds, args.stop, patience=args.turn_patience)
    app = create_app(token=args.token, script=partial(default_script, args.step_delay), record=sink,
        media=MediaConfig(audio_sample_rate=args.audio_rate), media_log_interval=args.media_log,
        backend=backend, grounder=grounder, system_prompt=system_prompt, engine=EngineConfig(unit_seconds=args.unit_seconds),
        max_sessions=1 if args.backend == "minicpm" else None,
    )
    print(f"listening on http://{args.host}:{args.port}{SIGNALING_PATH}", file=sys.stderr)
    web.run_app(app, host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
