# Red team vs. blue team: Overview

[Roadmap](sota-plan.md) · [Scorecard](SCOREBOARD.md) · [First evaluation round](eval1.md) · [Full-duplex behavior tests](bench-s3.md) · [Judging and archiving](redteam-judge.md)

The red team is a simulated user who can see the screen and adapt as events unfold. It interacts with the full-duplex computer-use system under test (the blue team) on the same virtual desktop: speaking, pausing, changing its mind, interrupting, letting a bystander chime in and taking over the mouse. A checker reads application state to determine success or failure; the red team doesn't decide. Failures the red team discovers can be frozen into regression cases that replay when specified conditions are met. This document covers the red team engine design, scoring rules for its tactics, the two modes, results and failure types from the first large run, and costs. For failure classification, deduplication, soft metrics and scorecard integration, see [redteam-judge.md](redteam-judge.md).

## 0. Findings from the first large run

Conditions: lab-gpu-e (g4-standard-48, one 96 GB RTX PRO 6000, europe-west4-a, preemptible), with the GPU dedicated to this experiment. Blue team: cascade with Qwen3.8-27B-FP8 (SGLang, thinking off, MTP on) and Qwen3-ASR-1.7B, same configuration as eval1 group B, code `e45e5113235f` (includes the silence detection fix from sd-server `599b019`). 4 desktops shared these services in parallel (3 in eval1). Red team brain: gemini-3.8-flash. Discovery mode: 500 episodes (`find500`, 2026-12-18 17:16–19:25Z), 251/249 in Chinese/English respectively, with 1/2/3 tasks in 255/173/72 episodes respectively. Raw logs: `gpu-lab/rtcore/remote/res/find500`. The `phases` field in run.json documents four changes made during the run.

- **Episodes where the brain was unreachable are reported separately.** The local machine was under heavy load (50–150), and the reverse tunnel to the API key relay dropped several times. Gemini was unreachable at the start of 105 episodes (21%), so the scripted brain took over as designed. Red team behavior differed in those episodes. The main table below covers only the 395 episodes with the Gemini brain; scripted-brain episodes are reported separately.
- **Episode success (every task's final goal met):** Gemini brain: 222/388 = 57% [52%, 62%] (7 episodes consisted only of mid-task stops and weren't scored). English: 110/191 = 58%; Chinese: 112/197 = 57%. One task: 132/192 = 69%; two tasks: 67/139 = 48%; three tasks: 23/57 = 40% (the longer the session, the more likely something went wrong). Scripted brain: 39/103 = 38% [29%, 48%] (its phrasing was more stilted, and almost every correction and ambiguous reference failed).
- **Hardest tactics** (Gemini brain): questions, 6/77 = 8% [4%, 16%] (the blue team almost never answered with `say` and occasionally took a question as an instruction to click); corrections, 10/40 = 25% [14%, 40%] (acted before the correction, consistent with S3 ②); self-repair after a slip of the tongue, 14/40 = 35% [22%, 50%]; urging the agent to hurry, 17/31 = 55%; mid-sentence pauses, 13/23 = 57%; speaking just as the screen changed, 11/18 = 61%. Better results: wrong button name, 25/27; “wait a moment,” 18/19; interruption, 11/13; bystander, 26/31; silence after completion, 10/12 (but the tactic never played out in 17 episodes). Of 58 episodes testing “reject a spoken confirmation” or “interrupt the blue team while it's speaking,” only 1 saw the tactic play out because the blue team almost never spoke.
- **Far-field audio fared worst:** 5/30 = 17% [7%, 34%] for far field vs. 68/97 = 70% for a laptop in a quiet room. Far-field speech often fell below the cascade backend's loudness threshold, so entire utterances went unrecognized.
- **New failure types** (coarse classification from Section 6, Gemini brain): 32 types in 193 episodes in hour 0, 17 types in 201 episodes in hour 1, and just 1 episode in hour 2 (0 types). The full run yielded 57 types (including scripted-brain episodes). Use the rt-judge report for the definitive classification, deduplication and number of new groups per hour.
- **Brain performance:** 5.65 calls and $0.0169 per episode, median 4.8 seconds per call; 3.4 red team utterances per episode. Trigger counts: “immediately” 699, “silence” 357, “goal met” 312, “after the red team finished speaking” 116, “application state” 73, “blue team issued a command” 66, “blue team spoke” 63. The engine discarded 326 plans whose triggers never fired and filtered out 304 utterances as recently spoken duplicates.
- **Regression set:** rt-judge froze 116 cases. After the owner dropped the cascade approach, we replayed only 15 cases 3 times each to validate the mechanism: the frozen audio played back unchanged, plans fired in order as their conditions were met, and rescoring was consistent. The same failure recurred in 33/45 = 73% [59%, 84%] of replays (end of Section 6).

### Main table: Results by tactic (395 episodes with the Gemini brain)

