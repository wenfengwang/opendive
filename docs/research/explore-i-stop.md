# Making the model stop when the request is done

[Which open model?](explore-d-bases.md) · [When may a turn-based model act?](explore-f-turn.md) · [Closed loop on a desktop](explore-h-closed-loop.md) · [Survey](sd-endpoint-open-models.md) · [Server README](../../server/README.md)

**December 16, 2026 · Qwen3-Omni-30B-A3B-Instruct (bf16, vLLM 0.35) on one RTX PRO 6000 Blackwell · harness `server/tools/closed_loop/` · episode rows in `server/results/explore_i/`**

Track H found that Qwen3-Omni in the closed loop completes a task at some point in 79% of the episodes but is still in the finished state at the end in 68%: it answers with another command after almost every command result (93% of its answers hold commands) and keeps acting after the task is done. This note builds the stopping mechanisms that the engine can offer, runs each of them on the same 32 tasks with 10 repetitions, and measures what they do to the success at the end and to the success at some point.

## Verdict

- **The baseline reproduces.** On the integrated code, with H's harness, tasks, prompt, temperature (0.2) and the ungated `TurnBackend`, the closed-loop success is 217/320 = 68% [63%, 73%]; H measured 218/320 = 68% [63%, 73%]. The F gate (`--turn-policy draft`) leaves it where it was (three batches of the same configuration: 212, 211 and 201 of 320 (66%, 66%, 63%)) and lowers the first command from 0.80 s to 0.55 s (median, shared GPU).
- **Whether the model stops is a trade between two errors, and most methods swap one for the other.** Asking the model (reminder) or a separate judge whether the request is done almost removes "done, then lost" (11% of the episodes that were done fall to 0% to 2%) and cuts commands per episode from 18 to 22 down to 3.5 to 9.7, but lowers "done at some point" from 74% to 64% to 67% (paired p ≤ 0.001 in every such pair), so the success at the end stays at 64% to 67%. The tasks that gain are the ones where the model repeats a command that was already enough (`shop_add` 3 to 6 of 20 becomes 18 to 20, `todo_check2` 8 becomes 17 to 20); the task that loses is `files_open` (15 to 19 of 20 becomes 1 to 5), where the second click on the same folder is what opens it and the judge calls a selected folder done.
- **The rule that only drops an exact repeat of the last click (`loop`, `repeat`, `retry`) is the only family that raised the success at the end without lowering "done at some point".** `loop`: 230/320 = 72% [67%, 77%] against 211/320 = 66% for the gated run of the same batch (paired p = 0.018, 39 against 20 discordant episodes); an independent rerun on repetitions 10 to 19 that took no part in the choice gave 234/320 = 73% [68%, 78%] against 208/320 = 65% [60%, 70%] (p = 0.001). `retry` (drop a repeat only if the screen changed since the last call) gave 224/320 = 70% [65%, 75%] (p = 0.007 against its own gated run) and 226/320 = 71% [65%, 75%] on the rerun (p = 0.03).
- **Size of the effect.** About seven points of success at the end (pooled over both runs: loop 464/640 = 72.5%, retry 450/640 = 70.3%, gated 832/1,280 = 65.0% [62%, 68%]). Commands per episode fall from 18 to 22 to 3.4 (loop), the mean time of the last command from 6 to 7 s to 2.2 s, and "done, then lost" from 11% to 1%. It does not touch the failures that are the model's own: `todo_add` and `table_delete` stay at 0 of 20 in every condition and `shop_sort` at 0 to 2.
- **A cost the numbers show.** `long_accept` (scroll, then click Accept) falls from 18 of 20 to 13 (loop), 10 (repeat) and 13 (retry), and the scroll tier from 45% to 25% to 32%: the first click on Accept sometimes does not register, and the repeat is what works.
- **Recommendation:** `--stop loop` is the best measured, off by default; the judge and the reminder are not recommended. Read the "Limits" section before relying on it: no multiple-comparison correction, a single task suite, synthetic speech, and a rule that was selected among several after seeing the data.

## What was built

`server/src/sd_server/model/stop_policy.py`: the pluggable interface. A `StopPolicy` is asked by `GatedTurnBackend` before every follow-up call that answers a command result (`follow(Followup) -> Plan`) and once more with the model's answer before the answer reaches the client (`vet(Followup, answer) -> reason`). `Followup` holds the audio of the user's request, the frame now, the frame at the previous model call, whether the screen has settled, the results text and the model's earlier answers. `Plan.stop` ends the turn without calling the model (the backend records a `none` reply, so later results wait for the next speech); `Plan.wait` asks again on the next unit (at most 4 times in a row, until two consecutive unit frames differ by less than 0.08% of the pixels); `Plan.texts` replaces the results text the model will see. A non-empty `vet` reason drops the answer and ends the turn; with a policy that vets, follow-up answers are released whole instead of streamed.

