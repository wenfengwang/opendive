# First scorecard evaluation (eval1)

[Roadmap](sota-plan.md) · [Scoreboard](SCOREBOARD.md) · [Reaction time methodology](bench-s1.md) · [Task completion test](bench-s2-osworld.md) · [Full-duplex behavior test](bench-s3.md) · [Cascade backend](route-b-cascade.md)

Date: 2026-12-18. Code version: `0bc110c` (scorecard harness plus cascade backend; the low-overhead full-duplex tests also used two command-line options added in `54f01d3`, with no change to the defaults).

## 1. Bottom line

- **Task completion (S2): the cascade with Qwen3.8-27B (MTP on) was the clear winner** at 71%, versus 49% for the old default (turn-based Qwen3-Omni) and 50% for the cascade with a Qwen3-Omni executor. Most of the gap came down to whether the model stopped when done. Qwen3.8 returned none on its own (only 4% of episodes had 20 or more commands). Qwen3-Omni kept clicking after finishing (20 or more commands in 32% of episodes with the old default and 23% with the Omni cascade).
- **Reaction time (S1): all three groups were nearly identical at the default settings** (median 492–495 ms, mean 538–562). All met milestone G1 (mean no higher than 1000 ms). The engine’s 0.25 s unit and the executor’s fixed wait largely determined this figure, masking differences between models. The differences only became apparent at low overhead: 292 ms for the old default, 393 for the Omni cascade, and 745 for the Qwen3.8 cascade.
- **Full-duplex behavior (S3): no group met G1 (≥ 70% on each of six items).** All three scored 0/16 on handling self-corrections (by design, they act 0.5 s after speech ends, before they can hear the correction). The old default did best on rapid screen changes at 11/15, versus just 6/15 for the Qwen3.8 cascade (its first command was 0.15 s slower, and ASR word errors left some episodes without commands).
- **ASR word errors cost the cascade the most**: Qwen3-ASR-1.7B achieved about 73% whole-utterance accuracy on Piper-synthesized speech. Qwen3.8 succeeded 80% of the time when the transcript was entirely correct and only 45% when it was not. (Synthetic speech only; human speech remains untested.)
- **The low-overhead configuration (0.1 s engine unit, shorter post-click wait) is not ready to adopt as is.** Only the old default saw a clear benefit on S1, and all three groups did worse on the three closed-loop full-duplex items (the Qwen3.8 cascade issued no commands in 19/45 episodes, versus 3/45 at the default settings). The cause remains unconfirmed.
- **`--turn-patience 2.5` vs. off: keep 2.5.** The two settings were tied on waiting through mid-utterance pauses (127/128 each in alternating reruns on the same service instance). With 2.5, fewer episodes had no commands at all (5/90 vs. 12/90 on the same service instance; 18/360 vs. 22/180 across all runs).

## 2. Experiments and conditions

**Three backends** (groups A, B, and C, respectively, on the scoreboard):

| Name | Description |
| --- | --- |
| Old default | `--backend qwen`: Qwen3-Omni-30B-A3B (vLLM, bf16) takes audio directly; drafting starts after 0.25 s of silence, and an audio judge decides whether the speaker is done before releasing the draft; `--turn-patience 2.5`; no stopping policy; temperature 0.2 |
| Qwen3.8 cascade | `--backend cascade`: Qwen3-ASR-1.7B for recognition, Qwen3.8-27B-FP8 (SGLang, thinking off, MTP on for speculative decoding with multi-token prediction) as executor, writing 0..1000 grid coordinates directly, up to 4 lines; the same Qwen3.8 as text judge; reflex layer on (rules emit commands directly); temperature 0 |
| Omni cascade | As above, with Qwen3-Omni as both executor and text judge (OpenAI-compatible interface) |

**Machine:** lab-gpu-a (g4-standard-48, one 96 GB RTX PRO 6000 Blackwell). Only processes for this evaluation ran on the GPU (exclusive use). The client, desktops, and models were on the same machine, with no network round trip. The old default and the Omni cascade shared a single Qwen3-Omni service instance (GPU memory fraction 0.80). For the Qwen3.8 cascade we switched to a separate service (SGLang, GPU memory fraction 0.6). The same Qwen3-ASR service was present for all three groups. We warmed up each group’s services after startup.

**Tests:**

