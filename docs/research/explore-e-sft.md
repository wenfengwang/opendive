# LoRA SFT of MiniCPM-o 4.5: syntax, Chinese, turn-taking, and what it does not fix

[MiniCPM-o 4.5 behind the sd endpoint](minicpm-o-step4.md) · [Self-hosted omni models](self-hosted-omni-models.md) · [Server README](../../server/README.md)

**December 16, 2026 · One RTX PRO 6000 Blackwell (96 GB, shared with another job) · bf16 · results in `server/results/explore_e/`, scripts in [`server/sft/` at revision 946e3c8](https://github.com/wenfengwang/opendive/tree/946e3c896dd3867cc42b6d70d6d2b77a7ecda54d/server/sft)**

Question: can a small LoRA fine-tune of MiniCPM-o 4.5 teach it the command language, click positions on a 1280x720 frame, Chinese, and (added half way through, because the other tracks showed it was the real gap) the behaviours around turns: not acting on half a sentence, following a new request after an interrupt, finishing a multi-step request.

**Short answer.** Yes for the format and the language, for not jumping the gun on half a sentence, for following a new request after an interrupt, and, once the training data respected a limit of the duplex decoder, for multi-step requests: 12 of 15 closed-loop form tasks finished against 2 of 15 for the base model (the first attempt, which put several commands in one turn, finished 4 of 15; section D explains why). Clicks improve a lot but stay too coarse to be the main route: 22 to 48 of 100 on real screens against 96% for the grounded pipeline. LoRA is worth keeping as the layer that shapes MiniCPM-o's output format and turn behaviour, next to a grounder; it is not a substitute for one.

## A. Data

All sources are Hugging Face datasets and models whose cards state Apache-2.0 (checked through the Hub API on December 16, 2026). Nothing with a non-commercial or research-only license was used.

| Source | License | Size used | Content |
| --- | --- | --- | --- |
| `OS-Copilot/OS-Atlas-data`, `desktop_domain` Linux and macOS | Apache-2.0 | 2,502 + 1,502 training and 150 + 101 held-out requests, from 1,180 Ubuntu (1280x720, 2560x1440) and 1,312 macOS (1440x900, 2880x1800) screenshots | Real desktop screenshots with accessibility-tree names and boxes; the images are cut into sub-images |
| `OS-Copilot/OS-Atlas-data`, `web_domain` (`fineweb_3m_s11.zip`, read remotely) | Apache-2.0 | 2,000 training and 150 held-out requests | 1920x1080 crawled web pages with text-element boxes |
| `OS-Copilot/ScreenSpot-v2` desktop and web | Apache-2.0 | 300 requests, evaluation only | Human-written instructions on real desktop and web screenshots (reaches 108 in the shared comparison set) |
| `hexgrad/Kokoro-82M` | Apache-2.0 | 13 voices, English and Mandarin | Speech for every request; the model hears speech, not text |

Not used: `agent-studio/GroundUI-18K` (its card says test set, do not train), `showlab/ShowUI-desktop` (no license on the card), `osunlp/Multimodal-Mind2Web` (OpenRAIL), `ServiceNow/ui-vision` (a benchmark), OS-Atlas Windows desktop data (80 GB split archive, not needed). The OS-Atlas card puts the repository under Apache-2.0; the screenshots show third-party pages, and the card says nothing about their content rights. Datasets and checkpoints are not in the repository, only the scripts that rebuild them (`server/sft/README.md`).

Train and held-out requests never share a screenshot (the split is a hash of the image name). A sample is one screenshot, one spoken request and the command text of our grammar, with the click at the centre of the element box on the 0..1000 grid. Frames are scaled to at most 1280 on the long side.

| Set | Samples | Content |
| --- | --- | --- |
| v1 training | 7,704 | 6,004 clicks (click 80%, double, rclick, move; 30% Mandarin, about 80 common labels translated, the rest quoted in English), 1,200 `type`/`scroll`/`press`/`hotkey`/`wait`/`finish` on random screenshots, 500 speech that is not a request or silence (the model must stay silent) |
| v1 held-out | 541 + 300 out of distribution | OS-Atlas held-out images, ScreenSpot-v2, and 234 cases rendered by `tools/ground_cases.py` (the step 4 smoke page, 5 jitters of 6 layouts, and the editor, browser and desktop scenes), 8 to 16 Mandarin requests among them |
| v3 training | 3,162 | 1,000 multi-step requests on rendered forms with command results fed back, 700 interrupts followed by a new request (150 only a takeover, 220 more in Mandarin), 700 requests the user pauses in the middle of (546 continued, 154 abandoned), 600 v1 samples kept so nothing is forgotten |
| v3 held-out | 160 + 12 | The same kinds with other wording (field labels Username and Password, other typed text, other new-request sentences) |
| v3b training | 970 | 600 multi-step requests, one command per turn, 220 Mandarin interrupts, 150 v1 samples |

## B. Training

Only the language model is trained; the vision and audio towers are frozen and their output is computed once per sample (`server/sft/embed_cache.py`, `embed_cache_v3.py`) through the duplex wrapper's own streaming path, so the stored embeddings are what inference produces, chunk by chunk. A sample is replayed in the duplex layout: the system prompt, then per one-second unit `<unit>`, the frame, the audio embedding, optional text (command results, the interrupt note), and the target the model writes (`<|listen|>`, or `<|speak|>`, the command, `<|turn_eos|>`, `<|chunk_eos|>`), with the loss on the target tokens only. Commands of more than 17 tokens are split over units the way the model splits them. 70% of samples get gain and noise augmentation on the audio.

| | v1 | v3 | v3b |
| --- | --- | --- | --- |
| Start | base | v1 step 1000 | v3 step 300 |
| LoRA | r=32, alpha=64, dropout 0.05, q k v o gate up down (87.3 M of 8.28 B, 1.05%) | continued | continued |
| Optimizer | AdamW (0.9, 0.99), lr 1e-4, cosine to 10%, 3% warm-up, clip 1.0 | lr 5e-5 | lr 4e-5 |
| Batch | 4 x 2 accumulation = 8 | 2 x 4 = 8 | 2 x 4 = 8 |
| Steps | 1,040 planned 1,926; stopped, step 1,000 saved (about 1 epoch) | 300 of 395 planned (stopped for the time limit, 76% of an epoch) | 75 |
| GPU memory (peak, torch) | 31.8 GB with gradient checkpointing (34.9 GB in the longest batch) | 26.8 GB | 26.9 GB |
| Throughput | 1.5 samples/s, 1,200 tokens/s alone; 1.2 and 950 when the GPU was shared | 0.77 samples/s shared | 0.61 samples/s shared |
| Wall time | 66 min | 55 min | 16 min |
| Held-out token accuracy (mostly `<|listen|>` tokens, so high) | 0.755 (step 100) to 0.840 (step 1000), eval loss 0.679 to 0.472 | 0.882 (step 50) to 0.906 (step 250) on a mix of v3 and v1 held-out | 0.905 (step 50) |

v1 training loss went from 0.93 (step 10) to about 0.45 and was still falling slowly at step 1000. Checkpoints with optimizer state were written every 200 steps (100 for v3); v1 was resumed once after an out-of-memory stop caused by running next to the other job's caches, without a visible change in the loss. Logs: `server/results/explore_e/raw/train_*_log.jsonl`.

## C. Results

How it is measured: `server/sft/eval_duplex.py` drives the same `MiniCPMBackend` the server uses, unit by unit, with the screenshot as the frame and the Kokoro speech in the audio channel, 2 to 3 s of silence before the request and silence after, greedy decoding, until the model closes a turn and one unit more. Intervals are Wilson 95%. Baseline and adapter ran on the same case ids. Speech for training and evaluation comes from the same synthesizer (different cases, but not a different voice family), and no human speech was tested.

### C1. Single request, base against v1

663 cases shared by both runs. "Wrote a command" is the share of requests that produced a command line at all; "inside the target" counts every request, so a request without a command is a miss.

| Group | n | Base: wrote a command | Base: click inside the target | v1: wrote a command | v1: click inside the target |
| --- | --- | --- | --- | --- | --- |
| OS-Atlas screens (held-out images), English | 180 | 31.1% [24.8, 38.2] | 4/180 = 2.2% [0.9, 5.6] | 100% [97.9, 100] | 87/180 = **48.3%** [41.1, 55.6] |
| OS-Atlas screens, Mandarin request | 128 | 32.0% [24.6, 40.5] | 2/128 = 1.6% [0.4, 5.5] | 100% [97.1, 100] | 33/128 = **25.8%** [19.0, 34.0] |
| ScreenSpot-v2 desktop and web (out of distribution) | 108 | 14.8% [9.3, 22.7] | 1/108 = 0.9% [0.2, 5.1] | 99.1% [94.9, 99.8] | 37/108 = **34.3%** [26.0, 43.6] |
| Rendered smoke pages (out of distribution), English | 30 | 96.7% [83.3, 99.4] | 2/30 = 6.7% [1.8, 21.3] | 100% [88.6, 100] | 30/30 = 100% [88.6, 100] |
| Rendered smoke pages, Mandarin request | 30 | 70.0% [52.1, 83.3] | 5/30 = 16.7% [7.3, 33.6] | 100% [88.6, 100] | 30/30 = 100% [88.6, 100] |
| Rendered desktop scenes (out of distribution) | 60 | 78.3% [66.4, 86.9] | 3/60 = 5.0% [1.7, 13.7] | 100% [94.0, 100] | 13/60 = **21.7%** [13.1, 33.6] |
| `type` `scroll` `press` `hotkey` `wait` `finish`, English | 60 | 68.3% [55.8, 78.7] | exact command 23/60 = 38.3% [27.1, 51.0] | 100% [94.0, 100] | exact command 59/60 = **98.3%** [91.1, 99.7] |
| the same, Mandarin | 27 | 44.4% [27.6, 62.7] | exact command 8/27 = 29.6% [15.9, 48.5] | 100% [87.5, 100] | exact command 26/27 = **96.3%** [81.7, 99.3] |
| Speech that is not a request, or silence | 40 | 0/40 = 0% [0, 8.8] false triggers | | 0/40 = 0% [0, 8.8] false triggers | |

- **Syntax and language.** Every v1 answer was a valid command line (the baseline wrote no command on 69% of real-screen requests and produced garbled lines on 8.9% of Mandarin ones), Mandarin requests are understood (26 of 27 exact, 95% interval 82 to 99%), and it does not start talking on its own. The grammar, `type "text"` quoting and the verb choice (double, right click, move) are learned from 8,000 samples.
- **Clicks.** From 1 to 4 correct in 100 to 34 to 48 in 100, and all of the out-of-distribution smoke pages. The wrong clicks are still far off (median miss 112 px on the OS-Atlas screens, 134 px on ScreenSpot-v2, 274 px with Mandarin requests on real screens): the model sees a 448 px frame, and about 40 tokens of the picture describe a button of 30 px. This did not change at 1,000 steps and it is where a grounder takes over (step 5: 96% with Holo-3.1-4B). The rendered smoke pages reach 100% because they look like each other and the model learns their layout; the editor, browser and desktop scenes, which it never saw, stay at 22%.
- **Latency.** The adapter adds no cost: median prefill and generate per unit are the baseline's (same shapes, the LoRA is merged into the weights at load).

### C2. Turn behaviour, open loop

`server/sft/eval_v3.py` replays a planned timeline (frames, speech, the interrupt note) through the backend and lets the model write; nothing is fed back from what it wrote. Held-out wording and held-out field labels. `rejudge_v3.py` counts a click when a unit's text starts a line with `click`, in either syntax.

| Test | n | Base | v1 | v3 (300 steps) | v3b |
| --- | --- | --- | --- | --- | --- |
| Request cut by a pause, then finished: a command before the user finished (lower is better) | 45 | 24/45 = 53.3% [39.1, 67.1] | 44/45 = 97.8% [88.4, 99.6] | 4/45 = **8.9%** [3.5, 20.7] | 3/45 = 6.7% [2.3, 17.9] |
| the same: the click request is answered after the rest arrives | 45 | 18/45 = 40.0% [27.0, 54.5] | 44/45 = 97.8% [88.4, 99.6] | 41/45 = 91.1% [79.3, 96.5] | 44/45 = 97.8% [88.4, 99.6] |
| Request abandoned after a pause: a command anyway (lower is better) | 15 | 7/15 = 46.7% [24.8, 69.9] | 13/15 = 86.7% [62.1, 96.3] | 0/15 = **0%** [0, 20.4] | 2/15 = 13.3% [3.7, 37.9] |
| Interrupt after typing started, English: a click on the new request | 28 / 26 / 27 / 27 | 22/28 = 78.6% [60.5, 89.8] | 26/26 = 100% [87.1, 100] | 27/27 = 100% [87.5, 100] | 27/27 = 100% [87.5, 100] |
| Interrupt after typing started, Mandarin: a click on the new request | 10 / 11 / 11 / 11 | 1/10 = 10.0% [1.8, 40.4] | 11/11 = 100% [74.1, 100] | 11/11 = 100% [74.1, 100] | 11/11 = 100% [74.1, 100] |
| Old typing written after the interrupt, among those that had started typing | 28 / 26 / 27 / 27 | 0/28 [0, 12.1] | 0/26 [0, 12.9] | 0/27 [0, 12.5] | 0/27 [0, 12.5] |
| Takeover only (nothing said), text written afterwards (lower is better) | 3 | 1/3 | 0/3 | 0/3 [0, 56.2] | 0/3 [0, 56.2] |

v1, trained only on complete requests, learned that speech means act now: it answers 98% of half sentences before the user has finished, and 87% of requests the user abandoned. The baseline already does this half the time. The pause data corrects it (4 of 45 and 0 of 15) without making the model late (41 of 45 still get answered once the sentence is finished). This is the largest effect in the experiment and it is on the weakest part of the duplex route.

The English baseline is better than step 5's closed loop (2 of 6) suggested: in a replay where the new request comes at a fixed time and the old command was written, 22 of 28 are followed. The Mandarin gap, 1 of 10 against 11 of 11, is real.

### C3. Closed loop on the form scenarios

`tools/scenario.py` runs a simulated client over WebRTC against the real engine: a form that follows the commands the model sends and redraws, Kokoro speech (`af_heart`) started after the engine has run two units, descriptions grounded by a keyword table of the page (`--oracle`; the grounder is not what is being measured), sampling at temperature 0.7 as served. Success means the form ends in the asked state.

| Test | n | Base | v3 | v3b |
| --- | --- | --- | --- | --- |
| Three steps: click Name, type John, press tab | 5 | 1/5 = 20.0% [3.6, 62.4] | 1/5 = 20.0% [3.6, 62.4] | 5/5 = 100% [56.6, 100] |
| Five steps, one sentence | 5 | 0/5 = 0% [0, 43.4] | 2/5 = 40.0% [11.8, 76.9] | 3/5 = 60.0% [23.1, 88.2] |
| Five steps, three sentences | 5 | 1/5 = 20.0% [3.6, 62.4] | 1/5 = 20.0% [3.6, 62.4] | 4/5 = 80.0% [37.6, 96.4] |
| All three | 15 | 2/15 = 13.3% [3.7, 37.9] | 4/15 = 26.7% [10.9, 52.0] | 12/15 = **80.0%** [54.8, 93.0] |
| Median number of commands written (3 / 5 / 5 asked) | | 1 / 1 / 1 | 1 / 4 / 2 | 3 / 5 / 5 |
| Five steps, with the model's own coordinates (no grounder) | 5 | 0/5 = 0% [0, 43.4] | 0/5 = 0% [0, 43.4] | not run |
| Interrupt: typing started | 8 | 7/8 = 87.5% [52.9, 97.8] | 8/8 = 100% [67.6, 100] | 8/8 = 100% [67.6, 100] |
| Interrupt: the old command went on after `audio_clear` | 7 / 8 / 8 | 1/7 = 14.3% [2.6, 51.3] | 0/8 = 0% [0, 32.4] | 0/8 = 0% [0, 32.4] |
| Interrupt: the new request was clicked | 7 / 8 / 8 | 5/7 = 71.4% [35.9, 91.8] | 8/8 = **100%** [67.6, 100] | 8/8 = 100% [67.6, 100] |

Track A measured the baseline at 4 of 15 and 2 of 6 in its own harness; the numbers here come from this harness and are the ones to compare with each other. Samples are five runs per cell, so the intervals are wide (the lower end of 12 of 15 is 55%); one training run per adapter, no seeds repeated.

### C4. Forgetting

12 text questions (English and Mandarin: facts, arithmetic, translation, code, a short explanation) and one image question, greedy, through the model's own `chat`. Base 12/12, v1 12/12, v3 12/12, v3b 12/12. The image description of an editor screenshot is unchanged in kind ("a screenshot of a Visual Studio Code editor displaying a Python script ..."). Twelve questions can show gross damage, not a few points of loss; Gander's own SFT lost 6 points on WorldSense, which this check could not see.

### C5. Single request after v3, and the end-to-end smoke

After the behaviour training the single-request skills of v1 are still there. On the 217 cases shared by base, v1 and v3 (15 to 45 per group; the intervals are wide): every request answered with a valid command (45/45, 45/45, 29/29, 15/15, 15/15, 15/15 in the six click groups), clicks inside the target 21/45 [32.9, 60.9] on real screens in English (v1 the same, 21/45), 14/45 with Mandarin requests (v1 12/45), 11/29 on ScreenSpot-v2 (v1 6/29), 15/15 and 15/15 on the rendered smoke pages, `type` and the other commands exact 14/15 and 13/15 (v1 15/15 and 14/15), no false triggers in 23 requests that were not requests (`compare_single_step_v3_subset.md`). The v3b adapter was checked on the turn tests and the forgetting questions only, not on this set.

**End-to-end smoke** (`tools/scenario.py single`, simulated client over WebRTC, the server's engine, step 4's prompt with the model's own coordinates and no grounder, espeak speech as in step 4, speech started after the engine has run two units, jittered smoke pages: large blue Submit, gray Cancel, 110x44 px OK and Help at 1280x720, 3 runs each):

| | Base | v3b |
| --- | --- | --- |
| Runs that clicked | 12/12 [75.7, 100] | 12/12 [75.7, 100] |
| First click inside the target | 3/12 = 25.0% [8.9, 53.2] (all three on the large Submit) | 12/12 = **100%** [75.7, 100] |
| First click after the end of the speech, median | 1.97 s | 1.99 s |
| Prefill + generate per unit, median | 294 + 97 ms | 258 + 87 ms |

The first command comes as late as before: the delay is the model deciding that the user has finished, and the adapter does not move it. These pages look like the rendered pages the adapter was trained on (rounded coloured buttons on a plain background), so 12 of 12 says the plumbing works and the adapter does not break the engine, not that it clicks well on real screens; C1 has those (22 to 48%). The first attempt at this smoke (the `e2e_bench.py` of step 5 at this commit) schedules the speech from the connection time and the engine started about 10 s later on the shared GPU, so no audio reached it in base or adapter runs; those runs were discarded and the scenario tool, which waits for the engine, was used.

## D. Failure modes

1. **Clicks stay coarse.** The model sees 448 px and about 64 tokens per frame. Wrong clicks miss by a median of 112 px (OS-Atlas), 134 px (ScreenSpot-v2) and 274 px (Mandarin requests on real screens). Mandarin clicks are 26 to 31% against 47 to 48% in English, because the translated label lists were short and most Mandarin requests quote the English label. This is the part that a grounder owns.
2. **SFT on complete requests alone makes turn-taking worse.** v1 answers 98% of half sentences before the user has finished and 87% of abandoned ones (the baseline: 53% and 47%). Whoever fine-tunes this model on request-and-answer pairs must also train on pauses.
3. **Several commands in one turn cannot be written.** The first multi-step set separated the commands of a turn with newlines. MiniCPM-o's tokenizer has 6,965 token ids in `bad_token_ids`, which the streaming decoder never samples, and the newline token (198) and parentheses are among them. The trained model wrote spaces where the targets had newlines (`click 504,278 type "Berlin" click 504,491`), which the parser cannot split, and wrote long running descriptions that never close (`click "the Name field with the label 'Name' above it and ...`). The loss looked fine because it is averaged over tokens that are mostly `<|listen|>`. Fixed by one command per turn with the results text and the new frame fed before the next (v3b), 12 of 15 instead of 4 of 15. The earlier open-loop test of the old format, 5 trajectories, wrote 0 whole chains; this was found by reading the model's output in the closed loop, not from any metric.
4. **A multi-step task can still stop early or choose the wrong field.** Of the three v3b failures in 15 runs, two wrote four of five commands and stopped before the last click; the other one clicked the Email field before typing. 5 runs per cell cannot rank them.
5. **The old command is not the problem after an interrupt, the new one is.** In the base model the typing command is cancelled by the engine (0 updates after `audio_clear`, as in step 5) and the model follows the new request 71% of the time in the closed loop and 79% in the open loop; with Mandarin it is 10%. After SFT 100% (8 of 8 closed loop, 27 of 27 open loop, 11 of 11 Mandarin). Interrupts at the very start of a command, when the model had not written anything yet, are the cases the base still gets right 5/7 times; they are in the table as well.
6. **One voice family.** Training and the evaluation speech come from Kokoro-82M. The 30 smoke-page cases and the end-to-end smoke use espeak, a very different voice, and v1 and v3b click them 30/30 and 12/12, so the adapter did not tie itself to one voice, but human speech with noise and accents was not tested. Gander's recipe (synthesized voices with cloning, real interruptions) is a better source.
7. **Harness traps, for whoever repeats this.** Scheduling speech from the connection time loses it when the engine starts late (the discarded end-to-end runs). A judge that only counts `ready` updates misses every click written as `click "description"`, which is a `ground` update until a grounder places it (the first v3 open-loop numbers undercounted all description-syntax answers until `rejudge_v3.py` scored the saved text). More than two 22 GB model processes next to each other ran the card out of memory twice (jobs died at load, not mid-run).

## E. Is LoRA worth being the main line?

**Yes, as the layer that turns MiniCPM-o into a model that speaks our command language and takes turns properly, next to a grounder. No, as the way to get clicks right.**

- **What it buys, measured.** Valid commands from 31% (real screens) to 100% of requests; exact `type`/`scroll`/`press`/`hotkey`/`wait`/`finish` 38% to 98% (Mandarin 30% to 96%); not acting on half a sentence 53% to 7%; following a new request after an interrupt in Mandarin 10% to 100%; multi-step form tasks 13% to 80%. Together with the grounder of step 5 (96% of clicks) these are the three failures step 5 left standing (answering at all, multi-step, interrupts), all addressed by about 1 h of training on 8,000 samples and 20 minutes on 1,000 more.
- **What it costs.** 27 to 35 GB of GPU for training (one card), no inference cost (the adapter is merged into the weights at load: per-unit prefill and generate are the baseline's), 1 to 2 hours per iteration including the embedding cache (the towers are frozen, so embeddings are computed once). No loss in the 12 general questions and the image question. Data to rebuild is scripted (`server/sft/`), all from Apache-2.0 sources.
- **What it does not buy.** Click accuracy. 22 to 48% inside the target on real screens at 448 px, against 96% for a grounder, and no sign that more steps change that (the v1 curves flatten). A larger LoRA or more clicks data is not the route; a higher-resolution vision input or a grounder is.
- **Against the alternatives.** If track D's Qwen3-Omni (91% on ScreenSpot-v2, three-step commands 8 of 8 without tuning) can replace MiniCPM-o for the listening job, this adapter is not needed. If MiniCPM-o stays, because it is the model that takes audio and frames in one stream, the adapter is the part that makes it usable, and what is left is data realism: human speech, real interruptions, longer tasks, other screens.
- **What I would do next.** Add this training step to the MiniCPM route as the default: v1 data plus the pause and one-command-per-turn data, 1 epoch. Replace the synthetic forms with recorded sessions (the engine already keeps the frames, text and timings of each unit), use human or cloned voices, add `say` and `wait` turns for the user who stops mid-sentence, and re-measure closed loop with the real grounder.

## F. Unverified

- **Human speech.** Everything the model heard in training and in most tests is synthetic (Kokoro, a few espeak cases). Interrupt timing, accents, noise and overlapping speech are not covered.
- **A real grounder together with the adapter.** The closed-loop tests used a keyword table of the test page in place of Holo-3.1-4B, to isolate the model's behaviour. The two together were not run. The adapter writes descriptions in the quoted style for that case; their length on real pages is unknown (the base writes long ones, and v3 did too in the closed loop).
- **Closed loop beyond five runs per cell, and any seed variation.** One training run per adapter. The differences between v3 and v3b on the turn tests (premature 4/45 against 3/45, abandoned 0/15 against 2/15) are inside the intervals.
- **v3 was stopped at 300 of 395 steps and v3b at 75 steps** to fit the time limit; neither converged in the sense of a flat loss, and a longer run was not tried.
- **Long sessions.** The adapter was trained on sequences of up to about 25 units. Behaviour over minutes (the context window, the 1,500-token audio cache reset) with the adapter merged was not run.
- **Single-request skills of v3b.** C5's regression check ran on v3 (300 steps); v3b was checked on the turn tests, forgetting questions, form scenarios and the smoke only.
- **Other platforms and screens.** The data is Linux, macOS and web. Windows desktops, mobile screens and dense professional software were not used.
- **The size of the forgetting.** 12 questions and one image catch gross damage only; the Gander paper reports a 6-point drop on WorldSense after its own SFT, which a check this size cannot see.
- **Why v1 click accuracy plateaus.** I infer it is the 448 px, 64-token frame; I did not run higher resolution (several slices per frame) through the adapter. A 6-slice embedding cache was started and dropped on instruction.

## Where things are

| What | Where |
| --- | --- |
| Scripts | [`server/sft/` at revision 946e3c8](https://github.com/wenfengwang/opendive/tree/946e3c896dd3867cc42b6d70d6d2b77a7ecda54d/server/sft) (data, speech, embedding caches, training, evaluation; `README.md`), `server/tools/scenario.py` (`--lora`, `--oracle`, waits for the engine), `server/src/sd_server/model/minicpm.py` and `__main__.py` (`--lora DIR` merges a PEFT adapter at load) |
| Results | `server/results/explore_e/` (`README.md` lists the files) |
| Adapters (not in the repository) | On the GPU machine: `<workdir>/trackE/adapters/v1_step1000`, `.../v3_final` (v3, 300 steps), `.../v3b_final` (v3b, the one to use); each holds `adapter_config.json` and `adapter_model.safetensors`, 349 MB, rank 32. Training state with optimizer: `<workdir>/trackE/runs/{v1,v3,v3b}/step-*` |
| Data and caches | On the GPU machine: `<workdir>/trackE/data/` (18 GB) and `.../cache/` (27 GB) |
| Use with the server | `python -m sd_server --backend minicpm --model DIR --lora <workdir>/trackE/adapters/v3b_final` |

The machine is a spot instance and was left running; the other job's directory was not touched.