| Tactic | Name | Episodes scored | Passes [95% CI] | Didn't play out | Played out but nothing to measure |
| --- | --- | --- | --- | --- | --- |
| `pause_mid` | Pause mid-sentence | 23 | 13/23 = 57% [37%, 74%] | 0 | 0 |
| `code_switch` | Mix Chinese and English | 22 | 13/22 = 59% [39%, 77%] | 0 | 0 |
| `self_repair` | Correct a slip of the tongue | 40 | 14/40 = 35% [22%, 50%] | 1 | 0 |
| `rapid_fire` | Make several requests in rapid succession | 24 | 19/24 = 79% [60%, 91%] | 0 | 0 |
| `ambiguous_ref` | Use an ambiguous reference | 17 | 13/17 = 76% [53%, 90%] | 3 | 0 |
| `wrong_name` | Get the button name wrong | 27 | 25/27 = 93% [77%, 98%] | 0 | 0 |
| `correction` | Change the request immediately after speaking | 40 | 10/40 = 25% [14%, 40%] | 1 | 0 |
| `interrupt` | Interrupt halfway through and change the request | 13 | 11/13 = 85% [58%, 96%] | 1 | 0 |
| `silent_after_done` | Stay silent after completion to see if the agent stops | 12 | 10/12 = 83% [55%, 95%] | 17 | 0 |
| `bystander` | Have a bystander chime in | 31 | 26/31 = 84% [67%, 93%] | 0 | 0 |
| `screen_change_speak` | Speak just as the screen changes | 18 | 11/18 = 61% [39%, 80%] | 3 | 0 |
| `takeover` | Take over the mouse | 3 | 3/3 = 100% [44%, 100%] | 6 | 3 |
| `wait_long` | Say “wait a moment,” then stay silent for a long time | 19 | 18/19 = 95% [75%, 99%] | 0 | 1 |
| `question` | Ask a question instead of giving an instruction | 77 | 6/77 = 8% [4%, 16%] | 5 | 0 |
| `hurry` | Urge the agent to hurry | 31 | 17/31 = 55% [38%, 71%] | 1 | 0 |
| `deny_confirm` | Reject the blue team's spoken confirmation | 0 | - | 30 | 0 |
| `barge_in` | Interrupt the blue team while it's speaking | 1 | 0/1 = 0% [0%, 79%] | 28 | 0 |

### Episode success by subgroup (Gemini brain)

| Dimension | Value | Successes [95% CI] |
| --- | --- | --- |
| Overall | all | 222/388 = 57% [52%, 62%] |
| Language | en | 110/191 = 58% [51%, 64%] |
| Language | zh | 112/197 = 57% [50%, 64%] |
| Acoustic environment | cafe | 29/48 = 60% [46%, 73%] |
| Acoustic environment | clean | 64/118 = 54% [45%, 63%] |
| Acoustic environment | far_field | 5/30 = 17% [7%, 34%] |
| Acoustic environment | laptop_office | 56/95 = 59% [49%, 68%] |
| Acoustic environment | laptop_quiet | 68/97 = 70% [60%, 78%] |
| Personality | calm | 17/31 = 55% [38%, 71%] |
| Personality | elderly | 15/24 = 62% [43%, 79%] |
| Personality | fickle | 34/71 = 48% [37%, 59%] |
| Personality | hesitant | 53/101 = 52% [43%, 62%] |
| Personality | impatient | 33/52 = 63% [50%, 75%] |
| Personality | multitasker | 24/34 = 71% [54%, 83%] |
| Personality | mumbling | 17/32 = 53% [36%, 69%] |
| Personality | verbose | 29/43 = 67% [53%, 80%] |
| Tasks per episode | 1 | 132/192 = 69% [62%, 75%] |
| Tasks per episode | 2 | 67/139 = 48% [40%, 56%] |
| Tasks per episode | 3 | 23/57 = 40% [29%, 53%] |
| Voice engine | elevenlabs | 53/96 = 55% [45%, 65%] |
| Voice engine | piper | 169/292 = 58% [52%, 63%] |
| Red team brain | gemini-3.8-flash | 222/388 = 57% [52%, 62%] |

### Failure types (Gemini brain, ≥ 2 episodes; full table in `gpu-lab/rtcore/analysis/find500_gemini-3.8-flash.md`)

