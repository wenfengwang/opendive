# Plan A: MiniCPM-o 4.5 listens, a GUI grounder points

[Step 4 measurements](minicpm-o-step4.md) · [Self-hosted omni models](self-hosted-omni-models.md) · [Server README](../../server/README.md)

**December 16, 2026 · One RTX PRO 6000 Blackwell (96 GB, sm_120) that another job was also using · raw JSON in `server/results/step5/`**

Step 4 left one hard problem: MiniCPM-o sees 448 px frames and wrote click coordinates that landed above the target (4 of 12 clicks inside it). Plan A removes the coordinates from its job. MiniCPM-o still hears, decides when the user has finished and writes the intent, now as `click "the blue Submit button"`. A GUI grounding model reads the full-resolution frame of the unit that wrote the command and returns the pixel position. The command goes out with the capture time of that frame, as before.

The result is that clicks land. In 25 end-to-end runs per mode on a jittered 1280x720 page set, MiniCPM-o's own coordinates landed inside the target 3 times, the grounded pipeline 24 times. Grounding costs 0.3 s of GPU time on the 4B model when the GPU is free, and it does not slow the unit loop. What plan A does not fix is the model's side: whether it answers at all, multi-step requests (8 of 30 finished), and the reaction to an interrupt (the old command stops every time, the new request is acted on one time in three).

The items step 4 left open: a session needs the model's context window (without it a 9.5-minute session stopped answering after two minutes and fell behind real time; with it, 18 of 19 requests were answered and memory stayed flat), Chinese works once the test speech is intelligible (step 4's garbage was the espeak voice), and one loaded model serves one session, so two sessions need two models.

## A. Choosing a grounder

Ids, licenses and sizes are from the Hugging Face API and model cards (December 16, 2026). The prompt and output format are from H Company's `hai-cookbook` Holo2 localization notebook, the `Holo-3.1-4B` card and the MLX card of its 4-bit conversion.

| Model | Hugging Face id | License | Size | Decision |
| --- | --- | --- | --- | --- |
| Holo-3.1-4B | `Hcompany/Holo-3.1-4B` | Apache-2.0 | 5.2 B parameters stored, 8.5 GB in bf16 | Tested |
| Holo-3.1-9B | `Hcompany/Holo-3.1-9B` | Apache-2.0 | 9.4 B, 17.5 GB | Tested |
| Holo4-35B-A3B | `Hcompany/Holo4-35B-A3B` | Apache-2.0 | 35 B MoE, 3 B active, 65 GB bf16 (an FP8 copy exists) | Tested |
| Holo4-27B | `Hcompany/Holo4-27B` | CC BY-NC 4.0 | 27 B | Excluded: not commercial |
| UI-Mate-27B | `tencent/UI-Mate-27B` | Apache-2.0 | 27 B | Not tested: an agent checkpoint that writes reasoning and `pyautogui` tool calls through its own harness, not a point grounder |
| Qwen3.8-27B | `Qwen/Qwen3.8-27B` | Apache-2.0 | 27 B | Not tested: a general model; no localization format was found on its card |

The Holo models share one interface. The image goes in first, the text prompt second:

```
Localize an element on the GUI image according to the provided target and output a click position.
 * You must output a valid JSON following the format: {ClickCoordinates schema}
 Your target is:
the Submit button
```

The answer is `{"x":733,"y":680}`, integers on a 0 to 1000 grid over the image the model was given, thinking off, greedy. The image is resized with Qwen's `smart_resize` (patch 16, merge 2, so multiples of 32; the processor allows 65,536 to 16,777,216 pixels). A 1280x720 frame becomes 1280x704 and 1061 prompt tokens. `grounding/holo.py` follows this recipe and maps the grid position back to pixels of the frame it was handed.

**Running on sm_120.** All three load and answer in bf16 with torch 2.8.0+cu128 and Transformers 5.27.1 (Holo-3.1 is `Qwen3_5ForConditionalGeneration`, 8 full-attention and 24 gated-DeltaNet layers; Holo4-35B-A3B is `Qwen3_5MoeForConditionalGeneration`, 256 experts, 8 active). Four things had to be dealt with:

- Transformers 5 and MiniCPM-o's 4.51 cannot share a process, so the grounder is its own service (below).
- `torchvision` and the `python3.12-dev` headers (Triton compiles a helper with gcc) were missing on the machine. `python3.12-dev` was installed with apt.
- Transformers tries to fetch Hub kernels from `kernels-community`; that is refused here (`USE_HUB_KERNELS=0`, no `kernels` package) because it executes downloaded code.
- The 35B MoE crashes in Transformers' automatic experts choice on torch 2.8 (`memory_clock_rate` is missing from the device properties); `experts_implementation="grouped_mm"` works.

Transformers prints a warning that Triton 3.4.0 is too old for Blackwell with `flash-linear-attention`. To see whether it mattered, the 4B model was run on the 110 synthetic and ScreenSpot cases with the DeltaNet kernels replaced by Transformers' PyTorch reference: 87 of 110 answers differ, by 1 to 4 grid units (a few pixels) in 73 of them and up to 80 in one; hits differ in 1 case (102 against 101). The kernels are not corrupting results, but they are not bit-identical to the reference. Decoding is greedy, and repeating every case twice gave identical answers 284 of 284 times for all three models, so "several runs" below means different layouts, not repeated draws.

## B. Offline accuracy

284 cases, one answer per case, a hit is a point inside the target box:

- **synth** (30): the smoke test page at 1280x720 and 1920x1080: a large Submit, a Cancel, and 110x44 px OK and Help buttons, five jittered layouts each, natural-language targets ("the blue OK button").
- **desktop** (174): rendered by `tools/desktop_scenes.py` at 1280x720: a dark code editor (menu bar, 16 px activity-bar icons, file list, tabs with 16 px close buttons, status bar), a browser page (toolbar arrows, reload, address bar, bookmark star, nav links, search, three product cards with buttons, footer links) and a desktop with a menu bar, tiny wifi and battery icons, folder icons, a dialog (checkbox, three buttons) and a dock; three seeds each.
- **screenspot** (80): ScreenSpot-v2 (`OS-Copilot/ScreenSpot-v2`, Apache-2.0), 10 random items from each of 8 groups (desktop and web, text and icon, three desktop sources), scaled down to fit 1280x720 the way the client's video would.

| | Holo-3.1-4B | Holo-3.1-9B | Holo4-35B-A3B |
| --- | --- | --- | --- |
| All 284 | 270 (95.1%) | 277 (97.5%) | 269 (94.7%) |
| synth, 30 | 30 | 30 | 30 |
| desktop, 174 | 169 (97.1%) | 173 (99.4%) | 166 (95.4%) |
| ScreenSpot-v2 scaled to 1280, 80 | 71 (88.8%) | 74 (92.5%) | 73 (91.2%) |
| ScreenSpot icons / text, 40 each | 33 / 38 | 35 / 39 | 35 / 38 |
| ScreenSpot-v2 at native resolution, 80 | 75 (93.8%) | 74 (92.5%) | not run |
| Time to first token (1280x720) | 77 ms | 110 ms | 280 ms |
| Whole answer (about 14 tokens) | 288 ms | 640 ms | 794 ms |
| GPU memory, weights / peak | 8.5 / 8.9 GB | 17.5 / 18.0 GB | 65.4 / 65.8 GB |

The 95% intervals on the 284 are about plus or minus 2.5 points (4B 91.9 to 97.0, 9B 95.0 to 98.8, 35B 91.5 to 96.8), and on the 80 ScreenSpot items about plus or minus 7. The 9B is ahead on the full set, but the three are not clearly different on ScreenSpot. The 35B-A3B is not better than the 4B and is 2.7 times slower. Time to first token is the image prefill; the 1920x1080 synth cases took 139 ms (4B). Latencies come from the three offline runs, which look uncontended: per-call times are tight (95th percentile within 2% of the median for the 4B, 35B and 9B). Another job's first process on the machine was seen at 10:52 and its session opened at 10:39, after these runs finished. The native-resolution ScreenSpot runs were made later, with the other job active, and are slower for that reason (418 ms and 851 ms for the 4B); only their accuracy is used.

