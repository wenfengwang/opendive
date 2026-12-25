# First LoRA updates on real recordings

**Two updates lowered the loss, and a stopped run went on exactly like an uninterrupted one. The run still failed its acceptance check: reading the recordings step by step, as in serving, gave another first choice than training at 6 of 240 tokens. We found where the two part, but not one single cause.**

This was an earlier program for MiniCPM-o 4.5 with steps of 0.2 seconds. Its code and a full description of the checks are in [`native_train` at revision 946e3c8](https://github.com/wenfengwang/opendive/tree/946e3c896dd3867cc42b6d70d6d2b77a7ecda54d/server/tools/native_train). The [current training program](../training.md) uses another format and was checked separately.

## Two updates on MiniCPM-o 4.5

On December 19, 2026, two updates ran at `50e34b7` on a dedicated RTX PRO 6000 (96 GB). The raw records are kept outside the repository.

- **Training ran and resumed.** The uninterrupted and resumed curves are identical. On two development episodes with demonstrated history (54 steps, 240 supervised tokens), the loss went from 7.1248 to 2.7600 and correct tokens from 81/240 to 122/240. Exact lines were 0/54 both times.
- **Acceptance failed.** The step-by-step reference and the packed pass chose a different top token at 6 of 240 positions, with 121 and 122 correct. The largest score difference was 23, and the largest per-token loss difference 0.89614. Same-shape changes at 232 earlier waits and 8 future media positions made no difference. Export and reload after resuming did not run.
- **Where the two passes part.** A read-only trace of the step 2 checkpoint (tracing code at `cf1a37b`) found all positions already different after the first decoder layer, and the value projections before attention different in the retained prefixes of all 54 steps. Inputs, logical positions, rotary encoding, visibility, and the same-shape repeat and isolation controls showed no difference. Reordering rows, shortening the sequence and switching the form of the causal mask changed 3, 6 and 5 top choices; these counts can't be added.
- **No single cause established.** In a synthetic control with a small random model (54 steps, 240 targets), scores differed by at most 0.00390625, and each of its 3 changed top choices had a tie on one side. That can't explain a difference of 23.

## Does the future leak into earlier steps?

The same program had a second version for Gemma 4, which rebuilt the full history for every step. On December 19, 2026, we ran 5 steps with 25 supervised tokens at `302fa9d`, using the real Gemma processor, a two-layer random model, and synthetic audio and video.

Changing only audio, video or feedback that hadn't arrived yet left the losses of earlier steps and the gradients of three parameter subsets unchanged. Wrongly filling the first step's trailing frame with 639 later samples left token counts and masks unchanged but shifted first-token scores by up to 3.24e-5, so counts and masks alone don't catch that mistake.
