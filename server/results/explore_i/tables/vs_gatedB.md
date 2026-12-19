| Condition | Episodes | Success at the end | Done at some point | Done then lost | Commands after done (episodes with any) | Commands / episode | Mean time of the last command after the request (s) | Median first command (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gatedB | 320 | 211/320 = 66% [61%, 71%] | 238/320 = 74% [69%, 79%] | 27/238 = 11% [8%, 16%] | 1666 in 87/320 | 22.4 | 7.1 | 0.55 |
| reminder | 320 | 208/320 = 65% [60%, 70%] | 212/320 = 66% [61%, 71%] | 4/212 = 2% [1%, 5%] | 172 in 24/320 | 9.7 | 2.4 | 0.54 |
| judge | 320 | 213/320 = 67% [61%, 72%] | 214/320 = 67% [62%, 72%] | 1/214 = 0% [0%, 3%] | 155 in 23/320 | 3.5 | 2.0 | 0.53 |
| strict | 320 | 212/320 = 66% [61%, 71%] | 213/320 = 67% [61%, 72%] | 1/213 = 0% [0%, 3%] | 198 in 24/320 | 3.9 | 2.2 | 0.57 |
| loop | 320 | 230/320 = 72% [67%, 77%] | 233/320 = 73% [68%, 77%] | 3/233 = 1% [0%, 4%] | 178 in 24/320 | 3.4 | 2.2 | 0.60 |
| judgeloop | 320 | 213/320 = 67% [61%, 72%] | 213/320 = 67% [61%, 72%] | 0/213 = 0% [0%, 2%] | 200 in 21/320 | 3.2 | 2.0 | 0.60 |
| confirm | 320 | 225/320 = 70% [65%, 75%] | 227/320 = 71% [66%, 76%] | 2/227 = 1% [0%, 3%] | 266 in 31/320 | 3.9 | 2.5 | 0.59 |
| strictloop | 320 | 206/320 = 64% [59%, 69%] | 206/320 = 64% [59%, 69%] | 0/206 = 0% [0%, 2%] | 139 in 21/320 | 3.0 | 1.8 | 0.56 |
| repeat | 320 | 227/320 = 71% [66%, 76%] | 230/320 = 72% [67%, 77%] | 3/230 = 1% [0%, 4%] | 88 in 16/320 | 5.2 | 1.3 | 0.45 |

| Condition | Stop decisions | Wrong stops (task not done at that moment) | Episodes that were stopped and never done | Continue decisions | Missed stops (task already done) | Answers vetted | Dropped | Dropped while not done | Median policy call (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| reminder | 0 in 0 episodes | 0/0 | 0 | 884 | 375/884 = 42% [39%, 46%] | 873 | 0 | 0/0 | 0 |
| judge | 228 in 228 episodes | 65/228 = 29% [23%, 35%] | 65 | 155 | 46/155 = 30% [23%, 37%] | 315 | 0 | 0/0 | 218 |
| strict | 225 in 225 episodes | 65/225 = 29% [23%, 35%] | 64 | 147 | 65/147 = 44% [36%, 52%] | 332 | 0 | 0/0 | 224 |
| loop | 12 in 12 episodes | 8/12 = 67% [39%, 86%] | 6 | 314 | 190/314 = 61% [55%, 66%] | 510 | 104 | 39/104 = 38% [29%, 47%] | 7 |
| judgeloop | 221 in 221 episodes | 61/221 = 28% [22%, 34%] | 61 | 54 | 28/54 = 52% [39%, 65%] | 236 | 19 | 4/19 = 21% [9%, 43%] | 250 |
| confirm | 16 in 16 episodes | 9/16 = 56% [33%, 77%] | 8 | 415 | 267/415 = 64% [60%, 69%] | 611 | 88 | 40/88 = 45% [35%, 56%] | 7 |
| strictloop | 207 in 207 episodes | 58/207 = 28% [22%, 34%] | 58 | 45 | 27/45 = 60% [45%, 73%] | 214 | 22 | 7/22 = 32% [16%, 53%] | 221 |
| repeat | 0 in 0 episodes | 0/0 | 0 | 632 | 284/632 = 45% [41%, 49%] | 631 | 134 | 48/134 = 36% [28%, 44%] | 0 |

Paired against `gatedB` (same task and repetition):

| Condition | Pairs | Success only here | Success only in the reference | McNemar p | Done at some point only here | only in the reference | p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| reminder | 320 | 38 | 41 | 0.822 | 13 | 39 | 0.000 |
| judge | 320 | 39 | 37 | 0.909 | 12 | 36 | 0.001 |
| strict | 320 | 41 | 40 | 1.000 | 14 | 39 | 0.001 |
| loop | 320 | 39 | 20 | 0.018 | 14 | 19 | 0.487 |
| judgeloop | 320 | 39 | 37 | 0.909 | 12 | 37 | 0.000 |
| confirm | 320 | 40 | 26 | 0.109 | 15 | 26 | 0.117 |
| strictloop | 320 | 37 | 42 | 0.653 | 11 | 43 | 0.000 |
| repeat | 320 | 41 | 25 | 0.064 | 14 | 22 | 0.243 |