The 4B on native-resolution ScreenSpot images scored 75 of 80 against 71 for the same items scaled to 1280 wide. The five-item difference is inside the noise, but the direction is plausible: the client's 1280x720 video costs small icons some accuracy.

Where they miss: 28 distinct cases were missed by at least one model, 2 by all three. Misses are mostly ambiguous or icon-only targets ("fill in red", "open the image in memo", "save file" on a toolbar icon), the 18 px checkbox and the dock icon labelled by one letter, not the small text buttons.

Transformers decodes at about 16 ms per token for the 4B and 41 ms for the 9B here, so most of the 4B's 288 ms is the 14 answer tokens after the 77 ms prefill. A serving stack with faster decoding (vLLM, SGLang) or a forced `{"x":` prefix should cut it; neither was tried.

**Choice for the pipeline: Holo-3.1-4B.** It is as accurate as the 35B on these sets, 8.5 GB, and 0.3 s. The 9B is the step up if accuracy matters more than 0.35 s.

## C. The pipeline

```
speech + 448 px frame ─► MiniCPM-o 4.5 (duplex, text only) ─► click "the Submit button"
                                                                   │  (frame of that unit, 1280x720)
frame.image() ─► POST /locate?target=… ─► grounder service (Holo-3.1-4B) ─► x, y in frame pixels
                                                                   ▼
                              computer.click at [x, y], input_video_capture_ntp_ms of that frame
```

