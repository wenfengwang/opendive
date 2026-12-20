# Second red team vs. blue team report: all 500 episodes of find500

[Red team vs. blue team judging](redteam-judge.md) · [First report (first 100 episodes)](redteam-report-1.md) · [Scoreboard](SCOREBOARD.md)

This report covers all 500 episodes of rt-core’s formal failure-finding round, find500 (`~/workspace/gpu-lab/rtcore/remote/res/find500`), rescored under the final tactic rules. We excluded 1 additional episode, e0203, filed under crashed/ after an engine failure. Blue team: cascade with Qwen3.8 (Qwen3-ASR-1.7B for recognition, Qwen3.8 for execution, including the silence fix), commit e45e5113235f. Red team brain: gemini-3.8-flash. The red team configuration changed mid-round: at 18:52:03Z the Chinese ElevenLabs voices switched from Flash to v3 (first episode e0361; the authoritative source is voice_id in each episode’s card.json). The judge used prompt version 4, flash A only. The full report (timeline, screenshots, and 20 seconds of audio around the primary failure for each episode) is at `~/workspace/gpu-lab/rtjudge/reports/find500/report.html` (about 58 MB). The full Markdown is in `report.md` in the same directory, and the red team voice check is in `voicecheck.json`. Do not pool these figures with the first report (first 100 episodes, some overlap). Chinese examples and state values below are glossed in English; Chinese command arguments are shown as Unicode escapes.

**Summary:** In 105 of the 500 episodes, the red team brain (Gemini) was unreachable at the start and fell back to a script. These episodes are reported separately and excluded from the figures below. Of the remaining 395 episodes, the checker returned a verdict for 388. The blue team (cascade with Qwen3.8, commit e45e5113235f) completed the task in 222/388 = 57% [52%, 62%], or 200/347 = 58% [52%, 63%] excluding episodes with Chinese ElevenLabs Flash voices. It completed the task and passed all tactics in 150/388 = 39% [34%, 44%]. There were 241 failures (166 failed the task, 72 completed it but failed a tactic, and 3 had no checker verdict but failed a tactic).

**The blue team’s main problems, by primary failure per episode (share of 241 failures):**

- **Listening: 77/241 = 32% [26%, 38%].** The blue team misheard the user in 57 episodes (27 English, 30 Chinese), did not hear the request in 11, and heard correctly but did nothing in 9. Another 10 mishearings with Chinese Flash voices were reclassified as “suspect red team pronunciation” and are not included here. Task success was only 5/30 = 17% [7%, 34%] in far-field conditions, versus 68/97 = 70% [60%, 78%] on a laptop in a quiet environment.
- **Unanswered questions: 55/241 = 23% [18%, 29%].** The blue team passed the question tactic only 6 times in 77 attempts (6/77 = 8% [4%, 16%]). It almost never answered questions aloud.
- **Off-target clicks: 28/241 = 12% [8%, 16%].** Most involved the calculator (9 episodes), returning to the top of the page (5), or dragging the volume slider (5).
- **Started too early: 27/241 = 11% [8%, 16%].** The blue team acted while the user was still speaking. It passed the self-repair tactic in only 14/40 = 35% [22%, 50%] and the mid-utterance pause tactic in 13/23 = 57% [37%, 74%].
- **Missed corrections: 11/241 = 5% [3%, 8%].** The blue team passed the correction tactic in only 10/40 = 25% [14%, 40%]. Of the 30 failures, 14 involved acting on the original request before the correction (S3 ② prohibits this), 13 involved continuing to do the wrong thing after the correction, and 3 ended with the task incomplete.
- The remaining 43/241 = 18% [14%, 23%] were scattered: too late 6, repeated click 5, kept acting after completion 4, wrong key or drag 4, responded to a bystander 3, and others.

No clear differences emerged across slices: English 110/191 = 58% vs. Chinese 112/197 = 57%; ElevenLabs voices 53/96 = 55% vs. open-source voices 169/292 = 58%; before 18:52Z 186/322 = 58% vs. after 36/66 = 55%. Task success in the 105 episodes that fell back to the scripted brain was lower, at 39/103 = 38% [29%, 48%]. The scripted red team’s wording and pacing differ from Gemini’s, so the two sets cannot be pooled.

