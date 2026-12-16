import argparse
import logging
import sys
from functools import partial

from aiohttp import web

from .app import SIGNALING_PATH, create_app
from .engine import EngineConfig
from .media import MediaConfig
from .look import LookConfig
from .model.prompt import LOOK_PROMPT, REFINE_PROMPT, SYSTEM_PROMPT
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
    parser.add_argument("--backend", choices=["script", "minicpm"], default="script")
    parser.add_argument("--model", default="openbmb/MiniCPM-o-4_5", help="MiniCPM-o weights directory or Hugging Face id")
    parser.add_argument("--unit-seconds", type=float, default=1.0, help="media time per model step")
    parser.add_argument("--look-side", type=int, default=0, help="crop side in pixels; turns the look action on")
    parser.add_argument("--look-mode", choices=["refine", "explicit"], default="refine", help="refine: the first click becomes the look; explicit: the model writes `look X,Y`")
    parser.add_argument("--look-replay", type=int, default=3, help="units of the user's speech played again with a crop (0 = none)")
    args = parser.parse_args()
    look = LookConfig(side=args.look_side, refine=args.look_mode == "refine", replay_units=args.look_replay) if args.look_side else None
    prompt = SYSTEM_PROMPT if look is None else REFINE_PROMPT if look.refine else LOOK_PROMPT

    logging.basicConfig(level=logging.INFO)
    sink = None
    if args.record:
        file = open(args.record, "a", buffering=1, encoding="utf-8")
        sink = lambda line: print(line, file=file)
    backend = None
    if args.backend == "minicpm":
        from .model.minicpm import MiniCPMBackend

        loaded = MiniCPMBackend(args.model)
        backend = lambda: loaded
    app = create_app(token=args.token, script=partial(default_script, args.step_delay), record=sink,
        media=MediaConfig(audio_sample_rate=args.audio_rate), media_log_interval=args.media_log,
        backend=backend, system_prompt=prompt, engine=EngineConfig(unit_seconds=args.unit_seconds, look=look),
    )
    print(f"listening on http://{args.host}:{args.port}{SIGNALING_PATH}", file=sys.stderr)
    web.run_app(app, host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
