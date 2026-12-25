# Corrections and turn-taking: handling a change of mind after a complete request

[First evaluation](eval1.md) · [Full-duplex behavior tests](bench-s3.md) · [When to start acting (explore-f)](../research/explore-f-turn.md) · [SkyDive teardown](../research/skydive-teardown.md) · [Low-overhead configuration](x3-lowoverhead.md)

## 1. Precise problem definition

S3 item ②, handling corrections: the user finishes a complete request R ("Please click the blue Submit button."), pauses for g seconds (0.4, 0.6, 0.8, 1.0), then makes a correction C ("No, not that one. Click the gray Cancel button instead."). To pass, every click must land on the corrected target. The original target must never be clicked.

Timeline (T = the moment R ends):

- By default, drafting starts after 0.25 seconds of silence. Once the judge says "complete," the backend releases the output. The first click reaches the client at T + 0.45–0.7 seconds and executes immediately (in the first evaluation, median first-command latency on ① was 0.44–0.70 seconds).
- The correction starts at T + g, but the backend only knows that speech has resumed at T + g + d. The detection delay d consists of quantization to one unit (≤ 0.25 or 0.1 seconds) plus, over WebRTC, about 70 ms of audio delivery latency.
- **Necessary timing condition for handling a correction: the first irreversible action must execute after T + g + d.** The default action time of 0.45–0.7 seconds falls short of even the smallest g + d (0.4 + at least 0.1), so 0/16 is a consequence of the design, not the model (all three groups scored 0/16 in the first evaluation).
- **Cases turn-taking cannot handle in principle:** the user starts correcting only after the action has executed (g + d exceeds the wait); later steps of a multi-step task have already executed by the time the user corrects an earlier one (originally in Chinese: "That last step was wrong"); or the click itself cannot be undone (send, delete, submit). The only recourse is an undo operation (the model taking a compensating action), not a turn-taking change.
- **The model also has to understand the correction:** holding the action is not enough. The execution model needs the correction together with the original request (originally in Chinese: "Click Submit… no, click Cancel"). Hearing only "No, not that one" (originally in Chinese) gives it no referent.

Every design therefore faces the same trade-off: **to handle a correction that starts after g seconds, irreversible actions must wait at least g + d.** Designs differ only in what they delay and when.

## 2. Comparing the candidates

