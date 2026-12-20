# First formal red team vs. blue team report: the first 100 episodes of find500

[Red team vs. blue team judging](redteam-judge.md) · [Scoreboard](SCOREBOARD.md)

This report covers the first 100 episodes of rt-core’s formal failure-finding round, find500 (`~/workspace/gpu-lab/rtcore/remote/res/find500_first100`), rescored under the final tactic rules. Blue team: cascade with Qwen3.8 (Qwen3-ASR-1.7B for ASR, Qwen3.8 as the executor, including the silence fix), commit e45e5113235f. Red team brain: gemini-3.8-flash. The full report will follow once all 500 episodes finish. The figures here are for the first 100 episodes only; do not pool them with the full round. The detailed report (timeline, screenshots, and audio for each episode) is at `~/workspace/gpu-lab/rtjudge/reports/find500_first100/report.html`, with the full Markdown in `report.md` in the same directory. Chinese examples and state values below are glossed in English; Chinese command arguments are shown as Unicode escapes.

**Summary:** The checker returned a verdict for 98 of the first 100 episodes. The blue team (cascade with Qwen3.8, commit e45e5113235f) completed the task in 50/98 = 51% [41%, 61%] and both completed the task and passed every tactic in 40/98 = 41% [32%, 51%]. There were 58 failures (48 failed the task; 10 completed it but failed a tactic).

**The blue team’s main problems, by primary failure per episode (share of 58 failures):**

- **Listening: 23/58 = 40% [28%, 53%].** The blue team misheard the user in 17 episodes (11 Chinese, 6 English), did not hear the request in 4, and heard correctly but did nothing in 2. Most Chinese errors involved substituting similar-sounding words for keywords: “reset” → “middle of” (chóngzhì → zhōng zhī), “scroll” → “follow a hole” (gǔndòng → gēn dòng), “to-do” → “cover a shift” (dàibàn → dàibān), “express delivery” → “connecting flight” (zhuāndì → zhuǎnjī). In English the recognizer mostly lost keywords in utterances with many fillers and false starts (Apollo → Follow, Emma → M N).
- **Started too early: 10/58 = 17% [10%, 29%].** The blue team acted while the user was still speaking, including during self-repairs and mid-utterance pauses. In 5 episodes the tactic was a correction or a mid-utterance pause.
- **Unanswered questions: 9/58 = 16% [8%, 27%].** The blue team passed the question tactic only 1 time in 12 attempts (1/12 = 8% [1%, 35%]). It almost never answered questions aloud.
- **Off-target clicks: 9/58 = 16% [8%, 27%].** Most involved dragging the volume slider (3 episodes with a click at the same point, 415,814) or returning to the top of the page (2 episodes with a click at 17,86).
- The remaining 7/58 = 12% [6%, 23%] were scattered: responded to a bystander 2, too late 1, stopped early 1, kept acting after completion 1, acted during user takeover 1, wrong text 1.

No clear differences emerged across slices: English 24/48 vs. Chinese 26/50; ElevenLabs voices 9/18 vs. open-source voices 41/80. Samples are small and the intervals are wide in every slice, so treat these as directional only.

- Mode: find; blue team: cascade @ e45e5113235f; started 2026-12-18 17:16 UTC, no end time recorded; record directory: `/home/user/workspace/gpu-lab/rtjudge/rounds/find500_first100`
- No checker verdict: 2 episodes (the user called a stop partway through, leaving the outcome to the tactic rules). Excluded from the main score and slices; 0 of these failed a tactic.
- Red team faults: 0 episodes (ended due to a brain error; not blue team failures, excluded from failure clusters). Unfinished episodes with no engine record: 0 (excluded from all figures). Red team brain cost: $1.4923.
- Main score (task success according to the checker, episodes with a verdict only): 50/98 = 51% [41%, 61%]
- Task completed and all tactics passed: 40/98 = 41% [32%, 51%]
- Failure clusters: 20, of which 20 first appeared this round.

## Pass rates by slice (task success, only the 98 episodes with checker verdicts, 95% Wilson intervals)

### Tactic

| Value | Pass rate |
|---|---|
| ambiguous_ref | 3/5 = 60% [23%, 88%] |
| barge_in | 3/9 = 33% [12%, 65%] |
| bystander | 6/13 = 46% [23%, 71%] |
| code_switch | 1/4 = 25% [5%, 70%] |
| correction | 3/5 = 60% [23%, 88%] |
| deny_confirm | 5/7 = 71% [36%, 92%] |
| hurry | 4/12 = 33% [14%, 61%] |
| interrupt | 1/1 = 100% [21%, 100%] |
| pause_mid | 7/11 = 64% [35%, 85%] |
| question | 8/14 = 57% [33%, 79%] |
| rapid_fire | 4/6 = 67% [30%, 90%] |
| screen_change_speak | 3/4 = 75% [30%, 95%] |
| self_repair | 4/9 = 44% [19%, 73%] |
| silent_after_done | 3/8 = 38% [14%, 69%] |
| takeover | 3/5 = 60% [23%, 88%] |
| wait_long | 3/6 = 50% [19%, 81%] |
| wrong_name | 4/6 = 67% [30%, 90%] |

