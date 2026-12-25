# Gemma 4 Unified: recomputing only the decision prefix received so far

This research reference checks what is visible at each tick and whether the history can be replayed. It is not a real-time backend. A single backbone receives the raw waveform, screen, action results already received and actions it has committed. There is no transcription, speech endpoint detection, task answer, external decision-maker or dispatch to a desktop. It does not change the prompt, loading or scoring of the [full-instruction comparison](gemma_av.md).

## Using the policy in an episode

`ceiling.gemma_prefix.factory(local_snapshot_path)` takes a `Path`, loads the processor and model once and returns `new_policy`. For each episode, create `policy = new_policy()` and call `policy.decide(step)` in sequence. Use `policy.interrupt()` to cancel an answer being generated. After final decoding, interruption and action commit are ordered under the same lock. If the interrupt wins, nothing is committed. If the commit wins, it cannot be undone retroactively. An interrupt while idle does not affect the next tick. This reference implementation is synchronous. Do not call `decide` concurrently within an episode. The real-weight entry point has not been tested; the offline tests below do not call it.

`step` is an `sd_server.native.layout.Step` containing only new arrivals for this tick. Within a tick, the layout defines this order: `results` (a tuple of strings in arrival order) → `frame` (a new 1280×720 RGB screen or `None`) → `audio` (a one-dimensional 16 kHz mono `float32` array, possibly empty). Split arrivals in any other order across separate ticks. Results are written as a JSON array with angle brackets escaped to prevent injection of model control tokens. Committing a command does not imply successful execution. Do not infer reports or reinsert old images.

- The default contract is unchanged: `line` can only be `<wait>`, one valid `click X,Y`, `scroll DY`, `finish` or `None`. Only an explicit `<wait>` from the model counts as waiting. `raw` retains only the final answer if it can be separated. The policy never commits temporary readouts, refusals or assistant content that has been invalidated, truncated or interrupted. Committing `finish` closes the episode. Subsequent ticks accept no observations and run no inference, returning `stop_reason='finished'`, `line=None`, `evaluated=False`. Ending the episode does not mean the task check passed.
- On an empty tick, or if either image or audio has yet to arrive, `evaluated=False` and `line=None`; see `stop_reason`. With an image available, even one new sample can trigger a readout. Once both audio and an image are available, a report alone or an image change alone can trigger a decision. `invalid` flags invalid input or answers, `refusal` a refusal, `truncated` truncation and `interrupted` cancellation. Interrupting does not undo observations. Invalid input, a processor verification mismatch or a prefix over the limit terminates the episode. Do not skip bad data and continue acting. Invalid output does not block the next tick.
- `input_sha256` covers all processor tensors before they enter the backbone, sorted by key and including shape, type and data. `input_tokens` includes the current temporary readout. `audio_segments` gives the real sample count for each segment. `held_samples` counts samples not yet finalized after the decision. `observation_padding` counts zeros made permanent when a report or new image arrived on this tick. `action_padding` counts zeros made permanent when an action was committed on this tick. `sealed_padding` is their sum. These counts exclude temporary right padding and invalid frames used for batch alignment.