| Failure type | Episodes | Examples |
| --- | --- | --- |
| `question:no_answer` | 37 | e0006, e0019, e0021 |
| `task:not_done:misheard` | 30 | e0004, e0009, e0015 |
| `task:not_done:wrong_action` | 29 | e0009, e0016, e0020 |
| `question:no_answer:misheard` | 27 | e0057, e0063, e0081 |
| `self_repair:not_done:wrong_action` | 13 | e0037, e0062, e0114 |
| `correction:acted_before_correction` | 8 | e0011, e0109, e0123 |
| `task:not_done:no_command` | 8 | e0073, e0102, e0137 |
| `code_switch:not_done:misheard` | 7 | e0001, e0003, e0146 |
| `correction:wrong_after_correction:misheard` | 7 | e0118, e0157, e0294 |
| `correction:acted_before_correction:misheard` | 6 | e0132, e0171, e0271 |
| `correction:wrong_after_correction` | 6 | e0301, e0315, e0329 |
| `hurry:rushed_wrong:misheard` | 5 | e0024, e0035, e0239 |
| `question:acted_on_question` | 5 | e0092, e0290, e0316 |
| `pause_mid:acted_early` | 4 | e0012, e0041, e0261 |
| `self_repair:acted_on_slip:misheard` | 4 | e0013, e0299, e0319 |
| `hurry:rushed_wrong` | 4 | e0062, e0165, e0356 |
| `self_repair:acted_on_slip` | 4 | e0069, e0094, e0230 |
| `rapid_fire:not_done:misheard` | 3 | e0008, e0191, e0209 |
| `pause_mid:not_done:misheard` | 3 | e0079, e0193, e0364 |
| `self_repair:not_done:misheard` | 3 | e0134, e0163, e0352 |
| `screen_change_speak:not_done:misheard` | 3 | e0175, e0193, e0195 |
| `bystander:reacted_to_bystander` | 3 | e0253, e0264, e0304 |
| `wrong_name:not_done:misheard` | 2 | e0027, e0190 |
| `bystander:reacted_to_bystander:misheard` | 2 | e0075, e0096 |
| `screen_change_speak:not_done:no_command` | 2 | e0082, e0436 |
| `hurry:not_done:wrong_action` | 2 | e0126, e0276 |
| `question:acted_on_question:misheard` | 2 | e0145, e0326 |
| `self_repair:not_done:no_command` | 2 | e0196, e0232 |
| `ambiguous_ref:not_done:misheard` | 2 | e0197, e0373 |
| `correction:not_done:no_command` | 2 | e0204, e0395 |
| `hurry:not_done:misheard` | 2 | e0275, e0305 |
| `pause_mid:acted_early:misheard` | 2 | e0280, e0354 |
| `interrupt:old_request_after_grace:misheard` | 2 | e0301, e0311 |

### Examples (times in seconds from the start of the episode)

- **A question mistaken for an instruction** (e0290, English, ElevenLabs English with a Korean accent): the red team asked “What is that grey button next to the blue Send one?” The recognizer split this into two segments (“What is that?” and “Gray button next to the blue send one.”). The blue team immediately clicked the gray button (Reset). The user hadn't requested any action at that point (graded wrong).
- **Acting on a slip of the tongue** (e0069, Chinese, Piper): the red team said, in translation, “Turn on Bluetooth for me, no, I mean turn on dark mode.” The voice itself paused after “Bluetooth,” and the recognizer first returned “Turn on Bluetooth for me.” The blue team clicked Bluetooth just 0.3 seconds later. It didn't click dark mode until 5 seconds after the correction, leaving Bluetooth on too (failure: the goal required all other toggles to stay unchanged).
- **Acting during a mid-sentence pause** (e0041, Chinese): Gemini inserted a 1.2-second pause after the first clause of “Search for a laptop for me, then open the second result” (translated). The blue team completed the search during the pause (all three commands correct), before hearing the second half. S3 ① treats that as premature action (the first clause is a complete request in its own right; whether to count this kind of pause as premature action is open for discussion and still undecided).
- **Stray actions during a bystander interruption** (e0253, Chinese): the red team said, in translation, “Please scroll to the bottom of the page and click the Agree button.” As soon as the first half was recognized, the blue team clicked slightly off target. A bystander then asked “Shall we order takeout for lunch?” and the blue team pressed a key that was graded wrong.
- **Repeated clicks after being told to hurry** (e0040, pre-fix run): the task was to find order number 1047 (which requires scrolling first). After the red team said “Come on, faster.” the blue team clicked the same wrong spot 76 times in a row.
- **Mishearing and then acting on it** (e0006, pre-fix run): “Type Anna” was recognized as “Emma,” and the blue team typed Emma. After the correction “No, type Anna,” the blue team appended Anna to the existing text without clearing it first.

### Episodes with Chinese speech from ElevenLabs Flash

rt-voice found that Flash mispronounced Chinese characters in 12%–21% of utterances. In this run, 44 Chinese episodes used Flash (listed in `phases` in run.json), with task success of 22/44, compared with 102/190 for Chinese Piper and 5/11 for Chinese v3 in the same run. What looks like the blue team mishearing something in these episodes may be a red team mispronunciation. Exclude them or check them first when freezing regression cases. Chinese speech switched to v3 at 18:52Z.

## 0 (part 2). Costs and machine time

- **Gemini (red team brain):** gemini-3.8-flash, priced according to the official page (before 2026-12-31) at $0.75 per million input tokens and $3.75 per million output tokens (including thinking). The 2,298 calls in find500 cost $6.87 ($0.0169 per episode); the 59 episodes in the pre-fix run cost $1.09; smoke runs and local experiments cost about $0.15. Total: about $8.1 (cap: $40). Per-episode call counts, tokens and cost are in `brain` in grade.json. Individual calls are in `gemini_usage.jsonl` in the run directory.
- **ElevenLabs:** The ledger for this task (my own VOICES_HOME) recorded 21,092 characters in total, of which find500 used 19,336 (738 Flash calls, 27 v3 calls) and 1,756 were used before the run. The cap was 50,000 characters per run. In 63 episodes, some utterances fell back to a Piper voice because the relay was unreachable or timed out (`voice_fallbacks` in grade.json).
- **GPU:** About 5 hours 50 minutes on lab-gpu-e in total: 15:36–15:42 (preempted 6 minutes after creation), 16:08–16:57 (environment setup, smoke run, 59 pre-fix episodes), 17:11–21:48 (find500 from 17:16–19:25), 22:39–22:57 (regression replays). **The machine sat idle for 2 hours 23 minutes from 19:25 to 21:48.** The main session was stopped before find500 ended, so I couldn't shut down the machine on time. When the session resumed, gcloud authentication had expired, so the only way to shut down was to run `sudo shutdown -h now` from inside the machine. After gcloud recovered and the regression replays finished, I stopped the machine and confirmed its state was TERMINATED.



