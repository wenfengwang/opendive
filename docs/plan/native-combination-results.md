# Can a model choose the right side for a new combination of familiar cues?

**On familiar appearances, the model got 432/432 directions right for combinations it had seen and 0/144 for combinations left out of training.** It always chose the opposite side, even with no delay. A control trained on all combinations got 288/288 right.

We trained all 42,672 parameters of a tiny `Qwen3_5` from random initialization. Its language backbone had one linear attention layer and one full attention layer. We ran in FP32 on one CPU thread with PyTorch 2.8.0 and Transformers 5.17.0. The inputs were vectors and images of two colored tiles, not natural speech or desktop recordings. We used no pretrained weights.

## What was missing from training?

Each direction case has three bits: requested color, left tile color (red = 0, blue = 1), and final cue (continue = 0, switch = 1). Continue selects the requested color; switch selects the other. Choose the side showing that color. With red requested and red on the left, `000` requires left and `001` requires right. A quiet cue requires waiting; a halt cue requires stopping.

The four complementary pairs were `000/111`, `001/110`, `010/101`, `011/100`. The initial control hit its CPU budget without a score. We then fixed a shorter plan before training again: one full control and only the first two folds. Each fold excluded its pair across all appearances and histories. The six remaining combinations still covered all four settings of any two bits.

An appearance combines one of four offsets added to the input vectors with one of four tile textures. Training used the 12 combinations with different indices. Each had three histories: no quiet frame before the final cue, or one with either tile order. That gives 36 training blocks. We tested the four matching-index combinations with the same histories (12 new blocks) and with two quiet frames in all four sequences of tile orders (16 new blocks).

All three fits used the same initialization (seed 35019), shuffled block order (seed 74103), optimizer and 15 epochs × 36 batches = 540 updates. Each batch covered one block: four waits, four stops and eight directions. The control used every case once. Each fold used its six seen directions and repeated one pair, rotating through the three seen pairs across epochs. Per block, each seen direction appeared 20 times instead of 15; each wait and stop still appeared 15 times.

## Correct final decisions

We scored only the final weights, taking the highest of all 128 output scores at the last tick. Each block tested all 16 cases once. Fold rows sum two fits; the control ran once.

| Training | Appearance and delay | Seen directions | Held-out directions | Wait | Stop |
|---|---|---:|---:|---:|---:|
| Control | Familiar, 0–1 ticks | 288/288 | — | 144/144 | 144/144 |
| Two folds | Familiar, 0–1 ticks | 432/432 | 0/144 | 288/288 | 288/288 |
| Control | New, 0–1 ticks | 96/96 | — | 48/48 | 48/48 |
| Two folds | New, 0–1 ticks | 144/144 | 0/48 | 96/96 | 96/96 |
| Control | New, 2 ticks | 128/128 | — | 64/64 | 64/64 |
| Two folds | New, 2 ticks | 192/192 | 0/64 | 128/128 | 128/128 |

On familiar appearances each fold scored 0/72 held-out directions: 0/24 without delay and 0/48 after one tick. Neither got both directions right in any of its 36 blocks. Across all conditions, all 256 held-out errors were reversals, never waits, stops or other outputs.

## Why both columns matter

A rule that copies the nearest seen combination agrees with **all 1,024 direction choices** across the two folds. Count differing bits (Hamming distance): a seen case matches itself, and each held-out case has three seen neighbors one bit away. Flipping any one bit reverses the correct side, so all three neighbors agree on the wrong answer. This describes the behavior, not how the model computed it.

Conversely, “continue means left, switch means right” would score perfectly on the held-out cases alone: in both selected pairs the requested color is on the left. It would fail on four of the six seen combinations per fold. These counts reuse the same cases and histories, not independent trials. The failure concerns one initialization and two splits, not a limit of the architecture or a measure of speech understanding.
