# Looking as an action: does a high-resolution crop fix MiniCPM-o's clicks?

[MiniCPM-o 4.5 behind the sd endpoint](minicpm-o-step4.md) · [Skydive teardown](skydive-teardown.md) · [Server README](../../server/README.md)

**December 16, 2026 · One RTX PRO 6000 Blackwell shared with another track's jobs · MiniCPM-o 4.5, bf16 · raw runs in `server/results/explore_c/`**

The hypothesis: the duplex loop gives the model about 448 px of screen per second, so let the model say where to look (`look x,y`), cut that place out of the full 1280x720 frame, show the crop in the next unit, and take the click from the crop. It does not work on MiniCPM-o 4.5. The duplex model does not read an added crop, even a perfect one: a crop centred on the target hits 15%, the same as no crop (14%). What does work is not a crop but the model's own non-duplex `chat` path at full resolution: 65% on the same targets, with no extra weights. That is still far below a dedicated grounder (track A reports 96% end to end for MiniCPM with Holo-3.1-4B), so the look action is not worth adopting for this model. Nothing here was tested on Qwen3-Omni.

## 1. How the model takes pictures (read from the model code, not from memory)

Sources: `modeling_minicpmo.py` (`MiniCPMODuplex.streaming_prefill`, `chat`), `processing_minicpmo.py` (`MiniCPMVImageProcessor`), `preprocessor_config.json` and the model card on Hugging Face (`openbmb/MiniCPM-o-4_5`). Token counts and times below were measured with `tools/zoom_probe.py` (`results/explore_c/token_probe.json`).

| Fact | Value |
| --- | --- |
| One picture | The processor resizes so the area is about 448x448 and each side is a multiple of 14: a 1280x720 frame becomes 602x336. A resampler turns it into 64 embeddings, wrapped in `<image>` and `</image>`: 66 tokens |
| One duplex unit with one frame and one second of audio | 77 tokens in the language model cache; prefill 121 ms median |
| Duplex default | `streaming_prefill(..., max_slice_nums=1)`: no slicing, one 448 px picture per second |
| Slicing | `max_slice_nums` > 1 adds an overview plus tiles of about 448 px, each 66 tokens, in `<slice>` groups. For 1280x720 the grid is 2x1 for 2, 3x1 for 4 and 3x2 for 6 or more, so 9 slices still gives 6 tiles. 6 tiles: 473 tokens per unit, prefill 616 ms. The processor default is 9 and the model card says up to 1.8 megapixels |
| Raising resolution in the duplex path without retraining | Mechanically allowed (`max_slice_nums` is an argument, also a list with one value per picture); the model card only calls it "HD mode" and does not say the duplex weights were trained on it |
| Adding a picture to the same cache | `streaming_prefill(frame_list=[frame, crop], max_slice_nums=[1, 1])`. Every picture is fed as `<image>`, embeddings, `</image>` before the audio of the unit; the card's own example uses a second "stacked frame" this way. Cost per crop: +66 tokens, prefill 121 to 198 ms. A crop of any size is resized to about 448 px: 192 px is upsampled, 512 px is downsampled |
| Non-duplex path | `chat(msgs, max_slice_nums=9)`: the same slicing, one request, no streaming state |

## 2. What was built (branch `explore-c-zoom`)

- `look.py`: `Region` (a crop rectangle in frame pixels, `to_frame` and `from_frame` map the 0..1000 grid of the crop to frame pixels and back), `crop_region` (square of `side` pixels, or the requested size plus a margin, shifted not shrunk to stay inside the frame), `LookController` (holds the crop for the next unit, the view that maps later clicks through the crop, a time to live, a cap of 2 looks in a row, and the fallback described below).
- `model/commandlang.py`: `look X,Y` and `look X,Y,W,H` are parsed in the grid of whatever picture is current and come out as a `look` update in frame pixels; they are never sent to the client. `FrameRef.region` makes click, double, rclick and move map through the crop.
- `engine.py`: a unit takes the pending crop and passes it to the backend; commands decided from a crop carry the capture time of the frame the crop was cut from; `EngineConfig.look` switches it on. `model/backend.py`, `fake.py`, `minicpm.py`: `prefill(..., crops)`; the MiniCPM backend feeds `[frame, *crops]`.
- Two ways to start a look. Explicit: the model writes `look X,Y` (`LOOK_PROMPT`). Refine: the model's first point command is turned into a look at that point and the command it writes after seeing the crop is the one sent; if it writes none within 4 units the first one is sent (`REFINE_PROMPT`). Because the model only answers a picture when it hears a request, the last 3 units of the user's speech are played again from the unit that carries the crop (`replay_units`).
- `grounding/minicpm.py`: a `Grounder` over the model already loaded for the duplex loop, using the `chat` path with up to 9 slices (`MiniCPMBackend.grounder()`, no second copy of the weights).
- Flags: `--look-side N`, `--look-mode refine|explicit`, `--look-replay K` on `sd_server` and `tools/smoke.py`.
- Tests without a GPU: 24 new, 210 in all. The coordinate mapping is tested both ways, including a one-pixel marker in a crop picture that must map back to its frame pixel, clamping at frame edges, and the capture time of the cut frame.

