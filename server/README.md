# sd-server

`sd_server` serves the OpenDive macOS client over WebRTC. One native full-duplex model receives audio, screen frames and command feedback and decides when to wait, act or reply. The server does not call a separate speech recognizer, judge, executor or target locator. A separate protocol test mode runs without a model and never sends desktop commands.

## Run the native service

From `server/`, use a CUDA environment with the server package, PyTorch, Transformers and PEFT installed. Prepare trusted local base weights and a matching training export containing `layout.json` and `adapter/`. The current [training program](../docs/training.md) writes `format.json` instead, and this server can't load its exports yet. Loading the base executes code from its directory. The deployment script and the server package do not provision these weights or the model runtime.

```sh
python -m sd_server --backend native --model "$MODEL_DIR" --native-checkpoint "$EXPORT_DIR" \
  --token-file "$TOKEN_FILE" --port 8080
```

`native` is the default. Without explicit weights the command exits instead of downloading a model or starting a demo. A missing or incompatible export fails startup. The history layout (`--native-layout turns` or `segments`), step length (`--unit-seconds`, default 0.2) and output budget (`--native-max-output`, default 48) must match the export. The step length is a sampling interval, not a latency guarantee. See [native architecture](../docs/plan/native-arch.md).

The process serves one session at a time with 16 kHz mono audio. It uses the model's fixed-step engine configuration, with no delayed batching, external grounding or click tracking. The model can send real mouse and keyboard commands. Test with a simulator or an isolated desktop before giving a client control of a real one. A running server does not imply that a checkpoint is a capable desktop assistant.

For a local **untrained base diagnostic** only, replace `--native-checkpoint "$EXPORT_DIR"` with `--untrained`. This still loads the model and can send commands. Use a simulated client; do not forward the port. This mode rejects a non-loopback host or `--public-address`.

Point the client at `http://127.0.0.1:8080/realtime/sd` with the configured bearer token. Without `--token` or `--token-file`, any non-empty token is accepted only on loopback without a public address. For HTTPS and UDP on a public host see [deployment](tools/deploy/README.md).