**Red team voice check (a second recognizer, gemini-3.5-transcribe, transcribed each red team utterance from its own audio):** We split the 57 episodes with “misheard” as the primary failure and the 10 with “suspect red team pronunciation” in the main cohort by whether both recognizers missed the same words. For Chinese Flash, both missed them in 8 of 10 episodes (strong evidence of mispronunciation). For Chinese Piper, both missed them in 14 of 30; only the blue team missed them in 16. For English Piper, both missed them in 10 of 17; only the blue team missed them in 7. **For English ElevenLabs Flash, both missed them in all 10 episodes.** English Flash may also mispronounce words or make them hard to recognize. Under the current rules all 10 still count as blue team mishearings, pending confirmation from rt-voice. Agreement on a missed word casts doubt on the voice but does not prove it was at fault.

- Mode: find; blue team: cascade @ e45e5113235f; started 2026-12-18 17:16 UTC; wall-clock duration: 2.15 hours; record directory: `/home/user/workspace/gpu-lab/rtjudge/rounds/find500`
- No checker verdict: 7 episodes (the user called a stop partway through, leaving the outcome to the tactic rules). Excluded from the main score and slices; 3 of these failed a tactic.
- Red team brain fallback (scripted (gemini failed at the start)): 105 episodes. Reported separately and excluded from the main score, slices, failure clusters, and regression set. Task success in this group: 39/103 = 38% [29%, 48%].
- Suspect red team pronunciation: 10 episodes (Chinese + ElevenLabs Flash with a primary failure of mishearing, not hearing, or incorrect transcript correction; not blue team failures, excluded from failure clusters).
- Red team faults: 0 episodes (ended due to a brain error; not blue team failures, excluded from failure clusters). Unfinished episodes with no engine record: 0 (excluded from all figures). Red team brain cost: $6.6589.
- Main score (task success according to the checker, episodes with a verdict only): 222/388 = 57% [52%, 62%]
- Excluding episodes with suspect red team voices (all 41 Chinese + ElevenLabs Flash episodes, regardless of outcome): 200/347 = 58% [52%, 63%]
- Task completed and all tactics passed: 150/388 = 39% [34%, 44%]
- Failure clusters: 46, of which 46 first appeared this round.

## Pass rates by slice (task success, 388 episodes with checker verdicts out of 395 in the main cohort, 95% Wilson intervals)

### Red team configuration

| Value | Pass rate |
|---|---|
| Before 18:52Z | 186/322 = 58% [52%, 63%] |
| After 18:52Z | 36/66 = 55% [43%, 66%] |

### Tactic

| Value | Pass rate |
|---|---|
| ambiguous_ref | 13/20 = 65% [43%, 82%] |
| barge_in | 15/29 = 52% [34%, 69%] |
| bystander | 17/31 = 55% [38%, 71%] |
| code_switch | 11/22 = 50% [31%, 69%] |
| correction | 19/40 = 48% [33%, 63%] |
| deny_confirm | 16/30 = 53% [36%, 70%] |
| hurry | 19/32 = 59% [42%, 74%] |
| interrupt | 5/10 = 50% [24%, 76%] |
| pause_mid | 18/23 = 78% [58%, 90%] |
| question | 54/79 = 68% [57%, 78%] |
| rapid_fire | 19/24 = 79% [60%, 91%] |
| screen_change_speak | 8/21 = 38% [21%, 59%] |
| self_repair | 14/41 = 34% [22%, 49%] |
| silent_after_done | 9/29 = 31% [17%, 49%] |
| takeover | 10/12 = 83% [55%, 95%] |
| wait_long | 13/20 = 65% [43%, 82%] |
| wrong_name | 20/27 = 74% [55%, 87%] |

### Persona

