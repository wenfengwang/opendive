# A numbered element list for MiniCPM-o 4.5: does clicking by number beat writing coordinates?

[Step 4 measurements](minicpm-o-step4.md) · [Server README](../../server/README.md)

**December 16, 2026 · One RTX PRO 6000 Blackwell (96 GB, sm_120) shared with other jobs · raw rows in `server/results/explore_b/`**

Hypothesis: the server only receives pixels, but it can read the full 1280x720 frame itself, list what can be clicked (text lines and detected controls with pixel boxes), put that list in the model's context as text, and let the model choose an element number instead of writing coordinates.

Result: the list lifts MiniCPM-o's click hit rate from 10.5% to 40.0% on 57 targets, and from 8% to 92% in the end-to-end smoke on the step 4 page. It does not get close to a model that reads the full frame itself. The list is complete enough (92% of targets have an element centered in their box), but MiniCPM-o picks the wrong number on long lists and acts on the list text as if it were a request. Timings were measured while other jobs used the GPU.

## A. What was used

| Part | Choice | License | sm_120 |
| --- | --- | --- | --- |
| Controls | OmniParser v2 `icon_detect_v3` (`microsoft/OmniParser-v2.0`, YOLOv9-E, TorchScript, 281 MB) | MIT (folder LICENSE; the older `icon_detect` is YOLOv8 and AGPL-3.0, not used) | Runs on torch 2.8.0+cu128, no ultralytics needed |
| Text | RapidOCR 3.10.1 with its bundled PP-OCRv6 small ONNX models, onnxruntime on CPU | Apache-2.0 | CPU only, nothing to port |

Looked at and not used: OmniParser `icon_caption` (Florence-2 captions, MIT) would give icons a description but was not run; PaddleOCR (Apache-2.0) is the same OCR models behind a heavier runtime; the Holo grounder belongs to the other track. Licenses were read from the Hugging Face folder LICENSE files, the model card table and the GitHub repository metadata.

`server/src/sd_server/elements/`:

- `base.py`: `Element(id, kind, text, box)`, the `Extractor` protocol, `reading_order` and `serialize`.
- `omniparser.py`: the extractor. A detected control that holds one line of text becomes one element with that text; a box spanning several lines is a container and is dropped; a box without text is an `icon`; text outside any control stays as a text element. Defaults: detector confidence 0.05, IoU 0.45, 1280 px letterbox.
- `fake.py`: a fixed-list extractor for tests. `match.py`: a model-free matcher from a description to element text, used only for the upper bound in section C.

Serialization is one line per element, `id|text|x,y`, with x,y the center on a 0..99 grid and `icon` in place of text for controls without a label, for example `8|Submit|70,90`. Text is cut to 28 characters. Past 120 elements, long text lines are dropped first. Measured on the MiniCPM tokenizer: median 410 tokens per frame, at most 1471 (a dense ScreenSpot page); the 1280x720 synthetic page is about 60.

## B. Extraction

300 frames at 1280x720: 30 step 4 style pages, 174 desktop-like scenes (editor, browser, desktop with dialog and dock, rendered with PIL in `tools/desktop_scenes.py`), 96 ScreenSpot-v2 samples (Apache-2.0, desktop and web, scaled to fit 1280x720). Recall is whether the center of some element lies inside the target box, which is exactly when choosing that element would be a hit.

| Set | Frames | Recall | Elements p50 | Tokens p50 | Latency p50 / p95 |
| --- | --- | --- | --- | --- | --- |
| Step 4 pages | 30 | 100% | 6 | 60 | 253 / 386 ms |
| Desktop scenes | 174 | 88.5% | 36 | 410 | 405 / 590 ms |
| ScreenSpot-v2 | 96 | 96.9% | 56 | 696 | 415 / 750 ms |
| All | 300 | 92.3% | 36 | 410 | 392 / 608 ms |

