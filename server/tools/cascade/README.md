# 级联后端（路线 B）：部署和运行清单

设计见 [docs/plan/route-b-cascade.md](../../../docs/plan/route-b-cascade.md)。本文只讲怎么在一台 96 GB 显卡上把三个模型服务和 `sd_server --backend cascade` 跑起来，以及怎么跑闭环冒烟。**以下命令都还没在显卡上跑过**；标"官方"的出自模型卡、SGLang 文档或 SGLive 示例，标"估算"的是我们的推断，上机后要以日志为准改。

## 一、三个服务和端口

| 服务 | 模型 | 端口 | 接口 | 进程 |
| --- | --- | --- | --- | --- |
| 执行模型和文字裁判 | Qwen3.8-27B-FP8，关思考 | 30000 | `POST /v1/chat/completions`（流式） | SGLang |
| 语音识别 | Qwen3-ASR-1.7B | 30001 | `POST /v1/audio/transcriptions`（multipart：`file`、`model`、可选 `language`、`prompt`） | SGLang-Omni（`sgl-omni serve`）；也可用 vLLM |
| 定位（可选） | Holo-3.1-4B | 8091 | `POST /locate?target=…`（PNG） | 本仓库 `sd_server.grounding.serve`，Transformers 5 环境 |
| sd 端点 | — | 8080 | `POST /realtime/sd` | `python -m sd_server --backend cascade` |

## 二、显存分配（估算）

| 部分 | 依据 | 估算 |
| --- | --- | --- |
| Qwen3-ASR-1.7B 权重 | Hugging Face 计 23.5 亿参数，bf16 约 4.7 GB（调研文档） | 静态池给 0.10 × 96 ≈ 9.6 GB（权重加 KV），估算 |
| Holo-3.1-4B | 我们的实测：bf16 8.5 GB（MiniCPM-o 第五步） | 加推理时激活约 10 GB，估算 |
| Qwen3.8-27B-FP8 权重 | SGLang cookbook：约 28.5 GB | — |
| Qwen3.8-27B KV 和线性注意力状态 | cookbook：fp8 KV 每令牌 32.8 KB；每个请求的 GDN 状态槽 bf16 78.4 MB | 每路会话 1.6 万令牌约 0.5 GB KV；给静态池约 50 GB，KV 和状态约 21 GB，估算 |
| 运行时开销（CUDA graph、激活、各进程上下文） | — | 每个进程 2–5 GB，估算 |
| 合计 | | 约 9.6 + 10 + 50 + 6 ≈ 76 GB，余约 20 GB，估算 |

**启动顺序很重要。** SGLang 的 `--mem-fraction-static` 按"启动时可用显存减去总显存 ×（1 − 比例）"算静态池（SGLive 在 H200 上先起前台和识别占 39 GB，再起 Qwen3.8-27B 用 0.88，整卡到 134 GB，和这个算法对得上；我们的推断）。所以：
1. 先在空卡上起识别（比例 0.10，得约 9.6 GB）；
2. 再起定位；
3. 最后起 Qwen3.8-27B，比例按 `1 − (可用显存 − 想要的静态池) / 96` 算。可用约 74 GB、想要 50 GB 时是 0.75。

起完看日志里 `KV Cache is allocated. #tokens` 一行和 `nvidia-smi`，按实际再调。

## 三、命令

### 1. 语音识别（先起）

```
pip install "sglang-omni"        # 版本按 SGLang-Omni 文档
sgl-omni serve --model-path Qwen/Qwen3-ASR-1.7B --model-name Qwen/Qwen3-ASR-1.7B \
  --host 127.0.0.1 --port 30001 --mem-fraction-static 0.10
curl -s http://127.0.0.1:30001/v1/audio/transcriptions -F model=Qwen/Qwen3-ASR-1.7B -F file=@test.wav -F response_format=json
```

- 命令形式出自 SGLang-Omni 的 Qwen3-ASR cookbook 和 SGLive 的 `serve_models.sh`（官方）；比例 0.10 是估算（SGLive 在一张 4090D 上用 0.25）。
- 备选：`vllm serve Qwen/Qwen3-ASR-1.7B --port 30001 --gpu-memory-utilization 0.10`（模型卡说 vLLM 支持 OpenAI 转写接口，需要 nightly 和 `vllm[audio]`；官方）。
- 不指定语言时自动识别；要锁定就给 sd_server 加 `--asr-language English` 或 `Chinese`。

### 2. 定位（可选，第二个起）

```
# Transformers 5 环境（见 server/README.md 的 Grounding 一节）
python -m sd_server.grounding.serve holo /models/Holo-3.1-4B --port 8091
```

### 3. 执行模型（最后起）

```
pip install "sglang[all]"        # 版本按 SGLang 文档，需支持 Qwen3.8 和 sm_120
python -m sglang.launch_server --model-path Qwen/Qwen3.8-27B-FP8 --served-model-name qwen3.8 \
  --host 127.0.0.1 --port 30000 --mem-fraction-static 0.75 --context-length 32768 \
  --attention-backend flashinfer --kv-cache-dtype fp8_e4m3 --reasoning-parser qwen3 \
  --chunked-prefill-size 2048 --mamba-ssm-dtype bfloat16
```

