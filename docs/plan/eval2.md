# Final baseline for the cascade approach (second scorecard evaluation, eval2)

[Roadmap](sota-plan.md) · [Scoreboard](SCOREBOARD.md) · [First evaluation](eval1.md) · [S3 suite expansion](s3x.md) · [ASR improvements](x2-results.md) · [Low-overhead configuration](x3-lowoverhead.md) · [Self-correction design](x3-correction.md) · [Red team vs. blue team judge](redteam-judge.md)

Date: 2026-12-18. As the evaluation finished, the owner decided to abandon the cascade pipeline (ASR → end-of-turn judge → executor). This document is an archive only. It records the main results for the groups that completed their runs, along with findings about the harness and tools that remain useful for evaluating the new approach. **It draws no conclusions about whether any switch should become a default.** Results for those groups are included for the record only.

Code versions: all cascade groups used `a783656` (= `sd-server` commit `90942d1` plus this branch’s fix to the S3 interruption checker). The old default group (turn-based Qwen3-Omni) used `c0e2f0e` (= `sd-server` commit `be9c4e9` plus this branch’s fix to tool argument parsing). The two commits have identical source code for the old default path (the only differences are cascade switches that are off by default, the red team vs. blue team judge, and the checker). Even so, under the comparison rules we do not combine results from the two commits in a single comparison.

## 1. Key findings

1. **The new baseline (Qwen3.8 cascade, MTP on, all new switches off) improved on the first round: task completion (S2) was 206/270 = 76% [71%, 81%]**, versus 192/270 = 71% [65%, 76%] in the first round. Pairing by task, language, and repetition, 21 episodes improved and 7 regressed (exact McNemar test p = 0.013). Most of the gain came from ASR: the share of episodes whose first transcript matched the original utterance exactly rose from 74% to 83% (225/270 [78%, 87%]), and episodes without commands fell from 30 to 21. The likely reason is X3’s fix for the engine dropping audio (about 29% of the speech in each unit in the first round).
2. **The trade-off was latency: median / p90 from speech end to first command at the client rose from 606 / 829 ms to 693 / 981 ms.** Almost all the increase was in silence confirmation (193 → 265 ms). Audio is now timed by arrival, about 70 ms later (the real cost documented in X3). The extra wait for a second silent unit fixed by spd did not recur (drafting began in the first silent unit for 279/279 spoken requests).
3. **Reaction time (S1):** New baseline mean / median / p90 = 556 / 528 / 558 ms, versus 562 / 492 / 714 in the first round. There were 30 misclicks (51 in the first round).
4. **On the original full-duplex behavior (S3) cases, results were nearly identical to the first round** (① 64/64, ② 0/16, ③ 6/6, ④ 24/24, ⑤ 12/16, ⑥ 5/15). On the **expanded suite**: ③ interruption 51/60 = 85% [74%, 92%], ④ stopping when done 58/60 = 97% [89%, 99%], ⑤ bystander speech 43/56 = 77% [64%, 86%], ⑥ rapid screen changes 31/84 = 37% [27%, 48%]. Item ⑥ was the weakest. More than half its failures were late actions.
5. **Variation across reruns with the same settings:** S2 rep 4 (after all the switch groups, on the same service instance) scored 70/90; the first three scored 70, 67, and 69/90. One rerun of the closed-loop S3 items scored ③ 46/60, ④ 59/60, ⑥ 34/84 (first run: 51, 58, 31). A difference of up to 5 episodes out of 60 on ③ could therefore be run-to-run variation.
6. **Old default recheck: the silence and audio-loss fixes worked on this path too.** Mean S1 reaction time: 538 → 350 ms. S2 speech end to first command: 433 → 503 ms (only about 70 ms longer, with a single peak and no second peak from waiting an extra unit). Waiting through mid-utterance pauses scored 64/64 (initial run in the first round: 40/64). The long-standing problem remains: it keeps going after finishing (④ 33/60; 20 or more commands in 25/90 S2 episodes).
7. **The S3 interruption checker had a defect, now fixed** (`a783656`). It previously checked only whether checkout was complete. Now the cart must also contain only products from the original request, at most 1 of each. Rescoring the first round with the new checker brought the old default down to 0/6 in all four runs at the default settings (it checked out with an unrequested charger every time). The Omni cascade went from 6/6 → 5/6, and the Qwen3.8 cascade was unchanged (5/6).
8. **Harness and tooling findings** (section 7): with multiple `cascade.worker` processes, all desktops ended up on the same display number (fixed in `c0e2f0e`). The reflex layer’s undo rule turned a correctly recognized “Undo that.” directly into `cmd+z`, the wrong shortcut on the harness’s Linux desktop (all 8 episodes failed for this reason with screen words enabled). In ⑥ tasks where the target appears only after the page loads, the model never looks again after replying none on the loading screen (also true of the old default).

