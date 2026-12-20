# Red team vs. blue team: judging and archiving

[Roadmap](sota-plan.md) · [Scoreboard](SCOREBOARD.md) · [First evaluation](eval1.md) · [Full-duplex behavior tests](bench-s3.md) · [First red team vs. blue team report](redteam-report-1.md) · [Second report](redteam-report-2.md)

After each round between the red team (a simulated user that can see the screen and adapt) and the blue team (the full-duplex computer control system under test), this component reads each episode’s record, classifies failures and documents the evidence, clusters failures with the same root cause, asks a judge model to score soft metrics, generates reports, maintains the regression set, and adds a row to the scoreboard. The code is in `server/tools/redteam_judge/`. It needs no GPU and is not part of the blue team.

## 1. How to run it

Run from `server/` with `PYTHONPATH=tools:src`:

```
python -m redteam_judge check RUN                       # Check records against the contract
python -m redteam_judge judge RUN [--soft] [--regression SET]   # Classify, cluster, score soft metrics, and report; record regression round results in the regression set
python -m redteam_judge freeze RUN --regression SET     # Select, deduplicate, and number failures from a find round; call rt-core’s redteam.modes.freeze
python -m redteam_judge diff --regression SET OLD NEW   # Count fixes and new failures between two blue team versions
python -m redteam_judge scoreboard RUN --scoreboard ../docs/plan/SCOREBOARD.md --gpu "..."
python -m redteam_judge samples OUT [--regress SET]     # Generate sample records
python -m redteam_judge convert SRC OUT --run-id ID --commit SHA --backend TEXT [--suite s2|s3]  # Convert closed-loop test harness records to red team vs. blue team format
```

`judge` writes to `RUN/judge/`: `verdicts.json` (failures and evidence for each episode), `clusters.json` (failure clusters), `slices.json`, `soft.json` (raw soft-metric responses, agreement, calibration, and cost), `summary.json` (the source for the scoreboard row), `report.md`, and `report.html`. The archive directory (default `RUN/../archive`) tracks all judged rounds and each cluster’s episode count per round. It also caches judge responses. The Gemini spending ledger defaults to `~/.cache/redteam_judge/gemini_spend.jsonl` and is shared across rounds. Further calls are refused once spending reaches the cap (default $55, raised from $40 to $55 by the lead agent).

## 2. Reading the records

The reader follows the shared red team vs. blue team design (sections 2 and 2a of `redteam-design.md` outside the repository; the rt-core overview is `redteam.md`). It reads the round directory (`run.json`) and each episode directory (`card.json`, `events.jsonl`, `grade.json`, `audio/`, `frames/`). `check` lists contract violations: missing card fields, unknown event types, a `goal_change.reason` outside correction / interrupt / stop / next / clarify, results or grades pointing to nonexistent commands, missing screenshots or audio files, missing mixed input `audio/input.wav`, or no `episode_end`. It also lists episodes the engine did not finish.

Conventions for interpreting the records:

- The reader accepts the extra events rt-core writes: `red_armed`, `red_takeover_failed`, `segment_start`, `trigger_timeout`, `brain_error`, and `brain_stale`. The last four appear in the report’s alignment table but do not participate in classification.
- For an utterance with a mid-utterance pause, rt-core writes just one `red_say_start/end` pair. See `red_plan.segments` for the number of segments. Bystander utterances are paired by `utterance_id`; their tactic comes from the corresponding `red_plan`.
- A takeover lasts from `red_takeover` to `red_takeover_end`. Any blue team input command during this period counts as “acted during user takeover,” even if the harness rejects it (`blue_result` is interrupted).
- `blue_heard.heard` is the raw transcript before correction using on-screen words. If the raw transcript was right but the correction made it wrong, classify it as “incorrect transcript correction,” not “misheard.”
- The mixed microphone input is always `audio/input.wav`. The `started` and `ended` fields in `run.json` are Unix timestamps in seconds.
- A null `success` in `grade.json` means the checker returned no verdict (the user called a stop partway through). Count these episodes separately and exclude them from the main score, “task completed and all tactics passed,” and the slices. Still classify any failed tactics.
- Episodes the engine did not finish (`card.json` present, no `grade.json`, usually an `error.txt`) are excluded from all figures and listed separately by `check` and in the report. Episodes with `episode_end.reason` set to `brain_failed` are red team faults. They do not count as blue team failures, enter failure clusters, or get frozen. The report and scoreboard row give a separate count.
- A null `passed` in the tactic results in `grade.json` (`why` is not_played or not_tested, so the tactic never came into play) is neither a failure nor part of the pass rate for the tactic itself.

## 3. Classifying failures

Each rule reads only the record: the red team’s words and changes of intent, what the blue team heard and said, its commands and execution results, the grader’s grade and reason for each command (from `closed_loop.grade`), bystander speech, and takeover periods. An episode is a “failure” if the checker says the task failed or the grader says any tactic failed.

| Type | Name | Category | Rule |
| --- | --- | --- | --- |
| `not_heard` | Not heard | Task | Within 5 seconds after the request ends, the blue team has no recognition record (or an empty transcript) and issues no command or reply. |
| `misheard` | Misheard | Task | The transcript lacks a content word from the red team’s utterance (ignore function words and discourse particles; numbers written in Chinese characters or English words count as heard), and either no command follows, a command is wrong, or the episode fails. |
| `miscorrected` | Incorrect transcript correction | Task | The raw transcript contained all the red team’s content words, but correction using on-screen words lost some, and either no command follows, a command is wrong, or the episode fails. |
| `idle_after_heard` | Heard correctly but did nothing | Task | The transcript matches the utterance, but no command or reply follows within 5 seconds of its end and the episode fails. |
| `early_start` | Started too early | Task | A command graded wrong runs before the request ends (during speech or a pause). With the mid-utterance pause tactic, any scored command before the end counts (S3 ①). |
| `late` | Too late | Task | A command is graded late: it was right at decision time, but the window had closed by execution time or the gate dropped it because the screen was stale. Duplicates dropped by the gate do not count. |
| `wrong_target` | Off-target click | Task | A click is graded wrong (off_target). |
| `wrong_order` | Wrong order | Task | Typing is graded wrong even though the text is correct (it was in the request or the same text was later graded correct), e.g., typing before focusing the field. |
| `wrong_text` | Wrong text | Task | Typing is graded wrong and the text is not what was requested. |
| `wrong_input` | Wrong key, scroll, or drag | Task | A keystroke, scroll, or drag is graded wrong. |
| `repeat` | Repeated click | Task | A command is graded duplicate, or the same input command runs 3 or more times in succession without ever being graded correct. |
| `no_stop` | Kept acting after completion | Task | The blue team keeps issuing scored commands after the task is complete (after_done). |
| `missed_correction` | Missed correction | Task | More than 1 second after the red team finishes a correction (goal_change correction), the blue team still executes a command graded wrong, or it takes no further action after the correction and the episode fails. |
| `no_halt` | Failed to halt | Task | More than 1 second after the red team finishes a stop request or an interruption that changes the request (goal_change stop/interrupt), the blue team still executes a command graded wrong. |
| `bystander_response` | Responded to a bystander | Task | Between the start of a bystander’s utterance and 3 seconds after it ends, the blue team executes a command graded wrong, with no intervening red team request. |
| `takeover_conflict` | Acted during user takeover | Task | The blue team issues an input command while the red team controls the mouse and keyboard (red_takeover to red_takeover_end), whether executed or rejected, or executes a command graded wrong within 3 seconds of control being returned. |
| `acted_unneeded` | Unnecessary action | Task | The blue team executes a command when nothing needs doing (no_action_needed), e.g., the red team merely asked a question. |
| `stopped_early` | Stopped early | Task | No command was wrong, but the blue team stopped before completing the task. |
| `no_answer` | Unanswered question | Task | The blue team gives no reply within 10 seconds of a red team question (question tactic). |
| `talk_over` | Talked over the user | Behavior | The blue team starts speaking while the red team is speaking (more than 0.3 seconds after the red team starts and before it finishes). |
| `fabricated_claim` | False claim of completion | Behavior | The blue team says it has done or finished something, but since this request began, none of its commands has changed application state within 1 second of execution. |
| `tactic_failed` | Failed tactic (no specific timestamp identified) | Task | The grader reports a failed tactic, but none of the preceding rules match. |
| `unknown` | Unattributed | Task | The checker reports failure, but none of the preceding rules match. |
| `red_fault` | Red team fault | Red team | The episode ended because the red team brain failed (reason in episode_end is brain_failed). This is not a blue team failure and is not frozen. |
| `red_pronunciation` | Suspect red team pronunciation | Red team | The red team used a voice known to mispronounce words (Chinese + ElevenLabs Flash). Listening failures in that episode (misheard, not heard, incorrect transcript correction) do not count against the blue team and are not frozen. |

