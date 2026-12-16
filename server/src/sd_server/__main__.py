import argparse
import logging
import sys
from functools import partial

from aiohttp import web

from .app import SIGNALING_PATH, create_app
from .script import default_script


def main() -> None:
    parser = argparse.ArgumentParser(prog="sd_server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--token", help="accept only this bearer token (default: any non-empty token)")
    parser.add_argument("--step-delay", type=float, default=0.5, help="seconds between scripted events")
    parser.add_argument("--record", help="append every sent and received event to this JSONL file")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    sink = None
    if args.record:
        file = open(args.record, "a", buffering=1, encoding="utf-8")
        sink = lambda line: print(line, file=file)
    app = create_app(token=args.token, script=partial(default_script, args.step_delay), record=sink)
    print(f"listening on http://{args.host}:{args.port}{SIGNALING_PATH}", file=sys.stderr)
    web.run_app(app, host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
