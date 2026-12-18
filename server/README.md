# sd-server

A stand-in for the `https://chatgpt.com/realtime/sd` endpoint that the OpenDive macOS client talks to. It implements the wire contract: signaling, a negotiated WebRTC data channel (id 0), and a record of what the client sends back. Commands come either from a scripted sequence or from a streaming model backend (below).

The contract is read from `macos/Sources/OpenDiveCore/Live/` and `macos/Sources/OpenDiveLive/LiveWebRTCSession.swift`. Where the code does not say, `docs/research/skydive-teardown.md` was used and the guess is listed under "Inferred" below.

## Run

```
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/python -m sd_server --port 8080 --token local     # --step-delay, --record events.jsonl
```

Point the macOS client at `http://127.0.0.1:8080/realtime/sd` (`LiveWebRTCConfiguration.signalingURL`) with any bearer token, or the one given by `--token`.

## Backends

Command results wait for a frame captured after they arrived before the backend answers them, at most `--result-frame-wait` seconds (default 0.3, 0 for `minicpm`); that frame starts a unit at once (`docs/plan/x3-lowoverhead.md`).

`--backend` picks what decides the commands. The default `script` replays a fixed sequence for contract tests.

| Backend | Flags | What it is | Needs |
| --- | --- | --- | --- |
| `qwen` (recommended) | `--turn-policy draft --turn-seconds 0.25 --unit-seconds 0.25 --chat-url URL` | Qwen3-Omni-30B-A3B behind vLLM, one request per spoken request with the frame and the speech; a draft starts after 0.25 s of silence and its pointer and keyboard commands are released when a completeness judge says the sentence is finished, or after 2.5 s of silence if the judge calls it unfinished | a running vLLM server, about 68 GB of GPU |
| `qwen` | `--turn-patience SECONDS` | how long a draft the judge calls unfinished is held before it is released anyway (default 2.5, longer than the pauses of up to 2.0 s inside a request that the judge waits out); a request the user really left half-finished is then also answered after 2.5 s; `off` holds the draft until the user speaks again, and after 8 s of silence the request is dropped without an answer | the same |
| `qwen` | `--turn-policy silence --turn-seconds 1.5` | the same model, answering after a fixed silence window (the baseline) | the same |
| `qwen` | `--stop loop` | the same, and a model that repeats its last click is stopped (`model/stop_policy.py`; the other choices are `reminder`, `judge`, `repeat`, `retry`, `confirm`, `strict`); off by default, measured in `docs/research/explore-i-stop.md` | the same |
| `cascade` | `--unit-seconds 0.25 --turn-seconds 0.25 --chat-url URL --chat-model NAME --asr-url URL [--grounder-url URL]` | route B: Qwen3-ASR transcribes, a judge reads the transcript, Qwen3.8-27B with thinking off writes up to four command lines from the transcript and the newest frame, fixed phrases (`--reflex`) skip the model; design in `docs/plan/route-b-cascade.md`, deployment in `tools/cascade/README.md`; not yet run on a GPU | SGLang with Qwen3.8-27B-FP8, a Qwen3-ASR service, about 76 GB together with Holo (estimate) |
| `cascade` | `--correction-window SECONDS` | clicks, keys and typing of a spoken request wait until that long after the speech ended (a click's target is shown with a move at once); speech before then is taken as a correction and heard together with the request; off by default, `docs/plan/x3-correction.md` | the same |
| `minicpm` | `--model DIR` | MiniCPM-o 4.5 deciding and writing coordinates itself; weak clicks | one GPU, 21 GB |
| `minicpm` | `--model DIR --grounder-url URL` | MiniCPM-o writes `click "the blue Submit button"` and a Holo grounder places it | the grounder server (Transformers 5 environment) |
| `minicpm` | `--model DIR --lora ADAPTER [--grounder-url URL]` | MiniCPM-o with the PEFT adapter of `docs/research/explore-e-sft.md`, merged at load: valid command syntax, Chinese, no early action on half sentences, one command per turn for multi-step forms | the adapter directory |

Recommended start:

```
vllm serve Qwen/Qwen3-Omni-30B-A3B-Instruct --served-model-name qwen3omni --dtype bfloat16 --max-model-len 16384 --gpu-memory-utilization 0.70 --max-num-seqs 8 --enable-prefix-caching --limit-mm-per-prompt '{"image":1,"audio":4,"video":0}' --attention-backend TRITON_ATTN --mm-encoder-attn-backend TORCH_SDPA --moe-backend triton
.venv/bin/python -m sd_server --port 8080 --token local --backend qwen --turn-policy draft --turn-seconds 0.25 --unit-seconds 0.25 --chat-url http://127.0.0.1:8000/v1 --chat-model qwen3omni
```

The three vLLM attention and MoE flags are needed on RTX PRO 6000 Blackwell (sm_120) drivers where the default kernels fail. The survey of all routes is `docs/research/sd-endpoint-open-models.md`.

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
- `model/gated_turn.py`, `model/turn_policy.py`, `model/stop_policy.py`, `model/qwen_turn.py`: the turn-based Qwen3-Omni backend with its pluggable policies for when a request is finished (`TurnPolicy`, `docs/research/explore-f-turn.md`) and when the model must stop acting (`StopPolicy`, `docs/research/explore-i-stop.md`).
- `engine.py`: the unit loop. Every `--unit-seconds` of media time it takes `audio.window` and the frame captured for that window, prefills both, streams the backend's text through the parser and emits the commands stamped with that frame's capture time. Command results and `input.text.append` become text for the next unit; `audio_clear` and an `interrupted` result call `interrupt()`, which cancels an open typing or label command. A backend slower than real time skips units (`max_lag_units`) instead of falling behind. Per-unit timings are in `session.engine.timings`.

One loaded model serves one session at a time: the context cache of the language model lives in the duplex wrapper, but the audio encoder cache and the streaming processor live in the loaded model. With `--backend minicpm` the server answers a second concurrent session with `503 server_busy`. `--window basic|off|context` selects MiniCPM-o's own sliding window over its context cache (default `basic`: the oldest units are dropped once the cache passes 8000 tokens, down to 6000; `off` degrades within minutes, see `docs/research/minicpm-o-step5.md`).

## Grounding

MiniCPM-o sees 448 px frames and cannot place clicks. With `--grounder-url`, the prompt (`GROUNDED_PROMPT`) tells it to write `click "the blue Submit button"` instead of coordinates, and a separate grounding model finds the described element on the full-resolution frame of the unit that wrote the command. The command carries that frame's capture time.

- `grounding/base.py`: `Grounder.locate(image, target) -> Located(x, y) | None`, pixels of the image it is given. `grounding/fake.py` answers from a table for tests.
- `grounding/holo.py`: Holo-3.1 and Holo4 (`Hcompany/*`, Apache-2.0) through Transformers 5: H Company's localization prompt, `smart_resize`, JSON `{"x","y"}` on a 0..1000 grid, thinking off.
- `grounding/remote.py`, `grounding/serve.py`: the grounder as an HTTP service, because the Holo models need Transformers 5 and MiniCPM-o needs 4.51 and cannot share a process.
- `engine.py`: updates leave through one ordered outbox. A `ground` update waits while the grounder runs, the model keeps listening, later commands wait behind it, and an interrupt drops everything the old generation still held. A description the grounder cannot find sends nothing and is reported to the model as a failed command.

```
python -m sd_server.grounding.serve holo /path/to/Holo-3.1-4B --port 8091        # Transformers 5 environment
python -m sd_server --backend minicpm --model DIR --grounder-url http://127.0.0.1:8091
```

Tools for the GPU machine: `tools/ground_cases.py` and `tools/ground_eval.py` score a grounder offline; `tools/e2e_bench.py` and `tools/e2e_summary.py` repeat smoke cases with and without the grounder; `tools/scenario.py` runs interrupts, long sessions, multi-step forms and two sessions at once; `tools/tts_clips.py` makes speech clips; `tools/prompt_probe.py` tries prompts without WebRTC. Results: `docs/research/minicpm-o-step5.md`.

```
.venv/bin/python -m pytest                                  # no GPU needed, uses the fake backend
SD_MINICPM_MODEL=/path/to/MiniCPM-o-4_5 SD_HOLO_MODEL=/path/to/Holo-3.1-4B SD_GROUNDER_URL=http://127.0.0.1:8091 .venv/bin/python -m pytest -m gpu   # Holo needs its own environment, see Grounding
python tools/smoke.py MODEL_DIR report.json --utterance "Please click the blue Submit button."   # GPU
python tools/probe.py MODEL_DIR "Please click the blue Submit button."                            # GPU, no WebRTC
python tools/duplex_bench.py MODEL_DIR VIDEO out.jsonl                                           # model card example, timings
```

Measurements and failure modes: `docs/research/minicpm-o-step4.md`, `docs/research/minicpm-o-step5.md`.

## Closed-loop desktop evaluation

`tools/closed_loop/` runs spoken tasks on a virtual 1280x720 Linux desktop (Chromium pages, Mousepad, PCManFM) through the real WebRTC path: the screen goes out as 15 fps video, Piper speech as audio, the engine and a `TurnBackend` decide commands, and a client applies them with xdotool, answers them and drops stale ones. Success comes from the application's own state; each command is graded correct, wrong, late or missed. `suite.sh` lists every run, `python -m closed_loop.report` prints the tables, `tests/test_closed_loop.py` covers the executor, gate, grading and tasks without a desktop (`-m desktop` for a real one). Method and results: `docs/research/explore-h-closed-loop.md`.

## Scorecard (S1, S2, S3)

`tools/bench/` measures the three scorecard metrics of `docs/plan/sota-plan.md` on the closed-loop desktop. `--backend` (or `--driver`) is `qwen` for the default approach against `SD_OPENAI_URL`, `scripted` for a policy that reads the application state (the harness's own floor), and `fake` for the qwen code path against a stand-in chat endpoint (`bench/fake_vllm.py`).

```
python -m bench.s1 --driver direct|scripted|fake|qwen --out DIR [--duration 60 --size 64 --max-live 1 ...]   # click-reaction test
python -m bench.s1_report DIR
python -m closed_loop.run --tasks s2 ...                                                                    # 45 task types x 2 languages
python -m bench.s3 run DIR --backend qwen --clips CLIPS --clips-f CLIPS_F && python -m bench.s3 report DIR   # six behaviour items
python -m bench.run_scorecard DIR --backend scripted [--full] [--scoreboard ../docs/plan/SCOREBOARD.md]        # all three, one SCOREBOARD row
```

`tests/test_bench.py` runs without a desktop; `tests/test_bench_desktop.py` (`-m desktop`) runs the S1 drivers and new task types on Xvfb. Methods and limits: `docs/plan/bench-s1.md`, `docs/plan/bench-s2-osworld.md`, `docs/plan/bench-s3.md`.