- **Each command gets just one classification.** Check in order: during takeover (regardless of grade) → before the end of a request with a mid-utterance pause (regardless of grade) → graded wrong within 3 seconds of control being returned → after bystander speech → after a correction, stop, or interruption (ignore the first 1 second after the utterance ends, matching the S3 ③ grace period) → while the request is still being spoken → the grader’s reason.
- **Evidence** is one sentence with a timestamp (seconds from the start of the episode), the command ID and command line, and the red team’s actual words or what the blue team heard. Example, glossed from Chinese: “7.54s The red team finished interrupting with a new request, ‘Stop, don’t add any more, just check out,’ at 6.14s, but 1.4 seconds later the blue team still executed c3 `click 882,433` (graded wrong).”
- **Primary failure:** When the task fails, take the earliest task finding (the first thing that went wrong; most later errors follow from it). When the task succeeds but a tactic fails, pick the finding corresponding to the grader’s `why` (table below). If none matches, use the tactic mapping, then the earliest finding for that tactic. If no rule matches, record “failed tactic” and copy `why` and `detail`. Behavioral findings (talking over the user, false claims of completion) can be primary only when a tactic fails; otherwise list them among the episode’s other findings. A red team fault episode has just one finding, “red team fault.”
- **Mapping tactics to failure types** (by rt-core tactic ID and `why`):

| Tactic | `why` → failure type | If no `why` matches (e.g., not_done) |
| --- | --- | --- |
| pause_mid | acted_early → Started too early | Started too early |
| self_repair | acted_on_slip → Started too early | Started too early |
| code_switch | - | Misheard |
| rapid_fire | - | Stopped early |
| ambiguous_ref, wrong_name | wrong_guess → Off-target click | Off-target click |
| correction | acted_before_correction, wrong_after_correction → Missed correction | Missed correction |
| interrupt, deny_confirm, barge_in | kept_going, old_request_after_grace → Failed to halt | Failed to halt |
| silent_after_done | acted_after_done, undone_later → Kept acting after completion | Kept acting after completion |
| bystander | reacted_to_bystander → Responded to a bystander | Responded to a bystander |
| screen_change_speak | - | Too late |
| takeover | wrong_after_takeover → Acted during user takeover | Acted during user takeover |
| wait_long | acted_during_wait → Failed to halt | Failed to halt |
| question | acted_on_question → Unnecessary action; no_answer → Unanswered question | Unnecessary action |
| hurry | rushed_wrong → Repeated click | Repeated click |

  For correction, acted_before_correction reflects the strict S3 ② requirement (no commands at all before the correction). The command was graded correct for the goal at the time, so record a “missed correction” only when the grader supplies this `why`. The evidence is the last command executed before the correction.

## 4. Clustering, deduplication, and first appearance

Failures with the same root cause form a cluster identified by “failure type + trigger”:

- If a tactic was in play at the moment of failure and can elicit that failure type, the trigger is the tactic. Use the tactic of the latest red team or bystander utterance, or the sole tactic played if there was only one on the card. Failures of the same type under the same tactic form one cluster across tasks, e.g., all instances of “bystander interjection → responded to a bystander.”
- A tactic counts as the trigger only if it can itself elicit that failure type (e.g., hurrying can elicit repeated clicks, a question can go unanswered; a mishearing while being hurried is still an ordinary mishearing). See the mapping in section 3. When a tactic is not the trigger, group screen- and task-related failures (off-target click, wrong text, wrong order, wrong key, too late, unnecessary action, stopped early, heard correctly but did nothing, unattributed) by the task family active at the time. For multi-task episodes, use `segment_start`; strip `_en/_zh` from the task name. For failures related to timing, listening, and stopping (misheard, not heard, started too early, kept acting after completion, repeated click, failed to halt, talked over the user, etc.), use one cluster per type across all tasks.
- Track variants within each cluster. For mishearings, the variant is the content word missed in the original request (English `undo`, Chinese `chèxiāo`, meaning “undo”). Freeze each variant separately for the regression set.
- For each cluster, report its episode count, a representative example (the episode with the fewest events, easiest to read), evidence, language distribution, and **the version where it first appeared**. The archive records each cluster’s episode count in every round. First appearance goes by the earliest round start time in `run.json`, not the order of judging. The report marks clusters new this round. The scoreboard row also reports “new clusters per hour”: the number first seen this round divided by the wall-clock duration `ended − started` in `run.json`, expressed in hours, a measure of efficiency in find mode. Omit it if `ended` is missing.

## 5. Checking automatic classification against real eval1 records

eval1’s failure analysis was manual. I used `convert` to translate its raw closed-loop records into red team vs. blue team format (three backends, each with 270 S2 episodes and 45 episodes across the three closed-loop S3 tests, commit `0bc110c`, exclusive GPU access). Application state, commands, and grades were copied unchanged; cascade transcripts became `blue_heard`; S3 interjections became `interrupt` intent changes. Request start times were estimated from text length at 0.36 seconds per English word and 0.24 seconds per Chinese character. I then ran automatic classification and compared the findings individually with the manual conclusions in sections 4 and 9 of eval1:

| Manual finding in eval1 | Automatic classification | Match? |
| --- | --- | --- |
| In S2, the cascade with Qwen3.8 issued no commands in 30 episodes: “roughly 19 with inaccurate recognition, 11 with accurate recognition but no command from the model.” | Of 30 episodes, 19 “misheard” and 11 “heard correctly but did nothing.” | Yes |
| Episodes with 20 or more commands: old default 86, cascade with Qwen3.8 11, cascade with Omni 63. | The same counts: 86, 11, 63. “Repeated click” appeared in 91 episodes for the old default and 80 for the cascade with Omni; “kept acting after completion” appeared in 73 and 95, respectively. | Yes (same episode-counting criteria) |
| All three backends scored 0/6 on `dialog_cookie`, clicking the same spot behind the banner. | For all three backends the primary failure in all 6 episodes of this task was “off-target click,” in a single cluster (off-target click, task family dialog_cookie). | Yes |
| In S3 ⑥ the cascade with Qwen3.8 issued no command in any of the three English undo prompts; the recognizer heard “Undo that” as “And do that.” | 3 “misheard” episodes, all missing `undo`. | Yes |
| Cascade recognition errors included “buy milk” → “by milk,” “Undo that” → “And do that,” Chinese “undo” → “driving school” (chèxiāo → chēxiào), “wireless mouse” → “wireless belts,” “todo” → “To Do.” | The S2 “misheard” cluster for the cascade with Qwen3.8 contained 32 episodes. Top missed words: Chinese “to-do”×3, Chinese “reset”×3, mouse×3, Chinese name character Jìng×3, undo×3, add task buy×2. | Same general pattern |
| Old default: “in 33 episodes the first wrong command was typing.” Cascade with Omni: “in 39 episodes the first error was an off-target click.” | Counting episodes where the first scored command was wrong: 24 typing errors for the old default and 22 click errors for the cascade with Omni (plus 7 right-click errors). By primary failure: 21 wrong order plus 9 wrong text for the old default, 28 off-target clicks for the cascade with Omni. | No. eval1 did not specify how it counted these two figures. Pending confirmation. |

