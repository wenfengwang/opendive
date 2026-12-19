# 原生单模型评测

这个入口只评测一个本地 `NativeBackend`。一条会话占一个模型实例，不并发跑桌面。每局以 `reset("")` 开始，结束后等最后一次推理退出并取走记录；权重只装一次，整轮结束才释放。模型只收到音频、当时可见的画面和已回报的命令结果。不送任务文本、页面状态、目标框、参考操作、红队计划或判分，也不加连续点击提示，不运行旧级联、定位器或跟踪器。训练和选检查点不得读取这些测试句子、页面、冻结局或测试音色；运行目录不是训练输入。

## 一键运行

在已准备好的独立评测机、仓库 `server/` 目录中执行。下面是运行说明，不代表已跑出成绩。

```bash
PYTHONPATH=src:tools python -m native_eval "$NEW_OUT" \
  --backend native --model "$MODEL_DIR" --model-version "$BASE_REVISION" \
  --native-checkpoint "$EXPORT_DIR" --native-layout turns --native-max-output 48 --unit-seconds 0.2 \
  --gpu-use exclusive --display 281 --clips "$CLIPS" --clips-f "$CLIPS_F" \
  --cases-dir "$REGRESSION/cases" --find-episodes 500 --seed 1
```

- 目录必须是新目录；共享显卡改用 `--gpu-use shared`。`--model` 只接受可信本地目录；底座提交号由 `--model-version` 明示。省去 `--native-checkpoint` 表示只测未微调底座，不能把两者结果混报。代码版本来自 Git；若评测机拷贝不带 Git，要给 `SD_VERSION` 传源码对应的提交号。
- `--native-layout` 与服务端一致。默认 `turns` 每步保留一轮问答，包括等待；`segments` 在等待时只保留本步观察，不把等待回答写入历史。未微调底座也按此选择。使用检查点时，必须显式选择与导出一致的布局（`turns` 可省略）；准备素材前由共享的 `LayoutConfig.load` 校验 `layout.json`、步长和输出上限，不自动切换。加载后再核对后端实际布局，不符则不启动任何评测。`run.json` 的 `options.native_layout` 是请求值，顶层 `native_layout` 是后端实际值；红蓝对抗的运行记录和局卡也在 `blue.native_layout` 中保留实际值。不同布局分开报告。
- 默认顺序是 `--parts s1 s2 s3 regress find`。可选其中任意几组，未选的组不用提供素材。仅跑 `--parts regress` 只需冻结目录、模型和运行条件，不需要任何合成器。输出目录不可复用；中断后 `run.json` 的 `complete` 仍为假，已落盘的原始记录保留，重新指定组和新目录再跑。不会自动修改成绩单。
- S1 至 S3 用现有闭环桌面依赖、空闲的 X 显示号、`closed_loop.tts` 生成的 `index.json` 和 WAV；S3 另用 `tools/explore_f/make_clips.py` 生成的 `clips.json` 和 WAV。两套音色是 Lessac、Huayan。入口核对句子覆盖和文件摘要，拒绝测试台的替代音。桌面和网络服务都由原测试台在评测机上启动，不需要另起模型服务。
- 初始候选是 MiniCPM-o 4.5，不是固定选型。原生后端依赖跟随实际加载器和检查点；初始组合为 torch、torchaudio 2.8.0，transformers 4.51.0，minicpmo-utils 1.0.6，适配器另需 peft。`run.json` 记录实际版本、导出目录中适配器权重与 JSON 的 SHA-256、显卡型号、单路并发、是否共用、各组进程的 PyTorch 峰值分配和保留字节以及整卡结束时剩余字节。进程峰值不等于整卡所有进程的峰值。

## 测什么

- [连续点击 S1](bench-s1.md)：先单独运行 10 秒直接点击校准，不走模型且不并入模型结果。随后英语指令、60 秒、64 像素、单目标、寿命 6 秒，种子 1、2、3。反应时间仍是页面第一次画出到鼠标按下的时间。报告所有目标、命中、过期、结束时尚未消失、误点和命中延迟；无命中不填虚构延迟。
- [任务完成 S2](bench-s2-osworld.md)：原 `S2` 清单 45 种任务 × 中英文 × 3 遍，共 270 局，按应用最终状态判成功，另列难度和第一条指令到达时间。同句三遍共享录音，不能视作独立真人样本。
- [扩大版 S3](s3x.md)：原 `bench.s3` 的全部场景。实时回放共 136 例：停顿 64、改口 16、旁人 56（含不同距离的 40 例）。闭环共 204 局：打断、收手和快速变化各 20、20、28 个任务，每个 3 遍。六项分开判分，打断按 v2，只算实际执行的旧请求命令，保留原套件子集。回放与闭环分开汇总耗时。
- [红蓝回归](redteam-report-2.md)：按顺序固定 `RT-0001` 到 `RT-0116`，校验全部 `case.json` 和 410 条被引用的原始录音的联合摘要。沿用 `ReplayBrain` 按触发条件播放，不再合成、联网补音或重编码冻结片段，缺失或变更直接失败。来源中已有的外部声音、旧指令和失败信息不作为模型输入，`reproduced` 只在结束后判断同类失败是否再现。原生模型没有独立识别稿，不据此臆测听错率。
- [新找茬](redteam.md)：本地 `ScriptedBrain` 出题，沿用基于已发生失败的 `Bandit` 抽样；默认 500 局，交替中英文。保留原任务目标、招数与判分，`report.txt` 列出未触发和不可判的项，单列新失败类型。不是历史付费红队的重跑。没有闭源服务、联网中继或收费声音兜底。回归与新找茬均使用现有 `grade_episode` 和 `redteam.report`，不把两种分母合并。

