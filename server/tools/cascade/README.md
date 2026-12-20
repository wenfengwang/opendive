# Historical cascade baseline: model servers and closed-loop retesting

See [docs/plan/route-b-cascade.md](../../../docs/plan/route-b-cascade.md) for the design. `cascade.worker` runs this historical baseline in closed-loop experiments. It is not part of the [native user-facing service](../../README.md). This guide covers only how to run the three model servers on a single 96 GB GPU and how to run a closed-loop smoke test. **None of the commands below have been run on a GPU yet.** Items marked “official” come from model cards, SGLang documentation or SGLive examples. Items marked “estimate” are our inferences; adjust them based on the logs once you run on hardware.

## 1. Services and ports

| Service | Model | Port | API | Process |
| --- | --- | --- | --- | --- |
| Executor and text judge | Qwen3.8-27B-FP8, thinking disabled | 30000 | `POST /v1/chat/completions` (streaming) | SGLang |
| Speech recognition | Qwen3-ASR-1.7B | 30001 | `POST /v1/audio/transcriptions` (multipart: `file`, `model`, optional `language` and `prompt`) | SGLang-Omni (`sgl-omni serve`); vLLM is also an option |
| Grounding (optional) | Holo-3.1-4B | 8091 | `POST /locate?target=…` (PNG) | This repository's `sd_server.grounding.serve` in a Transformers 5 environment |

## 2. GPU memory allocation (estimates)

| Component | Basis | Estimate |
| --- | --- | --- |
| Qwen3-ASR-1.7B weights | Hugging Face counts 2.35 billion parameters, about 4.7 GB in bf16 (research notes) | Static pool of 0.10 × 96 ≈ 9.6 GB (weights plus KV), estimate |
| Holo-3.1-4B | Our measurement: 8.5 GB in bf16 (MiniCPM-o step 5) | About 10 GB including inference activations, estimate |
| Qwen3.8-27B-FP8 weights | SGLang cookbook: about 28.5 GB | — |
| Qwen3.8-27B KV and linear attention state | Cookbook: 32.8 KB per token for fp8 KV; 78.4 MB per request for a bf16 GDN state slot | About 0.5 GB of KV for 16,000 tokens per session; about 50 GB for the static pool, of which about 21 GB is for KV and state, estimate |
| Runtime overhead (CUDA graphs, activations, per-process contexts) | — | 2–5 GB per process, estimate |
| Total | | About 9.6 + 10 + 50 + 6 ≈ 76 GB, leaving about 20 GB free, estimate |

**Startup order matters.** We infer that SGLang's `--mem-fraction-static` sets the static pool to “free GPU memory at startup minus total GPU memory × (1 − fraction).” This fits SGLive's H200 setup: the front end and ASR started first and occupied 39 GB, then Qwen3.8-27B started with 0.88, bringing total usage to 134 GB. On that basis:

1. Start ASR first on an empty GPU (fraction 0.10, about 9.6 GB).
2. Start the grounding service next.
3. Start Qwen3.8-27B last. Calculate the fraction as `1 − (free GPU memory − desired static pool) / 96`. With about 74 GB free and a target of 50 GB, the fraction is 0.75.

After startup, check the `KV Cache is allocated. #tokens` line in the logs and `nvidia-smi`, then adjust based on the actual numbers.

## 3. Commands

### 1. Speech recognition (start first)

```
pip install "sglang-omni"        # Use the version in the SGLang-Omni docs
sgl-omni serve --model-path Qwen/Qwen3-ASR-1.7B --model-name Qwen/Qwen3-ASR-1.7B \
  --host 127.0.0.1 --port 30001 --mem-fraction-static 0.10
curl -s http://127.0.0.1:30001/v1/audio/transcriptions -F model=Qwen/Qwen3-ASR-1.7B -F file=@test.wav -F response_format=json
```

- The command syntax comes from SGLang-Omni's Qwen3-ASR cookbook and SGLive's `serve_models.sh` (official). The fraction 0.10 is an estimate (SGLive uses 0.25 on a single 4090D).
- Alternative: `vllm serve Qwen/Qwen3-ASR-1.7B --port 30001 --gpu-memory-utilization 0.10` (the model card says vLLM supports the OpenAI transcription API and requires a nightly build and `vllm[audio]`; official).
- The language is detected automatically if omitted. To fix the language, pass `--asr-language English` or `Chinese` to `cascade.worker`.

### 2. Grounding (optional, start second)

```
# Transformers 5 environment; needed only to test the grounding model in isolation
python -m sd_server.grounding.serve holo /models/Holo-3.1-4B --port 8091
```

### 3. Executor (start last)

```
pip install "sglang[all]"        # Use a version from the SGLang docs that supports Qwen3.8 and sm_120
python -m sglang.launch_server --model-path Qwen/Qwen3.8-27B-FP8 --served-model-name qwen3.8 \
  --host 127.0.0.1 --port 30000 --mem-fraction-static 0.75 --context-length 32768 \
  --attention-backend flashinfer --kv-cache-dtype fp8_e4m3 --reasoning-parser qwen3 \
  --chunked-prefill-size 2048 --mamba-ssm-dtype bfloat16
```

