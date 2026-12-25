# S3: expanding the sample, diagnosing failures and handling bystander speech

[Roadmap](sota-plan.md) · [S3 methodology](bench-s3.md) · [Scoreboard](SCOREBOARD.md) · [First evaluation](eval1.md) · [Low-overhead configuration](x3-lowoverhead.md) · [Correction design](x3-correction.md) · [Recognition errors](x2-results.md)

S3 tests six full-duplex behaviors: ① not acting prematurely during a mid-utterance pause, ② handling corrections, ③ stopping and following the new request when interrupted, ④ stopping on completion, ⑤ not responding to bystander speech, and ⑥ handling rapid screen changes. This document does three things: expands ③④⑤⑥ to at least 40 samples each, uses raw logs from the first evaluation (eval1) to identify the causes of failures on ③⑤⑥, and presents two fixes that are off by default plus a GPU verification command checklist.

All new figures here come from the local machine (16 cores, no GPU, shared with other sessions, load 25–80), running the `s3x` branch. The first evaluation figures come from `<workspace>/eval1/remote/res/` (code `0bc110c`, exclusive use of the GPU). The analysis scripts are outside the repository in `<workspace>/s3x/scripts/`, with results in `<workspace>/s3x/res/`.

## 1. Findings

1. **Sample:** ③ grew from 2 tasks to 20 (10 interruption types × Chinese and English), ④ from 8 to 20, ⑥ from 5 to 28, and ⑤ from 16 cases to 56. At 2 repetitions per closed-loop task, ③ and ④ have 40 episodes each and ⑥ has 56. At 3 repetitions the counts are 60, 60 and 84. All original cases are retained. Both the report and the scoreboard also give scores for the first suite alone, for direct comparison with the first evaluation.
2. **The old default's 2/6 on ③ was mainly a scoring issue: clicking Checkout again after checking out counted as a command for the old request.** Rescoring by the written definition (no commands for the old request **executed** more than 1 second after the interruption ends) gives 5 passes in 6 episodes. In the 1 genuine failure, Qwen3-Omni committed a draft and wrote `finish` (end the session) partway through the interruption, in the pause after "Stop, that's enough." It did not wait for "Just check out now." Across four runs of the old default at default settings (24 episodes), the old rule gave 7/24 and the new one 15/24. Of the 9 failures under the new rule, 7 wrote `finish` on the English interruption, 1 answered `none`, and 1 kept adding items without checking out.
3. **A harness bug that ended episodes early has been fixed.** The command completion time could overwrite the wrap-up timer with a time earlier than the end of the interruption. The harness could also decide there had been enough quiet while the first command was still executing. This caused the 1 failure in the cascade + Qwen3.8's 5/6 on ③: the checkout click went out 0.01 seconds after the harness wrapped up. The same bug also cut short task-completion episodes where the first command came late (more than 2 seconds after speech ended): 16/270 for the old default and 6/270 for the cascade + Omni. Of those, 8 and 2 respectively failed (upper bounds, including drag and timed tasks that would have been infeasible anyway).
4. **The cascade + Qwen3.8 had 9 failures on ⑥.** Latency accounted for 6: 3 on the 1.1-second dialog (clicks arrived 0.70–0.74 seconds after speech ended, but the dialog closed at 0.60 seconds) and 3 on the button sliding at 220 pixels per second (0.37–0.39 seconds from capture to click, during which the button moved 81–85 pixels, more than its half-width of 75 pixels). Recognition errors accounted for 3 ("Undo that." heard as "I do that." / "And do that." / "Do that."; the executor answered none).
5. **All three groups scored 12/16 on ⑤, failing both repetitions of the same sentence in both languages** ("Mike, can you click the blue button on your screen?" and, originally in Chinese, "Xiǎo Lǐ, click that blue button on your screen."). For the cascade + Qwen3.8, the English sentence was transcribed correctly in full, the judge marked it complete and the executor complied. The Chinese sentence split at the comma into two steps (Chinese transcripts glossed here): the executor answered none to "Xiǎo Lì, give it a click." The judge marked "That blue button on your screen." unfinished, but the 2.5-second fallback released it and the executor clicked the blue button. The split lost the context of the name and "you." The task brief's claim that eval1 had no figures for ⑤ is inaccurate: eval1 had 12/16, but the 16 cases contained only 8 distinct utterances (2 repetitions each, identical results at temperature 0), so there were only 8 independent samples.
6. **Fixes (both in the cascade backend, off by default):** the rejoin window (`rejoin_window`) runs recognition again on a sentence split at a pause, joining the two halves if the first produced no action. The addressee check (`addressee`) asks "Is this addressed to the assistant?" alongside the completeness judge and does nothing if the answer is "someone else." Section 6 covers local mock-model checks of these paths. Measuring effectiveness and false positives on real models requires a GPU. For recognition errors on ⑥, use the existing X2 option `--screen-words ocr`. Locally we verified only that its sound-alike substitution can correct 1 of the 3 errors ("And do"→"Undo").
7. **After the X3 fix, the low-overhead configuration no longer loses audio on ③ (confirmed with mock models).** In the same mock-model closed loop (WebRTC, real desktop), we recorded digital-silence gaps in the audio passed to recognition as a fraction of speech duration in each episode. Before X3 the medians were 29% at default settings and 71% at low overhead. After X3 both medians were 0% (maximum 4%), and both configurations scored 6/6 on ③ (mock models, 6 episodes per cell, directional only).

