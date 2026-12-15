# Self-hosted omni models: can OpenDive own Skydive's media path?

[Open Skydive](../../README.md) · [How Skydive works](skydive.md) · [Skydive's media path](skydive-media-path.md) · [Session engine](../design/session-engine.md)

**December 15, 2026 · Desk research on models, papers and serving stacks · No local benchmarks run**

**Partly, today.** One open model is trained to take audio and video in while it talks: **MiniCPM-o 4.5** (9B, Apache-2.0). It receives a one-second unit of audio plus one frame, appends both to the running KV cache, then decides whether to speak. It runs full-duplex on an M4 Max through the llama.cpp-omni fork. NVIDIA GPUs can use vLLM-Omni or SGLang-Omni. It was built for camera-and-voice chat, not for acting on a desktop. In full-duplex mode frames are capped at 448×448, and it reports no GUI-grounding scores.

The open models that are good at computer use either have **no audio** (Holo4, Qwen3.8, UI-Mate) or output **text only** and **were not trained for streaming** (Nemotron 3 Nano Omni). The stacks for these models only accept new input between steps. vLLM's streaming input, for example, queues a chunk until the current step ends. So Skydive's path, with desktop frames and native audio injected into a capable acting model mid-decode and commands streamed out, means **a small custom engine plus a model we did not choose for streaming**. It is buildable on llama.cpp, MLX or Transformers. It is not a download.

| Part of the answer | Confidence | Basis |
| --- | --- | --- |
| An open model exists that takes audio and frames continuously while it generates speech | **High** | Documented: MiniCPM-o 4.5 paper, model card and llama.cpp-omni |
| An off-the-shelf server appends audio and frames into a *running* decode for any model | **No** | Documented: vLLM queues streaming input until the current step ends. Qwen3-Omni realtime is turn-based in vLLM-Omni and SGLang-Omni |
| A custom loop can append frame and audio embeddings to one KV cache between decode steps | **High** | Documented primitives in llama.cpp (`n_past`, `seq_rm`), mlx-lm (in-place prompt cache) and Transformers (`DynamicCache`) |
| A self-hosted model would act on macOS as well as the gateway model | **Low** | Inferred: open models trail on macOS benchmarks, and none of the strongest open computer-use models takes audio |
| It runs on an M4 Max 128 GB | **High** for MiniCPM-o and 30B-A3B models at 4-bit | Documented memory figures and an M4 Max latency table |
| It runs on an M1 Pro 32 GB | **Medium** for half-duplex or small models; **low** for full-duplex MiniCPM-o | Documented: the full-duplex requirement is an M4 Max with at least 24 GB |

## How to read the evidence

- **Documented**: an official model card, paper, repository, documentation page or vendor blog says so. A dagger (†) means we read it only through a search-engine summary, not on the page itself.
- **Reported**: a third party (benchmark aggregator, blog, community port) says so.
- **Inferred**: our reasoning. **Unknown**: no source settles it.

Benchmark numbers are self-reported by vendors unless noted. We ran nothing locally.

## What Skydive's path asks of a model

From [Skydive's media path](skydive-media-path.md): there is one session. Pictures arrive one at a time with a text header, audio arrives as native tokens, and both are injected between decode steps. Commands in picture coordinates stream out and are parsed while tokens arrive. A self-hosted equivalent needs:

1. **Native audio in** (embeddings, not a transcript), ideally from a **causal or chunked encoder**, so each chunk can be encoded as it arrives.
2. **Image in** at a resolution that can read a desktop, and good **GUI grounding**.
3. **Incremental input**: append to the KV cache without re-encoding the past, and stay coherent when input arrives mid-answer. The second part depends on training.
4. **Streaming text out**, optionally speech out, and cheap **interruption** (truncate, don't replay).
5. A serving stack on Apple silicon or a single GPU, and a commercial license.

## Omni models: audio and vision in one model

| Model | Size | Audio in | Vision / video in | Out | Live input while generating | Mac | License |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **MiniCPM-o 4.5** (Feb 2026) | 9B: SigLIP2 + Whisper-medium + Qwen3-8B + CosyVoice2-style speech decoder | Chunked streaming Whisper, 50 features/s compressed to about 10 tokens/s, continuous | 64 tokens per slice; 448×448 in full-duplex mode | Text + speech, interleaved | **Yes, trained for it.** 1 s units, `[visual; audio; output]` appended per unit; decides to speak or listen at 1 Hz | Yes: llama.cpp-omni on Metal, Q4_K_M about 9 GB | Apache-2.0 |
| **Qwen3-Omni-30B-A3B** (Sep 2025) | 30B MoE, 3B active Thinker; Talker 3B/0.3B active | AuT encoder, 12.5 tokens/s, continuous | SigLIP2; TMRoPE time alignment | Text + streaming speech (Instruct) | Turn-based. Streaming *staging* of input exists, not mid-decode append | Input only: llama.cpp mtmd, mlx-vlm 4-bit about 22 GB. Speech out needs forks | Apache-2.0 |
| **Nemotron 3 Nano Omni 30B-A3B** (Apr 2026) | 31B hybrid Mamba-Transformer MoE, about 3B active | Parakeet FastConformer encoder, about 12.5 tokens/s | C-RADIOv4-H, dynamic resolution; video with Conv3D tubelets + EVS pruning | **Text only**, English | Turn-based; no streaming input documented | GGUF and mlx-vlm listed; audio via llama.cpp unverified | NVIDIA Open Model Agreement, commercial OK |
| **LFM3-Omni-2B** (Oct 2026) | 2.2B | Causal LFM3 audio encoder, 16 kHz | Up to 2,048 tokens per image; video 2 fps | Text + 24 kHz speech | Causal prefill while you speak (stated for LFM3-Audio); not full-duplex | Yes: GGUF Q4 about 1.1 GB, MLX 4-bit | LFM Open License v1.0, free only under a revenue cap (Reported: $10M) |
| **Gemma 4 E2B / E4B** (Apr 2026) | E4B: 4.5B effective | Causal conformer, 25 tokens/s, 480 ms chunks | 70–1,120 tokens per image; video up to 60 s at 1 fps | Text only | Streaming *audio* input merged in llama.cpp (Nov 2026); not mid-decode | Yes: llama.cpp, mlx-vlm (with a processor bug) | Apache-2.0 |
| **Qwen2.5-Omni 3B / 7B** (Mar 2025) | 7B dense | Whisper-derived, 25 tokens/s, 2 s blocks | TMRoPE, audio and video interleaved in 2 s chunks | Text + speech | Chunk-friendly design; turn-based serving | GGUF: audio + image in, no speech | Apache-2.0 (7B) |
| Phi-4-multimodal (2025) | 5.6B | Conformer, 12.5 tokens/s | SigLIP 448 px | Text | Turn-based | Not verified | MIT |
| Baichuan-Omni-1.5 (Jan 2025) | about 7B | **Discrete** 8-layer RVQ, 12.5 Hz | Image + video | Text + speech | Turn-based | Not verified | Community license with a DAU cap |
| Muse Spark Open (Oct 2026) | 816B MoE, 42B active | Native audio | Image + video | Text | Turn-based | No (NVFP4 about 533 GB) | Muse Model License |
| DuplexOmni (2026) | Qwen3-Omni fine-tune | Inherits | Listens and sees | Speech | Full-duplex claimed | No (modified vLLM, CUDA) | Code Apache-2.0; weights on HF |

Sources, by row:
- **MiniCPM-o 4.5**: [paper][mcpm-paper], [card][mcpm-card], [llama.cpp-omni][omni-cpp]. Documented.
- **Qwen3-Omni-30B-A3B**: [paper][q3o-paper], [card][q3o-card], [llama.cpp multimodal][mtmd]. Documented. The mlx-vlm size is Reported.
- **Nemotron 3 Nano Omni**: [paper][nemo-paper], [card][nemo-card], [mlx-vlm][mlxvlm]. Documented.
- **LFM3-Omni-2B**: [card][lfm3-card], [blog][lfm3-blog]. Documented. The license cap is Reported.
- **Gemma 4 E2B / E4B**: [card][gemma4], [llama.cpp #31965][cpp-gemma-stream]. Documented. The encoder rate is Reported.
- **Qwen2.5-Omni**: [paper][q25o-paper]. Documented.
- **Phi-4-multimodal**: [card][phi4]. Documented.
- **Baichuan-Omni-1.5**: [paper][baichuan]. Documented. The license is Reported.
- **Muse Spark Open**: [card][muse]. Documented.
- **DuplexOmni**: [repo][duplexomni]. Documented.

**No newer open Qwen omni model exists.** Qwen3.5-Omni (March 2026) and Qwen3.8-Omni-Flash (December 2026) are API-only. Reported: [Hugging Face check][q35-closed]; [Model Studio][qwen-ms]. Qwen3.5-Omni's own report gives first audio packets of 235–435 ms ([report][q35-paper]†). So Qwen's realtime omni work is real, but it is not something we can deploy.

**Cloudflare Clef-omni** is a Qwen3-Omni fine-tune with the talker removed. It outputs option probabilities, not free text, so it does not fit this use. Documented† ([card][clef]).

### MiniCPM-o 4.5 is the closest match to Skydive's inference loop

- **Its unit is Skydive's "inference frame."** Each one-second unit is laid out as `[visual tokens; audio tokens; output tokens]` and appended to one causal sequence. The model first emits a listen or speak decision. Documented ([paper][mcpm-paper]).
- **The Python API is exactly the loop we need.** `model.as_duplex()`, then per second `streaming_prefill(audio_waveform=chunk, frame_list=[frame])` and `streaming_generate(max_new_speak_tokens_per_chunk=20)`, which returns `is_listen`, text and audio. Documented ([card][mcpm-card]).
- **llama.cpp-omni exposes the same loop over HTTP.** `omni_init`, `stream/prefill` (one audio chunk plus one image per call, appended to the context), `stream/decode` (SSE with `is_listen`), and `break`. When the KV cache fills, the oldest context is pruned with a sliding window. Documented ([repo][omni-cpp]).
- **Latency on an M4 Max (Metal):**

  | Step | Time |
  | --- | --- |
  | First audio | under 650 ms |
  | Audio prefill | about 30 ms |
  | LLM decode | about 12 ms per token |
  | Token-to-waveform | real-time factor about 0.47 |

  On an RTX 4090: first audio under 550 ms, vision + audio prefill about 65 ms. Documented ([repo][omni-cpp]).
- **Limits.**
  - Frames are capped at 448×448 in full-duplex mode, with about 64 tokens per slice. That is too coarse to read most desktop text or click small targets (Inferred).
  - Real-time speech works only in English and Chinese. Documented ([card][mcpm-card]).
  - In SGLang's tests on one H200, MiniCPM-o "responded to only about half of genuine interruptions and took 1.6 s on average to stop." Turn-based Qwen3-Omni stopped in 0.25 s. Documented ([SGLang blog][sglang-omni]).
  - No GUI-grounding or computer-use scores are published (Documented by absence on the [card][mcpm-card]).

### Speech-only full-duplex models

These are true listen-while-speaking models. Every 80 ms the user's codec frame is appended and the model emits its own frame. **None of them sees video**, so they cover the voice half only.

| Model | Mechanism | Latency | Mac | License |
| --- | --- | --- | --- | --- |
| Kyutai Moshi (7B) | Mimi codec at 12.5 Hz: two audio streams plus an inner-monologue text stream | 160 ms theoretical, about 200 ms on an L4 | `moshi_mlx` q4/q8 | Weights CC-BY-4.0 |
| MoshiVis | Moshi + cross-attention to **one static image** | +7 ms per step on an M4 Pro (Reported) | MLX | CC-BY-4.0 |
| NVIDIA PersonaPlex-7B | Moshi-based, with role and voice prompts | — | MLX port (Reported) | NVIDIA Open Model License (Reported) |
| NemotronLabs VoiceChat 11B (Aug 2026) | Streaming FastConformer + Nemotron-H + TTS codec; tool calls | about 450 ms turn-taking on an H100 | MLX builds; duplex loop not in MLX yet (Reported) | OpenMDW-1.1 |
| GLM-4-Voice (9B) | Discrete 12.5 Hz tokens; turn-based | — | — | Commercial use requires registration (Reported) |

Sources: [Moshi][moshi], [MoshiVis][moshivis], [VoiceChat][voicechat]. Documented. The reasoning trade-off is Reported: Big Bench Audio scores Moshi 4.3% and PersonaPlex 19.1% ([NemotronLabs paper][voicechat-paper]†). Step-Audio 2 / R1.1, VITA-1.5 / VITA-Audio, LLaMA-Omni2, Ola, Freeze-Omni, Mini-Omni2, InternVL3.5 and InternOmni are all turn-based, lack vision or audio, or carry research-only licenses. None beats the rows above for this use. Reported; see the appendix list in [Sources](#primary-sources).

### Audio front ends worth knowing

- **Voxtral Mini 4B Realtime** (Feb 2026, Apache-2.0) is a streaming speech-to-text model with a causal sliding-window encoder. It emits one text token per 80 ms at a configurable delay (480 ms recommended). It is the model vLLM's streaming-input feature was built around. Documented ([card][voxtral-rt], [vLLM blog][vllm-stream]). It outputs a transcript, not native audio tokens into an acting model.
- **Nemotron Speech Streaming** (0.6B, cache-aware FastConformer) supports chunk sizes from 80 to 1,120 ms. Documented ([blog][nemo-asr]).

## Computer-use models that could pair with an omni model

| Model | Size / base | Computer-use scores | Audio | Action output | License |
| --- | --- | --- | --- | --- | --- |
| **Holo4-35B-A3B** (Sep 2026) | 35B MoE, 3B active | OSWorld 80.8% (own harness, up to 500 steps) | No | Function calls: one tool for code and clicks | **Apache-2.0** |
| Holo4-27B | 27B dense | OSWorld 85.2%, OSWorld 2.0 61.7% | No | same | CC BY-NC 4.0 per HF (non-commercial) |
| **Qwen3.8-27B** (Aug 2026) | 27B dense hybrid DeltaNet | OSWorld-Verified 84.3 | No | Not documented | Apache-2.0 |
| UI-Mate-27B (Tencent) | Qwen3.6-27B | OSWorld-Verified 77.0 | No | pyautogui-compatible tool calls | Apache-2.0 |
| **Holotron4-30B-A3B** | Nemotron 3 Nano Omni fine-tune | OSWorld 76.3 (base model 21.0) | Not claimed | hai-agents harness | NVIDIA Open Model Agreement |
| **Holo-3.1-4B** (Jun 2026) | Qwen3.5 | Grounder; WebClick 85.8% at 4-bit | No | `{"x":..,"y":..}` on a 0–1000 grid | Apache-2.0 |
| Nemotron 3 Nano Omni | (above) | ScreenSpot-v2 93.4, ScreenSpot-Pro 59.3, OSWorld 47.4 | **Yes** | pyautogui code in examples | NVIDIA Open Model Agreement |
| Qwen3-Omni | (above) | ScreenSpot-Pro 59.7, OSWorld 29.0 (in NVIDIA's table) | **Yes** | — | Apache-2.0 |
| OpenCUA-72B / 32B / 7B | Qwen2.5-VL | OSWorld-Verified 45.0 / 34.8 / 27.9 at 100/100/50 steps | No | pyautogui, absolute pixels | MIT |
| UI-TARS-1.5-7B | Qwen2.5-VL | OSWorld 27.5, ScreenSpot-Pro 49.6 | No | — | Apache-2.0 |

Sources, by row:
- **Holo4-35B-A3B** and **Holo4-27B**: [Holo4 post][holo4]. Documented. The 27B license is Reported ([HF][holo4-27]†).
- **Qwen3.8-27B**: [card][qwen38]. Documented.
- **UI-Mate-27B**: [card][uimate]†. Documented.
- **Holotron4-30B-A3B**: [card][holotron]. Documented.
- **Holo-3.1-4B**: [MLX card][holo31-mlx]. Documented.
- **Nemotron 3 Nano Omni**: [paper][nemo-paper], [blog][nemo-blog]†. Documented.
- **Qwen3-Omni**: [paper][nemo-paper]. Documented.
- **OpenCUA**: [card][opencua]. Documented.
- **UI-TARS-1.5-7B**: [card][uitars]. Documented.

**Open models now post closed-model OSWorld numbers, on Linux.** The OSWorld human baseline is 72.36%. Documented ([OSWorld][osworld]). The one independent run of an open model we found is Holo3-35B-A3B at 82.6 ([aggregator][benchlm]). Reported.

**macOS is harder.** MacArena reports every model doing worse on macOS than on the same tasks in Linux OSWorld. It scores OpenAI's CUA at 31.8%. Reported ([MacArena][macarena]†). EvoCUA-1.5-32B scores 27.4% on MacOSArena ([paper][evocua]†).

**Two consequences for us (Inferred):**
- None of the leading open models publishes a macOS score, so we would have to measure it ourselves.
- **No open model is both a strong computer-use agent and a native-audio model.** Holotron4 is the nearest miss: it fine-tunes an omni base to OSWorld 76.3 but does not claim audio.

**Fast grounding is cheap on a Mac.** Holo-3.1-4B at 4-bit on an M5 Max:

| Input | First token | Decode | Memory |
| --- | --- | --- | --- |
| 1280×720 screenshot | 379 ms | 166 tokens/s | 4.9 GB |
| 1920×1080 screenshot | 869 ms | — | — |

A click answer is about 14 tokens, so first-token time is the whole cost. Documented ([card][holo31-mlx]).

## Serving stacks: what exists, as of December 15, 2026

| Stack | Audio/image input to a live session | Mid-decode append | Interrupt | Speech out | Apple silicon |
| --- | --- | --- | --- | --- | --- |
| **vLLM core** | `StreamingInput` chunks extend a cumulative prompt on a sticky KV session | **No.** Chunks are queued and applied after the current step. It can discard output when new input arrives | Abort | No | No (vllm-metal is separate) |
| **vLLM-Omni `/v1/realtime`** (Qwen3-Omni) | `input_audio_buffer.append`, `input_image` items, server or semantic VAD | **No.** "`append` does not start generation"; one active response | `response.cancel` = abort + new `generate()`; client owns barge-in | Yes | Community fork only |
| **vLLM-Omni duplex** (`/v1/duplex`) | Audio appended while the model speaks; `video_frames` on each 1 s unit (MiniCPM-o only) | **Yes, MiniCPM-o 4.5** (also PersonaPlex, VoiceChat for audio) | Native for MiniCPM-o: inserts `<\|turn_eos\|><\|listen\|>`, keeps the KV | Yes | No |
| **vLLM-Omni video WS** (Qwen3-Omni) | Each frame prefilled with `max_tokens=1` into the prefix cache; a query pays only the suffix (TTFT p50 about 34 ms on 2×H20) | No; text output only | — | No | No |
| **SGLang / SGLang-Omni** | Sessions API appends to pinned KV; Omni runtime: MiniCPM-o full-duplex, Qwen3-Omni turn-based | MiniCPM-o only | Cancel, session kept | Yes | MLX backend PR not merged |
| **llama.cpp** | mtmd: Qwen2.5-Omni, Qwen3-Omni, Gemma 4 E2B/E4B audio + image; streaming audio input for Gemma 4 | **Primitives yes:** eval chunks at any `n_past`, roll back with `llama_memory_seq_rm`, save state | Ours to build | No | Yes (Metal) |
| **llama.cpp-omni** | MiniCPM-o 4.5: one audio second + one frame per `prefill` | **Yes** (1 s units) | `break`, `is_listen` | Yes | Yes |
| **mlx-lm / mlx-vlm** | Prompt cache updated in place; mlx-vlm omni models: MiniCPM-o, Gemma 3n, Phi-4-mm, Nemotron Nano Omni, Qwen3-Omni (audio bugs reported) | **Primitives yes**; trimming fails on sliding-window and SSM-hybrid caches | Ours to build | Partly | Yes |
| **Transformers** | `DynamicCache` + `cache_position`; Qwen-Omni needs `rope_deltas` tracked by hand | Primitives yes | Ours to build | Qwen-Omni, MiniCPM-o | Slow (MPS) |

Sources, by row:
- **vLLM core**: [vLLM streaming blog][vllm-stream]. Documented.
- **vLLM-Omni `/v1/realtime`**: [docs][vo-realtime]; [#6592][vo-6592]; [#7223][vo-7223]. Documented.
- **vLLM-Omni duplex**: [duplex design][vo-duplex]; [duplex API][vo-duplex-api]. Documented. Its own caveats: experimental pieces, an [open bug with unintelligible MiniCPM duplex audio][vo-7044], and a [unified duplex PR still in progress][vo-7413].
- **vLLM-Omni video WS**: [PR #5894][vo-5894]. Documented.
- **SGLang / SGLang-Omni**: [SGLang-Omni blog][sglang-omni]. Documented. The MLX backend is [PR #2130][sgl-mlx]†.
- **llama.cpp**: [multimodal docs][mtmd]; [#31965, merged Nov 9 2026][cpp-gemma-stream]. Documented. The state-API detail is Reported ([discussion][cpp-state]).
- **llama.cpp-omni**: [repo][omni-cpp]. Documented.
- **mlx-lm / mlx-vlm**: [mlx-vlm][mlxvlm]. Documented. The cache-trim caveat is [mlx-lm #980][mlx-980]†.
- **Transformers**: [KV cache docs][hf-cache]†; [Qwen3-Omni docs][hf-q3o]†. Documented.

**vLLM states the training limit outright.** "one cannot simply take an arbitrary causal model and expect it to perform well in a streaming setting … true streaming requires architecturally-causal models." Documented ([vLLM blog][vllm-stream]). The same applies to injecting frames into a Qwen3-Omni or Nemotron answer in progress. Those models were trained on turn-structured inputs, so a frame that lands mid-answer is out of distribution. Inferred.

**Research systems use the same pattern.** VideoLLM-online, StreamingVLM, ROMA and similar systems append new frame tokens to one KV cache between decode steps. They differ in eviction (attention sinks plus a short vision window, for example) and in how they learn to stay silent. Reported ([ROMA][roma]; [StreamingVLM][streamingvlm]†).

## Reported latency for self-hosted omni models

| Model / stack | Number | Hardware | Level |
| --- | --- | --- | --- |
| Qwen3-Omni first packet | 234 ms audio, 547 ms video; 728/1,517 ms at concurrency 4 | Cold start, vLLM; GPU not named | Documented† ([paper][q3o-paper]) |
| Qwen3-Omni, SGLang-Omni | 0.25 s to stop, 1.13 s to respond; 2 sessions per GPU | 1× H200 | Documented ([blog][sglang-omni]) |
| MiniCPM-o 4.5, SGLang-Omni | 1.61 s to stop, 2.59 s to respond; 8 sessions per GPU | 1× H200 | Documented ([blog][sglang-omni]) |
| MiniCPM-o 4.5, vLLM-Omni duplex | Tail audio after acknowledgement 200–440 ms (p10–p90), can exceed 1 s under load | Not stated | Documented ([docs][vo-duplex-api]) |
| MiniCPM-o 4.5, llama.cpp-omni | First audio under 650 ms; decode 12 ms/token | **M4 Max** | Documented ([repo][omni-cpp]) |
| MiniCPM-o 4.5 vs Qwen3-Omni (int4) | TTFT 0.6 s vs 1.0 s; 212 vs 148 tokens/s | Single GPU (card) | Documented ([card][mcpm-card]) |
| Nemotron 3 Nano Omni | Over 500 output tokens/s single stream; 512-frame TTFT 5.3 s | 1× B200 | Documented ([paper][nemo-paper]) |
| Moshi | 160 ms theoretical, about 200 ms practical | L4 | Documented ([repo][moshi]) |
| Qwen3-30B-A3B 4-bit (text; proxy for 3B-active MoE decode) | mlx-lm 107 tokens/s, llama.cpp 90 tokens/s | M4 Max | Reported ([paper][mac-bench]) |

## Will it run on our Macs?

| Model at 4-bit | Memory | M1 Pro 32 GB | M4 Max 128 GB |
| --- | --- | --- | --- |
| MiniCPM-o 4.5 (llama.cpp-omni Q4_K_M) | about 9 GB | Half-duplex speech is documented only for M3 or later with 16 GB+. Full-duplex is unlikely in real time (Inferred) | Yes, documented |
| Nemotron 3 Nano Omni (GGUF Q4) | about 18–20 GB (Inferred from NVFP4 20.9 GB) | Tight, slow prefill | Yes (Inferred) |
| Qwen3-Omni-30B-A3B (MLX 4-bit) | about 22 GB | Very tight | Yes, input side; no speech out on stock stacks |
| Holo4-35B-A3B / Qwen3.8-27B (4-bit) | about 16–20 GB | Tight; several seconds per step (Inferred) | Yes |
| Holo-3.1-4B, Gemma 4 E4B, LFM3-Omni-2B | about 1–5 GB | Yes | Yes |

**Why the M1 Pro is weaker (Inferred).** The M1 Pro has roughly a third of the M4 Max's memory bandwidth (200 vs 546 GB/s), and decode speed scales with bandwidth. MiniCPM-o's 12 ms/token on an M4 Max would be about 30 ms/token on the M1 Pro. A one-second duplex unit also has to fit prefill, speech tokens and waveform generation, so that leaves little room. OpenBMB's own requirement for full-duplex is an M4 Max with at least 24 GB. Documented ([card][mcpm-card]).

## Three concrete architectures for a self-hosted engine

All three keep the [session engine](../design/session-engine.md) contract: one frame per step with a text header, queued inputs, streamed command lines, freshness checks on the client. Only the engine behind `submitStep` changes.

### A. Duplex voice front + separate acting model (recommended first)

```text
mic 16 kHz + newest frame ─► MiniCPM-o 4.5 (llama.cpp-omni, 1 s units) ─► speech out, listen/speak
                                     │ intent text ("open Photos, the blue album")
                                     ▼
            frame-paced step ─► Holo4-35B-A3B or Holo-3.1-4B (mlx-vlm / llama.cpp) ─► command lines
```

- **What it gives us.** True listen-while-speaking with native audio and the screen at 448 px, on one M4 Max. First audio comes in under 650 ms (Documented). Actions come from a model trained for computer use: about 0.4–0.9 s per grounding step for the 4B on an M5 Max (Documented), and seconds per step for the 35B-A3B (Inferred).
- **What we build.**
  - A Swift client for the llama.cpp-omni HTTP loop, sending one audio second plus one frame per `prefill`.
  - A handoff prompt so MiniCPM-o emits a delegation line instead of acting itself.
  - The action loop, which already exists in our design, pointed at a local OpenAI-compatible server.
  - Echo cancellation, because the README recommends muting the mic during playback.
- **Honest limit.** The acting model does not hear audio. It gets text from the voice model, which is a cascade at the hand-off. It is still closer to Skydive than our gateway path: voice and vision are continuous on the voice side, and barge-in is model-native.

### B. Custom tick engine on one audio + vision model (most faithful)

```text
every tick (≈250–500 ms): drain queue ─► [header text + frame embeddings + audio chunk] prefill at n_past
                          ─► decode k tokens ─► stream command/speech lines ─► local TTS
on barge-in/takeover: stop decode, append "Interrupted" marker, keep KV (no replay)
on context limit: sink + sliding window over old frames (StreamingVLM-style), or snapshot/restore
```

- **Model.** Nemotron 3 Nano Omni is the best open omni model on GUI benchmarks: ScreenSpot-Pro 59.3, OSWorld 47.4, native audio, commercial license (Documented). Fall back to Qwen3-Omni's Thinker, or Gemma 4 E4B for a small causal-audio option.
- **Stack.** llama.cpp mtmd (`mtmd_helper_eval_chunks` at `n_past`, `llama_memory_seq_rm` for rollback) or mlx-vlm with a persistent prompt cache. Primitives are Documented; the loop is ours.
- **What we build.**
  - The whole session loop and a frame budget.
  - M-RoPE position bookkeeping for Qwen-family models.
  - Eviction. Nemotron is a Mamba hybrid, so prefix trimming does not work and rollback needs state snapshots (Inferred from [mlx-lm #980][mlx-980]).
  - A local TTS.
  - Ideally a **fine-tune** on interleaved "frame arrives mid-answer" data, because these models were not trained for it (Inferred from [vLLM's caveat][vllm-stream]).
- **Expected latency (Inferred).**
  - Audio chunk prefill: tens of milliseconds, by analogy with the [llama.cpp-omni][omni-cpp] figures.
  - Frame prefill: hundreds of milliseconds at 720p-class budgets, by analogy with [Holo-3.1][holo31-mlx].
  - Decode for a 3B-active MoE on an M4 Max: tens of milliseconds per token.
  - So a step of one frame plus a short command line is plausibly under 1 s on an M4 Max. It is not plausible on an M1 Pro.
- **Main risk.** The quality of a model reacting to mid-answer input is unknown until we test it, and it may be poor without fine-tuning.

### C. NVIDIA server: vLLM-Omni duplex or Qwen3-Omni realtime

- **Duplex.** MiniCPM-o 4.5 on vLLM-Omni `/v1/duplex` keeps the KV across barge-in and takes `video_frames` per 1 s unit. Documented ([duplex API][vo-duplex-api]).
- **Turn-based alternative.** Qwen3-Omni `/v1/realtime` (about 65 GB VRAM in Red Hat's LiveKit deployment, Reported, [Red Hat][redhat]). It offers OpenAI-shaped events and speech output, but it is turn-based with cancel-and-restart (Documented).
- **Fit.** Useful as a lab or team server. It does not match OpenDive's local-first Mac product, and it inherits A's or B's model limits.

## Risks

1. **Acting quality on macOS.** Every strong open computer-use number is from Linux OSWorld, and macOS benchmarks show large drops. Expect "Done without repair" to fall well below the gateway model's until we measure otherwise. Inferred.
2. **Streaming is a training property, not a server feature.** Only MiniCPM-o, the Moshi line, VoiceChat and Voxtral Realtime are trained for it. Injecting frames into other models mid-answer may confuse them. Documented caveat ([vLLM][vllm-stream]); the effect on our task is Unknown.
3. **Screen resolution in duplex mode.** MiniCPM-o sees 448×448 while in duplex. Reading a 5K desktop needs separate high-resolution steps. Documented limit; the workaround is Inferred.
4. **Interruption quality.** MiniCPM-o stopped for only about half of genuine interruptions in SGLang's test. Documented. Our client-side barge-in (silence the voice at once) must stay in place.
5. **Stack maturity.** llama.cpp-omni is a fork whose demo restarts the server after each session. Several vLLM-Omni duplex pieces are experimental, with open bugs. mlx-vlm has reported omni audio bugs. Documented.
6. **Licenses.** These are fine for commercial use: Apache-2.0 (MiniCPM-o 4.5, Gemma 4, Holo4-35B-A3B, Qwen3.8, Qwen3-Omni), MIT, and the NVIDIA Open Model Agreement. Avoid Holo4-27B (CC BY-NC), Hibiki-Zero (NC) and LLaMA-Omni2 (research-only). LFM3 has a revenue cap. Documented or Reported per row above.

## Honest comparison with the gateway path

| | Gateway (`codex/gpt-6.3-astra`, request per step) | Self-hosted (A or B) |
| --- | --- | --- |
| Native audio into the acting model | Yes, as a recorded fragment per request | A: into the voice model only. B: yes, continuously |
| New input during a generation | No; steering is rejected, so we cancel and resubmit | A: yes, per 1 s unit. B: yes, per tick, by our code |
| Reply onset (target ≤ 1 s) | At risk: seconds per step in our experiments | A: under 650 ms first audio on an M4 Max (Documented) |
| Barge-in (target ≤ 300 ms) | Client-side, already designed | Client-side plus model-native listen |
| Acting quality | Frontier model | Weaker on macOS (Inferred), and unmeasured |
| Speech out | Local TTS | A: model speech. B: local TTS |
| Cost and privacy | Per request, frames leave the Mac | Local hardware, frames stay on the Mac |
| Hardware | Any Mac | M4 Max-class for A and B; an M1 Pro only for small models |
| Engineering | Exists in our design | A: weeks. B: a research project, plus likely fine-tuning |

**Inferred.** The gateway stays the default engine for "Done without repair." Self-hosting wins on the latency guardrails and on being faithful to Skydive's media path, but not yet on getting the task right.

## Recommendation

1. **Keep the engine interface swappable** (`submitStep` and `clearAudio`, as in [Skydive's media path](skydive-media-path.md#implications-for-opendive)). Ship the gateway engine first.
2. **Run a one-week spike of architecture A on the M4 Max.** Use MiniCPM-o 4.5 through llama.cpp-omni for voice and the 1 s audio-plus-frame loop, and Holo-3.1-4B through mlx-vlm for grounding. Log the same timing events as the [session engine](../design/session-engine.md#measurement). Measure reply onset, barge-in and grounding accuracy on our scenario set.
3. **Run a two-day probe of architecture B.** A Python loop on llama.cpp or mlx-vlm with Nemotron 3 Nano Omni (or Qwen3-Omni's Thinker) appends a new frame mid-answer, and we check whether the model changes course sensibly. That answers the open question from our [real-time experiments](realtime-experiments.md) about a single generation consuming new input, on a model we control.
4. **Revisit when** any of these lands:
   - an open omni model trained for duplex with desktop-resolution vision;
   - audio support confirmed on Holotron4;
   - Qwen3-Omni incremental visual prefill on vLLM-Omni realtime ([#7223][vo-7223] deferred it).

## Primary sources

**Omni models**
- MiniCPM-o 4.5: [paper][mcpm-paper], [model card][mcpm-card], [llama.cpp-omni][omni-cpp] (OpenBMB also hosts [a copy][omni-cpp-openbmb])
- Qwen: [Qwen3-Omni paper][q3o-paper], [Qwen3-Omni card][q3o-card], [Qwen2.5-Omni paper][q25o-paper]
- NVIDIA: [Nemotron 3 Nano Omni paper][nemo-paper], [Nemotron 3 Nano Omni card][nemo-card]
- Others: [LFM3-Omni-2B][lfm3-card], [Gemma 4 E4B][gemma4], [DuplexOmni][duplexomni]

**Full-duplex speech**
- [Moshi][moshi], [MoshiVis][moshivis], [NemotronLabs VoiceChat][voicechat]

**Computer use**
- H Company: [Holo4][holo4], [Holotron4][holotron], [Holo-3.1-4B MLX][holo31-mlx]
- Others: [Qwen3.8-27B][qwen38], [OpenCUA][opencua], [UI-TARS-1.5][uitars]
- Benchmarks: [OSWorld][osworld]

**Serving**
- vLLM: [streaming input][vllm-stream], [vLLM-Omni realtime][vo-realtime], [duplex design][vo-duplex], [duplex API][vo-duplex-api], [PR #5894][vo-5894], [RFC #6592][vo-6592], [RFC #7223][vo-7223]
- Others: [SGLang-Omni][sglang-omni], [llama.cpp multimodal][mtmd], [llama.cpp #31965][cpp-gemma-stream], [mlx-vlm][mlxvlm]

**Not used in the recommendation** (turn-based, no vision, or restrictive licenses):
- Step-Audio 2 ([paper](https://arxiv.org/abs/2507.16632))
- VITA-1.0 duplex with two model instances ([paper](https://arxiv.org/html/2408.05211))
- VITA-Audio ([paper](https://arxiv.org/html/2505.03739))
- LLaMA-Omni2 ([card](https://huggingface.co/ICTNLP/LLaMA-Omni2-7B))
- Ola ([paper](https://arxiv.org/pdf/2502.04328))
- Freeze-Omni ([paper](https://arxiv.org/pdf/2411.00774))
- Mini-Omni2 ([paper](https://arxiv.org/html/2410.11190v3))
- InternVL3.5 ([blog](https://internvl.github.io/blog/2025-08-26-InternVL-3.5/))
- GLM-4-Voice ([repo](https://github.com/zai-org/GLM-4-Voice))
- Voxtral Realtime, ASR only ([card][voxtral-rt])

[mcpm-paper]: https://arxiv.org/html/2604.27393
[mcpm-card]: https://huggingface.co/openbmb/MiniCPM-o-4_5
[omni-cpp]: https://github.com/tc-mb/llama.cpp-omni
[omni-cpp-openbmb]: https://github.com/OpenBMB/llama.cpp-omni
[q3o-paper]: https://arxiv.org/pdf/2509.17765
[q3o-card]: https://huggingface.co/Qwen/Qwen3-Omni-30B-A3B-Instruct
[q25o-paper]: https://arxiv.org/pdf/2503.20215
[q35-paper]: https://arxiv.org/pdf/2604.15804
[q35-closed]: https://www.aipotluck.org/product/qwen-omni
[qwen-ms]: https://www.alibabacloud.com/help/en/model-studio/newly-released-models
[clef]: https://huggingface.co/Cloudflare/clef-omni
[nemo-paper]: https://arxiv.org/html/2604.24954v2
[nemo-card]: https://huggingface.co/nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16
[nemo-blog]: https://huggingface.co/blog/nvidia/nemotron-3-nano-omni-multimodal-intelligence
[nemo-asr]: https://huggingface.co/blog/nvidia/nemotron-speech-asr-scaling-voice-agents
[lfm3-card]: https://huggingface.co/LiquidAI/LFM3-Omni-2B
[lfm3-blog]: https://www.liquid.ai/blog/lfm3
[gemma4]: https://huggingface.co/google/gemma-4-E4B-it
[phi4]: https://huggingface.co/microsoft/Phi-4-multimodal-instruct
[baichuan]: https://arxiv.org/pdf/2501.15368
[muse]: https://huggingface.co/meta-models/Muse-Spark-Open-816B-A42B
[duplexomni]: https://github.com/MuyeHuang/DuplexOmni
[moshi]: https://github.com/kyutai-labs/moshi
[moshivis]: https://arxiv.org/html/2503.15633v1
[voicechat]: https://huggingface.co/nvidia/NVIDIA-NemotronLabs-VoiceChat-11B
[voicechat-paper]: https://arxiv.org/pdf/2609.21967
[voxtral-rt]: https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602
[holo4]: https://hcompany.ai/newsroom/holo4
[holo4-27]: https://huggingface.co/Hcompany/Holo4-27B
[holotron]: https://huggingface.co/Hcompany/Holotron4-30B-A3B
[holo31-mlx]: https://huggingface.co/mlx-community/Holo-3.1-4B-4bit
[qwen38]: https://huggingface.co/Qwen/Qwen3.8-27B
[uimate]: https://huggingface.co/tencent/UI-Mate-27B
[opencua]: https://huggingface.co/xlangai/OpenCUA-32B
[uitars]: https://huggingface.co/ByteDance-Seed/UI-TARS-1.5-7B
[osworld]: http://osworld-v1.xlang.ai/
[benchlm]: https://benchlm.ai/benchmarks/osworld-verified
[macarena]: https://arxiv.org/pdf/2606.06560
[evocua]: https://arxiv.org/html/2607.09773
[vllm-stream]: https://github.com/vllm-project/vllm-project.github.io/blob/main/_posts/2026-01-31-streaming-realtime.md
[vo-realtime]: https://docs.vllm.ai/projects/vllm-omni/en/latest/serving/realtime_openai_duplex_api/
[vo-duplex]: https://docs.vllm.ai/projects/vllm-omni/en/latest/design/fullduplex/
[vo-duplex-api]: https://docs.vllm.ai/projects/vllm-omni/en/latest/serving/realtime_duplex_api/
[vo-5894]: https://github.com/vllm-project/vllm-omni/pull/5894
[vo-6592]: https://github.com/vllm-project/vllm-omni/issues/6592
[vo-7223]: https://github.com/vllm-project/vllm-omni/issues/7223
[vo-7044]: https://github.com/vllm-project/vllm-omni/issues/7044
[vo-7413]: https://github.com/vllm-project/vllm-omni/pull/7413
[sglang-omni]: https://www.sglang.io/blog/omni-interactive-runtime
[sgl-mlx]: https://github.com/sgl-project/sglang-omni/pull/2130
[mtmd]: https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md
[cpp-gemma-stream]: https://github.com/ggml-org/llama.cpp/pull/31965
[cpp-state]: https://github.com/ggml-org/llama.cpp/discussions/13606
[mlxvlm]: https://github.com/Blaizzy/mlx-vlm
[mlx-980]: https://github.com/ml-explore/mlx-lm/issues/980
[hf-cache]: https://huggingface.co/docs/transformers/main/en/kv_cache
[hf-q3o]: https://huggingface.co/docs/transformers/main/en/model_doc/qwen3_omni_moe
[roma]: https://arxiv.org/html/2601.10323v1
[streamingvlm]: https://huggingface.co/papers/2510.09608
[redhat]: https://next.redhat.com/2026/12/10/real-time-voice-agents-powered-by-self-managed-inference-with-vllm-omni/
[mac-bench]: https://arxiv.org/pdf/2601.19139
