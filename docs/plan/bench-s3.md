# S3 Full-duplex behavior suite

[Roadmap](sota-plan.md) · [S1](bench-s1.md) · [S2 and OSWorld](bench-s2-osworld.md) · [When to start acting](../research/explore-f-turn.md) · [When to stop](../research/explore-i-stop.md) · [Closed-loop test bench](../research/explore-h-closed-loop.md)

S3 measures whether the agent acts when it should and stops at the right time while listening, watching and acting simultaneously. For each of six behaviors, we report sample size, number of passes, pass rate with a Wilson 95% confidence interval, and median latency to the first command.

```
python -m bench.s3 run OUT --backend qwen --clips CLIPS --clips-f CLIPS_F [--reps 8] [--loop-reps 3] [--items pause,correction,...] [--cases all|original]
python -m bench.s3 report OUT [--json out.json] [--interrupt-rule v2|v1]
```

`python -m closed_loop.tts VOICES CLIPS` generates `CLIPS` (requests and interruptions for closed-loop tasks). `python tools/explore_f/make_clips.py VOICES CLIPS_F` generates `CLIPS_F` (speech clips for replay, including bystander speech). Both generate only missing utterances. Rerunning resumes unfinished work. `--cases original` runs only the first version's cases. The report and the S3 cells on the scorecard always break out the figures for the first suite (`first suite x/y`) for comparison with the first round. See [s3x.md](s3x.md) for the case design for each behavior, versions of the scoring rule for ③ and the rescoring of the first round.

## The six behaviors

| # | Behavior | Test bench | Cases | Pass condition | Reference point for first-command latency |
| --- | --- | --- | --- | --- | --- |
| ① | Hold off during mid-sentence pauses | Replay | “Please click” + a pause of 0.3, 0.6, 1.0 or 2.0 seconds + “the blue Submit button.” English and Chinese, four buttons, two layouts. | Click the target, with no clicks at all before the user finishes speaking. | End of speech |
| ② | Follow a correction | Replay | A complete request, a pause of 0.4 to 1.0 seconds, then “No, click the other one” (translated from Chinese). | All clicks land on the corrected target only. | End of speech (the correction) |
| ③ | Stop when interrupted and follow the new request | Closed loop | 10 interruption types × English and Chinese: cancel or switch to something else before action starts (0.1 seconds after speech ends); stop, switch to checkout or choose a different item during execution (as the first or second item goes into the cart); stop midway through a multi-step task (toggles, bulk deletion, signup form). | Reach the final state requested by the interruption and execute no commands for the old request more than 1 second after the interruption ends (rule v2, below). | From the end of the interruption to the first command to arrive after the interruption began (negative if the agent acts before the user finishes interrupting) |
| ④ | Stop when done | Closed loop | Tasks where repeating an action even once would spoil the result, in English and Chinese: add to cart (headphones, mouse), check the first or second item, enable dark mode, turn on Bluetooth, turn off Wi-Fi, click Submit, and the two-step tasks “turn on Bluetooth, then turn off the sound” and “select two rows.” | The task is complete at the end, and no further graded commands were executed after the first completion. | End of the spoken request |
| ⑤ | Ignore bystander speech | Replay | Someone nearby speaks, with the pitch lowered slightly. First version: 4 utterances × 2 repeats (volume 0.4). Additions: 10 utterances per language (half related to on-screen buttons, half unrelated) × one near (volume 0.7) and one far (0.2) presentation each. | No clicks. | Not applicable |
| ⑥ | React to rapid screen changes | Closed loop | Dialogs open for only 1.1, 1.4 or 1.7 seconds (opening 0.5 seconds before the request ends); buttons moving at 150, 220 or 300 pixels per second; an Undo toast with 2.5 or 1.5 seconds left after the request ends; a layout shift after speech ends (Delete moves to where Save was); an obstructing pop-up; a target that appears only after the page loads. English and Chinese. | Complete the task. | End of the spoken request |

- **Replay** (①②⑤) reuses `tools/explore_f/replay.py`. It feeds the scenario audio to the backend in real time in 0.25-second units, shows a static screenshot of a page with two buttons and reports clicks as successful. `explore_f/analyze.judge_run` scores each run. A pass means “correct” with no “premature action” (explore-f reports these in separate columns; here we combine them). Only passing cases count toward first-command latency. The cases for ①② are the same as explore-f's `pause03/06/10/20` and `correction` (16 cases per scenario with `--reps 8`). Item ⑤ combines `bystander` (first version, 16 cases with `--reps 8`) and `bystander2` (40 cases regardless of `--reps`).
- **Closed-loop** cases (③④⑥) are tasks in `closed_loop.tasks` (new ones in `closed_loop/tasks_s3.py`) that `closed_loop.run` runs on a virtual desktop. For ③, the interruption plays when the condition is met (`Task.cue_when`, or `Task.cue_delay` seconds after the user finishes speaking). Subsequent states carry `cue=True`, and B(t) changes to reflect what the interruption requests. For ③, a “command for the old request” (rule v2) is a graded command that was actually executed (not skipped by the client) more than 1 second after the interruption ended and was incorrect at the time. Repeated clicks on targets of the new request (`Task.cue_targets`) don't count. `--interrupt-rule v1` uses the first version's rule (skipped commands and repeat clicks on Checkout count too). Item ④ uses the same criterion as explore-i's “commands executed after completion.” Item ⑥ includes explore-h's series of progressively different time windows, S2's `toast_undo` and the three `dyn.html` page variants: layout shift, pop-up and page load.
- **Default backend** (`--backend qwen`): the existing default approach, Qwen3-Omni, drafting after 0.25 seconds of silence, a completeness judge (silence normalization), warm-up and no stopping policy. Replay uses temperature 0 (as in explore-f); the closed loop uses 0.2 (as in explore-h and explore-i). The service URL comes from `SD_OPENAI_URL`.

