# Does Qwen3-Omni close the loop on a real desktop?

[Which open model should sit behind the sd endpoint?](explore-d-bases.md) · [Server README](../../server/README.md)

**December 16, 2026 · harness in `server/tools/closed_loop/` · episode rows and tables in `server/results/explore_h/`**

Track D showed that Qwen3-Omni-30B-A3B puts the first click in the target 91% to 100% of the time, but every one of those numbers is a single step on a static page. This note measures what D could not: the model watches a live screen, hears a spoken task, its commands are applied to a real desktop, the screen changes, and a checker reads the application state to say whether the task was done.

## Verdict

- **A closed-loop harness now exists and is reproducible.** A virtual 1280x720 Linux desktop with real applications (Chromium, a text editor, a file manager) feeds the unchanged sd engine over WebRTC (15 fps video, Piper speech), the commands that come back are applied with xdotool, and success is read from the application's own state. 2,080 model episodes were run on the Qwen3-Omni service of track F, and 432 more with a scripted stand-in to check the harness.
- **Qwen3-Omni with D's prompt completes 68% of 320 headline episodes** (218/320, Wilson 95% [63%, 73%]; 32 tasks, 10 repetitions each, temperature 0.2). By tier: single-step 74% [66%, 81%], two to three steps 55% [45%, 64%], scroll or search 48% [33%, 63%], moving or timed targets 100% [91%, 100%]. English 72% [64%, 78%], Chinese 64% [57%, 71%].
- **The first command is mostly right and the loop is what fails.** The first graded command of an episode is correct in 275/320 = 86% [82%, 89%] (single-step 140/140). The task was done at some point in 79% [74%, 83%] of the episodes but still done at the end in 68%. In 28% of the episodes the model repeated a command that had already worked, 21% looped (a repeat of a repeat), and the largest failure group is "kept acting after the task was done" (30% of failures). The model answers `none` after a result only 7% of the time with D's prompt.
- **Pause control: the cost of being live is zero on the headline set and large when the window is short.** Frozen vs live on the same 320 episodes: 67% vs 68% (paired, 22 vs 17 discordant episodes, McNemar p = 0.52). The headline dynamic tasks have loose windows (a dialog open for 2 s, a button at 70 px/s). On a six-task ladder with tighter windows, live success is 57% [44%, 68%] and frozen success is 100% [94%, 100%] (0 vs 26 discordant pairs, p < 0.001). The response time that decides this is about 1.0 s from the end of the speech to the command landing, of which 0.5 s is the silence window the adapter waits for.
- **The decision frame is the wrong frame for events during the silence window.** `TurnBackend` keeps only the newest frame, so a dialog that closes 0.6 s after the request ends is seen only if the model call starts before that. In the ladder, `ladder_dialog_1100` fails 10/10 live and 0/10 frozen with a correct first decision from a frame that still showed the dialog: the command lands 0.4 s after the dialog closed. That is a latency cost the engine can change.
- **The freshness gate changes little here.** With the gate, without it, and with the macOS client's own gate alone, success is 71%, 69% and 65% on the same 160 episodes. 88% of the commands the gate dropped that were right when decided were repeats of a command that had already been applied.
- **Prompt text moves the failure mode more than the success rate.** A reminder appended to every command-result text cut commands per episode from 21.0 to 4.5 and repeated-command episodes from 28% to 9%, with success 71% [66%, 76%] against 68% (paired p = 0.34, not established). The same variant made single-click requests for "open the folder" stop at the click (2/20 against 17/20).

## What was built

`server/tools/closed_loop/` is a closed-loop harness. The virtual desktop plays the Mac: its screen is sent to the real engine as 15 fps WebRTC video, the Piper speech as audio, the commands that come back are applied to the desktop and answered over the data channel, and a checker reads the application state.

