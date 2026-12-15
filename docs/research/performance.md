# Where Skydive's speedup comes from

[Open Skydive](../../README.md) · [Architecture](skydive.md) · [Safety and privacy](safety.md)

**December 14, 2026 · Analysis of published measurements**

OpenAI reports two different gains. The interval between a new visual target and a responsive click shrank by **about 17× or 26×** depending on the tier. The time per desktop workflow on OSWorld 2.1 fell by **over 5×** at reportedly similar accuracy. The launch headline of over 10× has no separate measurement protocol in the article. [OpenAI results][results]

## Reconstructing the click comparison

**Documented.** OpenAI describes a synthetic test in which the model responds to a moving target. The embedded animation shows three grids with changing targets. In [the announcement][results], let the 60-second animation finish and read the summary cards before the loop restarts. The running counters change during the test. The [broadcast at 21:17][clicks] separately describes more than 300 clicks per minute on Fastest.

| Configuration | Duration | Hits | Average reaction | Baseline time ÷ reaction |
| --- | ---: | ---: | ---: | ---: |
| Existing ChatGPT Computer Use, GPT-6.1 Terra on Fast | 60 s | 12 | 4,656 ms | 1.00× |
| Skydive, Default | 60 s | 210 | 276 ms | 16.87× |
| Skydive, Fastest | 60 s | 322 | 178 ms | 26.16× |

The first three numeric columns transcribe OpenAI's final display. The article identifies the baseline tier. The last column is our calculation. These are vendor results from the displayed comparison. We did not run the test.

**Derived.** Dividing 4,656 by 276 and 178 reproduces the rounded 17× and 26× claims. The hit-count ratios would give 17.50× and 26.83×. In particular, 60,000 ms divided by 322 hits is about 186 ms per hit, while the displayed mean reaction is 178 ms. The hit count alone cannot recover the reported mean. The public materials give insufficient timing details to assign the gap to a particular component.

**Conditional inference.** The Fastest display shows 5.37 hits per second on average. If every new target appeared unpredictably only after the previous hit and each hit required a fresh observation, the system would have to complete about 5.37 visually informed decisions per second in this run. The animation does not establish those test rules or reveal the capture frame rate.

**Unknown.** The precise start and stop hooks, failed clicks, timeouts, warm-up, repetitions, hardware, distance to the service, input-speed setting and latency percentiles. The grid does not measure speech onset to first useful action, the time to stop after an interruption or the completion rate of a workflow.

## The desktop workflow comparison

