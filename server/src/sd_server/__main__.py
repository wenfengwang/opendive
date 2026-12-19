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
    parser = argparse.ArgumentParser(prog="sd_server", allow_abbrev=False, description="Serve one native full-duplex model or test the protocol without a model.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--token", help="accept only this bearer token (default: any non-empty token, allowed only on a loopback --host)")
    parser.add_argument("--token-file", type=Path, help="read the bearer token from this file instead")
    parser.add_argument("--public-address", help="IPv4 address clients reach this host at, announced in place of the private one (one-to-one NAT, such as a cloud VM's external IP)")
    parser.add_argument("--udp-ports", type=parse_ports, metavar="FIRST-LAST", help="bind the media (ICE) sockets to these UDP ports, the ones the firewall opens (default: any)")
    parser.add_argument("--max-sessions", type=int, help="maximum concurrent sessions (native: always one)")
    parser.add_argument("--record", help="append every sent and received event to this JSONL file")
    parser.add_argument("--audio-rate", type=int, default=16000, help="sample rate of the decoded mono PCM (native: 16000)")
    parser.add_argument("--audio-prefetch", type=int, help="complete audio packets the jitter buffer waits for before it releases one (aiortc's default 4, about 60 ms); "
                                                           "fewer hear the end of speech sooner but leave less room for reordered packets")
    parser.add_argument("--media-log", type=float, default=0.0, help="log resolution, fps, bitrate and clock offset every N seconds")
    parser.add_argument("--backend", choices=["native", "protocol"], default="native",
                        help="native (default); protocol tests signaling and media without loading a model or sending commands")
    native = parser.add_argument_group("native full-duplex model")
    native.add_argument("--model", type=_directory, metavar="DIR", help="required trusted local base weights and model code")
    weights = native.add_mutually_exclusive_group()
    weights.add_argument("--native-checkpoint", type=_directory, metavar="DIR", help="trained export containing layout.json and adapter/")
    weights.add_argument("--untrained", action="store_true", help="local diagnostic only: run the base without a trained export; can send commands")
    native.add_argument("--native-layout", choices=["turns", "segments"], help="history layout (default: turns; must match the checkpoint)")
    native.add_argument("--native-max-output", type=int, help="token budget per step including the terminator (default 48)")
    native.add_argument("--unit-seconds", type=float, help="media time per model step (default 0.2)")
    args = parser.parse_args()
    if args.token_file:
        args.token = args.token_file.read_text().strip()
    local = _loopback(args.host) and args.public_address is None
    if not local and not args.token:
        parser.error("--host other than loopback or --public-address needs --token or --token-file")
    if not local and args.untrained:
        parser.error("--untrained is a local diagnostic only")

    logging.basicConfig(level=logging.INFO)
    options = {key: value for key, value in {
        "layout": args.native_layout, "step_seconds": args.unit_seconds, "max_new_tokens": args.native_max_output,
    }.items() if value is not None}
    mode = args.backend
    if mode == "native":
        if args.model is None or not (args.native_checkpoint or args.untrained):
            parser.error("native requires --model DIR and either --native-checkpoint DIR or --untrained; use --backend protocol for a no-command test")
        if args.max_sessions not in (None, 1) or args.audio_rate != 16000:
            parser.error("native requires one session and 16000 Hz audio")
        from .native.backend import NativeBackend

        if args.untrained:
            mode = "untrained native diagnostic (can send commands)"
        loaded = NativeBackend(str(args.model), checkpoint=args.native_checkpoint, **options)
        policy = dict(backend=lambda: loaded, engine=loaded.engine_config(), max_sessions=1)
    else:
        if args.model or args.native_checkpoint or args.untrained or options:
            parser.error("model and step settings require --backend native")
        mode = "protocol test (no model, no commands)"
        policy = dict(max_sessions=args.max_sessions)

    sink = None
    if args.record:
        file = open(args.record, "a", buffering=1, encoding="utf-8")
        sink = lambda line: print(line, file=file)
    app = create_app(token=args.token, script=list, record=sink,
        media=MediaConfig(audio_sample_rate=args.audio_rate, audio_prefetch=args.audio_prefetch), media_log_interval=args.media_log,
        public_address=args.public_address, udp_ports=args.udp_ports, **policy,
    )
    print(f"{mode}: listening on http://{args.host}:{args.port}{SIGNALING_PATH}", file=sys.stderr)
    web.run_app(app, host=args.host, port=args.port, print=None)


def _directory(value: str) -> Path:
    if not value or not Path(value).is_dir():
        raise argparse.ArgumentTypeError("expected an existing local directory")
    return Path(value).resolve()


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


if __name__ == "__main__":
    main()