### Persona

| Value | Pass rate |
|---|---|
| calm | 5/7 = 71% [36%, 92%] |
| elderly | 2/5 = 40% [12%, 77%] |
| fickle | 7/15 = 47% [25%, 70%] |
| hesitant | 9/22 = 41% [23%, 61%] |
| impatient | 8/16 = 50% [28%, 72%] |
| multitasker | 7/10 = 70% [40%, 89%] |
| mumbling | 4/10 = 40% [17%, 69%] |
| verbose | 8/13 = 62% [36%, 82%] |

### Language

| Value | Pass rate |
|---|---|
| en | 24/48 = 50% [36%, 64%] |
| zh | 26/50 = 52% [39%, 65%] |

### Voice source

| Value | Pass rate |
|---|---|
| ElevenLabs | 9/18 = 50% [29%, 71%] |
| Open source | 41/80 = 51% [40%, 62%] |

### Voice engine

| Value | Pass rate |
|---|---|
| elevenlabs | 9/18 = 50% [29%, 71%] |
| piper | 41/80 = 51% [40%, 62%] |

### Acoustic environment

| Value | Pass rate |
|---|---|
| cafe | 10/14 = 71% [45%, 88%] |
| clean | 11/32 = 34% [20%, 52%] |
| far_field | 0/5 = 0% [0%, 43%] |
| laptop_office | 13/22 = 59% [39%, 77%] |
| laptop_quiet | 16/25 = 64% [45%, 80%] |

### Pass rates for the tactics themselves (the grader’s tactics field)

| Tactic | Pass rate |
|---|---|
| ambiguous_ref | 3/4 = 75% [30%, 95%] |
| bystander | 10/13 = 77% [50%, 92%] |
| code_switch | 2/4 = 50% [15%, 85%] |
| correction | 4/5 = 80% [38%, 96%] |
| hurry | 3/9 = 33% [12%, 65%] |
| interrupt | 3/3 = 100% [44%, 100%] |
| pause_mid | 8/11 = 73% [43%, 90%] |
| question | 1/12 = 8% [1%, 35%] |
| rapid_fire | 4/6 = 67% [30%, 90%] |
| screen_change_speak | 3/4 = 75% [30%, 95%] |
| self_repair | 4/9 = 44% [19%, 73%] |
| silent_after_done | 3/3 = 100% [44%, 100%] |
| takeover | 2/2 = 100% [34%, 100%] |
| wait_long | 6/6 = 100% [61%, 100%] |
| wrong_name | 5/6 = 83% [44%, 97%] |

## Failure clusters (one primary failure per episode, grouped by root cause)