- `--attention-backend flashinfer`, `--kv-cache-dtype fp8_e4m3`, `--reasoning-parser qwen3`, `--chunked-prefill-size 2048` and `--mamba-ssm-dtype` come from the RTX PRO 6000 (sm_120) instructions in SGLang's Qwen3.8-27B cookbook (official). The full command on the cookbook page is in an interactive panel; we assembled this one from the listed arguments.
- `--mem-fraction-static 0.75` and `--context-length 32768` are estimates. A step's input consists of roughly a system prompt, 8 turns of text history and an image of about 1,000 tokens, well below 32,000 tokens.
- Disable thinking by including `"chat_template_kwargs": {"enable_thinking": false}` in each request (as in both the model card and the SGLive executor; official). The cascade baseline includes it by default. Use `--chat-extra` on `cascade.worker` to supply different JSON.
- Speculative decoding with multi-token prediction (MTP) is optional. The cookbook gives `--speculative-algorithm EAGLE --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tokens 4`. It consumes more GPU memory. Leave it off initially and measure its effect on time to first token and per-step latency separately.
- Self-check:

```
curl -sN http://127.0.0.1:30000/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"qwen3.8","stream":true,"max_tokens":32,"temperature":0,"chat_template_kwargs":{"enable_thinking":false},"messages":[{"role":"user","content":"Answer with the single line: click 500,500"}]}'
```

The output should contain neither `<think>` nor long passages in `reasoning_content`. If either appears, thinking is still enabled. The executor skips `<think>…</think>`, but latency will be much higher.

## 4. Closed-loop smoke test (S2)

You need the desktop dependencies for `server/tools/closed_loop`: Xvfb, openbox, xdotool, wmctrl, mousepad and Chromium (`CL_CHROME`), plus speech generated with Piper (`python -m closed_loop.tts VOICES CLIPS` in an environment with `piper-tts`). `cascade.worker` is `closed_loop.worker` with a different backend and system prompt. Other arguments pass through unchanged.

```
cd server
export PYTHONPATH=tools:src
python -u -m cascade.worker --workers 3 --display-base 100 --cond cascade --out OUT/cascade --clips CLIPS \
  --tasks headline --reps 1 --turn-seconds 0.25 \
  --chat-url http://127.0.0.1:30000/v1 --chat-model qwen3.8 --asr-url http://127.0.0.1:30001/v1
python -m closed_loop.report OUT/cascade
```

- Start with `--reps 1` for the smoke test. Once the S2 task set from the bench branch is merged, replace `--tasks headline` with `--tasks s2`.
- Controls: run one group each with `--reflex off`, `--judge off` and `--exec-lines 1` on the same GPU.
- The closed loop does not connect to a grounding service, so this tests only grid-coordinate commands.

**Latency breakdown.** Each turn's `model_calls` contains cascade step records (`kind: "step"`). Their `times` fields are wall-clock timestamps for each stage, on the same clock as the turn's `speech_end` (when the client actually finished speaking):

| Stage | Meaning |
| --- | --- |
| `speech_end` | End of the server's last unit containing speech (0–0.25 seconds after the actual end of speech). |
| `started` | Silence confirmed: 0.25 seconds of silence have elapsed and drafting begins. |
| `transcribed` | ASR completed. `asr_ms` is the ASR duration. `asr_reused` indicates that the draft transcription was reused at commit time. |
| `judged` | The judge finished answering. `judge_ms` records the duration. `judge: "rule"` means the reflex layer or an empty transcription led to an immediate judgment of completeness. |
| `exec_started`, `first_token`, `first_line` | Executor request sent, first token, first valid command line. |
| `committed`, `released` | Gate opened, first line handed to the engine (which immediately sends it to the client unless it needs to wait for grounding). |
| `cancel_requested`, `ended` | When cancellation was requested and when the step thread actually ended. The difference is cancellation latency. |

```
python3 -I -c '
import json, sys, statistics
rows = [json.loads(l) for f in sys.argv[1:] for l in open(f)]
gaps = {}
for r in rows:
    for s in r["model_calls"]:
        t = s.get("times", {})
        for a, b in [("speech_end", "started"), ("started", "transcribed"), ("transcribed", "first_token"), ("first_token", "first_line"), ("first_line", "released")]:
            if a in t and b in t:
                gaps.setdefault(f"{a}->{b}", []).append(1000 * (t[b] - t[a]))
        if "released" in t:
            gaps.setdefault("client speech end->released", []).append(1000 * (t["released"] - r["speech_end"]))
for k, v in gaps.items():
    print(f"{k:32s} n={len(v):4d} p50={statistics.median(v):7.0f} ms")
' OUT/cascade/episodes_*.jsonl
```