- **Grounder interface** (`grounding/base.py`): `locate(image, target) -> Located(x, y) | None`, in pixels of the image given. `FakeGrounder` answers from a table and records calls; `HoloGrounder` is the Transformers implementation; `RemoteGrounder` and `grounding/serve.py` put any grounder behind `POST /locate?target=TEXT` with a PNG body, one request at a time. The service exists because Holo needs Transformers 5 and MiniCPM-o 4.51.
- **Prompt** (`GROUNDED_PROMPT`): the same commands, but point verbs take a quoted description and the model is told never to write coordinates.
- **Parser**: `click`, `double`, `rclick` and `move` followed by a description (quoted or not) produce a `ground` update that holds the command without its position. The closing quote ends the line, so a grounded click does not wait for the model to end its turn. Numeric `click X,Y` still parses, which is how the baseline runs.
- **Engine**: all updates leave through one ordered outbox. A `ground` update waits there while the service runs; the unit loop keeps prefilling and generating; later commands queue behind it, so the model's order is kept; an interrupt bumps a generation counter and everything the old generation held is dropped, including a click still being grounded. A description that is not found sends nothing and tells the model `failed (target not found on the screen)` in the next unit. A grounder that raises (service down, timeout) is handled the same way and does not stop the outbox.
- **Frames and coordinates**: the grounder receives the full-resolution frame object of the unit in which the verb appeared, not a later frame, so the click's capture time is that frame's and the position belongs to that frame. The returned position is in that frame's pixels, which is the convention `computer.click` already used (`FrameRef` width and height). The 448 px copy only exists inside MiniCPM-o.
- **Tests without a GPU** (`server/tests`): 54 parser tests (15 new: descriptions, and the unit-boundary space), 20 engine tests (9 new: described click grounded on its frame, a slow grounder does not stall the model and keeps the old frame's capture time, order behind a grounded click, interrupt drops a click being grounded and what waited behind it, the next request after an interrupt is grounded and sent, not-found, no grounder, a grounder that raises, and one session at a time on a one-model server), 15 grounding tests (answer parsing, grid to pixel mapping and clamping, the prompt, the fake, the HTTP client and server including Chinese descriptions, not-found and timeout). The suite is 194 tests, up from 155; the original 155 still pass (one parametrized case, `click here`, changed meaning: it is now a click on something called "here" and is grounded, and `click 500 300` took its place as the rejected line).
- **GPU tests** marked `gpu`: Holo on the smoke page in four layouts (`SD_HOLO_MODEL`), and a spoken click request through WebRTC, MiniCPM-o and the grounder service (`SD_MINICPM_MODEL`, `SD_GROUNDER_URL`).

Two defects found on the way and fixed in `MiniCPMBackend`: the model's audio encoder cache survived `duplex.prepare`, so a backend reused for a second session carried the first session's audio into it (the `audio_past_key_values … exceed 1500, reset` warnings in short runs); `reset` now clears it. And a harness flaw: speech was scheduled at a fixed time after connecting, but the engine starts 1 to 5 s later when the GPU is busy, so the start of the utterance was sometimes lost. The first batch of runs made that way was thrown away; every number below starts the speech after the engine has run two units.

## D. End to end: plan A against MiniCPM-o's own coordinates

Setup as in step 4: loopback WebRTC, a simulated client sending the rendered page at 15 fps and espeak speech (English, 16 kHz), one unit per second, MiniCPM-o in bf16 with speech synthesis off. The speech starts one second after the engine has run two units. Both modes ran with the same cases and the same seeds, interleaved, so whatever the machine did affected them alike. **Direct** is the step 4 prompt and its 0..1000 coordinates. **Plan A** is `GROUNDED_PROMPT` plus Holo-3.1-4B in its own process (bf16, 8.5 GB). Cases: large blue Submit and gray Cancel at 1280x720, 110x44 px OK and Help at 1280x720, 110x44 px OK at 1920x1080. A run counts as a hit when its first click lands inside the target box.

**Jittered layouts**, the button positions shifted by up to 60 x 50 px with the run number as the seed, 5 runs per case and mode, 25 per mode:

| | Direct | Plan A |
| --- | --- | --- |
| Runs that clicked | 25 of 25 | 24 of 25 |
| First click inside the target | **3 of 25 (12%)** | **24 of 25 (96%)** |
| Of the clicks made, inside the target | 3 of 25 | 24 of 24 |
| Submit / Cancel / OK 1280 / Help 1280 / OK 1920 | 1 / 0 / 1 / 0 / 1 of 5 each | 4 / 5 / 5 / 5 / 5 of 5 each |
| Speech end to first click (median) | 2.04 s | 2.35 s |
| Age of the frame when the client gets the click (median) | 1.50 s | 1.75 s |
| Grounding time (median) | none | 0.72 s |
| Unit time, prefill + generate (median) | 276 + 91 ms | 275 + 91 ms |
| Skipped units | 0 | 0 |
| Commands admitted by the Python port of the client's freshness gate | 25 of 25 | 24 of 24 |
| Capture time vs the frame the client sent (median error) | 2 ms | 2 ms |

**The step 4 positions** (no jitter; Submit, Cancel and the 1920x1080 OK, 3 runs each): Direct 2 of 9 (both on the large Submit), Plan A 9 of 9. Step 4 had 4 of 12 for direct with a different set of cases. Direct clicks that missed were again above the target, for example y=420 and 432 against a Submit box starting at 468. On the large Submit at its fixed position direct sometimes lands (2 of 3 here, 4 of 5 in the Chinese runs below); anywhere else it does not.

What this shows:

- The coordinates are what was wrong, and plan A fixes them: 24 of 24 grounded clicks landed, including the 110x44 px buttons at 1920x1080 that direct never hit.
- Plan A adds about 0.3 s to the first click and does not change the cost of a unit. The grounder runs beside the unit loop, not in it. Nothing was skipped.
- The one run without a click is the model not answering, which plan A does not touch. Direct answered 25 of 25 and plan A 24 of 25; 25 runs cannot tell whether the two prompts differ in how often the model answers.
- **These timings are about twice what the machine does when it is free.** Another job (`/home/user/work/trackB`, `elements_bench.py`) was using the same GPU the whole time, which is why prefill is 275 ms where step 4 measured 133 ms. In the discarded first batch (its speech timing was wrong, its timings are fine) 11 of 25 grounded runs had a unit prefill under 180 ms, and the seven fastest took 130 + 40 ms per unit and 320 ms for grounding, which matches the offline 288 ms. No run in the final batch had the GPU to itself (`gpu_peers.exclusive` is false in all 68), so the comparison between the two modes is fair, and the absolute numbers are an upper bound. The same slowdown moved the speech-to-first-click time, which was 1.5 s in step 4.
- First-click time is dominated by when the model decides the user has finished (the same as step 4), then the grounding time. The frame the click is based on is 1.5 to 1.75 s old when the client gets it, inside the freshness window the client uses.

## E. Items step 4 left unverified

Every run in this section is plan A (grounder on) unless it says otherwise, the speech starts after the engine runs, and the GPU was shared with the other job. Samples are small; each line says how small.

### E1. Interrupts on the real model

The test (`tools/scenario.py interrupt`): the user says "Please type the following text: the quick brown fox jumps over the lazy dog near the river bank by the old mill". As soon as the server has sent the `begin` of that `type` command, the client sends `audio_clear` (what the macOS client sends when the user takes control). In `speech` mode the user then says "Stop that. Please click the blue Submit button."; in `takeover` mode nothing more is said.

| | speech, note to the model | speech, no note | takeover |
| --- | --- | --- | --- |
| Runs | 5 | 5 | 4 |
| Runs where the model had started typing | 3 | 3 | 3 |
| Typing command cancelled (`cancelled` update) | 3 of 3, 60 to 70 ms after `audio_clear` | 3 of 3, 60 to 70 ms | 3 of 3, 50 ms |
| Updates of the old command after the interrupt | 0 | 0 | 0 |
| Any command after the interrupt | 1 of 3 (the click, 6.7 s later) | 1 of 3 (the click, 6.2 s later) | 0 of 3, as it should be |

- **The old command stops.** In all 9 runs that had started typing, the typing command was cancelled within 70 ms and not one more update of it, or of anything else the old turn wrote, reached the client. This part does not depend on the model: the engine bumps a generation counter and the outbox drops what the old generation held (also tested without a GPU, including a click that is still being grounded).
- **The new intent works one time in three.** After the interrupt the model finished the old sentence in the next units (`over the lazy dog`, `old mill."`) in one run, stayed silent through the new request in three, and answered it in two. Feeding it a note (`[Interrupted: the user took control. Your unfinished commands were dropped.]`) or nothing made no visible difference at this sample size. This matches SGLang's report that MiniCPM-o answers about half of real interruptions (see the [model survey](self-hosted-omni-models.md)).
- The 4 runs in which typing never started within 30 s (the model did not react to the first request) are not interrupts and are not counted; in them the later click request was answered 3 of 4 times.
- The model writes a whole 80-character `type` command in one or two units, so there is little to interrupt mid-command; most of the `type` text left the server as deltas in the same second the client sent `audio_clear`.

### E2. Long sessions

`tools/scenario.py long`: about three minutes (182 units), six requests 30 s apart with silence between (click Submit, click Cancel, type "hello world", press enter, scroll down, click Submit), a status page that does not change. The model's context cache is the thing that grows: about 80 tokens per unit (64 for the frame, 25 for a second of audio, plus text).

| Context window (`as_duplex(sliding_window_mode=…)`) | off | basic 8000 / 6000 tokens (the model's default thresholds) | basic 3000 / 2000 |
| --- | --- | --- | --- |
| Runs | 3 | 2 | 2 |
| Skipped units | 0 | 0 | 0 |
| Context cache at the end | 14.5 k tokens | oscillates 6 to 8 k | 2 to 3 k |
| GPU memory in torch at start / end | 20.9 / 22.9 GB | 20.9 / 21.8 GB | 20.9 / 21.3 GB |
| Unit prefill, median of each 30 units over the run | 287, 318, 353, 396, 443, 500 ms (rises 75%) | 281, 320, 358, 378, 373, 372 ms (flat from unit 90) | 286, 299, 300, 298, 300, 297 ms (flat) |
| Unit generate, same | 94 to 145 ms | 92 to 109 ms | 93 to 95 ms |
| Requests answered, of 6 per run | 3, 4, 4 (11 of 18) | 3, 6 (9 of 12) | 6, 3 (9 of 12) |
| Stray commands that nobody asked for | 0 | 0 | 0 |

- **Nothing is lost and nothing stops.** No unit was skipped in any of the 7 runs (the slowest unit started 1.18 s late), memory stays under 23 GB and no command appeared that was not asked for.
- **Without a window each unit gets slower.** Prefill and generate time climb steadily with the context cache (which grows by about 80 tokens a unit): prefill went from 287 to 500 ms in 14.5 k tokens in all three runs. The other job's load on the GPU was constant (it was seen in every sample), so this is the cost of attention over a longer cache. With a window the time is flat once the cache stops growing. A unit stays well under the one second it has.
- **The model's audio encoder resets its own cache every 29 s** (`audio_past_key_values length 1502 exceed 1500, reset`, 6 times in 3 minutes in every run). That is a Whisper history of about 30 s; the language model's context is untouched, and no request around a reset was lost that was not also lost elsewhere. What a reset in the middle of a long utterance costs was not tested.
- **In the 3-minute runs late requests are answered less often than early ones, with or without a window.** The first two requests (clicks at 10 and 40 s) were answered 14 of 14 times at 0.7 to 3.0 s after the end of the speech; the four later ones 15 of 28 (54%), whatever the window. At 7 runs I cannot say the window changes that. The failure is silence, not a wrong command.

**Nine and a half minutes** (`--duration 570`, a click request every 30 s after the first four, 535 to 572 units), one run each:

| | window off | basic 8000 / 6000 |
| --- | --- | --- |
| Requests answered | first four, then 0 of 15 (4 of 19) | 18 of 19 (all but the scroll at 130 s) |
| Skipped units | 36 | 0 |
| Unit prefill + generate, last 30 units | 1019 + 276 ms (1.3 s for a 1 s unit) | 176 to 344 + 48 to 106 ms, no drift (it followed the other job's load) |
| Slowest unit started late by | 2.93 s | 0.41 s |
| Context cache at the end | 42,579 tokens (the model's position limit is 40,960; nothing crashed) | 6,362 (peak 8,067) |
| GPU memory in torch | 26.9 GB | 22.0 GB |

- **A session without a window does not end, it degrades.** Around 40 k tokens, about 8 minutes, each unit costs more than the second it has, so units are skipped and the model stops answering, long before anything fails. Nothing in the server noticed: no error, no stray command.
- **With the window the session keeps going.** The model drops the oldest units when the cache passes 8,000 tokens and the system prompt survives (the command format held for 9.5 minutes and 18 clicks). Memory and unit time stay flat. Dropping context means the model forgets what it did two minutes ago; the requests here do not depend on it.
- `basic` is now the server's default (`--window`). The `context` mode, which keeps a summary of dropped units, was not tried.

### E3. Chinese

Step 4's garbage (`type 312f 5dc91 44 f 0a3`) was the test audio, not the English prompt. The espeak Mandarin voice is hardly intelligible. Three more runs with it and the English prompt: no reaction twice and `type "3di3n1a2f f i3t"` once, which looks like the model transcribing syllables with tone digits. With clean speech from MiniCPM-o's own text-to-speech (`tools/tts_clips.py`, the model card's reference voice), the Chinese request meaning "Please click the blue Submit button." works:

| Prompt | Speech | Result |
| --- | --- | --- |
| English (unchanged) | espeak Mandarin | 0 of 3 clicked; one `type` of syllable noise |
| English, direct coordinates | MiniCPM TTS | 4 of 5 clicked inside Submit; the fifth answered in Chinese prose (meaning "OK, I'll click the blue Submit button."), which is not a command |
| English, plan A | MiniCPM TTS | 4 of 5 clicked inside Submit; the fifth wrote the Chinese equivalent of `Click the “Submit” button.`, not a command |
| Bilingual (`tools/prompts/zh_bilingual.txt`), plan A | MiniCPM TTS | click Submit 5 of 5, Cancel 4 of 4, OK 4 of 4 (110x44 px), all inside; `press enter` 4 of 4; scroll 3 of 4; `type "hello world"` (Chinese argument, glossed here) 1 of 4 (the other three stayed silent) |
| Chinese (`tools/prompts/zh_chinese.txt`), plan A | MiniCPM TTS | click Submit 5 of 5 inside |

- The English prompt is enough for most Chinese requests; its failure is an occasional reply in Chinese prose. The bilingual prompt (English command words, Chinese examples, "the command words are always the English ones") removed that in 22 requests. Descriptions can come out in Chinese (`click "the blue Submit button"`, with the argument glossed here); Holo grounded that one correctly.
- The silent `type` requests are not about Chinese: the model also often does not answer English `type` requests (E4).
- Caveats: 3 to 5 runs per cell; one voice, and it is the same model family's synthesizer, so it may be easier for the model than a human voice; no human Chinese speech was tested; typing Chinese characters depends on the client.

### E4. Multi-step tasks

A stateful form (`FormEnv` in `tools/scenario.py`) follows the commands the server sends and redraws the page the model sees: click a field to focus it, type into it, tab to the next, submit. Speech is MiniCPM TTS English. 5 runs per cell. Success means the form ends in the asked state.

| Task | Steps | Prompt v1 | Prompt v2 (asks for every step in order, shows a three-command example) |
| --- | --- | --- | --- |
| "Click the Name field, type John, then press tab." | 3 | 2 of 5 | 2 of 5 |
| "Click the Name field, type John, press tab, type Mary, then click the Submit button." | 5 | 2 of 5 | 1 of 5 |
| "First click the Name field and type John. Then click the Email field and type Mary. Finally click the Submit button." | 5 | 0 of 5 | 1 of 5 |

15 runs per prompt, 4 and 4 successes. With espeak speech and prompt v1 the five-step task succeeded 0 of 5, and direct coordinates with TTS speech 0 of 5. Whenever the model wrote all the steps (4 runs for v1, 4 for v2) the form was filled correctly, because every click was grounded on the field it named. The failure is that the model stops after one or two steps (22 of the 30 plan A runs wrote fewer than the asked steps), sometimes skips the click on the field and types into nothing, and often describes the label (`click "Name"`) instead of the field: 12 clicks were grounded to the label text above the field, which is where Holo pointed for the bare word. The prompt wording did not change that. The duplex model reacts to the speech it has heard, one command at a time, and does not plan a sequence.

### E5. Concurrency

One loaded MiniCPM-o serves one session. The language model's context cache lives in the duplex wrapper, but the audio encoder cache and the streaming processor live in the loaded model, so a second wrapper over the same weights shares them.

- **Two sessions on one loaded model** (`concurrent --share`): 27 backend errors, `RuntimeError('Key and Value must have the same sequence length')`, from the two engines interleaving on one cache; one session got a click, the other none.
- **Two loaded models in one process**, one session each: both sessions clicked inside Submit, no unit skipped, 42.5 GB in torch (two times 21.2). Unit time rose to 478 and 519 ms prefill plus 167 and 165 ms generate (single session under the same load: 275 + 91 ms), so two sessions use about 0.65 s of each second of GPU; the slowest unit started 0.53 s late. A third session was not tried.
- **The grounder** is one process that answers one request at a time, shared by all sessions: 9 GB once, and a click waits behind another session's grounding (0.3 s when the GPU is free).
- The server now answers a second concurrent session on a one-model server with `503 server_busy` instead of corrupting the first. Serving N sessions in one process needs N loaded models (about 21 GB each plus the KV cache) or N processes.

## F. What is still different from the real sd endpoint

Measured here, against the behaviour the OpenDive client expects:

1. **The model does not follow through.** Multi-step requests complete 8 of 30 times on a three-to-five-step form, the model often does not answer a plain `type` request, and after an interrupt it acts on the new request one time in three. Plan A moves none of this, it only makes the clicks it does write land.
2. **Latency is about 2 s from the end of speech to the click** (2.0 s direct, 2.35 s plan A) with the GPU shared; step 4 measured 1.5 s for direct with the GPU free. The client sees frames that are 1.5 to 1.75 s old. The real endpoint's numbers are not known here.
3. **One session needs one loaded MiniCPM-o (21 GB, 23 GB after three minutes without a window) plus a share of a grounder (9 GB).** Two sessions on one machine slow each other to 0.65 s of each second of GPU.
4. **Only one grounder step per click.** There is no re-grounding after the screen changes, no drag, no `computer.draw` or preview output, and `say` becomes a label because the client has no speech output.
5. **Only simulated clients and rendered pages.** No macOS client, no real screen content, no human speech. Speech is espeak or MiniCPM's own synthesizer. Frames are 1280x720; a real client on a Retina screen sends whatever its capture produces, and the position convention (pixels of the video frame, as before) was not checked against it.
6. **No safety layer** between what the model writes and what the client executes beyond the client's own freshness gate.

## G. Next steps

1. **Fix what plan A did not.** Multi-step is the biggest loss. Options, in the order I would try them: a controller that feeds the model "next step?" after each result and stops on `finish`; having a computer-use model (Holo4-35B-A3B or Holo-3.1-9B as an agent, which the survey says is trained for it) plan the steps from the transcript MiniCPM-o hears, with MiniCPM-o kept as the ear and turn detector; or both. Measure with `tools/scenario.py multistep`.
2. **Interrupts.** Try forcing the end of the turn in the model's cache on `audio_clear` (the wrapper only sets a flag today), and compare with the one-in-three baseline from E1.
3. **Context window thresholds.** `basic` at 8000 / 6000 is the default now. Try `context`, and find out what a user loses when old units are dropped.
4. **A faster grounder service.** Serve Holo-3.1-4B with vLLM or SGLang and force the `{"x":` prefix; the goal is under 150 ms.
5. **Real speech and the real client.** Record people saying the test requests in English and Chinese, and drive the server from the macOS client.
6. **Sessions.** One process per session, or a pool of loaded models, behind the existing `503 server_busy`.

## H. Inferred, not measured

- That the 4B and 35B are equally accurate on real screens: the 284 offline cases are 30 rendered smoke pages, 174 rendered scenes and 80 ScreenSpot-v2 items, and the intervals are plus or minus 2.5 and 7 points.
- That the latency numbers, taken with another job on the GPU, scale by about two to the GPU-free case. Only the offline grounding numbers and about a third of the discarded first batch are known to be GPU-free.
- That a window helps the model keep answering within the first three minutes. Answer rates are 11 of 18 without a window and 9 of 12 with the default one, which is inside the noise; only the 9.5-minute pair (4 of 19 against 18 of 19, one run each) and the unit time and memory curves are clear.
- That plan A works with the real client's frame size and position convention.
- That the Chinese results hold for human voices, and that the model's reply in Chinese prose rather than commands is limited to the English prompt.
- That more than two sessions behave like two.

## Where things are

Code: `server/src/sd_server/grounding/` (interface, fake, Holo, HTTP service and client), `engine.py` (ordered outbox and grounding), `model/commandlang.py` (`ground` updates), `model/prompt.py` (`GROUNDED_PROMPT`), `model/minicpm.py` (window option, audio cache reset). Tools: `server/tools/` (`ground_cases.py`, `ground_eval.py`, `desktop_scenes.py`, `e2e_bench.py`, `e2e_summary.py`, `scenario.py`, `long_summary.py`, `tts_clips.py`, `prompt_probe.py`, `gpu_peers.py`, `prompts/`). Raw results: `server/results/step5/`: `grounding/` (offline, one JSONL per model plus the native-resolution and no-kernel checks), `e2e/` (68 end-to-end runs), `p5/` (interrupts, Chinese, multi-step, long sessions, concurrency).

On `lab-gpu-c`, under `/home/user/work/`: `gv/` (Transformers 5 environment for the grounders, 6.8 GB), `gmodels/` (Holo-3.1-4B 9.7 GB, Holo-3.1-9B 18 GB, Holo4-35B-A3B 66 GB), `ss2/` (ScreenSpot-v2 zip and images, 2.6 GB), `cases_v1/` and `cases_native/` (test sets), `audio/` (speech clips), `r5/`, `e2e_5/` (the discarded batch), `e2e_6/`, `p4/` (the discarded first phase 4 batch), `p5/`, `logs/`, `s5/` (copy of `server/src` and `server/tools`), `nofla/`, the `run_*.sh` scripts and `texts*.json`. `python3.12-dev` was installed with apt for Triton. The other job's files are under `/home/user/work/trackB` and were not touched.
