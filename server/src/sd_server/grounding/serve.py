"""Serves a grounding model over HTTP for `RemoteGrounder`.

    python -m sd_server.grounding.serve holo MODEL_DIR [--port 8091] [--experts grouped_mm]
"""

import argparse
import sys

from .remote import make_server


def main() -> None:
    parser = argparse.ArgumentParser(prog="sd_server.grounding.serve")
    parser.add_argument("kind", choices=["holo"])
    parser.add_argument("model")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--experts")
    args = parser.parse_args()
    from .holo import HoloGrounder

    server = make_server(HoloGrounder(args.model, experts=args.experts), args.host, args.port)
    print(f"grounder listening on http://{args.host}:{args.port}/locate", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