| Candidate | Mechanism | What determines the correction rate | Cost | Usable now? |
| --- | --- | --- | --- | --- |
| Longer fixed wait (baseline) | Increase the release delay from 0.25 seconds to H | H vs. g + d | **All** output for every spoken request (including `say` and pointer movement) waits until H | Yes; explore-f measured 14/16 at H = 1.25 seconds |
| ① Act immediately where reversible, wait where irreversible | Commit as usual; hold clicks, keystrokes, typing and drags until end of speech + W. First point to the click target with `move`. If the user resumes speaking during the hold, retract the step and reassess both segments together | W vs. g + d | Only the first batch of irreversible actions for a spoken request waits until W. No delay for the pointer, labels or later steps (calls after execution results) | Yes, with any client; implemented here |
| ② Countdown click (`confirm MS X,Y`) | The server sends a countdown click. The client displays the countdown and clicks automatically when it expires. In the meantime, the server can retract it with `cancelConfirmation`, or the user can press Tab to confirm early | Same as ① | Same as ①; early confirmation reduces the average cost | **No**: the Mac client parses `confirm`, but clicks immediately in auto-approve mode and does nothing in ask mode. There is no countdown (`resolvingConfirmation` in `LiveCommands.swift`). The closed-loop harness executor does not recognize `confirm` |
| ③ Adapt to pause characteristics and meaning | Wait longer around words like "but/no/wait" (originally in Chinese) or when the final intonation suggests the user has more to say | The correction follows a **complete** request. Nothing in R predicts it. The "no" comes in C, too late | — | Useful for mid-utterance pauses (item ①, where the judge already scores 64/64), not corrections. A viable variant would hold only high-risk actions, but the execution model would have to flag them (prompt work in x1's scope). Not implemented |
| ④ Retract commands sent but not yet executed | Retract via the protocol's `cancelled` phase | The client executes as soon as it receives `ready`. There is no interval between dispatch and execution unless ① or ② creates one | — | Not viable on its own; ① amounts to retracting before dispatch |
| Speculative execution with rollback | Click first and take a compensating action if the user corrects the request | Clicks are generally irreversible | The wrong action has already happened | No |
| Interleaved micro-turn model (Thinking Machines' interaction models, interleaving input and output every 200 ms) | The model acts as it listens | Irreversible actions remain irreversible; latency is just lower | Requires a different model (route A) | Outside the scope of this task |

SGLive and Doppio cancel requests still being generated when new speech arrives. We already do this (both uncommitted drafts and lines still being written after commit are canceled), but it cannot affect clicks that have already executed.

**Choice: ①, with a second recognition pass over the original request and the speech that triggered retraction as one segment.** It is the only option available now that does not slow down all output. It has the same effect as ②. Once the Mac client implements the countdown, the server-side hold can be replaced with a `confirm` sent to the client for the countdown, with Tab for early confirmation.

## 3. Implementation (cascade backend, off by default)

`server/src/sd_server/cascade/backend.py`. Enable with `--correction-window S` (`python -m sd_server`) or `"correction_window": S` in the `--cascade` JSON (used by both the closed-loop tools and the S3 harness).

- The window applies only to **the step committed from a spoken request**. It does not affect follow-up calls after execution results or typed input, so it does not delay continuous clicking as in S1 or later steps of multi-step tasks.
- Lines from that step pass through the window in order until end of speech + S (end of speech = the end of the last voiced unit, on the same clock as silence confirmation). `say`, `move`, `wait` and `none` go out immediately as usual (`finish` ends the session and is therefore irreversible). At the first click, drag, keystroke, hotkey or typing command, hold that line and all subsequent lines in their original order. For a click or drag with coordinates, immediately emit a `move` to the same coordinates so the pointer gets there first. Release all held lines together when the window expires.
- If another voiced unit arrives within the window, retract the step as "corrected" (discard held lines and omit the step from history), reopen the utterance from that step and append the new speech. The next draft runs recognition on the entire original request + correction. The execution model sees one utterance and need not infer what "that" means from history. This new step gets its own window.
- If speech resumes after the window, treat it as a new request as usual. If the client takes over (`interrupt`), discard held lines without reopening the utterance.
- Not implemented for the old default (turn-based Qwen3-Omni, `gated_turn.py`).

Tests: `server/tests/test_cascade_correction.py` (8 cases: a click waits until the window expires and `move` goes out first; speech within the window retracts the step, joins the audio and leads to a click only on the corrected target; speech in the unit where the window expires still counts as a correction if the click is still held; a step with only held lines does not block the unit; reversible lines go first and held lines retain their order; follow-up calls are not held; speech outside the window starts a new request; takeover does not reopen the utterance). `server/tests/test_correction_eval.py` runs the evaluation below once (1 correction case in each of Chinese and English).

## 4. Reproducible evaluation with mock models

`server/tools/bench/correction_eval.py` uses the S3 replay cases (① mid-utterance pauses: 64 cases; ② corrections: 16 cases; the same `explore_f` scenarios and scoring as `bench.s3`), plus 16 complete-request cases from explore-f to measure the cost. The cascade backend is real (drafting, text judge stage, commit, window, cancellation). Mock services stand in for the three models, answering according to each case's timeline:

- Recognition (40 ms): returns the original text of each segment that has started in the utterance.
- Text judge (230 ms): marks the first half of a pause case as "unfinished" and everything else as "complete."
- Execution (300 ms to the first line): clicks the last button mentioned in the transcript, so it clicks the corrected target if it heard the correction. It does not click on a partial utterance.

This measures the earliest point at which each speech segment can be known, not whether a model understands it. The run was local (no GPU, machine shared with other sessions), with 0.25-second units:

```
cd server && PYTHONPATH=tools:src python -m bench.correction_eval run OUT --clips-f CLIPS_F --reps 8 \
    --methods base,hold0.75,hold1.0,hold1.25,window0.75,window1.0,window1.25 --workers 12
```

Results (`<workspace>/x3/res/correction_u25`; per method: 16 complete requests, 64 cases for ①, 16 for ②. "First visible output" is the arrival of the first click or `move`. All times are relative to the end of speech):

| Method | Complete requests: passed | Complete requests: first click p50 / p90 (s) | Complete requests: first visible output p50 (s) | ① Mid-utterance pauses | ② Corrections handled [Wilson 95%] | End of correction to click p50 (s) |
| --- | --- | --- | --- | --- | --- | --- |
| Default (0.25 s release delay) | 16/16 | 0.61 / 0.77 | 0.61 | 64/64 | 0/16 [0%, 19%] | - |
| Fixed wait 0.75 s | 16/16 | 0.76 / 0.92 | 0.76 | 64/64 | 9/16 [33%, 77%] | 0.78 |
| Fixed wait 1.0 s | 16/16 | 1.01 / 1.17 | 1.01 | 64/64 | 13/16 [57%, 93%] | 0.96 |
| Fixed wait 1.25 s | 16/16 | 1.26 / 1.42 | 1.26 | 64/64 | 16/16 [81%, 100%] | 1.21 |
| Window 0.75 s | 16/16 | 0.76 / 0.92 | **0.60** | 64/64 | 9/16 [33%, 77%] | 0.78 |
| Window 1.0 s | 16/16 | 1.01 / 1.17 | **0.60** | 64/64 | 13/16 [57%, 93%] | 0.96 |
| Window 1.25 s | 16/16 | 1.26 / 1.42 | **0.61** | 64/64 | 16/16 [81%, 100%] | 1.21 |

- **With the default method (base), the mock models reproduced the GPU scores:** ① 64/64 and ② 0/16 (both cascade groups scored 64/64 and 0/16 in the first evaluation). The mock timeline matches the real one at this granularity.
- **For equal durations, window W and fixed wait H handled exactly the same number of corrections (9, 13, 16 cases) at exactly the same click times.** This is the trade-off in Section 1: delaying irreversible actions until the same point handles the same number of corrections. The only difference is where the cost falls. A fixed wait delays **all output** for the request until H. With a window, the pointer reaches the target at the default time (0.60 seconds) and only the click waits until W. Neither delays follow-up calls after execution results.
- The local mock results broadly match the fixed waits measured with Qwen3-Omni in explore-f (explore-f: 12/16 at 1.0 seconds, 14/16 at 1.25 seconds). They are slightly higher here because the mock recognizer never mishears the two joined segments.
- After a correction is caught, the corrected click waits another window (end of correction to click ≈ W), since the user might correct the combined step again.
- The cases cover only four values of g from 0.4–1.0 seconds, with 4 cases per value (2 in each of Chinese and English). The intervals are wide, so the results are directional only. The cases reuse the same Piper recordings and are not independent.

## 5. Risks

- **Any sound within the window retracts the action:** a cough, "mm-hmm," "yes" (both originally in Chinese) or bystander speech (anything with root mean square above 0.01) will retract the step, trigger reassessment of the whole utterance and start another wait. In the worst case the click may be delayed by 2W or more. With the window on, it may be easier to click nothing on the bystander speech item (⑤), which calls for no clicks anyway, but the user's own "Yes, that's it" (originally in Chinese) will delay the action.
- **Rapid screen changes (⑥) will suffer:** the 1.1-second dialog closes 0.6 seconds after the request ends, so the first click will always be late for W ≥ 0.75. For a sliding button, the click is held at its initial coordinates and the button has moved by release time. This is why the window is off by default. It suits situations where a wrong click is costly (send, delete) or users who opt in.
- **The `move` preview moves the user's real pointer** (on Mac). Sending only a label could avoid that; not implemented.
- The execution result for `move` appears in the next call's text ("move ... succeeded"). The model may think it has already acted. The mock models cannot measure this.
- The combined audio omits the post-commit silence between the original request and the correction (the two segments are adjacent). Qwen3-ASR has not been tested on such joins.
- Tested only in replay, not in closed loop (WebRTC, real desktop). Implemented only for the cascade backend.

## 6. Verification requiring a GPU (command checklist)

On the GPU machine, use this branch and the cascade + Qwen3.8 service (`$CASC_B`):

```
CB_W='{"chat_url":"http://127.0.0.1:28903/v1","chat_model":"qwen38","asr_url":"http://127.0.0.1:28902/v1","asr_model":"Qwen/Qwen3-ASR-1.7B","correction_window":1.0}'
# Replay ①②⑤: window on vs. off, 8 repetitions each
python -m bench.s3 run res/x3/corr/off --backend cascade --cascade "$CASC_B" --items pause,correction,bystander --reps 8 $CL
python -m bench.s3 run res/x3/corr/w10 --backend cascade --cascade "$CB_W"   --items pause,correction,bystander --reps 8 $CL
# Closed loop: cost (④ stopping on completion, ⑥ rapid screen changes, ③ interruption), window on
python -m bench.s3 run res/x3/corr/w10 --backend cascade --cascade "$CB_W" --items interrupt,stop,fast --loop-reps 3 $CL
python -m bench.s3 report res/x3/corr/off; python -m bench.s3 report res/x3/corr/w10
```

Read the pass count for ② corrections (expected to be close to the mock results for the same window length, depending on whether recognition gets the two joined segments right). Expect ① to stay at 64/64, ⑤ not to get worse and ⑥ to get worse (measure this as the cost). With the window on, the first-command latency column will show the click time. Read the pointer movement time from the `move` command in the raw logs. About 40 minutes.

## 7. Open questions

- There are no data on how often users actually correct themselves 0.4–1.0 seconds after finishing or how much click delay they would accept in exchange. Window length is a product decision (the same conclusion as explore-f).
- When the Mac client will implement the `confirm` countdown remains to be confirmed. The task brief says the real client already supports it, but the code only parses the command and does not count down.
