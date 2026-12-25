# Spatial readout at 200 ms: an offline architecture experiment

The programs on this page are no longer in the repository, because they used an earlier model format. [The last version that has them](https://github.com/wenfengwang/opendive/tree/677356dc0f7d7ac32e288c9cd824b8958a0e57f1) is from December 25, 2026.

**The path from image positions to click coordinates works, but the small random model did not use sound to select a target.** We used only the official source code, processor, and tokenizer, with a randomly initialized vision tower, audio tower, and language backbone, one layer each. We loaded no pretrained weights, recordings, user data, or speech synthesizer and used no GPU. These results tell us nothing about localization, speed, or closed-loop performance with the actual weights. The default service and scoring are unchanged.

## From patches to clicks

We pinned MiniCPM-o 4.5 to `fb09628e98b1f55d8d5b863e0eccfcdd11bff499`. For a single whole image, `slice_image` in `processing_minicpmo.py` resizes without cropping, and `reshape_by_patch` flattens the patches in row-major order. The convolution and positional encoding in `modeling_navit_siglip.py` preserve that order. In `modeling_minicpmo.py`, `get_vision_embedding` passes the final layer of the vision tower to the resampler along with the actual `tgt_sizes=[rows,columns]`. The 64 outputs come from learned queries that pool information by attending over the whole image. They are not an 8×8 grid.

We capture and project the resampler input only on the forward pass for a new image and clear it between episodes. We reject multiple slices or a padding length mismatch outright. Markers at the four corners and off center verified the mapping at the actual convolution input: 1000×1000 → 448×448 → 32 rows by 32 columns, and 1280×720 → 602×336 → 24 rows by 43 columns. Portrait images reverse the row and column counts. Normalize original pixel centers as `(x+0.5)/width, (y+0.5)/height` and command coordinates as `X/1000, Y/1000`. Multiply by the column and row counts, respectively, and take the integer parts to locate the patch, assigning the right and bottom endpoints to the last patch on each axis. The patch index is the row times the column count plus the column. The remainders give the offsets within the patch. Invert the mapping in reverse order, rounding to the command grid only at the end.

We reuse the observations, action types, text branch, and writeback rules of the [parallel policy](native-head.md). At each step, we take the dot product of the final observation vector with each projected patch, select one patch, and read out a two-dimensional offset within it. Training uses only the original two-target pure-tone set with variable timing (28 episodes, 168 steps, 24 clicks). Both readouts collect features from the same all-wait history before we attach labels. **We do not write the training answers back into history.** This differs from the earlier teacher-forced training. Only click steps contribute to patch-selection cross-entropy and within-patch mean squared error. In free-running replay, each policy writes back only its own actual actions, never waits.

## Results and counterexamples

Code `2850a5d`, single-threaded CPU, PyTorch 2.8.0, Transformers 4.51.0, seed 73. We replayed the same 84 episodes in four conditions: the original independent coordinate classifiers, the spatial readout, the spatial readout with all audio muted, and the spatial readout with patch order shuffled only at readout. We split results by familiar positions, new combinations of previously seen axis values, and entirely new positions, then by 1, 3, or 4 steps of leading silence. In every cell, all four conditions scored 0/8 strict hits on the first autonomous action. They scored 0/4 pairs with both episodes correct for each of two tests: swapping positions with the sound fixed and changing the sound with the image fixed. In separate silent episodes, each condition had a false-click rate of 0/4 for each of the familiar and recombined position groups and 1/4 for entirely new positions.

In the original replay, the 8 episodes at familiar positions with 1 step of leading silence and the 4 silent episodes at familiar positions duplicated training examples. They do not count as held-out results.

We also examined the **candidate coordinates** at the cue step after the fact, regardless of whether the model chose to click. This is not an action score. In the muted control, the cue step refers to the cue timestamp in the original audio track, even though the sound was removed. The table covers only 3 and 4 steps of leading silence, with separate counts for the three position groups and no pooling of denominators. The independent coordinate classifiers had one exception at familiar positions with 4 leading steps:

| Readout | Hit target | Both correct, same sound with positions swapped | Both correct, same image with different sounds | Inside mint-green circle |
|---|---:|---:|---:|---:|
| Independent coordinate classifiers: familiar positions, 4 leading steps | 1/8 | 0/4 | 0/4 | 2/8 |
| Independent coordinate classifiers: every other cell | 0/8 | 0/4 | 0/4 | 0/8 |
| Spatial readout | 4/8 | 2/4 | 0/4 | 8/8 |
| Spatial readout, muted | 4/8 | 2/4 | 0/4 | 8/8 |
| Spatial readout, shuffled patches | 0/8 | 0/4 | 0/4 | 0/8 |

Always picking mint green is enough to hit half the targets and get both episodes right in half the position-swap pairs. Muting the audio did not lower the scores. Looking only at position swaps would be misleading. With small samples and repeated images, the Wilson 95% intervals are descriptive only (%): 0/8 [0,32.4], 1/8 [2.2,47.1], 2/8 [7.1,59.1], 4/8 [21.5,78.5], 8/8 [67.6,100]; 0/4 [0,49], 1/4 [4.6,69.9], 2/4 [15,85].

## Reproducing the experiment

Set `PY` to the Python executable in the pinned environment and `OBJECTS` to the verified local directory containing the official source code and processor. Output is JSON. Use `point_at_cue_ignoring_kind` only for diagnostics.

```sh
export CUDA_VISIBLE_DEVICES='' HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false NUMBA_DISABLE_JIT=1
NATIVE_SPATIAL_OBJECTS="$OBJECTS" "$PY" -I -B server/tests/test_native_spatial.py -v
"$PY" -I -B server/tools/native_spatial_cpu.py --objects "$OBJECTS"
NATIVE_SPATIAL_OBJECTS="$OBJECTS" "$PY" -I -B server/tests/test_native_spatial_pair.py -v
```

## Paired supervision: single-GPU validation entry point (no GPU results yet)

Can the readout select a different position when the sound changes but the image stays the same, rather than always picking the same color? This experiment covers only the original two-target pure-tone task with variable timing. It does not measure performance on real speech or desktop tasks. `native_spatial_pair.py` is a standalone experiment, not part of the service.

The original `native_spatial_cpu.observations` waits throughout, whereas `native_contrast.fit` writes the training action back after the observation. Their histories agree up to and including the click step, but subsequent wait steps see different histories, which may affect action-type predictions. We therefore train separately with `wait` (always wait) and `teacher` (write the training action after the observation, as in the original parallel policy). **Compare readouts only within the same history condition.** For each history, collect features once and train a shared action-type head and independent x and y classifiers (`R2`). Both spatial heads start from identical parameters and retain the original patch-selection cross-entropy, offset mean squared error, and optimizer settings. We check that features from the two histories are byte-for-byte identical up to and including the click. Free-running replay never reuses the training cache. Regardless of how it was trained, each policy commits only actions it generated itself that passed validation.

With seed 73, the set still contains 28 episodes, 168 steps, and 24 clicks. Match episodes by image, number of leading steps, and phase to form 12 pairs. Compare image and audio digests step by step, requiring that only the audio at the cue step differ. The 4 silent episodes remain unpaired. `spatial` is the original spatial head. `paired` adds just one equally weighted loss term per click example: `log(1 + exp(other episode's clicked patch score − this episode's clicked patch score))`. Both scores come from the full set of patch scores for **this episode**. The paired episode's existing click label serves only to identify the other patch. Swapping sounds reverses the positive and negative labels. At inference, the model chooses a point from all patches, not from a list of two options. It receives no target, timing, role, or execution result, and there is no separate speech decoding.

Each history has eight conditions: normal and fully muted replay for each of the three readouts, plus a control for each spatial head that shuffles patch order only at readout. Each condition replays the original 84 episodes, rotating the order of conditions by episode. Report results separately by training history, readout, control, position, and number of leading steps. Both the same-image/different-sound test and the same-sound/swapped-position test require a hit in each episode of the pair. `strict` uses the original rule for a hit on the first autonomous action: neither an early action nor a correction after an error counts. `point_at_cue_ignoring_kind` diagnoses only the candidate coordinates at the cue step. Even a wait has a candidate. Count false clicks in silent episodes separately. After muting, diagnostics still use the original audio index; this does not mean the model heard the cue. Each rate is `[hits, denominator, Wilson 95% lower bound %, upper bound %]`. Repeated inputs are correlated, so the intervals are descriptive only.

- `original_in_train` flags original tracks duplicated in training; `input_in_train` checks the images and audio actually fed to the model. Normal replay duplicates the 8 episodes at familiar positions with 1 leading step and the 4 silent episodes at familiar positions. After muting, all 28 episodes at familiar positions duplicate training inputs, and only 12 distinct inputs remain across the 84 episodes, each appearing 7 times (`input_multiplicity`). These are not independent held-out examples.
- Use the original `native_head.clock`, starting from zero each episode and releasing one step every 200 ms on a real monotonic clock, with device synchronization. `queue_ms` runs from the sampling cutoff to the start of work, `send_ms` from the cutoff to action readiness, and `next_ms` from the cutoff to completion of writeback. The latter two include queueing. Report the median, the ninetieth percentile, and the fraction over 200 ms. Timing includes input encoding but excludes model loading, the network, and desktop execution. Report timing and hits separately and retain steps that miss the deadline.

### Reproduction and independent rescoring

Neither `check` nor `stats` loads a model. `run` is only for a separately scheduled single-GPU experiment. Set `MODEL` to a trusted local copy of the pinned snapshot above, `PY` to the Python executable in the pinned environment (PyTorch 2.8.0, Transformers 4.51.0), `OUT` to a new directory outside the repository that does not yet exist, and `REV` to the full commit ID of the corresponding code. Make one BF16-capable GPU visible and set `GPU_USE` to `exclusive` or `shared` according to actual use. Verify the digests of the source code, processor, configuration, index, and four weight shards before loading the same frozen base model. Run the following commands from the repository root. Use a fresh output directory for each rerun.

```sh
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
export CUDA_VISIBLE_DEVICES=0 CUBLAS_WORKSPACE_CONFIG=:4096:8
TOOL=server/tools/native_spatial_pair.py
"$PY" -I -B "$TOOL" check > "$OUT.schedule.json"
"$PY" -I -B "$TOOL" run --model "$MODEL" --out "$OUT" --revision "$REV" --gpu-use "$GPU_USE" > "$OUT.summary.json"
"$PY" -I -B "$TOOL" stats "$OUT" > "$OUT.rescored.json"
cmp "$OUT.summary.json" "$OUT.rescored.json"
```

Keep three files: `evidence.jsonl`, `wait.safetensors`, and `teacher.safetensors`. The first log line contains the environment, schedule, and training pair indices. Training records include per-step feature digests, writebacks, losses, scores for both patches, readout file digests, and digests of autonomous outputs for two same-image/different-sound episodes before and after reloading. All actual replays use the reloaded readouts. Each episode records the original trial and per-step input digests, candidates, actions, cache state, and timestamps. `stats` reconstructs the order of each condition from the original schedule, checks inputs, writebacks, queue timing, paired losses, file digests, and completion markers, then rescores under the original rules. Missing steps or conditions, duplicate records, or an interrupted run yield no score. When comparing runs, first check the schedule and readout digests. Wall-clock readings need not match.