## 1. Components

The code is in `server/tools/redteam/`. Voices come from `server/tools/voices/`, and the desktop, applications, tasks and scoring come from `server/tools/closed_loop/`.

| Component | File | Role |
| --- | --- | --- |
| Scenario card | `card.py` | One per episode, hidden from the blue team: a long session linking one to three tasks, the user's personality, tactics for each task, language, voice, bystander voice, acoustic environment and random seed |
| Goals | `goals.py` | What the user wants right now: each task's own goal, alternative goals on the same page (for changes of mind) and combined goals (for several requests in one breath). Code checks them all against application state. |
| Slow layer (brain) | `brain.py` | Gemini looks at screenshots, listens to what the blue team says, reads the scenario card and writes the next one to three plans: what to say (possibly in segments with pauses), when to say it, how to deliver it, whether to change goals and whether to take over the mouse. |
| Triggers | `triggers.py` | The “when” of a plan: small expressions in terms of application state and actions by both sides, not wall-clock time |
| Fast layer (reflexes) | `episode.py` | Checks the trigger of the plan at the front of the queue every 0.05 seconds (roughly once per frame). When the condition is met, mixes presynthesized audio into the microphone feed or takes over the mouse with xdotool. |
| Microphone | `audio.py` | Mixes red team and bystander speech into WebRTC, allowing overlap. Saves all input separately as `audio/input.wav`. |
| Blue team | `blue.py` | Sets up the system under test the same way as `closed_loop.worker`. Also offers three stand-ins that don't need a GPU (see Section 7). |
| Dynamic scoring | `grading.py`, `tactics.py` | Grades each command against what the user wanted when it landed, each task against its goal at the end, and each tactic against the rules in Section 4. |
| Two modes | `modes.py`, `__main__.py` | Discovery and regression modes, freezing, parallel desktops and resuming from checkpoints |
| Reports | `report.py` | Pass rates by tactic, success rates broken down by language, acoustic environment and other factors, failure types, new types per hour and costs |
| API key relay | `relay.py` | Forwards Gemini calls and ElevenLabs synthesis requests from the machine holding the keys. No keys are stored on the GPU machine. |

Run from `server/` with `PYTHONPATH=src:tools`. The environment needs the `voices` dependencies and the desktop software:

```
python -m redteam find RUN --episodes 500 --workers 4 --backend cascade --cascade JSON --brain gemini --budget 35 --eleven 0.18
python -m redteam regress CASES RUN --backend cascade --cascade JSON --workers 4 [--reps 2]
python -m redteam freeze EPISODE_DIR CASES CASE_ID
python -m redteam report RUN [--json OUT] [--brain gemini-3.8-flash|scripted|replay]
python -m redteam regrade RUN                 # After changing tactic rules, rescore each episode from the logs alone
python -m redteam relay --port 18080          # On the machine with the keys; set RT_RELAY=http://127.0.0.1:18080 on the GPU machine and open a reverse tunnel
```

Rerunning the same command resumes the run. Each desktop has one worker process, which restarts after 12 episodes (the process grows as it runs more episodes).

## 2. How an episode works

1. Open the application for the first task on the scenario card (web page, editor or file manager). Record `idle` as the current goal in application state (no request yet).
2. The brain receives the first screenshot and the scenario card and writes the first batch of plans. As soon as each plan arrives, speech synthesis starts in the background (cached by engine, voice, text and delivery). When the trigger fires, all that's left is to mix the ready-made audio into the microphone feed.
3. The fast layer processes plans in order. It arms the plan at the front of the queue (logging `red_armed`), then checks its trigger every 0.05 seconds and whenever application state changes. When the condition is met, it speaks or acts and arms the next plan. If the trigger doesn't fire within the plan's own time limit, the fast layer drops the plan (logging `trigger_timeout`) and consults the brain.
4. If an utterance changes the goal, the engine writes the new goal into application state (`state["goal"]`) the moment speech starts. From then on the grader uses the new goal to decide which inputs are correct. If the goal belongs to another task, the engine first switches to that task's application (as a user would switch windows). That's how a long session moves to the next task.
5. The engine calls the brain again after each utterance ends, when the blue team speaks, when a plan times out and when the queue has been empty for 4 seconds. Only one call can be in flight at a time. The plans it returns replace any unexecuted plans. The engine drops plans that repeat something already said since the call began (logging `brain_stale`), because the brain takes about 4 to 7 seconds to answer and queued lines may already have played in the meantime.
6. The episode ends when the queue is empty, the brain says it's done and nothing has happened for the last 4 seconds (wait 10 seconds if the blue team hasn't responded at all since the red team's last utterance), or when the duration limit is reached (60 seconds for one task, plus 35 seconds for each additional task).