- `--attention-backend flashinfer`、`--kv-cache-dtype fp8_e4m3`、`--reasoning-parser qwen3`、`--chunked-prefill-size 2048`、`--mamba-ssm-dtype` 出自 SGLang 的 Qwen3.8-27B cookbook 对 RTX PRO 6000（sm_120）的说明（官方）；cookbook 页面的完整命令在交互面板里，这里是按它列出的参数拼的。
- `--mem-fraction-static 0.75`、`--context-length 32768` 是估算。一步的输入约是系统提示、8 轮文字历史和一张约 1,000 令牌的图，远小于 3.2 万。
- 关思考：每个请求带 `"chat_template_kwargs": {"enable_thinking": false}`（模型卡、SGLive 执行端都是这么写的；官方）。sd_server 默认就带，`--chat-extra` 可以换成别的 JSON。
- 多步预测投机解码（MTP）可选，cookbook 给的是 `--speculative-algorithm EAGLE --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tokens 4`；会多占显存，先不开，单独测它对首个令牌和每步延迟的影响。
- 自检：

```
curl -sN http://127.0.0.1:30000/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"qwen3.8","stream":true,"max_tokens":32,"temperature":0,"chat_template_kwargs":{"enable_thinking":false},"messages":[{"role":"user","content":"Answer with the single line: click 500,500"}]}'
```

输出里不应出现 `<think>` 或 `reasoning_content` 里的长段文字；如果出现，说明关思考没生效，执行端会跳过 `<think>…</think>`，但延迟会大很多。

### 4. sd_server

```
cd server
.venv/bin/python -m sd_server --port 8080 --token local --backend cascade --unit-seconds 0.25 --turn-seconds 0.25 \
  --chat-url http://127.0.0.1:30000/v1 --chat-model qwen3.8 \
  --asr-url http://127.0.0.1:30001/v1 --asr-model Qwen/Qwen3-ASR-1.7B
# 让执行模型写描述、由 Holo 定位：再加 --grounder-url http://127.0.0.1:8091
# 其他开关：--judge text|audio|off  --reflex on|off  --reflex-rules FILE  --exec-lines 4  --turn-patience 2.5|off  --chat-extra JSON
# 屏幕词（识别上下文加读音纠错）：--screen-words ocr，需要 pip install ".[screen-words]"
```

`--unit-seconds 0.25` 必须给（默认 1.0）。`--judge audio` 要一个能听音频的模型（`--judge-url`、`--judge-model`，比如 Qwen3-Omni），96 GB 方案里没有它。

## 四、闭环冒烟（S2）

需要 `server/tools/closed_loop` 的桌面依赖：Xvfb、openbox、xdotool、wmctrl、mousepad、Chromium（`CL_CHROME`），以及用 Piper 生成的语音（`python -m closed_loop.tts VOICES CLIPS`，在装了 `piper-tts` 的环境里）。`cascade.worker` 就是 `closed_loop.worker` 换了后端和系统提示，其他参数照传。

```
cd server
export PYTHONPATH=tools:src
python -u -m cascade.worker --workers 3 --display-base 100 --cond cascade --out OUT/cascade --clips CLIPS \
  --tasks headline --reps 1 --turn-seconds 0.25 \
  --chat-url http://127.0.0.1:30000/v1 --chat-model qwen3.8 --asr-url http://127.0.0.1:30001/v1
python -m closed_loop.report OUT/cascade
```

- 冒烟先 `--reps 1`；bench 分支的 S2 任务集合入后把 `--tasks headline` 换成 `--tasks s2`。
- 对照组：同一台卡上 `--reflex off`、`--judge off`、`--exec-lines 1` 各跑一组。
- 闭环里没有接定位器，所以这里只测网格坐标的写法。

**延迟分解。** 每个回合的 `model_calls` 里是级联的步骤记录（`kind: "step"`），`times` 是各阶段的墙钟时间，和回合的 `speech_end`（客户端语音真正结束的时刻）同一个时钟：

| 阶段 | 含义 |
| --- | --- |
| `speech_end` | 服务端最后一个有声单元的结束时刻（比真实说完晚 0–0.25 秒） |
| `started` | 静音确认：静音够 0.25 秒，开始起草 |
| `transcribed` | 识别完成；`asr_ms` 是识别耗时，`asr_reused` 表示提交时复用了起草时的结果 |
| `judged` | 裁判答完；`judge_ms`，`judge: "rule"` 表示反射层或空识别直接判完整 |
| `exec_started`、`first_token`、`first_line` | 执行模型请求发出、首个令牌、首行合法指令 |
| `committed`、`released` | 门控放行、第一行交给引擎（引擎随即发给客户端，要定位的再等定位器） |
| `cancel_requested`、`ended` | 取消请求的时刻和步骤线程真正结束的时刻，差就是取消延迟 |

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
