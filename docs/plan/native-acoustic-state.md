# Can one running model still register new sound and a changed screen?

**Question.** If a model keeps computing between observations, can it accept more waveform samples and another screen without losing its earlier work? Does changing either input still make a measurable difference when the next input is identical?

**Result.** First, four ways of splitting ten synthetic recordings yielded the same 2,450 finalized acoustic rows, within `2.09e-6` of an uncached calculation. Then, on **one of those recordings** and two public desktop images, a single running decoder matched full recalculation within `9.54e-7` across both layers, outputs and caches. At an identical next input, replacing just the sound changed the output scores by `2.92e-4`; replacing just the screen changed them by `4.15e-4`. The corresponding numerical discrepancy was `1.19e-7` in each case.

**Limits.** These are two linked numerical checks with small, randomly initialized networks. No pretrained weights, training, transcript, task labels, action selection or device execution were involved. The images and speech did not come from a shared interaction. The checks establish neither understanding nor response time. In particular, the first layer showed **no measurable sound difference** at the common next input, even though the second layer and output did.

All differences below are maximum absolute differences, not averages. A row is one vector passed to the next stage. An output score is a logit, the model's unnormalized score for a possible token. We compare all 128 scores, not just the highest-scoring choice.

## 1. Can the acoustic rows be trusted before the recording ends?

Use the ten `design-*.flac` entries in the [public reference manifest](../../server/tools/voices/refs/SOURCES.json). These are [synthetic VoiceDesign references](../../server/tools/voices/refs/README.md), not recordings of human speakers. We used them to check the acoustic stream, not as a held-out capability test. Decode the original mono 16 kHz signed 16-bit samples to float32 by dividing by 32,768. Reset the stream for each file. Never concatenate recordings.

[The streaming tool](../../server/tools/voxtral_stream.py) accepts only newly arrived samples. With a centered 400-sample window, a 160-sample hop and two frames per row, the first row becomes final at 360 samples and the next at 680. For `n` received samples the count is `max(0, 1 + floor((n - 360) / 320))`. After `k > 0` rows, coverage ends at `360 + 320 × (k - 1)` samples; before the first row it is zero. Hold the rest, even at end of file. A push can produce zero rows or span multiple internal blocks of at most 128 rows.

**Reference calculation.** Run the feature extractor once over the entire file with `sampling_rate=16000`, `center=True`, `padding=False`, `truncation=False`, `return_tensors='pt'`. Keep only the first `2 × k` feature frames, where `k` is the final count above. Run the same encoder once with both the attention cache and padding cache disabled. On every streaming push, check the new row indices, sample cutoffs, held count and every coordinate against the corresponding rows of this reference. Absolute tolerance `2e-5`, relative tolerance zero.

| Arrival schedule | Pushes across 10 files | Pushes with no new rows | Worst row difference |
|---|---:|---:|---:|
| Whole file | 10 | 0 | 1.79e-6 |
| Boundary cuts | 460 | 370 | 2.09e-6 |
| Packet arrivals | 555 | 0 | 2.09e-6 |
| Irregular sizes | 476 | 140 | 2.09e-6 |

Each schedule covered the same **787,200 samples and 2,450 rows**, with zero rows outside tolerance. The 2,800 held samples are the sum of ten separate tails, not one gap. No file exceeded the 750-row attention window, so this does not test eviction beyond that window.

To reconstruct the schedules, a cut is a cumulative sample count. Push only the slice since the preceding cut, including empty slices. `N` is the file length; `range` excludes its upper bound.

```python
whole = [N]
boundary = sorted([
    0, 1, 159, 160, 199, 200, 201, 319, 320, 359, 360, 360, 361, 519,
    520, 521, 679, 680, 681, 8959, 8960, 8999, 9000, 9160, 10279, 10280, 10439, 10440,
    *(N-i for i in [681, 680, 679, 360, 359, 321, 320, 319, 201, 200, 160, 159, 41, 40, 39, 1, 0, 0]),
])
packets = [9000, *range(10440, N, 1280), N]
irregular = [0]
sizes = (1, 159, 160, 321, 673, 3199, 8011, 1999)
while irregular[-1] < N:
    irregular.append(min(N, irregular[-1] + sizes[(len(irregular)-1) % len(sizes)]))
```

## 2. What survives when sound, images and internal steps alternate?

The first check ends at the acoustic encoder. This one feeds its rows directly into the **same Qwen3.5 decoder** that receives the visual features and continues computing. There is no intervening recognizer, screen localizer or decision model.

