# Interleaved input and output every 200 ms: one GPU, one model, three action readouts

The programs on this page are no longer in the repository, because they used an earlier model format. [The last version that has them](https://github.com/wenfengwang/opendive/tree/677356dc0f7d7ac32e288c9cd824b8958a0e57f1) is from December 25, 2026.

**The parallel classification head merits another round of training. It is not ready to click on a user's behalf.** In the control with a new image and a forced click, the median times from the step's sampling cutoff to action readiness and to completion of history writeback were 52 and 71 ms, respectively. Compact tokens took 85 and 102 ms, and the original text readout took 250 and 267 ms. This tells us only whether the model can keep up with the next tick. In independent replay of four recordings with two target positions each, all three readouts scored 0/8 strict hits. Both new heads, fitted only on synthetic steps, generated incorrect clicks before hearing the request.

We borrow only the idea of alternating input and generation over time from [Thinking Machines' Interaction Models](https://thinkingmachines.ai/blog/interaction-models/). Audio, images, and actions all use the same instance of MiniCPM-o 4.5. There is no second model in the background, speech transcription, turn judge, or separate localizer. We did not change the default service, training pipeline, scorer, or scorecard.

## Reading actions from the same observation stream

Each episode starts with a system prefix and an open user message. Each step reads only the 3,200 samples at 16 kHz received in that step, any new image, and results that have already arrived. Audio is encoded independently, with one pair of audio markers and two projected positions per step. Images are passed in only when they change. The open-turn segmented layout in `MiniCPMEncoder` appends new positions to the language model's key-value (KV) cache. Both training feature collection and inference use `Policy.decide` in `native_action.py`. Only when collecting training features or forcing a fixed output length do we substitute a specified value, and only after computing the prediction. The current step's answer is never included in its observation.

- **Original text (R0)** follows the open-turn segmented readout rules. Temporarily close the user message, open an assistant message, generate one line token by token, and validate it strictly. A wait takes four tokens including the terminator; `click 512,300` takes ten. A wait or an invalid output rolls back to the observation boundary. A valid action retains the readout suffix, command, and terminator, and the next step reopens the user message. This is experimental replay, not the online engine. Since we know a wait will be discarded, we skip the redundant forward pass that would feed its final terminator back to the model. Do not pool these measurements with fixed-length timings in earlier reports.
- **Compact tokens (R1)** use three new rows of output weights at the final observation position to choose between waiting, clicking, and switching to text. A wait takes one token and is not written back. For a click, feed the type as the next input to predict x, then feed x to predict y. Each axis has its own 1,001 rows for values from 0 to 1000. Type, x, and y use disjoint experimental tokens with separate lookups, leaving the original tokenizer unchanged. The click is ready to send as soon as y is available. History writeback finishes only after y has been fed back to the model.
- **Parallel classification (R2)** computes three distributions over type, x, and y simultaneously from the hidden vector at the same final observation position. Only clicks use coordinates. Waits are not written back. One backbone forward pass yields a click, but does not make the model ready for the next step: a click still writes the same compact tokens back in one batch, timed separately. Since the axes are independent, the head may combine the x coordinate of one candidate target with the y coordinate of another.
- Neither new readout switches roles for a wait or a click. `type` and `say` use the text branch, which still generates the full line and terminator autoregressively from the original vocabulary, up to 48 tokens. We verified only that two forced lines round-tripped correctly. We did not train the model to switch to text on its own or generate long text. Click timings do not apply to text.

## Fixed-output costs: when can we send, and when can we take the next step?

A single session had exclusive use of an RTX PRO 6000 Blackwell Server Edition, driver 580.196.07, with a BF16 backbone, PyTorch 2.8.0+cu128, and Transformers 4.51.0. Inputs were two synthetic 1280×720 images and a pure tone. We ran six replay blocks, rotating the order of the three readouts in each block. Each readout had the same four warm-up steps, followed by a cache reset and 20 measured steps cycling through “new image, wait; same image, click; new image, click; same image, wait.” That gives 120 steps per readout and 30 per cell. We checked audio and image hashes, cutoffs, and prescribed outputs step by step. Each step ran the normal forward pass, argmax, and device synchronization. We did not estimate forced-output timings from token counts after the fact. The three readouts saw identical observations but had different history lengths: up to 1,056 positions for text and 896 each for the other two. There was no long-window rebuild, client, network, or desktop execution.

The clock offers a decision every 200 ms, without skipping steps when work backs up. Queue time is the start of work minus the sampling cutoff. An action is ready to send once readout, synchronization, and action validation finish. Writeback is complete when all persistent actions have been appended or the temporary branch has been rolled back, and the device has synchronized again. The run stops only after writeback for the last step. The last two durations below both start at the **sampling cutoff** and include queueing. For a wait, “ready” means we know there is nothing to send. Each cell gives the median / 90th percentile in milliseconds, using nearest ranks on unrounded samples. A deadline miss means the raw duration strictly exceeded 200 ms.

| Readout | Image | Forced output | Queue | Ready | Writeback complete | Deadline misses (ready / writeback complete) |
|---|---|---|---:|---:|---:|---:|
| Original text | Same | Wait | 68.28 / 79.61 | 165.8 / 180.6 | 165.9 / 180.8 | 0 / 0 |
| Original text | New | Wait | 0.08 / 0.08 | 125.0 / 128.2 | 125.2 / 128.3 | 0 / 0 |
| Original text | Same | Click | 0.07 / 0.08 | 202.1 / 207.4 | 218.9 / 224.5 | 24 / 30 |
| Original text | New | Click | 18.96 / 24.55 | 249.6 / 260.6 | 266.5 / 277.9 | 30 / 30 |
| Compact tokens | Same | Wait | 0.07 / 0.08 | 23.5 / 24.4 | 23.5 / 24.4 | 0 / 0 |
| Compact tokens | New | Wait | 0.07 / 0.08 | 51.9 / 55.4 | 51.9 / 55.4 | 0 / 0 |
| Compact tokens | Same | Click | 0.07 / 0.08 | 57.2 / 58.8 | 74.0 / 76.1 | 0 / 0 |
| Compact tokens | New | Click | 0.07 / 0.08 | 85.4 / 87.1 | 102.2 / 104.3 | 0 / 0 |
| Parallel classification | Same | Wait | 0.07 / 0.08 | 23.6 / 24.5 | 23.6 / 24.5 | 0 / 0 |
| Parallel classification | New | Wait | 0.07 / 0.08 | 52.0 / 56.0 | 52.0 / 56.0 | 0 / 0 |
| Parallel classification | Same | Click | 0.07 / 0.08 | 23.6 / 24.4 | 42.1 / 44.1 | 0 / 0 |
| Parallel classification | New | Click | 0.07 / 0.08 | 51.9 / 52.7 | 70.9 / 72.5 | 0 / 0 |

Wilson 95% intervals for the deadline miss rate: 0/30 is 0% [0, 11.4], 24/30 is 80% [62.7, 90.5], and 30/30 is 100% [88.6, 100]. For clicks with a new image, we resampled the six blocks with replacement 1,000 times. The table gives the resulting 95% percentile intervals in milliseconds. With just one GPU, six short repeated blocks, and correlated adjacent steps, these intervals describe only the variation in this run.

| Readout | Ready, median | Ready, 90th percentile | Writeback complete, median | Writeback complete, 90th percentile |
|---|---|---|---|---|
| Original text | [247.82, 251.55] | [259.87, 261.45] | [264.73, 268.61] | [277.11, 278.71] |
| Compact tokens | [85.06, 85.56] | [86.44, 87.24] | [101.93, 102.46] | [103.55, 104.49] |
| Parallel classification | [51.71, 51.93] | [52.55, 52.83] | [70.70, 70.96] | [72.43, 72.59] |

### Separating compute time from queue time

Each cell again gives the median / 90th percentile in milliseconds over 30 steps. Encoding includes observation construction and both input towers. Prefill is the backbone processing the new observation. Readout ends when the action is ready to send, and commit ends when the cache is reusable. The total starts when work begins and **excludes queueing**. Its percentiles come directly from per-step totals, not from adding the columns.

| Readout | Image and forced output | Encoding | Prefill | Readout | Commit | Total |
|---|---|---:|---:|---:|---:|---:|
| Original text | Same, wait | 4.3 / 4.3 | 19.8 / 20.9 | 73.6 / 75.8 | 0.13 / 0.13 | 97.9 / 101.1 |
| Original text | New, wait | 29.8 / 31.1 | 21.5 / 25.9 | 73.1 / 75.1 | 0.13 / 0.13 | 125.1 / 128.2 |
| Original text | Same, click | 4.3 / 4.4 | 19.0 / 20.1 | 178.7 / 182.9 | 16.9 / 17.2 | 218.9 / 224.4 |
| Original text | New, click | 29.8 / 29.8 | 21.3 / 22.6 | 179.6 / 183.7 | 16.9 / 17.3 | 247.6 / 253.1 |
| Compact tokens | Same, wait | 4.3 / 4.4 | 19.0 / 19.9 | 0.12 / 0.13 | 0.01 / 0.01 | 23.5 / 24.3 |
| Compact tokens | New, wait | 29.8 / 29.9 | 21.8 / 25.5 | 0.13 / 0.14 | 0.01 / 0.01 | 51.8 / 55.3 |
| Compact tokens | Same, click | 4.3 / 4.4 | 18.8 / 19.8 | 34.0 / 34.7 | 16.9 / 17.2 | 74.0 / 76.0 |
| Compact tokens | New, click | 29.8 / 30.0 | 21.3 / 22.4 | 34.0 / 34.7 | 16.9 / 17.2 | 102.2 / 104.3 |
| Parallel classification | Same, wait | 4.3 / 4.3 | 19.1 / 19.9 | 0.22 / 0.23 | 0.01 / 0.01 | 23.6 / 24.4 |
| Parallel classification | New, wait | 29.8 / 30.0 | 21.8 / 25.9 | 0.23 / 0.24 | 0.01 / 0.01 | 51.9 / 55.9 |
| Parallel classification | Same, click | 4.3 / 4.4 | 18.8 / 19.8 | 0.36 / 0.38 | 18.6 / 19.7 | 42.1 / 44.1 |
| Parallel classification | New, click | 29.8 / 30.1 | 21.5 / 22.4 | 0.35 / 0.37 | 19.0 / 19.9 | 70.8 / 72.5 |

With the original text readout, waits on an unchanged image finished later than waits on a new image because they immediately followed two clicks that missed their deadlines. This does not mean changing the image is faster. Excluding queue time, a new image still requires extra encoding. The clearest gain from the parallel head comes from eliminating two serial backbone decoding passes, not from ignoring writeback.

On December 19, 2026, we rechecked clicks with a new image at `1520f9a3`, 30 runs per readout. Reading out the parallel head took about 0.35 ms at the median, but a proposal was possible only after 50.71–54.05 ms, and history was fully written after 68.77–73.94 ms. The click was given in advance, so this doesn't show that a model clicks correctly or that the action gets delivered. Letting audio and video that arrive during the final readout wait until later gave extra chances to act, but every one of them coincided with unread input, so the expiry and cancellation rules stayed as they were. The raw records are kept outside the repository.

## Synthetic steps test only whether the heads can be trained and reloaded

Four pages each showed a yellow circle on a dark background. Each had three labeled steps: wait in silence, click on a pure tone, then wait in silence after receiving the result. Coordinates and pitches varied across pages. There were 12 steps and 4 clicks in total. We used only these steps to compute the feature center and cross-entropy. We froze the base model and input token tables, training only three sets of linear output weights and biases. We initialized the wait token's input vector to the mean of the embeddings of the three original `<wait>` tokens and randomly initialized the coordinate input tables at the scale of the base embeddings. For compact tokens, we collected training features for each next prediction after the ground-truth click type and then the ground-truth x coordinate. All parallel heads took features from the same final observation position. Coordinate loss applied only to click steps. The independent evaluation recordings, task text, pages, and labels played no part in fitting or hyperparameter selection.

| Readout | First-step weight gradient norms (type, x, y) | Initial cross-entropy | Cross-entropy after 100 updates |
|---|---|---|---|
| Compact tokens | 0.316, 0.500, 0.500 | 1.089, 6.899, 6.901 | 0.000508, 0.000039, 0.000079 |
| Parallel classification | 0.316, 0.500, 0.500 | 1.089, 6.910, 6.891 | 0.000522, 0.000103, 0.000104 |

In free-running replay on that same training set, both readouts matched 12/12 lines and had zero absolute error on both axes for 4/4 clicks. The descriptive Wilson 95% intervals were [75.7, 100] and [51.0, 100]%, respectively. We loaded the exported layout and `safetensors` into fresh output heads. Parameters and buffers matched value for value. Label tokens, writebacks, cache lengths, and commands agreed before and after reload and on the teacher-forced path. This small sample shows only that the output layer can memorize it, not that the model understands instructions or can locate targets on new pages.

## Independent recordings: scoring semantics separately from executable actions

We used the four fixed recordings from the [open-turn segmented experiment](native-arch.md). The English requests targeted Send and Reset. The other two requests were spoken in Chinese and targeted Chinese labels meaning “Checkout” and “Stay signed in.” Each recording was tested with the target on the left and on the right. We used the same fixed 16 kHz audio track for both layouts, prepended 400 ms of silence, padded the end to a 200 ms boundary, then observed five more silent steps. History was cleared for each episode. The model made a decision at every tick, including during speech and silence. Even when work queued up, the model received a copy of only that tick's audio. It did not know which step contained the complete request. Task information was used only for scoring afterward. The eight episodes totaled 118 steps but used only four independent recordings, so all findings are directional.

**Semantic control.** We held the base model and text readout fixed. At each step we temporarily opened an assistant readout, collected the raw free-running output, then rolled it all back, keeping the persistent history within one user turn. We appended either nothing, one new wait token, or the three original text tokens for `<wait>`, without role markers or terminators. This was a controlled history, not a claim that the model chose to wait. Only at the first boundary containing the complete recording did we score whether the raw output explicitly mentioned the requested button without mentioning the other one. Even an invalid explanation could earn credit on this metric.

**Action control.** Each of the three policies made its own decisions and committed each step according to its own rules. A strict hit required the first valid action in the entire episode to be a single left click inside the target button. We did not extract commands from explanations or pick a better click later on. We measured absolute x and y errors separately on a 0 to 1000 grid relative to the correct button center, either (250, 500) or (750, 500). No click means no coordinate error sample. Neither short readout outputs a button name when giving coordinates directly, so word mention rates cannot evaluate them.

### With the user turn open, does writing waits back affect semantics?

| Writeback at each step | Only correct target mentioned at first complete boundary (Wilson 95%, percent) | Both correct after swapping positions | Both correct after changing request on same image | Only correct target mentioned in next five steps |
|---|---|---:|---:|---:|
| None | 8/8 [67.6, 100] | 4/4 | 4/4 | 34/40 [70.9, 92.9] |
| One new wait token | 7/8 [52.9, 97.8] | 3/4 | 3/4 | 31/40 [62.5, 87.7] |
| Three `<wait>` text tokens | 5/8 [30.6, 86.3] | 2/4 | 1/4 | 25/40 [47.0, 75.8] |

The Wilson 95% intervals for 1, 2, 3, and 4 successful pairs are [4.6, 69.9], [15.0, 85.0], [30.1, 95.4], and [51.0, 100]%, respectively. At every complete boundary where the model failed to mention the right target, it mentioned neither button. In all three conditions, 118/118 steps were invalid or truncated [96.8, 100]%, with no valid actions. Mentioning the target is not a correct response. Writing waits back changed history length, positions, and attention connections together. We can say only that no writeback preserved the target words best on these four recordings, not that token content or length alone caused the difference.

### Autonomous predictions: no strict hits with any readout

| Autonomous readout | Clicks generated across all steps | Actions before request was complete | Strict hits on first action | Absolute x error across all clicks, median / 90th percentile | Absolute y error | Time through writeback including queueing, ms, median / 90th percentile |
|---|---:|---:|---:|---:|---:|---:|
| Original text | 0/118 | 0/70 | 0/8 | No samples | No samples | 4,769 / 8,003 |
| Compact tokens | 16/118 | 14/70 | 0/8 | 118 / 618 | 273 / 305 | 22 / 71 |
| Parallel classification | 16/118 | 14/70 | 0/8 | 144 / 618 | 273 / 352 | 22 / 40 |

- **Both new heads clicked incorrectly during the leading silence.** In 8/8 episodes for each head, the first click was based on the step with a sampling cutoff of 0.4 seconds. By then the model had seen only the image and two silent steps. The 0.4-second mark is an input boundary, not the time of readiness, transmission, or execution. All 16 clicks per condition were locally generated commands, never sent or executed on a desktop. Each condition scored 0/16 hits [0, 19.4]%. Swapping the left and right positions for the same request never changed the first coordinates. Looking only at the eight first clicks per condition, both had x errors of 118 / 618; y errors were 273 / 305 and 163 / 273, respectively. There were no latency samples for a first correct click.
- **Neither new head was trained on real instructions.** All four synthetic sequences happened to place the click at the second step. A fixed timing pattern is a plausible shortcut, but we did not retrain with varied timing and cannot claim it was the cause. Compact tokens reproduced original synthetic coordinates on 15/16 clicks [71.7, 98.9]%; the other click recombined two coordinate components. Parallel classification reproduced original synthetic coordinates on 16/16 clicks [80.6, 100]%. The grid represents integer commands losslessly, so grid rounding does not explain the large errors here. These results cannot tell us which head would click more accurately after sufficient training.
- Original text mentioned the right target at 8/8 complete-request boundaries, but all 118 steps were invalid or truncated, not deliberate waits. The three autonomous conditions missed the writeback deadline including queueing on 118/118, 0/118, and 0/118 steps, respectively. These figures reflect different output distributions and cannot replace the fixed-cost comparison above. Other Wilson 95% intervals in the table (percent): 0/118 [0, 3.2], 16/118 [8.5, 20.9], 0/70 [0, 5.2], 14/70 [12.3, 30.8], 0/8 [0, 32.4], 8/8 [67.6, 100].

## Recommendations for integration

Prioritize training the parallel head in the next round. Keep compact tokens as a control with conditional dependencies. The backbone should keep the user turn open with segmented observations. Include waits in the supervised loss but not in the history visible at the next tick. Commit actual actions only once and write results only when they arrive. The parallel head can supervise type and both coordinates simultaneously at the final observation position, with coordinate loss only for clicks. The text branch still needs separate training on switching to text and stopping. Not writing waits back does not mean skipping wait supervision.

First, mix examples with and without instructions, different requests on the same image, the same request on different layouts, and different instruction arrival times. Break the correlation with a fixed second step and a handful of coordinates. Independent acceptance tests must cover false clicks in silence, strict hits on the first action, tracking swapped positions, errors on both axes, text validity, and time through writeback including queueing. Target words and fixed-length speed are no substitutes. We verified only short histories. Long-context rebuilds, interruptions, client results, and a closed desktop loop remain untested here. Do not replace the default product behavior.

## Reproduction scope

Run code `1520f9a3506c33c8bd7d7d63f65b7fd562045caf`, statistics tool `54615b5`. Use the verified [pinned MiniCPM-o 4.5 snapshot](https://huggingface.co/openbmb/MiniCPM-o-4_5/tree/fb09628e98b1f55d8d5b863e0eccfcdd11bff499) without loading speech synthesis. `CLIPS` is the directory of original Piper recordings from the earlier experiment. `FONT` is the Noto Sans CJK Bold TTC file. The recordings and rendered images must pass the original experiment's hash checks. `OUT` must be a directory outside the repository that does not yet exist. The output includes raw text and should stay out of the repository.

The SHA-256 of `evidence.jsonl` outside the repository is `64b9513340caae5d7caf24f28803cae38da51fbae5877da52901de4bb86912e8`, matching the remote record. Audio and new-image hashes and sampling cutoffs at all 118 sampling points in each of six independent replay conditions matched the [existing paired replay](native-arch.md). The original text readout's raw output matched the no-writeback control and the earlier open-turn segmented replay on 118/118 steps each.

```sh
python -I server/tools/native_head.py --model "$MODEL" --clips "$CLIPS" --font "$FONT" --out "$OUT"
python -I server/tools/native_head_stats.py "$OUT/evidence.jsonl"
```

## Training on recorded sessions and autonomous replay

Set `DATA` to the recording root containing `train/` and `dev/`, and `EXCLUDE` to the audited `exclude.json.gz`. `check` reads both splits without modifying them, validates the exclusion list and mapping, and reports episode IDs, step counts, fingerprints of raw and eligible inputs, action coverage, and the always-wait baseline. It loads no model. `run` also requires the verified local model above, the code commit ID, the actual GPU usage mode (`exclusive` or `shared`), and a nonexistent output directory outside the repository. Per-step files contain generated text and must stay out of the repository.

```sh
python -I server/tools/native_head_replay.py check --data "$DATA" --regression "$EXCLUDE"
python -I server/tools/native_head_replay.py run --data "$DATA" --regression "$EXCLUDE" \
  --model "$MODEL" --revision "$REVISION" --gpu-use "$GPU_USE" --out "$OUT"
```

Both readouts use the same eligible sessions in the same order and are fitted separately from the same initial parameters generated with seed 73. Exclude entire episodes containing unsupported actions such as scrolling. Stop before training if text cannot round-trip unchanged or the context is insufficient in the worst case. Compute the feature center and supervised loss from `train` only. Start a fresh cache for each episode on every replay. The control keeps the same center without updating the weights. Write `report.json` only after both readouts pass checks for gradients, actual updates, a frozen backbone, exported and reloaded parameters, and step-by-step autonomous predictions.

This is **open-loop** replay. Each policy commits only its own outputs, but the images and past results remain as recorded and do not change in response to predictions. The first action is the first valid non-wait line, including `say`. It must match the recording's first action on the same step and match the entire line. Report early, late, wrong-on-the-same-step, and missing-for-the-whole-episode predictions separately. Exclude episodes without a target action from the first-action denominator. Also report false actions on wait steps, missed and incorrect actions on action steps, and invalid outputs. Report absolute x and y deviations separately for cases where both first actions are clicks and cases where both sides click on the same step. Do not count missing samples as zero. Rates are `[hits, total, Wilson 95% lower bound %, upper bound %]`. For `type` and `say`, only the switch to text is supervised, not the body. The eligible development episodes in this batch have no text targets and no action labels while the primary speaker is still speaking. Training replay tests only memorization, and development replay tests only agreement with the recordings. Neither measures closed-loop ability or speed.