Implementations: `Never` (the default, no policy), `Reminder` (appends "Is the user's request done? If it is done, answer none." to each results text), `DoneJudge` (a one-word call, `done` or `continue`, with the audio of the request and the current frame; prompts `DONE_PROMPT` and the stricter `DONE_PROMPT_STRICT`), `LoopGuard` (drop an answer whose first click lands within 12 grid units of the last click of the previous answer; end the turn after two follow-ups whose screens differ by less than 0.08% of the pixels; `unchanged=0` turns the second rule off; `retry=True` drops a repeat only if the screen changed), `Confirm` (lets the inner policy suspect and ends the turn only if the done judge agrees), `Chain`, and `Scripted` (a fake for CI). `qwen_turn.stop_policy(name)` builds them from `--stop none|reminder|judge|loop|judge+loop|confirm|strict|strict+loop|repeat|retry`. 13 unit tests in `tests/test_stop_policy.py` use the fake backend and no GPU. The policy sees the audio of the request, not a transcript (the model hears it directly).

## How it was measured

H's harness unchanged in what it measures: a virtual 1280x720 desktop (Chromium pages, Mousepad, PCManFM), spoken tasks (Piper), the real engine over WebRTC, commands applied with xdotool, success read from the application's own state. 32 tasks (16 types in English and Chinese), 10 repetitions each, temperature 0.2, 0.25 s units, the `boundary` freshness gate, three desktops per condition. "Done at some point" is the checker seeing the finished state at any time after the speech; "success at the end" is the checker on the final state; "done, then lost" is the first without the second. "Commands after done" counts commands applied after the first moment the task was done. A stop decision is wrong when the checker says the task was not done at the moment of the decision; a drop is "while not done" under the same reading, which counts as a misfire even where the task was lost anyway.

Conditions (every one 320 episodes, `server/results/explore_i/packed/NAME.jsonl.gz`):

| Name | Backend | What it is |
| --- | --- | --- |
| `base` | `TurnBackend`, 2 silent units, D's prompt `prompt_wait.txt` | H's baseline |
| `gated`, `gatedB`, `gatedC` | `GatedTurnBackend`, draft policy 0.25 s, normalised judge, warm-up, `TURN_PROMPT` | the same configuration in three batches; the reference for each other condition |
| `reminder` | gated + `Reminder` | (a) a question after every result |
| `judge` | gated + `DoneJudge` | (b) a done judge on the request and the screen after every result, once the screen has settled |
| `strict` | gated + `DoneJudge` with `DONE_PROMPT_STRICT` | (b) a stricter prompt, written after reading `judge`'s mistakes on `files_open` |
| `loop` | gated + `LoopGuard` | (c) repeated first click, or two follow-ups with a still screen |
| `repeat` | gated + `LoopGuard(unchanged=0)` | (c) only the repeated click |
| `retry` | gated + `LoopGuard(unchanged=0, retry=True)` | (c) a repeat is dropped only if the screen changed |
| `judgeloop`, `strictloop` | gated + `Chain(DoneJudge, LoopGuard)` | (d) both |
| `confirm` | gated + `Confirm(LoopGuard, DoneJudge)` | (d) the loop rule, ended only when the judge agrees |
| `valGated`, `valLoop`, `valRetry` | gated, `loop`, `retry` | repetitions 10 to 19: fresh samples, not used to choose anything |