| Evidence | What it says | How far it travels |
| --- | --- | --- |
| [Launch article][results] | About 11 minutes per task for existing ChatGPT computer use and about 2 for Skydive, both using GPT-6.1 Terra. OpenAI describes accuracy as similar. | The rounded values imply roughly 5.5×. Retain OpenAI's “over 5×” for reporting. The article gives no per-tier split for these tasks. |
| [OSWorld project page][os] and [original paper][paper] | The page linked by OpenAI is titled 2.0. Its 1.6 hours is a human median. The benchmark distinguishes full completion from partial credit. | A median human time and loosely specified machine times do not support a controlled human speed ratio. |
| [OSWorld 2.1 release][release] | The authors published 2.1 with updated evaluation workflows, task assets, environment fixes and offline subsets. The release validates 108 task files. | The launch article explicitly names 2.1. The release size does not establish OpenAI's chosen subset, environment or scoring rule. |
| [Epoch AI's independent review][audit] | Reviewers found grading or task defects in 36 of 50 sampled 2.1 tasks. Eleven affected whole-task scores, 25 affected part of a score. | The audit concerns the benchmark. It did not reproduce Skydive's run or quantify bias in the timing comparison. |

**Unknown.** No matched per-task times, exact success percentages, score definition, effort settings, step budget, inclusion of failures, repeat counts or uncertainty intervals appear in the reviewed Skydive results. Similar accuracy could conceal different task-level successes. A fast abandoned task could lower an average that includes failures. A successful-only mean could cover different tasks on each side. Public information does not resolve which comparison was made.

## What can explain the difference?

**Documented changes and their inferred effects.** The comparison holds the named acting model constant. OpenAI describes changes across the entire path, so the evidence supports a system-level explanation. It does not isolate the effect of each change.

| Change supported by a source | Plausible reduction in waiting | Remaining constraint |
| --- | --- | --- |
| [Continuous desktop observation][build] | The next image can already be on its way while an action runs. This removes the need to initiate a fresh capture request for every observation. | A dependent decision still needs the updated state. A slow redraw remains slow. |
| [Native audio during reasoning][audio] | Useful work can begin before the speaker finishes. A correction can enter during execution. | Partial instructions can change. This helps voice interaction but does not by itself explain the grid result. |
| [Media delivery into inference and rebuilt desktop software][build] | Overlapping receipt, processing and input delivery can shorten gaps between actions. | No breakdown of network, image processing, model decision and event dispatch times is published. |
| [Fast first-stage probes and selective reasoning review][safeguards] | Most benefit is possible when relatively few events require a slower review. | Flagged actions still wait. Flag frequency, time per tier and the contribution to the total speedup are unknown. |
| [Real-time feedback and correction][correction] | Mistakes may be noticed earlier, reducing time spent following a stale plan. | The effect on action counts and recovery time was not measured separately. |

**Illustrative calculation.** Imagine a workflow with 85 seconds of interaction that becomes 17× faster and 15 seconds of unchanged waits. It now takes 5 + 15 = 20 seconds, a 5× gain overall. The 85/15 split is hypothetical. [OpenAI's limitations section][limits] names loading, rendering and app rate limits. Reviews, user decisions and retries can add further waits. The number of actions may change too.

## Two speed settings and a cost tradeoff

The [Mac help article][help] distinguishes **Model speed** (Default or Fastest) from **Action speed** (Deliberate, Balanced or Fast). A user can slow clicks and typing while keeping the faster model setting. [MacStories][press] says the press demonstration it attended used Fastest.

On the same Pro 500 allowance, [OpenAI's launch estimates][plans] give 25 hours per week at Default or 2.7 hours at Fastest if used entirely for Skydive. Listening, including silence, counts toward usage.

**Derived.** Fastest consumes about 9.3 times the allowance per hour (25 ÷ 2.7) while the displayed average reaction time falls 35.5% (276 ms to 178 ms). Neither figure measures accelerator cost or the cost per completed task. No comparable per-tier workflow timing is published here.

## What would make a future comparison informative?

These are research questions for Open Skydive. No new benchmark was run.

| Question | Evidence needed |
| --- | --- |
| Does streaming reduce stale decisions? | Hold model, task, allowed actions and machine constant. Compare requested screenshots, batched actions with screenshots, and continuous observation. Record the age of the deciding frame, click errors and retries. |
| Is responsiveness consistent? | Separate cold session setup, new pixels to correct input, first actionable speech to useful work, and correction to last obsolete action. Report the median and 95th percentile under specified network conditions. |
| Is the workflow faster at equal quality? | Pair identical tasks and starting states. Report full success, partial scores, timeouts, all-attempt duration, time on matched successes and usage per successful task. Check final application state independently. |
| What does safety cost? | With protections enabled, distinguish ordinary checks, escalations and deliberate user review. Track false positives, missed risky actions and effects after a stop request alongside elapsed time. |

[results]: https://openai.com/index/meet-skydive/#a-new-era-of-computing
[clicks]: https://www.youtube.com/watch?v=suIHOhNhgao&t=1277s
[os]: https://osworld-v2.xlang.ai/
[paper]: https://arxiv.org/abs/2606.29537
[release]: https://github.com/xlang-ai/OSWorld-V2/releases/tag/osworld-v2.1
[audit]: https://epoch.ai/benchmarks/osworld-2-1/review
[build]: https://openai.com/index/meet-skydive/#how-we-built-this
[audio]: https://www.youtube.com/watch?v=suIHOhNhgao&t=338s
[safeguards]: https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=52
[correction]: https://www.youtube.com/watch?v=suIHOhNhgao&t=571s
[limits]: https://openai.com/index/meet-skydive/#limitations
[help]: https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac
[press]: https://www.macstories.net/stories/openais-skydive-redefines-computer-use-again/
[plans]: https://openai.com/index/meet-skydive/#how-skydive-works