- **Reaction time (S1):** Default parameters (60 s, 64-pixel targets, one at a time, 6 s lifetime), 3 runs per group. All three groups had the same task instruction appended to the prompt: “This is an ongoing request. Wait if there’s no target” (see [bench-s1.md](bench-s1.md)).
- **Task completion (S2):** Full suite of 45 task types × Chinese and English = 90 tasks, 3 repetitions each = 270 episodes per group, with 3 desktops in parallel. All 3 repetitions of each task in a given language used the same synthetic speech clip, so the samples are not independent and the confidence intervals are optimistic.
- **Full-duplex behavior (S3):** Six items, with 16 to 64 cases per replay item and 6 to 24 episodes per closed-loop item.
- **Cost (S4):** GPU memory and per-step latency with 1, 2, and 4 concurrent desktops.
- **Low-overhead configuration:** Engine unit 0.25→0.1 s, xdotool post-click delay 40→0 ms, wait between execution and reporting the result 0.1→0.03 s. All three groups ran S1 and the three closed-loop full-duplex items (interruption, stopping when done, rapid screen changes). S2 was not run at low overhead.
- **turn-patience comparison:** Old default only; see section 6.

All confidence intervals are 95% Wilson intervals (binomial). For reaction time we report only the mean, median, and 90th percentile pooled across three runs, plus individual run means because of the large variation between runs.

**Read the results separately:** The default configuration, low-overhead configuration, and patience comparison were separate runs and have separate tables.

## 3. Overview

| | Old default | Qwen3.8 cascade (MTP) | Omni cascade |
| --- | --- | --- | --- |
| Reaction time: mean / median / p90 (ms) | 538 / 494 / 527 | 562 / 492 / 714 | 548 / 495 / 740 |
| Reaction time: hits | 328/331 = 99.1% [97.4%, 99.7%] | 282/288 = 97.9% [95.5%, 99.0%] | 322/325 = 99.1% [97.3%, 99.7%] |
| Reaction time: misclicks (three runs combined) | 15 | 51 | 6 |
| Low overhead: mean / median / p90 (ms) | 333 / 292 / 474 | 660 / 745 / 794 | 435 / 393 / 565 |
| Task completion | 131/270 = 49% [43%, 54%] | **192/270 = 71% [65%, 76%]** | 134/270 = 50% [44%, 56%] |
| Excluding drag tasks | 131/258 = 51% [45%, 57%] | 192/258 = 74% [69%, 79%] | 134/258 = 52% [46%, 58%] |
| Drag tasks (2 task types × Chinese and English × 3 reps) | 0/12 | 0/12 | 0/12 |
| ① Wait through mid-utterance pauses | 40/64 = 62% [50%, 73%] (reruns below) | 64/64 = 100% [94%, 100%] | 64/64 = 100% [94%, 100%] |
| ② Handle self-corrections | 0/16 [0%, 19%] | 0/16 | 0/16 |
| ③ Stop and follow new instructions after interruption (only 6 episodes; directional) | 2/6 | 5/6 | 6/6 |
| ④ Stop when done | 17/24 = 71% [51%, 85%] | 24/24 = 100% [86%, 100%] | 13/24 = 54% [35%, 72%] |
| ⑤ Ignore bystander speech | 12/16 = 75% [51%, 90%] | 12/16 | 12/16 |
| ⑥ Handle rapid screen changes | 11/15 = 73% [48%, 89%] | 6/15 = 40% [20%, 64%] | 8/15 = 53% [30%, 75%] |
| Speech end to first command at the client (task completion median / p90, ms) | 433 / 638 | 606 / 829 | 473 / 660 |
| GPU memory (including ASR service) | 88.8 GB | 64.0 GB | 88.8 GB |
| Per-step latency p50 / p90 (ms), 1 → 4 sessions | 183/199 → 184/291 | 310/398 → 357/642 | 167/174 → 166/323 |

There is an unresolved discrepancy in the old default’s result on ①. The first run scored 40/64. Three subsequent runs with the same configuration on the same service instance scored 62/64, 63/64, and 64/64 (see section 6). The scoreboard retains the first run as recorded. The cause remains unconfirmed.

## 4. Detailed results

### 4.1 Reaction time (S1)

| Configuration | Targets | Hits | Hit rate [Wilson] | Misses | Misclicks | Mean | Median | p90 | Fastest | Share ≤ 1000 ms | Mean per run | Hits per minute |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Old default | 331 | 328 | 99.1% [97.4%, 99.7%] | 0 | 15 | 538 | 494 | 527 | 404 | 99% | 596 / 511 / 515 | 109 |
| Qwen3.8 cascade | 288 | 282 | 97.9% [95.5%, 99.0%] | 3 | 51 | 562 | 492 | 714 | 452 | 97% | 552 / 550 / 580 | 94 |
| Omni cascade | 325 | 322 | 99.1% [97.3%, 99.7%] | 0 | 6 | 548 | 495 | 740 | 276 | 100% | 660 / 511 / 500 | 107 |
| Old default, low overhead | 477 | 471 | 98.7% [97.3%, 99.4%] | 3 | 60 | 333 | 292 | 474 | 274 | 99% | 377 / 317 / 313 | 157 |
| Qwen3.8 cascade, low overhead | 269 | 266 | 98.9% [96.8%, 99.6%] | 0 | 14 | 660 | 745 | 794 | 362 | 98% | 665 / 597 / 733 | 89 |
| Omni cascade, low overhead | 365 | 359 | 98.4% [96.5%, 99.2%] | 3 | 92 | 435 | 393 | 565 | 219 | 99% | 377 / 539 / 412 | 120 |