### 声音依赖

已抽查三个隔离安装的 `piper_tts-1.9.2.dist-info/RECORD`：分发包 `piper-tts==1.9.2` 同时包含 `piper`（旧预录工具使用）和 `piper_tts`（`voices.engines.piper` 使用）。本机共享测试环境两者都没有；仅回放不需要安装，不加兼容导入。

新找茬用 `VOICES_HOME/piper` 下的 `en_US-lessac-medium`、`en_US-ryan-medium`、`zh_CN-huayan-medium`、`zh_CN-chaowen-medium` 各自的 `.onnx`、`.onnx.json`，以及 `VOICES_HOME/acoustics/index.json` 和对应房间响应、噪声音频。还需 onnxruntime、中文前端的 g2pw、sentence_stream、unicode_rbnf、transformers、pypinyin 及中文发音资源，按[声音测试台](redteam-voices.md)预置。启用新找茬时在加载被测模型前检查依赖和文件并试合成，失败即停止，不静默替换音色。只有下述 OSWorld 语音变体另需英文 Lessac。

## 如何读时间记录

每组 `timing.jsonl` 每局一行，S3 的闭环在 `s3/loop/`。`steps[].t` 与后端 `trace[].t`、引擎 `unit_end` 精确关联；不按列表碰巧等长拼接。缺步、乱序、推理异常拒绝计成绩。闭环以 `backend.engine_config()` 为准，必须固定采样、步长一致、结果等待为零且不跟踪。

- 每组计时汇总中的 `episodes` 必须等于实际判分局数。S1 用模型运行次数，不含校准，命中率的分母另取页面实际目标总数；S3 的回放和闭环分别按各项实际局数核对，不再加上原套件子集。
- `outputs` 按后端记录把每步只算一次：`interrupted` 是生成中断（包括收尾时打断在途推理），`invalid` 是未中断但被拒绝的输出，包括缺结束符和非法行。其余输出必须正常结束且原文与有效行一致，严格的 `<wait>` 计为 `wait`，其余计为 `non_wait`（包括 `say`，不代表客户端执行了操作）。不能仅凭回退后的 `line` 或未发指令就认定模型主动等待。每类 `k` 为步数，`n` 为同组实际记录的推理步数 `step_ms.all.n`，含中断，不含跳过、折叠或停滞而未推理的步；四类 `k` 之和等于 `n`。同局各步相关，比例与 Wilson 95% 区间只作诊断，不是独立任务成功率。
- 闭环 `*_wall` 是同机 Unix 秒。画面 `frame_received_wall` 是选中帧在服务端解码到达时间；`latest_audio_received_wall` 是采样时冻结音频截止游标对应的最近包到达时间，不是稍后从环形缓冲读取的时间。`audio_samples` 是实际送入样本数。`behind` 是开始处理采样点时落后的秒数。`skipped_units` 是跳步总数，`folded_units` 是其中队列满导致的积压折叠，不能重复加；`stalled_units` 和因音频环覆盖丢失的 `overwritten_samples` 分列。折叠不一定丢样本。
- `started_wall`、`finished_wall` 在工作线程中取值。步耗时 `ms` 使用单调时钟，覆盖结果注入、`prefill` 内的 `observe` 和 `generate`，不重复加后端分项。`native.encode_ms/prefill_ms/decode_ms` 是后端自己的拆分。`vision_encoded` 才表示本步真实运行了视觉编码；重放缓存投影即便 `vision_tokens` 非零也不算。未知值和既无音频也未重新编码视觉的步单列。动作步按 `ready_ids` 关联已发出的命令，排除说话和等待，与音频步、换帧步可重叠。每类报样本数、平均、p50/p90/p95/p99 和严格超过步长的比例及 Wilson 95% 区间。分位数采用最近秩：将样本升序排列，按从零开始的下标 `ceil(n × p) - 1` 取值，空集记为空值。
- 同局命令按 ID 关联，`sent_wall` 是数据通道发送后的 `SessionLog` 记录时刻，`received_wall` 是客户端收到时间，`started_wall`、`finished_wall` 是执行器起止。客户端拒绝的操作没有执行时间。S3 纯回放以音频起点为零。除原判定提前结束外，末步按录音实际截止时间送剩余样本，不补静音。模拟结果在实际解析后 0.1 秒到期，只能送入采样边界不早于该到期时刻的步，即使推理已积压也不前移。回放没有真实客户端，不伪造下发、执行或丢包数据。