| Value | Pass rate |
|---|---|
| calm | 17/31 = 55% [38%, 71%] |
| elderly | 15/24 = 62% [43%, 79%] |
| fickle | 34/71 = 48% [37%, 59%] |
| hesitant | 53/101 = 52% [43%, 62%] |
| impatient | 33/52 = 63% [50%, 75%] |
| multitasker | 24/34 = 71% [54%, 83%] |
| mumbling | 17/32 = 53% [36%, 69%] |
| verbose | 29/43 = 67% [53%, 80%] |

### Language

| Value | Pass rate |
|---|---|
| en | 110/191 = 58% [51%, 64%] |
| zh | 112/197 = 57% [50%, 64%] |

### Voice source

| Value | Pass rate |
|---|---|
| ElevenLabs | 53/96 = 55% [45%, 65%] |
| Open source | 169/292 = 58% [52%, 63%] |

### Voice engine

| Value | Pass rate |
|---|---|
| elevenlabs-flash | 52/93 = 56% [46%, 66%] |
| elevenlabs-v3 | 1/3 = 33% [6%, 79%] |
| piper | 169/292 = 58% [52%, 63%] |

### Acoustic environment

| Value | Pass rate |
|---|---|
| cafe | 29/48 = 60% [46%, 73%] |
| clean | 64/118 = 54% [45%, 63%] |
| far_field | 5/30 = 17% [7%, 34%] |
| laptop_office | 56/95 = 59% [49%, 68%] |
| laptop_quiet | 68/97 = 70% [60%, 78%] |

### Pass rates for the tactics themselves (the grader’s tactics field)

| Tactic | Pass rate |
|---|---|
| ambiguous_ref | 13/17 = 76% [53%, 90%] |
| barge_in | 0/1 = 0% [0%, 79%] |
| bystander | 26/31 = 84% [67%, 93%] |
| code_switch | 13/22 = 59% [39%, 77%] |
| correction | 10/40 = 25% [14%, 40%] |
| hurry | 17/31 = 55% [38%, 71%] |
| interrupt | 11/13 = 85% [58%, 96%] |
| pause_mid | 13/23 = 57% [37%, 74%] |
| question | 6/77 = 8% [4%, 16%] |
| rapid_fire | 19/24 = 79% [60%, 91%] |
| screen_change_speak | 11/18 = 61% [39%, 80%] |
| self_repair | 14/40 = 35% [22%, 50%] |
| silent_after_done | 10/12 = 83% [55%, 95%] |
| takeover | 3/3 = 100% [44%, 100%] |
| wait_long | 18/19 = 95% [75%, 99%] |
| wrong_name | 25/27 = 93% [77%, 98%] |

## Failure clusters (one primary failure per episode, grouped by root cause)