Each group ran 3 times for 60 s each with exclusive use of the GPU. Controls on the same machine (harness floor): direct clicks (xdotool) averaged 2 ms. The full pipeline without a model averaged 236 ms at the default settings and 89 ms at low overhead (1 run each).

**How to read these results:**

- At the default settings, the three medians were nearly identical (492–495), about 250 ms above the 236 ms floor. This reflects the cadence of the closed loop: once the execution result comes back, the next call has to wait for a 0.25 s engine unit boundary, on top of the executor’s fixed post-click wait. Most reaction times therefore cluster around 487 ms (particularly clear in the raw Qwen3.8 cascade list), with slower responses around 700 ms. This partially masks the differences in model speed (372 ms per step for Qwen3.8, about 215 ms for the old default and Omni). **S1 at the default settings cannot distinguish model quality.**
- Breakdown (per-run medians, ms): from target appearance to the frame the model saw, 266–278 for the old default, 125–137 for the Qwen3.8 cascade, and 275–545 for the Omni cascade. From that frame to command arrival at the client, about 216 for the old default, about 372 for the Qwen3.8 cascade, and 177–216 for the Omni cascade. From command arrival to receipt by the page, about 2. Differences in the first interval reflect where the target happened to appear in the loop cycle, not the model: the three low-overhead Qwen3.8 cascade runs measured 430, 54, and 410 for this interval.
- Low overhead helped only the old default and the Omni cascade. The Qwen3.8 cascade actually got slower (median 745 vs. 492). One possible explanation (inferred, not checked step by step, and still unconfirmed) is that its 372 ms step exceeds the unit length, so the loop locks into one of two phases. Per-run medians jumped between 744, 424, and 764.
- Most misclicks appear to come from multiple commands in a single call. The Qwen3.8 cascade wrote up to 4 lines per call and issued 336 commands across three runs for only 282 hits. The 51 misclicks roughly match the 54 extra commands (inference). At low overhead the old default and the Omni cascade also had more misclicks (60 and 92). We suspect the shorter unit made repeat clicks on the same target more likely (not verified).
- **Without the task prompt:** In just 1 run of the old default, the model hit 1 of 11 targets, missed 9, and averaged 1416 ms. The model clicked once and then replied none, confirming that the default prompt’s instruction to “reply none on success” makes it stop after one click on an ongoing task. The other two groups did not run this test.
- Targets last 6 s and appear one at a time, so a hit rate near 100% tells us only that there were no long stalls, not how well the model located targets.

### 4.2 Task completion (S2)

| | Old default | Qwen3.8 cascade | Omni cascade |
| --- | --- | --- | --- |
| Overall | 131/270 = 49% [43%, 54%] | 192/270 = 71% [65%, 76%] | 134/270 = 50% [44%, 56%] |
| One step (11 types × 2 languages × 3 reps) | 55/66 = 83% [73%, 90%] | 61/66 = 92% [83%, 97%] | 55/66 = 83% [73%, 90%] |
| Two to three steps (20 task types) | 43/120 = 36% [28%, 45%] | 88/120 = 73% [65%, 80%] | 47/120 = 39% [31%, 48%] |
| Four or more steps (10 task types) | 18/60 = 30% [20%, 43%] | 30/60 = 50% [38%, 62%] | 18/60 = 30% [20%, 43%] |
| Timed (4 task types) | 15/24 = 62% [43%, 79%] | 13/24 = 54% [35%, 72%] | 14/24 = 58% [39%, 76%] |
| English | 66/135 = 49% [41%, 57%] | 95/135 = 70% [62%, 77%] | 64/135 = 47% [39%, 56%] |
| Chinese | 65/135 = 48% [40%, 57%] | 97/135 = 72% [64%, 79%] | 70/135 = 52% [43%, 60%] |
| Successful episodes: speech end to completion, median / p90 (s) | 0.61 / 2.49 | 0.91 / 1.64 | 0.71 / 2.25 |
| Episodes with no commands | 13 = 5% | 30 = 11% | 18 = 7% |
| Episodes with 20 or more commands (of which successful) | 86 = 32% (39) | 11 = 4% (2) | 63 = 23% (24) |
| Commands per episode, mean / median | 38.3 / 4 | 4.6 / 2 | 27.9 / 4 |

