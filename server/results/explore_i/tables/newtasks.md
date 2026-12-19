### New tasks: the timed diagnostics and the latency ladder

The ten timed tasks of H that are not in the headline set and that no choice here was based on (the fast slider and the banner in both languages, the dialog open for 1.1, 1.4 and 1.7 s, the slider at 150, 220 and 300 px/s), 10 repetitions each, gated configuration with and without the two rules. They are tasks where waiting matters more than stopping, so they test that a rule does no harm.

| Condition | Episodes | Success at the end | Done at some point | Done then lost | Commands after done (episodes with any) | Commands / episode | Mean time of the last command after the request (s) | Median first command (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| newGated | 100 | 50/100 = 50% [40%, 60%] | 50/100 = 50% [40%, 60%] | 0/50 = 0% [0%, 7%] | 1153 in 33/100 | 18.4 | 12.9 | 0.59 |
| newLoop | 100 | 55/100 = 55% [45%, 64%] | 55/100 = 55% [45%, 64%] | 0/55 = 0% [0%, 7%] | 487 in 43/100 | 7.8 | 13.0 | 0.60 |
| newRetry | 100 | 54/100 = 54% [44%, 63%] | 54/100 = 54% [44%, 63%] | 0/54 = 0% [0%, 7%] | 834 in 35/100 | 12.7 | 10.2 | 0.59 |

Paired against `newGated`:

| Condition | Pairs | Success only here | Success only in the reference | McNemar p | Done at some point only here | only in the reference | p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| newLoop | 100 | 13 | 8 | 0.383 | 13 | 8 | 0.383 |
| newRetry | 100 | 18 | 14 | 0.597 | 18 | 14 | 0.597 |

Success at the end (done at some point):

| Task | newGated | newLoop | newRetry |
| --- | --- | --- | --- |
| diag_banner_en | 0/10 (0) | 0/10 (0) | 0/10 (0) |
| diag_banner_zh | 0/10 (0) | 0/10 (0) | 0/10 (0) |
| diag_slide_fast_en | 9/10 (9) | 9/10 (9) | 10/10 (10) |
| diag_slide_fast_zh | 2/10 (2) | 5/10 (5) | 6/10 (6) |
| ladder_dialog_1100_en | 5/10 (5) | 4/10 (4) | 2/10 (2) |
| ladder_dialog_1400_en | 4/10 (4) | 6/10 (6) | 5/10 (5) |
| ladder_dialog_1700_en | 2/10 (2) | 3/10 (3) | 4/10 (4) |
| ladder_slide_150_en | 9/10 (9) | 10/10 (10) | 10/10 (10) |
| ladder_slide_220_en | 9/10 (9) | 9/10 (9) | 8/10 (8) |
| ladder_slide_300_en | 10/10 (10) | 9/10 (9) | 9/10 (9) |


Neither rule changes the result (55 and 54 of 100 against 50; 13 and 18 episodes won against 8 and 14 lost, p = 0.38 and 0.60), and "done, then lost" is 0 in all three: nothing here is done and then undone. `diag_banner` (the banner that appears 3 s after the request) fails in every condition because the model answers `none` before the banner exists. Compared with H's ungated live runs the gated runs reach 5 of 10 on the 1.1 s dialog (H: 0 of 10) and 2 of 10 on the 1.7 s dialog (H: 9 of 10), which is a different load and a different batch and says nothing about the gate by itself.
