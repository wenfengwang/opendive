| Condition | Episodes | Success at the end | Done at some point | Done then lost | Commands after done (episodes with any) | Commands / episode | Mean time of the last command after the request (s) | Median first command (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| valGated | 320 | 208/320 = 65% [60%, 70%] | 236/320 = 74% [69%, 78%] | 28/236 = 12% [8%, 17%] | 1512 in 83/320 | 21.6 | 6.7 | 0.54 |
| valLoop | 320 | 234/320 = 73% [68%, 78%] | 235/320 = 73% [68%, 78%] | 1/235 = 0% [0%, 2%] | 208 in 27/320 | 3.3 | 1.9 | 0.58 |
| valRetry | 320 | 226/320 = 71% [65%, 75%] | 228/320 = 71% [66%, 76%] | 2/228 = 1% [0%, 3%] | 222 in 20/320 | 8.7 | 2.9 | 0.58 |

| Condition | Stop decisions | Wrong stops (task not done at that moment) | Episodes that were stopped and never done | Continue decisions | Missed stops (task already done) | Answers vetted | Dropped | Dropped while not done | Median policy call (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| valLoop | 16 in 16 episodes | 7/16 = 44% [23%, 67%] | 6 | 309 | 206/309 = 67% [61%, 72%] | 479 | 95 | 36/95 = 38% [29%, 48%] | 7 |
| valRetry | 0 in 0 episodes | 0/0 | 0 | 1080 | 384/1080 = 36% [33%, 38%] | 1064 | 97 | 19/97 = 20% [13%, 29%] | 0 |

Paired against `valGated` (same task and repetition):

| Condition | Pairs | Success only here | Success only in the reference | McNemar p | Done at some point only here | only in the reference | p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| valLoop | 320 | 41 | 15 | 0.001 | 16 | 17 | 1.000 |
| valRetry | 320 | 40 | 22 | 0.030 | 12 | 20 | 0.215 |

| Condition | single: success / done at some point | multi: success / done at some point | scroll: success / done at some point | dynamic: success / done at some point |
| --- | --- | --- | --- | --- |
| valGated | 108/140 = 77% [70%, 83%] / 133 | 47/100 = 47% [38%, 57%] / 50 | 18/40 = 45% [31%, 60%] / 18 | 35/40 = 88% [74%, 95%] / 35 |
| valLoop | 133/140 = 95% [90%, 98%] / 134 | 52/100 = 52% [42%, 62%] / 52 | 12/40 = 30% [18%, 45%] / 12 | 37/40 = 92% [80%, 97%] / 37 |
| valRetry | 130/140 = 93% [87%, 96%] / 131 | 49/100 = 49% [39%, 59%] / 50 | 15/40 = 38% [24%, 53%] / 15 | 32/40 = 80% [65%, 90%] / 32 |

success at the end (done at some point)

| Task | valGated | valLoop | valRetry |
| --- | --- | --- | --- |
| calc_sum_en | 8/10 (10) | 9/10 (9) | 9/10 (10) |
| calc_sum_zh | 6/10 (7) | 7/10 (7) | 8/10 (8) |
| dyn_dialog_en | 5/10 (5) | 7/10 (7) | 2/10 (2) |
| dyn_dialog_zh | 10/10 (10) | 10/10 (10) | 10/10 (10) |
| dyn_slide_en | 10/10 (10) | 10/10 (10) | 10/10 (10) |
| dyn_slide_zh | 10/10 (10) | 10/10 (10) | 10/10 (10) |
| editor_line_en | 10/10 (10) | 10/10 (10) | 10/10 (10) |
| editor_line_zh | 10/10 (10) | 10/10 (10) | 10/10 (10) |
| files_open_en | 10/10 (10) | 9/10 (9) | 10/10 (10) |
| files_open_zh | 6/10 (6) | 6/10 (6) | 5/10 (5) |
| form_name_en | 5/10 (5) | 7/10 (7) | 4/10 (4) |
| form_name_zh | 8/10 (8) | 9/10 (9) | 8/10 (8) |
| form_reset_en | 10/10 (10) | 10/10 (10) | 9/10 (9) |
| form_reset_zh | 10/10 (10) | 10/10 (10) | 9/10 (9) |
| form_send_en | 10/10 (10) | 10/10 (10) | 9/10 (9) |
| form_send_zh | 10/10 (10) | 10/10 (10) | 10/10 (10) |
| long_accept_en | 10/10 (10) | 10/10 (10) | 8/10 (8) |
| long_accept_zh | 8/10 (8) | 2/10 (2) | 7/10 (7) |
| settings_dark_en | 8/10 (8) | 9/10 (9) | 10/10 (10) |
| settings_dark_zh | 9/10 (10) | 10/10 (10) | 10/10 (10) |
| shop_add_en | 0/10 (10) | 10/10 (10) | 10/10 (10) |
| shop_add_zh | 7/10 (10) | 10/10 (10) | 10/10 (10) |
| shop_checkout_en | 9/10 (9) | 10/10 (10) | 9/10 (9) |
| shop_checkout_zh | 10/10 (10) | 10/10 (10) | 10/10 (10) |
| shop_sort_en | 0/10 (0) | 0/10 (0) | 0/10 (0) |
| shop_sort_zh | 0/10 (0) | 0/10 (0) | 0/10 (0) |
| table_delete_en | 0/10 (0) | 0/10 (0) | 0/10 (0) |
| table_delete_zh | 0/10 (0) | 0/10 (0) | 0/10 (0) |
| todo_add_en | 0/10 (0) | 0/10 (0) | 0/10 (0) |
| todo_add_zh | 0/10 (0) | 0/10 (0) | 0/10 (0) |
| todo_check2_en | 9/10 (10) | 10/10 (10) | 9/10 (10) |
| todo_check2_zh | 0/10 (10) | 9/10 (10) | 10/10 (10) |