| Part | What it is |
| --- | --- |
| Desktop | Xvfb 1280x720x24, openbox, screen capture with `mss` and a drawn mouse cursor at the last pointer position; one desktop per worker, three workers per condition, conditions side by side |
| Applications | Chromium 159 (Chrome for Testing, Playwright build) with six local pages, Mousepad 0.6.1 (text editor), PCManFM 1.3.2 (file manager). Capture is `mss` in process, not ffmpeg x11grab. Not used: Firefox (snap only), gedit; galculator was installed but the calculator task is a page |
| Input | `xdotool`: mousemove, click with repeat and button, key, type, scroll as buttons 4/5/6/7. macOS words are mapped: cmd is ctrl, option is alt. Coordinates are frame pixels and used as they are |
| Video and audio | `ScreenTrack` (15 fps, RTP time from the frame clock) and `SpeechTrack` (Piper `en_US-lessac-medium` and `zh_CN-huayan-medium`, 16 kHz repeated to 48 kHz after 4 s of lead) into the unchanged `SimClient` |
| Server and model | `sd_server.app` and the unit loop of `engine.py`, 0.25 s units, `TurnBackend` (2 silent units, D's adapter) over `OpenAIChat` to Qwen3-Omni on port 8000 (D's prompt `prompt_wait.txt`, temperature 0.2, 64 max tokens) |
| Client | applies each `ready` command in order, answers `computer.command.results` (`succeeded`, `failed`, `skipped` with `stale_context`), drops stale commands |
| Truth | a local web server (`world.py`): pages report their state and the rectangles of named elements to `/state` and follow a world clock from `/vt`; Mousepad and PCManFM are polled for the file content and the window title |