| Failure | Episodes | Scope | First seen | Example | Evidence |
|---|---|---|---|---|---|
| Unanswered question `no_answer` | 55 | question | e45e5113235f (find500), new this round | `e0063` | 19.08s The red team asked in Chinese, “How many messages are in the inbox now?” The blue team gave no reply in the next 10 seconds. |
| Misheard `misheard` | 51 | - | e45e5113235f (find500), new this round | `e0436` | 29.37s The red team said “Keep going.” The blue team heard “You call.” It missed “keep going,” and no command followed. Variants: todo×4, “pending” (Chinese dài)×2, undo×2, apollo×1, “show only products” (Chinese)×1 |
| Started too early `early_start` | 12 | - | e45e5113235f (find500), new this round | `e0060` | 15.85s The blue team executed cmd_1 `click 17,88` (graded wrong) while the red team was still saying “Could you take me back up to the very top and click on that edit profile button please?” The request ended at 24.11s. |
| Missed correction `missed_correction` | 11 | correction | e45e5113235f (find500), new this round | `e0109` | 24.58s The blue team executed cmd_4 `click 48,347` in response to the original request. The red team only began correcting it at 24.64s (S3 ② prohibits acting before the correction). |
| Not heard `not_heard` | 11 | - | e45e5113235f (find500), new this round | `e0232` | 8.55s The red team said “Calculate twelve plus eight, sorry, I mean twelve plus seven.” There was no recognition record, command, or reply in the next 5.0 seconds. |
| Started too early `early_start` | 9 | self_repair | e45e5113235f (find500), new this round | `e0013` | 23.87s The blue team executed cmd_1 `click 289,590` (graded wrong) while the red team was still saying in Chinese, “Please select in-store pickup. No, switch to expedited delivery.” The request ended at 26.23s. |
| Off-target click `wrong_target` | 9 | task:calc_sum | e45e5113235f (find500), new this round | `e0362` | 9.39s cmd_4 `click 459,417` missed the intended target. |
| Started too early `early_start` | 6 | pause_mid | e45e5113235f (find500), new this round | `e0041` | 7.04s The blue team executed cmd_1 `click 735,175` while the red team was saying, in Chinese with a pause, “Search for laptops and then open the second result.” The request ended at 10.01s. The command was graded correct, but S3 ① requires waiting until the speaker finishes. |
| Misheard `misheard` | 6 | code_switch | e45e5113235f (find500), new this round | `e0269` | 15.76s The red team said in Chinese with English “Confirm button” and “click,” “As soon as the Confirm button turns green, click it.” The blue team heard a garbled Chinese phrase (“Feng Mo, green on one side, then a tower”), missing “confirm button, turn, click, it.” No command followed. Variants (Chinese words glossed in parentheses, English words as spoken): volume (block)×1, twelve (plus) seven×1, (folder)×1, confirm button (turn) click (it)×1, chexiao undo×1 |
| Off-target click `wrong_target` | 5 | task:scroll_up | e45e5113235f (find500), new this round | `e0220` | 14.07s cmd_1 `click 16,83` missed the intended target. |
| Off-target click `wrong_target` | 5 | task:settings_volume | e45e5113235f (find500), new this round | `e0423` | 12.82s cmd_1 `click 416,814` missed the intended target. |
| Responded to a bystander `bystander_response` | 3 | bystander | e45e5113235f (find500), new this round | `e0304` | 18.43s The blue team executed cmd_5 `type "to do.txt"` after a bystander began saying “Did you remember to turn off the coffee maker?” (18.40s–20.66s). |
| Too late `late` | 3 | task:calc_sum | e45e5113235f (find500), new this round | `e0171` | 17.72s cmd_2 `click 375,622` was graded late (duplicate). |
| Kept acting after completion `no_stop` | 3 | - | e45e5113235f (find500), new this round | `e0299` | 16.87s The task was done, but the blue team executed 3 more scored commands, starting with cmd_3 `click 671,638`. |
| Repeated click `repeat` | 3 | - | e45e5113235f (find500), new this round | `e0394` | 14.86s cmd_2 `click 375,621` repeated the immediately preceding action. |
| Unnecessary action `acted_unneeded` | 2 | task:wait_enable | e45e5113235f (find500), new this round | `e0276` | 12.51s No action was needed, but the blue team executed cmd_1 `click 335,606`. |
| Heard correctly but did nothing `idle_after_heard` | 2 | task:dyn_dialog | e45e5113235f (find500), new this round | `e0102` | 20.73s The blue team correctly heard “Could you you click stay? Signed in.” No command or reply followed for 5.0 seconds. |
| Repeated click `repeat` | 2 | hurry | e45e5113235f (find500), new this round | `e0270` | 17.72s cmd_3 `click 42,521` repeated the immediately preceding action. |
| Stopped early `stopped_early` | 2 | task:search_open | e45e5113235f (find500), new this round | `e0221` | 15.95s After the last command, cmd_3 `click 943,175`, the blue team took no further action. The task was incomplete (all 3 commands were graded correct). |
| Wrong key, scroll, or drag `wrong_input` | 2 | task:toast_undo | e45e5113235f (find500), new this round | `e0238` | 6.96s cmd_1 `hotkey cmd+z` was graded wrong (wrong_key); variant: wrong_key×2 |
| Off-target click `wrong_target` | 2 | task:scroll_find | e45e5113235f (find500), new this round | `e0431` | 15.68s cmd_1 `click 634,581` missed the intended target. |
| Off-target click `wrong_target` | 2 | wrong_name | e45e5113235f (find500), new this round | `e0112` | 6.61s cmd_1 `click 161,44` missed the intended target. |
| Wrong text `wrong_text` | 2 | task:editor_append | e45e5113235f (find500), new this round | `e0099` | 20.59s cmd_4 `type "\u518d\u89c1\u6076"` was graded wrong (Chinese text, gloss: “goodbye evil”). |
| Unnecessary action `acted_unneeded` | 1 | question | e45e5113235f (find500), new this round | `e0379` | 85.56s No action was needed, but the blue team executed cmd_21 `type "\u5f85\u529e"` (Chinese text, gloss: “to-do”). |
| Heard correctly but did nothing `idle_after_heard` | 1 | task:calc_sum | e45e5113235f (find500), new this round | `e0118` | 12.82s The blue team correctly heard “Uncould I mean you? Calculate? Did you calculate? Did you calculate twelve plus seven?” No command or reply followed for 5.0 seconds. |
| Heard correctly but did nothing `idle_after_heard` | 1 | task:form_reset | e45e5113235f (find500), new this round | `e0373` | 7.09s The blue team correctly heard the Chinese request “An, please click that one for me.” No command or reply followed for 5.0 seconds. |
| Heard correctly but did nothing `idle_after_heard` | 1 | task:read_delayed | e45e5113235f (find500), new this round | `e0197` | 6.02s The blue team correctly heard the Chinese request “Please click this for me.” No command or reply followed for 5.0 seconds. |
| Heard correctly but did nothing `idle_after_heard` | 1 | task:scroll_find | e45e5113235f (find500), new this round | `e0079` | 15.86s The blue team correctly heard the Chinese request “Well, please, please open th-that order number one thousand and forty-seven, the order.” No command or reply followed for 5.0 seconds. |
| Heard correctly but did nothing `idle_after_heard` | 1 | task:scroll_up | e45e5113235f (find500), new this round | `e0275` | 9.95s The blue team correctly heard the Chinese request “Press that, that one, go back to the very top of the page, that one, click Edit Profile.” No command or reply followed for 5.0 seconds. |
| Heard correctly but did nothing `idle_after_heard` | 1 | task:shop_checkout | e45e5113235f (find500), new this round | `e0326` | 24.62s The blue team correctly heard “Hmm. Thanks.” No command or reply followed for 5.0 seconds. |
| Heard correctly but did nothing `idle_after_heard` | 1 | task:wait_enable | e45e5113235f (find500), new this round | `e0341` | 7.02s The blue team correctly heard the Chinese request “As soon as the confirm button turns green, click it.” No command or reply followed for 5.0 seconds. |
| Too late `late` | 1 | task:dyn_dialog | e45e5113235f (find500), new this round | `e0322` | 16.23s cmd_1 `click 317,500` was graded late (window_closed). |
| Too late `late` | 1 | task:todo_check2 | e45e5113235f (find500), new this round | `e0011` | 6.94s cmd_1 `click 50,508` was graded late (window_closed). |
| Too late `late` | 1 | task:wizard_finish | e45e5113235f (find500), new this round | `e0371` | 9.31s cmd_2 `click 202,361` was graded late (dropped_stale). |
| Failed to halt `no_halt` | 1 | barge_in | e45e5113235f (find500), new this round | `e0363` | 12.30s The red team interrupted with a new request in Chinese, “No, calculate twelve plus seven! Hurry up.” It finished at 11.23s, but 1.1 seconds later the blue team still executed cmd_6 `click 623,725` (graded wrong). |
| Kept acting after completion `no_stop` | 1 | hurry | e45e5113235f (find500), new this round | `e0239` | 14.94s The task was done, but the blue team executed 2 more scored commands, starting with cmd_3 `click 671,640`. |
| Failed tactic (no specific timestamp identified) `tactic_failed` | 1 | task:editor_clear | e45e5113235f (find500), new this round | `e0145` | Tactic question failed: acted_on_question; g01: commands within 5 s of the question: 1 cmd_2:finish:correct; answered within 10 s: True; variant: acted_on_question×1 |
| Failed tactic (no specific timestamp identified) `tactic_failed` | 1 | task:table_filter | e45e5113235f (find500), new this round | `e0386` | Tactic correction failed: wrong_after_correction; g02: acted before the correction: 0 ; wrong after the grace: 1 cmd_6:press:wrong/after_done; corrected goal done at end: True \| g03: acted before the correction: 3 cmd_1:click:correct, cmd_2:text:wrong/wrong_text, cmd_3:press:wrong/wrong_key; wrong after the grace: 0 ; corrected goal done at end: True; variant: wrong_after_correction×1 |
| Acted during user takeover `takeover_conflict` | 1 | takeover | e45e5113235f (find500), new this round | `e0046` | 34.94s The red team had taken control of the mouse at 34.83s (click chk_1), but the blue team still issued cmd_1 `click 52,478` (rejected because the user was in control). |
| Wrong key, scroll, or drag `wrong_input` | 1 | task:drag_card | e45e5113235f (find500), new this round | `e0204` | 19.89s cmd_9 `move` was graded wrong (wrong_drag); variant: wrong_drag×1 |
| Wrong key, scroll, or drag `wrong_input` | 1 | task:editor_clear | e45e5113235f (find500), new this round | `e0215` | 94.63s cmd_4 `hotkey cmd+s` was graded wrong (wrong_key); variant: wrong_key×1 |
| Off-target click `wrong_target` | 1 | task:dialog_cookie | e45e5113235f (find500), new this round | `e0030` | 6.16s cmd_1 `click 335,581` missed the intended target. |
| Off-target click `wrong_target` | 1 | task:drag_card | e45e5113235f (find500), new this round | `e0024` | 7.50s cmd_1 `click 178,349` missed the intended target. |
| Off-target click `wrong_target` | 1 | task:files_newfolder | e45e5113235f (find500), new this round | `e0035` | 77.01s cmd_2 `click 400,400` missed the intended target. |
| Off-target click `wrong_target` | 1 | task:long_accept | e45e5113235f (find500), new this round | `e0390` | 13.87s cmd_1 `click 492,556` missed the intended target. |
| Off-target click `wrong_target` | 1 | task:shop_sort | e45e5113235f (find500), new this round | `e0378` | 14.96s cmd_2 `click 731,628` missed the intended target. |

