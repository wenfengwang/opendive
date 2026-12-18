"""Serves the route A front model over HTTP for `RemoteFront`.

    python -m sd_server.duplex.serve MODEL_DIR [--port 28906] [--max-tokens 40] [--decode sampling|greedy] [--temperature 0.7]
"""

import argparse
import sys

from .front import make_server


def main() -> None:
    parser = argparse.ArgumentParser(prog="sd_server.duplex.serve")
    parser.add_argument("model")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=28906)
    parser.add_argument("--max-tokens", type=int, default=40, help="most tokens the front writes in one unit")
    parser.add_argument("--decode", choices=["sampling", "greedy"], default="sampling")
    parser.add_argument("--temperature", type=float, default=0.7)
    args = parser.parse_args()
    from .omni_front import OmniFront

    front = OmniFront(args.model, max_new_tokens_per_unit=args.max_tokens, decode_mode=args.decode, temperature=args.temperature)
    server = make_server(front, args.host, args.port)
    print(f"front listening on http://{args.host}:{args.port}", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
