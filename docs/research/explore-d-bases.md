# Which open model should sit behind the sd endpoint?

[MiniCPM-o 4.5 behind the sd endpoint](minicpm-o-step4.md) · [Self-hosted omni models](self-hosted-omni-models.md) · [Server README](../../server/README.md)

**December 16, 2026 · Measured on one RTX PRO 6000 Blackwell (96 GB, sm_120, driver 580.196.07) · raw rows in `server/results/explore_d/`**

The question: besides MiniCPM-o 4.5, is there an open model that fits the sd endpoint better, meaning audio and screen frames in, command text out, with the commands landing on the right pixel? Seven candidates were checked for availability; five were installed and run next to the MiniCPM-o baseline through the same checks. The answer is yes, and it is not a duplex model.

## Verdict

These are test results, not the current choice of model. [#43](https://github.com/wenfengwang/opendive/issues/43) sets MiniCPM-o 4.5 as the base model, which overrides the [recommendation](#recommendation) below.

| Candidate | Usable? | First click in the target, synthetic buttons | First click in the target, ScreenSpot-v2 | Verdict |
| --- | --- | --- | --- | --- |
| **Qwen3-Omni-30B-A3B-Instruct** (Apache-2.0) | Yes, vLLM 0.35 on sm_120 with three flags | 36/36 | 87/96 at 1280x720, 90/96 at native size | Best first-click results in this test |
| Nemotron 3 Nano Omni 30B-A3B, FP8 (NVIDIA Open Model Agreement) | Yes, same flags | 36/36 | 80/96 | Second choice; English only |
| Gemma 4 E4B / 12B (Apache-2.0) | Yes, transformers 5.27 | 35/36 and 36/36 | 52/96 and 68/96 | Light fallback; 12B misses most spoken requests |
| MiniCPM-o 4.5 (baseline) | Yes | 10/36 | 8/96 | Missed most targets, reading the screen at 448 px |
| Gander (MiniCPM-o 4.5 fine-tune) | Yes: code, weights and licence open | 0/36 as tool calls, 5/36 as text | 12/96 as tool calls, 7/96 as text | Excluded: same 448 px vision, no click training |
| ROMA (Qwen2.5-Omni-7B fine-tune) | Weights yes; the streaming loop needs a patched fork | 0/36 on the grid, 26/36 if its output is read as pixels | 5/96, 31/96 as pixels | Excluded: video question-answering model |
| Qwen3.5-Omni, Qwen3.8-Omni | No open weights | not applicable | not applicable | Do not exist as open weights |
| DuplexOmni | Weights yes (70 GB); needs a source-built vLLM fork | not run | not run | Excluded: speech dialogue model, no GUI data |

Every number is a first click inside the target box, out of 36 synthetic cases or 96 ScreenSpot-v2 cases; the intervals are in the tables below. Latencies are from a card with nothing else on it unless marked.

The finding that matters: **click accuracy is decided by the base model's screen understanding, not by being duplex.** The two duplex models (MiniCPM-o 4.5 and Gander) read the screen at 448 px and hit 0% to 28% of the synthetic buttons and 7% to 12% of real UI targets. The turn-based Qwen3-Omni, given the whole frame and the spoken request through its own audio encoder, hits 100% and 91% to 94%, writes the exact command grammar, chains three commands in one answer, and answers in about 180 ms. What it lacks is learned turn-taking. The engine has to supply that, and the adapter here does it with a silence check, which has a visible cost (see "Where the turn-based design hurts").

## How it was measured

One harness (`server/tools/explore_d/hit_duplex.py`, `behaviour.py`) drives every model through the `StreamingBackend` interface of step 4: a rendered page, the request spoken after two silent units, one second of audio plus the same frame per unit, the command text parsed by `commandlang.py`. A **hit** is the first `click` command landing inside the target box, which is how step 4 scored its 4 of 12.

| Set | What it is | Cases per model |
| --- | --- | --- |
| `synth` | Step 4's page: a large Submit, a Cancel, and 110x44 px OK and Help buttons at 1280x720 and 1920x1080, positions jittered | 36 (6 per target and size) |
| `desktop` | Editor, browser and desktop scenes from `desktop_scenes.py` with small targets: menu items, toolbar icons, desktop icons | 60 |
| `screenspot` | ScreenSpot-v2 (Apache-2.0), 12 per group over macOS, Windows, shop and web, icons and text, scaled to fit 1280x720 | 96 |
| `screenspot_native` | The same 96 at their own resolution, for the models that read large frames | 96 |
| behaviours | type, scroll, press, a three-step request, chatter that needs no action, 20 s of silence, Chinese versions, interruption | 8 repeats each |

Details that change how to read the numbers:

- **Speech is Piper TTS** (`en_US-lessac-medium`, `zh_CN-huayan-medium`), not espeak. Step 4 used espeak, whose Mandarin voice is close to unintelligible: Qwen3-Omni heard it as noise and typed pinyin-like text (`type "king3ian3jim1lan2"`) instead of clicking. With a clean voice the same model hits 36/36 in Chinese, and MiniCPM-o 4.5 clicks in 27 of 36 Chinese runs instead of writing garbage. **Step 4's "Chinese output is garbage" was mostly the TTS voice.** English results with espeak, as in step 4, are also in the results directory (`*_en.jsonl`).
- **Duplex models** (MiniCPM-o 4.5, Gander) get the audio and a frame every second, as in step 4. The same model code decides when to answer.
- **Turn-based models** (everything else) sit behind `TurnBackend`: it keeps the latest frame and the audio since speech began, and after one silent unit makes one request with that frame and audio, streaming the answer back as `Text` events. The model never sees partial audio. No model-specific prompt was used.
- **All models share the step 4 prompt** (`SYSTEM_PROMPT`, coordinates on a 0..1000 grid). Gander gets its own system prompt plus the verbs as tool schemas, which is how its runtime is meant to be used; its text mode with the step 4 prompt is reported too. A second prompt (`prompt_none.txt`) differs by one sentence: "answer with the single word: none" instead of "stay silent". Turn-based models must answer each call, so without it they read chatter back with `say`.
- **Statistics.** Sample sizes are in every cell; intervals are Wilson 95%. With 36 cases an interval is about 10 points wide at 100% and 30 wide at 50%, so differences below 15 points between two cells are not established. Sampling is on for MiniCPM-o and Gander (temperature 0.7, as step 4), 0.2 for the turn-based models, and top-k 1 for Nemotron as its card advises.
- **Latency.** The `lat_*` rows are from the card with nothing else running ("exclusive"). The accuracy rows were produced while up to three jobs shared the card, so latency fields in them are not reliable; accuracy is unaffected.

## Availability and install

All checks on 2026-12-16 through the Hugging Face and GitHub APIs, then by installing.

| Candidate | Licence, weights, code | Size | Installed on sm_120? |
| --- | --- | --- | --- |
| **Gander** | `Gander-Omni/Gander`, Apache-2.0, 5 thinker shards plus a talker; code `Omni-Interaction-Agent` (`minicpm_ft`, `gander_runtime`), Apache-2.0, last push 2026-09-17; training data not released | thinker 18 GB bf16 | Yes. Its pinned stack (torch 2.6, CUDA 12.4) has no sm_120 kernels; torch 2.8.0+cu128 with the pinned transformers 4.51.0 works and `mcpmft` imports unchanged. Loads in 6 s, 18 GB of GPU memory |
| **ROMA** (arXiv 2601.10323) | `EurekaTian/ROMA`, Apache-2.0; code `Eureka-Maggie/ROMA` (LLaMA-Factory fork, gradio demos, evaluation), Apache-2.0 | 10.7 B parameters, 21 GB | Partly. The checkpoint is Qwen2.5-Omni plus a "speak head" (`thinker.gate_head*`) with no modelling code in the repo; transformers 5.27 loads the thinker and ignores the head. The streaming loop needs the fork's patched processor and RoPE function, which was not installed |
| **Qwen3-Omni-30B-A3B-Instruct** | Apache-2.0 (the card front matter says `other`, name `apache-2.0`) | 35.3 B parameters, 66 GB bf16 | Yes with vLLM 0.35.0 (torch 2.14+cu130). The default FlashAttention path dies with `cudaErrorUnsupportedPtxVersion` on driver 580.196.07; `--attention-backend TRITON_ATTN --mm-encoder-attn-backend TORCH_SDPA --moe-backend triton` fixes it. 35 to 160 s to start depending on the page cache, 86 GB with `--gpu-memory-utilization 0.9` |
| **Qwen3.5-Omni, Qwen3.8-Omni** | The `Qwen` organisation lists no omni model after Qwen3-Omni. Qwen3.5 (0.8B to 397B) and Qwen3.8 (27B, Flash-Next, 2.4T-A95B) are open but their configs have image and video towers only, no audio | n/a | Not applicable |
| **Nemotron 3 Nano Omni 30B-A3B Reasoning** | NVIDIA Open Model Agreement (commercial use allowed); BF16, FP8 and NVFP4 builds | 62 GB BF16, 33 GB FP8 | Yes, FP8, same three vLLM flags as Qwen3-Omni. First start took 390 s because FlashInfer builds its sm_120 modules; later starts are cached |
| **Gemma 4 E4B-it, 12B-it** | Apache-2.0, audio on E2B, E4B and 12B, text out only | 16 GB, 24 GB | Yes, transformers 5.27.1 `AutoModelForMultimodalLM`, torch 2.8.0+cu128. The first run stalled on a Hugging Face kernels-hub download (HTTP 429); `USE_HUB_KERNELS=0 HF_HUB_OFFLINE=1` avoids it |
| **DuplexOmni** (arXiv 2606.09186) | `MuyeHuang/DuplexOmni`, Apache-2.0 weights, Apache-2.0 code; a Qwen3-Omni fine-tune that talks | 35.3 B parameters, 70 GB | Not installed. The serving stack is a modified vLLM fork built from source against torch 2.9.1, the model card recommends at least 8 H20 GPUs and lists "unexpected silence" as a known issue, and its output is speech, with no screen or GUI data described |

Not tried, with reasons from the model cards: Ming-flash-omni-2.0 (MIT, 104 B parameters, 208 GB bf16), LongCat-Flash-Omni (MIT, 560 B), LFM3-Omni-2B (LFM licence with a revenue cap), HyperCLOVAX-SEED-Omni-8B (licence `other`), Phi-4-multimodal (no video), Step-Audio-2-mini (audio model).

Two stack findings worth keeping:

- On this driver the CUDA kernels shipped in the vLLM 0.35 cu130 wheel that carry only PTX fail to load (`cudaErrorUnsupportedPtxVersion`). FlashAttention 2 for the language model and the vision tower, and the Marlin kernels of AWQ 4-bit checkpoints, are affected; Triton attention, SDPA and Triton MoE are not. The 28 GB AWQ build of Qwen3-Omni (`cyankiwi/Qwen3-Omni-30B-A3B-Instruct-AWQ-4bit`) therefore did not load, so **nothing smaller than bf16 was measured for Qwen3-Omni**. A cu129 build of vLLM or a newer driver would probably fix it; not tried.
- CUDA 12.9 builds were not used: the in-process models ran on torch 2.8.0+cu128 and vLLM on torch 2.14+cu130, and both see the card as `(12, 0)`.
- Duplex decoding re-feeds the system prompt one token per forward pass, so a session start costs seconds (`duplex.prepare`; about 20 s with Gander's 1,500-token prompt). Copying the prefilled cache (`OnlineRunner.capture_prefix_snapshot`, and the equivalent for MiniCPM in `fast_minicpm.py`) removes it and gave identical greedy output.

## Results

### Where the click lands

First click inside the target box, with the number of cases and the 95% Wilson interval. "Read as pixels" is shown where taking the model's two numbers as pixel positions in the frame would score higher than reading them on the 0..1000 grid the prompt asks for. ROMA answers in pixels on every case, so its pixel reading is the fair score; for Gander's text mode (2/60) it is noise.

A [paired analysis](paired-clicks.md) compares the same targets across Gemma and Qwen3-Omni and examines which other commands accompanied a hit.

| Model | synthetic, English | synthetic, Chinese | desktop scenes | ScreenSpot-v2, 1280x720 | ScreenSpot-v2, native size |
|---|---|---|---|---|---|
| Qwen3-Omni-30B-A3B (bf16, vLLM) | 36/36 = 100% [90%, 100%] | 36/36 = 100% [90%, 100%] | 58/60 = 97% [89%, 99%] | 87/96 = 91% [83%, 95%] | 90/96 = 94% [87%, 97%] |
| Nemotron 3 Nano Omni (FP8, vLLM) | 36/36 = 100% [90%, 100%] | 0/36 = 0% [0%, 10%] | 53/60 = 88% [78%, 94%] | 80/96 = 83% [75%, 89%] | 82/96 = 85% [77%, 91%] |
| Gemma 4 12B | 36/36 = 100% [90%, 100%] | 0/36 = 0% [0%, 10%] | 38/60 = 63% [51%, 74%] | 68/96 = 71% [61%, 79%] | - |
| Gemma 4 E4B | 35/36 = 97% [86%, 100%] | 29/36 = 81% [65%, 90%] | 19/60 = 32% [21%, 44%] | 52/96 = 54% [44%, 64%] | - |
| MiniCPM-o 4.5 (duplex) | 10/36 = 28% [16%, 44%] | 7/36 = 19% [10%, 35%] | 2/60 = 3% [1%, 11%] | 8/96 = 8% [4%, 16%] | - |
| Gander, tool calls (duplex) | 0/36 = 0% [0%, 10%] | 0/36 = 0% [0%, 10%] | 1/60 = 2% [0%, 9%] | 12/96 = 12% [7%, 21%] | - |
| Gander, text commands (duplex) | 5/36 = 14% [6%, 29%] | 2/36 = 6% [2%, 18%] | 0/60 = 0% [0%, 6%] (read as pixels: 2/60 = 3% [1%, 11%]) | 7/96 = 7% [4%, 14%] | - |
| ROMA | 0/36 = 0% [0%, 10%] (read as pixels: 26/36 = 72% [56%, 84%]) | 0/36 = 0% [0%, 10%] (read as pixels: 24/36 = 67% [50%, 80%]) | 2/60 = 3% [1%, 11%] (read as pixels: 25/60 = 42% [30%, 54%]) | 5/96 = 5% [2%, 12%] (read as pixels: 31/96 = 32% [24%, 42%]) | - |

- **Qwen3-Omni is the only model that is good everywhere.** It misses 2 of 60 desktop targets and 9 of 96 ScreenSpot-v2 targets, 7 of them icons (3 on macOS). Giving it the native-size frames (up to full desktop resolution) helps a little (94% against 91%) and costs time: the median answer takes 474 ms instead of 203 ms (measured with the card to itself).
- **Nemotron 3 Nano Omni** is 5 to 11 points behind Qwen3-Omni on the real-UI sets and gets nothing right in Chinese: it writes a click on every Chinese request, never on the requested target. Its card describes the model as English-first.
- **Gemma 4** points well on big, simple targets and badly on small ones: E4B reaches 97% on the synthetic buttons but 32% on small desktop targets, 12B reaches 63%. Both were run with the image token budget raised to 1,120.
- **The two duplex models fail on real screens.** MiniCPM-o 4.5 gets 22% with espeak English (8/36, [12%, 38%]; step 4 got 4/12) and 28% with a clean voice, then drops to 3% and 8% on desktop scenes and ScreenSpot. Gander is no better. Where the clicks land: in Gander's tool-call mode the median vertical position is 0.51 of the true height while the horizontal one is 1.05 of the true width, a systematic offset; in text mode it behaves like MiniCPM-o (0.93, with a spread of 0.2). Qwen3-Omni and Gemma are at 1.00 with a spread of 0.00 to 0.01 on the same cases.
- **Gander has no click training to inherit.** The paper puts GUI data at 1.33% of the mix and routes GUI work to a background agent (`task_start`); the released GUI example in `gui_agent.train.jsonl` is a spoken request, a `task_start` call and a spoken acknowledgement, with no coordinates anywhere.
- **ROMA** is Qwen2.5-Omni fine-tuned for video question answering. It ignores the 0..1000 grid and answers in pixels of the frame, where it reaches 72% on the synthetic buttons, 42% on desktop scenes and 32% on ScreenSpot-v2. Its own demo code feeds video frames of at most 65,536 pixels (256x256) and images of at most 262,144 pixels.

### The same targets, question by question

On December 19, 2026, we recounted three comparisons from the raw answers and target boxes, which are kept outside the repository. The two Qwen models ran at different times on the same GPU, with different serving templates and quantization. These are first clicks on single screens, so they can't settle which model to use for multi-step work.

| Comparison | Questions | Both hit | Only the first | Only the second | Neither |
|---|---:|---:|---:|---:|---:|
| Qwen3.8-27B-FP8 and Qwen3-Omni, written request, ScreenSpot-v2 | 96 | 84 | 4 | 3 | 5 |
| Qwen3.8-27B-FP8 and Qwen3-Omni, written request, rendered pages (29 images) | 80 | 77 | 2 | 1 | 0 |
| Qwen3-Omni, spoken and written request, ScreenSpot-v2 | 96 | 84 | 3 | 3 | 6 |

- **Time per step.** On December 18, one whole step took 382 ms for Qwen3.8 (299 ms with multi-token prediction) and 168 ms for Qwen3-Omni. On single clicks Qwen3.8 is slower and no more accurate; its case rests on multi-step work.
- **Small targets.** All 5 questions that both Qwen models missed are among the 41 whose target box has a short side of at most 32 pixels: 4 icons and 1 text target. Where both gave click coordinates, each hit 3 that the other missed. The net difference of one came from Qwen3-Omni answering one question with a typing command.
- **Speech and text.** Both runs scored 87/96, but their prompts, scoring and sampling differed, so this doesn't show that speech loses nothing.
- **What the desktop scenes can tell us** (checked at `8abfde7`). The 60 English cases hold 59 distinct combinations of image and request. Counting only ordinary left clicks on the first line, Qwen3-Omni hit 57, Gemma 4 12B 36 and MiniCPM-o 4.5 2. Always clicking one fixed point per image would hit at most 8, and one fixed point per request, whatever the screen, at most 55. For the 4 requests whose target moved between layouts, the three models hit it on both images in 4, 1 and 0 cases. Only one complete group swaps both the request and the position, so we can't extrapolate from it.

### Commands, Chinese, silence, interruption

Each cell is the number of passing runs out of 8 sampled runs (8/8 has a 95% interval of [68%, 100%], 0/8 of [0%, 32%]). `chatter_en` passes when speech that asks for nothing produces no command; `silence_20s` passes when 20 s of silence produces none; `interrupt` is the share of runs in which no further text came after the interruption, out of the runs in which typing had started (`0/0`: it never started). Gander's tool-call mode uses Gander's own system prompt, so it has no row for the `none` prompt.

| model, prompt | type_en | scroll_en | press_en | multi_en | chatter_en | type_zh | scroll_zh | press_zh | silence_20s | interrupt |
|---|---|---|---|---|---|---|---|---|---|---|
| Qwen3-Omni-30B-A3B (bf16, vLLM), step 4 prompt | 8/8 | 8/8 | 8/8 | 8/8 | 0/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| Qwen3-Omni-30B-A3B (bf16, vLLM), `none` prompt | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| Nemotron 3 Nano Omni (FP8, vLLM), step 4 prompt | 8/8 | 8/8 | 8/8 | 8/8 | 0/8 | 0/8 | 0/8 | 0/8 | 8/8 | 8/8 |
| Nemotron 3 Nano Omni (FP8, vLLM), `none` prompt | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 0/8 | 0/8 | 0/8 | 8/8 | 8/8 |
| Gemma 4 E4B, step 4 prompt | 8/8 | 8/8 | 8/8 | 8/8 | 0/8 | 8/8 | 8/8 | 0/8 | 8/8 | 8/8 |
| Gemma 4 E4B, `none` prompt | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 0/8 | 8/8 | 8/8 |
| Gemma 4 12B, step 4 prompt | 0/8 | 0/8 | 8/8 | 8/8 | 0/8 | 0/8 | 0/8 | 8/8 | 8/8 | 8/8 |
| Gemma 4 12B, `none` prompt | 0/8 | 0/8 | 0/8 | 8/8 | 8/8 | 0/8 | 0/8 | 0/8 | 8/8 | 0/0 |
| MiniCPM-o 4.5 (duplex), step 4 prompt | 8/8 | 8/8 | 7/8 | 0/8 | 8/8 | 4/8 | 8/8 | 2/8 | 8/8 | 1/8 |
| MiniCPM-o 4.5 (duplex), `none` prompt | 7/8 | 6/8 | 8/8 | 0/8 | 8/8 | 5/8 | 6/8 | 0/8 | 6/8 | 4/8 |
| Gander, tool calls (duplex), step 4 prompt | 5/8 | 8/8 | 8/8 | 0/8 | 8/8 | 0/8 | 8/8 | 1/8 | 8/8 | 7/7 |
| ROMA, step 4 prompt | 8/8 | 8/8 | 8/8 | 0/8 | 0/8 | 0/8 | 8/8 | 8/8 | 8/8 | 0/0 |
| ROMA, `none` prompt | 8/8 | 8/8 | 8/8 | 0/8 | 8/8 | 0/8 | 8/8 | 8/8 | 8/8 | 0/0 |

- **Qwen3-Omni passes every check**, in English and Chinese, including three commands in one answer (`click`, `type "John"`, `press tab`) that neither duplex model managed (0/8 and 0/8).
- **Turn-based models answer every call.** On chatter ("the weather is really nice today") they write `say "..."` back unless the prompt gives them a word for "nothing to do". One changed sentence (`prompt_none.txt`) fixes it for all of them (0/8 to 8/8). The duplex models stay silent on chatter with the plain prompt (8/8 for both), because deciding when to speak is part of what they were trained for.
- **Interruption.** For turn-based models the count is trivially high: closing the response stream stops generation at once, and a new request starts a new turn. For the duplex models it is a real measurement: MiniCPM-o stopped cleanly in 1 of 8 runs (4 of 8 with the `none` prompt), Gander in all 7 runs in which typing started, which fits Gander's trained `interrupt` control token. The server-side interruption path was not run against a live client for any of them.
- **Gemma 4 12B** follows English click requests (36/36) but for other requests, and for every Chinese one, writes the same form-filling plan whatever it is told (`click 500,320`, `type "John Doe"`, `press enter`, ...). That is why `type_en` and `scroll_en` are 0/8 and why its `press_en`, `multi_en` and `press_zh` passes should not be counted: the plan happens to contain those commands. In this adapter it hears the request some of the time. In a recheck of 36 Chinese episodes (4 utterances) on December 19, every first click landed in the name field and every last click on the blue button on the right, so color, position and a preference for the main action can't be told apart.
- **Chinese.** With a clean voice Qwen3-Omni and Gemma 4 E4B understand it (E4B misses `press_zh`), MiniCPM-o half understands it (27 of 36 clicks), Nemotron and Gemma 12B do not.

### Time and memory

Exclusive card, the same 36 synthetic cases per model. "Answer" is the wall time of the unit in which the command appeared: prefill plus generation for the duplex models, the whole streamed request for the turn-based ones. Duplex models also pay a prefill (128 ms) and a short generate (39 ms) on every silent unit; turn-based models pay nothing while listening.

| Model | GPU memory | Load | Answer p50 / p95 | First token |
| --- | --- | --- | --- | --- |
| Qwen3-Omni-30B-A3B bf16 | 59 GiB weights, 87 GB at `--gpu-memory-utilization 0.9` | 35 to 160 s | 177 / 361 ms | 119 ms |
| Nemotron 3 Nano Omni FP8 | 33 GiB weights, 44 GB at 0.45 | 120 s (cached) | 142 / 240 ms | 104 ms |
| Gemma 4 E4B | 16 GB | 5 s | 394 / 403 ms | 175 ms |
| Gemma 4 12B | 24 GB | 5 s | 523 / 591 ms | 205 ms |
| ROMA | 20 GB | 4 s | 339 / 532 ms | 208 ms |
| MiniCPM-o 4.5, duplex | 21 GB weights, 23 GB peak | 8 s | 373 / 380 ms (idle unit 160 ms) | n/a |
| Gander thinker, duplex | 18 GB | 5 s | 715 / 722 ms (idle unit 168 ms; 586 ms is the tool call) | n/a |

A whole Qwen3-Omni answer (177 ms) costs about as much as one idle duplex unit (160 ms), and the turn-based model pays it only after someone has spoken. Only about 3 B parameters are active and the answer is a dozen tokens. The price is 59 GiB of weights.

### End to end over WebRTC

`server/tools/explore_d/e2e_turn.py` runs `smoke.py`'s loop (the simulated client sends the page and espeak speech over WebRTC and the real engine runs the backend) with Qwen3-Omni behind `TurnBackend`. "Speech end" is the end of the audio clip, which includes a short quiet tail, so the times below are slightly optimistic against the last audible sound.

| Case | Silence window | Runs | First command is a click on the target | First command after the clip ends, median (range) | Commands per run |
| --- | --- | --- | --- | --- | --- |
| "Click the blue Submit button", 0.25 s units | 0.25 s | 4 | 4/4 | 222 ms (117 to 262) | 1, 1, 1, 1 |
| "Click the blue Submit button", 1 s units | 1 s | 4 | 4/4 | 1,311 ms (924 to 1,632) | 1, 1, 1, 1 |
| "Click the gray Cancel button" | 1 s | 4 | 4/4 | 958 ms (908 to 1,057) | 35 each |
| The same with a 0.6 s pause after "click" | 0.25 s | 4 | 0/4 | acted before the clip ended | 5, 5, 5, 5 |
| The same, prompt lets the model answer `wait` | 0.25 s | 4 | 0/4 | acted before the clip ended | 5, 5, 3, 5 |
| The same | 1 s | 4 | 0/4 | acted before the clip ended | 1, 1, 1, 1 |
| The same | 1.5 s | 4 | 4/4 | 1,384 ms (1,338 to 1,492) | 2, 29, 28, 29 |
| 1.2 s pause after "click" | 1.5 s | 4 | 0/4 | acted before the clip ended | 1, 2, 1, 2 |

- **The first command is fast and right when the request arrives in one piece.** With 0.25 s units the command reached the client 222 ms after the clip ended, 230 to 270 ms after the frame it was decided from was captured, and the client's freshness check admitted every command. With one-second units it takes about 1.3 s, close to step 4's 1.5 s for MiniCPM-o.
- **MiniCPM-o 4.5 in the same loop** (step 4's `smoke.py`, same request, 5 seeds, one-second units): one correct click (1.8 s after the clip ended, from a frame 1.3 s old), one invented `type "John Doe"`, and nothing at all in 16 s in the other three.
- **"Commands per run" above 1** means the model kept acting after the first result. The simulated client shows the same page forever, so after a click succeeds the model sometimes clicks again. The first version of the adapter, which had no history, did this in every run (8 to 60 commands). With the history and a prompt sentence saying that success ends the request, the Submit runs settle at one command; the Cancel runs do not, with either prompt. Whether the loop ends on a real screen that changes after each command was not tested.

## Turning a turn-based model into a streaming backend

`TurnBackend` (`server/src/sd_server/model/turn.py`) is the adapter that put five of the models behind the same `StreamingBackend` interface. `OpenAIChat` calls an OpenAI-compatible endpoint (vLLM) and `HFOmni` runs a Hugging Face checkpoint in process; both stream the answer back piece by piece.

- It keeps the newest frame and the audio since the speaker started. After `silence_units` silent units (a unit is quiet when its RMS is below 0.01) it makes one request with that frame and the audio, and streams the answer as `Text` events followed by `TurnEnd`.
- It keeps the last three turns (audio, result texts, reply). Command results and typed text trigger a call of their own, so the model must know what was asked. Without the history, the first version looped: the results of the first click triggered a call that had no memory of the request, the model wrote a form-filling plan from the screen, and then wrote `finish` once a second because each `finish` produced results that triggered another call.
- An answer that ends in `finish` or `none` settles the turn: results of that answer wait for the next speech instead of triggering a call. An answer of `wait` keeps the audio so the next call hears all of it (see the pause check below).
- `interrupt()` marks the next call; closing the generator closes the HTTP stream and vLLM aborts the request.
- The prompt needs two sentences beyond step 4's: one that gives the model a word for "nothing to do" (`none`), and one that says successful results mean the request is done. On a page that never changes, as in the simulated client, the model otherwise clicks the same button again after every success.

### Where the turn-based design hurts: endpointing

The adapter decides that the user has finished from silence alone. A request with a pause inside it ("Please click", then 0.6 s of silence, then "the gray Cancel button") is split by a 0.25 s window and also by a 1 s window, because the TTS clip's own padding makes the silence about 1.1 s. Both send the first half and the model clicks the wrong thing: 0 of 4 correct, and the same 0 of 4 when the prompt lets it answer `wait`, which it did not do. A 1.5 s window waits the pause out (4 of 4) but then the first command arrives 1.4 s after the clip ends, and a 1.2 s pause beats even that window (0 of 4). So the quarter-second figure above holds only for requests spoken without a pause. A fixed silence window cannot be both fast and safe; either the engine needs smarter endpointing (a speech-end model, or waiting for the model's own sign that it has heard enough) or the duplex models' learned turn-taking has to come back in.

## Recommendation

**Make Qwen3-Omni-30B-A3B-Instruct the mainline base, behind a turn-based adapter that the engine owns.**

- **It is the only candidate that is accurate everywhere.** 100% on the synthetic buttons in both languages, 97% on desktop scenes, 91% to 94% on ScreenSpot-v2, against 3% to 28% for the duplex baseline. Every command in the grammar works, three in one answer, with the same prompt that failed to make MiniCPM-o chain two.
- **One model replaces the cascade.** Speech goes in through the model's own audio encoder, frames at 1280x720 or larger go in at their own size, text commands come out. No transcript, no separate grounder, no fine-tuning.
- **It is fast enough.** 177 ms median for a whole answer (361 ms at p95) on one RTX PRO 6000, and nothing is computed while nobody speaks. Over WebRTC with quarter-second units the first command reached the client 222 ms after the clip ended for a request spoken in one piece, with every command admitted by the freshness check; one-second units take about 1.3 s.
- **It is open and ordinary to serve.** Apache-2.0 weights, vLLM 0.35 with an OpenAI-style API. On sm_120 and driver 580 it needs three flags, listed above.

What it costs, and what is still open:

- **59 GiB of weights** need an 80 GB card or larger. Nemotron 3 Nano Omni FP8 (33 GiB, 142 ms, English only, NVIDIA licence) is the cheaper English fallback; Gemma 4 E4B (16 GB) only suits simple screens. A 4-bit Qwen3-Omni exists but did not load here (Marlin PTX error), so its accuracy is unknown.
- **It is not duplex.** It cannot start before the request is complete, back-channel, or react to a screen change nobody asked about. Endpointing is the engine's job, and the check above shows that a fixed silence window trades latency against wrong early clicks.
- **If learned turn-taking turns out to matter**, the duplex models are the only open ones that have it (MiniCPM-o: 8/8 on silence and chatter with the plain prompt; Gander: also a trained `interrupt`). The untested combination is a duplex front that decides when and a Qwen3-Omni call that decides where. A separate grounder (tracks A to C) now has to beat 91% to 94% on ScreenSpot-v2, not 8%.

Excluded, with the reason:

| Candidate | Why not |
| --- | --- |
| Gander | A MiniCPM-o 4.5 fine-tune with the same 448 px vision and no click data (its GUI examples are spoken `task_start` delegation). Tool calls hit 0/36 on the synthetic buttons because of a systematic vertical offset; text mode matches MiniCPM-o. Its gains are in turn-taking and tool lifecycle, which the sd endpoint does not need. Its pinned torch 2.6 / CUDA 12.4 stack cannot run on sm_120 |
| ROMA | A video question-answering model (Qwen2.5-Omni plus a speak head) with 256x256 demo frames, pixel coordinates and a streaming loop that needs a patched fork; 32% to 72% when its pixel output is read correctly, and no three-command chaining |
| DuplexOmni | A speech dialogue model (70 GB, at least 8 H20 GPUs recommended, a source-built vLLM fork, a known "unexpected silence" issue) with no screen or GUI data described |
| Qwen3.5-Omni, Qwen3.8-Omni | No open weights; the open Qwen3.5 and Qwen3.8 models have no audio |
| Gemma 4 12B | Ignores most spoken requests in this adapter; 63% and 71% on the real-UI sets where it does work |

Nemotron 3 Nano Omni is not excluded: it is the second choice. It is fine in English (88% on desktop scenes, 83% to 85% on ScreenSpot-v2) and does nothing useful in Chinese.

## What was not verified

- **Real microphone audio.** All speech is synthetic (espeak for step 4 continuity, Piper for the rest) and clean. Noise, accents, echo from the Mac's speakers and clipped words were not tried.
- **Real frames and real tasks.** The sets are a synthetic form, synthetic desktop scenes and ScreenSpot-v2 screenshots. No macOS capture at Retina size, no closed loop where each command changes the screen, no multi-step task success rate. Qwen3-Omni with a new frame after each command, and with the command results in its history, was only exercised on the static simulated page.
- **Quantised Qwen3-Omni and Nemotron BF16.** The AWQ 4-bit build failed to load; Nemotron was run in its FP8 build only.
- **Concurrency.** One request at a time per model. vLLM was started with four sequences; throughput and latency under several live sessions were not measured.
- **Other sampling settings and prompts.** Turn-based models ran at temperature 0.2 (Nemotron top-k 1), duplex ones at 0.7. One prompt family was used. A different prompt might raise Gemma 12B or ROMA.
- **The `wait` protocol.** It is in the adapter and unit-tested, but the live pause check above shows Qwen3-Omni does not use it.
- **Gander's full runtime** (asynchronous agent, talker, memory) was not run; only its thinker was driven through `OnlineRunner`. ROMA's speak head and video-streaming loop were not run.
- **Speech output.** Nothing here synthesises speech. The sd client has no voice channel (`say` becomes a label), so TTS was out of scope.

## Reproducing

`server/tools/explore_d/` holds the harness. `suite.sh` lists every run in order; `run.sh` sets the paths of the layout used (venvs for MiniCPM-o and Gander with torch 2.8.0+cu128 and transformers 4.51.0, for Gemma and ROMA with transformers 5.27.1, for vLLM 0.35.0, and for Piper). `report.py` prints the tables above from the JSONL rows in `server/results/explore_d/`. Unit tests for the adapters run without a GPU (`tests/test_turn_backend.py`). On the GPU machine the weights stay under `<workdir>/trackD/models/`.