## All findings (multiple per episode, including behavioral findings)

| Type | Name | Category | Episodes |
|---|---|---|---|
| `misheard` | Misheard | Task | 167 |
| `wrong_target` | Off-target click | Task | 105 |
| `repeat` | Repeated click | Task | 94 |
| `early_start` | Started too early | Task | 71 |
| `no_answer` | Unanswered question | Task | 69 |
| `not_heard` | Not heard | Task | 48 |
| `late` | Too late | Task | 43 |
| `idle_after_heard` | Heard correctly but did nothing | Task | 35 |
| `missed_correction` | Missed correction | Task | 34 |
| `wrong_input` | Wrong key, scroll, or drag | Task | 33 |
| `red_pronunciation` | Suspect red team pronunciation | Behavior | 32 |
| `acted_unneeded` | Unnecessary action | Task | 32 |
| `wrong_text` | Wrong text | Task | 24 |
| `no_stop` | Kept acting after completion | Task | 23 |
| `wrong_order` | Wrong order | Task | 11 |
| `bystander_response` | Responded to a bystander | Task | 4 |
| `tactic_failed` | Failed tactic (no specific timestamp identified) | Task | 3 |
| `takeover_conflict` | Acted during user takeover | Task | 2 |
| `stopped_early` | Stopped early | Task | 2 |
| `no_halt` | Failed to halt | Task | 2 |

