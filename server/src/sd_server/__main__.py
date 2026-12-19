import argparse
import ipaddress
import json
import logging
import sys
from functools import partial
from pathlib import Path

from aiohttp import web

from .app import SIGNALING_PATH, create_app
from .engine import EngineConfig
from .ice import parse_ports
from .media import MediaConfig
from .model.prompt import GROUNDED_PROMPT, SYSTEM_PROMPT
from .model.qwen_turn import PATIENCE, STOPS, parse_patience
from .script import default_script


def main() -> None:
    parser = argparse.ArgumentParser(prog="sd_server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--token", help="accept only this bearer token (default: any non-empty token, allowed only on a loopback --host)")
    parser.add_argument("--token-file", type=Path, help="read the bearer token from this file instead")
    parser.add_argument("--public-address", help="IPv4 address clients reach this host at, announced in place of the private one (one-to-one NAT, such as a cloud VM's external IP)")
    parser.add_argument("--udp-ports", type=parse_ports, metavar="FIRST-LAST", help="bind the media (ICE) sockets to these UDP ports, the ones the firewall opens (default: any)")
    parser.add_argument("--max-sessions", type=int, help="refuse new sessions beyond this many open ones (default: none, 1 for minicpm)")
    parser.add_argument("--step-delay", type=float, default=0.5, help="seconds between scripted events")
    parser.add_argument("--record", help="append every sent and received event to this JSONL file")
    parser.add_argument("--audio-rate", type=int, default=16000, help="sample rate of the decoded mono PCM")
    parser.add_argument("--audio-prefetch", type=int, help="complete audio packets the jitter buffer waits for before it releases one (aiortc's default 4, about 60 ms); "
                                                           "fewer hear the end of speech sooner but leave less room for reordered packets")
    parser.add_argument("--media-log", type=float, default=0.0, help="log resolution, fps, bitrate and clock offset every N seconds")
    parser.add_argument("--backend", choices=["script", "minicpm", "native", "qwen", "cascade"], default="script")
    parser.add_argument("--native-checkpoint", type=Path, help="native export directory containing layout.json and adapter/")
    parser.add_argument("--native-layout", choices=["turns", "segments"], default="turns", help="native history layout (default: turns; must match the checkpoint)")
    parser.add_argument("--native-max-output", type=int, default=48, help="native token budget per step including the terminator")
    parser.add_argument("--model", default="openbmb/MiniCPM-o-4_5", help="MiniCPM-o weights directory or Hugging Face id")
    parser.add_argument("--grounder-url", help="grounding server (python -m sd_server.grounding.serve): the model describes targets and the grounder finds them")
    parser.add_argument("--window", choices=["off", "basic", "context"], default="basic", help="MiniCPM-o's sliding window over its context cache")
    parser.add_argument("--lora", help="PEFT adapter directory for the MiniCPM-o language model, merged at load")
    parser.add_argument("--unit-seconds", type=float, help="media time per model step (default 0.2 for native, 1 otherwise)")
    parser.add_argument("--result-frame-wait", type=float, help="seconds command results may wait for a frame captured after they arrived, which then starts a unit at once; "
                                                               "0 feeds them at the next unit boundary with whatever frame there is (default 0.3, 0 for minicpm)")
    parser.add_argument("--track-lead", type=float, help="move clicks with a target that moved between their frame and the newest frames, led by this many seconds "
                                                         "past the newest frame (see engine.EngineConfig.track_lead); default off")
    parser.add_argument("--result-batch-wait", type=float, default=0.0, help="seconds after the newest command result that results also wait for the commands of "
                                                                         "their batch that have not reported yet; default 0 (they do not)")
    parser.add_argument("--chat-url", default="http://127.0.0.1:8000/v1", help="OpenAI-compatible endpoint of the qwen backend, or of the cascade's executor model")
    parser.add_argument("--chat-model", default="qwen3omni")
    parser.add_argument("--turn-policy", choices=["silence", "draft"], default="draft", help="qwen backend: when a request counts as finished")
    parser.add_argument("--stop", choices=STOPS, default="none", help="qwen backend: how the model is made to stop acting once the request is done")
    parser.add_argument("--turn-seconds", type=float, default=0.5, help="qwen backend: seconds of silence before the answer may act")
    parser.add_argument("--turn-patience", type=parse_patience, default=PATIENCE, metavar="SECONDS|off",
                        help=f"qwen backend, draft policy: seconds of silence after which an answer the completeness judge holds as unfinished is released anyway (default {PATIENCE}); "
                             "off holds it until the user speaks again or the turn is given up after 8 s")
    parser.add_argument("--asr-url", default="http://127.0.0.1:30001/v1", help="cascade backend: OpenAI-compatible transcription endpoint (Qwen3-ASR)")
    parser.add_argument("--asr-model", default="Qwen/Qwen3-ASR-1.7B")
    parser.add_argument("--asr-language", help="cascade backend: force the recognition language, such as English or Chinese (default: detect)")
    parser.add_argument("--screen-words", choices=["off", "ocr"], default="off", help="cascade backend: replace sound-alikes of on-screen labels in the transcript (ocr reads the screen; needs the screen-words extra)")
    parser.add_argument("--chat-extra", type=json.loads, help='cascade backend: JSON merged into every chat request (default {"chat_template_kwargs": {"enable_thinking": false}})')
    parser.add_argument("--exec-lines", type=int, default=4, help="cascade backend: most command lines per executor call")
    parser.add_argument("--judge", choices=["text", "audio", "off"], default="text", help="cascade backend: completeness judge on the transcript, on the audio, or none")
    parser.add_argument("--judge-url", help="cascade backend, --judge audio: endpoint of the audio model (default --chat-url)")
    parser.add_argument("--judge-model", help="cascade backend, --judge audio: its model name (default --chat-model)")
    parser.add_argument("--reflex", choices=["on", "off"], default="on", help="cascade backend: run fixed phrases (scroll, enter, copy, open an app) without the model")
    parser.add_argument("--reflex-rules", help="cascade backend: rule table to use instead of cascade/reflex_rules.json")
    parser.add_argument("--correction-window", type=float, help="cascade backend: seconds after the speech ends during which clicks, keys and typing wait "
                                                                "(a click's target is shown with a move at once) and new speech corrects the request; default off")
    parser.add_argument("--rejoin-window", type=float, help="cascade backend: seconds after the speech ends during which new speech joins a request that did nothing "
                                                            "(nothing but say, move, wait or none) and both are heard as one; default off")
    parser.add_argument("--speculate-at", type=float, help="cascade backend: seconds of silence after which a step starts while its acting lines still wait for --turn-seconds (default: the backend's)")
    parser.add_argument("--trailing-silence", choices=["on", "off"], help="cascade backend: count the quiet end of a loud unit as silence (default: the backend's)")
    parser.add_argument("--early-lines", choices=["on", "off"], help="cascade backend: let a click line out as soon as its coordinates are complete (default: the backend's)")
    parser.add_argument("--addressee", choices=["off", "text"], default="off", help="cascade backend: also ask the executor's server whether the speech was meant "
                                                                                     "for the assistant, and do nothing when it was not; needs a judge")
    parser.add_argument("--exec-guide", choices=["off", "on"], default="off", help="cascade backend: working rules (find what is off screen, wait for a change, "
                                                                                  "drag, clear what covers the target) and the drag and release commands in the executor's prompt")
    parser.add_argument("--settle", type=float, help="cascade backend: hold a follow-up call while this fraction of the screen's pixels still changes "
                                                     "from one unit to the next, for at most four units; default off")
    parser.add_argument("--recall", choices=["off", "on"], default="off", help="cascade backend: every follow-up call repeats the request it continues")
    parser.add_argument("--exec-image", type=int, default=1280, help="cascade backend: longer side in pixels of the frame the executor sees")
    args = parser.parse_args()
    if args.token_file:
        args.token = args.token_file.read_text().strip()
    if args.token is None and not _loopback(args.host):
        parser.error("--host other than loopback needs --token or --token-file")

    if args.backend == "native":
        if args.max_sessions not in (None, 1) or args.audio_rate != 16000:
            parser.error("native requires one session and 16000 Hz audio")
        if args.track_lead is not None or args.grounder_url or args.result_batch_wait or args.result_frame_wait or args.lora:
            parser.error("native uses direct actions, fixed steps and --native-checkpoint only")
        args.max_sessions = 1
    if args.unit_seconds is None:
        args.unit_seconds = 0.2 if args.backend == "native" else 1.0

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
    if args.backend == "native":
        from .native.backend import NativeBackend

        loaded = NativeBackend(args.model, checkpoint=args.native_checkpoint, layout=args.native_layout,
                               step_seconds=args.unit_seconds, max_new_tokens=args.native_max_output)
        backend = lambda: loaded
        engine = loaded.engine_config()
        system_prompt = ""
    else:
        wait = args.result_frame_wait if args.result_frame_wait is not None else 0.0 if args.backend == "minicpm" else 0.3
        engine = EngineConfig(unit_seconds=args.unit_seconds, result_frame_wait=wait,
                              result_batch_wait=args.result_batch_wait, track_lead=args.track_lead)
    if args.backend == "qwen":
        from .model.qwen_turn import SYSTEM_PROMPT as QWEN_PROMPT, qwen_backend

        system_prompt = QWEN_PROMPT
        backend = lambda: qwen_backend(args.chat_url, args.chat_model, args.turn_policy, args.turn_seconds, args.stop, patience=args.turn_patience)
    if args.backend == "cascade":
        from .cascade.backend import cascade_backend
        from .cascade.prompt import executor_prompt

        system_prompt = executor_prompt(args.exec_lines, described=grounder is not None, guide=args.exec_guide == "on")
        speed = {k: v for k, v in {"speculate_at": args.speculate_at,
                                   "trailing_silence": None if args.trailing_silence is None else args.trailing_silence == "on",
                                   "early_lines": None if args.early_lines is None else args.early_lines == "on"}.items() if v is not None}
        backend = lambda: cascade_backend(args.chat_url, args.chat_model, args.asr_url, args.asr_model, asr_language=args.asr_language, extra=args.chat_extra,
            lines=args.exec_lines, judge=args.judge, judge_url=args.judge_url, judge_model=args.judge_model, reflex=args.reflex == "on",
            reflex_rules=args.reflex_rules, seconds=args.turn_seconds, patience=args.turn_patience, correction_window=args.correction_window,
            rejoin_window=args.rejoin_window, addressee=args.addressee, screen_words=args.screen_words, settle=args.settle, recall=args.recall == "on",
            image_longest=args.exec_image, **speed)
    app = create_app(token=args.token, script=partial(default_script, args.step_delay), record=sink,
        media=MediaConfig(audio_sample_rate=args.audio_rate, audio_prefetch=args.audio_prefetch), media_log_interval=args.media_log,
        backend=backend, grounder=grounder, system_prompt=system_prompt, engine=engine,
        max_sessions=args.max_sessions if args.max_sessions is not None else 1 if args.backend == "minicpm" else None,
        public_address=args.public_address, udp_ports=args.udp_ports,
    )
    print(f"listening on http://{args.host}:{args.port}{SIGNALING_PATH}", file=sys.stderr)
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