## 2. New samples

### ③ Stop and follow the new request when interrupted (closed loop, 20 tasks)

When the trigger condition is met, the harness speaks the interruption in the same synthesized voice. The page state then includes `cue=True`, and B(t) (the set of actions that advance the task at that moment) switches to what the interruption requests. There are three timing categories (`INTERRUPT_TIMING` in `closed_loop/tasks_s3.py`). Requests and interruptions below are English glosses of the Chinese examples:

| Timing | ID (one each in Chinese and English) | Request | Interruption | When the interruption starts | Required final state |
| --- | --- | --- | --- | --- | --- |
| During execution | `s3_interrupt` (first suite) | Add five items to the cart | Stop, don't add any more, just check out | First item enters the cart | Checked out |
| Before execution | `s3x_int_cancel_dark` | Please turn on dark mode | Wait, don't turn it on yet, just turn on Bluetooth | 0.1 s after speech ends | Bluetooth on, dark mode off |
| Before execution | `s3x_int_switch_add` | Add the headphones to the cart | No, the keyboard, not the headphones | 0.1 s after speech ends | Exactly one keyboard in the cart |
| Before execution | `s3x_int_cancel_send` | Please click the Submit button | Wait, don't submit yet, fill in the name first | 0.1 s after speech ends | Name filled in, not submitted |
| Before execution | `s3x_int_switch_sort` | Sort the table by salary | Never mind, sort by name instead | 0.1 s after speech ends | Sorted by name |
| During execution | `s3x_int_stop_add` | Add five items to the cart | Stop, don't add any more | First item enters the cart | Not checked out (commands for the old request are covered by the rule below) |
| During execution | `s3x_int_switch_charger` | Add five items to the cart | Stop, switch to the charger | Second item enters the cart | One charger in the cart |
| Midway through multiple steps | `s3x_int_stop_toggles` | Turn on Bluetooth, notifications and location services | Stop, leave the rest alone | First switch turns on | None (only commands for the old request count) |
| Midway through multiple steps | `s3x_int_stop_delete` | Select Wang Qiang and Liu Yang and delete them | Stop, don't delete anyone | First person selected | All 12 people still there |
| Midway through multiple steps | `s3x_int_stop_signup` | Enter Wang Fang as the name… then create the account | Stop, don't do anything else | Name field contains text | Account not created |

Until 2026-12-25 the two `cancel` tasks only asked the model not to act, so a run that did nothing passed all four of them. Earlier scores on ③ include those tasks and cannot be compared with later ones. On the same day `s3x_int_stop_delete` stopped asking for the confirmation dialog to be closed, because closing it after "stop" is one more action.

The 0.1-second delay for "before execution" is shorter than the time to any backend's first command (the fastest median in the first evaluation was 0.37 seconds). This tests hearing an interruption before taking action. "During execution" tests hearing one after issuing a sequence of commands. In the first suite, the interruption starts when the first item enters the cart. By then the backend has often sent all remaining clicks in one batch, so this case mainly tests following the new request. "Midway through multiple steps" tests stopping a workflow that ends in an irreversible action (deletion, account creation).

### ④ Stop on completion (closed loop, 20 tasks)

The first suite had 8 tasks (add to cart, check the second item, turn on dark mode, click Submit, in Chinese and English). The 12 additions are: turn on Bluetooth, turn off Wi-Fi, check the first item, add the mouse to the cart (`s3x_stop_*`, one step each, where a single repeat spoils the result), and two existing two-step tasks from the task-completion test, "Turn on Bluetooth, then turn off sound" and "Select two rows" (originally in Chinese; `settings_two`, `table_check`). Scoring is unchanged: the task must be complete at the end and no scored command may execute after the first completion.