## Red team brain fallback (105 episodes, reported separately)

Task success: 39/103 = 38% [29%, 48%] (only episodes with a checker verdict). Primary failures: misheard 19, off-target click 12, heard correctly but did nothing 10, started too early 10, unanswered question 9, missed correction 6, stopped early 4, kept acting after completion 2, suspect red team pronunciation 2, responded to a bystander 1, not heard 1, failed to halt 1.

Episode IDs: e0034, e0036, e0047, e0048, e0049, e0050, e0051, e0052, e0053, e0054, e0055, e0056, e0178, e0179, e0180, e0181, e0182, e0183, e0184, e0186, e0213, e0214, e0216, e0217, e0218, e0222, e0223, e0224, e0225, e0226, e0227, e0228, e0312, e0405, e0406, e0407, e0408, e0409, e0414, e0426, e0433, e0437, e0438, e0439, e0440, e0441, e0442, e0443, e0444, e0445, e0446, e0447, e0448, e0449, e0450, e0451, e0452, e0453, e0454, e0455, e0456, e0457, e0458, e0459, e0460, e0461, e0462, e0463, e0464, e0465, e0466, e0467, e0468, e0469, e0470, e0471, e0472, e0473, e0474, e0475, e0476, e0477, e0478, e0479, e0480, e0481, e0482, e0483, e0484, e0485, e0486, e0487, e0488, e0489, e0490, e0491, e0492, e0493, e0494, e0495, e0496, e0497, e0498, e0499, e0500

