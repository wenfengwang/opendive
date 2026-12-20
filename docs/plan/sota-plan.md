# Roadmap: Matching SkyDive with an all-open-source approach

> Read the [research principles](PRINCIPLES.md) first when choosing experiments or evaluating results. The old multi-model approaches and historical phases below are here for the record only. They no longer guide the work. Where they conflict with the research principles, the principles take precedence.

**Goal:** Build a real-time agent that listens to speech, watches the screen and operates a computer as well as OpenAI SkyDive, using only open-source models and our own harness. Compatibility with the OpenDive client is a means to an end, not the goal.
**Authorization:** On 2026-12-18, the owner gave me responsibility for all technical decisions, benchmarks, experiments and planning, and authorized me to keep the work going in a long-running loop.

## 1. Scorecard

Measure everything on the same test bench. Report sample sizes and GPU conditions. Update `docs/plan/SCOREBOARD.md` after every experiment.

| ID | Metric | How we measure it | Official reference | Milestone targets (working hypotheses, subject to change) |
| --- | --- | --- | --- | --- |
| S1 | Reaction speed | Reproduce OpenAI's click test: new targets keep appearing on screen for 60 seconds. Count hits and measure mean reaction time. | Mean of 276 ms at the default setting and 178 ms at the fastest (the rules are unpublished, so our numbers aren't directly comparable; we'll document the differences) | G1 ≤ 1,000 ms; G2 ≤ 500 ms; G3 ≤ 300 ms |
| S2 | Task completion | Desktop task suite: expand from 16 task types to 40 or more, including multi-step tasks and real apps. Measure success rate and total elapsed time. | About 2 minutes per task on OSWorld 2.1 (11 minutes for the old version), with “similar” accuracy; no success rate given | G1 ≥ the current 68%; G2 ≥ 80%; G3 match the same open-source model's turn-based score in less than a third of the time |
| S3 | Full-duplex behavior | Behavioral suite: holding off during mid-sentence pauses, handling corrections and interruptions, stopping when done, ignoring bystanders and reacting to rapid screen changes | No official figures; compare against demos only | G1 ≥ 70% on each item; G2 ≥ 85%; G3 ≥ 95% |
| S4 | Cost | GPU time per completed task; concurrent streams per GPU | Not disclosed | Record only; no target |

## 2. Approaches (explore in parallel, then narrow down)

- **A. Foreground and background:** A small full-duplex model handles listening, timing and dialogue. A strong open-source computer-use model and a grounding model handle actions. **(Paused 2026-12-18: the foreground model, Realtime-Venus-Omni 9B, scored only 20% on the handoff gate; see [route-a.md](route-a.md). Test any new foreground model with the same gate first. Reopen only if the handoff rate is ≥ 70% and the median time from end of speech to handoff is ≤ 1 second.)**
- **B. Cascade:** Streaming speech recognition and a fast vision model, with a draft and a judge to cut latency (the existing Qwen3-Omni default is an early version of this approach). **(Abandoned by the owner's decision on 2026-12-18: no further work on the pipeline that first recognizes speech, then decides whether the user has finished speaking and finally has an executor issue commands. Existing code and scores are for the record and for comparison only.)**
- **C. Training:** Fine-tune an open-source omni-modal model on interleaved data. Given the data requirements and cost, defer this until A and B have exposed their bottlenecks. **(The primary approach as of 2026-12-18: one open-source model with native full duplex listens to audio, watches the screen and emits actions simultaneously, with no handoff between speech recognition and a judge.)**
- What we won't do: wait for an open-source full-duplex CUA model. Check the community once per cycle and include one in comparisons if it appears.

## 3. Phases

| Phase | Work | Exit criteria |
| --- | --- | --- |
| P0 Infrastructure | Build the scorecard test bench (reproduce S1, expand S2 tasks, build the S3 behavioral suite); survey open-source models; fix known defects (the “finished speaking?” judge withholding drafts) | Run the existing default approach to establish the G0 scorecard and record it in SCOREBOARD |
| P1 Experiments | Build a minimum viable version of each of A and B, compare them on the scorecard and break down the bottlenecks of each | A complete scorecard and bottleneck analysis for each approach |
| P2 Focus and optimize | Choose the primary approach and iterate on the weakest metrics; tackle speed, grounding and stopping when done one at a time | Reach G2 on at least two of S1, S2 and S3 |
| P3 Real hardware | Connect a real OpenDive client (one line of code to change the connection address); check long-session stability, noise and human speech | Run a subset of the scorecard end to end on real hardware |
| P4 Training | Decide whether to train based on the P1 and P2 bottlenecks; close the loop between data, training and evaluation | Depends on the bottleneck |

## 4. How we work

- **I coordinate and review only; subagents do the hands-on work.** Each subagent works in its own git worktree and branch (`worktrees/<name>`, branched from `sd-server`, no `git stash`). When the work is ready, I review it and merge it into `sd-server`. Commit promptly. The owner has authorized upstream pushes: after merging a milestone into `sd-server`, push to `origin sd-server` and open a PR against `main` as needed (merge a PR only after CI passes and I have reviewed it myself). Scan for secrets and internal identifiers before pushing. Leave prod untouched.
- **GPUs:** Use only the staging project. Pass `--project` explicitly to gcloud commands (the default project is prod; don't use it). Shut machines down immediately after use. Start them before a batch of experiments and shut them down as soon as the batch finishes.
- **Open source only:** Use closed-source models only as baselines or judges, never in the final solution. Include calls to cloud-hosted closed-source models in the cost figures.
- **Reporting:** Report to the owner at each milestone (in Chinese, with verification results). When the loop wakes up, report only if there's substantive progress or a blocker.
- **Every experiment:** Document sample sizes, GPU conditions and versions in full. Keep figures from different experiments separate. Record failures as they happened.
- **Stopping conditions:** We reach G3, the owner calls a halt, or we make no progress for three consecutive cycles. In the last case, I'll report back and ask the owner to set the direction.
