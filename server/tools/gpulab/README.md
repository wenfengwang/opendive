# 在 opendive-gpu-4 上起模型服务

这里的脚本在 GPU 机器上运行，把成绩单要用的模型服务起在本机端口上。上一轮（gpu-lab）和第一轮成绩单评测（eval1，见 `docs/plan/eval1.md`）都用这套。

## 机器和目录

- 机器：`opendive-gpu-4`（staging 项目 `paddock-staging-261123`，`europe-west4-a`，g4-standard-48：48 核、176 GB 内存、一张 96 GB RTX PRO 6000 Blackwell）。每条 gcloud 命令都显式带 `--project paddock-staging-261123`，不改 gcloud 默认配置。用完立刻停机，确认状态是 `TERMINATED`。
- 环境保留在机器上，停机不丢：
  - `/home/user/work/gpulab/`：SGLang-Omni 0.3.0 的虚拟环境（带 SGLang 1.0.0）、`cuda13/`（见下）、`models/`（Qwen3.8-27B-FP8、Qwen3-ASR-1.7B、Holo-3.1-4B）、`logs/`。
  - `/home/user/work/trackD/`：vLLM 0.35.0 的虚拟环境 `venv_v` 和 Qwen3-Omni-30B-A3B-Instruct 权重。
  - `/home/user/work/trackH/`：闭环测试台用的 Python 环境 `venv`（aiortc、mss 等）和 Chromium（`pw/chromium-1255/chrome-linux64/chrome`，给 `CL_CHROME`）。桌面软件（Xvfb、openbox、xdotool、mousepad、pcmanfm、wmctrl）已经用 apt 装好。
- 首次准备（已经做过，一般不用再跑）：`setup_remote.sh`（建虚拟环境、下载固定版本的权重），然后 `make_cuda_home.sh`。

## 起服务

把这个目录拷到机器上的 `/home/user/work/gpulab/scripts/`（或任意目录；`common.sh` 用 `G=/home/user/work/gpulab`）。每个 `serve_*.sh` 在后台起一个服务，等到 `/v1/models` 能访问才返回，并打印显存；日志和进程号在 `$G/logs/NAME.log`、`NAME.pid`。

| 脚本 | 模型 | 端口 | 接口 | 显存比例参数 |
| --- | --- | --- | --- | --- |
| `serve_asr.sh` | Qwen3-ASR-1.7B（SGLang-Omni） | 28902 | `/v1/audio/transcriptions`、`/v1/realtime` | `FRAC`，默认 0.08 |
| `serve_qwen38.sh` | Qwen3.8-27B-FP8（SGLang） | 28903 | `/v1/chat/completions`，模型名 `qwen38` | `FRAC`，默认 0.55 |
| `serve_holo.sh` | Holo-3.1-4B（SGLang） | 28904 | `/v1/chat/completions`，模型名 `holo` | `FRAC`，默认 0.40 |
| `serve_qwen3omni.sh` | Qwen3-Omni-30B-A3B-Instruct（vLLM，bf16） | 28905 | `/v1/chat/completions`，模型名 `qwen3omni` | 末尾追加 `--gpu-memory-utilization X` 覆盖默认 0.90 |

额外参数原样传给服务，例如 Qwen3.8 开多步预测投机解码（MTP）：

```
FRAC=0.6 bash serve_qwen38.sh --speculative-algorithm EAGLE --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tokens 4
```

`stop_all.sh` 停掉所有服务并打印剩余显存。

### 常用组合

| 用途 | 顺序和参数 | 实测显存 |
| --- | --- | --- |
| Qwen3-Omni 单独（回合式默认后端） | `serve_qwen3omni.sh`（0.90） | 约 87 GB |
| 识别 + Qwen3-Omni（级联用 Qwen3-Omni 当执行器，也可同时跑默认后端） | `FRAC=0.08 serve_asr.sh`，再 `serve_qwen3omni.sh --gpu-memory-utilization 0.80` | 见 eval1.md |
| 识别 + Qwen3.8（MTP）（级联默认组合） | `FRAC=0.08 serve_asr.sh`，再 `FRAC=0.6 serve_qwen38.sh` 加上面的 MTP 参数 | 见 eval1.md |
| 识别 + Qwen3.8 + Holo（组合一） | `serve_asr.sh`（0.08）、`serve_qwen38.sh`（0.55）、`serve_holo.sh`（0.40） | 约 78 GB |

## 已知的坑

- **显存比例的含义不同。** SGLang 1.0 的 `--mem-fraction-static` 按"启动时空闲显存"算，所以启动顺序和比例要一起算：先起小的（识别），后起大的。vLLM 的 `--gpu-memory-utilization` 是占整卡的比例，而且启动时要求空闲显存不少于这个量；所以和识别同卡时 Qwen3-Omni 要降到 0.80 左右，并且要在识别之后起（反过来，识别按空闲显存的比例只分到一两 GB，装不下权重）。
- **CUDA 编译器要固定。** pip 装的 CUDA 编译器要固定到 13.0.88，否则 SGLang 的即时编译报版本不一致；`make_cuda_home.sh` 用软链接拼出 `CUDA_HOME`（pip 的工具包没有 `lib64/libcudart.so`）。
- **Holo 要显式 `--dtype bfloat16`。**
- **MTP 要更多状态显存。** 开 MTP 后同样比例下 KV 令牌数变少，比例要调高一点。
- **冷启动慢。** 停机再开后第一次读权重是冷盘，Qwen3-Omni 约 11 秒一个分片（15 个分片），识别约 80 秒；第二次起就快很多。
- **关思考。** Qwen3.8 每个请求带 `chat_template_kwargs: {"enable_thinking": false}`；`--reasoning-parser qwen3` 会把思考文字放到 `reasoning_content`。
- **从本机经 `gcloud compute ssh` 起后台任务**要用 `nohup … > LOG 2>&1 < /dev/null &`，否则 ssh 会一直挂着等输出。
- **闭环测试台的环境变量**：`CL_CHROME` 指向 trackH 的 Chromium，`PYTHONPATH=server/tools:server/src`，用 trackH 的 `venv`。代码拷到机器上没有 git 时，用 `SD_VERSION=<提交号>` 给 `bench.run_scorecard` 记版本。
