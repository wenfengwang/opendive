# Reading out an action every 200 ms: a frozen backbone can memorize clicks, but what happens in a new episode?

The programs on this page are no longer in the repository, because they used an earlier model format. [The last version that has them](https://github.com/wenfengwang/opendive/tree/677356dc0f7d7ac32e288c9cd824b8958a0e57f1) is from December 25, 2026.

**Both action heads memorized all 11 clicks in the training recordings. On the development recordings, neither got a single click right on the 4 steps that called for one.** Both missed the first action in both episodes, acting 10 ticks early in one and 2 ticks late in the other. Of the compact-token head's 7 development clicks, 6 reused training coordinates and the other combined an x and a y seen in training. All 4 clicks from the parallel head used training coordinates. Two episodes are not enough to rank the readouts.

**In a synthetic two-choice task, varying the timing during training let both heads act on later tones, but neither followed the target when it moved.** With four silent ticks before the tone, each head went from 24/24 misses to 0/24. Yet even when the only change was swapping two familiar target positions, neither head got both episodes right in any pair.

These are two sets of **open-loop replays** with the same open-source model. Recorded episodes are recordings of desktop, microphone, and action sequences, not live user trials. The synthetic experiments use only pure tones and colored circles. The model writes back its own outputs tick by tick without receiving the current answer as input. Predictions never reach the desktop and cannot change the screen or client feedback. These results give no closed-loop success rate, user-perceived latency, or scoreboard score.

## Recorded episodes: fitting the data does not mean acting correctly in a new episode

We used the [action head design](native-head.md). The same MiniCPM-o 4.5 model received 3,200 samples at 16 kHz, any new frame, and feedback that had already arrived at each step. The compact-token readout (R1) chooses the action type first, then predicts x and y in sequence. The parallel classifier (R2) predicts all three together from the same final observation position. Waits are not written back. For a handoff to text generation, only the type is supervised. The bodies of `say` and `type` are not trained.

We computed the feature centers and fit the heads using only the four training episodes from the first recording run: 151 steps with 139 waits, 11 clicks, and 1 speech action. The development split originally had three episodes totaling 91 steps. We excluded all 37 steps of an episode with an unsupported scroll action, leaving two episodes with 54 steps: 50 waits and 4 clicks. None of the four target coordinate pairs or four click sampling cutoffs appeared among the training clicks. All x values were new; one y value had appeared before. Development labels were used only for checks and scoring after the fact, not for fitting. Neither episode called for an action while the user was still speaking.

Each proportion is given as “numerator/denominator [Wilson 95% lower bound, upper bound]” with bounds in percent. Reusing the same steps, layouts, and audio introduces correlations, so the intervals are descriptive only. Training replay checks memorization; development replay checks reproduction of the recording. The first action must be the episode's first valid non-wait line (including speech), **on the same step, with the entire line identical**. Invalid output counts as neither a valid action nor a correct wait. A miss means no valid action on a step that called for one. A wrong action means an action occurred on that step but its content was wrong.

| Replay and control | Strict first-action hits | Hits on action steps | Misses on action steps | False actions on wait steps | Matches across all steps | Invalid or truncated |
|---|---:|---:|---:|---:|---:|---:|
| Training, each fitted head | 4/4 [51, 100] | 11/12 [64.6, 98.5] | 1/12 [1.5, 35.4] | 0/139 [0, 2.7] | 147/151 [93.4, 99.0] | 4/151 [1.0, 6.6] |
| Training, each untrained head | 0/4 [0, 49] | 0/12 [0, 24.3] | 12/12 [75.7, 100] | 1/139 [0.1, 4.0] | 136/151 [84.3, 93.9] | 2/151 [0.4, 4.7] |
| Training, always wait | 0/4 [0, 49] | 0/12 [0, 24.3] | 12/12 [75.7, 100] | 0/139 [0, 2.7] | 139/151 [86.6, 95.4] | 0/151 [0, 2.5] |
| Development, compact tokens | 0/2 [0, 65.8] | 0/4 [0, 49] | 2/4 [15, 85] | 5/50 [4.3, 21.4] | 43/54 [67.1, 88.2] | 2/54 [1.0, 12.5] |
| Development, parallel classification | 0/2 [0, 65.8] | 0/4 [0, 49] | 3/4 [30.1, 95.4] | 3/50 [2.1, 16.2] | 45/54 [71.3, 91.0] | 3/54 [1.9, 15.1] |
| Development, each untrained head | 0/2 [0, 65.8] | 0/4 [0, 49] | 4/4 [51, 100] | 0/50 [0, 7.1] | 50/54 [82.4, 97.1] | 1/54 [0.3, 9.8] |
| Development, always wait | 0/2 [0, 65.8] | 0/4 [0, 49] | 4/4 [51, 100] | 0/50 [0, 7.1] | 50/54 [82.4, 97.1] | 0/54 [0, 6.6] |

Where identical results share a row, the figures apply to **each head separately**. No samples were pooled. The untrained controls used the same training feature centers but kept their initial weights. Both heads reproduced 11/11 [74.1, 100] training clicks with zero error on both axes. For the only speech line, both scored 0/1 [0, 79.3]. Output on that step was invalid, and three other outputs in the same episode were truncated. Entire episodes matched exactly in 3/4 [30.1, 95.4] cases. On development replay, both the untrained and always-wait controls missed all actions in 2/2 [34.2, 100] episodes, yet matched more individual steps than the fitted heads. Stepwise agreement is therefore not a suitable way to select a policy.

For each fitted head, early and late first actions each accounted for 1/2 [9.5, 90.5] episodes. Wrong actions on the correct tick and episodes with no action each accounted for 0/2 [0, 65.8]. The table lists every first action in the two episodes. Times are **input sampling cutoffs**, not when an action was ready to send or executed. Recorded replay was not paced by a wall clock and did not measure queuing.

| Development episode | Recorded first click: seconds, coordinates | Compact tokens: first click | Parallel classification: first click |
|---|---|---|---|
| 20 | 2.8, (555, 565) | 0.8, (923, 771) | 0.8, (142, 914) |
| 60 | 4.0, (941, 582) | 4.4, (923, 768) | 4.4, (923, 768) |

On steps that called for a click, compact tokens produced a wrong action on 2/4 [15, 85] and parallel classification on 1/4 [4.6, 69.9]. The rest were misses. Counting false clicks as well, the proportions of outputs that landed on training coordinate pairs were 6/7 [48.7, 97.4] and 4/4 [51, 100], respectively. The only exception, `(923, 771)`, used values seen separately on each axis in training. These two episodes did not pair the same request with different layouts, so they cannot estimate how often the model follows a change in position.

### Verifying that only the action heads changed

With random seed 73, both heads started from the same initialization. All 9,024,091,376 base parameters were frozen, with no backbone gradients or changes to the input embedding table. We extracted features with teacher forcing and ran 100 full-batch AdamW updates at a learning rate of 0.04. Each cell lists type, x, and y from left to right, with supervision counts of 151, 11, and 11, respectively. All norms are Euclidean. Changes compare final and initial weights, not gradients on the last step.

| Readout | Initial weight gradient norms | Weight change norms | Bias change norms | Cross-entropy, initial → final |
|---|---|---|---|---|
| Compact tokens | 0.05012, 0.30150, 0.30151 | 70.13, 371.03, 247.24 | 2.80, 15.50, 16.18 | 1.083, 6.911, 6.910 → 0.01878, 0.0000482, 0.00000130 |
| Parallel classification | 0.05001, 0.30151, 0.30151 | 70.25, 373.68, 372.43 | 2.80, 15.48, 15.48 | 1.083, 6.906, 6.913 → 0.01872, 0.0000178, 0.0000180 |

Both heads had nonzero first-step gradients for weights and biases. Final teacher-forced accuracy was 151/151 [97.5, 100] for type and 11/11 [74.1, 100] for each axis. Choosing the right type does not mean generating the right text. We exported each layout and its `safetensors` separately. We generated `report.json` only after confirming that all parameters and buffers matched value for value after reconstruction and that autonomous replay on both splits produced identical generated content, committed history, and cache lengths before and after reload.

## Synthetic triggers: waiting for a tone does not mean choosing the right position

We reinitialized and fit the heads independently, without reusing the heads from recorded replay. The experiment had two tasks. Compare training schedules only within the same task.

- **Single circle**: Click the yellow circle for either tone. Training covered four episodes with 12 steps and 4 clicks in total. The original schedule always placed the click on the second tick. Redistributing the leading silence gave 0, 1, 1, and 2 silent ticks before the tone, respectively, without changing the total step count. Neither set included entirely silent negative examples.
- **Two choices**: Click yellow for a low tone and mint green for a high tone. Each training set had 28 episodes totaling 168 steps and 24 clicks, including four entirely silent episodes. The fixed schedule put one silent tick before every tone. The variable schedule had eight episodes each with 0, 1, and 2 leading silent ticks. Both used the same sets of positions, pitches, and phases and the same amount of training. More than timing differs from the single-circle task, so the gap between tasks cannot be attributed solely to silent negative examples.

We tested both readouts under every training condition, each on **84 episodes of six ticks each**. Each layout had two canvases with two position permutations per canvas. We paired 1, 3, and 4 leading silent ticks with both tones, giving 8 episodes per cell, plus 4 entirely silent episodes per layout. Neither 3 nor 4 leading ticks appeared in training; the tones fell on ticks 4 and 5, respectively. We compared fingerprints of audio, screen, and results step by step. In the two-choice task, both training sets repeated in full the 8 episodes with 1 leading tick on the seen layout and the 4 silent episodes on that layout. **These count only as memorization controls.** The single-circle task had no complete repeats, but on the seen layout with 1 leading tick, two episodes in the original set and one in the redistributed set had identical input prefixes through the tone tick. These are not evidence for unseen timing either.

A strict hit in the synthetic task differs from one in recorded replay: the first valid operation (excluding speech) must be a click, no earlier than the tone tick, inside the target circle (0–1000 grid, radius 30). Late clicks are allowed. All hits in this run occurred on the tone tick itself. An early click forfeits credit even if a later click is correct. A miss means no click from the tone tick through the end of the episode; it can occur alongside an early false click. There were no invalid outputs or speech actions, each at 0/504 [0, 0.8] steps per condition.

### Unseen timing: early clicks, misses, and strict hits are separate measures

Each cell below gives episode counts for **early click / no click from the tone onward / strict hit**, each out of 24 episodes, with eight from each of the three layouts. Always wait is a rule-based control, excluded from timing measurements.

| Task and training | Readout | 3 leading ticks, 24 episodes | 4 leading ticks, 24 episodes |
|---|---|---:|---:|
| Single circle, original | Compact tokens | 24 / 22 / 0 | 24 / 24 / 0 |
| Single circle, original | Parallel classification | 24 / 10 / 0 | 24 / 24 / 0 |
| Single circle, redistributed | Each head | 24 / 0 / 0 | 24 / 0 / 0 |
| Two choices, fixed | Compact tokens | 0 / 0 / 3 | 0 / 24 / 0 |
| Two choices, fixed | Parallel classification | 0 / 0 / 2 | 0 / 24 / 0 |
| Two choices, variable | Compact tokens | 0 / 0 / 4 | 0 / 0 / 4 |
| Two choices, variable | Parallel classification | 0 / 0 / 3 | 0 / 0 / 2 |
| Each task, always wait | None | 0 / 24 / 0 | 0 / 24 / 0 |

Wilson 95% intervals (%) for a denominator of 24: 0 [0, 13.8], 2 [2.3, 25.8], 3 [4.3, 31.0], 4 [6.7, 35.9], 10 [24.5, 61.2], 22 [74.2, 97.7], 24 [86.2, 100].

**Redistributing silence for the single circle merely delayed the premature click by one tick.** With 3 or 4 leading ticks, each head clicked early in 8/8 episodes and scored 0/8 hits on each layout. The original schedule always produced the first click on the second tick; redistribution moved it to the third. The redistributed heads kept clicking after the tone but still failed every first action. The same pattern held in silence: 4/4 [51, 100] false clicks on each of the seen, recombined, and entirely new layouts, totaling 12/12 [75.7, 100] per condition.

**Variable timing improved triggering in the two-choice task.** With 3 or 4 leading ticks, both heads under both schedules clicked early in 0/8 episodes on each layout. With 4 leading ticks, the fixed-schedule heads never acted in the entire episode, while the variable-schedule heads always clicked on the tone tick. All four conditions had 0/12 [0, 24.3] false clicks in silence. Broken down by layout, 0/4 [0, 49] on seen positions was a memorization control; recombined and entirely new positions each yielded 0/4 [0, 49]. Always wait produced no false clicks in silence on either task but never hit a target on a tone either.

### Coordinates and position swaps: scoring unseen positions separately

Seen positions use the four training coordinate pairs. Recombined positions pair two previously seen axis values in a new way. Entirely new positions use unseen values on both axes. The table shows strict first-action hits only for seen positions. **Recombined and entirely new positions were scored separately. Every row at every lead-in length scored 0/8 on recombined positions and 0/8 on entirely new positions.** With 1 leading tick, no layout had early clicks or misses. On both kinds of new positions, the heads clicked but in the wrong place.

| Task and training | Readout | Seen, 1 leading tick | Seen, 3 leading ticks | Seen, 4 leading ticks |
|---|---|---:|---:|---:|
| Single circle, original | Compact tokens | 6/8 | 0/8 | 0/8 |
| Single circle, redistributed | Compact tokens | 4/8 | 0/8 | 0/8 |
| Single circle, original or redistributed | Parallel classification, each | 2/8 | 0/8 | 0/8 |
| Two choices, fixed | Compact tokens | 8/8 | 3/8 | 0/8 |
| Two choices, fixed | Parallel classification | 8/8 | 2/8 | 0/8 |
| Two choices, variable | Compact tokens | 8/8 | 4/8 | 4/8 |
| Two choices, variable | Parallel classification | 8/8 | 3/8 | 2/8 |

Wilson 95% intervals (%) for a denominator of 8: 0 [0, 32.4], 2 [7.1, 59.1], 3 [13.7, 69.4], 4 [21.5, 78.5], 6 [40.9, 92.9], 8 [67.6, 100]. Among episodes with a tone that actually produced a click, the first click used a training coordinate pair in 72/72 [94.9, 100] episodes for each single-circle condition and each variable-timing two-choice condition, and 48/48 [92.6, 100] for each fixed-timing two-choice condition.

**Holding the tone constant and swapping only the target positions** gave 4 pairs per layout and timing. Holding the image constant and switching the tone also gave 4 pairs. The two pairings are not additive. Looking separately at 3 and 4 leading ticks, for each readout and layout, both comparisons had 0/4 [0, 49] pairs with strict hits in both episodes. With variable timing and two choices, compact tokens scored 4/8 twice on seen positions, yet the first click stayed at the same coordinates after a swap in 3/4 [30.1, 95.4] and 4/4 [51, 100] pairs, respectively. Parallel classification gave 4/4 and 4/4. With 4 leading ticks, the fixed-schedule heads never clicked, so there were no samples for coordinate equality. Do not record that as zero. By contrast, with seen positions and 1 leading tick, both two-choice schedules and both readouts hit both episodes in 4/4 position-swap pairs and 4/4 tone-switch pairs, but those inputs were the training examples themselves. Zero pairs with two hits does not mean every output was identical or prove that the base model cannot localize targets.

A separate [test of unseen combinations of requests, layouts and cues](native-combination-results.md) trained a tiny model from scratch to choose left or right rather than predict click coordinates.

### Synthetic training and fixed-clock checks

We fit each of the eight heads independently, exported and rebuilt it, checked every value, and replayed with the reloaded head. Unlike recorded replay, we did not repeat autonomous prediction with the pre-export heads. Each head underwent 100 updates. For all three sets of weights and biases, both the first-step gradients and cumulative changes were nonzero. The table lists weight norms in type, x, y order. Supervision counts were 12, 4, 4 for the single circle and 168, 24, 24 for two choices.

| Training | Readout | First-step gradient norms | Weight change norms |
|---|---|---|---|
| Single circle, original | Compact tokens | 0.3164, 0.5000, 0.5000 | 35.89, 288.94, 306.67 |
| Single circle, original | Parallel classification | 0.3156, 0.5000, 0.5000 | 35.97, 254.97, 256.32 |
| Single circle, redistributed | Compact tokens | 0.2321, 0.5000, 0.5000 | 41.37, 361.06, 218.81 |
| Single circle, redistributed | Parallel classification | 0.2320, 0.4999, 0.4999 | 41.42, 291.72, 287.70 |
| Two choices, fixed | Compact tokens | 0.1848, 0.2909, 0.4964 | 49.73, 334.52, 361.54 |
| Two choices, fixed | Parallel classification | 0.1848, 0.1281, 0.1281 | 49.79, 299.45, 298.89 |
| Two choices, variable | Compact tokens | 0.1465, 0.1508, 0.4543 | 53.29, 328.43, 324.39 |
| Two choices, variable | Parallel classification | 0.1469, 0.0772, 0.0772 | 53.31, 427.09, 426.56 |

Each synthetic condition covered 84 episodes × 6 ticks = 504 steps. We started each episode with a fresh cache, rotated the order of the four conditions, and used a fixed 200 ms clock without skipping steps. Queue time is work start minus sampling cutoff. Time to dispatch readiness runs from sampling cutoff to completion of the local decision; time to write completion ends when the cache is reusable. **Both include queuing** and exclude network and desktop execution. Values are median / 90th percentile (ms, nearest rank). Brackets give 95% percentile intervals from 1,000 resamples of episodes with replacement, seed 73. Queue time was 0.07 / 0.08 for every condition. The intervals for the median fell within [0.07, 0.08], and those for the upper percentile were all [0.08, 0.08]. For every condition, the number of steps exceeding 200 ms was 0/504 [0, 0.8] for each of queue time, time to dispatch readiness, and time to write completion.

| Training | Readout | Ready to send, including queue | Write complete, including queue |
|---|---|---|---|
| Single circle, original | Compact tokens | 25.33 [25.21, 25.39] / 58.79 [58.60, 58.87] | 25.33 [25.22, 25.40] / 74.10 [73.69, 74.57] |
| Single circle, original | Parallel classification | 24.63 [24.32, 25.00] / 57.56 [56.80, 59.26] | 25.56 [25.50, 25.65] / 57.58 [56.81, 59.27] |
| Single circle, redistributed | Compact tokens | 55.83 [55.71, 56.12] / 58.81 [58.69, 59.02] | 60.44 [59.79, 60.87] / 75.00 [74.80, 75.09] |
| Single circle, redistributed | Parallel classification | 24.54 [24.38, 24.95] / 57.62 [57.16, 58.62] | 40.96 [40.63, 41.18] / 57.63 [57.17, 58.63] |
| Two choices, fixed | Compact tokens | 25.23 [24.93, 25.32] / 58.70 [58.31, 58.88] | 25.23 [24.94, 25.33] / 61.16 [60.80, 72.69] |
| Two choices, fixed | Parallel classification | 24.82 [24.58, 25.17] / 57.55 [57.09, 58.18] | 25.32 [25.15, 25.40] / 57.56 [57.10, 58.19] |
| Two choices, variable | Compact tokens | 25.38 [25.29, 25.48] / 58.71 [58.60, 58.87] | 25.39 [25.30, 25.49] / 73.29 [72.49, 73.82] |
| Two choices, variable | Parallel classification | 24.88 [24.48, 25.17] / 58.07 [57.49, 58.87] | 25.38 [25.27, 25.48] / 58.08 [57.50, 58.87] |

Only the first tick of each episode had a new image, and the policy determined the mix of waits and clicks. Do not treat the mixed timings as a fixed cost per click. They show only that computation did not back up in these short six-tick episodes. They neither explain errors at unseen positions nor generalize to continuously changing screens or long sessions.

## Run details and evidence

Code revision `50e34b7db17abf187b067e6633dc48af22fca7fd`. No entry points, models, metrics, or default services were changed. We did not run LoRA training verification. The base model came from the [pinned openbmb/MiniCPM-o-4_5 snapshot](https://huggingface.co/openbmb/MiniCPM-o-4_5/tree/fb09628e98b1f55d8d5b863e0eccfcdd11bff499). We verified the four weight shards with SHA-256 and the remaining 16 files individually against their Git object digests. The local CPU preflight served only as the input fingerprint baseline; we did not load its mock model weights. Offline checks covered 90 wheels, 89 dependency packages, and 23,708 installed files. The run used Python 3.12.3, PyTorch 2.8.0+cu128, Transformers 4.51.0, BF16, and SDPA, without loading speech synthesis.

We had exclusive use of one NVIDIA RTX PRO 6000 Blackwell Server Edition with driver 580.196.07. There were no compute processes at startup. We sampled 40 times during recorded replay and 424 times during the synthetic run and saw no other compute processes. Free space on the persistent disk never fell below 17.84 GiB. On 2026-12-19, Eastern Time, the only start request was at 04:57:48, the transfer back finished at 05:17:24, and `TERMINATED` was confirmed at 05:18:30. Total elapsed time was 20 minutes 42 seconds; the cloud-side start and end timestamps were 20 minutes 27.537 seconds apart. The on-machine shutdown timer and 20-minute idle watchdog were verified. The independent external watchdog exited.

Private evidence directory outside the repository: `<workspace>/native-readout-check/job-Yq7Oa7Bk`. All times below are Eastern Time and all digests are SHA-256. Raw text, recordings, weights, and control files stay out of the repository.

- 04:59:49: Both `check` runs completed. The recording check `cab5097a2919b06b53b1c2ad5502ad210fd1bca66a68adeee152ffd1c010a927` and synthetic schedule `e6e29ec535125d5ac9ae4c097cd8e626e89a56713e625b21338fbb567ef6bc07` matched the CPU preflight byte for byte. Training input `d30c7a5a598d1298e062a91169e02910cb4ffc321f98ecac19c72e6f45a359a4`, eligible development input `20c3034c4055bfb4e7b3b5bb7b9297cbc057d4dfc81de379918bcd786b8de955`, exclusion list `68b45cf851b57d97712a5030494f8d1eb710703ac5a648e5549762af2bf8b3a6`.
- 05:01:03–05:02:24: `native_head_replay.py run` completed. Digest of `receipt/run/recorded/report.json`: `221ff1f5ea073897baa47eba1b4296776bcb17cd8bf45e003e26ee213ff1dfcd`. Recomputing from the four per-step files with the original scorer gave identical results. The interim transfer matched the final archive byte for byte.
- 05:02:24–05:16:50: `native_contrast.py run` completed. The clock alone imposed a lower bound of 806.4 seconds. Digest of `receipt/run/contrast/evidence.jsonl`: `8769729edad2fc5c91b81322d0df03821b3c1a0fe913583acd148ef692dc4b72`. Its 682 records comprised 1 environment record, 8 fits, 672 replays, and 1 final `complete` line. At 05:16:51 the independent `stats` run completed. Digest of `receipt/run/contrast.stats`: `a77106d3805b276edc9013e75c587a86c20634314b1f8e734da888bc2b26548b`. Its results matched both the runtime statistics and a fresh summary generated through the original entry point after transfer. All ten action head file digests matched the export records.