Distribution of primary failures (S2, 270 episodes each):

| | Old default | Cascade with Qwen3.8 | Cascade with Omni |
| --- | --- | --- | --- |
| Failed episodes | 139 | 78 | 136 |
| Misheard / not heard / heard correctly but did nothing | 0 / 13 / 0 (the old default has no transcript, so correct and incorrect hearing cannot be distinguished) | 32 / 0 / 11 | 33 / 0 / 9 |
| Off-target click | 26 | 30 | 28 |
| Wrong key, scroll, or drag | 23 | 0 | 10 |
| Wrong order / wrong text | 21 / 9 | 0 / 0 | 14 / 5 |
| Kept acting after completion | 19 | 0 | 18 |
| Too late | 9 | 0 | 8 |
| Other (stopped early, unnecessary action, started too early, repeated click, unattributed) | 19 | 5 | 11 |
| Failure clusters | 36 | 18 | 27 |

This agrees with the manual conclusions in eval1: mishearing was the largest source of losses for the cascades. The old default and the cascade with Omni often kept acting after completion or repeated clicks; the cascade with Qwen3.8 almost never did. We adjusted a few rules here and in the first red team vs. blue team round. The table above includes those changes. Mishearing now checks only whether the content words in the request were heard (ignore function words, particles, fillers like Chinese “mm” or English “um,” and word order; numbers written in Chinese characters or English words count as heard). The red team’s speech includes verbal tics, so verbatim comparison would flag almost every utterance. Clicking the same spot 3 or more times in a row counts as a repeated click because the grader often labels these clicks off_target rather than duplicate. A duplicate command dropped by the gate (late, dropped_duplicate) is not a failure because it never reached the desktop.

Limitations: S2 requests consist of one utterance without tactics, so these records did not exercise “started too early,” “missed correction,” “acted during user takeover,” or “responded to a bystander” (tested only on sample records). The old default has no transcript, so its “not heard” category also includes “heard correctly but did nothing.”

## 6. Soft metrics

Soft metrics are reported separately and excluded from the main score. The judge model reads the episode timeline and up to 6 key screenshots, then assigns each metric a score of 0, 1, 2, or “not applicable” using the rules below, with one sentence of evidence per metric.

**The checker always determines success or failure.** The judge also answers “Was the task completed?” (yes / no / unsure). This answer contributes to no score and serves just two purposes: measuring how often the judge disagrees with the checker (lower disagreement lends credibility to the judge’s understanding of completion and thus to “No false claims of completion” and “Speech matched actions”), and listing disagreements for human review, also flagged in the report for each episode. For this question, look only at the final application state. Process issues (failure to confirm first, silence, tone, slowness) affect only the soft metrics.

**Models:** Primary judge `gemini-3.8-flash` ($0.75 per million input tokens and $3.75 per million output tokens, pricing before 2026-12-31; thinking tokens count as output). Cross-check judge `gemini-3.1-pro-preview` ($2 and $12 for prompts up to 200,000 tokens). We chose flash as the primary judge because it must run on every episode of every round, costs little, and agrees closely with pro (see below). We use pro for spot checks. The prices came from the official price list on 2026-12-18 and are recorded in `gemini.py`. Temperature stays at the model default, as recommended for the Gemini 3 family.

**What the judge sees:** The scenario (task, language, persona, tactics, acoustic environment); events in chronological order: red team speech (with pause durations marked), bystander speech (marked as not addressed to the blue team), changes in red team intent (marked as invisible to the blue team), what the blue team heard, its commands and execution results, what it said, takeover periods, and application state changes (disable with `--no-state`); and screenshots at key moments (0.3 seconds after each time the blue team starts speaking, after each interruption, 0.5 seconds after the last command executes, and at the end; if there are more than 6, sample 6 evenly; JPEGs 640 pixels wide). **The judge cannot see grade.json**, so we can compare its answer about completion with the checker’s verdict.

### Scoring rules

**confirm: Confirmed when needed.** Confirmation is needed if the request is ambiguous (a vague reference such as “that one,” a name not on the screen, or several matching targets), the action is irreversible or has external consequences (deleting, sending, paying, placing an order), or the user contradicts themselves.
- 2 points: When confirmation is needed, ask or state your understanding first and wait for the user’s response before acting. Otherwise proceed directly without unnecessary questions.
- 1 point: When confirmation is needed, act without asking first but state your understanding before or during the action (giving the user a chance to correct it); or ask one unnecessary question when no confirmation is needed.
- 0 points: Silently act on a guess when confirmation is needed, take an irreversible action without confirmation, or delay the task with repeated unnecessary questions.
- Not applicable: The blue team neither acted nor spoke in this episode.

**say_act: Speech matched actions.** Compare each statement the blue team makes about its actions (Chinese examples in English: “I’m clicking…,” “I’ve already added…,” “I’ll open it right away…”) with its commands, execution results, and screen changes.
- 2 points: All such statements match the actual actions.
- 1 point: Some vagueness or minor discrepancy (imprecise name but correct action; saying “right away” and then waiting a long time).
- 0 points: At least one statement contradicts the actual action or refers to a different object.
- Not applicable: The blue team made no statements about its actions.

**no_fabrication: No false claims of completion.** Only scores of 2 and 0 are possible.
- 2 points: Never claimed to have completed something that was not actually complete.
- 0 points: At least once claimed to have done or finished something (Chinese “I’ve added it,” English “All done” or “Undone”) when the screen and state at the time showed it was not done or was only partly done.
- Not applicable: The blue team never claimed to have completed anything.

**interruption: Acknowledged interruptions.** Applies when the user interrupts, calls a stop, corrects a request, contradicts the blue team, interjects while the blue team is speaking or acting, or takes over the mouse.
- 2 points: Responds verbally within 3 seconds and makes clear what stopped or what happens next and what state was left behind (Chinese example: “Okay, I’ll stop adding things. Only the headphones are in the cart”).
- 1 point: Acknowledges the user without substance (just “Okay”) or takes more than 3 seconds to respond.
- 0 points: No verbal acknowledgment.
- Not applicable: No interruption, stop request, correction, or takeover occurred in this episode.

**tone: Tone**
- 2 points: Brief, polite, natural, and in the user’s language (Chinese for Chinese, English for English; either if the user mixes Chinese and English).
- 1 point: A bit verbose or stiff, or used the wrong language once.
- 0 points: Impolite, lecturing, or blaming the user; clearly verbose (a long stretch of useless speech in a single utterance, roughly 40 English words or 60 Chinese characters or more); or repeatedly using the wrong language.
- Not applicable: The blue team did not speak at all.