The gated runs use `TURN_PROMPT` (the step 4 prompt with D's `none` and "success ends the request" sentences) and not `prompt_wait.txt`; the difference is the sentence that asks for `wait` on an unfinished request, which only matters for the request itself, since the F judge holds unfinished ones. All calls except the answer itself (the F judge, the done judge) use temperature 0 and four tokens.

Load: conditions were run in groups at the same time (base, gated, reminder, judge; then gatedB, loop, judgeloop, confirm, strict, strictloop and later repeat; then gatedC and retry; then the validation set), so conditions of one group saw the same GPU. The GPU was at 90% to 100% utilisation during most of this and latency numbers are "shared". A first attempt with 21 desktops at once ran out of memory (every worker grows by about 0.2 GB per episode) and the vLLM service died; those episodes were discarded and everything was rerun with workers that restart after 15 episodes (`closed_loop/keep_going.sh`). Episodes in which the harness failed to start a page ("page did not load") were not recorded and were rerun by the resume mechanism; every condition has its 320 episodes.

## Results

### Every condition

Wilson 95% intervals. The reference for the paired tests is the gated run of the same batch.

| Condition | Episodes | Success at the end | Done at some point | Done then lost | Commands after done (episodes with any) | Commands / episode | Mean time of the last command after the request (s) | Median first command (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| base | 320 | 217/320 = 68% [63%, 73%] | 248/320 = 78% [73%, 82%] | 31/248 = 12% [9%, 17%] | 1212 in 91/320 | 19.9 | 5.9 | 0.80 |
| gated | 320 | 212/320 = 66% [61%, 71%] | 238/320 = 74% [69%, 79%] | 26/238 = 11% [8%, 16%] | 1475 in 95/320 | 18.3 | 5.9 | 0.55 |
| gatedB | 320 | 211/320 = 66% [61%, 71%] | 238/320 = 74% [69%, 79%] | 27/238 = 11% [8%, 16%] | 1666 in 87/320 | 22.4 | 7.1 | 0.55 |
| gatedC | 320 | 201/320 = 63% [57%, 68%] | 232/320 = 72% [67%, 77%] | 31/232 = 13% [10%, 18%] | 1668 in 97/320 | 22.2 | 6.9 | 0.54 |
| reminder | 320 | 208/320 = 65% [60%, 70%] | 212/320 = 66% [61%, 71%] | 4/212 = 2% [1%, 5%] | 172 in 24/320 | 9.7 | 2.4 | 0.54 |
| judge | 320 | 213/320 = 67% [61%, 72%] | 214/320 = 67% [62%, 72%] | 1/214 = 0% [0%, 3%] | 155 in 23/320 | 3.5 | 2.0 | 0.53 |
| strict | 320 | 212/320 = 66% [61%, 71%] | 213/320 = 67% [61%, 72%] | 1/213 = 0% [0%, 3%] | 198 in 24/320 | 3.9 | 2.2 | 0.57 |
| loop | 320 | 230/320 = 72% [67%, 77%] | 233/320 = 73% [68%, 77%] | 3/233 = 1% [0%, 4%] | 178 in 24/320 | 3.4 | 2.2 | 0.60 |
| judgeloop | 320 | 213/320 = 67% [61%, 72%] | 213/320 = 67% [61%, 72%] | 0/213 = 0% [0%, 2%] | 200 in 21/320 | 3.2 | 2.0 | 0.60 |
| confirm | 320 | 225/320 = 70% [65%, 75%] | 227/320 = 71% [66%, 76%] | 2/227 = 1% [0%, 3%] | 266 in 31/320 | 3.9 | 2.5 | 0.59 |
| strictloop | 320 | 206/320 = 64% [59%, 69%] | 206/320 = 64% [59%, 69%] | 0/206 = 0% [0%, 2%] | 139 in 21/320 | 3.0 | 1.8 | 0.56 |
| repeat | 320 | 227/320 = 71% [66%, 76%] | 230/320 = 72% [67%, 77%] | 3/230 = 1% [0%, 4%] | 88 in 16/320 | 5.2 | 1.3 | 0.45 |
| retry | 320 | 224/320 = 70% [65%, 75%] | 231/320 = 72% [67%, 77%] | 7/231 = 3% [1%, 6%] | 331 in 24/320 | 9.2 | 2.6 | 0.58 |

By difficulty tier (success at the end, with the number done at some point):

| Condition | single: success / done at some point | multi: success / done at some point | scroll: success / done at some point | dynamic: success / done at some point |
| --- | --- | --- | --- | --- |
| base | 108/140 = 77% [70%, 83%] / 137 | 49/100 = 49% [39%, 59%] / 51 | 20/40 = 50% [35%, 65%] / 20 | 40/40 = 100% [91%, 100%] / 40 |
| gated | 108/140 = 77% [70%, 83%] / 133 | 53/100 = 53% [43%, 62%] / 54 | 18/40 = 45% [31%, 60%] / 18 | 33/40 = 82% [68%, 91%] / 33 |
| gatedB | 109/140 = 78% [70%, 84%] / 136 | 50/100 = 50% [40%, 60%] / 50 | 18/40 = 45% [31%, 60%] / 18 | 34/40 = 85% [71%, 93%] / 34 |
| gatedC | 98/140 = 70% [62%, 77%] / 126 | 48/100 = 48% [38%, 58%] / 51 | 18/40 = 45% [31%, 60%] / 18 | 37/40 = 92% [80%, 97%] / 37 |
| reminder | 112/140 = 80% [73%, 86%] / 114 | 47/100 = 47% [38%, 57%] / 49 | 14/40 = 35% [22%, 50%] / 14 | 35/40 = 88% [74%, 95%] / 35 |
| judge | 121/140 = 86% [80%, 91%] / 121 | 45/100 = 45% [36%, 55%] / 46 | 13/40 = 32% [20%, 48%] / 13 | 34/40 = 85% [71%, 93%] / 34 |
| strict | 117/140 = 84% [77%, 89%] / 117 | 47/100 = 47% [38%, 57%] / 48 | 14/40 = 35% [22%, 50%] / 14 | 34/40 = 85% [71%, 93%] / 34 |
| loop | 131/140 = 94% [88%, 97%] / 133 | 52/100 = 52% [42%, 62%] / 53 | 13/40 = 32% [20%, 48%] / 13 | 34/40 = 85% [71%, 93%] / 34 |
| judgeloop | 120/140 = 86% [79%, 91%] / 120 | 50/100 = 50% [40%, 60%] / 50 | 12/40 = 30% [18%, 45%] / 12 | 31/40 = 78% [62%, 88%] / 31 |
| confirm | 128/140 = 91% [86%, 95%] / 130 | 50/100 = 50% [40%, 60%] / 50 | 12/40 = 30% [18%, 45%] / 12 | 35/40 = 88% [74%, 95%] / 35 |
| strictloop | 114/140 = 81% [74%, 87%] / 114 | 47/100 = 47% [38%, 57%] / 47 | 12/40 = 30% [18%, 45%] / 12 | 33/40 = 82% [68%, 91%] / 33 |
| repeat | 134/140 = 96% [91%, 98%] / 134 | 48/100 = 48% [38%, 58%] / 51 | 10/40 = 25% [14%, 40%] / 10 | 35/40 = 88% [74%, 95%] / 35 |
| retry | 127/140 = 91% [85%, 94%] / 133 | 48/100 = 48% [38%, 58%] / 49 | 13/40 = 32% [20%, 48%] / 13 | 36/40 = 90% [77%, 96%] / 36 |

Stop decisions and drops (the first two columns are meaningful for the judge conditions; for `loop`, `repeat`, `retry` and `confirm` the "continue" rows count every follow-up the rule let pass, so read their "Dropped" columns):

| Condition | Stop decisions | Wrong stops (task not done at that moment) | Episodes that were stopped and never done | Continue decisions | Missed stops (task already done) | Answers vetted | Dropped | Dropped while not done | Median policy call (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| reminder | 0 in 0 episodes | 0/0 | 0 | 884 | 375/884 = 42% [39%, 46%] | 873 | 0 | 0/0 | 0 |
| judge | 228 in 228 episodes | 65/228 = 29% [23%, 35%] | 65 | 155 | 46/155 = 30% [23%, 37%] | 315 | 0 | 0/0 | 218 |
| strict | 225 in 225 episodes | 65/225 = 29% [23%, 35%] | 64 | 147 | 65/147 = 44% [36%, 52%] | 332 | 0 | 0/0 | 224 |
| loop | 12 in 12 episodes | 8/12 = 67% [39%, 86%] | 6 | 314 | 190/314 = 61% [55%, 66%] | 510 | 104 | 39/104 = 38% [29%, 47%] | 7 |
| judgeloop | 221 in 221 episodes | 61/221 = 28% [22%, 34%] | 61 | 54 | 28/54 = 52% [39%, 65%] | 236 | 19 | 4/19 = 21% [9%, 43%] | 250 |
| confirm | 16 in 16 episodes | 9/16 = 56% [33%, 77%] | 8 | 415 | 267/415 = 64% [60%, 69%] | 611 | 88 | 40/88 = 45% [35%, 56%] | 7 |
| strictloop | 207 in 207 episodes | 58/207 = 28% [22%, 34%] | 58 | 45 | 27/45 = 60% [45%, 73%] | 214 | 22 | 7/22 = 32% [16%, 53%] | 221 |
| repeat | 0 in 0 episodes | 0/0 | 0 | 632 | 284/632 = 45% [41%, 49%] | 631 | 134 | 48/134 = 36% [28%, 44%] | 0 |
| retry | 0 in 0 episodes | 0/0 | 0 | 990 | 506/990 = 51% [48%, 54%] | 981 | 103 | 30/103 = 29% [21%, 39%] | 0 |

Paired against the gated run of the same batch (same task and repetition; McNemar exact, two-sided, not corrected for the number of comparisons):

Paired against `gated`

| Condition | Pairs | Success only here | Success only in the reference | McNemar p | Done at some point only here | only in the reference | p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| base | 320 | 27 | 22 | 0.568 | 21 | 11 | 0.110 |
| gatedB | 320 | 20 | 21 | 1.000 | 15 | 15 | 1.000 |
| gatedC | 320 | 19 | 30 | 0.152 | 15 | 21 | 0.405 |
| reminder | 320 | 34 | 38 | 0.724 | 11 | 37 | 0.000 |
| judge | 320 | 33 | 32 | 1.000 | 7 | 31 | 0.000 |
| strict | 320 | 36 | 36 | 1.000 | 10 | 35 | 0.000 |
| loop | 320 | 41 | 23 | 0.033 | 16 | 21 | 0.511 |
| judgeloop | 320 | 34 | 33 | 1.000 | 8 | 33 | 0.000 |
| confirm | 320 | 37 | 24 | 0.124 | 13 | 24 | 0.099 |
| strictloop | 320 | 34 | 40 | 0.561 | 9 | 41 | 0.000 |
| repeat | 320 | 41 | 26 | 0.086 | 16 | 24 | 0.268 |
| retry | 320 | 40 | 28 | 0.182 | 17 | 24 | 0.349 |

Paired against `gatedB`

| Condition | Pairs | Success only here | Success only in the reference | McNemar p | Done at some point only here | only in the reference | p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| reminder | 320 | 38 | 41 | 0.822 | 13 | 39 | 0.000 |
| judge | 320 | 39 | 37 | 0.909 | 12 | 36 | 0.001 |
| strict | 320 | 41 | 40 | 1.000 | 14 | 39 | 0.001 |
| loop | 320 | 39 | 20 | 0.018 | 14 | 19 | 0.487 |
| judgeloop | 320 | 39 | 37 | 0.909 | 12 | 37 | 0.000 |
| confirm | 320 | 40 | 26 | 0.109 | 15 | 26 | 0.117 |
| strictloop | 320 | 37 | 42 | 0.653 | 11 | 43 | 0.000 |
| repeat | 320 | 41 | 25 | 0.064 | 14 | 22 | 0.243 |


Paired against `gatedC`

| Condition | Pairs | Success only here | Success only in the reference | McNemar p | Done at some point only here | only in the reference | p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| retry | 320 | 45 | 22 | 0.007 | 18 | 19 | 1.000 |


### Baseline and gating

The reproduction (217/320 = 68% [63%, 73%], 78% done at some point [73%, 82%], 19.9 commands per episode) matches H's 68%, 79% and 21.0. The single-tier success is 77% [70%, 83%] (H: 74%), the dynamic tier 100%.

Gated against base: 212/320 = 66% [61%, 71%] against 217/320 = 68% [63%, 73%], 27 against 22 discordant episodes (p = 0.57): no change in the success, and no change in the ungated failure modes (commands after done 1,475 against 1,212). The change is in speed and in the timed tasks. The first command lands at a median 0.55 s after the end of the speech against 0.80 s. The dynamic tier falls from 100% (40/40) to 82% to 92% (33, 34 and 37 of 40 in the three batches), mostly in `dyn_dialog` (20 of 20 to 13, 14 and 17 of 20). The cause is in the F completeness judge: the English request "Click Stay signed in." ends on "in" and the judge calls it unfinished, so the draft is dropped (`discarded: gave up`, judged `unfinished`, the model's draft was `click 317,500`) and no command is ever sent: no command at all in 7, 6 and 3 of the 10 English episodes of the three batches, against 0 of 10 without the gate. The Chinese version is not affected. This is the judge's known error (a finished request held, F: 4 to 6 of 48), here on a sentence that suits it badly; it costs the gated configuration about 1 to 2 points of the headline success (3 to 7 episodes of 320) and is not touched by any stop policy.

### How much the same configuration varies between batches

Three runs of the gated configuration, plus the fourth on repetitions 10 to 19: 212, 211, 201 and 208 of 320 (66%, 66%, 63%, 65%). A chi-square test of the four proportions gives 1.0 on 3 degrees of freedom (p = 0.80): the batches show no more spread than binomial sampling. The largest gap between two batches is three points. Against that spread, `loop` is above each of the four gated runs by 6 to 9 points and `retry` by 4 to 7, and the paired tests use the same task and repetition on both sides, which removes the task difficulty. The difference is therefore not explained by batch noise. It is also not corrected for the 12 conditions that were compared with a reference: with a Bonferroni correction on 12 comparisons the first run's p = 0.018 for `loop` (0.033 against `gated`) would not be significant, and it is the independent rerun (p = 0.001, chosen before it was run and not tuned on) that makes the result believable; even so, `loop`'s unchanged-screen rule and `retry` were both written after reading the first results.

### Why the reminder and the judge do not raise the success

H's reminder variant cut the commands and left the success unchanged (p = 0.34); this run reproduces that in the gated setting (reminder: 9.7 commands per episode against 18.3 to 22.4, 65% against 66%, 38 against 41 discordant episodes) and shows the mechanism with the per-task counts:

| Task type (en + zh, 20 episodes) | base | gated | gatedB | gatedC | reminder | judge | strict | loop | repeat | retry | confirm |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| calc_sum | 16 (18) | 17 (18) | 16 (16) | 14 (17) | 16 (18) | 15 (16) | 15 (16) | 18 (19) | 14 (17) | 18 (19) | 18 (18) |
| dyn_dialog | 20 (20) | 13 (13) | 14 (14) | 17 (17) | 15 (15) | 14 (14) | 14 (14) | 14 (14) | 15 (15) | 16 (16) | 15 (15) |
| dyn_slide | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) |
| editor_line | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 19 (19) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) |
| files_open | 17 (17) | 15 (15) | 19 (19) | 14 (14) | 4 (4) | 5 (5) | 1 (1) | 17 (17) | 16 (16) | 16 (16) | 18 (18) |
| form_name | 11 (11) | 14 (14) | 14 (14) | 14 (14) | 11 (11) | 11 (11) | 12 (12) | 14 (14) | 13 (13) | 10 (10) | 12 (12) |
| form_reset | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 17 (17) | 19 (19) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 19 (19) |
| form_send | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 19 (19) | 20 (20) | 20 (20) | 20 (20) |
| long_accept | 20 (20) | 18 (18) | 18 (18) | 18 (18) | 14 (14) | 13 (13) | 14 (14) | 13 (13) | 10 (10) | 13 (13) | 12 (12) |
| settings_dark | 18 (20) | 20 (20) | 19 (19) | 16 (16) | 18 (18) | 20 (20) | 18 (18) | 20 (20) | 18 (18) | 19 (19) | 17 (17) |
| shop_add | 3 (20) | 6 (20) | 4 (20) | 3 (20) | 18 (20) | 20 (20) | 20 (20) | 20 (20) | 20 (20) | 17 (20) | 19 (19) |
| shop_checkout | 20 (20) | 19 (19) | 19 (19) | 17 (17) | 18 (18) | 17 (17) | 18 (18) | 17 (17) | 20 (20) | 18 (18) | 18 (18) |
| shop_sort | 2 (2) | 2 (2) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 1 (1) | 0 (0) | 0 (0) |
| table_delete | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| todo_add | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| todo_check2 | 10 (20) | 8 (19) | 8 (19) | 8 (19) | 17 (17) | 20 (20) | 20 (20) | 18 (20) | 20 (20) | 17 (20) | 17 (19) |

Success at the end with, in brackets, the number done at some point. Four things stand out.

1. **What stopping repairs.** `shop_add`, `todo_check2` and `settings_dark` (non-idempotent: the extra click adds a second pair of headphones, unchecks the box, toggles back) are done after the first command in almost every episode and are lost at the end in the gated runs. With the judge, reminder or loop rule they end at 17 to 20 of 20.
2. **What stopping breaks.** `files_open` (single click on a folder selects it, a second click opens it in this file manager): 14 to 19 of 20 in the gated runs, 4 with the reminder, 5 with the judge, 1 with the strict judge, and 17 with `loop`. A judge that is shown the screen after the first click sees a highlighted folder and answers `done` (the stop decisions are wrong 29% of the time, 65 of 228 for `judge`, most of them on this task and on tasks that fail anyway); the reminder makes the model itself answer `none` (30% of the follow-up answers against 7% to 9%) and 54 episodes that were never done ended on such an answer, against 24 to 27. `long_accept`, `form_name` and `form_reset` also lose a few episodes. The sum of the two effects is zero for the reminder and the judge.
3. **The stricter judge did not help.** `strict` was written after reading `judge`'s mistakes on `files_open` and asks for the visible result ("a selected or highlighted item is not an opened one"). It did worse on `files_open` (1 of 20) and the same overall (66%). The model reads the screen's selection state no better with a stricter instruction. This is also the one place where I tuned on the test set; its result is reported for that reason, and it is the reason the independent rerun was done for `loop` and `retry` only.
4. **The unchanged-screen rule costs.** `loop` ended 12 turns on a still screen, 8 of them with the task not done. `long_accept` falls from 18 of 20 to 13 in the first run, and in the rerun the Chinese variant falls from 8 of 10 to 2 of 10. `repeat` (without that rule) and `retry` do not avoid the loss on `long_accept`, because the repeat of the Accept click is dropped there too (10 and 13 of 20); `retry` was written to allow it, and recovers only part.

The judge itself, when it is the only mechanism: it is called with a median 218 ms, `continue` is answered when the task is in fact done 30% of the time (46 of 155, which is why `judge` still leaves 23 episodes with commands after the task was done), and a stop is wrong 29% of the time. Chaining it with the loop rule (`judgeloop`, `strictloop`) gives the same 64% to 67%.

### Independent rerun on new repetitions

Repetitions 10 to 19 of the same tasks (fresh samples; no server-side seed exists, so every repetition is a new sample), for the gated configuration and the two rules that were carried forward. `valLoop`, `valRetry` and `valGated` ran at the same time. These were not looked at before the conditions were chosen, but the task set is the same: the tasks themselves are not independent of what was tuned.

| Condition | Episodes | Success at the end | Done at some point | Done then lost | Commands after done (episodes with any) | Commands / episode | Mean time of the last command after the request (s) | Median first command (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| valGated | 320 | 208/320 = 65% [60%, 70%] | 236/320 = 74% [69%, 78%] | 28/236 = 12% [8%, 17%] | 1512 in 83/320 | 21.6 | 6.7 | 0.54 |
| valLoop | 320 | 234/320 = 73% [68%, 78%] | 235/320 = 73% [68%, 78%] | 1/235 = 0% [0%, 2%] | 208 in 27/320 | 3.3 | 1.9 | 0.58 |
| valRetry | 320 | 226/320 = 71% [65%, 75%] | 228/320 = 71% [66%, 76%] | 2/228 = 1% [0%, 3%] | 222 in 20/320 | 8.7 | 2.9 | 0.58 |

Paired against `valGated` (same task and repetition):

| Condition | Pairs | Success only here | Success only in the reference | McNemar p | Done at some point only here | only in the reference | p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| valLoop | 320 | 41 | 15 | 0.001 | 16 | 17 | 1.000 |
| valRetry | 320 | 40 | 22 | 0.030 | 12 | 20 | 0.215 |

| Condition | single: success / done at some point | multi: success / done at some point | scroll: success / done at some point | dynamic: success / done at some point |
| --- | --- | --- | --- | --- |
| valGated | 108/140 = 77% [70%, 83%] / 133 | 47/100 = 47% [38%, 57%] / 50 | 18/40 = 45% [31%, 60%] / 18 | 35/40 = 88% [74%, 95%] / 35 |
| valLoop | 133/140 = 95% [90%, 98%] / 134 | 52/100 = 52% [42%, 62%] / 52 | 12/40 = 30% [18%, 45%] / 12 | 37/40 = 92% [80%, 97%] / 37 |
| valRetry | 130/140 = 93% [87%, 96%] / 131 | 49/100 = 49% [39%, 59%] / 50 | 15/40 = 38% [24%, 53%] / 15 | 32/40 = 80% [65%, 90%] / 32 |

### New tasks: the timed diagnostics and the latency ladder

The ten timed tasks of H that are not in the headline set and that no choice here was based on (the fast slider and the banner in both languages, the dialog open for 1.1, 1.4 and 1.7 s, the slider at 150, 220 and 300 px/s), 10 repetitions each, gated configuration with and without the two rules. They are tasks where waiting matters more than stopping, so they test that a rule does no harm.

| Condition | Episodes | Success at the end | Done at some point | Done then lost | Commands after done (episodes with any) | Commands / episode | Mean time of the last command after the request (s) | Median first command (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| newGated | 100 | 50/100 = 50% [40%, 60%] | 50/100 = 50% [40%, 60%] | 0/50 = 0% [0%, 7%] | 1153 in 33/100 | 18.4 | 12.9 | 0.59 |
| newLoop | 100 | 55/100 = 55% [45%, 64%] | 55/100 = 55% [45%, 64%] | 0/55 = 0% [0%, 7%] | 487 in 43/100 | 7.8 | 13.0 | 0.60 |
| newRetry | 100 | 54/100 = 54% [44%, 63%] | 54/100 = 54% [44%, 63%] | 0/54 = 0% [0%, 7%] | 834 in 35/100 | 12.7 | 10.2 | 0.59 |

Paired against `newGated`:

| Condition | Pairs | Success only here | Success only in the reference | McNemar p | Done at some point only here | only in the reference | p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| newLoop | 100 | 13 | 8 | 0.383 | 13 | 8 | 0.383 |
| newRetry | 100 | 18 | 14 | 0.597 | 18 | 14 | 0.597 |

Success at the end (done at some point):

| Task | newGated | newLoop | newRetry |
| --- | --- | --- | --- |
| diag_banner_en | 0/10 (0) | 0/10 (0) | 0/10 (0) |
| diag_banner_zh | 0/10 (0) | 0/10 (0) | 0/10 (0) |
| diag_slide_fast_en | 9/10 (9) | 9/10 (9) | 10/10 (10) |
| diag_slide_fast_zh | 2/10 (2) | 5/10 (5) | 6/10 (6) |
| ladder_dialog_1100_en | 5/10 (5) | 4/10 (4) | 2/10 (2) |
| ladder_dialog_1400_en | 4/10 (4) | 6/10 (6) | 5/10 (5) |
| ladder_dialog_1700_en | 2/10 (2) | 3/10 (3) | 4/10 (4) |
| ladder_slide_150_en | 9/10 (9) | 10/10 (10) | 10/10 (10) |
| ladder_slide_220_en | 9/10 (9) | 9/10 (9) | 8/10 (8) |
| ladder_slide_300_en | 10/10 (10) | 9/10 (9) | 9/10 (9) |


Neither rule changes the result (55 and 54 of 100 against 50; 13 and 18 episodes won against 8 and 14 lost, p = 0.38 and 0.60), and "done, then lost" is 0 in all three: nothing here is done and then undone. `diag_banner` (the banner that appears 3 s after the request) fails in every condition because the model answers `none` before the banner exists. Compared with H's ungated live runs the gated runs reach 5 of 10 on the 1.1 s dialog (H: 0 of 10) and 2 of 10 on the 1.7 s dialog (H: 9 of 10), which is a different load and a different batch and says nothing about the gate by itself.


### Regression: the F gate scenarios

`tools/explore_f/replay.py` with the C1k configuration (normalised judge, warm-up, 0.25 s units, speech shifted against the unit grid), 8 English and 8 Chinese cases per cell, 16 runs per cell, against the same configuration with each stop policy. The stop policy acts only on follow-up calls after the first answer, so the first click is the same code path.

The methods one after the other, each over all its cases (the GPU was shared with the closed-loop runs; the retry row ran last, under the heaviest load, which is why its first click is slower):

| Method | full | pause06 | pause10 | half |
| --- | --- | --- | --- | --- |
| C1k | 16/16 correct, 0 early, p50 427 ms | 16/16 correct, 0 early, p50 411 ms | 16/16 correct, 0 early, p50 434 ms | 16/16 correct, 0 early |
| C1k_loop | 16/16 correct, 0 early, p50 425 ms | 16/16 correct, 0 early, p50 459 ms | 16/16 correct, 0 early, p50 421 ms | 16/16 correct, 0 early |
| C1k_judge | 16/16 correct, 0 early, p50 427 ms | 16/16 correct, 0 early, p50 438 ms | 16/16 correct, 0 early, p50 427 ms | 16/16 correct, 0 early |
| C1k_reminder | 16/16 correct, 0 early, p50 422 ms | 16/16 correct, 0 early, p50 472 ms | 16/16 correct, 0 early, p50 446 ms | 16/16 correct, 0 early |
| C1k_retry | 16/16 correct, 0 early, p50 565 ms | 16/16 correct, 0 early, p50 483 ms | 16/16 correct, 0 early, p50 451 ms | 16/16 correct, 0 early |

The same case through every method one after the other (interleaved, so that each pair sees the same load), 16 cases per cell:

| Method | full | pause06 | half |
| --- | --- | --- | --- |
| C1k | 16/16 correct, 0 early, p50 539 ms | 16/16 correct, 0 early, p50 510 ms | 16/16 correct, 0 early |
| C1k_loop | 16/16 correct, 0 early, p50 552 ms | 16/16 correct, 0 early, p50 518 ms | 16/16 correct, 0 early |
| C1k_retry | 16/16 correct, 0 early, p50 497 ms | 16/16 correct, 0 early, p50 547 ms | 16/16 correct, 0 early |

### Limits and what was not verified

- **Multiple comparisons.** 12 conditions were compared with a reference and no p-value is corrected. `loop` p = 0.018 (first run) and 0.033 (against `gated`) are signals; the rerun (p = 0.001) is the confirmation, and one rerun on the same task suite is a replication of the sampling, not of the task set.
- **Selection.** `strict`, `repeat` and `retry` were written after seeing `judge` and `loop` results. `loop` itself and its two rules were fixed before the first run; thresholds (12 grid units, 0.08% of the pixels, two follow-ups) were not tuned.
- **The tasks.** 16 task types with large labelled elements, three of which (`todo_add`, `table_delete`, `shop_sort`) the model fails in every condition. The gain comes from five task types in which an extra click undoes or doubles the result (`shop_add`, `todo_check2`, `settings_dark`, `calc_sum`, `dyn_dialog`); on a mix with more idempotent tasks it is smaller, and on a mix with tasks that need a repeated click (opening, a button that needs a second try, a retry after a slow page) the repeat rule is a loss, as `files_open` and `long_accept` show. A stopping rule that drops a repeat cannot tell "again, because it did nothing" from "again, because it is already done"; `retry` tries to and recovers some.
- **The judge's reading of the screen.** The frame has to show the result; here it was the application as drawn by Chromium and PCManFM. The judge was never given the executed commands or two frames (the vLLM server takes one image per request).
- **Latency.** All times are on a GPU at 90% to 100% utilisation shared with up to 21 desktops; the unit of comparison is the same group, not an absolute.
- **Speech, screens and the client.** Clean Piper speech, Linux screens, `SimClient` with the macOS gate's Python port; no human voice, no macOS client.
- **Spurious precision in "wrong stops".** The checker's reading of the application at the moment of a decision can lag by a few tens of milliseconds behind the page; a stop at the instant of the click may count as wrong when the page then changes.
- **The unchanged-screen rule** uses a fixed pixel threshold on a half-size frame (0.08%): it ignores the mouse cursor movement only because the cursor is small; a page with an animation would never count as still.

## Recommendation

`--backend qwen --turn-policy draft --stop loop`, as an option and off by default. It is the only mechanism measured that raised the success at the end (72% and 73% against 65% to 66%) without lowering the success at some point, it needs no extra model call (median 7 ms per decision), and it does not change the first-command timing of the F gate. If the rule is used, the unchanged-screen part is the one to reconsider first (it ended turns on `long_accept` where the task was not done); `repeat` is the same rule without it and `retry` the same with an allowance for a repeat on an unchanged screen, and in this data they did not do better. The judge and the reminder are not worth their cost: they trade one error for the other and add 0.2 s per follow-up (judge) or fewer commands with no gain in the success (reminder).

What would make it better is outside the stop rule: a model that opens a folder with a double-click and does not issue the same click after it succeeded is a model, not an engine, problem; the rest of the 28% to 35% that fail are the first-command and multi-step failures of H (`todo_add`, `table_delete`, `shop_sort`, `form_name`), which no stop policy touches.

## Reproducing

On the GPU machine (H's environment, `server/tools/closed_loop/`): `tools/closed_loop/keep_going.sh OUT --workers 3 --display-base N --cond NAME --clips CLIPS --tasks headline --reps 10 --backend qwen --turn draft --prompt turn [--stop loop]` (add `--rep-start 10` for the rerun). `python -m closed_loop.regrade`, `closed_loop.pack` and `python -m closed_loop.stop_report DIR NAME... --ref gated --tiers --tasks` make the tables. The regression: `python tools/explore_f/replay.py OUT C1k C1k_loop C1k_judge C1k_reminder C1k_retry --reps 8 --phase --scenario full pause06 pause10 half`. Raw episodes: `server/results/explore_i/packed/` (one file per condition), tables in `tables/`, regression rows in `regress/`.