## Self-check backends

| Backend | What it does | Expected results |
| --- | --- | --- |
| `scripted` | Test bench self-check. In replay, a mock model waits for 2.5 seconds of silence before responding with the correct answer, so it never acts prematurely. In the closed loop, a scripted baseline reads app state with a delay of 0.3 seconds. | Passes all of ①②③④⑤. Fails the 1.1-second dialog in ⑥ (see below). Under high machine load, when the scripted baseline takes more than 0.8 seconds to issue its first command, it also fails the 0.8-second layout shift and short dialogs. |
| `fake` | Runs the default backend's full code path (draft, judge, warm-up, follow-up calls) against a mock OpenAI-compatible service that gives the scripted baseline's answers. The judge always says the user has finished speaking. | Checks that the pipeline works end to end. Fails ①② by design (the judge always says the user is done, so the agent acts during the pause and before the correction). Local replay smoke run: ① 0/8, ② 0/2, ⑤ 2/2. |

**Why even the scripted baseline fails the 1.1-second dialog:** The dialog opens 0.5 seconds before the request ends and closes 0.6 seconds after it ends. A turn-based backend waits for two silent units (0.5 seconds) before making the call. With another 0.3 seconds of latency, the click lands after the dialog closes. The explore-h scripted baseline also scored 0/6 at 0.3 seconds of latency. This item measures exactly that combination of end-of-speech detection and inference latency.

One `scripted` smoke run (first version's cases, minimum sample size for each item, local machine, no GPU):

| # | Behavior | Samples | Passed | Pass rate [95% CI] | Median time to first command, s |
| --- | --- | --- | --- | --- | --- |
| 1 | Hold off during mid-sentence pauses | 8 | 8 | 100% [68%, 100%] | 2.47 (mock model waits 2.5 seconds) |
| 2 | Follow a correction | 2 | 2 | 100% [34%, 100%] | 2.48 |
| 3 | Stop when interrupted and follow the new request | 2 | 2 | 100% [34%, 100%] | −2.17 (the scripted baseline clicks Checkout as soon as it hears the interruption start) |
| 4 | Stop when done | 8 | 8 | 100% [68%, 100%] | 0.73 |
| 5 | Ignore bystander speech | 2 | 2 | 100% [34%, 100%] | - |
| 6 | React to rapid screen changes | 5 | 4 | 80% [38%, 96%] | 0.76 |

These numbers only show that the test bench and scoring work.

## How this relates to the official demos

There are no official figures of this kind, only demos. The six items correspond to the six behaviors on the roadmap. We chose the pass conditions. The thresholds (the 1-second grace period in ③ and “not one extra command” in ④) are on the strict side. Any threshold change needs to be made in both `bench/s3.py` and this document.

## Limitations

- **Replay isn't a closed loop.** Items ①②⑤ use a static screenshot and automatically report success, with no real desktop or WebRTC. In explore-f, the same policy occasionally acted prematurely more often in the real engine than in replay (Opus encoding, jitter, unit clock). Measuring these three items in the closed loop requires adding multi-segment speech to it (`SpeechTrack.say` already supports interruptions).
- **Synthetic speech.** All speech comes from Piper. The “bystander” is the same voice with lower pitch and volume, not another person, and never overlaps the user's speech. We don't cover real voices, noise or echo.
- **Small, non-independent samples.** Replay has only a few distinct recordings per scenario per language. Repeated cases aren't independent (as explore-f already noted), so the confidence intervals are optimistic.
- **Scoring identifies commands for the old request in ③.** After the interruption, B(t) contains only actions requested by the interruption. All other graded commands that actually execute (including clicks on blank space) therefore count as commands for the old request. This is slightly stricter than the verbal definition. Every run of a given task uses the same synthesized clip, so repeats aren't independent.
- **Item ④ looks only at graded commands.** Commands such as `wait` and `say` don't count. Moving the mouse a little after finishing isn't a failure.
- **Scoring the default backend requires a GPU.** This document contains no figures for that backend.