For offline research only. Never execute these actions on a real system. Only `factory(snapshot, short_type=True)` or direct construction with `Policy(processor, net, short_type=True)` additionally accepts a single line of `type "TEXT"`. The double quotes must enclose 1 to 6 ASCII letters, digits, hyphens or Han characters in U+4E00 through U+9FFF. Both per-tick references share the [rules for enabling and committing short text input](qwen_omni_prefix.md#optional-short-text-input).

## What can change

Every 640 samples fill one audio position. Only the continuous audio segment at the end of the history can grow. Start a new segment after 750 frames. Real samples that do not yet fill a frame stay in place. The official processor temporarily right-pads them with zeros for a readout. A report, new image or committed action seals the preceding audio segment. Later audio cannot fill in that segment. Empty audio produces no new frames or markers, and no end-of-input signal is required. Only committed actions split user turns. Each query temporarily appends the start of the model turn and an empty thought channel. Only the canonical action line is written back to history, once. The generation branch is not spliced back in.

For example, suppose 3201 samples arrive, followed by 639 more:

- If only waits, invalid answers, interrupts or empty ticks intervene, with no report or new image, the two packets form 6 complete frames without permanent padding. The final prefix should be identical to that obtained by sending all the samples at once.
- If a report or new image arrives in between, all 3201 earlier samples must stay before that event. The last frame is permanently padded with 639 zeros. The later 639 samples start a new segment. Even if there is just one sample and the next tick contains only a report, that sample cannot move past the report.
- If the first tick commits a click, the 3201 samples are already sealed at the click. Later reports and images do not count that padding again. If the first tick waits and the second tick changes the image, receives 639 samples and commits a click, two segments are sealed in that second tick: 639 zeros before the image and 1 zero before the action. These cases check only causal order and replay consistency. They need not be equivalent to a continuous waveform with no intervening events.

At every tick and for every generated token, the official `create_masks_for_generate` builds the masks, which are then passed explicitly to the same model's `forward`. With `use_cache=False`, the key-value cache is never reused, cropped or rolled back. Global layers attend only to the past. Local layers allow bidirectional attention only within a single image that has arrived in full. The default budget is 1120 visual positions per image and 4096 context positions in total, including 32 reserved for generation (text terminator included). Exceeding the total budget returns `context_limit` rather than discarding earlier evidence. Thinking is disabled and decoding is greedy. Text terminator checks are independent of whether the last audio packet has arrived.

## Coverage across three development recordings

**The short text contract lets both references answer on the typing tick. On the next tick, the fourth image pushes Gemma past its context budget.** The three episodes contain 91 ticks and 8 actions that advance the task. The real processors ran serially on a single CPU thread without loading model weights. Each tick supplied only the microphone waveform, original images, delivered reports and committed history available up to that point. Only after input verification did the label for that tick drive the response double. An unsupported action or limit overrun stopped the episode. No action was skipped to keep feeding reports.

| Experimental condition | Ticks where the response double could be called | Task-advancing actions that could be replayed |
| --- | ---: | ---: |
| `b243716`, default contract for both | 80/91 (79.64%–93.11%) | 6/8 (40.93%–92.85%) |
| `0be7e44`, only short text enabled, Qwen3-Omni | 91/91 (95.95%–100%) | 8/8 (67.56%–100%) |
| `0be7e44`, only short text enabled, Gemma at the default 4096 | 81/91 (80.94%–93.92%) | 7/8 (52.91%–97.76%) |
| `0be7e44`, short text still enabled, only Gemma's context changed to 8192 | 91/91 (95.95%–100%) | 8/8 (67.56%–100%) |

The original contract verified inputs for 81 ticks. The short text action at 5.4 seconds was unsupported, so the double was not called on that tick. After enabling short text, the audio, images, reports and prior actions remained unchanged for each of those 81 ticks. The only input change was one extra prompt line, adding 39 positions on each side. At 5.6 seconds, the typing report and the fourth image arrived. Gemma needed 4877 input positions plus 32 reserved generation positions, exceeding 4096 by 813 positions. Only preprocessing completed on that tick; no generation took place.

The last row is an independent control replayed from the beginning by constructing `Policy(processor, net, short_type=True, context=8192)` directly. `context` is not a `factory` parameter. Nor does 8192 represent the context limit of the real weights. Images, audio, history and generation budget were unchanged. The processor tensor digests were identical for all 82 ticks common to the two Gemma conditions, including the tick that exceeded the limit.

Parentheses show Wilson 95% intervals for directional guidance only. Ticks and actions within the three episodes are not independent. Coverage establishes only that the input fits and the contract can express the demonstrated action. It does not tell us whether the model can type correctly, stop in time or complete the task. Waiting in a recording is not `finish`.

At 5.4 seconds, the tick of the unsupported typing action, the original contract left 370 positions for Gemma after reserving space for the answer, and 25,727 for Qwen3-Omni.

At `43e92dd` (December 19, 2026) we checked the inputs of the 4 training pilot recordings in the same way, with 1,120 positions per image, 32 reserved for the answer and no pretrained weights loaded. A context of 4,096 fits 1 complete episode (41 ticks), and 8,192 fits 2 (81 ticks in all). The third is blocked only by length: it has 7 new images and peaks at 8,340 input positions, 8,372 with the reserve. In the fourth, the contract rejected `say` on tick 17 at only 3,647 positions, so a longer context doesn't help there. The raw records are kept outside the repository.

## Offline reruns

From `server`, the existing repository environment can run just the lightweight doubles and the unchanged full-instruction regression tests:

```sh
PYTHONPATH=src python -m pytest -q tests/test_ceiling_gemma_prefix.py tests/test_ceiling_gemma_av.py
```

The real-processor tests use a verified separate environment and the local processor, tokenizer, template and generation configuration from `google/gemma-4-12B-it@43c9d014b231474fa7212dbb48a762566c2b255d`. No weights are required. Set `OD_GEMMA_PROCESSOR` to the absolute path of that directory. Ordinary test runs skip this group if the variable is unset. The measured environment was Python 3.12.3, transformers 5.17.0, torch 2.8.0, tokenizers 0.23.3 and NumPy 1.26.4, with one CPU thread and no GPU. The following command uses an interpreter that already has these dependencies:

```sh
export OD_GEMMA_PROCESSOR=/absolute/local/processor
export CUDA_VISIBLE_DEVICES='' HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=1
python -I -B - "$PWD" <<'PY'
import pathlib, sys, unittest, torch
torch.set_num_interop_threads(1)
server = pathlib.Path(sys.argv[1]).resolve()
sys.path[:0] = [str(server / p) for p in ('src', 'tools', 'tests')]
from test_ceiling_gemma_prefix_cpu import UnifiedCPU
suite = unittest.defaultTestLoader.loadTestsFromTestCase(UnifiedCPU)
result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(not result.wasSuccessful() or bool(result.skipped))
PY
```

The tests use the official `Gemma4UnifiedForConditionalGeneration` with two randomly initialized layers, hidden width 16, seed 2026 and single precision. The interleaving test budgets 70 positions per image and records the input embeddings received by the language backbone, actual masks, hidden states and first-token scores directly. With no intervening events, delivering 3841 samples all at once or in packets produced elementwise identical final inputs, hidden states and scores. When the new image, report and subsequent audio all changed, the input before the action and the hidden state at the earlier action stayed unchanged within test tolerance, while later scores changed. Specified tokens triggered the history branches for legal actions and refusals. The random model did not learn those actions. Separate checks covered generation without a prescribed answer, interruption at the first token, 480001 samples spanning segments and the context limit.

**Do not treat default full-instruction generation and the explicit masks here as the same experimental condition.** The first step was checked with thinking enabled and disabled on the same random model, one synthetic image, 640 samples, the original full-instruction prompt and a budget of 1120 (1100 valid image patches). Default `generate` actually used a dynamic cache. Compared with the explicit path, its global layers had 604450 additional attention edges to later positions within the same image, and its local layers had 2926 additional edges back beyond the sliding window within that image. Maximum absolute differences in first-token scores were about `7.30e-7` and `1.15e-6`, respectively, with the same top token. The differences concern only a complete image already received. They do not imply access to future ticks, and differences between the two paths cannot be counted as streaming loss. These are structural checks on fixed inputs, not measurements of task success, real-model capabilities or latency.
