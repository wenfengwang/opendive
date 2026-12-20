# Can the model recover from a mistake on a multi-step task by looking at the new screen?

**Two historical batches of turn-based Qwen3-Omni logs provide no clear evidence.** On two- and three-step tasks, most successful trials drew their actions from the same frame. Not one trial with an executed error before the goal was first reached ended in success. This does not prove that the model cannot recover, nor is it a native full-duplex result.

I recomputed the results for the [first batch](../../server/results/explore_h/live.jsonl.gz) (archived at `a80a26e`) and the [rerun](../../server/results/explore_i/packed/base.jsonl.gz) (`13eeb05`). Both used Qwen3-Omni-30B-A3B-Instruct on a shared RTX PRO 6000 Blackwell, with silence as the trigger, client-side blocking of stale actions and no separate completion judge. In each batch, `multi` comprised four kinds of local web task and one desktop editor task, each repeated ten times in English and ten times in Chinese. Counts are by trial. Brackets give Wilson 95% intervals; because tasks and recordings were repeated, the intervals are only a rough guide.

| Two- and three-step tasks | First batch | Rerun |
| --- | ---: | ---: |
| Successful final state (original score) | 55/100 [45.2%, 64.4%] | 49/100 [39.4%, 58.7%] |
| Among successes, multiple actions before reaching the goal came from the same frame | 51/55 [82.7%, 97.1%] | 47/49 [86.3%, 98.9%] |
| Error before first reaching the goal, then successful final state | 0/33 [0%, 10.4%] | 0/35 [0%, 9.9%] |
| Reached the goal, then executed an action graded wrong | 15/56 [17.0%, 39.6%] | 20/51 [27.0%, 52.9%] |
| Successful final state and no such post-goal action recorded | 41/100 [31.9%, 50.8%] | 31/100 [22.8%, 40.6%] |

The last row is an intersection, not a revised score, and does not mean **no side effects**. Of the trials with an executed error after reaching the goal, 14 and 18, respectively, still ended in success. The checker verifies only the specified state; it cannot rule out actions whose execution was not confirmed.

## What was the first error?

Among trials with an executed error before first reaching the goal, the first error was `wrong_text` in **27/33 [65.6%, 91.4%]** in the first batch and **29/35 [67.3%, 91.9%]** in the rerun. The remaining first errors, by trial, were a missed click (`off_target`) in 4 each, a repeated action (`duplicate`) in 1 each, a wrong key (`wrong_key`) in 1 and 0, respectively, and an action when none was needed (`no_action_needed`) in 0 and 1, respectively.

**In most cases the content was correct, but text was not an accepted action at that point**: 24/27 [71.9%, 96.1%] in the first batch and 28/29 [82.8%, 99.4%] in the rerun. These typing commands were the very first command of the trial, not repeated entries. Under the old rules, a form or to-do field could have been empty and unfocused, or it might already have held the correct content and been waiting for Submit or Add. Without a state-by-state record, we cannot say where focus was or attribute the first error to speech recognition.

| Only trials where the first error was `wrong_text` | First batch | Rerun |
| --- | ---: | ---: |
| Exact match to the target | 14/27 [34.0%, 69.3%] | 18/29 [44.0%, 77.3%] |
| Differed only in case, accepted under the old rules | 10/27 [21.5%, 55.8%] | 10/29 [19.9%, 52.7%] |
| Still differed under the old comparison rules | 1/27 [0.7%, 18.3%] | 0/29 [0%, 11.7%] |
| Sorting task accepted clicks only and had no text target | 2/27 [2.1%, 23.4%] | 1/29 [0.6%, 17.2%] |

For the recomputation, I looked up the archived [task definitions](../../server/tools/closed_loop/tasks.py) by `spec` and `lang`. I compared the first erroneous command's `text` verbatim first, then used `norm` to remove punctuation, collapse whitespace, trim both ends and fold case. To check whether this was the first typing attempt, I examined all earlier `commands`, including blocked ones.

Among form trials where the first error was `wrong_text`, 2/5 [11.8%, 76.9%] in the first batch and 3/8 [13.7%, 69.4%] in the rerun had **a retry with identical text that the grader accepted at capture time but that was blocked because the frame was stale**. I looked for later commands of the same type with identical raw text, requiring a nonempty `captured`, `grade=late`, `reason=dropped_duplicate` and a `gate` indicating a stale frame. These retries were not executed. They do not count as duplicate entries, and we cannot say that letting them through would have led to success.

Looking separately at the scrolling or search tier (`scroll`), final success after an error was **11/19 [36.3%, 76.9%] and 12/20 [38.7%, 78.1%]**, respectively. In every such success, the first error was `duplicate`, which means only that the action matched one of the last six executed actions; the application state need not have been the same. Finishing after further attempts does not establish that the model revised its plan based on the screen.

## How to reproduce the counts

1. Decompress the files above, treating each line as one trial. Split by `tier`, retaining failures and timeouts. Use `success` for the final state. The time the goal was first reached is `T = speech_end + done_after_speech_s`; if the latter is empty, treat the goal as never reached and set `T` to positive infinity.
2. In the original order of `commands`, keep only actions with an empty `gate`, `status == "succeeded"` and a `grade` in `correct/late/wrong`. Among actions with `started < T`, take the first `wrong` with `reason != "after_done"` as the first error and classify it by its `reason`. Same-frame means there were at least two retained actions before the goal was reached and all had identical `captured` values.
3. A post-goal error means there is a retained action with `started >= T`, `grade == "wrong"` and `reason == "after_done"`. The last row counts only trials with `success` true and no such record, using the entire `multi` batch as the denominator.

Both batches used the same version of the [action grader](../../server/tools/closed_loop/grade.py) (see the archived commits). Acceptable actions were defined by hand and do not cover every alternative path. The state-by-state history saved separately by the [collection program](../../server/tools/closed_loop/worker.py) was not checked into the repository with the archives. Even if the next frame's `captured` is later than the previous action's `finished`, we cannot tell whether the screen already reflected the result, whether the error was recoverable or whether the model changed its decision because of the screen rather than execution feedback. The next round needs to align action execution, application state changes and the frame actually received for the next decision.