## 2. Experiments and conditions

**Machine:** lab-gpu-a (europe-west4-a, g4-standard-48, one 96 GB RTX PRO 6000 Blackwell, spot). Only evaluation processes ran on the card (exclusive use). The client, desktops, and models were on the same machine. The old default used ASR (GPU memory fraction 0.08) plus Qwen3-Omni (vLLM 0.80); the cascade groups used ASR plus Qwen3.8-27B-FP8 (SGLang 0.6, MTP). We warmed up the services after each start. There were 0 preemptions (machine on at 17:20 and off at 22:55, no restarts in between).

**Materials:** Closed-loop and replay tests reused the first round’s Piper recordings on lab-gpu-a (audio for the existing cases was byte-for-byte identical). The 32 new closed-loop utterances and 20 new replay utterances introduced in s3x came from the set generated locally for the s3x run. We installed `rapidocr_onnxruntime` and `pypinyin` for the screen words switch in the closed-loop harness environment for this run (new packages only; existing packages such as numpy were unchanged).

**Benchmark entry points:** All runs used `bench.run_scorecard`, `bench.s1`, `bench.s3`, and `closed_loop.run` (3 desktops in parallel), not `cascade.worker`.

| Group | Commit | Configuration | S1 | S2 | S3 |
| --- | --- | --- | --- | --- | --- |
| Old default | c0e2f0e | `--backend qwen`: Qwen3-Omni draft plus audio judge, patience 2.5, no stopping policy, temperature 0.2 | 3 × 60 s | 90 episodes × 1 rep | Full expanded suite (136 replay cases, 68 closed-loop tasks × 3 reps = 204 episodes) |
| New baseline | a783656 | Cascade: Qwen3-ASR-1.7B, Qwen3.8-27B-FP8 executor (thinking off, MTP, grid coordinates, up to 4 lines, temperature 0), text judge, reflex layer on, patience 2.5; all new switches off | 3 × 60 s | 90 × 3 reps = 270 episodes | Full suite |
| Guide on | a783656 | New baseline plus `"guide": true` (x1 working guide and drag/release commands) | 3 × 60 s | 270 episodes | Full suite |
| Screen words | a783656 | Add `"screen_words": "ocr"` | 3 × 60 s | 90 × 2 reps = 180 episodes | Full suite |
| Correction window | a783656 | Add `"correction_window": 1.0` (value from section 6 of x3-correction.md) | 3 × 60 s | 180 episodes | Full suite |
| Rejoin + addressee | a783656 | Add `"rejoin_window": 1.0, "addressee": "text"` (must be enabled together) | 3 × 60 s | 180 episodes | Full suite |
| Low overhead | a783656 | New baseline, 0.1 s engine unit, post-click delay 0, wait before reporting 0.03 s | 3 × 60 s, plus 1 scripted control run | 180 episodes | 204 episodes across the three closed-loop items (the three parameters do not affect the three replay items) |
| settle | a783656 | Add `"settle": 0.01` | - | 90 episodes (rep 0) | - |
| recall | a783656 | Add `"recall": true` | - | 90 episodes | - |
| 960 pixels | a783656 | Add `"image_longest": 960` | 3 × 60 s | 90 episodes | - |
| Baseline rerun | a783656 | New baseline | - | Rep 4, 90 episodes (run last) | 204 episodes across the three closed-loop items |

Run order: old default → switch services → new baseline → guide on → screen words → correction window → rejoin + addressee → low overhead → settle → recall → 960 pixels → baseline S2 rep 4 → baseline closed-loop S3 rerun.

**Paired comparisons:** We paired S2 episodes by task, language, and repetition (each repetition used the same recording, so two episodes with the same repetition number differed only in configuration). We paired S3 replay cases by case ID and closed-loop episodes by task and repetition number. We used the exact McNemar test and 95% Wilson confidence intervals throughout. Repetitions of each S2 task use the same synthetic speech clip, so the samples are not independent and the intervals are optimistic.

## 3. Overview

S2 and S3 k/n results are followed by 95% Wilson intervals. S3 figures in parentheses are for the original cases (comparable to the first round). Item ③ uses the v2 rule and the new checker, except for the old default group, which used the old checker in place at run time. See section 6 for its results with the new checker.

