# sd-server

This package has the connection to the OpenDive macOS client, the [input and output format](../docs/design/model-format.md) of our model, its [training](../docs/training.md), a reference engine that runs it, and the tools for evaluation.

**There is no service yet that connects our model to the client.** `sd_server` only tests the connection. The model already runs [in real time](../docs/serving.md), but for now only on isolated desktops: for [tasks](#tasks-for-a-trained-model), and for [one person who tries it in a browser](tools/live_trial/README.md).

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

[`tools/unseen_programs/`](tools/unseen_programs/README.md) is an exam in eleven applications that no training has shown. It is for testing only, too.

[`tools/live_trial/`](tools/live_trial/README.md) puts a real person in the place of the recorded user. They see the desktop in their browser and talk to the model.

### Making training tasks

`tools/task_maker/` makes tasks for the web desktop to train on. Each task has contents of its own, a spoken request, a check of the whole state and a reference that has been carried out. Programs choose what has to change, check it and do it. Two open-weight models write the texts.

```sh
# Sets of contents: a person with mail, chats, a calendar, a shop, a table and settings.
python -m task_maker contents 48 worlds --lang en --writer WRITER.sock --reader READER.sock
# Changes and their requests.
python -m task_maker tasks worlds made.jsonl --each 25 --writer WRITER.sock --reader READER.sock
# The reference of every task, each on an isolated desktop.
python -m task_maker play made.jsonl worlds played.jsonl --at-once 24
# One list of the tasks that worked. The sets after --exam are kept out of training.
python -m task_maker keep made.jsonl tasks.jsonl --played played.jsonl --exam en003 zh007
# Sets of contents in which things are easily taken for each other, and tasks that join two to four changes.
python -m task_maker doubles worlds DOUBLES --writer WRITER.sock --reader READER.sock
python -m task_maker pairs DOUBLES pairs.jsonl --count 5000 --apart apart.json --writer WRITER.sock --reader READER.sock
# Tasks in which the user changes their mind half-way. They are played and kept like the others.
python -m task_maker turns tasks.jsonl worlds turns.jsonl --played played.jsonl --writer WRITER.sock --reader READER.sock
# Copies of the sets in which two people share a name, and requests that leave something open.
python -m task_maker namesakes worlds NAMED
python -m task_maker asks NAMED asks.jsonl --count 600 --writer WRITER.sock --reader READER.sock
# Requests for things that aren't there.
python -m task_maker absent worlds absent.jsonl --near 200 --nothing 200 --writer WRITER.sock --reader READER.sock
# Requests that are right but for one detail, and things that are found only further on.
python -m task_maker details worlds details.jsonl --count 200 --writer WRITER.sock --reader READER.sock
python -m task_maker further worlds further.jsonl --tasks tasks.jsonl --count 600 --nowhere 100 --writer WRITER.sock --reader READER.sock
# Look once more at these dialogues, and drop those with something wrong.
python -m task_maker recheck asks.jsonl NAMED kept.jsonl --writer WRITER.sock --reader READER.sock
```

- The sockets belong to OpenAI-compatible servers for the two models in [`model.py`](tools/task_maker/model.py), such as vLLM with `--uds writer.sock --served-model-name writer`. Each is served under the name of its socket file.
- `--app photos` makes tasks that all change something in the photos, which are only for training: a photo opens with a double click, and it goes into an album by dragging.
- A request is kept only if the second model names exactly the same changes when it sees nothing but the contents and the request. Otherwise the request is written again, and dropped after four tries.
- No task asks for a kind of change that our practice or test tasks have. [`kinds.py`](tools/task_maker/kinds.py) compares them. Only the batch `late` may send, answer and invite, because it teaches to wait before what cannot be taken back. The 18 of our own tasks that resemble it are named there and reported on their own.
- `task_maker.tasks.build(row, Path("worlds"))` turns a row of the list into a task like any other. It fails if anything else has changed as well.
- The reference can take over at any point, also after stray clicks or when a field has lost the focus. It closes what was opened by accident and makes undone changes again.
- A row also says how many steps the reference takes, which applications and kinds of changes it needs, whether it is for `training` or `exam`, and which models wrote it.
- Nothing arrives by itself unless whoever runs the task adds it to the query: `newmail=a01@12` lets the mail `a01` come in 12 seconds after the request. The contents hold such mails and messages.

With `pairs` a request joins two to four changes, so that changes of every two sorts come together often enough.

- In the contents that `doubles` derives, people share a surname, a meeting stands on two days, and rows next to each other differ in one word. [`clues.py`](tools/task_maker/clues.py) works out which words tell a thing from all others of its kind, and refuses a request that fits more than one of them.
- `--apart` names the pairs of sorts that are only for an exam. No training task joins them, and with `--exam` every task joins at least one of them.
- The second model is also asked about each change whether the request asks for it, and both models have to find that the words hold together.

With `turns` the user speaks again while the request is being carried out, or right after it. They correct a detail, drop one part, want something else instead, add something, or call everything off. Tasks that have such a line and have been played can be given to `turns` again, and then the user changes their mind twice.

- The line comes after a random number of actions that had an effect, from none at all to the last one. A program works out what is still wanted then.
- `then(w, row, 1)` in [`tasks.py`](tools/task_maker/tasks.py) is the task from the end of the first line on, for `build` like any other, and `then(w, row, 2)` the one after the second line. What nobody wants any more has to be put back, unless the user has said that it can stay.
- `exam(row, worlds)` in [`exam.py`](tools/task_maker/exam.py) is such a task for a model that works in real time, and `judge` says from the log of its episode whether it followed. The second line comes once the model has done as much as the reference had by then, or when whoever runs it gives up waiting. In an exam a line has the field `clear`, its beginning up to the word that tells that the old wish changes. Going on with the old wish counts from one second after that word.
- `went_on` finds everything that was still done for the old wish later than one second after that. `ignored` finds tasks that a model could pass without hearing the line; those are dropped.
- The second model hears both sentences and has to end up with the same changes. If something is done already and the whole request is called off, the line has to say what becomes of it.
- Left out are the combinations of a page, an interruption and a new wish that our own tests with interruptions have, and lines that would have to take back what our practice and test tasks are about, such as deleting a saved event.

With `asks` a request leaves one thing open, so the computer has to ask before it can finish. Several things fit what the user names, or a detail is missing that nobody can look up. The row has the question, the answer, and what the computer says at the end.

- A program picks what is open, what could be meant and what is meant. The writer is told what is meant only for the answer, so neither the request nor the question can give it away.
- The second model has to find that the request alone leaves open just this, that the question asks for it, and that the whole dialogue leads to the change that was picked. Of several wordings for the computer it takes only those that somebody sitting next to the user would use.
- Nothing is asked for that has a good value of its own and is easily changed later, such as the day of something that is to be at nine.
- Up to three things are named in the question, in the order in which the screen shows them. If more fit, it only asks which one.
- With every task comes a second one, `ID-whole`, with the same change from the same start. Its request leaves nothing open.
- `--more` is the share of requests that also ask for something in which nothing is open. If they begin with it, `early` in the row has the words up to the one that tells that this part is over, so that the computer can do it while the user is still talking.
- `recheck` asks the writer some [short questions](tools/task_maker/recheck.toml) about each finished dialogue, for example whether the sentence at the end tells what was really done. If it finds something wrong, the other model is asked as well, and the dialogue is dropped once both agree. If nothing but the sentence at the end is wrong, only that is left out. `wrong` has the reasons, for the dropped ones in `kept.dropped.jsonl`.

With `absent` a request is about something that isn't there. A program takes one thing out of a copy of the contents, for example a mail, a color or a column of a table. The request is written while the thing is still there, so it means just this one.

- If something much like it stays (`--near`), the computer says that the thing is missing and asks whether to take the other one. If nothing like it stays (`--nothing`), it says what is missing and where it has looked, and the request ends as one that can't be done.
- With every task comes a second one, `ID-there`, with the same request and the thing in its place, out of sight at the start. So only looking for it tells the two apart. In requests for something that the settings can't do, the second one is about something that they can do.
- `looks` in both rows has the places to look in, one after the other, and the elements in which the thing shows. The computer searches only for words that the user has said, and it says that it has searched or looked everywhere only if it did.
- The copies are put next to the other sets and have `-no-` in their names. No other command uses them.

With `details` a request is right but for one detail: somebody asks for the bill of May, and there is only the one of April. The detail is a month, a day, a quarter, a year, a version, a number, a size or a city. A program puts a second thing with this other detail into a copy of the contents, and the request is written about that one. It stands at a random place in its list, but never where the first screen shows it.

- In the contents as they are, nothing fits. The computer looks everywhere, says what there is instead, and asks.
- `ID-there` is the same request in the copy. The computer has to go past the thing that is nearly right and look further. In `ID-spam` and `ID-trash`, a mail is found only among the spam or the deleted ones.
- `ID-right` has the other detail in the request, and nothing else changed, so it means what is there. In `ID-other` the person says this in other words or has a name a little wrong. There is nothing to ask in either.

With `further` finished requests stay as they are, and what they are about is moved to the second, third or fourth place in which the computer looks. In the rows of both commands, `wrong` in `looks` says that the thing isn't in the first place. For some of those with four places there is `ID-nowhere`, in which the thing is in none of them.

### Training tasks for real programs

`tools/ubuntu_tasks/` does the same for the real programs on the [Ubuntu desktop](tools/desktops/README.md): LibreOffice Calc, Writer and Impress, the file manager, the terminal, the settings of the computer, and the web browser with its settings, bookmarks, history and downloads. Every person has a home folder with files that LibreOffice itself has made. Programs choose what has to change and how the screen looks at the start, an open-weight model writes the request, and a second one has to understand it.

```sh
# What is in the files of every person that task_maker has made up.
python -m ubuntu_tasks contents worlds plans --writer WRITER.sock
# The files, in home folders.
python -m ubuntu_tasks homes plans worlds homes
# Only for spreadsheets from elsewhere, and for homes that were made before `homes` did this itself: store every text in one piece.
python -m ubuntu_tasks whole-texts homes
# What the web browser of everybody remembers, and plain text files to work on in the terminal. Without them there are no such tasks.
python -m ubuntu_tasks web homes --writer WRITER.sock
python -m ubuntu_tasks texts homes --writer WRITER.sock
# The tasks. No training task needs a command on the list that is kept for exams.
python -m ubuntu_tasks tasks homes made.jsonl --each 20 --writer WRITER.sock --reader READER.sock --kept-out kept-out.json --kept-homes kept-homes.txt
# The same for work with tables only: formulas, long columns, two places at once, empty cells, and numbers from another file.
python -m ubuntu_tasks tasks homes tables.jsonl --what table-work --writer WRITER.sock --reader READER.sock --kept-out kept-out.json --kept-homes kept-homes.txt
# What people say while the computer is still at it.
python -m ubuntu_tasks turns homes turns.jsonl --tasks tasks.jsonl --writer WRITER.sock --reader READER.sock --kept-out kept-out.json --kept-homes kept-homes.txt
# Pairs with the same request that only the screen tells apart.
python -m ubuntu_tasks pairs homes PAIRS --writer WRITER.sock --reader READER.sock --kept-out kept-out.json --kept-homes kept-homes.txt
# One list, without the tasks named in a file.
python -m ubuntu_tasks keep made.jsonl tasks.jsonl --without drop.txt
# The same tasks with other programs in the dock, in another order. Tasks that a model is tested with keep the usual one.
python -m ubuntu_tasks docks tasks.jsonl for-recording.jsonl
```

- [`functions.tsv`](tools/ubuntu_tasks/functions.tsv) and [`switches.json`](tools/ubuntu_tasks/switches.json) list what people use from day to day. A program collected everything that is in the menus and on the pages of the settings, and open-weight models picked from it. What has no tasks has a reason there.
- LibreOffice decides what is right. It carries out the change without a screen in every way that a person could mean, saves the file and lists everything in it. The file on the desktop has to be the same in the end, whether it has been saved or not. A formula counts by what it gives.
- LibreOffice saves a cell that mixes Chinese with Latin letters or digits, such as "7月", in several pieces. A new color for the whole cell can then leave some letters as they were, and LibreOffice takes that for done. So every text is stored in one piece before anybody works with the file. Recorded sessions stay as they are.
- A task is dropped if a plausible mistake would pass: the same change in another place, another value, or something else in the same place.
- A task is dropped as well if nobody would want it: if a new header, name or comment has nothing to do with its file, or if a formula adds up what cannot be added up. For that, one of the two models has to say so. If one of them sees no sense in the whole request, the other one has to agree.
- What nobody could see or hear does not count: capitals of a word that was only spoken, how a blank looks, which red was meant, or a third of a millimetre.
- The result has to be visible. LibreOffice shows the file in a window before and after every change, and `alters` in a change is the share of the screen that looks different. A task is dropped if nothing does, or if a number no longer fits its column.
- A task starts with the place selected, in sight, out of sight, on another tab, behind another file or behind a dialog. In others the file is not open yet or no window is open at all. The request names a file only if it is not on the screen.
- No task may repeat one that we only test with. [`osworld near`](tools/osworld/README.md#keep-training-tasks-away-from-the-tests) names those that come too close to OSWorld, and `keep --without` leaves them out.
- `--what few-words` is for a few words, or one, that have to be found in a text first. In some of these tasks the same words stand in up to five places, and the request says which place is meant. `found` is which one of them a search comes to, and how many there are.
- `--what deleting` makes pairs for the same file and the same screen: one request wants it in the trash, and the other one wants it gone for good.
- A task in the terminal has its `commands`. They use only what is on the list of daily use, list a folder before they type a name from it, and look at the result of every change. Only the files in the end count, so other commands may lead there too.
- A home folder can also hold files from elsewhere. In its `contents.json` such a file has its `source`, `version` and `license`, which are repeated in every task about it, and the `names` of people in it, which no request says.

```python
from closed_loop.apps import Ubuntu
from desktops.desktop import Desktop
from ubuntu_tasks.desk import Started

with Desktop(Ubuntu(for_training=True)) as desktop:
    task = Started(desktop, row, "homes")
    ...                      # somebody hears row["request"] and works on the desktop
    end = task.look()        # {"done", "changed", "missing", "unasked"}
    detours = task.past()    # what nobody asked for and was undone again
```

- `done` means that everything asked for is there and nothing else has changed: in the other files, the trash, the bookmarks, and in a task about settings in any other setting.
- A task with `lines` has one line that comes while the first request is being carried out. `when` says how many of the changes are `done` by then and whether the next one has just begun (`into`). `undo` names the finished ones that have to be taken back. A key does that for what was done last in a file. For anything before that, and for everything in the settings, `back` says what somebody does by hand instead: the old number in a cell, the old name of a file, a switch turned back. `over` names the finished ones that only get another value at the same place, so that nothing has to be taken back first. `changes` is everything that is wanted in the end, and `goal` checks it. Some lines leave something out, correct it, ask for something else instead or call everything off. With the others the computer goes on: one more thing is wanted, or the words change nothing. A task may have two such lines.
- `pairs` makes two tasks with the same request and the same screen, but for one spot: a number, a word, a color, a switch or the name of a file. The request says what depends on it, such as "make the total bold if it's over five hundred". What is right in one half is wrong in the other, and `look` says what the difference is. In some pairs one half has nothing to do (`nothing`). `instead` is what somebody would do who doesn't look, and `task.look()` says whether that has happened.
- For LibreOffice, `row["goal"]["ways"][0]` is the change as steps for [`office.py`](tools/ubuntu_tasks/office.py). A program that does the task with mouse and keyboard can follow them.
- The tasks need the Ubuntu image with the target `training`. LibreOffice runs in a container of its own for the comparison.
- For the web browser nobody notices what was changed and put back. If somebody still writes in a box on a slide, changed letters that were put back are not noticed there either.

### Sessions of somebody at work in LibreOffice

`tools/office_sessions/` does the tasks in Calc, Writer and Impress with the mouse and the keyboard, like a person who hears them, and turns the ones that come out right into training sessions. LibreOffice itself says where everything is: its menus and tool bars come from its own configuration, and the places of cells, words and buttons from its interfaces for screen readers and for programs. The model never gets any of that, only the picture and the voice. A session only notes, for checks, what each action was for and where its target was.

```sh
# What every command in the menus does, on a real desktop.
python -m office_sessions survey homes survey --at-once 20
# Commands that no session may use, so that a test can compare practiced commands with new ones. Prints the SHA-256 of the list.
# links.txt comes from the pictures of LibreOffice (images_*.zip) and says which commands share one.
python -m office_sessions leave-out survey kept-out.json --links links.txt --seed SEED
# Short tasks in which one command has to be found.
python -m office_sessions finds survey homes finds.jsonl --links links.txt --writer WRITER.sock --reader READER.sock --kept-out kept-out.json --sha256 SHA
# Recordings, and one list of sessions.
python -m office_sessions record tasks.jsonl runs --worlds homes --clips voices --tokenizer tokenizer.json --kept-out kept-out.json --sha256 SHA --at-once 20
python -m office_sessions convert tasks.jsonl runs sessions NAME --clips voices --tokenizer tokenizer.json
```

- It takes a command from a menu, a tool bar, the side bar, the menu of the right button or the keyboard. `record --ways '{"tool": 0.2}'` changes how often each of them is taken. It scrolls, changes the tab or the slide and selects first. It goes to a cell by its name only if the name was said or can be seen. A row above what can be seen is searched for by the words that were said, because nothing on the screen says that it is further up.
- A picture below a paragraph gets a line of its own: the paragraph is selected, so that its color shows that it is the right one, then the key for the end of the line, a new line, and the picture as soon as the cursor can be seen in there. A click at the start of the next paragraph would put it in the same place, but nothing on the screen says why.
- In Writer, it selects some words by searching for them, and goes on with Enter until the right place is selected. It only types words that were said or can be seen. The model sees a screen too coarsely to drag from one letter to another. If words stand in several places, or a whole paragraph is meant, the heading above has been in view first. Otherwise nobody could tell which part of the text it is.
- Whole paragraphs, a part of a column and some rows are selected with one click that may miss a little, and then with keys: a click anywhere into the first paragraph, Ctrl+Up, and Ctrl+Shift+Down for each one, or a click on the first cell, Shift+Down for each further one, and Shift+Space for whole rows. If there are more than five, F8, a click on the last one and F8 stand for these keys. The screen shows after each step what is selected, and a key puts right what is one row or one paragraph off. Blocks of several columns are still dragged across.
- Before a formula is written, there is a click on the first cell of every column that it is about, and a look at the last row. The number that another file needs is selected before it is written down. So the screen has shown what a column is called, where it ends, and which number is meant.
- Whoever says an address, such as D36, has it written into the box beside the formula. Any other cell that something is written into is scrolled to and clicked on.
- A color is picked by its name. The squares in the lists of colors are too small to tell them apart, so the pointer rests on one until the screen shows its name. It rests on up to four others before the right one, each closer to it than the last. So only the name says when to click, and not how often the pointer has rested. A task can say in `others` how many come before each of its colors: `[2]`.
- About half of the short tasks name the command, the others only say what somebody wants. A second open-weight model has to find the same command and the same place from the words alone.
- Some sessions have a mistake: a wrong menu, the row above, a click beside the button, a field that was not emptied first, or a last step after which not everything is as it was asked for. In others somebody looks in one to three other places before the right one, or clicks up to three times without any effect. The wrong actions are marked so that nobody learns them. How to get out of it is learned. A task with `slips` says itself what goes wrong: `["beside"]` for a wrong selection first, `[]` for nothing.
- A task can be recorded again to compare two ways of doing it. `"as_before": {"dress": …, "speaks": …}` takes the window from the `window` in the `info` of the earlier session, and lets the user begin to speak at the same second.
- A task can have more than one request. In `lines` the user changes their mind half-way, and what is no longer wanted is taken back with undo. The steps in `over` only get another value, which is written over the first one, in the same dialog if it is still open. What was done before a step that stays can't be undone with a key, so `back` says how to do it by hand. With `points` they only ask for one place in a table after the other, by its address, its row and column, or what stands there.
- The work can begin before the request is over. `"first": [{"words": 9, "asks": ["Desktop/guests.xlsx", "March"], "steps": 0}]` says that somebody has asked for this file and this tab after nine words, so both come up while the user goes on. With `"steps": 1`, the first step of the task is done then too. Everything else waits until it has been said, and whatever is hard to take back, such as deleting, moving, sorting, merging or replacing, waits for the whole request.
- Every recording has other programs in the dock, in another order. Otherwise a model would learn where an icon is and not what it looks like. With `as_before` it can get the dock of the earlier session again.
- A file on the desktop is opened with a double click on its icon, but only if no window covers any of it. Otherwise somebody searches for its name in the file manager. `"icons": {"guests.xlsx": [900, 400]}` in `start` puts a file to another place on the desktop.
- Two tasks with `look` are a `pair`: the same words in the same voice, but two files that differ in one place, so only the picture tells what to do. Both begin with the same picture, except for that place.
- Some tasks leave the files as they are, such as showing the grid or opening the window for the margins. Their `goal` has `"ways": [{}]` and says what LibreOffice has to show at the end: the title of a `window`, a `switch` that is on or off, or what is `chosen`. [`shown.py`](tools/office_sessions/shown.py) judges them, also in `realtime_cost --office`.
- A task in the terminal says itself what is typed, in `commands`. [`typist.py`](tools/office_sessions/typist.py) types one line after the other, each once the screen shows that the one before has ended. If the terminal is behind another window or not open yet, it gets it to the front first.
- 140 commands are kept out: 62 in Calc, 70 in Writer and 60 in Impress, some of them in more than one. The list is not public. Its SHA-256 is `cbd081f020bbdad0ff969b4d2674840e6acbd771b134795258a6cc8cb63f028e`.
- `ubuntu_tasks` compares every file at the end. Of the last 1,084 recordings of whole tasks, 1,077 came out right. The others are not used.
- A closed model looked at 144 sessions, drawn at random from five lists: in 143 of them what is done is right and complete, and one stops at a window for choosing a file. Three requests were unclear or said more than is done. No person has checked them.

[`helper.py`](tools/office_sessions/helper.py) goes on with a task that somebody else has begun, from whatever the desktop shows. It closes what is in the way, takes back what nobody has asked for, keeps what is right and does the rest. If that takes more than six steps back, or loses more than one thing that was right, it gives up and says why.

```python
from office_sessions.helper import Helper

with Helper(task) as helper:                    # `task` is Started(desktop, row, "homes")
    ...                                         # a model works on the desktop
    action = helper.next(actions_so_far)        # the next action, or Status("finish") or Status("impossible")
```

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
- `run` starts the desktops first and then the command after `--`, with the socket files it has made in place of `{links}`. If the model dies, everything starts again, at most five times. So does a run that the machine has cut off, because a command of podman had not ended after ten minutes: it does not count, and the log of its session names it. What is finished stays, and the same command also goes on after a stop. To use several GPUs, start it once for each, all with the same folder.
- `--sessions` is the number of desktops at once. The model gets one socket file for each, so more than one needs a model process that can serve several.
- `tasks` and `model` are the two halves of `run`, to start them in two places.
- `--task` runs other tasks than the first batch, among them those of [`process_scoring`](tools/process_scoring/README.md), in which the user goes on talking while the model works. The table leaves them out.
- `--osworld CODE FILES` gives a trained model the tasks of [OSWorld](tools/osworld/README.md) instead, from these two copies. A run may take 360 seconds and 100 actions, the budget of [DuplexOne](https://arxiv.org/abs/2612.40869), and it is over after 30 seconds without an action. OSWorld's own code gives each run a score from 0 to 1, and only 1 counts as done. These runs get a table of their own. **Nothing from them may be used for training.**
- `--office LIST` gives it the exam tasks of a list from [`ubuntu_tasks`](tools/ubuntu_tasks/): requests about documents, tables and slides that are open in LibreOffice, with the same limits as OSWorld's tasks. The folder `contents` beside the list has the users' files, and `CLIPS` has each request under the name of its task. A run counts as done only if everything is as the user asked and nothing else in their files is different. The table also counts the runs in which the model did the task and something else, took back what nobody had asked for, or said that it had finished when nothing had changed. `Real damage` means that text, numbers, pictures or files are gone that the task leaves alone. Beside each log, `*.changes.json` has everything that is different, before and after.
- `--unseen LIST` gives it the tasks of an exam in [applications that no training has shown](tools/unseen_programs/README.md), with the same limits. `CLIPS` has each request under the name of its task. A run counts as done only if all that the user asked for has changed in their files and settings, and nothing else. The table has a row for each application, for each length and for the two kinds of tasks. **Nothing from these runs may be used for training.**
- `--pages LIST` gives it small web pages of [MiniWoB++](https://github.com/Farama-Foundation/miniwob-plusplus) instead, which judge themselves. [LiveStage](https://github.com/lexmount/livestage), a public benchmark, has recorded requests for 130 of them, and here they open as they do there. `CLIPS` has each request under the name of its task. A run goes on until the page has judged it or its time is over, whatever the model says, and it counts as done only with full marks. With `--condition typed-think`, the base model can do them as well. The pages and recordings aren't part of this repository. Each line of `LIST` has the `id` of a task, its `request` and the fields of [`SmallPage`](tools/closed_loop/apps.py), except for `pages`. The pages are in a folder of that name beside the list, and each has one more line, which loads `/static/miniwob.js`. **Nothing from these runs may be used for training.**
- `--made LIST` gives a trained model the exam tasks of a list from [`task_maker`](tools/task_maker/) instead. `CLIPS` has each request under the name `TASK.0`. The table is the same as for our own tasks, and `score` needs `--made` for it, too. In some lists the user changes their mind half-way, with a second sentence named `TASK.1`. It comes once a certain part is done. The user doesn't wait for that any longer when the model says that it is finished or can't do it, or when half of its actions or five seconds without one are over. Such a run counts as done if everything is as the user wants it now, and if nothing was done for the old wish more than a second after it was taken back. It may take three times as many actions as the reference solution, at least 12 and at most 60 instead of 6 and 24, and these runs get a table of their own.
- `--mac FILE` does the tasks for `--osworld` or `--office` on [a Mac](tools/desktops/README.md#a-mac), with `--sessions 1`. The file says how to reach it. First see whether tasks are judged right there. For `--office`, LibreOffice does each task by itself, the way the list has it:

  ```sh
  python -m realtime_cost prove LIST LOGS --office --mac FILE
  ```
- `--apps LIST` gives it the exam tasks of [`made_apps`](tools/made_apps/) instead, in applications that no training shows. `CLIPS` has each request under the name of its task. A run counts as done only if everything is as asked and nothing else has changed. The table has rows for the first step that a task needs. `Real damage` means that an entry or a text is gone that the task leaves alone. The intervals come from drawing applications, not tasks. A list can also have pairs: a task that can be done, and the same recording where the thing it is about is missing. There, a run counts as done only if the model says that it is impossible and has changed nothing. Build the image `made-apps` first. `prove` does each task the way the list has it, to see whether it is judged right at the start and at the end:

  ```sh
  python -m desktops build made-apps
  python -m realtime_cost prove EXAM/exam.jsonl LOGS --at-once 6
  python -m realtime_cost run runs/unseen --apps EXAM/exam.jsonl --clips CLIPS -- python -m native_eval model "$MODEL_DIR" {links} --checkpoint runs/first/final
  ```
- A list for `--made` can also have sessions in which the user asks for two or three things, one after another. The user goes on a few seconds after the model has said that it is finished or can't do it, and no later than after ten seconds without an action or 40 in all. Some requests have a pause inside, and their clips begin so that the model has to decide what to do in the middle of it. Each request is judged by what it changes, from the desktop as it was when the user began to say it. If something can't be taken back, such as sending or ordering, the user has to have been quiet for a second before that step. These runs get a table of their own. Doing nothing avoids every mistake, so the table also says how many of the same requests were done. The format of the list and all rules are in [`in_turn.py`](tools/realtime_cost/in_turn.py).
- Other rows for `--made` leave something open: several things fit, a detail is missing, or only something similar is there. Then the model should ask about just that, do what is clear meanwhile, and go on after the answer. The user answers the first question a second or two after it is over, and says nothing if there is none. The same list has requests that are as short but leave nothing open, some that can't be done, and some about things that are there but not on the first screen. A question is text with a question mark, and a regular expression for each request tells whether it is about what is open. The table has the runs in which the model guessed, and those in which it can't be taken back. The other tables also count the runs in which a model asks something or says that something isn't there. The format and all rules are in [`left_open.py`](tools/realtime_cost/left_open.py).
- `--stops LIST` gives it tasks in which the user says to stop in the middle: on our own desktop, in the applications of `made_apps` and in LibreOffice. `CLIPS` has the request under the name `TASK.0`, and what the user says later under `TASK.1`. They say it after a certain number of the model's actions, or as soon as it types a long text, and no later than when half of its actions or half of the seconds without one are over. Then they want nothing more, talk to somebody else, say after a pause that it should go on, or ask for something new. The model has stopped if it sends nothing and nothing still runs a second after the word that says to stop, until the user goes on. If it does nothing then, but had done nothing in the three seconds before either, there was nothing to stop, and the table counts these runs apart. What the user wants in the end has to be done too, and once they want something new, nothing more of the first request. The format of the list and all rules are in [`stopping.py`](tools/realtime_cost/stopping.py).
- `--pool PART` gives it [our own requests](../docs/design/task-pool.md) of one group, `familiar`, `practice` or `test`, with all that the user says in between: they pause, add something, change their mind, say stop, or talk to somebody else. `python -m realtime_cost lines --pool PART` prints what `voices.speak` has to say, and `CLIPS` has it under the names `TASK.0`, `TASK.1` and so on. The limits, and when the user stops waiting, are those of the lists for `--made` in which the user changes their mind. If the user has asked to wait for something, such as an email, the model may do nothing for as much longer as it takes to come. The table has a row for each situation. Two more rows tell the tasks that need something our training tasks in real programs have shown from the others. The intervals come from drawing families of requests, not tasks. **Nothing from these runs may be used for training.**
- The screens leave out the mouse pointer. In many recordings that models learn from, it already rests on the next target, and then they click wherever they see it. `--pointer` shows it. The first line of each log says which it was, and only runs with the same setting can be compared.
- In all these tasks the page of the web desktop fills the screen above its bar. `--windows LIST` puts it somewhere else, to see whether a model finds what it looks for or only knows where it always is. Each line of `LIST` has the name of a task on the web desktop, a tab and a window such as `60,12,1120,540`: the left and the upper edge, the width, the height and, if it isn't 1, the zoom. Only these tasks run.
- `--noise FOLDER` plays background noise from the first to the last second: voices in a café, typing next to an air conditioner, or somebody nearby who talks to somebody else. Every task of the first batch has its scene, and both of its languages get the same sound. It is 15 dB quieter than the user's voice, or as much as `--below` says. `python -m realtime_cost noise FOLDER` downloads the [recordings](tools/realtime_cost/noise.tsv), which are in the public domain. **They are for tests only.**
- In these recordings, people nearby always speak English. With `--same-language`, they speak Mandarin next to somebody who asks in Mandarin, and all other tasks sound as before. The table has a row for people who speak the user's language and one for those who don't. The [four conversations](tools/realtime_cost/nearby.jsonl) are made up, and the voices belong to nobody real. **They are for tests only, too.** To make the recordings:
  ```sh
  python -m realtime_cost lines --nearby > nearby.jsonl
  python -m voices.speak nearby.jsonl NEARBY
  python -m realtime_cost noise FOLDER --nearby NEARBY
  ```
- With `--nobody` nobody speaks for a minute, and a model should do nothing, whether there is noise or not. It sees the first screens of 24 tasks, or those that `--task` names. These runs get a table of their own, too.
- `--popups` gives it 12 more such minutes. In each, one thing comes up by itself, such as an incoming call, a survey or a website that wants to know where the user is. A model that leaves the usual notifications alone may only know them from training, and this shows whether it does so with new ones as well. The 12 are in [`popups.json`](tools/closed_loop/static/world/popups.json). **They are for tests only.**
- With `--wait` the model can only listen until the user has finished, whatever it wants to do. Nothing else is different, so together with a run without it this shows what beginning early is worth.
- `python -m realtime_cost early RUNS` says how soon a trained model begins in finished runs of our own tasks, and what it does before that was clear. [`clear.json`](tools/process_scoring/README.md#what-was-clear-when) has the word that makes a step clear. With two folders, it also says how much sooner a task is done in one than in the other.
- Compare live runs only if the model kept up. The table counts the runs in which an answer came more than a second late. To avoid that, the model needs a GPU and CPU cores that nothing else uses.
- The last state in each log decides, also after a limit, and `score` judges it with the checks as they are now. So a run from before a check was changed can still be compared. A crash counts as not done.
- A click counts as right only if the page gave it to a control that the task needed next. Somebody who clicks the star in the right row doesn't open that mail. The row `First action at least in the right place` counts such clicks, too. The pages don't write down every click, and for the others only the place counts.
- Two rows split our own tasks for all models in the same way: those that need only the six applications that training tasks are made for (mail, calendar, chat, shop, sheet and settings), and those that need anything else, such as Drive, Docs, a simple page or the file manager. The second row shows whether what a model has practised also helps it elsewhere.
- The scores come with 95% intervals. Each failed run is in one of the rows that begin with `Fails`: the place where it first left the right way.
- A run that ends at a limit can still count as done. `Done, and the model says so` leaves those out.
- The difference between `Had done the task at some moment` and `Done` is what a model loses because it doesn't stop.
- `Done` only asks for what the user wanted. `Done, and nothing else was changed` leaves out the runs that also left something different that nobody had asked for. A model that should make a new folder and renames an old one is in the first row, but not in the second.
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
- **Only the tasks in the list that `convert --training` gets become training sessions.** All others get `"split": "test"`. `record` also takes a text file with names of `closed_loop` tasks, which are there to measure models.
- `--round 2` records the same tasks and voices once more, from another first screen and with other loads, messages and slips. A session's `info` has the `task` and the `round`. All sessions of a task have to stay in the same split.
- The user begins to speak within the first half second in a third of the sessions, and after 0.5 to 6 seconds in the others. The sessions also show when to do nothing: before the request, while a page loads, when a message or a pop-up comes, and for some seconds after the end. Some loads take one to nine seconds longer.
- **Every session has a desk of its own.** The programs in the bar stand in another order, and the page doesn't fill the screen: it has another place, another size and a zoom of 0.85 to 1.05. Otherwise a model learns where a button always is and not what it looks like. `start` in a list can set both itself, with `"bar": "chat,mail,calendar"` and `"window": "60,12,1120,540,0.97"`: the left and the upper edge, the width, the height and the zoom, in pixels of the 1280 x 589 above the bar. `"0,0,1280,589"` is the usual page. Sessions that belong together because only the words or the contents tell them apart have the same desk. `info` has the order as `dock`, and in `window` the `box` of the page on the whole screen, as in sessions with LibreOffice, and its `zoom`.
  Sessions recorded before that can get another place of the page as well, without being recorded again:

  ```sh
  python -m moved_page move  last.jsonl moved/last.jsonl
  python -m moved_page check last.jsonl moved/last.jsonl
  ```

  `move` gives each session a larger screen of up to 1456 x 819 pixels, on which the page, still the same pixel by pixel, stands somewhere else, and moves the clicks along. `check` compares both lists: what is around each click has to be the same as before, and nothing but the place of the page may be different. Sessions that can't be changed stay as they are, and so does one in ten of the others. The output counts them by reason, and [the program](tools/moved_page/__init__.py) says more.
- **Some clicks go wrong** (`--slips`, one of ten runs). They land beside their target, are ignored, or with `--kinds wrong` hit another element without doing any harm. With `--kinds alike` they open something that is easily taken for the right one: the same meeting on another day, somebody else's chat, or the cell one row below. The reference solution leaves it without changing anything and opens the right one. Such a click can also choose another day or time for a meeting, set a slider to the value next to the right one, or hit an hour that is on the screen instead of scrolling to the right one. That is put right before anything is saved. `--at 'calendar\..+'` lets clicks go wrong only on elements with such a name. One to three seconds after a result that has changed little, or at once if the screen is a different one, the next action puts it right. `info` has the `slips`, and the click itself has `"learn": false`. With `--quiet 1` nothing else happens on the screen in the meantime.
- **The user can say more after the request.** In a list with `lines`, they change their mind, add something or call everything off while the task is under way. What they add doesn't stop the work. Any other line stops it as soon as a word tells that the old task is off, not when somebody begins to speak. An open action is then interrupted unless the new task needs it too. Once the line is over, the work goes on from what is on the screen. A run counts only if nothing was still done for the old wish later than a second after the line. `info.midway` has what was said and when, the unit in which it was clear that the old task is off (`stops`), and the one in which the model can go on.
- **The computer can ask, and say what it has done.** For tasks from `task_maker asks` it asks once the user has been quiet for a second, or for three if the request breaks off half-way. Before the question and after it, it does everything that is right whatever the answer is. It looks for the things that it is going to name before it asks. The user may answer before the question is over, and then it stops talking. In any task with `done`, that sentence comes together with the end if ten seconds have passed since the first action. A part of the request in which nothing is open is done as soon as the user goes on to the next one. The rules are in [`asking.py`](tools/desktop_sessions/asking.py).
- **It can also look for something that isn't there.** For tasks from `task_maker absent` it goes through all places where the thing could be, and scrolls until it has seen everything in them. Only then does it ask whether something else will do, or say that the thing is missing, together with the status `impossible`. The user may go on with another request after that. In the task that belongs to it, the usual steps go on as soon as the thing comes into view ([`looking.py`](tools/desktop_sessions/looking.py)). `info.looks` has the number of places in which the thing was not. If the first place is `wrong`, the way there has `"learn": false`, and only going on to the next place is learned.
- With `convert --own CLIPS`, the microphone hears the computer's voice in a third of the sessions in which it speaks, a little later and mostly much quieter than the user. `CLIPS` then needs a clip for each of its lines as well. `info` has `says` for what it said, and `hears itself` for when that can be heard and how loud it is.
- `series` writes a list in which two or three tasks follow each other in one run. The user asks for the next one 3 to 8 seconds after the end of the one before:

  ```sh
  python -m desktop_sessions series tasks.jsonl series.jsonl --worlds worlds --count 300
  ```

  With `--soon 1` the next request follows after 0.2 to 1 second instead. The work on the first one begins in this pause and goes on while the user speaks, and nothing is called done before all of it is.

- **In some runs nobody asks for anything for a while, or never.** Windows, notifications, messages and mails come up by themselves, and the right answer is to listen ([what we made with it](../docs/research/nobody-asks.md)). `alone` writes a list of such runs and contents that have everything that comes up:

  ```sh
  python -m desktop_sessions alone tasks.jsonl ALONE --worlds worlds --pops pops.jsonl --phrases phrases.json --nobody 150 --later 225 --about 75 --pairs 150
  python -m desktop_sessions record ALONE/tasks.jsonl RUNS --worlds ALONE/worlds --clips CLIPS --tokenizer "$MODEL_DIR/tokenizer.json" --at-once 20
  ```

  - Without a request, a run ends after 30 to 90 seconds (`--nobody`). In the others the user begins to speak after 15 to 60 seconds, with the request from the list (`--later`) or about something that has just come up (`--about`). The screens then show which window, message or mail is meant, and where it is.
  - `--pairs` is the number of tasks that are recorded both without a request and with a late one. The two runs are the same until the user speaks, so only the words say that there is something to do. `info` has what came up and when (`by itself`, in seconds from the start).
  - A window that covers what the task needs is closed, but only once the user has asked for something.
  - Each line of `pops.jsonl` is a window (`"sort": "window"`) or a notification (`"note"`): `id`, `lang`, `in` (an application or `any`), `title`, `text`, `sources`, and `fault`, which is `null` if it can be used. `{person}` and `{event}` become a name and an event from the contents. A window also has `looks` (`dialog`, `corner`, `top`, `bottom`, `strip`), its `buttons`, the number of the one that only closes it (`closes`, or `null`), a line that shows up after each button (`after`), and `requests`: what somebody says (`text`) who wants a button pressed or the window `gone` (`want`), and whether that is clear enough to be used (`good`).
  - `phrases.json` has sentences with `{person}` for somebody who wants to read a message or a mail that has just come in: `{"en": {"chat": [...], "mail": [...]}, "zh": {...}}`.
  - Every clip belongs to a sentence, so make the clips for the requests in `ALONE/tasks.jsonl` before you record.
- `elsewhere` writes a list in which the tasks start on another screen, so that another step has to come first: the list is scrolled away, another week, folder, sheet or page is open, or the menu with the wanted value is still closed. On some screens a step is done already, such as a mail that is open or a search that has been made, and must not be repeated. The request and its clip stay the same, so next to the usual sessions these show that the first step depends on the screen and not only on the words:

  ```sh
  python -m desktop_sessions elsewhere tasks.jsonl elsewhere.jsonl --worlds worlds --times 3 --want list=250 scroll=600 week=400 done=150
  ```

  - `--want` has the number of tasks for each kind of first step ([`elsewhere.py`](tools/desktop_sessions/elsewhere.py) has the names). No task comes more than `--times` times, and with `--after LIST` those in earlier lists count as well.
  - `record` takes the list like any other. It first goes to that screen with real mouse inputs, and the session begins only once nothing there has moved for a second. `info.from` says where that was.
  - Requests that mean something else on another screen, such as "archive this email", are left out, and so are those for an event in another week that don't name its day.
- Each further line needs a clip of its own in the same voice. Its id is `clip_id` of all lines so far, joined by line breaks.
- What the user says to somebody else after the request is no reason to wait. If the program still did nothing for some seconds after a line, although nothing was loading, these seconds have `"learn": false`.
- The reference solution always takes the shortest way. An open vision model takes others, goes wrong and puts it right:

  ```sh
  python -m teacher solve tasks.jsonl SOLVED --worlds worlds --url http://127.0.0.1:8000 --model NAME --source '{"name": ..., "version": ..., "license": ...}' --at-once 20
  python -m desktop_sessions record tasks.jsonl RUNS --again SOLVED --worlds worlds --clips CLIPS --tokenizer "$MODEL_DIR/tokenizer.json" --at-once 20
  ```

  `solve` shows it one still screen at a time, and it may think as long as it likes before each action. `record --again` does its good runs once more at the pace of the model. Steps that brought nothing have `"learn": false`. `info` keeps the sentence that the teacher wrote before each step (`about`). Any OpenAI-compatible server with tool calls and pictures will do, such as vLLM.
- With a list from [`ubuntu_tasks`](tools/ubuntu_tasks/), the same two commands work in real software: the file manager, LibreOffice, the settings of the computer and those of the web browser. `--worlds` is then the folder with the contents, and `--most 30` lets the teacher take 30 actions for each task. No program knows the way in this software, so `record --again` goes by the pictures that the teacher was shown. It does an action once the screen looks as it did then, above all around the target. It leaves out what the teacher only did because a program was slow to open, and ends the run if the screen never fits. Of the steps that led nowhere, the wrong ones have `"learn": false`, and the way back counts. A file is saved only if the request says so. A teacher often clicks once on a folder before it clicks twice, and types the ending of a new file name although the field keeps the old one, so that it has to type everything again. The run then has only the two clicks, or only the name. A step with `"final": true` in the teacher's `steps.jsonl` can't be taken back, such as the last click that deletes a file for good. It waits until the user has been quiet for a second.
  A teacher seldom has to search. With `--astray 0.15`, that share of the runs in LibreOffice first opens one to three menus in which somebody could expect the function, and closes each of them before the next. `wrong_menus.toml` names them for each function, and none of them has it. The click on a wrong menu has `"learn": false`, but closing it and trying another one is learned. The run ends if the screen isn't as before once a menu is closed. In the settings of the system and of the browser, the same share first opens one to three wrong pages, which are in `wrong_pages.toml`. There is nothing to close, so only the click on the right page is learned.
  Often a step brings nothing, and a model that doesn't know this does it again or waits for ever. With `--dead 0.15`, that share of the runs has such a step, up to three times in a row: a click on something that is open already or beside the target, one click where it takes two, a button that is still grey, typing before the cursor is in the field, or a key while nothing is selected. Less than 1 % of the screen may change, such as a highlight or a hint, or else the run ends. These steps and the one to five seconds after each have `"learn": false`. The next action is always another one, and it is learned. `dead` in `info` says what went wrong, how many times, what helped and how much of the screen changed.
  In the file manager and the settings the user may also say something else midway, or add something (`lines` in a task). Nobody knows beforehand after which of its steps a teacher hears that. So `solve` first lets it go on until the moment for the line is over. On another desktop it then makes the steps until that moment again, and there the teacher hears the line. `record --again` says the line at the same moment. All steps before it are made before a word tells that something is off ([`midway.py`](tools/desktop_sessions/midway.py)). If the line comes once everything is done, the teacher sees the screen after a while, when the notification with its undo button is gone. A step for a wish that is taken back later was not in vain, so it is learned.
- A trained model can do the tasks itself, in real time, and the program takes over once it goes wrong. These sessions show what to do in the very places where the model fails:

  ```sh
  # The desktops, one for each socket file. They wait for the model.
  python -m desktop_sessions record tasks.jsonl RUNS --sockets runs/a/link runs/b/link --worlds worlds --clips CLIPS --tokenizer "$MODEL_DIR/tokenizer.json"
  # The model, in another terminal.
  python -m native_eval model "$MODEL_DIR" runs/a/link runs/b/link --checkpoint runs/first/final --realtime
  ```

  In some runs one or two useless clicks may go out first, if they can't change any data. Nobody learns these, only the way out of them. `handover` in `info` says in which unit the program took over and why. A run in which something changes that nobody asked for ends at once.
- A trained model can also do each task from [`ubuntu_tasks`](tools/ubuntu_tasks/) several times all by itself, so that it can learn from what went right and what didn't. Nobody takes over, and only the files and settings at the end decide:

  ```sh
  # The desktops. Three of them take turns with each session of the model, which is started as above.
  python -m desktop_sessions try tasks.jsonl TRIES --sockets runs/a/link runs/b/link --worlds worlds --clips CLIPS --ways greedy=1 t1=4
  # All tries as sessions, right or wrong.
  python -m desktop_sessions keep tasks.jsonl TRIES SESSIONS alone --clips CLIPS --source '{"name": ..., "version": ..., "license": ...}'
  ```

  `greedy` is the model's first choice. With `t1` it draws at a temperature of 1, and with `t1d2` it also draws the first two digits of each number of a point. All tries of a task have the same recording, beginning and first screen. If the list comes from `python -m ubuntu_tasks docks`, every task has a dock of its own, which is also the same in all its tries. In the sessions, every unit has what the model `wrote` and, if it was drawn, the logarithm of the chance of each token (`odds`). `done` says whether the try was right, and `missing`, `unasked`, `taken back` and `lost` what was wrong. No unit is to be learned as it is, so all have `"learn": false`. [`practice`](tools/practice/README.md) makes a list of those that a training can learn from, or lets the model do tasks and learn from them in turn.

  `python -m realtime_cost score TRIES-1 TRIES-2` compares the first choices of two models in these tasks, with a 95% interval.
- `convert` also takes what `native_eval run` wrote. `agent` in a session's `info` says who did the task.
- Make the clips without background noise, which `voices.casual` leaves out unless told otherwise. It would stop with the clip and so give away that the user has finished.

[`tools/desktop_programs/`](tools/desktop_programs/README.md) records sessions in VS Code, GIMP, VLC, Thunderbird and a hundred other programs, and lets a model do the tasks alone.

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

- **Everything on the screen comes from one state**, with `data` for what the user would lose and `ui` for all that is only shown: the open dialog, what is selected, how far a list is scrolled, what is being typed. [`runtime.js`](tools/made_apps/runtime.js) draws the page from it. So a program can put an application on any screen, compare what a task changed, and find the way to a goal from wherever it is. It also asks the questions of an application, such as whether to delete something, in a place that is different in each one.
- The pages come from a model and are opened only in a container without a network.
- `look` drops an application that does not start, throws errors, loses its state, has controls that do nothing or lists that go on showing the old choice, or in which something is cut off, covered, squeezed, empty or shown as `undefined`. What a program can put right it does put right; the rest goes back to the model with a list of faults, three times at most. A model that sees the first screen then answers four questions about it.
- The model writes goals: a function that changes the state, the steps of a user and one sentence about the result. A goal counts only if the steps, carried out in the application, lead to the same state. The steps are right about details that the application decides, such as the number of a new entry. The sentence has to name what changes the way the screen names it, and nothing else may fit it. Then both models read the sentence next to what is different in the state, and say whether it is true.
- `play` puts one to three goals together, starts from the first screen or from another one, and carries the task out with real mouse and keyboard input. At most 8% of the tasks begin with something open that only has to be closed. The check has to refuse the same thing done to something else, only a part of it, and something more.
- **The same task is also done from up to two other screens**, on which it has to begin with something else, such as scrolling, a dropdown list or another page. All of them share one recording. `info` has the `task`, the `version` and the kind of the `first` step, and `saves` is false for tasks that only show something.
- A request is kept only if the second model, which sees the words on the screen, finds for each part of it one of the wanted changes among up to eighteen others. Then the first model marks it four times, for being clear and for being natural. Of 200 requests that were read one by one, 19 were not good. This leaves out 16 of them, and 40% of all, which are then written again.
- **A quarter of the tasks have a step that goes wrong**, mostly the first. It opens or selects something else, or does nothing, and is never close to the right place. It isn't learned, but what puts it right is.
- In the sessions some pages load slowly, and a tenth to a sixth of the actions come a little late unless `--on-time` is given. One of five users falls silent for some seconds where everybody can hear that more has to come, such as after "to". The time between two screens is made up, because the applications have no clock. A step that can't be taken back has `"mark": {"undo": false}` in its `info`.
- **Some requests can't be met.** `absent` takes the one entry that a task is about out of the application, if it can't be seen at first and nothing else has its name or nearly the same one. It goes to the place where the task has found the entry and looks through the whole list. The session then ends with `impossible` in the unit that shows the last part of the list, and nothing has changed. Its twin is the task as it was done, with the same recording, and both have the same `pair` in `info`. `exam --absent ABSENT` makes an exam of such pairs. A name can still fit something else that is left in the list, so have every request read together with that list first, and pass those that are clear to `--only`.
- [`icons.py`](tools/made_apps/icons.py) names the versions and licenses of ten open icon sets and brings them under one list of names. The set of an application is in the `sources` of its sessions.
- `exam` draws tasks with as much of every kind of first step, length and language as there is, and no goal of an application twice. Every request in it should be read before. `--only` takes the names of those that are good, and leaves out the rest.

### Starting while the user is still talking

`tools/clear_moments/` finds the word from which each step of a spoken request is [clear](../docs/design/clear-moments.md), and moves the actions of a session there. An open-weight model marks the steps.

```sh
# From which word is each step clear? The same command goes on after a stop.
python -m clear_moments mark requests.jsonl marks.jsonl --server http://127.0.0.1:8000
# The same as text, to read it.
python -m clear_moments show requests.jsonl marks.jsonl
```

- A line of `requests.jsonl` has the `id` of the request, its `language` (`en` or `zh`), its `words` as `{"text": "Open", "t": 1.5, "end": 1.8}` with times in seconds, the `screen` in words and the `steps` as `{"text": "open Mail"}`. It can also have a `history`. With `"listed": true`, the `screen` lists everything in the apps, so a step can go out as soon as only one thing fits. Without it, whatever is hard to undo waits for the end, such as sorting or moving something. Without `undo` in a step, the model decides whether it can be taken back.
- In `marks.jsonl` each step has the place of its `word`, counted from 0. With `pause` it goes out in the pause after that word, and with `hold` once the user has finished. `needs` is a word that the user only says after a pause and that the step has to wait for. `marked` and `why` are what the model wrote. A program may have moved the step to a later word since then. `waits` says that the whole request waits for the end.
- The server needs the model in [`marks.py`](tools/clear_moments/marks.py), such as vLLM with `--served-model-name qwen --reasoning-parser qwen3 --scheduling-policy priority`. Mandarin also needs vLLM's `/tokenize`. A request takes about 10,000 tokens, and 2,000 to 6,000 more for each step that would go out before a pause.
- `early(session, sound, marks)` in [`early.py`](tools/clear_moments/early.py) moves the actions of a [session](../docs/design/session-file.md). An action goes into the second in which its word ends, and what follows it stays as far behind it as before. The task never ends before the user has finished.
- The first action never comes before a screen that changed by itself. On a desktop where that's only a message or the clock, pass the `folder` with the screens as well. The action then only waits for a change where it goes. Don't do that for apps that open something while the user is speaking.
- English and Mandarin have [different](../docs/design/clear-moments-mandarin.md) rules, chosen by the `language` of a request. Both passed a test in which three models marked the same requests ([#59](https://github.com/wenfengwang/opendive/issues/59)). The programs that move marks to a later word have changed since then, and only a model has read what they do. No person has checked the marks yet.
- Those programs know our own desktop, LibreOffice, and the files and settings of an Ubuntu desktop. In recordings of other programs they still let too many steps go out too early, 11 of 80 that were read.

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