### Inputs and the 14 retained steps

- **Sound.** Take the first of the ten files in lexicographic filename order. For each finalized 16-dimensional vector `a`, use `[a, a]` as a single 32-dimensional input. This repeats coordinates, not time positions. No projection is fitted.
- **Screen.** Use two consecutive RGB images from [AgentNet](https://huggingface.co/datasets/xlangai/AgentNet/tree/d76ee50a63fad81cfdbe576416757d7c2091ed50), split `agentnet_ubuntu_5k` (MIT). Public source locators in old-to-new order, as `(archive entry offset, PNG bytes)`: `(3718804209, 742795)` and `(3720870555, 431888)`. These are the earlier and current views for step 1 of the first pair in the [11-pair screen check](../../server/tools/ceiling/screen_actions.md#inputs-checked-on-public-demonstrations). Use only the images, not the task, history or action.
- **Pixels to positions.** Resize each 1920×1080 image to 1280×720 with Pillow Lanczos. Sum RGB into a **16-row × 32-column** grid of non-overlapping 45×40 pixel cells using int32. Convert sums to float32, divide by `45 × 40 × 127.5`, then subtract one. All 512 cells differed between views. Feed each absolute image, not the difference map, to the vision tower. Duplicate the still across two temporal planes. Use 2×2 patches in row-major 2×2 merge groups, then row-major patches within each group; flatten each patch in channel, time, height, width order. This gives 128 rows of 24 values and a time/height/width grid of `(1, 8, 16)`. Place the 32 merged vectors between the model's vision-start and vision-end embeddings: 34 positions per image.
- **Internal step.** Append the decoder's actual final normalized vector from the preceding position unchanged as the next input. This is an experimental feedback rule, not a generated word or an action. Retain the updated cache.

Each item separated by a semicolon below is one decoder step. Counts in parentheses are positions. Cutoffs are arrivals, not a live clock.

| Samples received | Newly retained steps in order | Total decoder positions |
|---:|---|---:|
| 359 | None; no complete acoustic row | 0 |
| 360 | sound (1); internal (1) | 2 |
| 5,160 | sound (15); earlier screen (34); internal (1); internal (1) | 53 |
| 10,319 | sound (16); current screen (34); internal (1) | 104 |
| 43,087 | sound (102); internal (1) | 207 |
| 74,240 | sound (97); internal (1); internal (1) | 306 |

That is **14 retained steps**: five sound blocks, two screens and seven internal steps. The 306 positions comprise 231 sound rows, 68 screen positions and seven feedback vectors. The last 280 samples remained pending.

### What was compared at each checkpoint?

Advance only the new block with the running cache. Use the true sequence index as the first position axis. For the other three axes use `get_rope_index` on a layout with image type 1 only on merged image rows and type 0 elsewhere. Use image IDs between start/end IDs and zero for nonvisual layout slots; these zeros are never embedded. Offset a new block's three axes by one plus the maximum previous three-axis index, starting at zero. Assert that concatenating incremental positions gives exactly the whole-history layout. Both recalculations use these same positions and start with an empty decoder cache:

1. **Same inputs:** concatenate all vectors retained on that path so far, including its earlier feedback. Recalculate the complete prefix in one forward pass.
2. **Independent inputs:** at each arrival run a fresh acoustic stream in one push on just the waveform received so far. Check all finalized rows and append only its newly due slice to the independent history. Reprocess each arriving still through the vision tower. Derive feedback from the previous independently recalculated prefix. Recalculate this entire history, including the corresponding substitutions on control paths. Do not use later observations.

Compare all positions of both decoder layers, final normalization and output scores, plus the current convolution, recurrent, key and value tensors. The acoustic prefix discrepancy peaked at `1.43e-6` (tolerance `2e-5`). The table covers **31 checkpoints**, not 31 retained steps: 14 retained, four on two discarded branches, nine on three comparison paths and four one-step probes. Relative tolerance was zero.

| Maximum absolute difference | Same inputs | Independent inputs |
|---|---:|---:|
| Input vectors | 0 | 8.34e-7 |
| Layer 1: linear attention | 2.98e-8 | 8.34e-7 |
| Layer 2: full attention | 2.38e-7 | 8.34e-7 |
| Final normalization | 4.77e-7 | 9.54e-7 |
| Output scores | 1.19e-7 | 1.64e-7 |
| Convolution state | 6.71e-8 | 1.27e-7 |
| Recurrent state | 8.73e-10 | 9.53e-10 |
| Attention keys | 5.96e-7 | 9.54e-7 |
| Attention values | 5.96e-8 | 1.19e-7 |
| Absolute tolerance | 2e-5 | 1e-4 |

**Discarding two unissued branches.** At retained lengths 2 and 53, deep-copy the cache, check that tensor storage is disjoint and take two extra internal steps on the copy. Its recurrent state must change without changing the original. Keep that copy aside while the retained path receives another sound block, a screen and further internal work. Discard the copy at retained lengths 53 and 104 respectively. Both times the retained inputs, positions, layer outputs and cache were identical immediately before and after discard. Neither speculative continuation entered the retained sequence. Nothing was sent or recorded as executed. This tests isolation by copying, not rollback by shortening an attention cache.

### Could either input be ignored without a numerical difference?

From the same 53-position prefix, compare the retained update at 10,319 samples with three copies: an exact repeat, a **sound-only replacement** of rows `[16, 32)` with already received rows `[0, 16)`, and a **screen-only replacement** of the new 32 visual vectors with the earlier 32. Both ranges are zero-based and end-exclusive. Only the designated 16 or 32 positions changed. Length, position axes, image boundaries and the other modality stayed fixed.

Read the final scores at the identical vision-end embedding. Then fork all four paths and feed each the **same** final normalized vector saved before the update, at position 103 (zero-based). Discard these probes. Separately, advance each original path with its **own** post-update normalized vector. The latter allows the feedback input itself to change; the common probe does not.

| Readout | Sound-only change | Screen-only change |
|---|---:|---:|
| Common vision end | 1.22e-2 / 1.04e-7 | 2.66e-2 / 8.94e-8 |
| Common next vector | 2.92e-4 / 1.19e-7 | 4.15e-4 / 1.19e-7 |
| Each path's own feedback | 1.25e-2 / 1.49e-7 | 2.67e-2 / 1.34e-7 |

Each entry is **score change / discrepancy**. The change compares the running original and replacement. The discrepancy sums each path's difference from its independent recalculation plus the original's difference from the exact repeat (zero throughout). At every readout, even the smaller of the running and independently recalculated changes exceeded that discrepancy. This is a numerical comparison, not a statistical significance test.

At the common next vector, the sound replacement changed layer 1 by **zero** and layer 2 by `3.41e-3`. The screen replacement changed them by `2.30e-3` and `3.38e-3` respectively. Thus the final scores register both substitutions in this example; the result does not imply that every layer does, that the signals have useful meaning, or that they persist indefinitely.

## Recalculation settings

Use Python 3.12.3, NumPy 1.26.4, PyTorch 2.8.0 on one CPU thread (one interop thread), Transformers 5.17.0 and Pillow 10.4.0. Use float32, inference mode, evaluation mode, eager attention and the PyTorch reference implementations for causal convolution and gated delta updates. Set the CPU default generator seed immediately before constructing each model. Use the named classes' version defaults for settings not listed here.

- **Both checks:** seed `261220`. `VoxtralRealtimeFeatureExtractor` defaults, including the fixed log-mel reference, 128 mel bins. `VoxtralRealtimeEncoder` with hidden width 16, two layers, two heads of width 8, intermediate width 32, sliding window 750, default rotary positions with theta 10,000. In the first check reset the seed and construct the encoder anew for each file. Use fresh streams for each schedule.
- **Joint check only:** reset to seed `35019` after constructing the encoder. Build `Qwen3_5ForConditionalGeneration` from `Qwen3_5Config`. Vocabulary 128, hidden width 32, intermediate width 64, maximum positions 1,024. Two layers in order: linear attention with two key heads and four value heads (width 8 each), convolution kernel 4; full attention with two query heads, one key/value head, head width 32. Default rotary type, theta 10,000, partial rotary factor 0.25, multimodal sections `[2, 1, 1]`. Image, vision-start, vision-end and video IDs are 120, 121, 122 and 124 respectively.
- **Vision submodel:** depth 1, hidden width 16, intermediate width 32, two heads, 16 position embeddings, patch size 2, temporal patch size 2, spatial merge size 2 and output width 32. Use `get_image_features(...).pooler_output` for the merged vectors and `inputs_embeds` for all decoder calls. Request all scores and reuse the returned cache only on the path that produced it.