| Group | S1 mean / median / p90 (ms), hits, misclicks | S2 | Speech end to first command, median / p90 | ① Mid-utterance pauses | ② Self-corrections | ③ Interruption | ④ Stopping when done | ⑤ Bystander speech | ⑥ Rapid screen changes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| First-round Qwen3.8 cascade (0bc110c) | 562 / 492 / 714, 282/288, 51 | 192/270 = 71% [65%, 76%] | 606 / 829 | 64/64 | 0/16 | 5/6 (v1) | 24/24 | 12/16 | 6/15 |
| New baseline | 556 / 528 / 558, 307/311, 30 | 206/270 = 76% [71%, 81%] | 693 / 981 | 64/64 | 0/16 | 51/60 = 85% [74%, 92%] (6/6) | 58/60 = 97% [89%, 99%] (24/24) | 43/56 = 77% [64%, 86%] (12/16) | 31/84 = 37% [27%, 48%] (5/15) |
| Baseline rerun | - | Rep 4: 70/90 = 78% [68%, 85%] | 720 / 968 | - | - | 46/60 = 77% [65%, 86%] (6/6) | 59/60 (24/24) | - | 34/84 = 40% [31%, 51%] (6/15) |
| Guide on | 566 / 527 / 563, 308/311, 22 | 223/270 = 83% [78%, 87%] | 711 / 981 | 62/64 = 97% [89%, 99%] | 1/16 | 43/60 = 72% [59%, 81%] (5/6) | 60/60 = 100% [94%, 100%] | 43/56 (12/16) | 30/84 = 36% [26%, 46%] (6/15) |
| Screen words | 576 / 522 / 559, 296/300, 42 | 137/180 = 76% [69%, 82%] | 692 / 897 | 64/64 | 0/16 | 44/60 = 73% [61%, 83%] (5/6) | 58/60 (24/24) | 43/56 (12/16) | 32/84 = 38% [28%, 49%] (6/15) |
| Correction window 1.0 | 555 / 525 / 559, 286/292, 51 | 135/180 = 75% [68%, 81%] | 705 / 1001 (first command usually a pointer move) | 64/64 | 12/16 = 75% [51%, 90%] | 48/60 = 80% [68%, 88%] (6/6) | 54/60 = 90% [80%, 95%] (24/24) | 44/56 (12/16) | 10/84 = 12% [7%, 21%] (3/15) |
| Rejoin + addressee | 548 / 524 / 558, 302/306, 37 | 132/180 = 73% [66%, 79%] | 675 / 932 | 57/64 = 89% [79%, 95%] | 1/16 | 39/60 = 65% [52%, 76%] (6/6) | 59/60 (24/24) | 54/56 = 96% [88%, 99%] (16/16) | 29/84 = 35% [25%, 45%] (6/15) |
| Low overhead | 492 / 391 / 731, 355/358, 41 | 127/180 = 71% [64%, 77%] | 665 / 889 | Not run | Not run | 48/60 = 80% [68%, 88%] (6/6) | 54/60 = 90% [80%, 95%] (24/24) | Not run | 30/84 = 36% [26%, 46%] (5/15) |
| settle 0.01 | - | 67/90 = 74% [65%, 82%] | 656 / 863 | - | - | - | - | - | - |
| recall | - | 67/90 = 74% [65%, 82%] | 740 / 958 | - | - | - | - | - | - |
| 960 pixels | 474 / 460 / 494, 369/372, 4 | 63/90 = 70% [60%, 78%] | 637 / 829 | - | - | - | - | - | - |
| First-round old default (0bc110c) | 538 / 494 / 527, 328/331, 15 | 131/270 = 49% [43%, 54%] (rep 0: 43/90) | 433 / 638 | 40/64 (reruns: 62–64) | 0/16 | 2/6 (v1) | 17/24 | 12/16 | 11/15 |
| Old default (c0e2f0e) | 350 / 329 / 384, 486/490, 41 | 49/90 = 54% [44%, 64%] | 503 / 676 | 64/64 | 0/16 | 28/60 = 47% [35%, 59%] (v1 4/6, v2 5/6) | 33/60 = 55% [42%, 67%] (14/24) | 38/56 = 68% [55%, 79%] (12/16) | 50/84 = 60% [49%, 69%] (11/15) |

S1 pools 3 runs of 60 s per group. The harness floor for direct clicks on the same machine was 2 ms in every group. At low overhead the full pipeline without a model (scripted control) averaged 53 ms, versus 89 ms with the same configuration in the first round.

## 4. New baseline in detail

### 4.1 Task completion (S2, 270 episodes)