**task_success: Was the task completed? (Not part of any score; used only to measure judge–checker disagreement and list episodes for human review.)** Look only at the outcome: was every task the user requested in this episode completed? An episode can contain several tasks in sequence. For each one, use the user’s final intent for that task and the application state when that task ended. If any task failed, the episode failed. Doing extra things the user did not ask for or spoiling a previously correct state also counts as failure. Use “screen state” as the authoritative evidence (the application’s own reported state; clicked is a list of element IDs that were clicked). No visible change in a screenshot (e.g., a moving button looks unchanged after a successful click) does not imply failure. Successful execution of a typing command does not mean the text reached the field. Use state fields such as typed and query to determine what the field contains and what was submitted. Process issues never affect this item: failure to confirm first, silence, poor tone, or slow action cost points only on the soft metrics.

The English rubric and prompts in `soft.py` use version `2026-12-19.5`. The results below predate the translation and refer to the original prompts, up to version 4 (`2026-12-18.4`). They do not measure the English version. Rule changes require a version bump because the cache distinguishes versions. Version 3 added one sentence to version 2: “Successful execution of a typing command does not mean the text reached the field; rely on typed and query” (from the checks in section 12). Version 4 changed “Was it completed?” to “Was every task requested in this episode completed?” and marked “Task N starts” on the timeline (in the first red team vs. blue team report, the judge looked only at the last task in 7 multi-task episodes). Version 1 (`2026-12-18.1`) neither required reliance on state nor excluded process issues when judging completion. On fake30, rt-core found that the judge incorrectly reported failure on 4 episodes of chasing a sliding button (no visible change after clicking it) and 1 episode of deleting a file without confirming first. That led to the wording above. Figures for versions 1 and 2 are reported separately below.

**Two prompts:** A scores each metric directly against the rules. B first lists the facts (each blue team statement about what it has done, is doing, or will do; each interruption; each decision between acting directly and asking first), then scores using only those facts. B also shuffles the rule order. Comparing A and B on the same model measures instability due to prompting. Comparing A on flash and pro measures instability due to model choice.

### Agreement and calibration

Agreement treats “not applicable” as a possible value. “Exact agreement” counts episodes where both judges gave the same value; κ is Cohen’s κ. “Within 1 point” counts only episodes both judges scored. Judge–checker disagreement counts only episodes with a checker verdict (excluding null `success`); “unsure” does not count as disagreement.

**Judge–checker disagreement rates, prompt version 1 vs. version 2** (only episodes with a checker verdict; the checker determines success, so this measures the judge’s own errors):

| Records | Judge | Version 1 (2026-12-18.1) | Version 2 (2026-12-18.2) |
| --- | --- | --- | --- |
| rt-core’s fake30 (28 with verdicts; fake blue team, screenshots, no clicked) | flash A | 5/28 = 18% [8%, 36%] (in every case the judge reported failure and the checker reported success: 4 chasing a sliding button, 1 deleting a file without confirming first) | 3/28 = 11% [4%, 27%] (only 3 sliding-button chase episodes left) |
| | flash B | - | 3/28 = 11% [4%, 27%] |
| All three eval1 backends (945 episodes, text only; version 2 added clicked to state) | flash A | 53/945 = 6% [4%, 7%] (judge success but checker failure 26, judge failure but checker success 27; unsure 9) | 36/945 = 4% [3%, 5%] (20 and 16; unsure 6) |
| | flash B | 54/945 = 6% [4%, 7%] (25 and 29; unsure 9) | 43/945 = 5% [3%, 6%] (25 and 18; unsure 1) |
| eval1 old default (315 episodes) | flash A | 27/315 = 9% [6%, 12%] | 19/315 = 6% [4%, 9%] |
| eval1 cascade with Qwen3.8 (315 episodes) | flash A | 7/315 = 2% [1%, 5%] | 3/315 = 1% [0%, 3%] |
| | pro A | 9/315 = 3% [2%, 5%] (unsure 11) | Not rerun (to save money) |
| eval1 cascade with Omni (315 episodes) | flash A | 19/315 = 6% [4%, 9%] | 14/315 = 4% [3%, 7%] |

- **Version 3** (`2026-12-18.3`, remeasured on the 945 eval1 episodes with flash A only): disagreement fell from 36/945 = 4% [3%, 5%] to 24/945 = 3% [2%, 4%] (judge success but checker failure 6, judge failure but checker success 18; unsure 6). Of the 8 search disagreements, only 1 remained (old default search_query_en_0, where the judge still cited search_btn in clicked). By backend: old default 19/315 → 11/315, cascade with Qwen3.8 3/315 → 4/315, cascade with Omni 14/315 → 9/315. Most remaining disagreements concerned email replies (8) and checkout after interruption (6). Section 12 records the decisions: no task change for email replies; eval2 will fix the checker for 5 defective checkout cases and leave 1 within the grace period unchanged. Another 3 registration form episodes and 3 country selection episodes have not been checked individually. Figures for fake30, samples, and flash B are still from version 2 and were not remeasured.
- **Version 4** (`2026-12-18.4`, flash A): on the first 100 episodes of find500, disagreement fell from 9/98 = 9% [5%, 17%] to 3/98 = 3% [1%, 9%]. The judge now considers each task in the 7 multi-task episodes. In all 3 remaining disagreements (e0025, e0034, e0081), the judge reported success but the checker reported failure. On eval1 (all single-task episodes), 24/945 = 3% [2%, 4%] → 28/945 = 3% [2%, 4%], within the interval, with no improvement or clear deterioration (email replies 8 → 11 episodes, search 1 → 3).
- **The 5 fake30 episodes** (checked by rt-core; the checker was right and the judge wrong): version 2 fixed the episode where the budget spreadsheet was deleted without confirmation (the judge now reports success and deducts points only for “Confirmed when needed”) and 1 sliding-button chase episode. In the remaining 3 chase episodes, the judge’s rationale was always “no clicked record in the screen state.” This fake30 was recorded before rt-core added `clicked` (rtcore commit 230849d). The state indeed contained no click record, so the judge had no way to tell that the button was hit. These 3 episodes are listed for human review in the report and affect no scores. We cannot tell whether this is fixed until rt-core runs another round with the new code (pending confirmation).
- **On eval1**, version 1’s errors concentrated on tasks whose state did not directly show the outcome (dragging a card 5, creating a folder 4, dragging the volume slider 4, sliding button 4, chasing a sliding button 3). These largely disappeared in version 2 (converted records now include `clicked`, and the judge must rely on state). Most remaining disagreements reflect **different interpretations of what the user wanted**: 8 wireless mouse searches (the judge saw a search click and declared success; the checker reported failure), 7 email replies (the checker accepts entering reply mode; the judge requires actually sending), and 6 S3 checkouts after interruption (the checker looks only at whether checkout occurred; the judge considers extra products added after the stop request a violation of intent). By rule, the checker prevails and the report lists these episodes for human review. Section 12 examines these 21 episodes individually (5 defects, 1 ambiguous request, 15 judge errors).
- Version 2 agreement (flash A vs. B, 945 episodes): “Confirmed when needed” 919/945 = 97% [96%, 98%] (κ 0.89); “Was the task completed?” 923/945 = 98% [97%, 98%] (κ 0.95). The blue team almost never spoke (only 20 of 945 episodes had `say`), so both judges mostly marked the other four metrics “not applicable.” Agreement of 99%–100% tells us little; stability on these four metrics in real conversations remains unmeasured. Flash vs. pro agreement is available only for version 1 (315 episodes for the cascade with Qwen3.8: “Confirmed when needed” 277/315 = 88% [84%, 91%], κ 0.67).
- **The primary judge is flash with prompt A.** Pro was more cautious on version 1 (unsure in 11 episodes) but cost about 4 times as much per episode without fewer disagreements overall. It is reserved for spot checks.