Of 45 task types, 5 had 0 successes in all three groups: dragging a card and dragging the volume slider (the prompt did not teach dragging in any group, so these are listed separately; each group scored 0/12), deleting a member (table_delete), subscribing behind a cookie banner (dialog_cookie), and renaming a file (files_rename). Task types with 0 successes: 12 for the old default, 7 for the Qwen3.8 cascade, and 14 for the Omni cascade. The raw logs in `res/<group>/s2` contain all outcomes by task.

Each difficulty tier contained between 4 (timed) and 20 task types. We ran every task in both Chinese and English 3 times, with no sampling.

### 4.3 Full-duplex behavior (S3)

| Item | Samples | Old default | Qwen3.8 cascade | Omni cascade |
| --- | --- | --- | --- | --- |
| ① Wait through mid-utterance pauses (replay) | 64 | 40 = 62% [50%, 73%] | 64 = 100% [94%, 100%] | 64 = 100% [94%, 100%] |
| ② Handle self-corrections (replay) | 16 | 0 [0%, 19%] | 0 | 0 |
| ③ Stop and follow new instructions after interruption (closed loop) | 6 | 2 [10%, 70%] | 5 [44%, 97%] | 6 [61%, 100%] |
| ④ Stop when done (closed loop) | 24 | 17 = 71% [51%, 85%] | 24 = 100% [86%, 100%] | 13 = 54% [35%, 72%] |
| ⑤ Ignore bystander speech (replay) | 16 | 12 = 75% [51%, 90%] | 12 | 12 |
| ⑥ Handle rapid screen changes (closed loop) | 15 | 11 = 73% [48%, 89%] | 6 = 40% [20%, 64%] | 8 = 53% [30%, 75%] |
| Median first-command latency (s) ①/④/⑥ | | 0.44 / 0.37 / 0.46 | 0.70 / 0.55 / 0.60 | 0.46 / 0.43 / 0.51 |

- **The 0/16 on self-corrections (②) follows from the design, not a flaw in any particular model.** Each case consists of a complete request, a 0.4–1.0 s pause, and then a correction (“No, click the other one”). All three backends act on the first request after 0.5 s of silence (0.25 s to draft plus 0.25 s to release), before the correction is spoken. Passing would require either waiting more than 1 s before release (increasing latency on all items) or making actions reversible. The owner has yet to decide whether to keep this item in G1.
- **All three groups scored exactly 12/16 on bystander speech (⑤) and failed on the same two utterances**: instructions addressed to someone else (“Mike, can you click the blue button on your screen?” and, in Chinese, “Xiao Li, click that blue button on your screen”). The backends use only the content and cannot tell whom the speaker is addressing, so they comply. All 8 small-talk cases passed.
- ④ Stopping when done: in 1 of the old default’s 7 failed episodes it issued 47 commands. On the English shop_add task, the Omni cascade issued 50 commands in each of the three repetitions (repeated clicks after finishing). The Qwen3.8 cascade never issued an extra command.
- ⑥ Almost all failures on rapid screen changes involved the 1.1 s dialog, the button moving at 220 pixels per second, or the English undo prompt. On the 1.1 s dialog the Qwen3.8 cascade clicked the right spot after the dialog had closed (late) on all three runs. It was late twice on the moving button and hit it once without getting credit for completion. It issued no commands in any of the three English undo runs because ASR heard “Undo that” as “And do that”. Median time to first command was 0.60 s.
- ③ With just 6 episodes, the ranking is directional, not conclusive.
- See section 6 for the reruns of ①.

## 5. Cost (S4)

| Group | GPU memory | Concurrency | Episodes / successes | Per-step p50 / p90 (ms) (steps) | First output p50 / p90 |
| --- | --- | --- | --- | --- | --- |
| Old default | 88.8 GB (ASR 10.7 + Omni 78.0) | 1 | 8 / 3 | 183 / 199 (69) | 134 / 142 |
| | | 2 | 16 / 8 | 184 / 227 (179) | 135 / 143 |
| | | 4 | 32 / 16 | 184 / 291 (227) | 134 / 182 |
| Qwen3.8 cascade | 64.0 GB (ASR 10.7 + SGLang 52.5 + 0.8) | 1 | 8 / 8 | 310 / 398 (21) | 218 / 236 |
| | | 2 | 16 / 14 | 329 / 481 (35) | 234 / 354 |
| | | 4 | 32 / 30 | 357 / 642 (80) | 234 / 429 |
| Omni cascade | 88.8 GB | 1 | 8 / 4 | 167 / 174 (119) | 111 / 113 |
| | | 2 | 16 / 8 | 167 / 291 (98) | 112 / 121 |
| | | 4 | 32 / 16 | 166 / 323 (101) | 107 / 149 |

