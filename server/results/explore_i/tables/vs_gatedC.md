| Condition | Episodes | Success at the end | Done at some point | Done then lost | Commands after done (episodes with any) | Commands / episode | Mean time of the last command after the request (s) | Median first command (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gatedC | 320 | 201/320 = 63% [57%, 68%] | 232/320 = 72% [67%, 77%] | 31/232 = 13% [10%, 18%] | 1668 in 97/320 | 22.2 | 6.9 | 0.54 |
| retry | 320 | 224/320 = 70% [65%, 75%] | 231/320 = 72% [67%, 77%] | 7/231 = 3% [1%, 6%] | 331 in 24/320 | 9.2 | 2.6 | 0.58 |

| Condition | Stop decisions | Wrong stops (task not done at that moment) | Episodes that were stopped and never done | Continue decisions | Missed stops (task already done) | Answers vetted | Dropped | Dropped while not done | Median policy call (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| retry | 0 in 0 episodes | 0/0 | 0 | 990 | 506/990 = 51% [48%, 54%] | 981 | 103 | 30/103 = 29% [21%, 39%] | 0 |

Paired against `gatedC` (same task and repetition):

| Condition | Pairs | Success only here | Success only in the reference | McNemar p | Done at some point only here | only in the reference | p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| retry | 320 | 45 | 22 | 0.007 | 18 | 19 | 1.000 |
