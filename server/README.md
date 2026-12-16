# sd-server

A stand-in for the `https://chatgpt.com/realtime/sd` endpoint that the OpenDive macOS client talks to. It implements the wire contract: signaling, a negotiated WebRTC data channel (id 0), and a record of what the client sends back. Commands come either from a scripted sequence or from a streaming model backend (below).

The contract is read from `macos/Sources/OpenDiveCore/Live/` and `macos/Sources/OpenDiveLive/LiveWebRTCSession.swift`. Where the code does not say, `docs/research/skydive-teardown.md` was used and the guess is listed under "Inferred" below.

## Run

```
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/python -m sd_server --port 8080 --token local     # --step-delay, --record events.jsonl
```

Point the macOS client at `http://127.0.0.1:8080/realtime/sd` (`LiveWebRTCConfiguration.signalingURL`) with any bearer token, or the one given by `--token`.

## Check without macOS

```
.venv/bin/python -m pytest                                  # contract tests, about 3 s
.venv/bin/python -m sd_server.simclient --url http://127.0.0.1:8080/realtime/sd   # against a running server
```

`sd_server.simclient` is an aiortc client that makes the same offer as the macOS app (H.264 video, Opus audio, negotiated ordered data channel 0), posts it, answers every ready command with `succeeded` and prints each event.

The tests also read the JSON fixtures out of `macos/Tests/OpenDiveCoreTests/*.swift` and run them, and everything this server emits, through `tests/swift_port.py`, a Python port of `LiveServerEvent.decode`, `LiveComputerCommand.parse` and `LiveDrawCommand.init`. Swift itself is never compiled here, so the port is only as good as its reading of the Swift source.

## Contract

- `POST /realtime/sd`, `Authorization: Bearer <token>` (401 otherwise), `Content-Type: application/json`.
- Body: `transport {type:"webrtc", sdp, dcid:0}` and `session {type:"skydive", computer {platform:"macos", timing {client_action_freshness}}, context?}`. Offer at most 10 MiB, context at most 32768 UTF-8 bytes (413).
- 200 response: `{session:{id}, transport:{type:"webrtc", sdp}}`. Errors: `{error:{message,type,code,param}}`.
- On data channel open the server sends `session.created` with the same `session.id` as the HTTP response, then the script in `script.py`. Every ready command must be answered once with `computer.command.results`; at most 128 may be pending (`limit_exceeded`, session kept).
- Client messages need a unique `event_id`. `input.text.append` is answered with `input.accepted`; bad messages get an `error` carrying `client_event_id`.

Inferred, not confirmed by the client code: HTTP status codes and error codes other than the ones in the Swift tests (`invalid_offer`, `limit_exceeded`, `invalid_event`), requiring an `m=application` section, the `preview` / `ink_preview` payload shapes, no acknowledgement of `computer.command.results`, the `closed` reason strings, and the 64 KiB event cap.

## Media and capture time

`sd_server.media.MediaIngest` (one per session) decodes the client's H.264 and Opus through aiortc/PyAV into a `FrameRing` of the newest `frame_ring` frames (`latest()`, `frame_at(capture_unix)`, `frame.ndarray()` RGB, `frame.image()` PIL) and an `AudioRing` of mono int16 PCM at `--audio-rate` (`window(start_unix, end_unix)`, `read(i, j)`, `since(i)`). Old frames are dropped, nothing waits for a consumer; gaps in RTP time become silence. Threading and loss rules are in the module docstring.

`input_video_capture_ntp_ms` in every command update is the capture time of the frame the command was decided from, on the Mac's clock: the newest frame at send time for the script, the frame prefilled for the command's unit for a model backend. It is resolved from RTCP Sender Reports (RTP timestamp to the sender's NTP time), which aiortc receives but does not expose, so `media.py` taps `RTCRtpReceiver._handle_rtcp_packet` and reads the RTP origin from the receiver's timestamp mapper (private aiortc API, hence `aiortc<1.18`). Before the first Sender Report capture times are estimates from frame arrival and are labelled `estimate` in `session.log.command_frames`; the session waits (bounded by `MediaConfig`) for the first frame and the first report before running the script, and omits the field when no frame ever arrived (Swift reads a missing field as unknown and does not gate on it).

`GET /diagnostics/media` (bearer token) and `--media-log N` report resolution, frame rate, bitrate, audio format, ring fill, and the estimated client-minus-server clock offset.

## Model backend

`--backend minicpm --model DIR` runs MiniCPM-o 4.5 (`openbmb/MiniCPM-o-4_5`, bf16, about 21 GB of GPU memory, speech synthesis off) instead of the script. The pieces:

- `model/backend.py`: `StreamingBackend` (`reset`, `add_text`, `prefill(audio, frame, t)`, `generate()` yielding `Text`, `Listening`, `TurnEnd`, `interrupt`). `model/fake.py` is a scripted backend for tests without a GPU; `model/minicpm.py` is the real one and imports torch only when constructed.
- `model/gander.py`, `model/turn.py`, `model/openai_chat.py`, `model/hf_turn.py`: the other backends tried in `docs/research/explore-d-bases.md`. `GanderBackend` drives the Gander fine-tune of MiniCPM-o through its own runtime; `TurnBackend` puts a turn-based model behind the same interface (voice-activity check, latest frame, short history) with `OpenAIChat` (vLLM) or `HFOmni` (transformers) doing the call. `tools/explore_d/` holds the click-accuracy and behaviour harness.
- `model/commandlang.py`: the line-based command text the prompt (`model/prompt.py`) asks for, and the parser that turns model text of any chunking into `begin`/`delta`/`ready` updates with coordinates scaled from a 0..1000 grid to frame pixels.
- `engine.py`: the unit loop. Every `--unit-seconds` of media time it takes `audio.window` and the frame captured for that window, prefills both, streams the backend's text through the parser and emits the commands stamped with that frame's capture time. Command results and `input.text.append` become text for the next unit; `audio_clear` and an `interrupted` result call `interrupt()`, which cancels an open typing or label command. A backend slower than real time skips units (`max_lag_units`) instead of falling behind. Per-unit timings are in `session.engine.timings`.

One loaded model serves one session at a time.

```
.venv/bin/python -m pytest                                  # no GPU needed, uses the fake backend
SD_MINICPM_MODEL=/path/to/MiniCPM-o-4_5 .venv/bin/python -m pytest -m gpu
python tools/smoke.py MODEL_DIR report.json --utterance "Please click the blue Submit button."   # GPU
python tools/probe.py MODEL_DIR "Please click the blue Submit button."                            # GPU, no WebRTC
python tools/duplex_bench.py MODEL_DIR VIDEO out.jsonl                                           # model card example, timings
```

Measurements and failure modes: `docs/research/minicpm-o-step4.md`.

## Closed-loop desktop evaluation

`tools/closed_loop/` runs spoken tasks on a virtual 1280x720 Linux desktop (Chromium pages, Mousepad, PCManFM) through the real WebRTC path: the screen goes out as 15 fps video, Piper speech as audio, the engine and a `TurnBackend` decide commands, and a client applies them with xdotool, answers them and drops stale ones. Success comes from the application's own state; each command is graded correct, wrong, late or missed. `suite.sh` lists every run, `python -m closed_loop.report` prints the tables, `tests/test_closed_loop.py` covers the executor, gate, grading and tasks without a desktop (`-m desktop` for a real one). Method and results: `docs/research/explore-h-closed-loop.md`.