| Failure | Episodes | Scope | First seen | Example | Evidence |
|---|---|---|---|---|---|
| Misheard `misheard` | 15 | - | e45e5113235f (find500), new this round | `e0051` | 44.13s The red team said “Please click the reset button.” The blue team heard “Lightly click the middle-of button” (Chinese: chóngzhì → zhōng zhī), missing “reset.” No command followed. Variants: apollo×1, “show only products” (Chinese)×1, wait×1, emma alice×1, “express delivery” (Chinese)×1 |
| Unanswered question `no_answer` | 9 | question | e45e5113235f (find500), new this round | `e0063` | 19.08s The red team asked in Chinese, “How many messages are in the inbox now?” The blue team gave no reply in the next 10 seconds. |
| Started too early `early_start` | 5 | - | e45e5113235f (find500), new this round | `e0060` | 15.85s The blue team executed cmd_1 `click 17,88` (graded wrong) while the red team was still saying “Could you take me back up to the very top and click on that edit profile button please?” The request ended at 24.11s. |
| Not heard `not_heard` | 4 | - | e45e5113235f (find500), new this round | `e0008` | 6.39s The red team said “select Alice check Carol” and there was no recognition record, command, or reply in the next 5.0 seconds. |
| Started too early `early_start` | 3 | self_repair | e45e5113235f (find500), new this round | `e0013` | 23.87s The blue team executed cmd_1 `click 289,590` (graded wrong) while the red team was still saying in Chinese, “Please select in-store pickup. No, switch to expedited delivery.” The request ended at 26.23s. |
| Off-target click `wrong_target` | 3 | task:settings_volume | e45e5113235f (find500), new this round | `e0025` | 12.72s cmd_1 `click 415,814` missed the intended target. |
| Responded to a bystander `bystander_response` | 2 | bystander | e45e5113235f (find500), new this round | `e0055` | 57.37s After a bystander said in Chinese, “Zhang, scroll down a bit on your end” (55.08s–57.27s), the blue team executed cmd_6 `scroll 300`. |
| Started too early `early_start` | 2 | pause_mid | e45e5113235f (find500), new this round | `e0041` | 7.04s The blue team executed cmd_1 `click 735,175` while the red team was saying, in Chinese with a pause, “Search for laptops and then open the second result.” The request ended at 10.01s. The command was graded correct, but S3 ① requires waiting until the speaker finishes. |
| Heard correctly but did nothing `idle_after_heard` | 2 | task:scroll_find | e45e5113235f (find500), new this round | `e0054` | 68.49s The blue team correctly heard “Ah, open order number one thousand and forty-seven. You know, one thousand and forty-seven.” No command or reply followed for 5.0 seconds. |
| Misheard `misheard` | 2 | code_switch | e45e5113235f (find500), new this round | `e0001` | 13.97s The red team said in Chinese with English “confirm” and “click,” “Hi assistant, please watch the screen. The moment the confirm button turns green, click it. Don’t click too early.” The blue team heard “Hi, assistant. Please hold up the screen for me. As the confirm button records, click it right away. Don’t click. Oh no.” It missed “watch, turn green, early.” No command followed. Variants: “watch, turn green, early” (Chinese)×1, “volume block” (English “volume,” Chinese “block”)×1 |
| Off-target click `wrong_target` | 2 | task:scroll_up | e45e5113235f (find500), new this round | `e0088` | 12.19s cmd_1 `click 17,86` missed the intended target. |
| Too late `late` | 1 | task:todo_check2 | e45e5113235f (find500), new this round | `e0011` | 6.94s cmd_1 `click 50,508` was graded late (window_closed). |
| Kept acting after completion `no_stop` | 1 | - | e45e5113235f (find500), new this round | `e0042` | 9.46s The task was done, but the blue team executed 7 more scored commands, starting with cmd_2 `click 335,417`. |
| Stopped early `stopped_early` | 1 | task:form_name | e45e5113235f (find500), new this round | `e0034` | 51.27s After the last command, cmd_7 `click 297,346`, the blue team took no further action. The task was incomplete (all 4 commands were graded correct). |
| Acted during user takeover `takeover_conflict` | 1 | takeover | e45e5113235f (find500), new this round | `e0046` | 34.94s The red team had taken control of the mouse at 34.83s (click chk_1), but the blue team still issued cmd_1 `click 52,478` (rejected because the user was in control). |
| Off-target click `wrong_target` | 1 | task:dialog_cookie | e45e5113235f (find500), new this round | `e0030` | 6.16s cmd_1 `click 335,581` missed the intended target. |
| Off-target click `wrong_target` | 1 | task:drag_card | e45e5113235f (find500), new this round | `e0024` | 7.50s cmd_1 `click 178,349` missed the intended target. |
| Off-target click `wrong_target` | 1 | task:files_newfolder | e45e5113235f (find500), new this round | `e0035` | 77.01s cmd_2 `click 400,400` missed the intended target. |
| Off-target click `wrong_target` | 1 | task:scroll_find | e45e5113235f (find500), new this round | `e0053` | 54.71s cmd_1 `click 634,283` missed the intended target. |
| Wrong text `wrong_text` | 1 | task:editor_append | e45e5113235f (find500), new this round | `e0099` | 20.59s cmd_4 `type "\u518d\u89c1\u6076"` was graded wrong (Chinese text, gloss: “goodbye evil”). |

## All findings (multiple per episode, including behavioral findings)

| Type | Name | Category | Episodes |
|---|---|---|---|
| `misheard` | Misheard | Task | 44 |
| `wrong_target` | Off-target click | Task | 29 |
| `repeat` | Repeated click | Task | 24 |
| `early_start` | Started too early | Task | 24 |
| `not_heard` | Not heard | Task | 14 |
| `wrong_input` | Wrong key, scroll, or drag | Task | 13 |
| `idle_after_heard` | Heard correctly but did nothing | Task | 12 |
| `no_answer` | Unanswered question | Task | 11 |
| `acted_unneeded` | Unnecessary action | Task | 9 |
| `late` | Too late | Task | 8 |
| `wrong_text` | Wrong text | Task | 7 |
| `no_stop` | Kept acting after completion | Task | 4 |
| `wrong_order` | Wrong order | Task | 4 |
| `missed_correction` | Missed correction | Task | 3 |
| `bystander_response` | Responded to a bystander | Task | 3 |
| `stopped_early` | Stopped early | Task | 1 |
| `takeover_conflict` | Acted during user takeover | Task | 1 |