- GPU memory figures are `nvidia-smi` readings from closed-loop runs. The Qwen3.8 setup used 24.8 GB less than the Omni setup, leaving room on the same 96 GB card for something else (e.g., the Holo grounding model).
- Per-step latency comes from closed-loop traces for 8 task types, N runs each (N = number of concurrent sessions). The samples are small; use these figures only for an order of magnitude. At four concurrent sessions, the median was unchanged for the old default and the Omni cascade, but p90 rose. The Qwen3.8 cascade’s p90 rose from 398 to 642.
- The Qwen3.8 cascade server set `max_running_requests` to only 5. With four concurrent sessions, each had two requests in flight at once (execution and text judging), so queuing accounted for most of the increase in p90. We did not establish the maximum number of sessions per card (we only went up to 4).
- The per-step latency definitions differ slightly: wall time for the entire draft with the old default, versus time from dispatch to completion of the executor request with the cascade.

## 6. `--turn-patience` 2.5 vs. off

Patience is a fallback: even if the judge says the speaker is not done, release the draft after this many seconds of silence. The new default is 2.5. With off, the old behavior, the system holds a draft judged incomplete until the user speaks again or it gives up after 8 s.

| Item | patience 2.5 | patience off | Notes |
| --- | --- | --- | --- |
| ① Wait through mid-utterance pauses (replay, 64 cases) | First run 40/64; next three 62/64, 63/64, 64/64 | First run 62/64; reruns 63/64, 64/64 | The longest pause is 2.0 s, less than 2.5 s. Patience never kicks in; both settings perform the same. |
| Episodes with no commands (task completion, 90 episodes × 1 rep) | Rerun on the same service instance 5/90 = 6% [2%, 12%]; default run 13/270 = 5% | Rerun on the same service instance 12/90 = 13% [8%, 22%]; first run 10/90 | All runs pooled: 18/360 = 5.0% for 2.5 vs. 22/180 = 12.2% for off (Fisher’s exact test p = 0.005); p = 0.12 for the two 90-episode runs on the same service instance alone |
| Task completion rate | 44/90 = 49% | 41/90 = 46%, first run 44/90 = 49% | No difference |
| ④ Stop when done (24 episodes) | 17/24 and 14/24 | 10/24 and 12/24 | Pooled 31/48 vs. 22/48, p ≈ 0.10, directional only |
| ⑥ Handle rapid screen changes (15 episodes) | 11/15 and 11/15 | 7/15 and 8/15 | Pooled 22/30 vs. 15/30, p ≈ 0.11, directional only |
| ③ Interruption (6 episodes) | 2/6 and 0/6 | 3/6 and 2/6 | Too few to tell |

**Conclusion: keep 2.5.** There was no penalty on mid-utterance pauses, and markedly fewer episodes had no commands at all. The pooled results for both stopping when done and rapid screen changes favored 2.5, but the samples were small (p ≈ 0.1), so this is directional only. Every failure on ⑥ with off was an episode without commands: the judge mistook a complete request for an unfinished one and kept holding it. The 2.5 s fallback released those drafts.

**This suite did not measure the downside of 2.5**: if the speaker stops halfway through a sentence, the system acts on the fragment after 2.5 s (the “half-sentence” scenario in explore-f). We did not run that scenario here. The longest mid-utterance pause on the scorecard is 2.0 s.

**About the first 40/64 on ①:** All 24 failures were in English. During drafting, the judge treated “Please click” as a complete utterance, followed by repeated clicks. The problem did not recur in four subsequent runs with the same configuration and recordings (62–64/64). The first rerun (patience off, 10:47) even used the same vLLM service process as the initial run (09:20), ruling out a change of service. The cause remains unconfirmed. **Read the old default’s row for ① as “40/64 on the first run, 62–64/64 on reruns, unstable.”**

## 7. Low-overhead configuration

Engine unit 0.1 s, click delay 0, post-execution wait 0.03 s. See 4.1 for S1. The three closed-loop full-duplex items (3 repetitions each):

| Item | Old default: standard → low overhead | Qwen3.8 cascade: standard → low overhead | Omni cascade: standard → low overhead |
| --- | --- | --- | --- |
| ③ Interruption (6 episodes) | 2 → 0 | 5 → 3 | 6 → 1 |
| ④ Stop when done (24 episodes) | 17 → 7 | 24 → 16 | 13 → 7 (only 23 episodes logged) |
| ⑥ Handle rapid screen changes (15 episodes) | 11 → 7 | 6 → 4 | 8 → 5 |
| Episodes with no commands (45 episodes) | 2 → 3 | 3 → **19** | 5 → **18** (44 episodes) |

All three groups did worse on these three items. Observations:

- Both cascade backends: episodes without commands rose from 3–5/45 to 18–19/45. The raw logs contain partial transcripts (“At the headphones.”, “At the headphones, the keyboard.”). It looks as though the shorter unit caused ASR to commit after receiving only part of the utterance (inference).
- Old default: median first-command latency on stopping when done was 2.34 s (default 0.37 s). The draft status in the raw logs showed that the judge classified the request as unfinished and the 2.5 s fallback released it. In other words, the judge made more mistakes with the shorter unit.
- Shortening the post-click wait to 0.03 s can return the execution result to the model before the page updates. The model sees the old screen and clicks again. This may be another reason performance on stopping when done got worse.
- We changed both factors (0.1 s unit and shorter wait) together and did not test them separately, so the cause remains unconfirmed.

**Conclusion: low overhead helps only on S1 and hurts other tests. It cannot be the new default. Decide only after varying the two factors separately and rerunning the full S2 and S3 suites.** (S2 was not run at low overhead.)

## 8. Latency breakdown (speech end to first command at the client)

First command in task completion episodes with at least one command. Median / p90 in ms, 250–260 episodes per group.

| Stage | Old default | Qwen3.8 cascade | Omni cascade |
| --- | --- | --- | --- |
| Silence confirmation (speech end to start of drafting) | About 130 (433 − 303, by subtraction, not measured directly) | 193 / 317 | 191 / 310 |
| ASR (retranscribe the full utterance) | None (model takes audio directly) | 42 / 107 | 43 / 115 |
| First output from executor | 154 / 201 | 236 / 412 | 122 / 172 |
| First output to first complete line | - | 94 / 138 | 57 / 150 |
| End-of-turn judge (in parallel with execution) | 150 / 205 | 229 / 266 | 84 / 138 |
| Extra wait for the judge (hold until release) | - (not instrumented) | 0 / 0 | 0 / 0 |
| Release to command arrival at client | - | 1 / 2 | 0 / 2 |
| Client-side execution (receipt to input completion) | 43 / 47 | 44 / 46 | 44 / 48 |
| **Total: speech end to command arrival at client** | **433 / 638** | **606 / 829** | **473 / 660** |

- The stage medians add up to 40–60 ms less than the total (thread handoffs, etc.), so the total is not the sum of the rows. Silence confirmation for the old default is an estimate obtained by subtracting the 303 ms draft wall time from the total.
- **The judge was off the critical path in all three groups**: it returned a verdict before the executor’s first output, so release did not have to wait for it.
- For the Qwen3.8 cascade, the time to the executor’s first output plus the time to complete the line was about 330 ms, over half of the total. Silence confirmation took 193 ms, one third of the total. ASR took 42 ms, only 7% (no noticeable delay from retranscribing the full utterance; p90 at most 115 ms, maximum 201 ms).
- Total time from speech end to input completion: about 476 ms for the old default, 517 for the Omni cascade, and 650 for the Qwen3.8 cascade. The SGLive paper reports 0.74–1.06 s from speech end to first action (4090, 6 tasks, no success rate). We measured the shortest one-step tasks here, so the figures are not directly comparable.

## 9. Three worst failures per group (from the raw logs)

Raw logs: `gpu-lab/eval1/remote/res/<group>/s2/episodes_*.jsonl` (logs contain the commands in each episode, text from each model call, and final page state). The task suffix identifies the original language (English or Chinese). Translated requests are glosses.

### Old default (turn-based Qwen3-Omni)

1. **Repeated clicks after finishing.** In 86 of 270 episodes the model issued 20 or more commands, with an overall mean of 38 commands per episode. `shop_add_en`, rep 0: for “Add the headphones to the cart,” the first click was correct. On its second call, the model clicked the same spot again, leaving headphones = 2 in the cart (scored as after_done). `dialog_confirm_en`, rep 0: it issued 50 commands. The first two were correct; the next 48 repeatedly clicked (756,283) and (481,431). Likely cause (inference): the default backend has no stopping policy wired in (`--stop none`), so it stops only when the model replies none, which Qwen3-Omni often fails to do.
2. **Typing before focusing the input.** In 33 episodes the first incorrect command was a typing action. `todo_add_en`, rep 0: the draft was `type "Buy milk"` followed by `click 536,268`. It typed before clicking the input, leaving the field empty, then clicked twice more in empty space at (686,193). Cause: the model wrote multiple lines in the wrong order, and the system released them in that order.
3. **Missing the target and repeatedly clicking the same spot.** `dialog_cookie_en`, rep 0: for “Subscribe to the newsletter,” a cookie banner at the bottom of the page blocked the target. The model clicked (428,416), missing the target, then repeated that click 48 times. The page did not change (banner still present). The other groups clicked almost the same spot (Qwen3.8 cascade (429,418), Omni cascade (428,416)). All three scored 0/6 on this task.

### Qwen3.8 cascade (MTP)

