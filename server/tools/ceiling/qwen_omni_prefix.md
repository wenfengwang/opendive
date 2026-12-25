# Qwen3-Omni: decisions from the prefix received so far

This offline research path asks whether the model can propose an action now, given only the audio, screens and reports that have actually arrived so far. It uses the same read-only local snapshot, version, loading checks, coordinates and single-action grammar as the [full-instruction comparison](qwen_omni.md). It is neither connected to the product backend nor an adapter for the full-instruction CLI. There is no executor, and `finish` does not mean the task succeeded.

## Calling the policy at each tick

In the separate environment for the full-instruction comparison, add `server/src` and `server/tools` to the Python search path. `snapshot` is the verified, complete local snapshot. The observer supplies `arrivals` one at a time in actual arrival order, without task text, answers, end-of-utterance signals or future audio.

```python
from pathlib import Path
from ceiling.qwen_omni_prefix import factory
from sd_server.native.layout import Step

new_policy = factory(Path(snapshot))  # Episodes share one Thinker and run serially
policy = new_policy()                 # Start a fresh history for each episode
for samples, new_frame, reports in arrivals:
    decision = policy.decide(Step(samples, new_frame, tuple(reports)))
    print(decision)
    if decision['line'] == 'finish':
        break
```

- `samples` is a one-dimensional 16 kHz mono float32 array of new samples for this tick, not the cumulative waveform. Pass a zero-length array when there is no audio. An empty packet does not signal the end. `new_frame` is a newly received 1280×720 RGB image or `None`. `reports` may contain only action reports that have arrived, not grading results. The original pixels and waveform are copied so later changes by the caller cannot rewrite the past.
- `Step` has no timestamps within a tick. The order within one tick follows `native.layout`: reports, new image, audio, decision. If a batch of audio arrives before the image, send the audio first and the image next; do not combine them into one tick. The observer must supply actual new frames as they arrive. Do not infer that an action completed or present an old screen recording as the result of a new action.
- The default contract is unchanged: `line` can only be `<wait>`, `click X,Y`, `scroll DY`, `finish` or `None`. `raw` keeps only the final answer. Terminators, thinking markers and commands undergo the same checks as in the full-instruction comparison. Only valid actions enter the assistant history. A wait, invalid output, multiple commands, truncation or cancellation via `policy.interrupt()` leaves the answer uncommitted. Observations already received remain in place. With no new observations, no image yet or at most 200 real samples in total, the result is `evaluated=False`, `line=None`. This is not a model decision to wait. Also check `invalid`, `truncated`, `interrupted`, `stop_reason` and `boundary_error`.
- Each episode allows at most 480000 real samples (30 seconds). The context limit is the smaller of 32768 and the model limit, with 4096 positions reserved for output. Invalid or incomplete input or a limit overrun closes the episode. Do not crop, skip ticks or reset to continue. Generation truncation rejects only that output. Each tick has a cooperative 120-second deadline checked after preprocessing, between generation steps, after generation returns and after the final decoding checks. It cannot forcibly stop an operator already running. `interrupt()` and action commit share a lock. If cancellation wins or the deadline has passed at commit time, no action is returned and nothing is written to the assistant history. Even `finish` will not close the episode in that case. A commit that wins cannot be undone retroactively. The next tick starts a fresh timer and clears the interrupt. This is not a real-time scheduler.

## Optional short text input

For offline research only. Never execute these actions on a real system. Only `factory(Path(snapshot), short_type=True)` or direct construction with `PrefixPolicy(processor, generate, context=limit, short_type=True)` enables the single-line command `type "TEXT"` in addition to the original actions. The double quotes must enclose 1 to 6 ASCII letters, digits, hyphens or Han characters in U+4E00 through U+9FFF. The command denotes appending text at the current focus. It does not change the full-instruction contract.