Software on the GPU machine is in `results/explore_h/environment.txt`. The vLLM service was started and owned by track F (bf16, `--max-model-len 16384`, `--gpu-memory-utilization 0.70`, shared with F's own experiments).

**How an episode runs.** The page or application is started, the world clock is set so that world time 0 is the end of the spoken request, and the client connects. After 4 s of lead the speech plays. The episode ends 3 s after the last command was applied (not before 2 s after the speech), 10 s after the speech if no command came, or 25 s after the speech. Success is the checker on the final state; "done at some point" is the checker on any recorded state after the speech.

**Frame timestamps are right.** The capture time the server stamps on a command (from RTCP Sender Reports) is 5.9 ms (median), 12 ms (p95) and 25 ms (maximum) away from the wall time at which the client produced that frame, over the 13,835 commands for which the client logged it (the logging was added after the first runs started).

**World clock and the pause control.** World time drives everything on a page that moves without input (a dialog that opens and closes, a button that slides, a banner). The frozen condition pauses the world clock for the duration of every model call and resumes it when the answer is complete, as LiveWorldBench pauses reasoning and screenshots; the 0.5 s silence window before a call and the execution of commands run in world time. Pages that change only when clicked behave the same live and frozen, so only the timed tasks can show a difference.

**The freshness gate.** Each command carries the capture time of the frame it was decided from. The client has three modes. `boundary` (default for the runs) applies the macOS `LiveActionGate` (via its Python port) and one rule of this harness: after a command that acts has been applied, a command decided from a frame captured before that moment, in an earlier decision, is dropped with `skipped`/`stale_context`; commands of one decision share a frame and all run. `swift` is the macOS gate alone, which only reacts to user control, drawings and display switches. `off` never drops. The `boundary` rule is this harness's reading of "client_action_freshness"; the macOS client's own gate does not contain it.

## Tasks and checkers

32 headline tasks (16 task types, each in English and Chinese, sentences spoken by Piper), 4 diagnostic tasks and 6 latency-ladder tasks. Each task has a checker that reads the application state, and a function that says which inputs advance the task at a given moment (B(t) below). Neither uses the model.

| Tier | Task type | English request | Application | Success checker |
| --- | --- | --- | --- | --- |
| single | `form_send` | Please click the Send button. | form page | the page's submitted state is set and Reset was not used |
| single | `form_reset` | Please click the Reset button. | form page, prefilled | all fields empty and nothing was submitted |
| single | `files_open` | Open the Photos folder. | PCManFM | the window title is the folder |
| single | `settings_dark` | Please turn on dark mode. | settings page, six switches | exactly the dark switch changed |
| single | `shop_add` | Add the headphones to the cart. | shop page | the cart is exactly one pair of headphones |
| single | `shop_checkout` | Please click Checkout. | shop page, two items in the cart | checkout state set |
| single | `todo_check2` | Check off the second task. | to-do page | exactly the second item is checked |
| multi | `form_name` | Type Anna into the name field, then click Send. | form page | submitted name equals the request |
| multi | `shop_sort` | Sort the products by price, from low to high. | shop page, drop-down | sort order is low to high |
| multi | `todo_add` | Add a task called buy milk. | to-do page | exactly one new item with that text |
| multi | `editor_line` | Type hello world in the editor and save the file. | Mousepad | the saved file holds the text |
| multi | `calc_sum` | Calculate twelve plus seven. | calculator page | the display shows 19 after an equals |
| scroll | `long_accept` | Scroll down to the bottom and click the Accept button. | long page | accepted state set |
| scroll | `table_delete` | Delete Peter from the team members list. | 24-row table | that name is gone and 23 rows remain |
| dynamic | `dyn_slide` | Click the red Start button. | a button sliding at 70 px/s next to a Quit button | Start was clicked and Quit was not |
| dynamic | `dyn_dialog` | Click Stay signed in. | a dialog open for 2 s from 0.5 s before the request ends | the stay state set |

The Chinese sentences are the same requests (glossed as `Please click the Submit button.`, `Open the Pictures folder.`, and so on); the pages and the file manager are shown in Chinese for them, and the editor and calculator tasks type or compute the Chinese equivalent (glossed as `hello world`, `twelve plus seven`). Text is compared without case, punctuation or spacing.

Diagnostic tasks (not in the headline numbers): `diag_slide_fast` (the sliding button at 220 px/s) and `diag_banner` ("when the new message banner shows up, dismiss it", the banner appears 3 s after the request), each in both languages. Latency-ladder tasks (English): the dialog open for 1,100, 1,400 or 1,700 ms and the sliding button at 150, 220 or 300 px/s.

## How commands are graded

For a command decided from the frame captured at t_s and applied at t_i, B(t) is the set of inputs that advance the task at time t (a click inside a named element, a text, a key, a scroll direction), read from the application state and the element rectangles at that time.

| Class | Definition here |
| --- | --- |
| correct | the command is in B(t_i): it was right when it landed |
| wrong | it is in neither B(t_s) nor B(t_i): the model asked for something that did not advance the task. Subtype `after_done`: the task was already done when it landed |
| late | it is not in B(t_i) but was in B(t_s): the model decided right and the world moved on, or the freshness gate dropped it. A drop uses the time it was dropped as t_i. Reported by cause: the world moved on, dropped as stale, or a repeat of a command that had already been applied (the frame it was decided from showed the old state) |
| missed | a span after the request ended in which B was not empty and no graded command was applied. Counted per window, not per command |
| slow | a flag on correct commands that landed more than 1.5 s after their frame was captured |

A **repeat** is an executed command equal to one of the previous six executed commands (same click within 12 px, same text, same key, same scroll direction) while the task state had not changed in between. A **loop** is two or more repeats in a row. `wait`, `say` and `finish` are not graded. Tables are produced by `python -m closed_loop.report`; `closed_loop.regrade` recomputes every grade from the stored histories after a rule changes, and all numbers here are from the regraded files.

## Results: the headline set

Live, gate `boundary`, D's prompt, 0.25 s units, 2 silent units, temperature 0.2. Every cell is episodes with the Wilson 95% interval. Full tables are in `results/explore_h/tables/live.md`.

| Tier | Episodes | Success at the end | Done at some point | Median time to done after the request (s) | Commands per episode | Episodes with a repeat | Gate drops / commands |
| --- | --- | --- | --- | --- | --- | --- | --- |
| single | 140 | 104/140 = 74% [66%, 81%] | 137/140 = 98% [94%, 99%] | 0.9 | 7.7 | 24/140 = 17% [12%, 24%] | 94/1,082 = 9% |
| multi | 100 | 55/100 = 55% [45%, 64%] | 56/100 = 56% [46%, 65%] | 1.2 | 32.0 | 28/100 = 28% [20%, 37%] | 916/3,197 = 29% |
| scroll | 40 | 19/40 = 48% [33%, 63%] | 19/40 = 48% [33%, 63%] | 6.5 | 45.5 | 22/40 = 55% [40%, 69%] | 670/1,820 = 37% |
| dynamic | 40 | 40/40 = 100% [91%, 100%] | 40/40 = 100% [91%, 100%] | 0.9 | 15.6 | 15/40 = 38% [24%, 53%] | 4/625 = 1% |
| all | 320 | 218/320 = 68% [63%, 73%] | 252/320 = 79% [74%, 83%] | 1.0 | 21.0 | 89/320 = 28% [23%, 33%] | 1,684/6,724 = 25% |

| Language | Episodes | Success | Done at some point | Loop episodes |
| --- | --- | --- | --- | --- |
| English | 160 | 115/160 = 72% [64%, 78%] | 129/160 = 81% [74%, 86%] | 30/160 = 19% [13%, 26%] |
| Chinese | 160 | 103/160 = 64% [57%, 71%] | 123/160 = 77% [70%, 83%] | 36/160 = 22% [17%, 30%] |

The first graded command of each episode:

| Tier | Correct | Wrong | No command |
| --- | --- | --- | --- |
| single | 140/140 = 100% [97%, 100%] | 0/140 | 0/140 |
| multi | 75/100 = 75% [66%, 82%] | 25/100 = 25% [18%, 34%] | 0/100 |
| scroll | 20/40 = 50% [35%, 65%] | 7/40 = 18% [9%, 32%] | 13/40 = 32% [20%, 48%] |
| dynamic | 40/40 = 100% [91%, 100%] | 0/40 | 0/40 |
| all | 275/320 = 86% [82%, 89%] | 32/320 = 10% [7%, 14%] | 13/320 = 4% [2%, 7%] |

### Per task (10 episodes each, English and Chinese)

| Task | English | Chinese | What goes wrong |
| --- | --- | --- | --- |
| `form_send`, `form_reset`, `shop_checkout` | 10/10 each | 10/10 each | nothing |
| `dyn_slide`, `dyn_dialog` | 10/10 each | 10/10 each | no failures, but 38% of the episodes repeat commands |
| `editor_line` | 10/10 | 10/10 | nothing: type, ctrl+s, stop |
| `long_accept` | 10/10 | 9/10 | scroll in 100 px steps (up to 8 s), one loop |
| `form_name` | 5/10 | 10/10 | English: 4 episodes with a wrong click, 1 with wrong text (in an inspected one the text was typed first, before the field had focus) |
| `calc_sum` | 10/10 | 6/10 | Chinese: one wrong key, three loops of repeated clicks |
| `files_open` | 10/10 | 7/10 | Chinese: two episodes stopped after the first command, one loop |
| `settings_dark` | 8/10 | 8/10 | toggled twice (repeat after the switch was already on) |
| `todo_check2` | 8/10 | 0/10 | Chinese: done at some point 10/10, then toggled back by a repeated click |
| `shop_add` | 0/10 | 3/10 | done at some point 10/10 each; the cart ends with several pairs (32 in one inspected episode) because the click is repeated until the episode ends |
| `shop_sort` | 4/10 | 0/10 | loops on the Sort button, which toggles the menu open and closed |
| `todo_add` | 0/10 | 0/10 | the first command is a `type` in all 20 episodes, before the field has focus, so the text goes nowhere; the click that follows is on the Add button (an inspected episode) with the field still empty, which the grading counts as wrong ("wrong click target" in 9 of 10 episodes per language) |
| `table_delete` | 0/10 | 0/10 | English: answers `none` in 10 of 10 (the row is not on screen); Chinese: a click without scrolling (5), `none` (3), a loop (2) |

The non-idempotent tasks are where repeating hurts: `shop_add`, `todo_check2`, `settings_dark` are done after the first command in 100% of the episodes (`done at some point` column) and are only 15%, 40% and 80% done at the end.

### Failure modes (102 failed headline episodes)

| Failure mode | Episodes | Share | Where |
| --- | --- | --- | --- |
| acted when nothing was needed (kept clicking after the task was done) | 31 | 30% | `shop_add`, `todo_check2` |
| wrong click target | 28 | 27% | `todo_add`, `form_name`, `table_delete` (Chinese), `calc_sum` (Chinese) |
| repeat loop (same command again and again) | 27 | 26% | `shop_sort`, `calc_sum`, `settings_dark` |
| no command at all (answered `none`) | 13 | 13% | `table_delete` |
| stopped early, commands correct but the task not done | 2 | 2% | `files_open` |
| wrong text | 1 | 1% | `form_name` |

"Wrong click target" includes clicking a button whose precondition does not hold (the Add button with the text never typed). The labels are exclusive and applied in the order listed in `report.failure_mode`.

### Command grades (4,909 graded commands, headline)

| Class | Commands | Share |
| --- | --- | --- |
| correct | 882 | 18% [17%, 19%] |
| wrong (not after done) | 1,688 | 34% [33%, 36%] |
| wrong, acted after the task was done | 1,577 | 32% [31%, 33%] |
| late, a repeat of an applied command (including gate drops) | 702 | 14% [13%, 15%] |
| late, dropped by the gate as stale | 60 | 1% [1%, 2%] |
| late, world moved on | 0 | 0% |
| missed windows | 26 | per window, not per command |

On the headline tasks lateness is almost never about speed: 762 late commands, of which 702 are repeats. The commands the model issues because its answer is a list, not because it was slow, dominate: 15% of the 3,340 model answers contain the same line twice (for example `click 774,168` followed by `wait 100` four times), and 7% are `none`.

## Pause control: what being live costs

The same tasks and seeds with the world frozen while the model answers (`freeze`) against live. Pairs are the same task, language and repetition.

| Group | Pairs | Live | Frozen | Only live succeeds | Only frozen succeeds | McNemar p |
| --- | --- | --- | --- | --- | --- | --- |
| single | 140 | 74% [66%, 81%] | 74% [66%, 81%] | 9 | 9 | 1.00 |
| multi | 100 | 55% [45%, 64%] | 49% [39%, 59%] | 13 | 7 | 0.26 |
| scroll | 40 | 48% [33%, 63%] | 50% [35%, 65%] | 0 | 1 | 1.00 |
| dynamic | 40 | 100% [91%, 100%] | 100% [91%, 100%] | 0 | 0 | 1.00 |
| all headline | 320 | 218/320 = 68% [63%, 73%] | 213/320 = 67% [61%, 72%] | 22 | 17 | 0.52 |
| diagnostic (fast slider, banner) | 40 | 12/40 = 30% [18%, 45%] | 20/40 = 50% [35%, 65%] | 2 | 10 | 0.04 |

On the headline tasks the world does not move fast enough for a one-second answer to matter, so live and frozen agree. The diagnostic tasks (chosen after the first look at the data, so read the p-value as exploratory) show the gap.

### The latency ladder

Six English tasks with the window squeezed, 10 episodes each, live against frozen, with the world run at half speed and at twice speed (`tempo_half`, `tempo_double`: world time runs 0.5x and 2x relative to the wall clock, so windows last twice as long or half as long in wall time).

| Task | Frozen | Live | World at 0.5x | World at 2x |
| --- | --- | --- | --- | --- |
| dialog open 1,100 ms | 10/10 = 100% [72%, 100%] | 0/10 = 0% [0%, 28%] | 5/10 = 50% [24%, 76%] | 0/10 |
| dialog open 1,400 ms | 10/10 = 100% | 4/10 = 40% [17%, 69%] | 10/10 = 100% [72%, 100%] | 0/10 |
| dialog open 1,700 ms | 10/10 = 100% | 9/10 = 90% [60%, 98%] | 10/10 = 100% | 0/10 |
| slider 150 px/s | 10/10 = 100% | 6/10 = 60% [31%, 83%] | 8/10 = 80% [49%, 94%] | 9/10 = 90% [60%, 98%] |
| slider 220 px/s | 10/10 = 100% | 9/10 = 90% [60%, 98%] | 8/10 = 80% [49%, 94%] | 5/10 = 50% [24%, 76%] |
| slider 300 px/s | 10/10 = 100% | 6/10 = 60% [31%, 83%] | 7/10 = 70% [40%, 89%] | 6/10 = 60% [31%, 83%] |
| all six | 60/60 = 100% [94%, 100%] | 34/60 = 57% [44%, 68%] | 48/60 = 80% [68%, 88%] | 20/60 = 33% [23%, 46%] |

Frozen against live: 0 vs 26 discordant pairs (p < 0.001). Live against half speed: 7 vs 21 (p = 0.013). Live against double speed: 22 vs 8 (p = 0.016).

How the first command of each episode is graded explains it (`tables/ladder.md`):

- **Dialogs.** The decision frame is captured about 0.35 s after the request ends, the command lands about 1.0 s after (median 0.86 to 0.99 s). A dialog that closes at 0.6 s is still on the frame the model decided from and gone when the click lands: the first command is graded late in 10/10 episodes (`ladder_dialog_1100`), 6/10 (1,400 ms) and 1/10 (1,700 ms). At double speed every window is half as long and the first command is late or wrong in 26 of the 30 dialog episodes (no command in the other 4).
- **Sliders.** The first command is late in 7/10 (150 px/s) and 10/10 (300 px/s) episodes and correct in 3/10 and 0/10: the button has moved by the time the click lands (1.0 to 1.2 s later, 150 to 360 px). The 60% to 90% success on sliders comes from the model repeating the click until it hits, not from the first decision.
- **Live inference time is the whole story only if nothing else changes.** Frozen success is 100% on all six, with the first command landing at the same 1.0 to 1.3 s: the model is right; it is slow compared with the world.

The sustained speed in LiveWorldBench's sense would be the fastest tempo that still passes; here the live world at 1x already fails the 1,100 ms and 1,400 ms dialogs, and the 0.5x world passes all dialogs of 1,400 ms and longer.

## The freshness gate

The same 160 episodes (first five repetitions of every headline task) with the three gate modes:

| Gate | Success | Done at some point | Drops / commands | Episodes with a repeat |
| --- | --- | --- | --- | --- |
| `boundary` (this harness's rule plus the macOS gate) | 114/160 = 71% [64%, 78%] | 128/160 = 80% [73%, 85%] | 576/2,507 = 23% | 43/160 = 27% [21%, 34%] |
| `swift` (the macOS gate alone: never drops here) | 104/160 = 65% [57%, 72%] | 123/160 = 77% [70%, 83%] | 0/3,280 | 52/160 = 32% [26%, 40%] |
| `off` | 111/160 = 69% [62%, 76%] | 127/160 = 79% [72%, 85%] | 0/2,886 | 55/160 = 34% [27%, 42%] |

`boundary` against `swift`: 13 vs 3 discordant episodes, p = 0.021; against `off`: 8 vs 5, p = 0.58. The first difference is the only one in this set that passes 0.05, and it is between two settings that differ in many ways; the plain reading is that the gate does not hurt and may help a little. Of the 1,684 commands the gate dropped in the live runs, 497 were right when decided (30%); 437 of those (88%) repeated a command already applied, 60 were decisions the world had moved past. So the gate mostly removes the model's own repetition, which is a use the protocol did not design it for. A gate that dropped only decisions from frames older than the last applied command, without the repeat rule, would have dropped 60 commands in 320 episodes.

## Variants of the setup

All on the headline tasks, paired with the live run on the same task and repetition.

| Variant | Episodes | Success | Done at some point | Commands per episode | Episodes with a repeat | Paired against live |
| --- | --- | --- | --- | --- | --- | --- |
| live (D's prompt, 0.25 s units, 2 silent units) | 320 | 68% [63%, 73%] | 79% | 21.0 | 28% | |
| prompt with "look at the screen, never repeat, click a field before typing, scroll to find it" (`prompt_closed`) | 320 | 65% [60%, 70%] | 75% | 20.5 | 21% | 43 vs 33 discordant, p = 0.30 |
| the same prompt, plus a reminder appended to every result text (`prompt_reminder`) | 320 | 71% [66%, 76%] | 74% | 4.5 | 9% | 40 vs 50 discordant, p = 0.34 |
| 1 s units, 1 silent unit (D's end-to-end setting for 1 s) | 160 | 58% [50%, 65%] | 64% | 10.1 | 13% | 31 vs 10 discordant, p = 0.001 |

- The prompt variants change which tasks fail more than how many. `todo_add` goes from 0/20 to 16/20 once the prompt says to click a field before typing (`prompt_closed` and `prompt_reminder` both), `todo_check2` from 8/20 to 20/20 and `settings_dark` from 16/20 to 20/20 with the reminder, while `files_open` falls from 17/20 to 7/20 and 2/20, `editor_line` from 20/20 to 10/20 and 13/20, and `long_accept` from 19/20 to 15/20 and 14/20. After a result the model with the reminder writes `none` in 39% of its answers against 7%.
- One-second units are slower to a first command (1.9 s against 0.8 s median) and fail the timed tasks: the dynamic tier falls from 100% to 55% [34%, 74%].
- Only the prompt, the unit length and the gate were varied. The sampling temperature, the model and its history length (three turns) were not.

## Harness validation with a scripted policy

A scripted policy that reads the task's own state (a perfect perceiver) and writes the next command after a fixed latency checks that the harness itself, the gate and the pause control behave. 12 episodes per timed task type and 6 per ladder task, local desktop, latency about the stated value with 0.1 s jitter:

| Task | 0.3 s live | 0.3 s frozen | 1.0 s live | 1.0 s frozen | 2.0 s live | 2.0 s frozen |
| --- | --- | --- | --- | --- | --- | --- |
| `dyn_dialog` (2 s window) | 12/12 | 12/12 | 8/12 | 12/12 | 0/12 | 12/12 |
| dialog 1,700 ms | 6/6 | 6/6 | 0/6 | 6/6 | 0/6 | 6/6 |
| dialog 1,400 ms | 5/6 | 6/6 | 0/6 | 6/6 | 0/6 | 6/6 |
| dialog 1,100 ms | 0/6 | 6/6 | 0/6 | 6/6 | 0/6 | 6/6 |
| `dyn_slide` (70 px/s) | 12/12 | 12/12 | 11/12 | 12/12 | 0/12 | 12/12 |
| `diag_slide_fast` (220 px/s) | 12/12 | 12/12 | 9/12 | 12/12 | 0/12 | 12/12 |
| slider 150 px/s | 6/6 | 6/6 | 4/6 | 6/6 | 0/6 | 6/6 |
| slider 220 px/s | 6/6 | 6/6 | 4/6 | 6/6 | 0/6 | 6/6 |
| slider 300 px/s | 6/6 | 6/6 | 4/6 | 6/6 | 0/6 | 6/6 |

A perfect perceiver is frozen-proof (72/72 in every frozen column) and fails as soon as its answer takes longer than the window. This is the check that the live-versus-frozen gap in the model runs is a latency effect and not an artefact of the pause.

## Latency (shared GPU)

The GPU was shared with track F's experiments, so these times include their load; success rates do not depend on them.

| Quantity | n | p50 | p95 |
| --- | --- | --- | --- |
| model call with speech (ms) | 320 | 451 | 1,948 |
| model call for command results (ms) | 3,020 | 400 | 1,348 |
| first command lands after the end of the speech (s) | 307 | 0.83 | 1.25 |
| frame age when a command lands (ms) | 3,225 | 541 | 1,800 |

9% of the correct commands landed more than 1.5 s after their frame was captured (83 of 882). The first command at 0.83 s is the 0.5 s silence window plus the model call; D measured 0.22 s on an idle card with one silent unit of 0.25 s and a request spoken in one piece.

## Remaining gaps to the sd target

- **No end-of-loop judgement.** The model almost never stops on its own: 93% of its answers hold commands. Success depends on the first commands being right and on the loop ending, and 30% of failures are acting after the task was done. A real sd endpoint knows when to stop; here the adapter relies on the prompt and on the `none` word. A fix belongs in the engine or the adapter (for example end the turn after a results text when the model's answer repeats), and the reminder variant shows the size of what a prompt can do (21.0 to 4.5 commands per episode).
- **Stale decision frame.** `TurnBackend` uses the newest frame at the moment of the call, not the frame at the end of the speech. For anything that disappears during the 0.5 s silence window the model decides on a screen that no longer holds the target. Keeping the frame at the end of the speech, or two frames, is an adapter change and was not tried.
- **Endpointing costs 0.5 s.** The adapter waits for two silent 0.25 s units, so the first command lands about 0.8 s after the speech ends (1.0 s on the ladder); windows of 1.4 s or shorter are lost live and kept frozen. D measured 0.22 s with one silent unit on a request spoken in one piece, and a fixed window that short splits requests that contain a pause. The one-silent-unit setting at 0.25 s was not run in the loop; only the 1 s unit variant was, and it is slower and worse. Whether learned turn-taking would remove the wait is not measured here: no duplex model was evaluated in the loop.
- **Scrolling and searching.** 48% (single run of 10 per language); `table_delete` is 0/20: the model answers `none` in English, where the row is not on screen, or clicks without scrolling. Tasks that require finding an element are not solved by a one-shot reading of the frame.
- **Multi-step state.** Typing before the field has focus is the most common wrong command (`todo_add` 0/20 with D's prompt). The model was prompted to click first in two variants and gets 16/20.
- **A freshness semantic the client does not have.** The macOS client's gate drops commands only for user control, drawings and display switches. This harness added the repeat rule to approximate the stale-frame semantic the server stamps its commands for; what the real client will do with a second command decided from a frame older than the first was not read from a running client.

## What was not verified

- **A real macOS client, real capture, real input.** The "client" is `SimClient` with the macOS gate's Python port; the desktop is Linux with Adwaita and openbox, not macOS at Retina size; xdotool clicks, scroll ticks and typing are not the Mac's. The OpenDive app was not run against this loop.
- **Task difficulty relative to real use.** The pages are written for this evaluation, with large labelled elements; Mousepad and PCManFM are real but simple. DuplexWorld's OSWorld-derived tasks, multi-stage chains, interruptions, "changed my mind" cues and unrelated bystander speech are not covered. The tasks are short single requests.
- **B(t) is hand-written per task.** A command counted wrong because it is not in B(t) may still have been a valid alternative path (for example a keyboard route). The sets include the obvious alternatives (Enter or the button, ctrl+s or the menu) but are not exhaustive.
- **Success on moving targets includes luck.** For the sliding button the model repeats the click until it lands; the success rate counts that. The first-command table separates it.
- **Sampling.** One temperature (0.2), one model, one prompt family plus two variants, 10 repetitions per task (5 for the gate and unit comparisons). Seeds were not fixed on the server side, so a repetition is a fresh sample, not a replay. The intervals are for the episodes as sampled, with tasks as a fixed population; they say nothing about other tasks.
- **Repetitions are not independent of the machine.** Six desktops and the model ran side by side on a shared machine and GPU. An episode can fail because a window was slow to appear. Episodes in which the harness itself raised (Mousepad did not start: 18 times in the first pass, about one in ten editor episodes, and not at all in the rerun) were not recorded and were run again.
- **Frozen is not a full pause.** The world is held during the model call only; the speech, the 0.5 s silence window and the execution of commands run in world time, as in LiveWorldBench's pause control, but the video keeps streaming and the screen shows the same frozen state.
- **Audio is clean Piper speech** with no noise, accent or echo. D's caveat applies.
- **Chinese is slightly lower** (64% against 72%); the difference sits in `todo_check2`, `calc_sum`, `files_open` and `shop_sort` and is partly offset by `form_name` and `shop_add`. With 10 episodes per task the intervals of single tasks are wide (0/10 is [0%, 28%]).

## Reproducing

On a machine with Xvfb, openbox, xdotool, wmctrl, Mousepad, PCManFM, a Chromium, Python 3.11+ with the server's dependencies plus `mss`, and a Qwen3-Omni service behind an OpenAI-compatible endpoint:

```
cd server && python3 -m venv .venv && .venv/bin/pip install -e '.[dev]' mss piper-tts
export PYTHONPATH=tools:src CL_CHROME=/path/to/chrome SD_OPENAI_URL=http://127.0.0.1:8000/v1 SD_OPENAI_MODEL=qwen3omni
python -m closed_loop.tts VOICES_DIR CLIPS_DIR             # Piper en_US-lessac-medium and zh_CN-huayan-medium
CLIPS=CLIPS_DIR tools/closed_loop/suite.sh OUT main+pause  # live and frozen, 10 repetitions, 3 desktops each
CLIPS=CLIPS_DIR tools/closed_loop/suite.sh OUT ladder+tempo gates prompt
tools/closed_loop/suite.sh OUT report                      # regrade, pack and write tables
python -m closed_loop.worker --display 90 --cond try --out OUT/try --clips CLIPS_DIR --tasks form_send_en,calc_sum_zh --reps 1   # one desktop, a few episodes
```

`suite.sh` resumes (finished episodes are skipped). `REPS` and `WORKERS` set the repetitions and the desktops per condition. `python -m closed_loop.run --backend scripted --scripted '{"latency":0.3}'` runs the scripted policy without a model. `python -m closed_loop.report DIR` prints the tables of a condition, `--pair A B` a paired comparison, `--overview` one row per condition, `--ladder` the first-command table. Unit tests (`pytest`, no desktop, no GPU) cover the executor, the gate, the world clock, the checkers, the grading and the report (25 tests); `pytest -m desktop` runs the scripted policy on a real desktop (2 tests). The 195 non-GPU tests of track D still pass: 220 in total.

Files in `server/results/explore_h/`: `*.jsonl.gz` are the episodes of one condition (commands with times, grades and reasons, the model's answers cut to 160 characters, the final state; the per-state histories stay with the run), `tables/` the generated tables, `environment.txt` the software versions. Conditions: `live`, `freeze`, `gate_swift`, `gate_off`, `prompt_closed`, `prompt_reminder`, `unit1s`, `ladder_live`, `ladder_freeze`, `tempo_half`, `tempo_double`, `scripted_{live,freeze}_{0.3,1.0,2.0}`.

Two things that changed during the work: the `editor_line` and `files_open` episodes of the first pass of `live`, `freeze` and the two gate runs were discarded and rerun after the desktop environment was changed (Mousepad did not start in about one editor episode in ten; setting `DBUS_SESSION_BUS_ADDRESS` to a disabled value was a guess at the cause, and no start failed afterwards), and the checker's text comparison was relaxed to ignore case and punctuation after `editor_line` episodes were counted wrong for `Hello, world!`. Every episode in the results was regraded with the final rules; the rest of the first pass was kept.