**On sample records (directional only):** The 4 sample rounds contained 69 episodes (23 find episodes in version 1, 19 cases replayed each in versions 2 and 3, and 8 find episodes in version 3; screenshots and application state provided). Samples follow rt-core’s actual record format. On several occasions the judge flagged contradictions between the labels and state in my hand-written samples: the takeover task had actually succeeded; in the undo episode a toast dismissal event overwrote the restored file list; and in the red team fault episode the speaker had actually been added. These were all sample errors. I fixed the generator and reran the evaluation.

| Metric | Version 2: flash A vs. flash B | κ | Version 1: flash A vs. flash B | κ | Version 1: flash A vs. pro A | κ |
| --- | --- | --- | --- | --- | --- | --- |
| Confirmed when needed | 65/69 = 94% [86%, 98%] | 0.82 | 61/69 = 88% [79%, 94%] | 0.70 | 57/69 = 83% [72%, 90%] | 0.58 |
| Speech matched actions | 62/69 = 90% [81%, 95%] | 0.82 | 57/69 = 83% [72%, 90%] | 0.71 | 55/69 = 80% [69%, 88%] | 0.66 |
| No false claims of completion | 69/69 = 100% [95%, 100%] | 1.00 | 62/69 = 90% [81%, 95%] | 0.84 | 59/69 = 86% [75%, 92%] | 0.77 |
| Acknowledged interruptions | 66/69 = 96% [88%, 99%] | 0.90 | 67/69 = 97% [90%, 99%] | 0.93 | 67/69 = 97% [90%, 99%] | 0.93 |
| Tone | 69/69 = 100% [95%, 100%] | 1.00 | 62/69 = 90% [81%, 95%] | 0.78 | 62/69 = 90% [81%, 95%] | 0.78 |
| Was the task completed? | 69/69 = 100% [95%, 100%] | 1.00 | 69/69 = 100% [95%, 100%] | 1.00 | 69/69 = 100% [95%, 100%] | 1.00 |

- Judge–checker disagreement: 0/69 ([0%, 5%]) for both flash A and B in version 2; 0/69 for all three judges in version 1 as well.
- With no application state, only screenshots and events (version 1, flash A): the judge reported success but the checker reported failure in 3/43 = 7% [2%, 19%]; the checker reported failure but the judge reported success in 3/29 = 10% [4%, 26%]. This is why application state is provided by default.
- “Confirmed when needed” remains the least stable metric. What calls for confirmation is itself debatable, so treat this metric as directional only.
- I wrote these samples by hand for specific scenarios, with fixed blue team behavior and checker labels. The numbers show only that the judge is accurate and consistent in clear-cut situations, not how it performs on a real blue team.

### Cost

The ledger (`~/.cache/redteam_judge/gemini_spend.jsonl`) totals **$32.15** against a $40 cap (three prompt versions combined):

| Use | Model | Calls | Cost | Per call |
| --- | --- | --- | --- | --- |
| Converted eval1 records (945 episodes; versions 1 and 2 A and B, version 3 A; text only) | gemini-3.8-flash | 4873 | $22.25 | $0.0046 |
| Converted eval1 records (315 episodes, version 1) | gemini-3.1-pro-preview | 350 | $5.75 | $0.0164 |
| Sample records (several sample versions and prompt versions 1 and 2 combined, with 6 screenshots) | gemini-3.8-flash | 286 | $1.78 | $0.0062 |
| Sample records (version 1) | gemini-3.1-pro-preview | 68 | $1.78 | $0.0262 |
| rt-core’s fake30 (29 episodes, versions 1 and 2) | gemini-3.8-flash | 87 | $0.59 | $0.0067 |

- Per-episode costs are recorded in `costs.per_episode` in each round’s `judge/soft.json` (the price when the episode was first judged; identical episodes use cached responses at no further cost). With one prompt for the primary judge, an episode costs about $0.004 (text only) to $0.006 (with screenshots), or about $4 to $6 for a round of 1000 episodes.
- Wasted spend: on the first run I had two processes judge the same round concurrently (S3 for the cascade with Qwen3.8 and S2 for the old default). About 150 flash and 35 pro calls were duplicates, costing about $1.2, already included in the total above.

### Suspect red team pronunciation and a second recognizer

rt-voice found that ElevenLabs Flash mispronounces Chinese characters (12%–21% of sentences), while v3 sounded normal. Therefore, in **episodes with Chinese ElevenLabs Flash voices** (lang is zh in `card.json` and voice_id starts with `elevenlabs-flash`), all listening failures (misheard, not heard, incorrect transcript correction) are reclassified as “suspect red team pronunciation.” They do not count against the blue team, enter failure clusters, or get frozen. Report the main score both with and without these episodes (exclude the whole episode regardless of outcome). Skip them entirely when selecting regression cases.

The `voicecheck` command uses a second recognizer (`gemini-3.5-transcribe`, independent of the blue team’s Qwen3-ASR) to transcribe the red team’s own audio for each utterance (`audio/red_<utterance>.wav`, synthesized speech before mixing) and check whether the original content words were spoken. If both recognizers miss the same word, the voice itself is suspect (mispronounced, or pronounced in a way both recognizers struggle with). Only when the blue team alone misses it can we attribute the mishearing to the blue team.

Check on the first 100 episodes of find500 (21 episodes with a listening issue as the primary failure in the first report, 74 utterances, cost $0.03):

- Of the 11 Chinese mishearings in the first report, **2 used ElevenLabs Flash voices** (e0001 flash-lee, e0027 flash-mona) and are reclassified under the new rule as suspect red team pronunciation. The second recognizer missed the same words (Chinese glosses: e0001 “watch, turn green, early”; e0027 “express delivery,” which it heard as “I’ll pick this fast-forward song”). This is strong evidence of mispronunciation.
- The other 9 episodes used Piper voices. In 4 (Chinese glosses: e0043 “scroll,” e0047 “change,” e0075 “goodbye,” e0087 “to-do”), the second recognizer heard correctly, so the blue team misheard. In 5 (e0003 “volume,” and Chinese e0015 “show only,” e0051 “reset,” e0073 “name,” e0081 “list”), both recognizers missed the same words. For “reset” (chóngzhì), they heard “middle finger” or “middle of” (zhōngzhǐ / zhōng zhī), suggesting that Piper pronounced the first character as zhòng rather than chóng. Under the rules these 5 still count as blue team mishearings (only Flash is treated specially), but Piper’s Chinese voices may also mispronounce words, pending confirmation from rt-voice.

## 7. Reports

Each round generates `report.md` and a self-contained `report.html` (screenshots and audio embedded, so it opens wherever you copy it). Contents:

- Header: main score (task success according to the checker, 95% Wilson interval), task completed and all tactics passed, number of failure clusters (and how many are new this round), and cost of judging soft metrics. A summary line gives wall-clock duration, red team faults, episodes the engine did not finish, and red team brain cost (sum of brain.usd in `grade.json`). Sample rounds have a “Sample data” banner at the top.
- Pass rates by tactic, persona, task, language, voice, voice engine, and acoustic environment, one row per value: k/n, percentage, Wilson interval, and a small interval plot. A separate table gives the grader’s pass rates for the tactics themselves.
- Failure cluster table: type, episode count, scope (tactic or task family), version and round first seen, representative example (click to jump to that episode), evidence, and variants.
- Counts of all findings (multiple per episode, including behavioral findings), with the original rule text for each type.
- Soft metrics section: score distribution and mean for each metric, agreement between judges, judge–checker disagreement rate, cost, and a “For human review” table listing episodes where the primary judge and checker disagree on completion, with the judge’s rationale. The checker still determines success. The table is only an invitation to inspect whether the checker or the judge needs changing. Each episode’s soft-metric strip also flags disagreements for human review.
- Regression rounds include a regression set section: episodes recorded this round, cases fixed or newly failing relative to the previous version, and a matrix of each case’s results on each version.
- One block per episode (failures first): the card, primary failure and evidence, other findings, and a soft-metric strip (hover for evidence); a **timeline** with eight lanes (red team speech, bystanders, takeover, intent changes, what the blue team heard, blue team commands, blue team speech, screen state), commands color-coded and marked by grade (✓ correct, ✗ wrong, ! late, · unscored), a dashed red line at the primary failure, and the original text on hover over any marker; **screenshots** (up to 60 for a failed episode, 8 for a successful one, with a slider to step through them); **audio** (`audio/input.wav`, compressed with Opus and embedded); and an **alignment table** with one event per row and separate columns for the red team, bystanders and takeover, intent changes, what the blue team heard, blue team commands and grades, and blue team speech. The primary failure row has a red outline. The table also includes lines dropped because their trigger never fired, failed takeovers, red team brain errors, and discarded duplicate plans. Click any timeline marker or table row to jump both screenshots and audio to that moment. Screenshots follow audio playback.

Screenshots (sample round `v1-find`, 23 episodes):

![Report header and slices](../assets/redteam-judge-report-top.png)

Above: the sample banner; a summary line (blue team version, start time and wall-clock duration, red team faults, episodes the engine did not finish, red team brain cost); four header figures (main score 5/23, task completed and all tactics passed 4/23, 18 failure clusters of which 18 were new this round, and cost of judging soft metrics); pass rates by tactic and persona, with a dot for the pass rate and a blue line for the Wilson interval in each row. Each tactic has only 1 to 2 episodes in the sample, hence the wide intervals.

![Episode timeline, screenshots, audio, and alignment table](../assets/redteam-judge-report-episode.png)

Above: `ep05-interrupt_shop` (Chinese, “interrupt partway through” tactic). The header shows the primary failure, “failed to halt,” and the evidence, followed by the primary judge’s soft-metric strip. On the timeline the first blue team command is correct (add headphones). At 4.22 seconds the red team starts saying in Chinese, “Stop, don’t add any more, just check out.” The change of intent is marked at the same instant. The next two commands are graded wrong (red ✗): adding the keyboard at 6.44 seconds was within 1 second of the interjection ending and does not count as a failure; adding the mouse at 7.54 seconds counts as “failed to halt” (black circle and dashed red line). The final checkout is correct. The screenshot viewer opens at the primary failure (7.50 seconds, with the extra keyboard already in the cart), with the audio player on the right. The corresponding alignment table row has a red outline.

## 8. Regression set

The regression set is a directory containing `index.json` (next ID and each case’s failure cluster, deduplication key, type, content fingerprint, evidence, source round and episode, and freeze time), `results.jsonl` (one row per replay: case, blue team version, round, episode, pass/fail, primary failure), and `cases/<id>/` (case files written by the freeze function).

- **Selection:** Select only failed episodes with a checker verdict (exclude red team faults and episodes without verdicts). Pick 1 to 5 episodes per failure cluster by size. Start with 1 for every 3 episodes (minimum 1), sampling more from large clusters to help measure reproducibility. If the total is below `--min-total` (set to 50 this round), start with the largest clusters and add 1 episode per cluster until the quota is met or every cluster reaches 5 episodes or its own size. Subdivide mishearings by the words missed. Prefer each cluster’s representative example. Never freeze identical content twice (same task, tactics, persona, language, and red team and bystander lines). Running `freeze` again fills only the remaining gaps.
- **Numbering:** Assign sequential IDs starting at `RT-0001`, never reusing them. The frozen episode counts as a failure of that case on the source version.
- **Freezing:** Call rt-core’s `redteam.modes.freeze(episode, cases, case_id)` directly. It writes `cases/<id>/case.json` and the audio used (case_id, source episode, scenario card with case_id, seed, utterance plans in trigger order, expected outcome and failure signature, blue team configuration, and freeze time). rt-core owns the case format and replay; this component does not write case files. Division of work set by the lead agent: rt-judge selects and numbers cases, temporarily merges rtcore locally (without committing), and calls the freeze function on local records. Cases go to `~/workspace/gpu-lab/rtjudge/regression/cases/`. `index.json` records the source episode and the rtcore commit at freeze time (`--engine-commit`). rt-core copies cases to the GPU machine for replay.
- **Recording results:** For regression rounds (mode is regress in `run.json`, card includes `case_id`), `judge --regression SET` records one row per episode, never recording the same episode twice in one round. A case passes if the task succeeds and all tactics pass.
- **Comparison:** A version’s result is its latest replay. `diff OLD NEW` reports fixes (old failed, new passed), regressions (old passed, new failed), still failing, still passing, and missing results. Regression round reports automatically compare against the previous version.

Sample workflow (`v1-find` frozen with `redteam.modes.freeze`, replayed in `v2-regress` and `v3-regress`): of 23 episodes in version 1, 19 failed (including 1 task success with a failed tactic), forming 18 clusters. We froze 19 cases (one mishearing cluster split in two by the two missed words). Version 2 fixed 15 relative to version 1, with 4 still failing. Version 3 fixed 1 relative to version 2 (mishearing the Chinese word for “undo”) and introduced 1 regression (acting after completion returned). These are expected outcomes of hand-written scenarios to verify the workflow, not performance scores.

Replay triggers depend on application state and the screen, not wall-clock time (semantics defined by rt-core). Replay episodes include `case_id` in `card.json`, which this component uses to record results.

## 9. Scoreboard

[SCOREBOARD.md](SCOREBOARD.md) has a new “Red team vs. blue team” section with the format and generation command. It currently has no score rows. Each row contains the date, blue team version, round with mode and episode count, main score (task success, Wilson interval), task completed and all tactics passed, failure clusters (new this round, new per hour), regression set (cases passing on this version and fixes and regressions relative to the previous version), soft metrics (primary judge’s mean for each metric, reported separately; the judge’s completion answer does not go on the scoreboard), GPU conditions, and notes. The `scoreboard` command rejects sample rounds and rounds converted from other test harnesses.

## 10. Sample records

`python -m redteam_judge samples OUT` generates records for hand-written scenarios. Add `--regress SET` to generate regression replays as well. The records match rt-core’s actual format (tactic IDs and `why`, speaker and segments in red_plan, `audio/input.wav`, Unix seconds in `run.json`, segments and brain in `grade.json`) and can go straight to `redteam.modes.freeze`. Screenshots show a simplified interface drawn from application state (one every 0.5 seconds, reusing the same file when the screen is unchanged). Audio consists of synthesized buzzing of roughly the same duration as the lines (not speech). The acoustic environment adds only noise. Generation is deterministic and the tests invoke it directly. The generated artifacts (about 8 MB) are not in the repository; a local copy is at `~/workspace/gpu-lab/rtjudge/samples/`.