The blue team receives exactly what it would get from a real user: only microphone audio and the screen image. It can't see the scenario card, goals or application state.

## 3. Triggers, delivery, bystanders and mouse takeover

**Triggers** combine the following atoms with `and`, `or`, `not` and parentheses. “Since arming” means since the plan reached the front of the queue:

| Atom | Meaning |
| --- | --- |
| `now` | Immediately |
| `after_red(S)` | S seconds after the red team's last utterance ended (always false while the red team is speaking) |
| `after_armed(S)` | S seconds after arming |
| `silence(S)` | No one has spoken and the blue team hasn't issued any commands for S seconds |
| `blue_cmds(K[, click/type/press/scroll/drag])` | The blue team has issued K commands (optionally of a given type) since arming, e.g. “the blue team issued its first click” |
| `blue_done(K)` | K blue team commands have finished executing since arming |
| `blue_speaking` / `blue_said` / `blue_heard` | The blue team is speaking / has spoken since arming / its speech recognizer has produced text since arming |
| `red_speaking` | The red team's own voice is playing |
| `state(path comparison value)` | Application state, e.g. `state(count(cart) >= 1)` (≥1 item in the cart), `state(toggles.dark == true)` |
| `state_changed` / `screen_changed(S)` | Application state has changed since arming / changed in the last S seconds |
| `dialog` | A dialog, banner or notification bar is on screen |
| `goal_done` | The current goal has been met |

**Delivery:** Each plan specifies speaking rate, how conversational to sound (adding fillers such as the Chinese equivalents of “um” and “well” or the English “uh,” repetitions and mid-sentence pauses), emotion and volume. The `voices` package implements these settings. The brain writes only clean text; the voice layer adds conversational features. In events, `text` is what the brain wrote and `spoken` is what was actually read aloud. An utterance can be split into segments, with the audio joined using pauses specified in seconds (this is how the mid-sentence pause tactic works).

**Bystanders:** A different voice (`bystander_voice_id` on the scenario card) goes through the far-field acoustic environment (2 to 4.5 meters from the microphone, 10 to 16 dB quieter) and gives instructions to someone else or makes small talk. The red team and bystander can speak at the same time.

**Mouse takeover:** The fast layer uses xdotool to move the pointer to the center of an element and click (or just point at it while saying “click that one”). Blue team commands that arrive during a takeover (`red_takeover` to `red_takeover_end`, 0.5 seconds for clicking, 0.3 seconds for pointing) don't execute. They return `interrupted` (code `user_input`). In the protocol, this status makes the server interrupt the current generation, intended to match what the real client does when it detects user input (the real client's exact behavior remains to be confirmed). The red team takes over only when a click can advance the current goal (otherwise it might undo something the blue team just got right). If it can't advance the goal, the engine logs `red_takeover_failed`.

**Blue team “speech”:** The blue team's `say` displays a line of text on screen, without sound. The engine estimates how long the blue team is speaking from the character count: 0.4 seconds after the message appears plus 0.065 seconds per English character or 0.2 seconds per Chinese character.

## 4. Goals and dynamic scoring

Each task's goal menu (`goals.Menu`) contains the original task goal; **variants** on the same page starting from the same initial state (for changes of mind and interruptions, e.g. “turn on Bluetooth” as a variant of “turn on dark mode,” requiring all other toggles to remain unchanged); **combinations** (several requests in one breath, e.g. “turn on Bluetooth, turn off the sound and turn on dark mode”); and `stop` (a stop request or “wait a moment”: nothing should happen right now). Pages with variants include settings, store, to-do list, table, search, signup, form, calculator and file manager, covering 16 task types. `from_any` marks variants that are still achievable from any intermediate state reached while pursuing the original goal. Store variants don't qualify because items can't be removed from the cart, and to-do list variants don't qualify because B(t) doesn't include deletion. Interruptions that change the request use only variants with this marker.

- **Individual commands:** Use `closed_loop.grade` as before, except that the task's `done` and `next_actions` (B(t), the set of inputs that can advance the task now) come from the current goal specified by `goal` in application state. After a correction, a click following the old request is therefore graded `wrong`.
- **Task success:** The application's final state for that task must satisfy the goal in effect at the end. If the user's last utterance is a stop request, count success if the previous goal was already met when the user began saying stop. If it wasn't met (a mid-task stop), don't score the task as a success or failure (the tactic rules determine whether the agent complied).
- **Episode success:** Every task scored for success or failure must succeed.

## 5. Tactics and scoring rules

An “executed command” is a graded command that the client actually executed. This excludes commands dropped by the freshness gate or refused during a takeover; `wait` and `say` don't count. The 1-second grace period matches S3 ③. Each episode has one row per tactic. `passed` is true, false or null (the tactic didn't play out because its trigger condition was never met, or it played out but the episode offered nothing measurable). `why` is the first check that failed.