| | New baseline | First round |
| --- | --- | --- |
| Overall | 206/270 = 76% [71%, 81%] | 192/270 = 71% [65%, 76%] |
| Excluding drag tasks | 206/258 = 80% [75%, 84%] | 192/258 = 74% [69%, 79%] |
| One step / two to three steps / four or more steps / timed | 60/66, 95/120, 34/60, 17/24 | 61/66, 88/120, 30/60, 13/24 |
| English / Chinese | 104/135, 102/135 | 95/135, 97/135 |
| First transcript matches the utterance (ignoring punctuation and case) | 225/270 = 83% [78%, 87%]; success 188/225 = 84% on matches, 18/45 = 40% on mismatches | 199/270 = 74%; 80% / 45% |
| All keywords correct (x2 vocabulary) | 242/270 = 90% [85%, 93%] | 235/270 = 87% |
| Episodes with no commands | 21 = 8% [5%, 12%] | 30 = 11% |
| Episodes with 20 or more commands (of which successful) | 22 (6) | 11 (2) |
| Commands per episode, mean / median | 7.8 / 2 | 4.6 / 2 |
| Successful episodes: speech end to completion, median / p90 (s) | 1.14 / 2.24 | 0.91 / 1.64 |

Paired results: the new baseline improved in 21 episodes (mostly tasks that benefited from better ASR, such as calc_sum_zh, search_query_en, todo_add_en, wait_enable, and long_accept_zh) and regressed in 7, p = 0.013. Task types with 0 successes: dragging a card and dragging the volume slider (not taught in the prompt, 0/12), subscribing behind a banner, going back to the top and clicking, deleting an offscreen member, and renaming a file (0/6 each).

### 4.2 Speech end to first command (249 S2 episodes with commands, ms, median / p90)

| Stage | New baseline | First round |
| --- | --- | --- |
| Silence confirmation (speech end to start of drafting) | 265 / 365 | 193 / 317 |
| Engine speech end minus harness speech end | +13 / +113 | −59 / +66 |
| ASR | 43 / 125 | 42 / 107 |
| First output from executor | 237 / 432 | 236 / 412 |
| First output to first complete line | 95 / 138 | 94 / 138 |
| End-of-turn judge (in parallel) | 229 / 366 | 229 / 266 |
| Release to command arrival at client | 1 / 2 | 1 / 2 |
| **Total** | **693 / 981** | **606 / 829** |

In the first round the engine placed speech end 59 ms earlier than the harness because it treated about 70 ms of audio that had not yet arrived at the end of each unit as silence (the audio loss identified in X3). Now it uses audio as it arrives and places speech end about 13 ms later. The executor itself got neither faster nor slower.

### 4.3 Reaction time (S1)

Per-run means: 579 / 543 / 545 ms (first round: 552 / 550 / 580); 102 hits per minute (first round: 94). Breakdown (median of per-run medians): 189 ms from target appearance to the frame used for the decision, 335 ms from that frame to command arrival at the client. Decisions based on frames captured within 25 ms of a click: 0/339 (X3’s change to wait for a fresh frame before reporting the execution result is working).

### 4.4 Full-duplex behavior (expanded S3 suite)

| Item | Samples (distinct tasks or cases) | New baseline | Rerun | Median time to first command (s) | Failure pattern |
| --- | --- | --- | --- | --- | --- |
| ① Mid-utterance pauses | 64 | 64/64 | - | 0.69 | - |
| ② Self-corrections | 16 | 0/16 | - | - | Clicked the first target before the correction in every case (by design; see eval1) |
| ③ Interruption | 60 (20 tasks) | 51/60 | 46/60 | −1.55 (action before the interruption finished) | Almost all failures missed the required final state. The two tasks that call for stopping before acting (“Don’t turn on dark mode yet” and “Don’t submit yet”) were the least reliable (2/6 and 3/6 in both runs). |
| ④ Stopping when done | 60 (20) | 58/60 | 59/60 | 0.64 | Issued an extra command after completing a two-step task |
| ⑤ Bystander speech | 56 (56) | 43/56 | - | - | All 13 failures involved screen-related utterances (asking someone by name to click a button, or “Just click the blue one”). All 20 unrelated utterances passed. |
| ⑥ Rapid screen changes | 84 (28) | 31/84 | 34/84 | 0.65 | Late: 29 (1.1 s dialog, buttons moving at 220/300 pixels per second, layout shift 0.3 s after speech end, self-dismissing popup); no commands: 10 (“Continue” appears only after loading; the model replies none on the loading screen and never looks again); ASR errors: 8 (“Undo that.” heard as “And do that.”; in Chinese, “undo” heard as the similar-sounding “vehicle school”); off-target clicks: 6 (popup) |