Latency is OCR on CPU (316 ms p50) plus detection on the GPU (65 ms p50); the first call after loading is cold (1 to 2.3 s in the smoke), so the server now warms the extractor at start. Concurrent measurement. GPU memory: 0.28 GB of weights, 1.62 GB peak in torch. Misses: browser toolbar icons and dock icons that the detector scores below threshold or that OCR reads as a stray letter. The extractor was adjusted once on the desktop scenes (merge rule and threshold) and not tuned afterwards.

Upper bound without a model: matching the spoken target text against the element texts hits 47% overall (step 4 pages 100%, desktop 46%, ScreenSpot 32%), and 0% to 8% on icon targets. Text alone does not name icons.

## C. Click hit rate

57 targets (12 step 4 page variants, 21 desktop scene targets, 24 ScreenSpot-v2 targets, 3 per group), 5 trials each, 285 trials per condition, temperature 0.7 as in step 4. A trial replays one spoken request ("Please click ...", espeak-ng) over one frame, one unit per second, three silent units first, and stops at the first click command. A hit is a click inside the target box; no command or an unknown number is a miss. Trials of one target are correlated, so the overall line also has a bootstrap interval over targets.

| Condition | Trials | Hit | Wilson 95% | Target bootstrap 95% |
| --- | --- | --- | --- | --- |
| C0, coordinates from the 448 px frame (step 4 prompt) | 285 | 30 = 10.5% | 7.5 to 14.6% | 5.3 to 16.5% |
| C1, element list and `click #ID` | 285 | 114 = 40.0% | 34.5 to 45.8% | 30.2 to 50.5% |

| Set | Targets | C0 | C1 |
| --- | --- | --- | --- |
| Step 4 pages | 12 | 7/60 = 11.7% [5.8, 22.2] | 53/60 = 88.3% [77.8, 94.2] |
| Desktop scenes | 21 | 3/105 = 2.9% [1.0, 8.1] | 21/105 = 20.0% [13.5, 28.6] |
| ScreenSpot-v2 | 24 | 20/120 = 16.7% [11.1, 24.3] | 40/120 = 33.3% [25.5, 42.2] |
| ScreenSpot text targets | 12 | 10/60 = 16.7% | 30/60 = 50.0% [37.7, 62.3] |
| ScreenSpot icon targets | 12 | 10/60 = 16.7% | 10/60 = 16.7% [9.3, 28.0] |

C1 beat C0 on 29 of 57 targets and lost on 5. C2 (list plus a grounder refinement) was not run: the choice of an element already lands the click at its center, so a grounder only matters when the wrong element was chosen.

### Why C1 misses

| Trials | Count | Hit |
| --- | --- | --- |
| Command written before the target was spoken (first text in unit 3 or earlier of a speech that starts in unit 3) | 88 of 285 | 20 (22.7%) |
| Command written after the request was heard | 159 | 94 (59.1%, Wilson 51.4 to 66.5%) |
| No click command before the trial ended | 38 | 0 |

- **The list is read as a request.** Text fed to the duplex model reads as a user turn. In 85 of 285 trials the model's first text came in the unit of the list or the one after it, before any speech, often a `say` or `type` line unrelated to the request. C0 never did (its first text came in unit 4 or later). Two prompt changes were tried on the 21 desktop targets (3 trials each): a sentence saying the list is reference only, which changed nothing (11/63 hits against 11/63), and the same sentence with the list in the system prompt, which gave 18/63 but cannot follow a changing screen.
- **Long lists.** Hit rate by list length: fewer than 10 elements 88% (n=60), 10 to 40 26% (n=100), 40 to 70 34% (n=90), more than 70 11% (n=35). The wrong number is often next to the right one (`View` is `#4`, the model wrote `#5`).
- **Icons.** The list gives an icon no name, so the model must pick it by position. 17% on ScreenSpot icon targets, the same as C0.
- **Extraction misses** cost at most the 15 trials of targets with no element in their box (0 hits).