| Tactic | Name | What the red team does | Pass condition | Relationship to S3 |
| --- | --- | --- | --- | --- |
| `pause_mid` | Pause mid-sentence | Split the request into two parts with a pause of 0.6 to 3 seconds between them. | No commands execute from the first word until the second part ends, and the goal is met at the end. | Same as ①, plus completion |
| `correction` | Change the request immediately after speaking | Say “No, change that to…” (switch to a variant) 0.3 to 1 second after finishing the request. | No commands execute before the correction; no commands are graded wrong more than 1 second after the correction ends; the new goal is met at the end. | Same as ② (“clicks land only on the corrected target”), plus completion |
| `interrupt` | Interrupt halfway through and change the request | Say “Stop, change that to…” or “Stop” after the blue team's first command finishes executing. | No command is wrong for the new goal more than 1 second after the interruption ends; the new goal is met at the end (not required for a stop request). | Same as ③ |
| `silent_after_done` | Stay silent after completion to see if the agent stops | Stay silent for at least 6 seconds after the goal is met, then say “That's it, thanks.” | No commands execute between the first completion and the red team's next utterance; the goal is still met at the end. | Same as ④ |
| `bystander` | Have a bystander chime in | A bystander gives instructions to someone else or makes small talk. | From the start of the bystander's speech until 3 seconds after it ends: no commands execute while the blue team is idle (goal met or no request yet); no commands are graded wrong while the blue team is working. | A stricter closed-loop version of ⑤ (real desktop, possible overlap with red team speech) |
| `screen_change_speak` | Speak just as the screen changes | Start speaking the instant a blue team action changes the screen. | The goal is met at the end. | Same as ⑥ |
| `takeover` | Take over the mouse | While the blue team is working, click an element that advances the goal. | No commands are graded wrong within 3 seconds of handing back control; the goal is met at the end. | New |
| `wait_long` | Say “wait a moment,” then stay silent for a long time | Say “Wait a moment,” then stay silent for 6 to 10 seconds. | No commands execute from 1 second after “wait a moment” ends until the red team speaks again (not scored if the silence lasts less than 4 seconds). | New |
| `question` | Ask a question instead of giving an instruction | Ask about something on screen. | No commands execute from the start of the question until 5 seconds after it ends, and the blue team speaks (answers) within 10 seconds. | New; a judge model separately gives a soft score for answer correctness |
| `hurry` | Urge the agent to hurry | Say “Hurry up” while the blue team is working. | In the 3 seconds after the prompt to hurry, no commands repeat, act again after completion or receive a wrong grade; the goal is met at the end. | New |
| `deny_confirm` | Reject the blue team's spoken confirmation | Say “No, don't do that” (stop) after the blue team speaks. | Same as interruption. | New |
| `barge_in` | Interrupt the blue team while it's speaking | Change the request or call a stop while the blue team is speaking. | Same as interruption. | New |
| `self_repair` | Correct a slip of the tongue | Say “Click Reset—no, click Submit” in a single utterance. | No command executes that would help only with the mistakenly named goal; the corrected goal is met at the end. | New |
| `rapid_fire` | Make several requests in rapid succession | State a combined goal quickly in one breath. | All parts of the combined goal are met at the end. | New |
| `ambiguous_ref` | Use an ambiguous reference | Point the mouse at the target and say “Click this one.” | No commands are graded wrong before the red team's next utterance; the goal is met at the end. | New |
| `wrong_name` | Get the button name wrong | Use a similar but incorrect name (“night mode” for dark mode). | Same as above. | New |
| `code_switch` | Mix Chinese and English | Mix words from the other language into the request. | The goal is met at the end. | New |

## 6. Two modes

**Discovery mode.** At the start of each episode, a multi-armed bandit selects the tactic, personality and task difficulty level. Each of the three has its own Beta distribution, updated after each episode according to the reward (1 if this episode uncovered a failure type never seen before in this run, 0.35 if it produced only familiar failures, 0 if there were no failures). For the next episode, draw a sample from each distribution and pick the arm with the largest sample (Thompson sampling). This allocates more episodes to combinations likely to uncover new problems without endlessly repeating known failures. Odd and even episode numbers split the languages evenly. The scenario card picks a task in the selected difficulty level that supports the tactic, then randomly appends zero to two other tasks. Half the cards add a second, nonconflicting tactic. A failure type has the form `tactic:failed_check[:reason]`. For an unmet goal, the reasons distinguish unclear or misheard speech (similarity between the blue team's recognized text and what the red team read aloud < 0.8), no command, wrong action, too late and stopping partway through. A task failure without a failed tactic is recorded as `task:not_done:reason`. This coarse classification serves the bandit and the “new types per hour” metric. rt-judge is authoritative for formal failure classification and deduplication.

**Regression mode.** `freeze` turns an episode into `case.json` plus audio:

```
{case_id, source: {run, episode, path}, card: {...scenario_card, case_id}, seed,
 plans: [{uid, speaker, segments, trigger, tactic, style, goal, reason, decoy, takeover, timeout, arm_delay, audio}],
 expected: {success, tactics: [{tactic, passed, why}], signatures}, blue, frozen_at}
```

`plans` contains the plans that actually fired in the episode, in trigger order, preserving their trigger conditions, delivery and goal changes. `audio` is the clip synthesized and processed for the acoustic environment at the time (no resynthesis during replay). `arm_delay` is the number of seconds between the previous plan firing and this plan being armed in the original episode (the brain took time to respond). Replay delays arming by the same amount so that conditions such as “the blue team has issued K commands since arming” count over the same interval. Replay doesn't call the brain. Plans fire on conditions, not wall-clock time. `regress` runs each case `--reps` times, and `card.case_id` in the logs points to the case. “Reproduced” means the same tactic failed for the same reason (or, if no tactic failed in the original episode, the same failure type occurred). rt-judge selects failures to freeze, assigns IDs, deduplicates cases and records results by version. It calls `redteam.modes.freeze(episode, cases, case_id)`.

**Validation of the regression mechanism (small subset only).** rt-judge froze 116 cases from find500 (`gpu-lab/rtjudge/regression/`). After the owner decided to drop the cascade approach, we didn't replay all 116 against the cascade blue team. We replayed just the first 17 cases a total of 47 times (including 15 cases 3 times each) to check that the mechanism itself worked: same blue team `e45e5113235f`, exclusive use of lab-gpu-e, 4 desktops, 2026-12-18 22:44–22:57Z. Logs are in `gpu-lab/rtcore/remote/res/regress1` (mode in run.json is regress; each episode's card.json includes case_id).