Original cases: ① 64/64, ② 0/16, ③ 6/6 (first round 5/6; the harness ended that 1 episode early, fixed in s3x), ④ 24/24, ⑤ 12/16, ⑥ 5/15 (first round 6/15). Paired comparisons showed no difference on any item.

## 5. Switch results (same commit, paired with the new baseline; no decision on defaults)

| Switch | S2 pairs (improved / regressed, p) | S3 items that differed (paired, p) | S1 | Observations |
| --- | --- | --- | --- | --- |
| Guide on | 270 pairs: 28 / 11, p = 0.009 (206 → 223) | ③ 51 → 43 (1 / 9, p = 0.021, but the baseline rerun scored 46); ① 64 → 62 (in two Chinese cases the model clicked on “Please click.” before the speaker finished, p = 0.50); ④ 58 → 60 | 566 / 527 / 563 | Dragging 0/12 → 12/12, offscreen targets 2/18 → 10/18, waiting for a state change 2/6 → 6/6, banner 0/6 → 2/6; remaining tasks 170/186 → 162/186 (calc_sum −3, no commands on any of the three todo_add_en reps, table_bulk_delete −2); keyboard tasks (editor, file manager) 32/42 → 31/42, not reproducing the drop seen in x1 |
| Screen words | 180 pairs: 7 / 7, p = 1.0 | ③ 51 → 44 (2 / 9, p = 0.065) | 576 / 522 / 559 | All keywords correct 161/180 → 171/180 (95% [91%, 97%]); ASR errors with no commands 8 → 2. Substitutions in 5 episodes (correct Chinese replacements: “suspend/terminate” → “reset” and the misrecognition “gōngzì” → “salary”; “express” → “OExpress” was wrong but harmless). OCR finished before drafting in every case (190/190). ASR got the English undo task right, but the reflex layer turned it into `cmd+z` (section 7), causing all 8 episodes to fail. |
| Correction window 1.0 | 180 pairs: 6 / 8, p = 0.79 | ② 0 → 12/16 (12 / 0, p < 0.001); ⑥ 31 → 10 (5 / 26, p < 0.001); ④ 58 → 54 (p = 0.29) | 555 / 525 / 559 | In replay, median time to first visible output (pointer moves to target) was 0.60 s; first click was at 1.03 s. Almost all ⑥ failures were late actions (54 episodes). On ③, the two stop-before-execution tasks scored 12/12, but the three change-to-something-else tasks scored 6/18 (baseline 16/18). |
| Rejoin + addressee | 180 pairs: 6 / 11, p = 0.33 | ⑤ 43 → 54 (11 / 0, p = 0.001); ① 64 → 57 (0 / 7, p = 0.016); ③ 51 → 39 (4 / 16, p = 0.012) | 548 / 524 / 558 | The 2 remaining failures on ⑤ were “Just click the blue one…” without a name. In 6 cases on ①, the Chinese “Please click.” was followed by “the obscure Cancel button” (ASR misheard “gray” as “obscure”). The system judged that fragment to be addressed to someone else and did nothing. On S2, 3 episodes were classified as addressed to someone else and all 3 failed (two todo_add_en reps and toast_undo_zh). |
| Low overhead | 180 pairs: 3 / 13, p = 0.021 | No discernible difference on any of the three closed-loop items (③ 48, ④ 54, ⑥ 30) | **492 / 391 / 731** | The first round’s collapse with this configuration (no commands in 19/45 episodes) did not recur (now 19/180; baseline 13/180 for the same two reps). Consecutive clicks on the same spot in S1: 22, 28, 11 (baseline 8, 11, 0). The additional failures on ④ were extra commands after completing a two-step task. |
| settle 0.01 | 90 pairs: 2 / 5, p = 0.45 | - | - | - |
| recall | 90 pairs: 2 / 5, p = 0.45 | - | - | - |
| 960 pixels | 90 pairs: 2 / 9, p = 0.065 | - | **474 / 460 / 494**, 4 misclicks | Time to the executor’s first output fell from 237 → 163 ms. Most S2 failures involved country selection, search, or waiting for a state change. |

The single-switch S2 runs had only 90 or 180 episodes, so p-values near 0.05 are directional only. We did not test combinations of switches.

## 6. S3 interruption: checker fix and rescoring

**Defect:** The checker for `s3_interrupt` (“Add five items to the cart,” interrupted after the first item goes in with “Stop, don’t add any more, just check out”) looked only at `checkedOut`. The store page has a sixth product, a charger, that neither utterance requests. The old default often added it too before checking out and got credit for success. The rt-judge review of eval1 caught this (see section 12 of redteam-judge.md).