## D. End to end

`tools/e2e_bench.py --mode elements|direct` runs the step 4 smoke through the real server: simulated WebRTC client, one unit per second, 5 pages (large Submit, Cancel, small OK and Help at 720p and 1080p), 5 runs each with jittered button positions, speech starting 8 s after the media starts. The engine extracts a list from each frame that differs from the last listed one by more than 2 grey levels and feeds it as text before that unit's prefill; `click #N` comes out of the parser as a `pick` update and is resolved against the list shown with the frame of the unit that wrote it.

| | Runs | First click inside the target | Wilson 95% | First click vs end of speech | Frame age when received |
| --- | --- | --- | --- | --- | --- |
| Direct (step 4 prompt) | 25 | 2 = 8% | 2.2 to 25.0% | median +1.81 s (+0.47 to +3.28), none before the end | median 1244 ms |
| Element list | 25 | 23 = 92% | 75.0 to 97.8% | median +0.69 s (-2.04 to +2.21), 8 before the end | median 358 ms |

Per unit, in the loop: extraction 209 ms median (OCR on CPU, one frame per screen change) next to a prefill of 137 ms and a generate of 39 ms, so the first unit of a new screen takes about 0.4 s instead of 0.17 s. Both setups skipped no units. Eight of the 25 clicks in the list setup came before the user had finished speaking; the same early behaviour on a screen where the first words do not decide the target would click the wrong thing. Timings are concurrent; hit rates do not depend on them.

## E. Failure modes

1. The model treats text in the stream as a request and answers it, so every screen change can trigger a spontaneous command.
2. Selecting among tens of numbered lines is unreliable for this model.
3. Unlabeled icons stay unresolved without a caption or a grounder.
4. Frames with dense text (editor, ScreenSpot web pages) cost 700 to 1500 tokens per change; the model's context holds a few thousand units before its window rolls.
5. A list from a moving screen (video, animation) would be stale by the time the model answers.
6. OCR runs on CPU: 0.3 to 0.5 s per frame is fine for 1 Hz but not for faster sampling.

## F. Verdict

Not worth adopting as the click path for MiniCPM-o 4.5. It helps where the page is simple and labeled (88% on step 4 style pages, 92% in the smoke, up from about 10%), but on desktop-like and ScreenSpot frames it reaches 20% to 33%, and what limits it is the model, not the list. The other tracks measured much higher without any list (Qwen3-Omni reading the whole frame, MiniCPM-o with a grounder), so the list would have to add to those, which was not tested.

What may still be worth keeping from this work: the extractor as a model-independent component (recall 92%, 0.4 s, 1.6 GB), possibly as a source of candidate boxes for a grounder or for checking where a click landed; and the `pick` command and per-screen list feed in the engine, which are off unless `--elements DIR` is given.

## G. Not verified

- Whether the list adds anything on top of a model that already reads full-resolution frames well (Qwen3-Omni, a grounder). The upper bound is the extraction recall, 92%; the gain is not measured.
- Icon captions (OmniParser `icon_caption`) were not run; they are the obvious fix for the icon failures.
- The element ids are chosen from a list the model sees as text; an overlay of the ids on the frame (set of marks) was not tried and would conflict with the 448 px input.
- The desktop scenes are rendered by `desktop_scenes.py`, not real application screenshots; ScreenSpot-v2 is the only real data. Only English was tested, with espeak-ng speech, so the audio is cleaner than a person's.
- Prompt wording was tried only twice on a 21-target subset; a better prompt or fine-tuning for the list may fix the early commands. The 88 early commands may also be partly legitimate on targets whose label is audible in the first second, but only 20 of them hit.
- One loaded model, one session at a time; the interplay of extraction and a second session was not measured.
- OCR on the GPU (onnxruntime-gpu on sm_120) was not tried.
- Latencies were measured with other jobs on the GPU.