## 3. Measurement

`tools/zoom_eval.py` runs one session per case against the real model: 1 silent unit, the spoken request (espeak-ng), then up to 9 silent units; the run ends at the first point command. A hit is that point inside the target box. Sets: `synth` (step 4's page: Submit, Cancel, and 110x44 px OK and Help at 1280x720 and 1920x1080, five jittered variants each), `desktop` (rendered editor, browser and desktop scenes, 5 seeds, every 4th target) and `screenspot` (12 ScreenSpot-v2 desktop and web items scaled to fit 1280x720, 5 repetitions each). `tools/zoom_report.py` makes the table and `summary.json`.

Conditions: **C0** duplex, 448 px, spoken request (the step 4 baseline). **C1** two-stage: explicit look (`c1a`), refine with 256, 384 and 512 px crops (`c1b`), and an oracle crop centred on the true target, exact or off by up to 150 px (`c1o`), which shows whether the model can use a crop at all. **C2** non-duplex `chat` with the request as text, 448 px (1 slice) or HD (up to 9). **C3** duplex with slicing.

Each run is one session of 170 runs: 40 targets (30 synth, 80 desktop, 60 ScreenSpot runs), but 11 targets have fewer than 5 runs because the scene generator picks menu names at random; the others have 5. Runs of one ScreenSpot item are repetitions, not independent items, so the intervals understate the uncertainty about new screens. Intervals are Wilson 95%.

## 4. Results

| Condition | Runs | Hits | 95% CI | synth | desktop | ScreenSpot | Small targets |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C0 duplex 448 px | 170 | 23 (14%) | 9-19% | 7/30 | 6/80 | 10/60 | 11/140 (8%) |
| C2 chat 448 px, text request | 170 | 65 (38%) | 31-46% | 28/30 | 21/80 | 16/60 | 40/140 (29%) |
| **C2 chat HD, up to 9 slices** | 170 | **111 (65%)** | 58-72% | 30/30 | 55/80 | 26/60 | 86/140 (61%) |
| C3 duplex, up to 4 slices | 90 | 13 (14%) | 9-23% | 4/30 | | 9/60 | 2/65 (3%) |
| C3 duplex, up to 9 slices | 18 | 0 | 0-18% | 0/18 | | | stopped early |
| C1 explicit `look`, 384 px | 170 | 13 (8%) | 5-13% | 4/30 | 2/80 | 7/60 | 5/140 (4%) |
| C1 refine, 256 px | 170 | 15 (9%) | 5-14% | 4/30 | 2/80 | 9/60 | 3/140 (2%) |
| C1 refine, 384 px | 170 | 15 (9%) | 5-14% | 5/30 | 7/80 | 3/60 | 8/140 (6%) |
| C1 refine, 512 px | 170 | 16 (9%) | 6-15% | 4/30 | 5/80 | 7/60 | 8/140 (6%) |
| C1 oracle crop, exact, 384 px | 170 | 26 (15%) | 11-21% | 8/30 | 6/80 | 12/60 | 13/140 (9%) |
| C1 oracle crop, off by up to 150 px, 384 px | 170 | 21 (12%) | 8-18% | 6/30 | 7/80 | 8/60 | 10/140 (7%) |

"Small targets" are boxes with a side of 40 px or less or an area of 7200 px² or less. Not run: C3 with 9 slices beyond 18 runs, oracle crops of 256 and 512 px.

C0 against C2 at 448 px differs in two things at once, the path (duplex or chat) and the request (speech or text), so the 24-point gap between them (synth 7/30 against 28/30) cannot be split here. The step from C2 at 448 px to C2 HD changes only the number of slices: desktop 21/80 to 55/80, ScreenSpot 16/60 to 26/60.

## 5. Why the crop does not help

1. **The model rarely asks.** Told in the prompt to write `look`, it did so in 18 of 170 runs (11%). Refine mode removes that step by using the model's first click.
2. **The coarse guess is often too far off.** The first click's crop contained the target in 51% (256 px), 68% (384 px) and 76% (512 px) of runs (72/141, 96/141, 105/139). C0's median distance from the click to the target centre is 155 px, so a 384 px crop usually cannot reach the target.
3. **The model does not answer the crop.** After a crop it wrote no second click in 83 of 141 answered refine runs (384 px: 83 fallbacks; 29 more runs had no click at all). Without the speech replay it rarely did (3 of 12 runs in a pilot). Of 73 runs that did write two clicks (256 px), 45 repeated the first click's numbers, i.e. the coarse grid values reused as crop coordinates; adding a note that says the next picture is a zoom made the second click land near the crop centre instead (pilot, 12 runs).
4. **Even a perfect crop is not used.** With the crop centred on the target the model hit 15% (26/170), the same as C0; the centre of the crop would have been a hit every time. The y of its click follows the target's y in the crop (Pearson r 0.78 exact, 0.80 with a 150 px offset) but the x does not (0.33, 0.45), and the median error is 239 and 304 grid units, about the same as clicking the crop centre (234 and 362). The duplex weights show no sign of having been trained to localise in a second picture.
5. **Slicing in the duplex path does not work either.** With up to 4 slices the hit rate stays 14% (13/90) and the model starts doing things the user did not ask for (a `type` command in 14 of 90 runs, where the page has form fields); prefill grows from 121 to about 370 ms.

## 6. Cost

| Item | Measured | Note |
| --- | --- | --- |
| Crop in a unit | +66 tokens, prefill 121 to 198 ms (probe run; `nvidia-smi` showed no other process at its start) | during the runs, with other jobs on the GPU: 393 to 474 ms per unit without a crop, 569 to 650 ms with one |
| Time from the end of the request to the first point command | C0: the same unit; refine: 3 units later (median), about 3 s | the coarse click, then the crop unit and the replayed request |
| Chat HD (6 tiles, 473 tokens) | about 0.5 s median in an early 40-run test, 2.3 s median during the full run (GPU shared at about 90% by other jobs) | chat HD at 448 px: 2.7 s in the shared run |
| GPU memory | duplex 21.2 GB peak, 21.3 to 22.4 GB with a crop or slices; chat path alone 17.0 to 18.2 GB | the grounder shares the duplex weights |

Latency figures from the full runs are inflated by the other jobs and are only good for comparing conditions with each other.

## 7. Verdict

Do not adopt the look action on MiniCPM-o 4.5 duplex. The cost is three more seconds to the first command and the benefit is none: 9% (refine) and 15% (perfect oracle) against 14%.

Worth keeping from this exploration:

- **HD through `chat` is real**: 65% against 14%, doubling the 448 px chat result on desktop scenes (26% to 69%), with the weights already loaded. As a grounder (`MiniCPMGrounder`) it needs the duplex model to write a description (`GROUNDED_PROMPT`), which was not measured here. It is not competitive with a dedicated grounder (track A: Holo with MiniCPM, 96% end to end), and a GPU shared with the duplex loop makes it 2 s or more per click.
- The plumbing (crop, region mapping, extra pictures per unit, replay) is model-independent and tested, and would carry over to a model that was trained to use a crop.

## 8. Not verified

- Qwen3-Omni or any other model: the look logic is model independent but only MiniCPM-o was run. Track D reports 91 to 97% for Qwen3-Omni reading the whole frame, which leaves little to gain.
- A crop on the next frame instead of the frame the look was decided from; the screen changing between the two.
- Replay of fewer or more than 3 units; prompts other than the two written here; fine-tuning the model on crops.
- Whether the C0 versus C2 gap comes from speech or from the path; whether text in the duplex path would close it.
- The effect of crop size on the oracle runs (only 384 px was run), and 9-slice duplex beyond 18 runs.
- Hit rates on screens that are not synthetic or one of 12 ScreenSpot items; the repetitions are not independent.
- The simclient end-to-end smoke with the look action was not run: the exploration was closed before it. The loop is covered by fake-backend engine tests, and the engine path is the same one `zoom_eval.py` exercises per unit, but the first-command latency over WebRTC with a crop was not measured.
- Interrupts during a replay: the live audio is dropped while the replay plays, and an `audio_clear` cancels it; tested only with the fake backend.