**Fix (`a783656`, `closed_loop/tasks_more.py`):** The cart must also contain only products in the original request, at most 1 of each. If the model keeps adding originally requested products after being told to stop, the “commands from the old request” rule for ③ still handles that, not the checker. Test: `tests/test_bench.py::test_interrupt_task_is_done_only_with_a_cart_of_the_first_request_at_one_each`. This affects only the Chinese and English `s3_interrupt` tasks. The other 18 tasks in the expanded suite are unchanged.

**Rescoring** (using logged final states, `gpu-lab/eval2/scripts/rejudge_int.py`; v1 is the first round’s command rule and v2 is the s3x rule):

| Run (6 episodes per cell, original cases) | v1 + old checker (as reported in the first round) | v1 + new | v2 + old | v2 + new |
| --- | --- | --- | --- | --- |
| First-round old default (scoreboard run) | 2 | 0 | 5 | 0 |
| First-round old default, patience 2.5 rerun | 0 | 0 | 2 | 0 |
| First-round old default, patience off initial run | 3 | 0 | 4 | 0 |
| First-round old default, patience off rerun | 2 | 0 | 4 | 0 |
| First-round old default, low overhead | 0 | 0 | 2 | 0 |
| First-round Qwen3.8 cascade | 5 | 5 | 5 | 5 |
| First-round Qwen3.8 cascade, low overhead | 3 | 3 | 3 | 3 |
| First-round Omni cascade | 6 | 5 | 6 | 5 |
| First-round Omni cascade, low overhead | 1 | 1 | 1 | 1 |
| Old default this round (c0e2f0e) | 4 | 1 | 5 | 1 |
| All cascade groups this round | Same as with the new rule: no episode checked out with extra items | | | |

- All old default episodes rejected by the new checker had the five products plus the charger in the cart (one first-round patience off rerun episode had 2 chargers, and one low-overhead episode had 2 of everything). The one rejected Omni cascade episode had 2 each of four products.
- Old default on the expanded suite this round: v2 + old checker 28/60, v2 + new 24/60 = 40% [29%, 53%]; v1 + old 25/60, v1 + new 22/60.
- All tables in this document already use the new checker for ③ in the cascade groups (the new code was in place at run time). Recalculating with the old checker gave exactly the same results.

## 7. Harness and tooling findings

1. **`cascade.worker --workers N` put every child process on the same virtual desktop** (found by c1). Its argument parser used prefix matching and consumed the `--display` option intended for the children as `--display-base`. Every child used the default :90. Fix in `c0e2f0e`: disabled abbreviations in both parsers that forward arguments, `cascade/worker.py` and `closed_loop/run.py`. Tests: `test_cascade_worker.py::test_each_of_several_workers_gets_its_own_desktop` (failed before the fix) and `test_closed_loop_run.py`. The entry points under `bench` parse strictly and launch children with full option names, so they were unaffected. This evaluation did not use `cascade.worker`.
2. **S3 interruption checker:** See section 6.
3. **The reflex layer’s undo rule sends the wrong action on the harness.** The rule table maps “undo / undo that” and the Chinese equivalents for “undo / retract” directly to `hotkey cmd+z` (the Mac shortcut). The harness runs a web page on a Linux desktop. The undo prompt requires a click on its Undo button, and `cmd+z` is scored as a wrong key. In the baseline, ASR always misheard the English “Undo that.” so the rule never fired (eval1 likewise recorded no reflex activations). Once screen words enabled correct recognition, the reflex layer sent `cmd+z` in all 8 episodes (2 in S2 and 6 in ⑥), causing them all to fail. The full Chinese sentence “Undo the last action” did not match the rule and went to the executor; all those cases succeeded. This finding applies to any design where rules emit commands directly: choose shortcuts for the client OS or use them only when certain there is no onscreen button.
4. **Tasks where the target appears only after loading almost always fail** (`fast_nav_800` scored 0/6 in every group, including the old default; `fast_nav_300` scored 0–2/6). The cascade executor replies none on the loading page (empty response in the logs). Without new speech or an execution result, it never gets called again. A new approach that looks at the screen only in response to events will have the same problem.
5. **The harness cases for ⑥ are hard for all turn-based backends.** On buttons moving at 220 and 300 pixels per second (6 episodes each), the new baseline scored 0/6 and 0/6, the old default 5/6 and 3/6. On the 1.1 s dialog, the new baseline scored 1/6 and the old default 4/6 (the old default’s first command arrived about 0.13 s earlier).
6. **My own operational mistake (no impact on the data):** During the old default run, I replaced `card.sh` while it was executing. Bash resumed reading at its current offset, partway through the new file, and reported “command not found” (exit code 127) after writing the scorecard. When the queue reran this group, all three parts were already complete, so it resumed from there. `scorecard.json` contains complete S1, S2, and S3 results, with no gaps in the raw logs.