## Test the protocol without a model or a desktop

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/python -m sd_server --backend protocol --token local --port 8080
# In another terminal, from server/:
.venv/bin/python -m sd_server.simclient --url http://127.0.0.1:8080/realtime/sd --token local
```

Expect `session.created`, not a sequence of actions. This tests signaling, media and the data channel. Use `--media-log 5` for media statistics or `--record events.jsonl` for a local log of sent and received events. `sd_server.simclient` offers H.264 video, Opus audio and ordered data channel 0. It acknowledges ready commands as `succeeded` without executing them.

The full scripted command sequence, including clicks and typing, runs between test fixtures only. To exercise it and check the wire format against the Swift fixtures:

```sh
.venv/bin/python -m pytest -q tests/test_session_flow.py::test_scripted_sequence tests/test_golden.py
```

The contract is read from `macos/Sources/OpenDiveCore/Live/` and `macos/Sources/OpenDiveLive/LiveWebRTCSession.swift`. The tests read JSON fixtures from `macos/Tests/OpenDiveCoreTests/*.swift` and use `tests/swift_port.py`, a Python port of `LiveServerEvent.decode`, `LiveComputerCommand.parse` and `LiveDrawCommand.init`, not the compiled Swift client.

## Contract

- `POST /realtime/sd`, `Authorization: Bearer <token>` (401 otherwise), `Content-Type: application/json`.
- Body: `transport {type:"webrtc", sdp, dcid:0}` and `session {type:"skydive", computer {platform:"macos", timing {client_action_freshness}}, context?}`. Offer at most 10 MiB, context at most 32768 UTF-8 bytes (413).
- 200 response: `{session:{id}, transport:{type:"webrtc", sdp}}`. Errors: `{error:{message,type,code,param}}`.
- On data channel open the server sends `session.created` with the same `session.id` as the HTTP response. Every ready command must be answered once with `computer.command.results`; at most 128 may be pending (`limit_exceeded`, session kept).
- Client messages need a unique `event_id`. `input.text.append` is answered with `input.accepted`; bad messages get an `error` carrying `client_event_id`.

Inferred, not confirmed by the client code: HTTP status codes and error codes other than the ones in the Swift tests (`invalid_offer`, `limit_exceeded`, `invalid_event`), requiring an `m=application` section, the `preview` / `ink_preview` payload shapes, no acknowledgement of `computer.command.results`, the `closed` reason strings, and the 64 KiB event cap.

## Media and capture time

`sd_server.media.MediaIngest` (one per session) decodes the client's H.264 and Opus through aiortc/PyAV into a `FrameRing` of the newest `frame_ring` frames (`latest()`, `frame_at(capture_unix)`, `frame.ndarray()` RGB, `frame.image()` PIL) and an `AudioRing` of mono int16 PCM at `--audio-rate` (`window(start_unix, end_unix)`, `read(i, j)`, `since(i)`). Old frames are dropped, nothing waits for a consumer; gaps in RTP time become silence. Threading and loss rules are in the module docstring.

`input_video_capture_ntp_ms` in every command update is the capture time of the frame the command was decided from, on the Mac's clock: the newest frame at send time for the script, the frame prefilled for the command's unit for a model backend. It is resolved from RTCP Sender Reports (RTP timestamp to the sender's NTP time), which aiortc receives but does not expose, so `media.py` taps `RTCRtpReceiver._handle_rtcp_packet` and reads the RTP origin from the receiver's timestamp mapper (private aiortc API, hence `aiortc<1.18`). Before the first Sender Report capture times are estimates from frame arrival and are labelled `estimate` in `session.log.command_frames`; the session waits (bounded by `MediaConfig`) for the first frame and the first report before running the script, and omits the field when no frame ever arrived (Swift reads a missing field as unknown and does not gate on it).

`GET /diagnostics/media` (bearer token) and `--media-log N` report resolution, frame rate, bitrate, audio format, ring fill, and the estimated client-minus-server clock offset.

## Evaluation and historical baselines

For the native model see [isolated desktops](#isolated-desktops) and [tasks for a trained model](#tasks-for-a-trained-model). [Process scoring](tools/process_scoring/README.md) judges how a task was done from the [event log](../docs/design/event-log.md) of an episode: guessing ahead, old values, stopping and more. The other tools here run research baselines, not service configurations. Their backend flags are local to the tools. Run Python modules below with `PYTHONPATH=tools:src` from `server/`.

- [Cascade experiments](tools/cascade/README.md) use `cascade.worker`. The turn-based Qwen baseline uses `closed_loop.worker` or the benchmark drivers.
- `tools/ground_cases.py` and `tools/ground_eval.py` score a grounder offline; `tools/e2e_bench.py` and `tools/e2e_summary.py` repeat smoke cases with and without the grounder; `tools/scenario.py` runs interrupts, long sessions, multi-step forms and two sessions at once; `tools/tts_clips.py` makes speech clips; `tools/prompt_probe.py` tries prompts without WebRTC. Holo grounding needs a separate Transformers 5 environment. Measurements: [MiniCPM step 4](../docs/research/minicpm-o-step4.md), [step 5](../docs/research/minicpm-o-step5.md).

```sh
SD_MINICPM_MODEL=/path/to/MiniCPM-o-4_5 SD_HOLO_MODEL=/path/to/Holo-3.1-4B SD_GROUNDER_URL=http://127.0.0.1:8091 .venv/bin/python -m pytest -m gpu
python tools/smoke.py MODEL_DIR report.json --utterance "Please click the blue Submit button."   # GPU
python tools/probe.py MODEL_DIR "Please click the blue Submit button."                            # GPU, no WebRTC
python tools/duplex_bench.py MODEL_DIR VIDEO out.jsonl                                           # model card example, timings
```

### Isolated desktops

[`tools/desktops/`](tools/desktops/README.md) runs the tasks of `tools/closed_loop/` for the native model. Each task gets a container of its own, the user speaks in real time, and everything that happens goes into one [event log](../docs/design/event-log.md).

### Tasks for a trained model

`tools/native_eval/` lets a model that [training](../docs/training.md) has exported do these tasks. The model hears the user and sees the screen second by second. What it writes goes to the desktop at once, and a task counts as done if the application's own state says so at the end.

The desktops and the model are two processes that talk over a socket file. Loading the base model runs code from its folder, so the model can run in a container without a network.

```sh
# The desktops. This makes the socket file and waits for the model.
python -m native_eval run runs/first/link runs/first/tasks form_send_en shop_add_en --clips CLIPS
# The model, in another terminal. It takes up to 28 GB of GPU memory.
python -m native_eval model "$MODEL_DIR" runs/first/link --checkpoint runs/first/final
```

- `CLIPS` has the user's lines as speech. The [desktops' README](tools/desktops/README.md#run-a-task-with-a-user-who-speaks) shows how to make them.
- Without names, all tasks run. A task ends when the model says so or after `--limit` seconds, 120 by default. The same command goes on after a stop.
- `tasks/` gets a folder for each task with its event log, the screens the model was given and `result.json`.
- A model that falls behind takes the missed seconds one after the other. `behind` in the result is the longest delay in seconds. On a GPU that also does other work it is higher, and the model may fail for that reason alone.
- [`native/stream.py`](src/sd_server/native/stream.py) runs the model. It is the reference for what the model sees and writes, and it isn't built for speed.

### What working in real time costs

`tools/realtime_cost/` gives a model the same 305 tasks in several ways that differ in one thing at a time: `typed-think` (the request is typed and the model may think), `typed`, `spoken` and `live`. In the first three the screen stands still until the model has answered, and the model is asked again after every action. In `live` the user speaks and the clock runs. A model from [training](../docs/training.md) does the tasks as `live-trained`, in the form it has learned.

```sh
# The requests as speech, each in another person's voice.
python -m realtime_cost lines > requests.jsonl
python -m voices.speak requests.jsonl CLIPS
# The desktops. This makes the socket file and waits for the model.
python -m realtime_cost tasks runs/cost/link runs/cost/tasks --clips CLIPS --condition typed-think --condition typed --condition spoken
# The model, in another terminal. For live, both commands run again: --condition live above and --live here.
python -m realtime_cost model "$MODEL_DIR" runs/cost/link
# A trained model.
python -m realtime_cost tasks runs/trained/link runs/trained/tasks --clips CLIPS --condition live-trained
python -m native_eval model "$MODEL_DIR" runs/trained/link --checkpoint runs/first/final
# The scores.
python -m realtime_cost score runs/cost/tasks
```

- [`first_batch.tsv`](tools/realtime_cost/first_batch.tsv) has the tasks in the order they run and the number of actions of the reference solution. A run is over when the model says it has finished, after three times as many actions (at least 6, at most 24), after three answers in a row without an action, or in live after ten seconds without one.
- To use several GPUs, start one pair for each, all with the same folder for the tasks and a socket file of their own. Together they do every run once. A run that was interrupted starts again.
- Compare live runs only if the model kept up: `seconds late` in the scores should stay under one second. That takes a GPU and CPU cores that nothing else uses, and for a trained model one session per GPU.
- The scores come with 95% intervals. What the application's own state is at the end decides, also after a limit. A crash counts as not done.
- `done at some point` also counts runs that had done the task and then went on and spoilt it. The difference to `done` is what a model loses because it doesn't stop.

### Closed-loop desktop evaluation

`tools/closed_loop/` runs spoken tasks on a virtual 1280x720 Linux desktop (Chromium pages, Mousepad, PCManFM) through the real WebRTC path: the screen goes out as 15 fps video, Piper speech as audio, the engine and a `TurnBackend` decide commands, and a client applies them with xdotool, answers them and drops stale ones. Success comes from the application's own state; each command is graded correct, wrong, late or missed. `suite.sh` lists every run, `python -m closed_loop.report` prints the tables, `tests/test_closed_loop.py` covers the executor, gate, grading and tasks without a desktop (`-m desktop` for a real one). Method and results: `docs/research/explore-h-closed-loop.md`.

### Scorecard (S1, S2, S3)

`tools/bench/` measures the three scorecard metrics of `docs/plan/sota-plan.md` on the closed-loop desktop. `--backend` (or `--driver`) is `qwen` for the historical baseline against `SD_OPENAI_URL`, `scripted` for a policy that reads the application state (the harness's own floor), and `fake` for the qwen code path against a stand-in chat endpoint (`bench/fake_vllm.py`).

```
python -m bench.s1 --driver direct|scripted|fake|qwen --out DIR [--duration 60 --size 64 --max-live 1 ...]   # click-reaction test
python -m bench.s1_report DIR
python -m closed_loop.run --tasks s2 ...                                                                    # 45 task types x 2 languages
python -m bench.s3 run DIR --backend qwen --clips CLIPS --clips-f CLIPS_F && python -m bench.s3 report DIR   # six behaviour items
python -m bench.run_scorecard DIR --backend scripted [--full] [--scoreboard ../docs/plan/SCOREBOARD.md]        # all three, one SCOREBOARD row
```

`tests/test_bench.py` runs without a desktop; `tests/test_bench_desktop.py` (`-m desktop`) runs the S1 drivers and new task types on Xvfb. Methods and limits: `docs/plan/bench-s1.md`, `docs/plan/bench-s2-osworld.md`, `docs/plan/bench-s3.md`.