## 可选 OSWorld 语音变体

使用独立、已准备好的 OSWorld 主机和私有标准输入输出通道。复制 `tools/native_eval/osworld_client.py` 到该机，工作目录为官方仓库提交 `824274da89357f35f0be3d2dcb5c1f568c0ebf80`。用官方 Python 环境运行这个文件；下面的远端命令是示例，主机、路径和清单由评测方提供，入口不负责开机或安装。清单格式与 `osw` 分支 `tools/osworld/subset50.json` 相同。只接受官方 `test_nogdrive.json` 清单里的任务，关闭付费代理。

```bash
PYTHONPATH=src:tools python -m native_eval "$NEW_OUT" --parts osworld \
  --model "$MODEL_DIR" --model-version "$BASE_REVISION" --native-checkpoint "$EXPORT_DIR" \
  --gpu-use exclusive --osworld-manifest "$MANIFEST" \
  --osworld-command '["ssh","-T","<OSWORLD_HOST>","cd <OSWORLD_CHECKOUT> && .venv/bin/python <CLIENT_SCRIPT>"]'
```

官方 `DesktopEnv.reset/step/evaluate` 在客户端执行。用户指令在模型机读成语音。模型持续听取音频，在重置后和每次 `step` 返回后收到截图。客户端按固定映射调用 PyAutoGUI，不采纳模型自由文本作代码。命令写入通讯管道后，模型在下一拍就能看到自己发出的操作；同一时刻只有一条命令在途，期间继续采样和推理，不积压或补发新的候选。

**已发送不等于执行成功。** 固定版本的 `step` 返回截图和整局是否结束的 `done`，不提供可信的逐条执行回执。即使控制器没有返回结果，仍可能取得新截图。正常返回、画面改变或不变、`done` 都不能证明单条命令成功或失败。定时等待和文字标签都映射成环境的 `WAIT`，也没有执行回执。因此计时记录中每条已发命令的 `status` 为 `null`（执行结果不可核实），不向模型注入 `Command results`。`action` 仍只统计已发出的非说话、非等待命令所在的步。最终任务成绩只取官方检查程序的原始分数求平均，不二值化，也不用它推断单条命令的结果。

每局最多 50 条命令。300 秒是从引擎与麦克风任务启动起计算的统一发令窗口，不是整局时限，也不在收到命令后重新计时。截止后不再下发新命令；在途请求仍等到 `step` 返回。若 `done` 为真则记 `done`，否则发满 50 条记 `limit`，仅窗口到期记 `dispatch_deadline`。重置、单次 `step`、判分各自有 600 秒通信超时；通信失败或超时中止该轮，不重试、不用迟到响应判分。发送时钟和客户端接收、`step` 起止时钟分属两台机器，不能直接相减；客户端耗时包括取得截图。这不是官方文字代理榜单结果。

## 契约验证和外部对照

```bash
PYTHONPATH=src:tools python -m pytest -q tests/test_native_eval.py tests/test_fixed_steps.py \
  tests/test_engine_timing.py::test_unit_records_media_arrivals_and_worker_times
```

`tests/test_native_eval.py::test_backend_serial_replay_contract` 在后端源码就位后复用它的假编码器、假解码器和假 torch，验证单次装载、连续两局、每步时间、视觉复用和指令；缺少后端分支时该项明确跳过。测试不启动桌面或显卡，也不产生可发布的模型成绩。本阶段没有验证真实底座、训练导出、显卡时延或内存、完整桌面、声音合成或跨机 OSWorld。

比较时分列[存档成绩](SCOREBOARD.md)和[公开对照](sota-plan.md)。历史级联 `0bc110c` 的 S2 为 192/270（Wilson 95% 区间 65%–76%，独占一张 96 GB RTX PRO 6000，三桌面并发）；它的 S1 另有提示词，旧 S3 打断按 v1。SkyDive 公布的点击均值为默认档 276 毫秒、最快档 178 毫秒，样本、机器和完整规则未公开，不能作同条件显著性比较。任何外部数字都不填进本轮结果。