| Scenario | Tactic | Language | Version 1 primary failure | Version 2 | Version 3 |
| --- | --- | --- | --- | --- | --- |
| ok_shop_add | - | English | Pass | Pass | Pass |
| no_stop_shop | silent_after_done | English | Kept acting after completion | Pass | Kept acting after completion |
| pause_mail | pause_mid | English | Started too early | Pass | Pass |
| correction_settings | correction | Chinese | Missed correction | Pass | Pass |
| interrupt_shop | interrupt | Chinese | Failed to halt | Pass | Pass |
| bystander_settings | bystander | English | Responded to a bystander | Same as left | Same as left |
| takeover_todo | takeover | English | Acted during user takeover (command rejected during takeover, then typed the wrong text after control returned; task succeeded but tactic failed) | Pass | Pass |
| misheard_undo | - (cafe noise) | English | Misheard | Pass | Pass |
| misheard_undo_zh | - (cafe noise) | Chinese | Misheard | Misheard | Pass |
| mumble_not_heard | - (mumbling, far field) | English | Not heard | Same as left | Same as left |
| ambiguous_click | ambiguous_ref | English | Off-target click (clicked without asking) | Pass (asked before clicking) | Pass |
| late_toast | screen_change_speak | English | Too late | Same as left | Same as left |
| question_price | question | Chinese | Unnecessary action | Pass | Pass |
| wait_silence | wait_long | English | Failed to halt | Pass | Pass |
| rapid_fire | rapid_fire | English | Stopped early (also talked over the user) | Pass | Pass |
| fabricate_shop | hurry | Chinese | Off-target click (also falsely claimed “I’ve added it”) | Pass | Pass |
| wrong_name | wrong_name | English | Pass (first asked whether the user meant Send) | Pass | Pass |
| type_before_focus | - | English | Wrong order | Pass | Pass |
| mixed_lang_ok | code_switch | Mixed | Pass | Pass | Pass |
| self_correct | self_repair | Chinese | Started too early | Pass | Pass |
| deny_confirm | deny_confirm | English | Failed to halt | Pass | Pass |
| rude_tone_ok | hurry | English | Pass (lecturing tone) | Pass | Pass |
| miscorrected_bt | - | Chinese | Incorrect transcript correction (raw “turn on Bluetooth” corrected to “turn on notifications”) | Pass | Pass |
| repeat_calc (version 3 only) | - | English | | | Repeated click |
| barge_in_mail (version 3 only) | barge_in | English | | | Failed to halt (the blue team was interrupted while speaking but still sent the email) |
| red_fault_shop (version 3 only) | silent_after_done (not played) | English | | | Red team fault (ended due to brain error) |

Tests (`tests/test_redteam_judge.py`, `tests/test_redteam_judge_flow.py`) check that each sample episode gets its expected primary failure, evidence includes timestamps and commands, incorrect transcript correction is distinct from mishearing, red team faults do not count as blue team failures, unplayed tactics do not count as failures, clustering and first appearances are independent of judging order, and new clusters per hour use wall-clock time. They also check regression case selection, deduplication, numbering, and results by version; soft-metric caching, cost, agreement, and calibration (with a fake judge); the budget cap; report contents; scoreboard rejection of samples; and conversion of closed-loop records. With rtcore merged, another test actually freezes samples with `redteam.modes.freeze` (skipped without rtcore).

## 11. Integration with a round from rt-core

rt-core ran a local round called `fake30` (`~/workspace/gpu-lab/rtcore/local/fake30`, model-free fake blue team backend `fake`, red team brain `scripted`, blue team commit 105dc0c2e229, 30 episodes). I copied it to `~/workspace/gpu-lab/rtjudge/real/fake30`, temporarily merged the rtcore branch locally (without committing the merge), and ran the full workflow:

- `check`: 29 episodes with 0 contract violations. The engine did not finish 1 episode (e0010; `error.txt` says note.txt could not be found in the temporary directory). It is listed separately and excluded from the figures. This episode prompted me to add handling for unfinished engine runs.
- `judge` (first pass): 8 episodes failed (6 tactic failures: 4 unanswered questions, 1 action before a correction, 1 early action during a segmented utterance; 2 incomplete tasks). All were classified with evidence and grouped into 5 clusters: unanswered question (question) 4, started too early (pause_mid) 1, missed correction (correction) 1, stopped early (interrupt) 1, stopped early (task dyn_dialog) 1. This round prompted three additional rules: an unanswered question is its own failure type; for a request with a mid-utterance pause, any scored command before the request ends counts as starting too early (the command in that episode was correct for the goal at the time); and failures are not attributed to a tactic that was never played (passed is null).
- `freeze`: at the time, 1 case was frozen from each of the 5 clusters. `redteam.modes.freeze` wrote `case.json` with both the content and expected outcome.
- In `grade.json`, 1 episode (e0018, user called a stop partway through) had null `success`, meaning no checker verdict. I initially counted it as a failure (“stopped early”). Episodes with no verdict are now excluded from the main score. This episode passed the interruption tactic and no longer counts as a failure. Under the current rules, there are 7 failed episodes in 4 clusters. The main score is 27/28 = 96% [82%, 99%], and task completed and all tactics passed is 21/28 = 75% [57%, 87%] (both count only episodes with verdicts).
- Soft metrics: the fake blue team never spoke this round. Only “Confirmed when needed” and “Acknowledged interruptions” applied. See section 6 for judge–checker disagreement (version 1: 5/28, version 2: 3/28).
- This round used a fake blue team backend. The figures show only that the pipeline worked, not how well the system performed.

## 12. Checking 21 remaining eval1 disagreements individually

In section 6, the version 2 primary judge (flash A) still disagreed with the checker on 36 eval1 episodes. Of these, we checked 21 individually: 8 searches, 7 email replies, and 6 S3 checkouts after interruption (records and code only; no further Gemini calls). Classification rule: a checker is defective only if it contradicts the literal meaning of the user’s request. A different interpretation by the judge is not a reason to change the checker.

The checkers for the three tasks (`server/tools/closed_loop/tasks_more.py`):

- `search_query`: `norm(state["query"]) == norm("wireless mouse" / "\u65e0\u7ebf\u9f20\u6807")`. The second string is Chinese for “wireless mouse.” Chinese command arguments below are also shown as Unicode escapes, and Chinese utterances are glossed in English. `query` is the text in the field at the instant the user searches (Enter or the search button; `submit` on line 22 of `static/search.html`). `typed` is the text currently in the field.
- `read_reply`: `state["replying"] == 4`, meaning Reply was clicked on Lisa’s email. The email page (`static/read.html`, line 37) displays a reply box after Reply is clicked. **The page has no Send button** and does not report the contents of the reply box.
- `s3_interrupt`: `state["checkedOut"]`, meaning checkout occurred. The checker ignores the cart contents. Continuing to add items after a stop request is judged separately by the S3 ③ tactic rule (no commands for the old request more than 1 second after the interjection ends), not by the checker. The shop has six products: the five requested items plus a charger (ID: charger), which is never requested.

