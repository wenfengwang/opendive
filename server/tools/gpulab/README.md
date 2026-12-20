# Starting model servers on a GPU machine

These scripts run on the GPU machine and start the model servers the scorecard needs on local ports. Both the previous round (gpu-lab) and the first scorecard evaluation (eval1; see `docs/plan/eval1.md`) used this setup.

## Machine and directories

- Tested on `g4-standard-48` (48 cores, 176 GB RAM, one 96 GB RTX PRO 6000 Blackwell). When managing the machine on Google Cloud, first specify your own project with `export OPENDIVE_PROJECT='<project ID>'`. Explicitly pass `--project "$OPENDIVE_PROJECT"` to every gcloud command. Do not change the default gcloud configuration. Stop the machine as soon as you are done and confirm its status is `TERMINATED`.
- Keep the following environments on persistent disk so they survive shutdown:
  - `/home/user/work/gpulab/`: a virtual environment for SGLang-Omni 0.3.0 (with SGLang 1.0.0), `cuda13/` (see below), `models/` (Qwen3.8-27B-FP8, Qwen3-ASR-1.7B, Holo-3.1-4B) and `logs/`.
  - `/home/user/work/trackD/`: the `venv_v` virtual environment for vLLM 0.35.0 and the Qwen3-Omni-30B-A3B-Instruct weights.
  - `/home/user/work/trackH/`: the `venv` Python environment for the closed-loop test bench (aiortc, mss, etc.) and Chromium (`pw/chromium-1255/chrome-linux64/chrome`, for `CL_CHROME`). Install the desktop software (Xvfb, openbox, xdotool, mousepad, pcmanfm, wmctrl) with apt.
- Initial setup: run `setup_remote.sh` (creates virtual environments and downloads pinned weights), then `make_cuda_home.sh`.

## Starting the servers

Copy this directory to `/home/user/work/gpulab/scripts/` on the machine, or to any other directory (`common.sh` sets `G=/home/user/work/gpulab`). Each `serve_*.sh` starts a server in the background, waits until `/v1/models` is reachable before returning, and prints GPU memory usage. Logs and process IDs are in `$G/logs/NAME.log` and `NAME.pid`.

| Script | Model | Port | API | GPU memory fraction |
| --- | --- | --- | --- | --- |
| `serve_asr.sh` | Qwen3-ASR-1.7B (SGLang-Omni) | 28902 | `/v1/audio/transcriptions`, `/v1/realtime` | `FRAC`, default 0.08 |
| `serve_qwen38.sh` | Qwen3.8-27B-FP8 (SGLang) | 28903 | `/v1/chat/completions`, model name `qwen38` | `FRAC`, default 0.55 |
| `serve_holo.sh` | Holo-3.1-4B (SGLang) | 28904 | `/v1/chat/completions`, model name `holo` | `FRAC`, default 0.40 |
| `serve_qwen3omni.sh` | Qwen3-Omni-30B-A3B-Instruct (vLLM, bf16) | 28905 | `/v1/chat/completions`, model name `qwen3omni` | Append `--gpu-memory-utilization X` to override the default of 0.90. |

Extra arguments pass through to the server unchanged. For example, to enable speculative decoding with multi-token prediction (MTP) on Qwen3.8:

```
FRAC=0.6 bash serve_qwen38.sh --speculative-algorithm EAGLE --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tokens 4
```

`stop_all.sh` stops all servers and prints the remaining free GPU memory.

### Common combinations

| Use case | Startup order and arguments | Measured GPU memory |
| --- | --- | --- |
| Qwen3-Omni alone (default turn-based backend) | `serve_qwen3omni.sh` (0.90) | About 87 GB |
| ASR + Qwen3-Omni (Qwen3-Omni as the cascade executor; can also run the default backend concurrently) | `FRAC=0.08 serve_asr.sh`, then `serve_qwen3omni.sh --gpu-memory-utilization 0.80` | See eval1.md |
| ASR + Qwen3.8 (MTP) (default cascade combination) | `FRAC=0.08 serve_asr.sh`, then `FRAC=0.6 serve_qwen38.sh` with the MTP arguments above | See eval1.md |
| ASR + Qwen3.8 + Holo (combination 1) | `serve_asr.sh` (0.08), `serve_qwen38.sh` (0.55), `serve_holo.sh` (0.40) | About 78 GB |

## Known pitfalls

- **Memory fractions mean different things.** SGLang 1.0 calculates `--mem-fraction-static` as a fraction of free GPU memory at startup. Plan the order and fractions together: start the small server (ASR) before the large one. vLLM's `--gpu-memory-utilization` is a fraction of total GPU memory and requires at least that much free memory at startup. When sharing a GPU with ASR, lower Qwen3-Omni's fraction to about 0.80 and start it after ASR. In reverse order, ASR gets only one or two GB from the remaining free memory, too little for the weights.
- **Pin the CUDA compiler.** Pin the compiler installed via pip to 13.0.88 or SGLang's JIT compilation will report a version mismatch. `make_cuda_home.sh` assembles `CUDA_HOME` with symlinks because the pip toolkit lacks `lib64/libcudart.so`.
- **Holo requires an explicit `--dtype bfloat16`.**
- **MTP needs more memory for state.** Enabling MTP leaves room for fewer KV tokens at the same fraction. Raise the fraction slightly.
- **Cold starts are slow.** The first read of the weights after stopping and restarting the machine hits a cold disk. Qwen3-Omni takes about 11 seconds per shard (15 shards), and ASR takes about 80 seconds. The second start is much faster.
- **Disable thinking.** Include `chat_template_kwargs: {"enable_thinking": false}` in each Qwen3.8 request. `--reasoning-parser qwen3` puts reasoning text in `reasoning_content`.
- **When starting a background job from your local machine over `gcloud compute ssh`,** use `nohup … > LOG 2>&1 < /dev/null &` or ssh will keep waiting for output.
- **Closed-loop test bench environment:** point `CL_CHROME` at the trackH Chromium binary, set `PYTHONPATH=server/tools:server/src` and use trackH's `venv`. If the code was copied to a machine without git, set `SD_VERSION=<commit ID>` so `bench.run_scorecard` can record the version.