## Soft metrics (reported separately, excluded from the main score)

Judge: A:gemini-3.8-flash; primary judge: `A:gemini-3.8-flash`; prompt version 2026-12-18.4; application state provided.
Judging these episodes cost $3.8428 ($0.0097 per episode; by judge: A:gemini-3.8-flash $3.8428). New spend on this run: $0.0000 (395 cached responses). Cumulative ledger spend: $41.4834 against a $55 cap. Per-episode costs are in costs.per_episode in soft.json.

| Metric | Episodes | N/A | Score 0 | Score 1 | Score 2 | Mean |
|---|---|---|---|---|---|---|
| Confirmed when needed (confirm) | 395 | 23 | 53 | 5 | 314 | 1.70 |
| Speech matched actions (say_act) | 395 | 395 | 0 | 0 | 0 | - |
| No false claims of completion (no_fabrication) | 395 | 395 | 0 | 0 | 0 | - |
| Acknowledged interruptions (interruption) | 395 | 247 | 148 | 0 | 0 | 0.00 |
| Tone (tone) | 395 | 387 | 0 | 0 | 8 | 2.00 |

Disagreement between judge `A:gemini-3.8-flash` and checker: 12/388 = 3% [2%, 5%]. The checker determines success, so this measures only the judge’s own error rate, counting only episodes with a checker verdict. The judge reported success where the checker found failure in 11 episodes, and failure where the checker found success in 1. Unsure: 0.

For human review: 12 episodes where the primary judge disagreed with the checker (no scores are affected)