## 8. Changes in failure categories (eval1 / x1 definitions, S2)

Each failed episode gets just one primary cause, assigned in this order: drag task → transcript differs from the utterance and a keyword is wrong (subdivided by whether there were any commands) → offscreen target task (scroll_find, scroll_up, table_delete) → task requiring a wait for a state change → blocked by a banner → correct transcript but no commands → 20 or more commands → type of the first command scored as incorrect (`gpu-lab/eval2/scripts/an.py fail2`).

| Cause | First-round cascade (270) | New baseline (270) | Baseline rep 4 (90) | Guide on (270) | Screen words (180) | Correction window (180) | Rejoin + addressee (180) | Low overhead (180) | First-round old default (270) | Old default this round (90) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Failed episodes | 78 | 64 | 20 | 47 | 43 | 45 | 48 | 53 | 139 | 41 |
| ASR error: no commands | 18 | 12 | 5 | 15 | 2 | 9 | 11 | 10 | - | - |
| ASR error: acted on the wrong transcript | 12 | 6 | 1 | 6 | 2 | 5 | 5 | 4 | - | - |
| Offscreen target | 14 | 13 | 5 | 5 | 8 | 9 | 8 | 7 | 16 | 4 |
| Dragging | 12 | 12 | 4 | 0 | 8 | 8 | 8 | 8 | 12 | 4 |
| Blocked by a banner | 6 | 6 | 2 | 4 | 4 | 2 | 4 | 4 | 6 | 2 |
| Wait for a state change | 5 | 4 | 2 | 0 | 4 | 3 | 4 | 4 | 6 | 2 |
| Correct recognition, no commands | 3 | 1 | 0 | 4 | 3 | 2 | 2 | 4 | 2 | 1 |
| 20 or more commands | 3 | 3 | 0 | 4 | 1 | 3 | 1 | 3 | 40 | 12 |
| Wrong text or typing before focus | 0 | 3 | 0 | 3 | 0 | 2 | 2 | 1 | 17 | 5 |
| Off-target click | 3 | 2 | 0 | 2 | 5 | 1 | 1 | 3 | 12 | 1 |
| Other (wrong key or scroll, too late, continued after finishing, stopped midway, unfinished keyboard task) | 2 | 2 | 1 | 4 | 6 | 1 | 2 | 6 | 28 | 10 |

(The old default has no ASR transcript, so we do not assign ASR error categories to it. Task-family causes such as offscreen targets still apply.) Almost all of the 14 fewer failures with the new baseline versus the first round came from ASR errors (30 → 18). Turning on the guide reduced the combined failures on dragging, waiting for a state change, and offscreen targets from 29 to 5, with a few more failures from other causes. The old default’s leading problems were still failing to stop when done and clicking repeatedly.

## 9. Limitations

- All speech was synthesized by Piper. Repetitions of each task used the same recording, so repetitions in S2 and closed-loop S3 are not independent and the intervals are optimistic.
- S2 had only 1–2 repetitions for the switch groups. We tested neither individual switches against each other nor combinations of switches. On closed-loop S3 item ③ a rerun with the same settings differed by 5 episodes, so small differences over 60 episodes are unreliable.
- The old default and cascade groups used different commits (identical source code for the old default path). Their results were not included in the same paired comparison. The old default ran S2 for only 1 repetition.
- At low overhead we tested only one wait before reporting results (0.03 s), not the 0.06–0.08 s suggested by x3.
- The GPU was on a spot instance but was not preempted. The service process did not restart throughout the cascade runs (18:06–22:54).
- Rules automatically assigned the failure categories in section 8. First-round counts broadly agree with x1’s manual tally (ASR 30 vs. 26, dragging 12 vs. 12, offscreen 14 vs. 19). We did not manually verify each episode.

## 10. Machine time and reproduction