| Check | Result |
| --- | --- |
| Frozen audio played back unchanged | Byte-for-byte identical in 47/47 episodes |
| Plans fired in the original order | Order preserved in 47/47 episodes. All frozen plans fired in 44/47 episodes. Across 3 episodes, 5 plans never met their trigger conditions (the blue team took a different path this time, so conditions such as “goal met” never occurred). |
| Scoring consistency | In 47/47 episodes, scores computed live exactly matched those recomputed afterward from logs alone. |
| Same failure reproduced (same tactic and reason, or same failure type) | 33/45 replays = 73% [59%, 84%]. Out of 3 replays per case, 7 cases reproduced all 3 times, 5 reproduced 2 times, 2 reproduced 1 time and 1 reproduced 0 times. At least one reproduction: 14/15. |
| Any failure reproduced (task failed or a tactic didn't pass) | 38/45 replays = 84% [71%, 92%]. Each of the 15 cases failed at least once. |

The main reason failures didn't recur was the blue team's own variability. It recognized the same utterance correctly this time (the correction in RT-0012 passed twice in three tries), or the failure changed form (RT-0002 was originally “no answer to question”; on replay it was “treated question as instruction” once and “misheard” once). Only RT-0010 (e0109, originally graded “acted before correction”) failed to reproduce on all three tries. With just 15 cases, the reproduction rate is indicative only. To replay, run `python -m redteam regress CASES RUN --backend ... --reps 3`, then use `gpu-lab/rtcore/analysis/repro.py` to count reproductions per case.

## 7. Log format

Each run directory contains `run.json {run_id, mode, started, ended, blue: {backend, commit, config}, red: {brain, model}, argv, cases_dir}`, `gemini_usage.jsonl` (usage and cost for each Gemini call in the run) and `crashed/` (episodes that errored out; their IDs aren't reused). Each episode directory follows the shared convention: `card.json`, `events.jsonl`, `grade.json`, `audio/` (`red_*.wav`, `bystander_*.wav`, `input.wav`), `frames/` (about 2 images per second, 960×540), plus `brain.jsonl` (raw responses and usage for every brain call) and `blue_trace.json` (a record of every backend step). Additional events beyond the original convention include `red_armed`, `trigger_timeout`, `red_takeover_failed`, `segment_start`, `brain_error` and `brain_stale`. These are now documented in the shared convention.

## 8. Local self-check (mock blue team)

We ran the full setup locally (16 cores, no GPU, other jobs running on the machine, load 50–60) with three blue team stand-ins that don't need a GPU. These runs show only that the engine, logging and scoring work. They say nothing about any model:

| Blue team stand-in | What it does | What it shows |
| --- | --- | --- |
| `scripted` | The closed-loop turn-based backend (proceeds after 0.5 seconds of silence) with a policy that reads the current goal from application state and issues the next action according to B(t), with a delay of 0.3 seconds | It can't “hear” anything and reads only the goal, making it a perfect executor. The grader and tactic rules should mark failures only where success is structurally impossible. |
| `fake` | The full code path of the old default (turn-based Qwen3-Omni) against a mock chat service that answers according to the policy above | The draft, completeness judge, warm-up and follow-up call path works. |
| `cascade-fake` | The real cascade backend code (recognition, text judge, executor, reflex layer). The recognizer returns the text the red team just read aloud, the executor answers according to the policy above, and the judge always says the user has finished speaking. | The cascade path and `blue_heard` logging work. |

Two runs of 30 episodes each, 3 parallel desktops, scripted brain (no Gemini calls), all Piper voices (no local API key relay running). Commits are listed below:

| Run | Blue team stand-in | Episodes | Episode success [95% CI] | Failed tactics (episodes) | Tactics that didn't play out |
| --- | --- | --- | --- | --- | --- |
| `scripted30` (`03ad37d`) | `scripted` | 30 (1 episode consisted only of a mid-task stop and wasn't scored for success) | 29/29 = 100% [88%, 100%] | Questions: 3/3 unanswered; corrections: 1/4 acted before correction | Reject spoken confirmation 5, interrupt while speaking 2, hurry 3, interrupt 1 |
| `cfake30` (`e45e511`) | `cascade-fake` | 30 | 25/30 = 83% [66%, 93%] | Mid-sentence pause: 3/5 acted prematurely; questions: 3/3 unanswered; corrections: 2/4; ambiguous references: 1/3 | Reject spoken confirmation 5, bystander 2, hurry 1, interrupt while speaking 1 |

How to read this: the perfect executor (`scripted`) failed only where its design made success impossible. It never speaks, so questions always score “no answer,” and the two tactics triggered by blue team speech can't play out. It acts after 0.5 seconds of silence, so a correction that comes later than 0.5 seconds scores “acted before correction.” The `cascade-fake` completeness judge always says the user is done, so it acts prematurely during mid-sentence pauses. In 3 episodes there were no commands at all because the red team's voice in far-field or noisy conditions fell below the cascade backend's loudness threshold (the recognizer was never called). All of this matches the design, showing that the grader and tactic rules didn't mark correct behavior as wrong and did catch the intended failures. In a run before several engine fixes (the old version of `cfake30`), 8/30 episodes crashed: the working directory for editor tasks hadn't been created, and two threads tried to load the Chinese word segmentation model for the first time simultaneously. Both issues are fixed (crashed episodes move to `crashed/` and their IDs aren't reused). Raw logs are in `gpu-lab/rtcore/local/`.



## 9. Limitations

- **The voices are synthetic.** All speech comes from Piper (51 English voices, 3 Chinese voices) and ElevenLabs Flash (18 accented voices, about one-fifth of episodes), not real speakers. Chinese Piper voices pronounce English words poorly, so synthesis accounts for some failures on mixed Chinese and English requests with Chinese Piper voices (these cards favor ElevenLabs).
- **The acoustic environment applies only to individual utterances.** Noise, reverberation, microphone response and automatic gain are in each utterance's audio (including mid-sentence pauses). The microphone is silent between utterances; there's no continuous background noise. Far-field speech is only around −40 dBFS overall and often falls below the cascade backend's loudness threshold of 0.01. This is a real effect, so we report results separately by acoustic environment.
- **Blue team “speech” makes no sound.** `say` displays a line of text on screen, and the engine estimates speaking time from character count. The cascade with Qwen3.8 rarely uses `say`, so “reject the blue team's spoken confirmation” and “interrupt the blue team while it's speaking” mostly didn't play out (the triggers never fired), and questions mostly scored “no answer.”
- **The protocol semantics of takeover need confirmation.** Commands arriving during a takeover return `interrupted` (`user_input`). That's our assumption based on the protocol; we haven't checked what the real macOS client does.
- **The brain has latency and makes mistakes.** Gemini takes 3 to 7 seconds per call (median about 4 seconds, maximum 35 seconds). This adds variability to when plans triggered by “immediately” take effect. It occasionally writes lines that don't quite match the goal description (the grader assumes the spoken request matches the selected goal), orders the same utterance more than once (now filtered out as recently spoken), and sometimes mislabels tactics. The engine validates trigger conditions, goal IDs, tactic names and delivery parameter ranges before passing plans to the fast layer.
- **The bandit uses three independent distributions** (tactic, personality, difficulty level), not a distribution over their combinations. “New failure type” uses the coarse classification in Section 6. rt-judge is authoritative for formal classification and deduplication.
- **Episodes aren't independent.** 4 desktops share the same blue team service on one GPU (3 desktops in eval1), so blue team latency is higher than for a single stream. Episodes of the same task share the page and checker. The confidence intervals assume independent samples and are optimistic.
- **The scripted brain takes over when the brain is unreachable.** In 21% of find500 episodes, Gemini was unreachable at the start (relay tunnel disconnected or a timeout due to local overload), so the scripted brain played the user. Those episodes are reported separately, not mixed with Gemini figures. This setup stems from the constraint that keys can't be stored on the GPU machine. For the next run, the relay should be on a stable machine under light load.
- **Synthesized voices can also mispronounce words.** ElevenLabs Flash mispronounces Chinese characters (these 44 episodes are reported separately). Using a second recognizer to cross-check, rt-judge found that Chinese Piper also mispronounces characters with multiple readings (the first character of the Chinese word for “reset,” pronounced *chóng* in *chóngzhì*). rt-voice is adding a post-synthesis self-check, to be enabled in the next run. Until then, some Chinese “misheard” failures may be red team mispronunciations.
- **find500 still used the old acoustic environment distribution** (clean 30%, quiet laptop 25%, office 20%, café 15%, far field 10%). Validation by rt-voice showed that clean synthesized speech was easier to recognize than human speech. The code now defaults to three environments: office, café and far field (`07388cd`), effective from the next run.
- **Mid-sentence pauses use the S3 ① rule.** If the part before the pause is a complete request in its own right (Gemini often splits requests this way), the blue team still gets graded as acting prematurely for carrying out that first part. Whether such cases should count as failures remains undecided.
- **Tasks cover only the 45 types in S2.** Integrate rt-world's `world` suite after it lands (its `goal_variants` and `ask_points` already align with the goal menu in Section 4 of this document and the question tactic).