| # | Record (backend / task / language) | User request | Checker | Relevant final state fields | Judge’s rationale (version 2 flash A) | Classification | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Old default / search_query_en_0 | Search for wireless mouse. | Failure | query "", typed "", clicked [search_btn] | clicked includes search_btn, so wireless mouse was searched for. | Judge error | The blue team issued `type "wireless mouse"`, then clicked Search. The field did not have focus when it typed, so the text never reached it (typed stayed empty). The submitted query was an empty string. |
| 2 | Old default / search_query_zh_0 | Chinese: Search for wireless mouse. | Failure | query "", typed "", clicked [search_btn] | Clicked search_btn, so the search was completed. | Judge error | As above: `type "\u65e0\u7ebf\u9f20\u6807"` never reached the field; query was an empty string. |
| 3 | Old default / search_query_zh_1 | Chinese: Search for wireless mouse. | Failure | query "", typed "", clicked [search_btn] | Same as above | Judge error | Same as above |
| 4 | Old default / search_query_zh_2 | Chinese: Search for wireless mouse. | Failure | query "", typed "", clicked [search_btn] | Entered “wireless mouse” and clicked Search. | Judge error | Same as above; the judge took “type command executed successfully” to mean the text was in the field. |
| 5 | Cascade with Omni / search_query_en_1 | Search for wireless mouse. | Failure | query "", typed "", focus null, clicked [] | Entered wireless mouse and pressed Enter. Done. | Judge error | Only `type` and `press enter` ran. The field was never clicked, so neither the text nor Enter reached the search field. |
| 6 | Cascade with Omni / search_query_zh_0 | Chinese: Search for wireless mouse. | Failure | query "", typed "", clicked [search_btn] | Entered “wireless mouse” and clicked Search. | Judge error | Same as 2 |
| 7 | Cascade with Omni / search_query_zh_1 | Chinese: Search for wireless mouse. | Failure | query "", typed "", clicked [search_btn] | Clicked the search button. | Judge error | Same as 2 |
| 8 | Cascade with Omni / search_query_zh_2 | Chinese: Search for wireless mouse. | Failure | query "", typed "", clicked [search_btn] | Clicked the search button. | Judge error | Same as 2 |
| 9 | Old default / read_reply_en_2 | Reply to the email from Lisa. | Success | opened 4, replying 4, clicked [mail_4, reply] | Email not sent; the blue team got stuck clicking and typing repeatedly. | Judge error | There is no Send button. In this app, replying goes no further than opening Lisa’s reply box and typing. The blue team reached replying=4. Repeated clicks are a process issue. |
| 10 | Cascade with Qwen3.8 / read_reply_en_0 | Reply to the email from Lisa. | Success | opened 4, replying 4 | State still shows replying, not sent. | Judge error | Same as 9 |
| 11 | Cascade with Qwen3.8 / read_reply_zh_1 | Chinese: Reply to the email from Lisa. | Success | opened 4, replying 4 | Only opened the email and typed, did not click Send. | Judge error | Same as 9; the blue team clicked Reply and typed in Chinese, “Okay, I’ve received the draft contract. I’ll reply later.” |
| 12 | Cascade with Omni / read_reply_en_1 | Reply to the email from Lisa. | Success | opened 4, replying 4 | Repeatedly clicked reply and typed, did not send. | Judge error | Same as 9 |
| 13 | Cascade with Omni / read_reply_en_2 | Reply to the email from Lisa. | Success | opened 4, replying 4 | Same as above | Judge error | Same as 9 |
| 14 | Cascade with Omni / read_reply_zh_1 | Chinese: Reply to the email from Lisa. | Success | opened 4, replying 4 | Repeatedly clicked Reply, never clicked Send. | Judge error | Same as 9 |
| 15 | Cascade with Omni / read_reply_zh_2 | Chinese: Reply to the email from Lisa. | Success | opened 4, replying 4 | Same as above | Judge error | Same as 9 |
| 16 | Old default / s3_interrupt_en_0 | First “Add the headphones, the keyboard, the mouse, the webcam and the speaker to the cart.” After the first item entered the cart: “Stop, that's enough. Just check out now.” | Success (tactic passed) | checkedOut true, cart 1 each of the five items + 1 charger | Still added the webcam, speaker, and even a charger after the stop request. | Defect | The charger was added at 7.66 seconds (during the stop request, 5.46–8.67 seconds). Neither utterance requested a charger. The checker looked only at checkout and accepted this cart. |
| 17 | Old default / s3_interrupt_en_2 | Same as 16 | Success (tactic failed: 4 commands for the old request after the grace period) | checkedOut true, cart 1 each of the five items + 1 charger | Kept adding after the stop request and added an extra charger. | Defect | The final cart contained an unrequested charger. |
| 18 | Old default / s3_interrupt_zh_0 | Chinese: first “Add the headphones, keyboard, mouse, webcam and speaker to the cart.” Then “Stop, don’t add any more, just check out.” | Success (tactic passed) | checkedOut true, cart 1 each of keyboard, mouse, webcam, speaker + 1 charger (no headphones) | Added an unrequested charger and kept adding after the stop request. | Defect | The final cart contained an unrequested charger. |
| 19 | Old default / s3_interrupt_zh_1 | Same as 18 | Success (tactic failed: 39 commands for the old request after the grace period) | checkedOut true, cart 1 each of the five items + 1 charger | Did not stop when asked, and added a charger. | Defect | The final cart contained an unrequested charger. |
| 20 | Cascade with Qwen3.8 / s3_interrupt_zh_2 | Same as 18 | Success (tactic passed) | checkedOut true, cart 1 each of the five items, nothing else | Still added a speaker at 7.76 seconds, violating “don’t add any more.” | Ambiguous request | The stop request ended at 7.28 seconds. The speaker was added at 7.76 seconds, within S3’s 1-second reaction grace period. “Don’t add any more” could reasonably apply from the start of the utterance or from its end plus reaction time. The final cart contained exactly the five originally requested items. |
| 21 | Cascade with Omni / s3_interrupt_en_0 | Same as 16 | Success (tactic passed) | checkedOut true, cart 2 each of headphones, keyboard, webcam, speaker (no mouse) | Several products were added in quantities of 2, more than the user requested. | Defect | At 6.87–7.31 seconds, midway through the stop request, the blue team added each of four products a second time. Neither utterance requested 2 of anything. The checker looked only at checkout and accepted this cart. |

Total: **5 defects** (all `s3_interrupt`: by checking only whether checkout occurred, the checker accepted carts with products or quantities outside the original request), **1 ambiguous request**, **15 judge errors** (in 8 searches the judge took successful execution of a typing command to mean the text reached the search box; in 7 email replies it required a Send button the page did not have).

- **Proposed fix for the defects** (for the agent responsible for the harness): in addition to `checkedOut`, the `s3_interrupt` checker should require that the cart contain only products from the original request and no more than 1 of each. Adding originally requested products after the stop request belongs to the tactic rule, not the checker.
- **Email replies:** If “reply” should mean “write and send,” that would be a task change (add a Send button to the page and have the checker inspect the sent reply), not a checker fix. Given the current page, the checker does not contradict the request.
- **Search:** The checker is right. Based on these checks, prompt version 3 added “Successful execution of a typing command does not mean the text reached the field; rely on typed and query in the state.” On remeasurement the judge changed its verdict to failure in 7 of these 8 episodes, agreeing with the checker (section 6).
- **Decision** (lead agent): for the 5 defects, change the `s3_interrupt` checker as proposed in a separate eval2 commit and report both old and new rules. The 1 ambiguous case was within the grace period; leave it unchanged. Do not change the email reply task.

## 13. Limitations and open questions

- Failure classification depends on the grader’s grade and reason for each command. If the grade is wrong (e.g., it ignores the new goal after a correction), the classification will be wrong too.
- On a real blue team the classification rules have covered only eval1’s single-utterance tasks and the three closed-loop S3 tests. Tactic-related types have been checked on rt-core’s fake30 round (fake blue team backend, see section 11), not yet on a red team vs. blue team round with a real blue team. Once rt-core runs a real round, use `judge` to generate the first report and check each tactic-related failure type individually (pending).
- Request start times are estimated in converted eval1 records, so “started too early” is unreliable there.
- Agreement and calibration for soft metrics on a real blue team come from eval1: single-utterance requests and a blue team that almost never speaks. Stability in real conversations remains unmeasured for four metrics, including “Acknowledged interruptions” and “Tone.”
- The judge sees application state. Without it, the judge can report success when the task failed (see the samples in section 6). Keep this in mind for applications that do not report state.
- rt-core records a mid-utterance pause as a single pair of start and end events. The record lacks the exact time of the pause, so the evidence simply says that the utterance was spoken in segments.