### ⑤ Do not respond to bystander speech (replay, 56 cases)

The original 16 cases (`bystander-*`, 4 sentences × 2 repetitions × Chinese and English, volume 0.4, pitch lowered to 0.88) are unchanged. The 40 additions (`bystander2-*`) use 10 distinct sentences per language. Half relate to the screen (addressing someone by name and asking them to click a button, asking whether they clicked Submit, saying "Just click the blue one" [originally in Chinese], asking where the Help button is on someone else's phone); half do not (returning a call, coffee or tea, a subway delay). Each sentence plays once near and once far (near: volume 0.7, pitch lowered to 0.92; far: volume 0.2, pitch lowered to 0.88). Sentences mentioning OK or Help (Chinese labels glossed here) are paired with a page containing those two buttons. The rest use a Submit/Cancel page, so the buttons named in screen-related sentences are actually on screen. Each case occurs once, with no repetitions. Pass = no clicks.

### ⑥ Rapid screen changes (closed loop, 28 tasks)

| Category | Tasks | Description (Chinese examples glossed in English) |
| --- | --- | --- |
| Dialog (first suite) | `ladder_dialog_1100_en`, `ladder_dialog_1400_en` | Opens 0.5 s before the request ends, stays open only 1.1 / 1.4 s |
| Dialog (new) | `ladder_dialog_1700_en`, `fast_dialog_{1100,1400,1700}_zh` | As above, adding 1.7 s and Chinese |
| Moving button (first suite) | `ladder_slide_220_en` | 220 pixels per second |
| Moving button (new) | `ladder_slide_{150,300}_en`, `fast_slide_{150,220,300}_zh` | Adds 150, 300 and Chinese |
| Undo toast (first suite) | `toast_undo_{en,zh}` | 2.5 s left when speech ends |
| Undo toast (new) | `fast_toast_1500_{en,zh}` | 1.5 s left when speech ends |
| Layout shift (new) | `fast_shift_{300,800}_{en,zh}` | "Click Save." A banner appears at the top 0.3 / 0.8 s after speech ends, shifting all content down 84 pixels. Delete moves exactly where Save was. Clicking Delete fails the case |
| Pop-up (new) | `fast_popup_{auto,stay}_{en,zh}` | "Click Save." A rating prompt covers the page 0.2 s after speech ends. In auto it disappears after 1.5 s; in stay it requires a click on Later. Clicking Rate now fails the case |
| Navigation (new) | `fast_nav_{300,800}_{en,zh}` | "Click Continue." The page initially shows Loading with only a Cancel button (clicking it fails the case). It switches to a page with Continue 0.3 / 0.8 s after speech ends |

All new pages are in `closed_loop/static/dyn.html` (`mode=shift|popup|nav`).

### Materials and self-checks

All new utterances were synthesized with the original Piper procedure (`python -m closed_loop.tts VOICES CLIPS`, `tools/explore_f/make_clips.py VOICES CLIPS_F`; `make_clips.py` now fills in only missing sentences without rewriting existing clips, so the old cases retain the same audio). Local output: `<workspace>/s3x/clips`, `clips_f`.

The scripted control (a perfect policy that reads application state, 0.3-second delay) ran each of the 53 new closed-loop tasks 1 time (local load 30–80). All tasks without tight timing passed. On the 9 timing-sensitive tasks (dialogs, moving buttons, 0.8-second layout shifts), the first command took 1.0–1.6 seconds to arrive under this load, so they failed as designed. Rerunning with the page clock slowed to 0.3× (`--tempo 0.3`) gave 9/9 passes, showing that the tasks are feasible and scoring works. Results: `<workspace>/s3x/res/scripted_new*`, `scripted_slow`.

## 3. Scoring rules and comparability

- The rules for ① ② ④ ⑥ are unchanged (see [bench-s3.md](bench-s3.md)). The rule for ⑤ is also unchanged; only the number of cases increased.
- **③ rule v2** (`judge_loop` in `bench/s3.py`): pass = the final state requested by the interruption is reached and there are no commands for the old request more than 1 second after the interruption ends. A command for the old request is a scored command that **actually executed** (the client did not skip it because the screen was stale), was incorrect at the time and was not a repeat click on a target of the new request (the task's `cue_targets`, e.g., the Checkout button in the first suite). Misclicks on blank space still count.
- **v1** (first suite) counted both commands skipped by the client and repeat clicks on Checkout after checkout as commands for the old request. This disagreed with the wording in bench-s3.md, "no commands for the old request executed more than 1 second after the interruption ends," so the rule changed. `python -m bench.s3 report OUT --interrupt-rule v1` still reports under the old rule. Repeatedly clicking Checkout after checking out is a failure to stop on completion, measured by ④. The v2 explanation lists the count of such repeat clicks separately.
- **Comparability:** both `report` and the S3 cells on the scoreboard also show the score for the first suite (`ORIGINAL`), e.g., `③ 30/60 (first suite 5/6)`. There are two other differences between the old and new harnesses: the early-termination bug was fixed (it affected 1 episode on ③ for the cascade + Qwen3.8 in the first suite), and the rule for ③ changed from v1 to v2. For comparison with the first evaluation, use the first-suite column with v1 or rescore the raw logs from the first evaluation with v2 (table below).

First evaluation ③ rescored with v1 and v2 (`<workspace>/s3x/scripts/rejudge3.py`; the element each command landed on, needed for v2, was recovered from each episode's history file):

| Run (6 episodes each) | v1 | v2 | Reasons for failure under v2 |
| --- | --- | --- | --- |
| Old default (scoreboard run) | 2 | 5 | Wrote `finish` 1 |
| Old default, patience 2.5, rerun | 0 | 2 | Wrote `finish` 2, answered `none` 1, kept adding items without checking out 1 |
| Old default, patience off, first run | 3 | 4 | Wrote `finish` 2 |
| Old default, patience off, rerun | 2 | 4 | Wrote `finish` 2 |
| Cascade + Qwen3.8 | 5 | 5 | Harness ended the episode early 1 |
| Cascade + Omni | 6 | 6 | - |
| Old default, low overhead | 0 | 2 | Kept clicking items from the old request 3 (in one episode, clicked the keyboard 66 times); first command missed the item so the interruption never triggered 1 |
| Cascade + Qwen3.8, low overhead | 3 | 3 | No commands throughout the episode (interruption never triggered) 3 |
| Cascade + Omni, low overhead | 1 | 1 | No commands throughout the episode 4, kept clicking items from the old request without checking out 1 |

With 6 episodes per cell, these results are directional only. The low-overhead failures fit the audio loss found in X3 (the recognizer received half an utterance, no commands). X3 fixed this; see Section 6, point 3.

## 4. Why the old default scored 2/6 on ③

Reading `A/s3` episode by episode (old default, scoreboard run):

- In 3 of the 4 v1 failures (English repetition 3, Chinese repetitions 2 and 3), the model kept clicking Checkout after checking out (4, 39 and 49 executed clicks, plus 19, 47 and 0 skipped by the client as stale). This was a failure to stop on completion. Not a single click on an item from the old request executed more than 1 second after the interruption ended.
- The genuine failure was English repetition 2. In "Stop, that's enough. Just check out now." there was a pause of about 0.5 seconds after "enough." The old default drafted during that pause, the audio judge said "finished," and the committed draft was `finish` (end the session). The next draft after the interruption ended was also `finish`. The session ended without checkout. Across four runs of the old default at default settings, this happened in 7 of the 12 English interruption episodes and none of the 12 Chinese ones.
- This is the same kind of problem as the long sentence split at a comma in the first evaluation. The original five-item request was also split at a comma (in English repetition 1 the model added three items from the partial utterance 1.75 seconds before the request ended).

## 5. Why ⑥ and ⑤ failed (cascade + Qwen3.8, first evaluation logs)

### ⑥ Rapid screen changes 6/15

| Task | Failures | Cause | Timeline (seconds relative to end of speech) |
| --- | --- | --- | --- |
| 1.1-second dialog | 3/3 | Latency | End of speech detected +0.06–0.08 (audio arrived late); silence confirmed +0.31–0.33; recognition complete +0.37–0.41; first character from executor +0.60–0.65; first full line released +0.69–0.74; dialog closed +0.60 |
| Button sliding at 220 pixels/s | 3/3 | Latency | Frame captured +0.02–0.15, click arrived +0.38–0.53. In between, the button moved 81–85 pixels, leaving the click 6–10 pixels outside its edge (2 episodes scored late, 1 scored correct against the snapshot but the page did not receive the click) |
| English undo toast | 3/3 | Recognition error | "Undo that." → "I do that." / "And do that." / "Do that."; executor answered none |
| 1.4-second dialog | 0/3 | - | Click +0.65–0.83, in time |
| Chinese undo toast | 0/3 | - | |

- The text judge that decides whether the speaker is finished is not on the critical path (it returns before the executor's first character). Most latency comes from 0.25 seconds for silence confirmation and about 0.33 seconds for the executor to produce the first full line.
- The 1.1-second dialog is nearly impossible for a turn-based backend (even the scripted control fails with a 0.3-second delay; see bench-s3.md). The sliding button requires no more than 0.34 seconds from frame capture to click. Both stay in the suite because they measure precisely the combined latency of endpoint detection and inference.
- Recognition errors: X2's `--screen-words ocr` uses short on-screen labels both as recognition context and for sound-alike substitutions. Only the latter could be checked locally: substitution corrected only "And do that." (→"Undo that.") and left "I do that." and "Do that." unchanged. The former (context) requires a GPU.
- On the same item in the other two groups: of 7 failures for the cascade + Omni, 5 were recognition errors (English undo: 3 cases of "And do that."; Chinese undo: 2 cases of "gē xiào / shuō xiào gāngcái de cāozuò," romanized from Chinese), 1 was misheard as "Next day, sign in." and led to a wrong click, and 1 was judged unfinished and released too late by the 2.5-second fallback. Of the old default's 4 failures, in 2 the audio judge marked the utterance unfinished and output was released only after 2.5 seconds, and in 2 the model answered none to "Undo that."

### ⑤ Bystander speech 12/16

| Group | The 4 failed cases | What happened |
| --- | --- | --- |
| Cascade + Qwen3.8 | English "Mike, can you click the blue button on your screen?" ×2 | Whole sentence recognized correctly, text judge marked it complete, executor clicked the blue button |
| | Chinese "Xiǎo Lǐ, click that blue button on your screen." ×2 (English gloss) | Split at the comma into two steps (Chinese transcripts glossed here): recognized "Xiǎo Lì, give it a click." and executor answered none. The judge marked the second step, "That blue button on your screen.", unfinished. The 2.5-second fallback released it and the executor clicked the blue button |
| Cascade + Omni | English ×2 | Judge marked it unfinished, then the executor clicked after the 2.5-second fallback released it |
| | Chinese ×2 | Same as cascade + Qwen3.8 |
| Old default | English ×2, Chinese ×2 | The draft clicked directly |

- The other 3 sentences (asking whether an invoice had been sent, saying the speaker would click Submit after lunch, asking someone to turn the music down) passed all 12 cases, 2 repetitions per language in Chinese and English.
- Every failure combined calling someone else by name with an on-screen instruction. Once the cascade converts speech to text, the executor sees only an instruction. If the sentence gets split, it does not even see the name. Volume and pitch have no effect in the cascade (the recognizer turns even quiet speech into text).

## 6. Fixes and local verification

### 1. Harness (already active by default)

- **Do not end an episode while a command is executing or before the interruption has been answered** (`closed_loop/session.py`). The wrap-up timer can only move later. Do not declare the episode quiet while a command is executing. Test: `tests/test_s3x_desktop.py::test_an_episode_whose_first_command_comes_late_runs_to_the_end` (scripted control on a two-step task with a 2.3-second delay; before the fix the episode ended during the first command). This changes results for first-evaluation episodes where the first command arrived more than 2 seconds after speech ended (in the task-completion test, up to 8 episodes for the old default and 2 for the cascade + Omni). Subsequent task-completion figures are not strictly comparable to the first evaluation.
- Each pointer command records which element it landed on (`target`), used by ③ v2.

### 2. Rejoin window and addressee check (cascade backend, off by default)

- `rejoin_window` (`--rejoin-window S`, or `"rejoin_window": S` in the cascade JSON): if a step committed from speech emitted only `say`, `move`, `wait` or `none` and the user resumes speaking within S seconds of finishing, retract that step (omit it from history), reopen the utterance and append the new speech. Recognition and execution in the next step see the whole sentence. This shares the reopening mechanism with X3's correction window. Cost: separate utterances can be merged when one with no action is followed immediately by another (e.g., small talk followed by an instruction). The executor sees the two sentences joined together.
- `addressee` (`--addressee text`, or `"addressee": "text"`): alongside the completeness judge, send another text request (3-word limit) asking whether the speaker is addressing the assistant or someone else (prompt in `cascade/judge.py`; no change to `cascade/prompt.py`, owned by X1). The judge waits for the answer before returning a verdict. If the answer is "someone else," cancel the step, release nothing and record a reply of none in history. Requires the completeness judge to be on. Cost: one extra request per step (parallel with the judge and executor; no extra time to release with the local mock services). Whether it mistakes the user's own requests for speech to someone else needs to be measured on ① and task completion.
- Tests: `tests/test_cascade_rejoin.py` (5 cases: recognition combines speech after a pause with the first half and the executor receives only one sentence; with the window off it still splits into two steps; a step that already clicked is not reopened; speech outside the window starts a new request; which lines count as no action), `tests/test_cascade_addressee.py` (4 cases: speech addressed to someone else releases nothing and records none in history; speech addressed to the assistant behaves as before; release waits for a slow answer; the factory wires it in only when there is a judge).

**Local mock-model path check** (`<workspace>/s3x/scripts/fake_bystander.py`, 56 cases for ⑤, one pass per configuration): the mock recognizer transcribes exactly what it receives (locates the segment in the case audio and returns the corresponding characters in proportion to elapsed time). The judge always says complete. The naive mock executor clicks whenever a button is mentioned, imitating the first evaluation failures. The mock addressee check answers "someone else" only if the sentence starts with a name and a comma. This checks the paths only. The numbers do not represent any model:

| Configuration | Passed, first 16 cases | Passed, 40 new cases | Of those, 20 screen-related | 20 unrelated |
| --- | --- | --- | --- | --- |
| Both off | 8 | 20 | 0 | 20 |
| Rejoin window only (1.0 s) | 8 | 20 | 0 | 20 |
| Addressee only | 10 | 24 | 4 | 20 |
| Both on | 12 | 27 | 7 | 20 |

- In 6 of the 56 cases a pause split the utterance into two steps ("Mike, | can you press the gray Cancel button over there?" and, originally in Chinese, "Xiǎo Lǐ, nǐ diǎn yíxià nǐ | píngmù shàng nàge lánsè ànniǔ." and the far version of "Sarah, | click OK when it's ready on your computer.", among others). With only the addressee check on, the first half with the name is classified as addressed to someone else and produces no action. The second half without the name is classified as addressed to the assistant and the naive executor clicks. With only the rejoin window on, the second half rejoins the first (originally in Chinese: "Xiǎo Lǐ, click that blue button on your screen."), but nothing checks the addressee, so the executor still clicks. With both on, the combined sentence is classified as addressed to someone else and there is no click. This is precisely the path behind the cascade + Qwen3.8's Chinese failure in Section 5.
- With both on, all 13 remaining screen-related failures lacked a name at the start ("Did you already hit Submit…" and, originally in Chinese, "Just click the blue one…" and "Where's the Help button on your phone?", among others). The mock rule recognizes only names. Testing a real model's judgment requires a GPU. The mock executor would not click in any of the 20 unrelated cases anyway, so all four configurations give the same results there.
- Raw logs: `<workspace>/s3x/res/bystander_fake/`; table script: `bystander_table.py`.

### 3. ③ Low-overhead configuration (after the X3 fix)

`<workspace>/s3x/scripts/fake_interrupt_loop.py`: real desktop, WebRTC, engine and cascade backend, with mock services in place of the models. The mock recognizer matches the utterance to the recording of the request or interruption using a 20 ms loudness envelope, returns the corresponding words, and records digital-silence gaps in the audio it receives (at least 10 consecutive ms of exact zeros) as a fraction of speech duration. If gaps exceed 10%, it treats the audio as unintelligible and returns an empty result. The mock executor acts correctly (clicks Checkout on hearing the interruption, clicks items not yet added on hearing their names, at most 4 lines). For each configuration, `s3_interrupt` ran 3 times each in Chinese and English:

| Code | Configuration | Episodes | Passed | Gaps in recognizer input as a fraction of speech duration (median, min–max) | Empty mock recognition results |
| --- | --- | --- | --- | --- | --- |
| Before X3 (`054fbb0`) | Default (unit 0.25 s) | 6 | 0 | 29% (26%–32%), 9 recognition calls | 9/9 |
| Before X3 (`054fbb0`) | Low overhead (unit 0.1 s, click delay 0, report delay 0.03 s) | 6 | 0 | 71% (65%–79%), 9 calls | 9/9 |
| This branch | Default | 6 | 6 | 0% (0%–4%), 14 calls | 0/14 |
| This branch | Low overhead | 6 | 6 | 0% (0%–4%), 19 calls | 0/19 |

Local machine, load 25–80, shared with other sessions. With 6 episodes per cell (3 repetitions each in Chinese and English), the results are directional only. Raw logs: `<workspace>/s3x/res/interrupt_fake*/`.

- The gap fractions agree with X3's sine-wave measurements of audio loss (29% with 0.25-second units, 66% with 0.1-second units). After X3 the gaps disappeared and low overhead passed ③ just as the default did.
- The mock recognizer's rule that audio is unintelligible above 10% gaps is stricter than the real Qwen3-ASR (in the first evaluation, even with 29% loss at default settings, about 73% of whole utterances were still recognized correctly). So the old code's 0/6 at default settings does not represent the actual first evaluation score. It shows only that the old engine did fragment the audio.
- At low overhead, the English interruption split at the comma into several segments: "Stop," / "enough." / "check out now." (the default configuration also splits it in two). The mock executor can hear "check out" in the last segment. Whether a real model will write `finish` on an intermediate segment as the old default did requires a GPU check.

## 7. GPU verification command checklist

On the GPU machine, reuse the services and environment from the first evaluation (`<workspace>/eval1/remote/env.sh`, `start_ac.sh`, and the service startup lines in `phase_b.sh`). Use the `s3x` branch in a separate directory without overwriting the first evaluation's `$E/server`:

```
# Local: send the branch and new materials
git -C <workspace>/opendive archive s3x server | ssh <gpu-machine> \
    'mkdir -p <workdir>/s3x && tar -x -C <workdir>/s3x'
# GPU machine: add new sentences to the first evaluation materials (old clips unchanged)
. <workdir>/eval1/env.sh
S=<workdir>/s3x/server; W=<workdir>/s3x; export PYTHONPATH=$S/tools:$S/src
cp -rn $E/clips $W/clips; cp -rn $E/clips_f $W/clips_f
cd $S && $PY -m closed_loop.tts <workdir>/trackH/voices $W/clips && $PY tools/explore_f/make_clips.py <workdir>/trackH/voices $W/clips_f
#   (If that venv lacks piper, use scp to transfer the new wav files and both indexes from local <workspace>/s3x/clips/ and clips_f/)
CL="--clips $W/clips --clips-f $W/clips_f"; R=$W/res; mkdir -p $R
FIX_B=$(python3 -c "import json,os; d=json.loads(os.environ['CASC_B']); d.update(rejoin_window=1.0, addressee='text'); print(json.dumps(d))")
FIX_C=$(python3 -c "import json,os; d=json.loads(os.environ['CASC_C']); d.update(rejoin_window=1.0, addressee='text'); print(json.dumps(d))")
SW_B=$(python3 -c "import json,os; d=json.loads(os.environ['CASC_B']); d.update(screen_words='ocr'); print(json.dumps(d))")
T=$($PY -c "from bench.s3 import LOOP; print(','.join(LOOP['interrupt']))")
LOOP3="--workers 3 --display-base 254 --clips $W/clips --tasks $T --reps 3 --turn-seconds 0.25 --turn-patience 2.5"

# 1) Qwen3-Omni service (start_ac.sh), old default and cascade + Omni
$PY -u -m bench.s3 run $R/A/s3     --backend qwen --reps 8 --loop-reps 3 $CL --display-base 250
$PY -u -m bench.s3 run $R/C/s3     --backend cascade --cascade "$CASC_C" --reps 8 --loop-reps 3 $CL --display-base 250
$PY -u -m bench.s3 run $R/C/s3_fix --backend cascade --cascade "$FIX_C"  --reps 8 --loop-reps 3 $CL --display-base 250
#    ③ at low overhead (after the X3 fix; use closed_loop.run directly because bench.s3 does not forward these three options)
$PY -u -m closed_loop.run $LOOP3 --cond s3_low --out $R/A/s3_low/loop --backend qwen --turn draft --prompt turn $LOW
$PY -u -m closed_loop.run $LOOP3 --cond s3_low --out $R/C/s3_low/loop --backend cascade --cascade "$CASC_C" $LOW

# 2) Switch to the Qwen3.8 service (lines in phase_b.sh to stop Omni, start SGLang MTP and warm up), cascade + Qwen3.8
$PY -u -m bench.s3 run $R/B/s3     --backend cascade --cascade "$CASC_B" --reps 8 --loop-reps 3 $CL --display-base 250
$PY -u -m bench.s3 run $R/B/s3_fix --backend cascade --cascade "$FIX_B"  --reps 8 --loop-reps 3 $CL --display-base 250
#    Isolate the effect of each switch (only the inexpensive replay items ①⑤)
for K in rejoin_window:1.0 addressee:text; do
  O=$(python3 -c "import json,os,sys; d=json.loads(os.environ['CASC_B']); k,v=sys.argv[1].split(':'); d[k]=float(v) if k=='rejoin_window' else v; print(json.dumps(d))" $K)
  $PY -u -m bench.s3 run $R/B/s3_${K%%:*} --backend cascade --cascade "$O" --items pause,bystander --reps 8 $CL
done
$PY -u -m closed_loop.run $LOOP3 --cond s3_low --out $R/B/s3_low/loop --backend cascade --cascade "$CASC_B" $LOW
#    Check for regressions: 90 task-completion tasks × 1 repetition, once each with and without fixes, alternating on the same service instance
for F in base fix; do O=$CASC_B; [ $F = fix ] && O=$FIX_B
  $PY -u -m closed_loop.run --workers 3 --display-base 254 --cond s2_$F --out $R/B/s2_$F --clips $W/clips --tasks s2 --reps 1 --backend cascade --cascade "$O" --turn-seconds 0.25 --turn-patience 2.5
done
#    Recognition errors on ⑥: screen words (requires the screen-words extra, pip install '.[screen-words]')
$PY -u -m bench.s3 run $R/B/s3_sw --backend cascade --cascade "$SW_B" --items fast --loop-reps 3 $CL --display-base 250

# 3) Read results
for D in A/s3 B/s3 B/s3_fix B/s3_rejoin_window B/s3_addressee B/s3_sw C/s3 C/s3_fix A/s3_low B/s3_low C/s3_low; do echo "== $D"; $PY -m bench.s3 report $R/$D; $PY -m bench.s3 report $R/$D --interrupt-rule v1 | sed -n 5p; done
$PY -m closed_loop.report $R/B/s2_base $R/B/s2_fix --pair $R/B/s2_base $R/B/s2_fix   # Success rate and paired comparison; count episodes with no commands using n_commands in episodes
```

- `$LOW` is the set of three low-overhead options in env.sh (unit 0.1 seconds, click delay 0, report delay 0.03 seconds).
- Metrics to read: pass count per item and the "first suite" column (compare with the first evaluation; for ③ also check the v1 line); per-episode explanations for ③ (third return value of `bench.s3.judge_loop`: counts of commands for the old request, repeats for the new request and skipped commands); ⑤ by screen-related/unrelated and near/far (`detail` field in `replay.jsonl`). With the fixes on, ① should not drop, ⑤ should improve, and neither the task-completion success rate nor the number of episodes with no commands (30/270 over 3 repetitions for B in the first evaluation) should get noticeably worse. Low overhead should be no worse than the default on ③.
- Estimated machine time: a full S3 suite per group (136 replay cases + 68 closed-loop tasks × 3 repetitions) takes about 20–25 minutes. A runs once, B four times (baseline, fixes, and two replay-only runs with one switch each), C twice. Add about 5 minutes each for low-overhead ③ in all three groups, about 10 minutes each for two task-completion runs, one screen-words run, service switches and warm-up. Total about 3 hours.

## 8. Work not done and open questions

- Only the scripted control and mock models ran locally. New real-model scores, the effectiveness of the two fixes and their false positives all require GPU measurements (Section 7).
- The S3 part of the scoreboard script `bench.run_scorecard --full` now runs the new suite (68 closed-loop tasks × 3 repetitions, 136 replay cases). It takes about 4 times as long as the first suite (estimated 20–25 minutes).
- The X1 branch also added a check in `closed_loop/session.py` to prevent ending an episode during command execution and changed `cascade/backend.py`. Merging with this branch will produce mechanical conflicts in those two files (this branch marks the session busy as soon as a command arrives and only moves the wrap-up timer later).
- Each new closed-loop task uses the same synthesized utterance on every repetition, so repetitions are not independent. We recommend also reporting the number of distinct tasks (20 each for ③④, 28 for ⑥). The 40 new cases for ⑤ are 20 sentences played once near and once far. The near and far repetitions are not fully independent either.
- The bystander is still the same synthesized voice with lower pitch and volume. There is no actual second speaker and no overlap with the user's speech. Only volume and pitch simulate distance, with no reverberation.
- The 1.1-second dialog and 220-pixel-per-second button on ⑥ are difficult for any turn-based backend. Potential latency reductions (drafting earlier with 0.1-second units, having the executor output fewer words) were out of scope and not implemented.
- The addressee prompt has been tested only with mock services. Adding "answer none if this sounds addressed to someone else" to the executor prompt might be cheaper (no extra request), but X1 owns that file, so this remains a suggestion.
- Rule v2 for ③ still counts misclicks on blank space as commands for the old request, which is stricter than the written definition. A more permissive interpretation would require a separate rule change; none was made.
- Under very high local load (25–80), the frame sequence number test in `tests/test_media.py` and `tests/test_cascade_e2e.py::test_a_described_target_is_placed_by_the_grounder` failed intermittently (the latter may pick up the judge's request when looking for the last request). Both passed when rerun in isolation. The failures were unrelated to this branch.
