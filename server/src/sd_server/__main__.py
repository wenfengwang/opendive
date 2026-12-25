import argparse
import ipaddress
import logging
import sys
from pathlib import Path

from aiohttp import web

from .app import SIGNALING_PATH, create_app
from .ice import parse_ports
from .media import MediaConfig


def main() -> None:
    parser = argparse.ArgumentParser(prog="sd_server", allow_abbrev=False, description="Test signaling and media with a client. There is no model, and no commands are sent.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--token", help="accept only this bearer token (default: any non-empty token, allowed only on a loopback --host)")
    parser.add_argument("--token-file", type=Path, help="read the bearer token from this file instead")
    parser.add_argument("--public-address", help="IPv4 address clients reach this host at, announced in place of the private one (one-to-one NAT, such as a cloud VM's external IP)")
    parser.add_argument("--udp-ports", type=parse_ports, metavar="FIRST-LAST", help="bind the media (ICE) sockets to these UDP ports, the ones the firewall opens (default: any)")
    parser.add_argument("--max-sessions", type=int, help="maximum concurrent sessions")
    parser.add_argument("--record", help="append every sent and received event to this JSONL file")
    parser.add_argument("--audio-rate", type=int, default=16000, help="sample rate of the decoded mono PCM")
    parser.add_argument("--audio-prefetch", type=int, help="complete audio packets the jitter buffer waits for before it releases one (aiortc's default 4, about 60 ms); "
                                                           "fewer hear the end of speech sooner but leave less room for reordered packets")
    parser.add_argument("--media-log", type=float, default=0.0, help="log resolution, fps, bitrate and clock offset every N seconds")
    args = parser.parse_args()
    if args.token_file:
        args.token = args.token_file.read_text().strip()
    local = _loopback(args.host) and args.public_address is None
    if not local and not args.token:
        parser.error("--host other than loopback or --public-address needs --token or --token-file")

    logging.basicConfig(level=logging.INFO)
    sink = None
    if args.record:
        file = open(args.record, "a", buffering=1, encoding="utf-8")
        sink = lambda line: print(line, file=file)
    app = create_app(token=args.token, script=list, record=sink,
        media=MediaConfig(audio_sample_rate=args.audio_rate, audio_prefetch=args.audio_prefetch), media_log_interval=args.media_log,
        public_address=args.public_address, udp_ports=args.udp_ports, max_sessions=args.max_sessions,
    )
    print(f"protocol test (no model, no commands): listening on http://{args.host}:{args.port}{SIGNALING_PATH}", file=sys.stderr)
    web.run_app(app, host=args.host, port=args.port, print=None)


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


if __name__ == "__main__":
    main()
