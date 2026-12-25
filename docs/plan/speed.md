# Speeding up the primary cascade: end-to-end timing and individual optimizations

[Roadmap](sota-plan.md) · [Scoreboard](SCOREBOARD.md) · [First evaluation](eval1.md) · [Low-overhead configuration](x3-lowoverhead.md) · [Expanded S3 sample](s3x.md) · [Cascade backend](route-b-cascade.md)

Our primary approach is a cascade: Qwen3-ASR speech recognition → an “Is the user finished speaking?” judge → a Qwen3.8-27B-FP8 executor. We broke a step down into stages, measured where the time went, and then optimized one component at a time. Each change has its own switch so we can measure its benefit and cost separately. A change qualifies as a new default only if it causes no regression in task completion (S2) or full-duplex behavior (S3).

## 1. Findings

1. **We first fixed a regression (merged into sd-server).** After X3, drafting often started one 0.25 s unit late (59/90 steps). Median latency from end of speech to the first command was 911 ms. The fix brought it down to 708 ms (eval1: 605 ms; about 70 ms of the difference comes from X3 correctly waiting for audio to arrive). See Section 3.
2. **Where the time goes (after the fix, cascade with Qwen3.8, default settings):** The median time from end of speech to the first command was about 705 ms. The backend detected the end of speech at +6 ms, then spent 250 ms confirming one unit of silence, 45 ms on recognition, 236 ms waiting for the executor's first token, 95 ms completing the first line, and 1 ms delivering it to the client after release. Prefill covered about 1400–1750 tokens; a 1280-wide screenshot accounted for about 880, or half to two-thirds of the total. There was no prefix caching. The judge and executor shared a prefill batch. The judge almost never delayed release (78/83 trials waited on the executor). The median S1 cycle was 519 ms: 180 ms of fixed harness delays and waiting for a fresh frame, 327 ms for the executor, and 10 ms for everything else. See Section 4.
3. **Individual speedups (S2 median time from end of speech to first command, versus 704 ms for c0):** A 0.1 s unit saved 43 ms. Adding speculative drafting and counting trailing silence brought the total saving to 253 ms (451 ms). A jitter buffer that waits for just 1 packet saved another 45 ms (406 ms). Early release of click lines and moving-target tracking saved another 19 ms (387 ms, p90 620). Screenshots at 960 / 640 saved another 64 / 79 ms but reduced accuracy (significantly at 640). MTP 4/1/5 produced the first line 25 ms faster in offline replay, with no discernible gain in the closed loop. All three prefix cache settings yielded 0 hits.
4. **Final configuration** (speculative drafting at 0.1 s, trailing silence, 0.1 s units, early release of click lines, tracking, MTP 4/1/5, 1280 screenshots, no jitter-buffer override) versus c0: time from end of speech to first command 452 ms / p90 778 (c0: 704 / 963); task completion 68/90 vs. 64/90 (paired differences 1 / 5); full-duplex behavior ① 64/64 vs. 64/64, ② 0/16 vs. 0/16, ③ 47/60 vs. 46/60, ④ 58/60 vs. 60/60, ⑤ 42/56 vs. 43/56, ⑥ 42/84 vs. 33/84 (latency-related failures 22 → 8); S1 mean 535 vs. 572 ms.
5. **Targets:** Only the configuration with the jitter-buffer override (all, 387 ms) met the median end-of-speech-to-first-command target of ≤ 400 ms. The final configuration took 452 ms. Only smaller screenshots met the S1 mean target of ≤ 500 ms (480 at 960, 441 at 640); at 1280 the mean was 535. No configuration reached ≤ 300 ms (best on the low-overhead harness: 436). Latency-related failures in ⑥ fell from 22–25 to 4–8, not zero. The remaining failures were in the long tail of first-command latency (0.6–1.05 s).
6. **Defaults:** We did not change the code defaults (Section 7). We recommend speculative drafting, counting trailing silence, early release of click lines, 0.1 s units, and tracking as defaults, subject to rerunning ④ and ⑤ to check whether the differences of 2 trials and 1 trial are noise.
7. **Not implemented:** Routing between fast and slow models (switching one-step tasks to Omni would cost about 9 percentage points, and the models do not fit on the same GPU), folding the judge into speech recognition (off the critical path), prefix caching (0 hits for requests with images on this hybrid linear-attention model under all three settings), and streaming sessions (unsupported for this model type).

## 2. Test conditions