Select the prompt and valid grammar together before generation. Do not enable an action after seeing the answer. Only a complete action that passes terminator and boundary checks is written to history, exactly once. Never extract an action from a refusal, truncated answer or interrupted answer. For a same-task comparison with Gemma, see [coverage across three development recordings](gemma_prefix.md#coverage-across-three-development-recordings).

## Where audio falls relative to actions

Each new image, report and committed action fixes the cutoff for the audio preceding it. Between events, recompute the entire continuous audio segment from the prefix received so far. Waiting alone does not split a segment. Each real sample belongs to exactly one interval in a given model input. Never append historical audio again as new speech. All earlier images and actions stay in their original positions rather than resending a request with only the latest image. Generate once independently per tick. Do not use later arrivals to reassess an earlier tick.

Process each segment independently with the native processor. Right-pad with zeros to a multiple of the 160-sample hop and at least 320 samples. This avoids reflection-padding errors with a 400-sample analysis window and keeps samples from an incomplete final hop from falling outside the last valid window. Padding is used only to encode that segment and does not advance the real sample clock. Extract features first, then pad the matrices for transfer and mask out the padding. With SDPA (scaled dot-product attention), directly concatenating segments in the pinned audio tower lets later segments influence earlier ones. Even within a single language forward pass, call the audio tower independently for each segment, then concatenate its outputs in the original order.

An unsealed segment can change earlier features even when it adds no language positions, because of the final window, amplitude normalization across the segment, convolution and bidirectional attention. Appending only the tail based on the previous position count is not valid. Neither is reusing a decoding cache that depends on that segment. Sealed segments no longer grow. This reference implementation still recomputes all segments, images and the language prefix, with no caching across ticks. With frequent screen changes, restarting the acoustic time grid adds positions and changes the representation. **This is not equivalent to encoding a single continuous waveform.**

Each call returns `start_sample`, `audio_samples`, a digest of the cumulative little-endian waveform, a digest of the current pixels, whether the image is new, a report digest (when reports are present), the input position count and a token digest. In `audio_spans`, `start:end` is a real-sample interval with an inclusive start and exclusive end. Each span also records the number of padding zeros, spectrogram frames, acoustic positions and a feature digest. `prepare_ms` measures input preparation; `inference_ms` includes tensor transfer and generation. Matching token digests do not imply matching audio or images.

## Scope of offline verification

The audiovisual measurements below are from `7777454` and do not cover the later fix for interrupts at the commit point. The setup used Transformers 4.57.6 and PyTorch 2.8.0+cu128 on a shared host, with a single CPU thread and no GPU. It used the real local processor, vocabulary and multimodal position calculation. The audio tower was a small random model with 4160 parameters and a fixed seed of 217. A constrained test double supplied the answers. No real weights were loaded, no vision tower or language model ran and no desktop was operated. These checks cover only inputs and causal boundaries. They say nothing about comprehension, task completion rates or actual inference speed.

Both conditions used the same three waveforms (54880, 22560 and 46720 samples), reading at most 3200 samples at a time with no end marker, for 41 ticks per condition. All three clips ran to completion in each condition (descriptive Wilson 95% interval by clip: 43.9%–100%, a small nonrandom sample). Every decision simulated a wait. Only the arrival frequency of synthetic screens changed. The table sums the three clips directly for each condition. Overlapping prefixes are not independent trials, and each timing is a single observation.

| Screen arrival | Total images processed | Total input positions | Acoustic positions summed over the three final ticks | Extra zero samples | Input preparation time only |
| --- | ---: | ---: | ---: | ---: | ---: |
| Image on the first tick only | 41 | 43158 | 102 | 0 | 2.80 seconds |
| New image every tick | 327 | 296112 | 118 | 160 | 30.11 seconds |

Both conditions checked the cumulative digest and nonoverlapping intervals of all 124160 original samples tick by tick. With a new image every tick, the 160-sample tail packet received another 160 zeros. Across the three final ticks, 181 of the 776 comparable spectrogram frames differed by more than `1e-5` in at least one channel. Covering every original sample does not mean segmentation is lossless.

On December 19, 2026, we checked this two more ways, without pretrained weights. On the same three synthetic waveforms, each of the 38 tick-by-tick appends changed what had been the last frame. Gemma 4 12B keeps fully received audio at 640-sample frame boundaries, so only its unfinished frame has to be buffered. In the three development pilot recordings, the spectrograms of all 24 segmented prefixes differed from continuous encoding, and 7 of them also had a different number of acoustic positions. The raw records are kept outside the repository.

In a separate synthetic intervention, a click was committed after 3201 samples. The subsequent report, image and 639 audio samples were then varied. Across the two continuations, the earlier prompt tokens, three-axis positions, preprocessed values for the old image and first three random-tower outputs were unchanged. The one new acoustic output changed. Bypassing isolation and concatenating directly changed all of the first three outputs. If the first tick only waited and there was no image change or report, adding 639 samples still left three positions, but all three values changed. A separate check changed only the last sample of isolated tail segments of 1, 160 and 639 samples. In all three cases, this could change the segment's spectrogram and random-tower output. That does not guarantee distinguishability for arbitrary audio or a real model.