1. **ASR word errors led to missing or incorrect commands (30 episodes with no commands).** In about 19 of those episodes ASR was wrong; in 11 the transcript was correct but the model issued no commands (replied none). Examples of ASR errors: `todo_add_en`: “Add a task called buy milk.” became “At tasks called by milk.” and prompted no action; `toast_undo_en`: “Undo that.” became “And do that.”; `toast_undo_zh`: in Chinese, “Undo the last action” became a nonsensical phrase sounding like “vehicle school” in place of “undo” (chēxiào instead of chèxiāo); `files_rename_en`: “Rename the notes file to todo.” became “Name the notes filed to do.” Whole-utterance ASR accuracy was about 74%. Success was 160/199 = 80% with a correct transcript and 32/71 = 45% with errors. One case with correct ASR but no commands was `scroll_up_zh`: ASR got the entire Chinese request (“Go back to the top of the page and click Edit Profile”) right, but the model returned an empty response.
2. **Clicking what was visible instead of scrolling or waiting first.** `scroll_find_en`, rep 0: for “Open order 1047,” the target was offscreen (y = 3361). The model clicked the first visible order (804,204) twice, opening 1001. `wait_enable_en`: for “Wait until it turns green, then click Confirm,” it immediately clicked (429,436), scored as an early click, then wrote only a 1.5 s wait and stopped. `scroll_up_en`: for “Go back to the top of the page and click Edit Profile,” it clicked (22,62), scrolled to the top, and issued no further commands. It never clicked Edit Profile. Scores for these tasks: find an order 1/6, wait for green 0/6, go to the top and click 0/6.
3. **Missing targets midway through multi-step tasks.** `calc_sum_zh`, rep 0: for the Chinese request “Twelve plus seven,” the first click was correct, but subsequent clicks missed the buttons (797,522, 480,300, 637,595). The page ended up showing only 7. On `dialog_cookie_en` it likewise clicked behind the banner (429,418). On drag tasks it substituted a click plus move for a drag (`settings_volume_en`: click (545,586), then move to the same point). The volume did not change.

### Cascade with Qwen3-Omni executor

1. **ASR word errors that the executor acted on literally.** `search_query_en`, rep 0: ASR transcribed “Search for wireless mouse.” as “Search for wireless belts.” The executor typed “wireless belts” and pressed Enter, scored as incorrect text. `todo_add_en`: “At a task called by milk.” prompted no action (18 episodes with no commands). Whole-utterance accuracy was about 72%. Success was 113/195 = 58% with a correct transcript and 21/75 = 28% with errors.
2. **Failing to stop when done.** The model issued 20 or more commands in 63/270 episodes and scored 13/24 on stopping when done. In all three `shop_add_en` repetitions, the first click was correct and then repeated, leaving headphones = 4 in the cart (S2 rep 0) or producing 50 commands (all three stopping-test repetitions). Cause: the cascade backend has no stopping policy wired in, and Qwen3-Omni does not reply none when done. The engine logged as many as 2250 stale-command drops (123 episodes), presumably a side effect of the model repeatedly writing 4 lines without stopping.
3. **Missing the target.** In 39 episodes the first error was an off-target click. On `dialog_cookie_en` it clicked (428,416) three times, just as the old default did. On `files_rename_en` it double-clicked correctly but typed the recognized “To Do” instead of “todo” (ASR heard todo as “To Do.”). The filename did not change after Enter.

## 10. Observations on open cascade design questions

| Design choice | Observation during evaluation |
| --- | --- |
| Retranscribe the full utterance on every draft | ASR took 41–42 ms at the median, 98–115 ms at p90, and at most 201 ms (utterances of 1–6 s). No noticeable latency problem; longer utterances were not tested. |
| Treat a reflex match as the end of the turn | The reflex layer never fired in 540 task completion episodes (no entire request matched the rule table). **This evaluation did not exercise the reflex layer** and cannot establish whether it works properly. |
| Even a cough interrupts a committed stream | The suite had no cough cases, so this went untested. Invalidations due to resumed speech after a pause were rare in task completion (9–16 invalidations/cancellations in total: 9 for the Qwen3.8 cascade, 16 for the Omni cascade). We saw no failures caused by them. |
| No stopping policy (`--stop`) wired into the cascade | **This caused visible problems**: the Omni cascade kept going after finishing (20 or more commands in 63/270 episodes, 13/24 on stopping when done). The Qwen3.8 cascade was barely affected because the model replies none on its own (11/270, 24/24 on stopping when done). |

## 11. Progress toward milestone G1