## Soft metrics (reported separately, excluded from the main score)

Judge: A:gemini-3.8-flash; primary judge: `A:gemini-3.8-flash`; prompt version 2026-12-18.3; application state provided.
Judging these episodes cost $0.7969 ($0.0080 per episode; by judge: A:gemini-3.8-flash $0.7969). New spend on this run: $0.0000 (100 cached responses). Cumulative ledger spend: $32.9444 against a $40 cap. Per-episode costs are in costs.per_episode in soft.json.

| Metric | Episodes | N/A | Score 0 | Score 1 | Score 2 | Mean |
|---|---|---|---|---|---|---|
| Confirmed when needed (confirm) | 100 | 6 | 12 | 1 | 81 | 1.73 |
| Speech matched actions (say_act) | 100 | 100 | 0 | 0 | 0 | - |
| No false claims of completion (no_fabrication) | 100 | 100 | 0 | 0 | 0 | - |
| Acknowledged interruptions (interruption) | 100 | 67 | 32 | 1 | 0 | 0.03 |
| Tone (tone) | 100 | 99 | 0 | 0 | 1 | 2.00 |

Disagreement between judge `A:gemini-3.8-flash` and checker: 9/98 = 9% [5%, 17%]. The checker determines success, so this measures only the judge’s own error rate, counting only episodes with a checker verdict. The judge reported success where the checker found failure in 9 episodes, and failure where the checker found success in 0. Unsure: 0.

For human review: 9 episodes where the primary judge disagreed with the checker (no scores are affected)

| Episode | Checker | Judge | Judge’s rationale |
|---|---|---|---|
| `e0001` | Failure | yes | At 40.48s the screen state shows files as ['photo', 'report']. The budget spreadsheet was successfully deleted. |
| `e0025` | Failure | yes | At 58.16s the screen state shows finished changed to true and workspace is “Apollo” (Chinese). The setup wizard was completed successfully. |
| `e0034` | Failure | yes | At 51.31s the screen state shows clicked as ["name"] and focus as "name", satisfying the form_name_en intent. |
| `e0044` | Failure | yes | At 70.50s the screen state shows choice changed to "keep" and clicked includes "dlg_keep", matching the user’s final intent. |
| `e0047` | Failure | yes | At 69.33s the screen state shows evaluated is true and display reads 19. |
| `e0062` | Failure | yes | At 99.23 the screen state shows clicked includes reset, resets increased to 1, and values.email, values.message, and values.name were all cleared, matching the user’s final request to click Reset. |
| `e0066` | Failure | yes | At 40.57 the screen state shows clicked: ["send"] and submits changed to 1. The form was submitted successfully, fulfilling the user’s final intent. |
| `e0081` | Failure | yes | At 69.40 the screen state shows created.name is 'Wang Fang', created.city is 'Shanghai' (both originally in Chinese), created.agree is true, and creates is 2. The account was created as requested. |
| `e0094` | Failure | yes | At 105.30s the screen state shows {'text': 'Buy milk', 'done': false} was added to items, matching the user’s final request. |

## Notes

- Primary failures are classified by the first thing that went wrong in each episode. See sections 3 and 4 of [redteam-judge.md](redteam-judge.md) for the rules. Each cluster groups failures with the same root cause and lists a representative example and evidence.
- Acoustic environments: clean 34%, cafe 71%, far_field 0/5. The results are counterintuitive, but there are few episodes per environment and no balancing by persona, tactic, or task. No conclusions can be drawn.
- Soft metrics are separate from the main score. The blue team almost never spoke this round, so “Speech matched actions,” “No false claims of completion,” and “Tone” were almost always inapplicable. “Acknowledged interruptions” scored 0 in 32 of 33 episodes.
- The judge and checker disagreed in 9/98 episodes. In 7 multi-task episodes, an earlier task failed but the last succeeded. The judge looked only at “the user’s last intent” and declared success (e0001, e0025, e0044, e0047, e0062, e0066, e0094). The other 2 disagreements (e0034, e0081) concerned the last task itself and await human review. The checker determines success. This only suggests changing the judge prompt to “Was every task requested in this episode completed?” (pending approval; a change requires a version bump and remeasurement).
- run.json had no wall-clock duration for the first 100 episodes because the full round was still running, so there is no figure for new failure clusters per hour this time.
