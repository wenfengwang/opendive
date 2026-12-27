# sd-server

This package has the connection to the OpenDive macOS client, the [input and output format](../docs/design/model-format.md) of our model, its [training](../docs/training.md), a reference engine that runs it, and the tools for evaluation.

**There is no service yet that connects our model to the client.** `sd_server` only tests the connection. The model already runs [in real time](../docs/serving.md), but for now only for [tasks on isolated desktops](#tasks-for-a-trained-model).

## Test the connection

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/python -m sd_server --token local --port 8080
# In another terminal, from server/:
.venv/bin/python -m sd_server.simclient --url http://127.0.0.1:8080/realtime/sd --token local
```

Expect `session.created`, not a sequence of actions. This tests signaling, media and the data channel. Use `--media-log 5` for media statistics or `--record events.jsonl` for a local log of sent and received events. `sd_server.simclient` offers H.264 video, Opus audio and ordered data channel 0. It acknowledges ready commands as `succeeded` without executing them.

The macOS client connects to the same address with the same token. Without `--token` or `--token-file`, any non-empty token is accepted, but only on loopback and without a public address. For HTTPS and UDP on a public host see [deployment](tools/deploy/README.md).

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

For the native model see [isolated desktops](#isolated-desktops) and [tasks for a trained model](#tasks-for-a-trained-model). [Clicks](tools/clicks/README.md) scores how well a model clicks what a user asks for, and compares setups. [Process scoring](tools/process_scoring/README.md) judges how a task was done from the [event log](../docs/design/event-log.md) of an episode: guessing ahead, old values, stopping and more. The other tools here run research baselines, not service configurations. Their backend flags are local to the tools. Run Python modules below with `PYTHONPATH=tools:src` from `server/`.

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

[`tools/osworld/`](tools/osworld/README.md) runs tasks of OSWorld in real applications on an Ubuntu desktop of the same kind. It is for testing only.

### Making training tasks

`tools/task_maker/` makes tasks for the web desktop to train on, because our own practice and test tasks must stay out of training. Each task has contents of its own, a spoken request, a check of the whole state and a reference that has been carried out. Programs choose what has to change, check it and do it. Two open-weight models write the texts, because no training data may come from a closed model.

```sh
# Sets of contents: a person with mail, chats, a calendar, a shop, a table and settings.
python -m task_maker contents 48 worlds --lang en --writer WRITER.sock --reader READER.sock
# Changes and their requests.
python -m task_maker tasks worlds made.jsonl --each 25 --writer WRITER.sock --reader READER.sock
# The reference of every task, each on an isolated desktop.
python -m task_maker play made.jsonl worlds played.jsonl --at-once 24
# One list of the tasks that worked. The sets after --exam are kept out of training.
python -m task_maker keep made.jsonl tasks.jsonl --played played.jsonl --exam en003 zh007
# Tasks in which the user changes their mind half-way. They are played and kept like the others.
python -m task_maker turns tasks.jsonl worlds turns.jsonl --played played.jsonl --writer WRITER.sock --reader READER.sock
```

- The sockets belong to OpenAI-compatible servers for the two models in [`model.py`](tools/task_maker/model.py), such as vLLM with `--uds writer.sock --served-model-name writer`. Each is served under the name of its socket file.
- `--app photos` makes tasks that all change something in the photos, which are only for training: a photo opens with a double click, and it goes into an album by dragging.
- A request is kept only if the second model names exactly the same changes when it sees nothing but the contents and the request. Otherwise the request is written again, and dropped after four tries.
- No task asks for a kind of change that our practice or test tasks have. [`kinds.py`](tools/task_maker/kinds.py) compares them.
- `task_maker.tasks.build(row, Path("worlds"))` turns a row of the list into a task like any other. It fails if anything else has changed as well.
- The reference can take over at any point, also after stray clicks or when a field has lost the focus. It closes what was opened by accident and makes undone changes again.
- A row also says how many steps the reference takes, which applications and kinds of changes it needs, whether it is for `training` or `exam`, and which models wrote it.
- Nothing arrives by itself unless whoever runs the task adds it to the query: `newmail=a01@12` lets the mail `a01` come in 12 seconds after the request. The contents hold such mails and messages.

With `turns` the user speaks again while the request is being carried out, or right after it. They correct a detail, drop one part, want something else instead, add something, or call everything off.

- The line comes after a random number of actions that had an effect, from none at all to the last one. A program works out what is still wanted then.
- `then(row, 1)` in [`tasks.py`](tools/task_maker/tasks.py) is the task from the end of the line on, for `build` like any other. What nobody wants any more has to be put back, unless the user has said that it can stay.
- `exam(row, worlds)` in [`exam.py`](tools/task_maker/exam.py) is such a task for a model that works in real time, and `judge` says from the log of its episode whether it followed. The second line comes once the model has done as much as the reference had by then, or when whoever runs it gives up waiting. In an exam a line has the field `clear`, its beginning up to the word that tells that the old wish changes. Going on with the old wish counts from one second after that word.
- `went_on` finds everything that was still done for the old wish later than one second after that. `ignored` finds tasks that a model could pass without hearing the line; those are dropped.
- The second model hears both sentences and has to end up with the same changes. If something is done already and the whole request is called off, the line has to say what becomes of it.
- Left out are the combinations of a page, an interruption and a new wish that our own tests with interruptions have, and lines that would have to take back what our practice and test tasks are about, such as deleting a saved event.

### Tasks for a trained model

`tools/native_eval/` lets a model that [training](../docs/training.md) has exported do these tasks. The model hears the user and sees the screen second by second. What it writes goes to the desktop at once, and a task counts as done if the application's own state says so at the end.

The desktops and the model are two processes that talk over a socket file. Loading the base model runs code from its folder, so the model can run in a container without a network.

```sh
# The desktops. This makes the socket file and waits for the model.
python -m native_eval run runs/first/link runs/first/tasks form_send_en shop_add_en --clips CLIPS
# The model, in another terminal. It takes up to 28 GB of GPU memory.
python -m native_eval model "$MODEL_DIR" runs/first/link --checkpoint runs/first/final
# Or for two runs at once, each with a socket file of its own.
python -m native_eval model "$MODEL_DIR" runs/a/link runs/b/link --checkpoint runs/first/final --realtime
```

- `CLIPS` has the user's lines as speech. The [desktops' README](tools/desktops/README.md#run-a-task-with-a-user-who-speaks) shows how to make them.
- Without names, all tasks run. A task ends when the model says so or after `--limit` seconds, 120 by default. The same command goes on after a stop.
- `tasks/` gets a folder for each task with its event log, the screens the model was given and `result.json`.
- A model that falls behind takes the missed seconds one after the other. `behind` in the result is the longest delay in seconds. On a GPU that also does other work it is higher, and the model may fail for that reason alone.
- [`native/stream.py`](src/sd_server/native/stream.py) runs the model. It is the reference for what the model sees and writes, and it isn't built for speed. With `--realtime` the [real-time service](../docs/serving.md) runs it instead, for one run or for several at once. It needs an environment of its own, up to 34 GB for one run, 47 GB for two and 7 GB for each further one.

### What working in real time costs

`tools/realtime_cost/` gives a model the same 305 tasks in several ways that differ in one thing at a time: `typed-think` (the request is typed and the model may think), `typed`, `spoken` and `live`. In the first three the screen stands still until the model has answered, and the model is asked again after every action. In `live` the user speaks and the clock runs. A model from [training](../docs/training.md) does the tasks as `live-trained`, in the form it has learned.

```sh
# The requests as speech, each in another person's voice.
python -m realtime_cost lines > requests.jsonl
python -m voices.speak requests.jsonl CLIPS
# A trained model does all tasks. At the end comes a table with its scores and how its runs failed.
python -m realtime_cost run runs/trained --clips CLIPS -- python -m native_eval model "$MODEL_DIR" {links} --checkpoint runs/first/final
# The base model. For live it needs a process of its own.
python -m realtime_cost run runs/base --clips CLIPS --condition typed-think --condition typed --condition spoken -- python -m realtime_cost model "$MODEL_DIR" {links}
python -m realtime_cost run runs/base --clips CLIPS --condition live -- python -m realtime_cost model "$MODEL_DIR" {links} --live
# Both next to each other, and what changes from one to the other.
python -m realtime_cost score runs/base runs/trained
```

- [`first_batch.tsv`](tools/realtime_cost/first_batch.tsv) has the tasks in the order they run and the number of actions of the reference solution. A run is over when the model says it has finished, after three times as many actions (at least 6, at most 24), after three answers in a row without an action, or in live after ten seconds without one.
- `run` starts the desktops first and then the command after `--`, with the socket files it has made in place of `{links}`. If the model dies, everything starts again, at most five times. What is finished stays, and the same command also goes on after a stop. To use several GPUs, start it once for each, all with the same folder.
- `--sessions` is the number of desktops at once. The model gets one socket file for each, so more than one needs a model process that can serve several.
- `tasks` and `model` are the two halves of `run`, to start them in two places.
- `--task` runs other tasks than the first batch, among them those of [`process_scoring`](tools/process_scoring/README.md), in which the user goes on talking while the model works. The table leaves them out.
- `--osworld CODE FILES` gives a trained model the tasks of [OSWorld](tools/osworld/README.md) instead, from these two copies. A run may take 360 seconds and 100 actions, the budget of [DuplexOne](https://arxiv.org/abs/2612.40869), and it is over after 30 seconds without an action. OSWorld's own code gives each run a score from 0 to 1, and only 1 counts as done. These runs get a table of their own. **Nothing from them may be used for training.**
- `--made LIST` gives a trained model the exam tasks of a list from [`task_maker`](tools/task_maker/) instead. `CLIPS` has each request under the name `TASK.0`. The table is the same as for our own tasks, and `score` needs `--made` for it, too. In some lists the user changes their mind half-way, with a second sentence named `TASK.1`. It comes once a certain part is done. The user doesn't wait for that any longer when the model says that it is finished or can't do it, or when half of its actions or five seconds without one are over. Such a run counts as done if everything is as the user wants it now, and if nothing was done for the old wish more than a second after it was taken back. It may take three times as many actions as the reference solution, at least 12 and at most 60 instead of 6 and 24, and these runs get a table of their own.
- `--apps LIST` gives it the exam tasks of [`made_apps`](tools/made_apps/) instead, in applications that no training shows. `CLIPS` has each request under the name of its task. A run counts as done only if everything is as asked and nothing else has changed. The table has rows for the first step that a task needs. `Real damage` means that an entry or a text is gone that the task leaves alone. The intervals come from drawing applications, not tasks. Build the image `made-apps` first. `prove` does each task the way the list has it, to see whether it is judged right at the start and at the end:

  ```sh
  python -m desktops build made-apps
  python -m realtime_cost prove EXAM/exam.jsonl LOGS --at-once 6
  python -m realtime_cost run runs/unseen --apps EXAM/exam.jsonl --clips CLIPS -- python -m native_eval model "$MODEL_DIR" {links} --checkpoint runs/first/final
  ```
- The screens leave out the mouse pointer. In many recordings that models learn from, it already rests on the next target, and then they click wherever they see it. `--pointer` shows it. The first line of each log says which it was, and only runs with the same setting can be compared.
- `--noise FOLDER` plays background noise from the first to the last second: voices in a café, typing next to an air conditioner, or somebody nearby who talks to somebody else. Every task of the first batch has its scene, and both of its languages get the same sound. It is 15 dB quieter than the user's voice, or as much as `--below` says. `python -m realtime_cost noise FOLDER` downloads the [recordings](tools/realtime_cost/noise.tsv), which are in the public domain. **They are for tests only.**
- In these recordings, people nearby always speak English. With `--same-language`, they speak Mandarin next to somebody who asks in Mandarin, and all other tasks sound as before. The table has a row for people who speak the user's language and one for those who don't. The [four conversations](tools/realtime_cost/nearby.jsonl) were written by Claude, and the voices belong to nobody real. **They are for tests only, too.** To make the recordings:
  ```sh
  python -m realtime_cost lines --nearby > nearby.jsonl
  python -m voices.speak nearby.jsonl NEARBY
  python -m realtime_cost noise FOLDER --nearby NEARBY
  ```
- With `--nobody` nobody speaks for a minute, and a model should do nothing, whether there is noise or not. It sees the first screens of 24 tasks, or those that `--task` names. These runs get a table of their own, too.
- `--popups` gives it 12 more such minutes. In each, one thing comes up by itself, such as an incoming call, a survey or a website that wants to know where the user is. A model that leaves the usual notifications alone may only know them from training, and this shows whether it does so with new ones as well. The 12 are in [`popups.json`](tools/closed_loop/static/world/popups.json). **They are for tests only.**
- Compare live runs only if the model kept up. The table counts the runs in which an answer came more than a second late. To avoid that, the model needs a GPU and CPU cores that nothing else uses.
- The last state in each log decides, also after a limit, and `score` judges it with the checks as they are now. So a run from before a check was changed can still be compared. A crash counts as not done.
- The scores come with 95% intervals. Each failed run is in one of the rows that begin with `Fails`: the place where it first left the right way.
- A run that ends at a limit can still count as done. `Done, and the model says so` leaves those out.
- The difference between `Had done the task at some moment` and `Done` is what a model loses because it doesn't stop.
- `Real damage` counts the runs that left something deleted, sent or shared that nobody had asked for. It is what `process_scoring` calls [harm](tools/process_scoring/README.md#harm). A run that crashed after doing it counts, too.
- `Waits to the end after its last action` says how much of the screen had changed by then. A model that waits although nothing changed has missed its target and doesn't try again.

### Sessions recorded on desktops

`tools/desktop_sessions/` turns tasks on these desktops into [sessions](../docs/design/session-file.md), the format that training uses. Everything in them is at the time at which it really happened. The reference solution of the task takes the place of the model and works at its pace. It acts once the user has finished, then each time the screen shows the outcome, and it ends the task when the screen shows that it is done.

```sh
python -m desktop_sessions record tasks.jsonl RUNS --worlds worlds --clips CLIPS --tokenizer "$MODEL_DIR/tokenizer.json" --at-once 20
python -m desktop_sessions convert RUNS SESSIONS first --training tasks.jsonl --clips CLIPS --tokenizer "$MODEL_DIR/tokenizer.json" --at-once 20
python -m sd_server.native.session_file SESSIONS/first.jsonl --tokenizer "$MODEL_DIR/tokenizer.json"
```

- `tasks.jsonl` and `worlds` come from `task_maker`. `convert` keeps a run only if the application's own state says that the task is done and that nothing else has changed at any time, even if it was put back.
- **Only the tasks in the list that `convert --training` gets become training sessions.** All others get `"split": "test"`. `record` also takes a text file with names of `closed_loop` tasks, but a closed model wrote those, and they are there to measure ours.
- `--round 2` records the same tasks and voices once more, from another first screen and with other loads, messages and slips. A session's `info` has the `task` and the `round`. All sessions of a task have to stay in the same split.
- The sessions also show when to do nothing: before the request, while a page loads, when a message or a pop-up comes, and for some seconds after the end. Some loads take one to nine seconds longer.
- **Some clicks go wrong** (`--slips`, one of ten runs). They land beside their target, are ignored, or with `--kinds wrong` hit another element without doing any harm. One to three seconds after the result the next action puts it right. `info` has the `slips`, and the click itself has `"learn": false`. With `--quiet 1` nothing else happens on the screen in the meantime.
- **The user can say more after the request.** In a list with `lines`, they change their mind, add something or call everything off while the task is under way. What they add doesn't stop the work. Any other line stops it as soon as a word tells that the old task is off, not when somebody begins to speak. An open action is then interrupted unless the new task needs it too. Once the line is over, the work goes on from what is on the screen. A run counts only if nothing was still done for the old wish later than a second after the line. `info.midway` has what was said and when, the unit in which it was clear that the old task is off (`stops`), and the one in which the model can go on.
- `series` writes a list in which two or three tasks follow each other in one run. The user asks for the next one 3 to 8 seconds after the end of the one before:

  ```sh
  python -m desktop_sessions series tasks.jsonl series.jsonl --worlds worlds --count 300
  ```

  With `--soon 1` the next request follows after 0.2 to 1 second instead. The work on the first one begins in this pause and goes on while the user speaks, and nothing is called done before all of it is.

- Each further line needs a clip of its own in the same voice. Its id is `clip_id` of all lines so far, joined by line breaks.
- What the user says to somebody else after the request is no reason to wait. If the program still did nothing for some seconds after a line, although nothing was loading, these seconds have `"learn": false`.
- The reference solution always takes the shortest way. An open vision model takes others, goes wrong and puts it right:

  ```sh
  python -m teacher solve tasks.jsonl SOLVED --worlds worlds --url http://127.0.0.1:8000 --model NAME --source '{"name": ..., "version": ..., "license": ...}' --at-once 20
  python -m desktop_sessions record tasks.jsonl RUNS --again SOLVED --worlds worlds --clips CLIPS --tokenizer "$MODEL_DIR/tokenizer.json" --at-once 20
  ```

  `solve` shows it one still screen at a time, and it may think as long as it likes before each action. `record --again` does its good runs once more at the pace of the model. Steps that brought nothing have `"learn": false`. `info` keeps the sentence that the teacher wrote before each step (`about`). Any OpenAI-compatible server with tool calls and pictures will do, such as vLLM.
- A trained model can do the tasks itself, in real time, and the program takes over once it goes wrong. These sessions show what to do in the very places where the model fails:

  ```sh
  # The desktops, one for each socket file. They wait for the model.
  python -m desktop_sessions record tasks.jsonl RUNS --sockets runs/a/link runs/b/link --worlds worlds --clips CLIPS --tokenizer "$MODEL_DIR/tokenizer.json"
  # The model, in another terminal.
  python -m native_eval model "$MODEL_DIR" runs/a/link runs/b/link --checkpoint runs/first/final --realtime
  ```

  In some runs one or two useless clicks may go out first, if they can't change any data. Nobody learns these, only the way out of them. `handover` in `info` says in which unit the program took over and why. A run in which something changes that nobody asked for ends at once.
- `convert` also takes what `native_eval run` wrote. `agent` in a session's `info` says who did the task.
- Make the clips without background noise, which `voices.casual` leaves out unless told otherwise. It would stop with the clip and so give away that the user has finished.

### Small applications written by an open model

`tools/made_apps/` makes many different applications to train in, with tasks and sessions. A program draws what each one is for, how it looks, its language, its screen size and what it must have, such as menus, a tree, a list longer than the screen or dragging. An open-weight model writes it as one page. Programs look for what is broken, carry the tasks out in a browser and turn them into [sessions](../docs/design/session-file.md).

```sh
python -m desktops build made-apps
# ARCHIVES has the npm packages that icons.py names, and TANGO is the folder of Debian's tango-icon-theme.
python -I tools/made_apps/icons.py ARCHIVES TANGO ICONS
python -m made_apps purposes purposes.txt --model http://127.0.0.1:8000 qwen
# Designs for 300 applications. Every tenth is for the exam.
python -m made_apps start ROOT purposes.txt 1-300
# Both go on until they are stopped, and carry applications from step to step. They can be on different computers that exchange the folders ROOT/*/steps.
python -m made_apps write ROOT ICONS --model http://127.0.0.1:8000 qwen --reader READER.sock gemma --at-once 140
python -m made_apps try ROOT ICONS --judge http://127.0.0.1:8000 qwen --tokenizer "$MODEL_DIR/tokenizer.json" --cpus 0-95 --at-once 80
# The requests that are not in an earlier list, as speech, and then the sessions.
python -m made_apps requests ROOT plain/ --without earlier/*.jsonl
python -m made_apps sessions ROOT ICONS SESSIONS --speech CLIPS --name made
# Other goals for the applications that are ready, for what sessions seldom have. `write` and `try` go on with them in MORE.
python -m made_apps second ROOT MORE
# Pairs: a task that can be done, and the same request where the thing that it is about is missing.
python -m made_apps absent ROOT ABSENT
python -m made_apps sessions ROOT ICONS SESSIONS --speech CLIPS --name pairs --absent ABSENT --pairs 100
# An exam for `python -m realtime_cost run --apps`, from the applications that no training shows.
python -m made_apps exam ROOT MORE --icons ICONS --out EXAM --count 150
```

- **Everything on the screen comes from one state**, with `data` for what the user would lose and `ui` for all that is only shown: the open dialog, what is selected, how far a list is scrolled, what is being typed. [`runtime.js`](tools/made_apps/runtime.js) draws the page from it. So a program can put an application on any screen, compare what a task changed, and find the way to a goal from wherever it is.
- The pages come from a model and are opened only in a container without a network.
- `look` drops an application that does not start, throws errors, loses its state, has controls that do nothing, or in which something is cut off, covered, squeezed, empty or shown as `undefined`. What a program can put right it does put right; the rest goes back to the model with a list of faults, three times at most. A model that sees the first screen then answers four questions about it.
- The model writes goals: a function that changes the state, the steps of a user and one sentence about the result. A goal counts only if the steps, carried out in the application, lead to the same state. The steps are right about details that the application decides, such as the number of a new entry. The sentence has to name what changes the way the screen names it, and nothing else may fit it. Then both models read the sentence next to what is different in the state, and say whether it is true.
- `play` puts one to three goals together, starts from the first screen or from another one, and carries the task out with real mouse and keyboard input. The check has to refuse the same thing done to something else, only a part of it, and something more.
- **The same task is also done from up to two other screens**, on which it has to begin with something else, such as scrolling, a dropdown list or another page. All of them share one recording. `info` has the `task`, the `version` and the kind of the `first` step, and `saves` is false for tasks that only show something.
- A request is kept only if the second model, which sees the words on the screen, finds for each part of it one of the wanted changes among up to eighteen others. Then the first model marks it four times, for being clear and for being natural. Of 200 requests that were read one by one, 19 were not good. This leaves out 16 of them, and 40% of all, which are then written again.
- **A quarter of the tasks have a step that goes wrong**, mostly the first. It opens or selects something else, or does nothing, and is never close to the right place. It isn't learned, but what puts it right is.
- In the sessions some pages load slowly, and a tenth to a sixth of the actions come a little late unless `--on-time` is given. One of five users falls silent for some seconds where everybody can hear that more has to come, such as after "to". The time between two screens is made up, because the applications have no clock. A step that can't be taken back has `"mark": {"undo": false}` in its `info`.
- **Some requests can't be met.** `absent` takes the one entry that a task is about out of the application, if it can't be seen at first and nothing else has its name or nearly the same one. It goes to the place where the task has found the entry and looks through the whole list. The session then ends with `impossible` in the unit that shows the last part of the list, and nothing has changed. Its twin is the task as it was done, with the same recording, and both have the same `pair` in `info`.
- [`icons.py`](tools/made_apps/icons.py) names the versions and licenses of ten open icon sets and brings them under one list of names. The set of an application is in the `sources` of its sessions.
- `exam` draws tasks with as much of every kind of first step, length and language as there is, and no goal of an application twice. Every request in it should be read before. `--only` takes the names of those that are good, and leaves out the rest.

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