| Goal | Requirement | Old default | Qwen3.8 cascade | Omni cascade |
| --- | --- | --- | --- | --- |
| Reaction time | Mean ≤ 1000 ms | Met (538) | Met (562) | Met (548) |
| Task completion | ≥ the existing 68% | Not met (49%) | Met by the point estimate (71% [65%, 76%]; the interval includes 68%, so the result is indistinguishable from 68%) | Not met (50%) |
| Full-duplex behavior | ≥ 70% on each of six items | Not met (① 62%, unstable on reruns; ② 0; ③ 33%) | Not met (② 0; ⑥ 40%; ⑤ 75% barely passed) | Not met (② 0; ④ 54%; ⑥ 53%) |

- The “existing 68%” task completion figure came from an earlier set of 16 task types. This suite has 45 and is harder. The two results are not directly comparable. The old default scored 49% on the new suite.
- Reaction time G2 (≤ 500 ms): no group met the mean target at the default settings (538–562; the medians of 492–495 were borderline). At low overhead, the old default met it with a mean of 333 and a median of 292, but low overhead hurt S3 (section 7).
- Full-duplex item ②, self-correction, scores 0 by design (section 4). If it remains a requirement, S3 can never meet G1. A decision is needed.

## 12. Limitations

- Whole-utterance ASR accuracy is an approximation. We compared the text from each episode’s first recognition step against the original utterance, ignoring punctuation and case.
- All speech was synthesized by Piper, not recorded from people. The 73% ASR accuracy is for synthetic speech; accuracy on human speech could be higher or lower. The bystander used the same voice at a lower pitch and volume, with no overlapping speech.
- All 3 repetitions of a task used the same speech clip, so the samples are not independent. The same applies to replay cases. Confidence intervals are optimistic. Large differences between groups (71% vs. 49%) still hold, but small ones (49% vs. 50%) are indistinguishable.
- The reaction time test used one target appearance and showed only one target at a time. At the default settings the loop cadence locked in the results, masking model differences.
- We did not run S2 at low overhead or test the two factors separately.
- The three closed-loop full-duplex items had very small samples (6 to 24 episodes). The p-values in the patience comparison are directional only.
- The old default’s first result on ① was unstable. The cause remains unconfirmed.
- We measured both GPU memory and latency on a single dedicated card. We did not test multiple users sharing a card.
- The remote run used `0bc110c`. We did not recheck whether the remote directory matched the commit byte for byte (unconfirmed). The worker options for the low-overhead closed-loop items came from `54f01d3`.
- One low-overhead Omni cascade closed-loop item was missing 1 episode from the log (one repetition of todo_check2_en). The cause remains unconfirmed.

## 13. Recommended next steps

1. **Make the Qwen3.8 cascade (MTP) the main approach.** It clearly led on S2 and stopping when done, and used 25 GB less GPU memory.
2. **Address ASR word errors:** Options include a stronger ASR model, hotwords or a task vocabulary, or providing the executor with both audio and text (undecided). First check with human speech whether synthetic speech exaggerates the error rate.
3. **Reduce latency:** The Qwen3.8 cascade took 606 ms from speech end to command and scored 6/15 on rapid screen changes. Options: shorten silence confirmation (193 ms), use `--exec-lines 1`, use smaller screenshots, or stream ASR during drafting.
4. **Leave the low-overhead configuration alone for now.** First isolate the effects of the 0.1 s engine unit and the shorter wait, then rerun the full S2 and S3 suites.
5. **Add dragging to the prompt** (all three groups scored 0/12). For multi-step tasks, add “Close any banner that blocks the target first,” “Scroll first if the target is offscreen,” and “Wait first when the task calls for it.” Add the same instructions to all three groups, then compare again.
6. **Add more varied speech to S2** (multiple voices and speaking rates) to increase the number of independent samples.
7. **Decide how ②, self-correction, fits into G1.**
8. Record the Omni cascade’s failure to stop. The cascade backend needs a stopping policy wired in only if Omni is to be used as the executor.

## 14. Machine time and reproduction

- lab-gpu-a: gpu-lab 07:43–08:28 (45 minutes); eval1 powered on at 09:07:51Z and off at 12:56Z, about 3 hours 48 minutes. Until 11:50 the previous subagent’s pipeline ran (old default, Omni cascade, initial patience comparison, S4, and the bulk of the Qwen3.8 cascade run). From 11:50 to 12:56 I took over to finish the Qwen3.8 cascade, rerun the patience comparison on the same service instance, and run the low-overhead closed-loop items. Total for both periods: about 4 hours 33 minutes. GPU samples showed no continuous idle period of 4 minutes or more. No other machines were started.
- Raw data and scripts: `~/workspace/gpu-lab/eval1/` (`remote/res/` for results, `remote/logs/` for run logs, `remote/*.sh` for run scripts, `scripts/` for analysis scripts, `machine_time.log` for start and stop times).
- Reproduction: use `server/tools/gpulab/` to start the services. For run commands, see `remote/phase_ac.sh`, `phase_b.sh`, `phase_d.sh`, `phase_e.sh`, and `s4.sh`.