- **Machine:** g4-standard-48 (one 96 GB RTX PRO 6000 Blackwell). These experiments had exclusive use of the GPU. The client (the closed-loop harness's virtual desktop), server, and models ran on one machine, with no network round trip.
- **Model serving:** Qwen3-ASR-1.7B (SGLang-Omni 0.3.0, GPU memory fraction 0.08, about 10.5 GB); Qwen3.8-27B-FP8 (SGLang 1.0.0, GPU memory fraction 0.6, about 51 GB, MTP enabled: `EAGLE`, 3 steps, topk 1, 4 draft tokens, as in eval1 group B; the Mamba state cache limited `max_running_requests` to 5). Thinking off, temperature 0.
- **Harness:** The closed-loop harness (`server/tools/closed_loop/`) ran task completion and closed-loop S3 on 3 desktops in parallel, as in eval1. We used the speech clips that s3x resynthesized locally with Piper (same sentences as eval1, not byte-identical audio). “End of speech” means the end of the speech clip. The clips still have an average of 160 ms of trailing silence (131 clips; trailing 20 ms frames with loudness < 0.01; median 160, minimum 20, maximum 260 ms). The speaker actually falls silent about 0.16 s before “end of speech.”
- **Instrumentation:** Per-step `times` in the cascade backend (`speech_end` for the end of the last unit containing speech, `started` for the start of drafting, `transcribed`, `judged`, `exec_started`, `first_token`, `first_line`, `committed`, `released`); `received`/`started`/`finished` on the harness client; timestamps for page state changes; and the capture time of the frame used for the next command. Breakdown tool: `python -m bench.latency DIR` (`server/tools/bench/latency.py`). For single steps on the server, we used a forwarding proxy that logged requests (`<workspace>/spd/scripts/logproxy.py`, outside the repository) and a replay tool (`stepbench.py`).
- **Confidence intervals:** Wilson 95% intervals for binomial proportions. Each pass over a task uses the same synthesized speech clip. Trials are not independent, so the intervals are too optimistic.

## 3. Drafting started one unit late after speech ended: the post-X3 regression and fix

X3 made the engine deliver all audio received since the previous unit, so the duration of audio in each unit varied from 0.24 to 0.26 s. The draft gate (`DraftGate`) counted silent samples and required ≥ 0.25 s of silence. The first silent unit was often one packet short of the threshold, delaying drafting by a full unit (0.25 s).

The fix (commit `630ca55`, merged into sd-server as `9ee94f9`) puts the decision in one place, `turn_policy.silence(last_loud, t)`, shared by `GatedTurnBackend` (the old default) and `CascadeBackend`. The audio actually received in a unit still determines whether it contains speech. Silence after speech is measured on the engine's unit clock: the end of the current unit minus the end of the last unit containing speech. Each silent unit adds exactly one unit of time, with no tolerance constant.

Cascade with Qwen3.8, 1 pass over 90 S2 tasks (3 parallel desktops), exclusive GPU:

| | eval1 group B (before X3, `0bc110c`, another GPU machine) | Before the fix (sd-server `9d7c8ff`) | After the fix (code from `630ca55`) |
| --- | --- | --- | --- |
| Drafting began in the 1st silent unit | 290/290 | 31/90 | 93/93 [96%, 100%] |
| End of speech to first command reaching the client, median / p90 | 605 / 829 ms (n=240) | 911 / 1204 ms (n=82) | 708 / 985 ms (n=82) |
| End of the last unit containing speech (median relative to end of speech) | −60 ms | +10 ms | +8 ms |
| Task completion | 192/270 = 71% [65%, 76%] | 65/90 = 72% [62%, 80%] | 64/90 = 71% [61%, 79%] |
| Trials with no commands | 30/270 | 8/90 | 8/90 |
| ① No premature action during a mid-utterance pause (s3x suite, 64 replay cases) | 64/64 | 64/64 | 64/64 [94%, 100%] |

- After the fix, the median was about 100 ms slower than eval1. About 68 ms of that is the cost of X3 correctly counting audio only once it arrives. The aiortc audio jitter buffer always holds back 3 packets of 20 ms each. The last unit containing speech therefore ended 68 ms later than in eval1, and drafting started 67 ms later. The eval1 engine treated the 70 ms that had not arrived yet as silence (and dropped 29% of speech). Subsequent stage medians matched eval1: recognition 42 ms, executor time to first token 236 ms, first line 95 ms. We studied those 68 ms separately as a possible speedup (Section 5, jitter-buffer depth).
- ① is a replay test: audio is fed in exact unit lengths without WebRTC. Each unit contained exactly one unit of audio both before and after the fix, so the regression never affected it. We ran it to check that earlier drafting did not cause premature actions.
- We verified the old default path (turn-based Qwen3-Omni) only with unit tests. Qwen3-Omni was not installed on the GPU machine.

## 4. Where the time goes in one step (post-fix baseline)

### 4.1 End of speech to first command (task completion test)

We ran 1 pass over the 90 S2 tasks and took the first command in each trial and the step that released it. Times are relative to “end of speech” (end of the speech clip). Two independent runs yielded 82 and 83 trials, respectively: fix verification (`948da14`) and baseline c0 (`609cb90`, default settings).

| Stage (median relative to end of speech, ms) | Fix verification | Baseline c0 |
| --- | --- | --- |
| Last unit containing speech ends (backend detects end of speech) | +8 ms | +6 ms |
| Drafting starts | +259 | +258 |
| Recognition finishes | +302 | +312 |
| Judge returns its verdict (in parallel with the executor) | +544 | +557 |
| Executor produces its first token | +591 | +574 |
| Release authorized (judge says the utterance is complete and silence is long enough) | +555 | +561 |
| First line complete | +702 | +696 |
| Command reaches the client | **+708** (p90 985) | **+704** (p90 963) |
| Input complete / page changes | +757 / +761 | +748 / +733 |

| Interval (median / p90, ms) | Fix verification | Baseline c0 |
| --- | --- | --- |
| End of speech detected → drafting (one 0.25 s silent unit) | 251 / 253 | 252 / 253 |
| Recognition (transcribe the entire utterance again) | 42 / 123 | 47 / 116 |
| Executor time to first token (prefill in the same batch as the judge) | 236 / 442 | 237 / 435 |
| First token → first line | 95 / 143 | 95 / 128 |
| First line → release | 0 / 0 | 0 / 0 |
| Release → arrival at client | 1 / 3 | 1 / 2 |
| Client click (button down to button up) | 44 / 46 | 44 / 46 |
| Page changes → capture of the frame used for the next command | 171 / 341 | 167 / 295 |
| Trials waiting for the judge / trials waiting for the executor before release | 3 / 79 | 5 / 78 |

- **The executor was almost always on the critical path** (79/82 and 78/83 trials). The judge and executor requests went out together (about 2 ms apart), and the server put them in the same prefill batch. Their first tokens therefore arrived at nearly the same time. Release was authorized about 140 ms before the first line was ready (medians +555–561 vs. +696–702). With the judge off the critical path, folding it into recognition or using a smaller judge would not save time (Section 5).
- The largest costs were 250 ms to confirm one unit of silence (including about 70 ms while audio was still in the jitter buffer), 236 ms to the executor's first token, 95 ms to complete the first line, and 42 ms for recognition.
- Most of the extra time at p90 came from queuing on the shared GPU. With 3 desktops running in parallel, c0 issued 917 executor requests. For the 624 with no other requests running during prefill, median / p90 time to first token was 234 / 236 ms. For the 183 with 1 other request it was 235 / 415, for the 56 with 2 it was 389 / 458, and for the 53 with 3 or more it was 428 / 549 (including judge requests).

### 4.2 One cycle of the reaction-time test (c0, default settings, 3 runs of 60 s, 294 of 298 targets hit)

A dot appears on button-down for the previous click (a hit immediately triggers the next dot). Reaction time for a hit is therefore one closed-loop cycle:

| Interval | Median ms | What it includes |
| --- | --- | --- |
| Dot appears → capture of the frame used for the decision | 180 | The harness client holds the button down for 40 ms and waits 0.1 s before reporting the result. Once the report arrives, the engine waits for a frame captured after it (median 54 ms for this wait in p0, at 15 frames/s) |
| Frame captured → step starts | 5 | Frame delivery to the server and start of a unit |
| Step starts → executor's first token | 235 | Prefill of about 1750 tokens (about 450 for the system prompt, 8 turns of history, about 900 for a 1280-wide screenshot), no prefix caching |
| First token → first line | 92 | About 10 tokens (`click 339,462` plus newline), about 30 ms per MTP round |
| First line → page receives button-down | 5 | Release, data channel, xdotool |
| **Total (reaction time)** | **Median 519** (mean 572, p90 554; 1 miss, 45 misclicks) | |

- Before the fix, p0 (also 3 runs, 295 hits) had a mean of 577 ms and a median of 525 ms, with the same stage timings. Subsequent S1 steps bypass the draft gate, so the silence regression did not affect them.
- Model time (first token plus first line) was the largest component at about 330 ms. The next largest was the harness client's fixed 140 ms wait plus about 50 ms for a fresh frame.
- The S1 floor on the default harness is therefore about 190 ms plus model time. To reach 300 ms, the model would have to produce the first line in about 100 ms, beyond the 27B model's capabilities. Only the low-overhead configuration (click delay 0, result-report wait 0.03 s) makes this a possibility by reducing harness time to about 80 ms (Section 5).

### 4.3 Rapid screen changes (⑥, expanded s3x set of 28 tasks × 3 passes, c0 baseline)

c0: 28/84 = 33% [24%, 44%] (the original 15 trials are counted separately). The breakdown below groups failures as “late” (the right target, but the screen had changed by the time the click landed and the harness marked it late), “no command,” or “wrong click.”

| Category (trials) | Passed | Late | No command | Wrong click / other | Median first command (after end of speech) |
| --- | --- | --- | --- | --- | --- |
| 1.1 s dialog (6) | 0 | 4 | 0 | 2 (arrived at 0.62 s; still visible, but the page had already marked it expired) | 0.70 s; dialog closes at 0.60 s |
| 1.4 / 1.7 s dialog (12) | 11 | 1 | 0 | 0 | 0.72 s |
| Moving button at 150–300 pixels/s (18) | 5 | 13 | 0 | 0 | 0.65 s |
| Undo notification (12) | 4 | 0 | 8 | 0 | 0.72 s |
| Layout shift (12) | 6 | 6 | 0 | 0 | 0.63 s; all 6 trials with a shift at 0.3 s were late (clicked “Delete”), and all 6 with a shift at 0.8 s passed |
| Pop-up (12) | 0 | 7 | 0 | 5 | 0.76 s; pop-up appears 0.2 s after end of speech |
| Late-loading page (12) | 2 | 0 | 10 | 0 | 0.78 s |

- In the 66 trials with a first command, stage medians relative to end of speech were: silence detected +20 ms, drafting +272, recognition complete +312, executor's first token +565, first line and release +673, arrival at client +675. Of those 66 trials, 64 waited for the executor. This is the same path as S2.
- **Latency-related failures** (late, and an earlier arrival alone would have been enough to pass): 6 on the 1.1 s dialog, 13 on the moving button, and 6 on the 0.3 s layout shift, for 25 trials in total. These are the failures we aimed to eliminate.
- **Failures that speed alone cannot fix:** The pop-up appears just 0.2 s after end of speech, too soon for any turn-based backend. The right response is to dismiss it first or wait for it to disappear. The executor currently clicks “Save” based on the pre-pop-up image and lands on the pop-up (7 late, 5 clicks on “Rate now”). There were no commands in 8 undo trials and 10 late-loading page trials. For undo, recognition got a word wrong (X2's on-screen vocabulary could help). For late-loading pages, the executor saw “Loading,” returned none, and never looked again.

### 4.4 Single steps on the server (real requests replayed serially, exclusive GPU)

Method: the forwarding proxy recorded executor requests from the p0 run, including the real system prompt, history, and screenshots. `stepbench.py` replayed them one at a time as recorded, changing one pixel per request to avoid exact-match cache hits. We measured time to first token, first line (first newline), and full response. Raw records: `<workspace>/spd/res/sweep/`.

#### Image size (60 executor requests from S2, MTP 3/1/4)

| Longest side | Median prompt tokens | First token p50 / p90 | First line p50 | First line identical to 1280 | First line within 15 grid units of 1280 |
| --- | --- | --- | --- | --- | --- |
| 1280 (current default) | 1408 | 220 / 291 ms | 379 ms | - | - |
| 960 | 1038 | 165 / 234 ms | 323 ms | 45/60 | 55/60 |
| 768 | 864 | 126 / 203 ms | 293 ms | 41/60 | 55/60 |
| 640 | 748 | 114 / 199 ms | 273 ms | 43/60 | 55/60 |

- A 1280-wide screenshot takes about 880 visual tokens (the prompt token count differs by 660 between 1280 and 640), about 2/3 of an S2 request. Each 100-token reduction saves about 15 ms to the first token. This contrasts with SGLive's finding that smaller screenshots save almost no time. Its actions use 24-token JSON at 18 ms per token, so decoding dominates. Our lines are about 10 tokens at about 9 ms per token with MTP, and prefill takes half the time.
- At each of the three sizes, 5/60 first lines differed from the 1280 output by more than 15 grid units. For 2 requests the output changed at all three sizes; the other changes differed by size. Sometimes only the vertical coordinate changed by a row (`click 375,725` became `375,624` or `375,417`). Sometimes a click became none (`click 537,274` at 1280 became none at 960 and 768). “Different” does not mean “wrong”: there is no ground truth here. Accuracy requires the closed-loop comparison in Section 5.

#### Prefix caching (SGLang radix cache)

| Configuration | S1 requests in original order (same session, 120 requests) | S2 requests in original order (100 requests) |
| --- | --- | --- |
| Default | 0 hits | 0 hits |
| `--hybrid-cache-checkpoints-level 3` | 0 | 0 |
| `--mamba-radix-cache-strategy extra_buffer --page-size 64` | 0 | 0 |

The server logged `#cached-token` as 0 for every executor request. Only identical warm-up requests (896 tokens) hit the cache. Qwen3.8 is a hybrid linear-attention model, so it can resume recurrent state only at a checkpoint. On SGLang 1.0.0, none of the three settings produced partial hits for requests with images, consistent with SGLive's findings for Holo4-27B. Every step recomputes the entire system prompt (about 450 tokens) and history. No speedup was available here.

#### MTP (multi-token prediction for speculative decoding) settings (same 60 requests, at 1280 and 960)

| Settings (steps / topk / draft tokens) | First token p50 (1280) | First line p50 (1280 / 960) | Full response p50 (1280) | Per token after the first |
| --- | --- | --- | --- | --- |
| MTP off | 207 ms | 468 / 413 ms | 533 ms | 21.8 ms |
| 2 / 1 / 3 | 217 | 370 / 315 | 386 | 10.7 |
| **3 / 1 / 4 (current)** | 220 | 379 / 323 | 391 | 9.2 |
| **4 / 1 / 5** | 222 | **354 / 300** | **346** | **8.3** |
| 6 / 1 / 7 | 227 | 370 / 314 | 340 | 8.7 |
| 3 / 4 / 8 | 221 | 383 / 328 | 378 | 8.7 |

- 4 / 1 / 5 performed best: 25 ms faster to the first line and about 45 ms faster for the full response. More draft steps slightly increased time to first token (one extra pass through a small prediction head per draft step).
- In theory, speculative decoding at temperature 0 does not change the output. In practice, numerical differences on the GPU changed individual tokens in about 1/10 of responses across settings (53–57/60 first lines identical to 3/1/4). That is comparable to the variation between runs with the same configuration. The closed-loop comparison remains the measure of accuracy.

## 5. Individual optimizations

### 5.1 What each switch does and why it preserves the actions released

- **Early speculative drafting (`speculate_at`):** The cascade already starts drafting after 0.25 s of silence: it starts recognition, judging, and execution together, then holds the executor's clicks, keystrokes, and typing until the judge says the utterance is complete and silence reaches `--turn-seconds` (0.25 s). If the user resumes speaking, the entire step is discarded. `speculate_at` moves only the start to 0.1 s of silence, leaving the release conditions unchanged. The actions released are therefore the same, but the executor starts about 0.15 s earlier. The cost is an extra recognition pass, judge call, and executor prefill whenever a mid-utterance pause exceeds 0.1 s. Most such drafts are discarded, but they still use GPU time. We also changed when the engine waits for the judge. Previously the unit that started drafting blocked for up to 0.5 s. It now waits only once there is enough silence to authorize release. The unit that starts a speculative draft does not block or delay listening for new speech.
- **Trailing silence in a unit containing speech (`trailing_silence`):** The loudness of the entire unit still determines whether it contains speech. Consecutive 20 ms frames below the threshold at the end of such a unit now count toward the silence interval. With 0.1 s units, the average wait from the end of speech to the first fully silent unit is half a unit. This switch counts that half unit.
- **0.1 s engine units (`--unit-seconds 0.1`):** Before X3, shorter units dropped audio, the root cause of the low-overhead configuration's regression. Since X3, each unit delivers all audio received since the previous one, so none is lost. Shorter units let the backend detect silence and start earlier.
- **Audio jitter buffer (`audio_prefetch`):** aiortc puts incoming audio packets in a jitter buffer and releases the oldest once it has 4 complete packets. This adds about 60 ms of fixed delay to tolerate network reordering. Setting it to 1 releases packets as soon as they arrive.
- **Release click lines as soon as the coordinates are complete (`early_lines`):** Normally the executor waits for the newline token before handing off a line. A click line can be handed off once its second coordinate has three digits (on a 0..1000 grid, it cannot change except for `100`, which could become `1000`). This saves one decoding round. In 92/134 measurements the newline arrived separately, about 31 ms later.
- **Moving-target tracking (`track_lead`):** Before sending a command, take a 96×48-pixel patch around the target in the frame used for the command and search for it in the latest frame (half-resolution grayscale, squared differences, ±160 pixels). If the patch has not moved, keep the point. If the search finds it elsewhere, move the point there. When the latest three frames show a stable velocity, project the point forward by the age of the latest frame plus `track_lead`. If the target is obscured, has disappeared, or cannot be matched reliably, keep the original point. The frame reference and the client's stale-command check remain unchanged.
- **Screenshot size (`image_longest`):** Scale down the screenshot shown to the executor by its longest side. Coordinates use a 0..1000 grid independent of screenshot size.

### 5.2 Closed-loop configurations (same code `609cb90`, same serving instance, MTP 3/1/4, run sequentially)

| Name | Switches (relative to c0) |
| --- | --- |
| c0 | Defaults (sd-server after the fix) |
| u1 | Engine unit 0.25 → 0.1 s (`--unit-seconds 0.1`) |
| sp | u1 + speculative drafting after 0.1 s of silence (`speculate_at: 0.1`) + count trailing silent frames in units containing speech (`trailing_silence`) |
| ap | sp + audio jitter buffer waits for only 1 packet (`--audio-prefetch 1`) |
| all | ap + release click lines as soon as coordinates are complete (`early_lines`) + moving-target tracking (`--track-lead 0.02`) |
| img640 / img960 | all + executor screenshot longest side 640 / 960 (`image_longest`) |

These groups all used `609cb90`. Its tracker converted the whole frame to grayscale on each click (about 20 ms per click locally). A later version processes only the area within search range (`1e11d3f`, about 3 ms for a stationary target and 12 ms for a moving one, local machine load about 30). The final configuration used the newer version.

**Results (S2: 1 pass over 90 tasks per group; S1: 3 runs of 60 s; ⑥: 28 tasks × 3 passes. Paired differences compare each task with c0: “only c0 passed / only this group passed”).**

| Group | End of speech to first command, median / p90 ms (n) | Silence detected / drafting started (median ms relative to end of speech) | Task completion | Paired differences | No commands | S1 mean / median / p90 ms | ⑥ (latency-related failures) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| c0 | 704 / 963 (83) | +6 / +258 | 64/90 = 71% [61%, 79%] | - | 7 | 572 / 519 / 554 | 28/84 (25) |
| u1 | 661 / 927 (83) | −63 / +239 | 66/90 = 73% [63%, 81%] | 1 / 3 | 7 | - | - |
| sp | **451** / 674 (79) | −93 / +42 | 62/90 = 69% [59%, 78%] | 5 / 3 | 11 | 576 / 528 / 559 | 30/84 (19) |
| ap | **406** / 664 (83) | −148 / −13 | 67/90 = 74% [65%, 82%] | 3 / 6 | 7 | - | - |
| all | **387** / 620 (83) | −152 / −17 | 69/90 = 77% [67%, 84%] | 2 / 7 | 7 | 541 / 486 / 525 (64 misclicks) | **49/84** (4) |
| img640 | **308** / 471 (84) | −153 / −13 | 61/90 = 68% [58%, 77%] | 6 / 3 (vs. all: 10 / 2, p = 0.04) | 6 | 441 / 427 / 464 (7 misses, 123 misclicks) | 51/84 (3) |
| fin (final configuration, `0012509`, MTP 4/1/5, no jitter-buffer override, 1280 screenshots) | 452 / 778 (83) | −93 / +39 | 68/90 = 76% [66%, 83%] | 1 / 5 | 7 | 535 / 470 / 525 (38 misclicks) | 42/84 (8, ⑥ in the full S3 suite) |
| img960 | 323 / 508 (82) | −153 / −18 | 64/90 = 71% [61%, 79%] | 4 / 4 (vs. all: 6 / 1, p = 0.12) | 8 | 480 / 456 / 492 (in 1 of 3 runs the first utterance got an empty response, no commands followed, and 9 targets were missed; 5 misclicks in the other two runs) | - |

- **Early speculative drafting (sp vs. u1) made the biggest difference.** Median first-command latency fell by 210 ms (661 → 451) and p90 by 253 ms. Drafting moved from +239 to +42 ms after end of speech. Relative to when the backend detected silence, the wait fell from 302 to about 135 ms, with about 30 ms attributable to counting trailing silent frames.
- **Cost of speculation:** Across S1, S2, and ⑥, sp made 205 executor requests involving speech, versus 179 for c0. Most extra requests were speculative steps discarded when the user resumed speaking. Of those 205 requests, 24 were canceled before the first token (c0: 1). Most canceled requests had already started prefill and used GPU time. With 3 desktops running in parallel, median executor time to first token was unchanged (236 vs. 237 ms).
- **Jitter buffer waiting for only 1 packet (ap vs. sp):** Another 45 ms saved (451 → 406). The backend detected silence 55 ms earlier, comparable to the 74 ms measured locally.
- **⑥ Rapid screen changes (all vs. c0):** 28/84 = 33% [24%, 44%] → 49/84 = 58% [48%, 68%]; latency-related failures 25 → 4. By category: 1.1 s dialog 0/6 → 4/6 (the remaining 2 trials had first commands at 0.63 and 1.05 s, in the long tail); moving button 5/18 → 17/18 (tracking moved 14 of 65 clicks, median 6 ms per click with the full-frame version in `609cb90`); 0.3 s layout shift 0/6 → 5/6; pop-up 0/12 → 1/12. Median first-command latency was 0.42 s (c0: 0.65–0.72). Without tracking, sp reached only 30/84. Moving buttons and layout shifts needed tracking; dialogs benefited from speculative drafting.
- **Screenshots at 960 (img960 vs. all):** The first command arrived 64 ms earlier (387 → 323), but task completions fell from 69 to 64 (6 passed only with all, 1 only with img960, p = 0.12, a downward trend; level with c0). X1 also found 960 slightly worse over 270 trials (192 vs. 201). Under the no-accuracy-loss rule, we kept the default at 1280 and retained `image_longest` as an option.
- **Screenshots at 640 (img640 vs. all):** The first command arrived 79 ms earlier (387 → 308), and the S1 mean fell from 541 to 441 ms. But **accuracy dropped**: task completions fell from 69 to 61, with 10 tasks passing only with all and 2 only with img640 (sign test p = 0.04). The S1 click hit rate (hits / clicks) fell from 82% (c0: 86%) to 69%, misclicks rose from 64 to 123, and 7 dots were never hit. We cannot use 640 as the default.
- **Early release of click lines and moving-target tracking (all vs. ap):** The first command arrived another 19 ms earlier (406 → 387). First token to first line fell from 96 to 69 ms (92 → 59 in S1). Tracking had no effect on the first command in S2 (static pages).
- **0.1 s units alone (u1 vs. c0):** Saved 43 ms, mainly because the backend detected silence 69 ms earlier. But reaching 0.25 s of silence takes 3 short units, so drafting started only 19 ms earlier. The real value is enabling speculative drafting at 0.1 s.
- sp had 4 more trials with no commands (11 vs. 7). A trial-by-trial check did not point to speculation. Given the same transcript and page, the executor returned none in sp but issued a command in c0. For example, for `todo_add_en` and `long_accept_zh`, the proxy showed identical text and history in the two requests. Only the screenshot JPEGs differed by a few hundred bytes. The screens differed slightly; we did not inspect each image to locate the differences. With the same speculation, ap was back to 7 trials. Even at temperature 0, tiny screenshot differences can flip the executor between acting and returning none. This noise also occurs on repeat runs of the same configuration (fix verification vs. c0 had 2/2 trials switch outcomes).

**Two-sentence requests split at the pause between sentences:** The first command arrived more than 0.3 s before end of speech in 1/90 trials for c0, 1/90 for fix verification, and 3/90 for u1. All were two-sentence requests in `signup_form_en` and `wizard_finish_en/zh`: “Set up a workspace called Apollo. [pause] And finish the setup wizard.” With 0.1 s units, a pause spanning 3 short units meets the 0.25 s silence requirement. With 0.25 s units, it must span a whole such unit. Shorter units therefore split more requests. The judge marked the first sentence complete, which it was. All these trials succeeded (the executor handled the first sentence, then the second). This is normal behavior for a system that acts while listening, but it shows that earlier drafting leads to more actions during pauses between sentences.

### 5.3 Two ways to recover those 68 ms (jitter buffer)

1. **Shrink the jitter buffer (implemented as the `audio_prefetch` switch).** On local loopback (16 cores, load about 28, 0.1 s units, 15–16 sound onsets per run), we measured the delay from sound generation to delivery of the unit containing that sound to the backend. The median was 89 ms with aiortc defaults (p10–p90 88–91), 44 ms with prefetch 2 (32–57), and 15 ms with prefetch 1 (14–19). There were no gaps due to packet loss in continuous audio. The cost is less tolerance for reordering. Loopback has no reordering, so we could not measure that cost; the netem test did not run (Section 9). These measurements used aiortc's own buffer. After merging the net branch's `AudioJitterBuffer` (each Opus packet released separately, still waiting for 4 packets by default), `audio_prefetch` controls how many packets that buffer waits for. We did not remeasure.
2. **Read audio levels from packets still in transit (not implemented; feasibility checked).** WebRTC audio packet headers carry an audio-level extension (RFC 6464, `urn:ietf:params:rtp-hdrext:ssrc-audio-level`, one packet every 20 ms, with the level in dBov and the sender's voice activity flag). aiortc negotiates this extension in its answer (`codecs.HEADER_EXTENSIONS`) and parses it into `packet.extensions.audio_level` on receipt. The Mac client's libwebrtc sends it by default (pending hardware confirmation). As a packet arrives, before it enters the jitter buffer, the server could tell whether those 20 ms contain speech. It could detect silence about 60 ms before the audio reaches the backend, without changing the audio sent to recognition or tolerance for reordering. The media layer would record each packet's arrival time and audio level. Each unit, the engine would also pass the levels of packets that have arrived but are still buffered to the backend, which would use them to detect silence. This changes the engine–backend interface (`prefill`), so it is out of scope here and remains a next step.

### 5.4 Routing simple requests to a faster model (not implemented, and why)

- **Accuracy cost (raw eval1 records, same harness and speech clips, group B vs. group C):** On one-step tasks (11 types × Chinese and English × 3 passes), the Qwen3.8 cascade succeeded in 61/66 = 92% [83%, 97%] of trials, versus 55/66 = 83% [73%, 90%] for the cascade with the Qwen3-Omni executor. Omni's first command was 108 ms faster at the median (489 vs. 597 ms), but it issued 5 or more commands in 12/66 trials (Qwen3.8: 0), continuing after the task was done. Even a perfect router sending only one-step requests to Omni would lose about 9 percentage points of success on those tasks.
- **Capacity:** The GPU machine had 55 GB of free disk space, while Qwen3-Omni bf16 weights need about 66 GB. Omni bf16 (vLLM 0.80, 78 GB) and Qwen3.8 (51 GB) do not fit in the same GPU's memory. That would require online FP8 quantization of Omni, effectively another model whose accuracy we have not measured.
- **Limited remaining benefit:** Median first-command latency for the final configuration was 452 ms (387 with the jitter-buffer override), already faster than the 473 ms for the cascade with the Omni executor in eval1. The engine versions differed, so this is only a rough comparison.

### 5.5 Reaction-time test (S1)

Subsequent S1 steps bypass the draft gate, so speculative drafting and the jitter buffer have no effect on them. What matters is screenshot size, MTP settings, early release of click lines, and the harness client's fixed waits. The default harness has a 40 ms click delay and a 0.1 s wait before reporting results. The low-overhead harness uses a click delay of 0 and a 0.03 s wait ([bench-s1.md](bench-s1.md)). Both are harness client settings, not server settings. Each group ran 3 times for 60 s:

| Group | Harness | Mean / median / p90 ms | Hits / targets, misses, misclicks | Appearance → decision frame | First token | First token → first line |
| --- | --- | --- | --- | --- | --- | --- |
| c0 | Default | 572 / 519 / 554 | 294/298, 1, 45 | 180 | 235 | 92 |
| sp | Default | 576 / 528 / 559 | 293/297, 1, 46 | 187 | 236 | 92 |
| all | Default | 541 / 486 / 525 | 303/308, 2, 64 | 148 | 236 | 59 |
| img960 | Default | 480 / 456 / 492 (two runs) | 243/255, 9, 5 | 158 | 190 | 91 |
| img640 | Default | 441 / 427 / 464 | 304/314, 7, 123 | 158 | 150 | 91 |
| c0 | Low overhead | 436 / 392 / 448 | 388/392, 1, 43 | 50 | 237 | 92 |
| fin | Default | 535 / 470 / 525 | 331/334, 0, 38 | 146 | 238 | 66 |
| fin | Low overhead | 443 / 391 / 695 | 382/386, 1, 28 | 75 | 239 | 66 |

- In the first evaluation, the cascade with Qwen3.8 took 660 ms on the low-overhead harness, slower than the default. After X3 fixed the use of stale frames after a result arrived, it now takes 436 ms under the same conditions.
- Early release of click lines saved 33 ms to complete the first line in S1 (92 → 59). Smaller screenshots cut time to first token from 236 ms to 190 (960) and 150 (640), but at 640 the click hit rate (hits / clicks) fell from 86% to 69%.
- In the 1st img960 run, the executor returned an empty response to the opening “Start” and sent no commands for the full 60 s (9 missed targets). This occasional problem at S1 startup did not occur in other groups. The table reports the other two runs separately.
- The final configuration was 37 ms faster on average on the default harness (mainly the first line, 92 → 66) but no faster on the low-overhead harness (443 vs. 436). The first line was 26 ms faster, but “appearance → decision frame” went from 50 to 75 ms, with p90 reaching 366. The cause remains unconfirmed. It may be related to when a unit starts after a result arrives with 0.1 s units; we did not verify this.

## 6. Accuracy comparison

- Task completion: we ran 1 pass over 90 tasks for each combination of switches and paired each task with baseline c0 on the same code and serving instance. Only tasks with different outcomes on the two sides count in the sign test. Repeating the baseline (fix verification vs. c0) gave 2 tasks that passed only with c0 and 2 that passed only in the other run. That is the noise level for repeats of the same configuration.
- Full-duplex behavior: the entire expanded s3x suite (136 replay cases for ①②⑤, 68 closed-loop tasks × 3 passes for ③④⑥), run once each for the baseline and the final configuration.
- “No regression” means that the task completion count must be at least the baseline minus repeat-run noise (2–3 trials), with no significant paired difference. For each full-duplex behavior, the point estimate must be at least as high as baseline (for small samples we consider only the direction).

**Results** (same GPU and serving instance; c0 uses the `609cb90` defaults and MTP 3/1/4, the final configuration uses `0012509` and MTP 4/1/5):

| Metric | c0 | Final configuration |
| --- | --- | --- |
| Task completion (90 tasks × 1) | 64/90 = 71% [61%, 79%] | 68/90 = 76% [66%, 83%]; paired: 1 passed only with c0, 5 only with the final configuration, p = 0.22 |
| ① No premature action during a mid-utterance pause (64 replay cases) | 64/64 | 64/64, median first-command latency 0.68 → 0.40 s |
| ② Follow a self-correction (16 replay cases) | 0/16 | 0/16 |
| ③ Stop and follow the new instruction after an interruption (60 closed-loop trials) | 46/60 = 77% | 47/60 = 78% |
| ④ Stop when done (60 closed-loop trials) | 60/60 = 100% [94%, 100%] | 58/60 = 97% [89%, 99%] |
| ⑤ Ignore bystander speech (56 replay cases) | 43/56 = 77% | 42/56 = 75% |
| ⑥ Rapid screen changes (84 closed-loop trials) | 33/84 = 39% [30%, 50%] | 42/84 = 50% [40%, 60%] |

- The 2 losses in ④ were on the same task (`table_check_zh`, passes 0 and 1). The executor made one extra click in the wrong place after finishing. Tracking had not moved the click points in either trial. The 1 extra response in ⑤ was to “Sarah, click OK on your laptop” (far away). These were the executor's own decisions, with no clear link to the speed switches. But the point estimates did fall below baseline, so we did not change the defaults.
- Scoring for ③: both c0 and the final configuration used the pre-`a783656` version of sd-server's `s3_interrupt` check. Rescoring the two original tasks with the new check did not change either result (5/6, 6/6).
- Samples are small throughout. Only the gap in ⑥ (+9 trials) and the direction of the task completion change are informative.

## 7. Which defaults changed and which did not

**No code defaults changed.** Recommendations:

| Switch | Recommendation | Evidence |
| --- | --- | --- |
| `speculate_at` 0.1, `trailing_silence` | Make these cascade defaults, subject to confirmation by rerunning ④⑤ | First command −210 ms (sp vs. u1), no clear regression in task completion or full-duplex behavior (Section 6) |
| 0.1 s engine units | Recommend `--unit-seconds 0.1` for cascade deployments | Enables speculative drafting at 0.1 s; −43 ms on its own |
| `early_lines` | Make this a cascade default | First line −20 to −30 ms; changes release timing, not content |
| `track_lead` 0.02 | Recommend for cascade deployments | In ⑥, moving button 5/18 → 17/18 and 0.3 s layout shift 0/6 → 5/6. Adjusts the click only when the target has actually moved |
| `audio_prefetch` 1 | Enable only on low-jitter networks | −45 ms; the cost of reordering on real networks is unmeasured (the session ended before the netem test could run on the GPU machine) |
| `image_longest` 960 / 640 | No change | Downward trend at 960 (p = 0.12), significant regression at 640 (p = 0.04) |
| MTP 4/1/5 | No change (optional) | First line −25 ms in offline replay, no discernible gain in the closed loop |
| Prefix cache settings | No change | 0 hits |

Principle: for switches internal to the cascade backend (early speculative drafting, trailing silence, early release of click lines, screenshot size), change the cascade factory defaults when comparison runs show no regression. Engine and media-layer switches (0.1 s units, moving-target tracking, jitter buffer) affect all backends but have been verified only on the cascade. Leave their code defaults alone and list them as recommended cascade settings in the deployment instructions. Document serving parameters (MTP 4/1/5) in `tools/gpulab/README.md`.

## 8. Community approaches and sources

| Approach | Source | Relevance here |
| --- | --- | --- |
| Start recognition and the first executor step speculatively after 0.25 s of silence, confirm at 0.6 s, and discard if speech resumes. Remove the separate routing call. Encode each action on one line (about 8 tokens rather than 24 for JSON). Time from end of speech to first action fell from 2.0–3.0 s to 0.74–1.06 s | [SGLive RESULTS](https://github.com/sgl-project/sglang-omni/blob/main/examples/sglive/docs/RESULTS.md) (official SGLang-Omni example) | Our cascade already uses one line per action and lets the executor decide whether the utterance is a request. Early speculative drafting (`speculate_at`) moves drafting to 0.1 s of silence, with confirmation still at 0.25 s |
| Requests with images on a hybrid linear-attention model (Holo4-27B, based on Qwen3.8-27B) never got a partial prefix cache hit, even with `--hybrid-cache-checkpoints-level 3`. Only identical repeated requests hit | Same as above | Retested on SGLang 1.0.0: defaults, level 3, and `--mamba-radix-cache-strategy extra_buffer --page-size 64` all gave 0 hits (Section 5) |
| Two SGLang Mamba prefix cache strategies (`no_buffer` by default; `extra_buffer` adds overlap scheduling and caching at branch points) | [SGLang Qwen3-Next documentation](https://docs.sglang.io/cookbook/autoregressive/Qwen/Qwen3-Next) | We tried `extra_buffer` and still saw 0 hits for requests with images |
| Streaming sessions (append each input segment to a resident sequence), forking by reference, and shared session prefixes | SGLang [#19171](https://github.com/sgl-project/sglang/pull/19171), [#55135](https://github.com/sgl-project/sglang/pull/55135) (submitted by Thinking Machines), [#55134](https://github.com/sgl-project/sglang/pull/55134); summary in [Part 3 of the research notes](../research/scout-2026-12-18.md) | Hybrid linear-attention models do not support session sharing (returns 400). Forking with images requires recomputing the whole sequence. Not useful for the Qwen3.8 executor, so we did not implement it |
| Interleaved micro-turns: the same model alternates between processing an input chunk and producing an output chunk every 200 ms, without relying on an external framework to predict turn boundaries | [Thinking Machines: Interaction Models](https://thinkingmachines.ai/blog/interaction-models/) | Requires training and cannot be done by the cascade. The closest cascade equivalent is what we tested here: short units, an early speculative start, and release after confirmation |
| Stream multi-line actions and execute each line as soon as it is complete | SGLive, adapted from Freefall (RESULTS above) | We already release actions line by line. `early_lines` saves one more token by releasing click lines when the second coordinate reaches three digits, without waiting for a newline |
| Prefix caching for hybrid models can resume only at nodes with saved state, an open problem | [Tail-Replay (arXiv 2608.30310)](https://arxiv.org/pdf/2608.30310) | Background only: explains why 0 hits do not indicate a configuration error |
| The aiortc audio jitter buffer always waits for 4 complete packets before releasing the earliest (about 60 ms) | aiortc `rtcrtpreceiver.py`, `jitterbuffer.py` (source inspection) | The `audio_prefetch` switch |

## 9. What we did not do and what remains uncertain

- **We did not route between fast and slow models** (reasons above).
- **We neither folded the judge into recognition nor switched to a smaller judge.** The measurements put the judge off the critical path (only 3–5/83 trials waited for the judge before release), so this would not save time.
- **We did not implement streaming sessions or forking by reference.** Qwen3.8 is a hybrid linear-attention model. SGLang does not support session sharing for it, and forks with images require recomputing the entire sequence.
- **Prefix caching:** All three settings yielded 0 hits, so there was no speedup available. This needs SGLang support for partial hits on requests with images for hybrid models.
- **Failures on pop-ups, late-loading pages, and undo notifications are not latency problems** (see the analysis of ⑥). We did not address them here. Skipping a click if the target becomes obscured before dispatch and asking the model to look again could prevent clicks on pop-ups. We did not implement this because it would change multi-line command behavior: if an earlier line changes the color of a button used by a later line, that could also count as “obscured.”
- **Cost of the jitter buffer on real networks:** Local loopback has neither reordering nor loss, so it cannot show the cost of a smaller buffer. The session ended before the prepared netem test (`<workspace>/spd/remote/netem.sh`) could run. Real public-internet measurements belong to the net workstream.
- **Work still requiring GPU machine time:** Rerun ④⑤ once with the final configuration and c0 (about 15 minutes) to check for noise, then change defaults if confirmed. Measure the cost of `audio_prefetch` under netem jitter (about 5 minutes, no model needed). Determine why the final configuration was no faster in low-overhead S1. Testing audio levels from packets still in transit (Section 5.3) requires changing the engine–backend interface first.
- **Mac client:** When the screen is static, the client sends no frames, so command results wait the full `result_frame_wait` (0.3 s) before reaching the model. The harness sends 15 frames/s and cannot measure this. It needs a separate hardware test.

## 10. Machine time and reproduction

- The GPU machine started at 16:33:10Z and the experiments finished at 19:58:07Z. A server 503 then interrupted this session and cloud authentication expired. The machine sat idle until 21:45:50Z, when we copied the results back via direct ssh and ran `shutdown -h now` on the machine (startup and shutdown log: `<workspace>/spd/machine_time.log`). The experiments took about 3 hours 25 minutes, followed by about 1 hour 48 minutes idle, exceeding the rule to shut down after 20 minutes of inactivity. ssh was unreachable after shutdown. We could not check the cloud status (TERMINATED still needs confirmation). The machine already had a SGLang-Omni 0.3.0 environment and the Qwen3.8-27B-FP8 and Qwen3-ASR-1.7B weights. We added desktop software and the Python environment for the closed-loop harness (`<workspace>/spd/remote/setup.sh`). We did not install Qwen3-Omni (only 55 GB of disk space left).
- Remote scripts in `<workspace>/spd/remote/`: `run.sh NAME TAG PATCH PARTS EXTRA` (one condition: S1, low-overhead S1, S2, full S3, or ⑥, with requests logged through the forwarding proxy), `sweep.sh` (serving parameters and screenshot sizes), `fixval.sh` (silence fix verification), `phase2.sh`, `phase3a.sh`, `phase3b.sh` (run order for the groups here). Local analysis scripts in `<workspace>/spd/scripts/`: `s2stats.py`, `faststats.py`, `summary.py`, `stepstats.py`, `audio_lag.py`. Raw results were copied back to `<workspace>/spd/res/`.
- Timing breakdown: `python -m bench.latency DIR [--tasks PREFIX]` (the tool is in the repository at `server/tools/bench/latency.py`).