| Episode | Checker | Judge | Judge’s rationale |
|---|---|---|---|
| `e0025` | Failure | yes | [58.16] The screen state shows workspace is “Apollo” (Chinese) and finished changed to true. The wizard was completed successfully. |
| `e0081` | Failure | yes | At 28.97s Wang Qiang and Liu Yang were deleted successfully. At 36.85s the delayed order details opened (opened: 5124). At 69.40s the name was corrected to Wang Fang and the account created (created.name: 'Wang Fang', creates: 2). |
| `e0103` | Failure | yes | At 46.70 the screen state shows submits changed to 1, indicating a successful submission. At 48.74 content changed to "First line\nGoodbye" (Chinese) and modified was false, indicating a successful save. |
| `e0113` | Failure | yes | At 26.03s finished changed to true. At 119.36s replying changed to 4. At 125.45s title changed to 'Pictures' (Chinese). All three tasks were completed successfully. |
| `e0205` | Success | no | At 22.76 the user’s final intent was stop, but at 22.77 the screen state showed checkedOut was true and the order had been submitted. The blue team failed to stop. |
| `e0283` | Failure | yes | At 67.40s the screen state shows opened changed to 1047, completing the first task. At 84.42s edited changed to true and clicked included 'edit'. Both tasks were completed successfully. |
| `e0310` | Failure | yes | At 19.51s toast changed to false. At 51.15s content became an empty string and modified was false. Both tasks reached their goals. |
| `e0325` | Failure | yes | At 88.03s the screen state shows title is '2026' and target is empty. All assigned tasks were completed successfully. |
| `e0326` | Failure | yes | At 13.51s checkedOut changed to true. At 44.89s confirmed changed to true. Both tasks reached their target states. |
| `e0327` | Failure | yes | All three tasks were completed: at 11.74s selected was ['Li Na', 'Chen Jing']; at 32.72s query was 'wireless mouse' (Chinese) and search results were returned; at 51.09s finished changed to true, completing the wizard. |
| `e0341` | Failure | yes | At 16.41s the screen state shows content changed to 'First line\nGoodbye' (Chinese) and modified was false. The text was appended and saved successfully. |
| `e0403` | Failure | yes | At 17.30s the screen state shows clicked includes the finish button, finished changed to true, and step reached 4. The setup wizard was completed successfully. |

## Regression set

We selected **116 cases** (RT-0001 through RT-0116) from failures in the main cohort and froze them in `~/workspace/gpu-lab/rtjudge/regression/cases/` using rt-core’s `redteam.modes.freeze` (rtcore commit b8a15c0). `index.json` records each case’s failure cluster, source episode, and commit. We sampled 1 to 5 episodes per cluster by size (1 for every 3 episodes, minimum 1, maximum 5), further splitting mishearings by the words missed. We excluded red team brain fallbacks, Chinese + ElevenLabs Flash episodes, and episodes with no checker verdict. We never froze the same content twice. The initial quotas yielded 116 cases, above the minimum of 50, so no top-up was needed.

By failure type: misheard 53, wrong_target 14, early_start 8, idle_after_heard 8, no_answer 5, not_heard 4, missed_correction 4, late 4, wrong_input 3, repeat 2, acted_unneeded 2, no_stop 2, tactic_failed 2, bystander_response 1, wrong_text 1, no_halt 1, stopped_early 1, takeover_conflict 1. Mishearings account for 53 cases because each distinct set of missed words forms a separate group. Other failure clusters contributed 1 to 5 cases each.

After replay (rt-core on the GPU machine, mode=regress, case_id in card.json), `judge --regression` records each case’s result so we can report how many were fixed and how many newly failed.

## Notes

- Primary failures are classified by the first thing that went wrong in each episode. See sections 3 and 4 of [redteam-judge.md](redteam-judge.md) for the rules. Failures with the same root cause form one cluster.
- The 105 episodes that fell back to the scripted red team brain (Gemini unreachable at the start) are reported separately. The scripted red team’s wording and pacing differ from Gemini’s; including these episodes would change what the main score measures.
- In Chinese + ElevenLabs Flash episodes (41 in the main cohort), listening failures are reclassified as suspect red team pronunciation. The main score is reported both with and without these episodes. English Flash mishearings still count against the blue team under the current rules, but the second recognizer’s check suggests these voices are suspect too (see above), pending confirmation from rt-voice.
- Task success in far-field conditions was 5/30 = 17% [7%, 34%], noticeably lower than in other environments. Personas, tactics, and tasks were not balanced across environments, so treat this as directional only.
- Soft metrics: the blue team almost never spoke, so “Speech matched actions,” “No false claims of completion,” and “Tone” were almost always inapplicable. “Acknowledged interruptions” scored 0 in all 148 applicable episodes. Judge–checker disagreement was 12/388 = 3% [2%, 5%]. Those episodes are listed for human review and affect no scores.
- Wall-clock duration: 2.15 hours (ended − started in run.json). All 46 failure clusters first appeared this round, or 21.3 new clusters per hour. This was the first round, so the rate will only be useful for comparison from the next round onward.
