# 进度日志（只追加）

## 2026-12-18
- 方案落地（sota-plan.md）。P0 启动：基准测试台、开源模型调研、修"说完了吗"裁判缺陷，三个子 agent 并行。

- 12-18 owner 授权向上游推送：sd-server、explore-b-elements、explore-c-zoom 已推到 origin（分支，不是 main）。

- 12-18 合并 fix-judge：裁判判"没说完"的草稿静音满 2.5 秒照样放行（--turn-patience，默认 2.5，off 为旧行为）。测试 269 过。代价：只说半句就停的情况 2.5 秒后会照半句执行（推算，没测）。默认值待 GPU 验证：用基准测试台的 S3 和 fix-judge 里的 patience_gpu.sh 比 off 与 2.5。

- 12-18 合并 scout（开源模型与社区调研，docs/plan/scout-2026-12-18.md）。结论：没有开源模型能同时听和操作电脑；先试路线 B 的组合一（Qwen3-ASR + Qwen3.8-27B 关思考 + Holo + 反射层），再加全双工前台成路线 A。核实了 SGLive 原文：说完到首个动作 0.74-1.06 秒（4090 机器，6 个任务），无成功率；修正了调研里对 SGLive 硬件的描述。
- 12-18 派出：cascade 分支（路线 B 后端实现，无 GPU）、gpu-lab（GPU 环境准备和首次实测，结束必须停机）。bench 仍在做。

- 12-18 合并 cascade：路线 B 后端（--backend cascade）。全套 405 项过（原 269 + 新增 136），仅假识别和假执行服务验证，未上 GPU。待 GPU 验证：三个服务同卡显存（估约 76 GB）、关思考是否生效、说完到首行指令的分解、文字裁判正确率、取消是否真停、闭环冒烟、反射层误触发。测试收尾偶见 asyncio InvalidStateError 噪声，待查。