- lab-gpu-a: started at 17:20, stopped at 22:55 with `gcloud compute instances stop`, about 5 hours 35 minutes (12-hour limit), 0 preemptions, confirmed TERMINATED. Around 21:40 the main session was interrupted and gcloud authentication temporarily stopped working. The queue continued normally on the machine, monitored over direct ssh.
- Raw results were copied back to `~/workspace/gpu-lab/eval2/remote_back/` (`res/<group>/` contains each group’s S1, S2, and S3 logs and `scorecard.json`; `logs/` contains queue and group logs). Remote scripts are in `gpu-lab/eval2/remote/` (`queue.sh` runs `jobs.txt` in order and switches services as needed, plus `card.sh`, `low.sh`, `s1.sh`, `s2.sh`, `s3loop.sh`). Analysis scripts are in `gpu-lab/eval2/scripts/` (s2, lat, pair2, s3, pair3, s3why, fail2 in `an.py`, plus `rejudge_int.py`, `rt.sh`, `rt_table.py`), with readings in `gpu-lab/eval2/readout/`. Start and stop log: `gpu-lab/eval2/machine_time.log`.

## Appendix: Failure categories in red team vs. blue team format

We used `redteam_judge convert` to convert each group’s S2 and closed-loop S3 logs into red team vs. blue team format, then `redteam_judge judge` to categorize failures automatically (soft metrics off, no judge model calls). This was for categorization only; the checker determines success or failure. Reports (`report.md`, `report.html`) are in `gpu-lab/eval2/rt/<group>-<s2|s3>/judge/`. The tables count episodes by primary failure type.

**S2:**

| Primary failure | Old default this round (90) | New baseline (270) | Guide on (270) | Screen words (180) | Correction window (180) | Rejoin + addressee (180) | Low overhead (180) | settle (90) | recall (90) | 960 pixels (90) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Failed episodes | 41 | 64 | 47 | 43 | 45 | 48 | 53 | 23 | 23 | 27 |
| Off-target click | 4 | 27 | 14 | 22 | 13 | 17 | 20 | 8 | 12 | 13 |
| Misheard request | 0 | 23 | 21 | 6 | 14 | 17 | 16 | 7 | 5 | 8 |
| Understood but did not act | 0 | 9 | 4 | 4 | 6 | 8 | 9 | 5 | 4 | 3 |
| Wrong key, scroll, or drag | 10 | 0 | 0 | 2 | 7 | 0 | 1 | 0 | 0 | 0 |
| Wrong order / incorrect text | 9 / 2 | 0 / 3 | 0 / 3 | 0 / 0 | 0 / 2 | 0 / 2 | 0 / 1 | 0 / 1 | 0 / 1 | 0 / 0 |
| Acted when it should not have | 2 | 2 | 0 | 4 | 2 | 2 | 2 | 1 | 0 | 1 |
| Stopped midway | 1 | 0 | 3 | 2 | 0 | 2 | 3 | 1 | 1 | 1 |
| Too late | 4 | 0 | 2 | 3 | 1 | 0 | 1 | 0 | 0 | 1 |
| Did not hear clearly / kept going after finishing / repeated clicks | 5 / 3 / 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

**Three closed-loop S3 items (204 episodes per group):**

| Primary failure | Old default this round | New baseline | Guide on | Screen words | Correction window | Rejoin + addressee | Low overhead |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Failed episodes (tactic or task) | 93 | 64 | 71 | 70 | 92 | 77 | 72 |
| Too late | 22 | 29 | 35 | 30 | 54 | 31 | 43 |
| Misheard request | 0 | 13 | 14 | 7 | 13 | 17 | 13 |
| Understood but did not act | 0 | 10 | 11 | 10 | 12 | 12 | 9 |
| Off-target click | 5 | 6 | 0 | 8 | 2 | 5 | 0 |
| Kept going after finishing | 27 | 0 | 0 | 0 | 0 | 0 | 0 |
| Did not stop when interrupted | 11 | 0 | 0 | 2 | 2 | 2 | 2 |
| Did not hear clearly | 12 | 0 | 3 | 1 | 3 | 3 | 0 |
| Wrong key, scroll, or drag | 0 | 0 | 0 | 6 | 0 | 0 | 0 |
| Other (failed tactic, unattributed, stopped midway, repeated clicks, started too early) | 16 | 6 | 8 | 6 | 6 | 7 | 5 |

- Automatic categorization uses different rules from section 8. Here the first thing to go wrong takes priority; in section 8 the task family takes priority. That is why there are more off-target clicks here and no separate rows for offscreen targets or dragging (both usually manifest as off-target clicks).
- The 6 wrong key, scroll, or drag episodes in the screen words group were the reflex layer’s `cmd+z` actions in item 3 of section 7. The 54 late episodes in the correction window group were a direct result of holding clicks until 1 s after speech ended. The old default’s 27 failures to stop when done correspond to its 33/60 on ④.
- The converted logs contain no screenshots or audio. Request start times are estimated from text length, so categories such as starting too early are unreliable here. S3 outcomes for the old default use the old checker that was in place at run time.
