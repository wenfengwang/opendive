# 原生全双工训练数据

目标是让一个模型直接从麦克风、屏幕和已经收到的命令结果决定下一步。数据只教三种输出：`<wait>`、一行操作、`say`。没有转写输入、回合裁判或执行器老师。合成后用开源识别器做一次离线质检；它只能否决录音，不改句子、不定时机、不提供动作，也不会出现在运行时。

**现状：只有本地轻量验证，尚无真实采集数据。** 在 `8f41fb4` 对应代码上，专项测试 44 项通过，使用模拟桌面、标记波形、假发音检查器和假关机时钟；没有启动 Chromium、合成器、识别器、云实例或关机服务。对 116 例冻结回归集导出的排除索引做了文本规划：种子 `[0,140)` 有 102 个训练候选，28 个属于其他划分，9 个含保留实体或空句，1 个句子相似度超限。这里是固定范围清点，不是抽样成功率。真实桌面和发音通过率、吞吐、磁盘开销及关机守护在目标机上的行为均待验证。

## 读写和时间

从 `server` 运行。接口样例可用 `PYTHONPATH=src:tools python -m native_data.sample <全新目录>` 生成。`fixture-en` 和 `fixture-zh` 各 6 步，画面是灯，PCM 每步有不同标记，**不能用于训练**。`native_data.episode.replay(局目录)` 逐步给出 `(Observation(pcm16, frame, results), target)`，只将 `Observation` 作为当步输入。

正式布局：`<out>/<split>/native-{seed:09d}/`。每局包含：

- `meta.json`：`id, task_ids, lang, voice_id, acoustics, tactics, generator, seed, step_seconds, screen, split`。`generator` 是 `world` 或 `gen`。
- `audio.wav`：16 kHz 单声道有符号 16 位 PCM。第 `i` 步只读 `[i*n, (i+1)*n)`，`n = round(16000 * step_seconds)`；默认 0.2 秒即 3200 个样本。录制支持 100–250 毫秒的整数毫秒步长。时间戳以秒计，帧文件名以毫秒计。
- `frames.jsonl`：`{t,path}`，`frames/<ms>.png` 是 1280×720 的原屏，只有变化才写。`steps.jsonl`：`{i,t0,t1,frame,results,target}`。决策时刻为 `t1`，只能看 `t <= t1` 的最后一帧，以及本步刚到达的结果。执行当前命令前取图，执行后才可能出现结果和新屏幕。坐标为 0–1000 网格。
- `episode.json`：成败、脚本标签来源、各段讲话的起止/说话人/文本、目标变化、用户接管、结果到达和干声自检。仅供质检，不能当输入。`<out>/private/` 保存压缩状态轨迹、帧摘要、拒绝日志和锁；授权的训练环境接收通过复核的三份 split 目录。`native_train` 的审计程序在受控环境内只读挂载与采集时完全相同的排除清单；清单不进模型输入或标签，`private` 和声音缓存也不交给训练器。

交付核验不要求对外分享私有数据。对外只报告代码版本、各划分的局数和步数、拒绝原因汇总及审计结论。若要复核完整隔离和回放，在持有清单、音频和轨迹的受控环境内执行，不将清单、回归样本、原始语音或应用状态附在公开报告或仓库中。

这是**模拟时间**。页面时钟在第一句话结束前冻结，随后按时间步推进。每次推进给网页留出实际刷新时间；X11 命令执行和画面稳定的墙钟耗时不代表模型时延。成功回报在下一步随截图交付。麦克风按样本叠加，不以整段音量归一化；噪声与内容独立，反射只引用过去的样本。环境名复用 `voices` 的声学参数，使用合成噪声和因果延迟，不等同于录制的房间脉冲响应或真实用户。

## 隔离和标签

- `native_data.script.split_for_seed(seed)` 是共享判据。先按 `route_c.gen` 保留五个整族为 `holdout`，再按 `gen.split` 留出 `dev`，剩下是 `train`。`world` 只替换训练种子。目录、元数据和函数结果必须一致。开发集和整族留出集是内部诊断，不能替代独立评测。
- 只允许 `world/os.html` 和 `gen/app.html`。从非 world 的闭环任务、S3 回放句、冻结回归的主讲和旁人、分段和整句建立排除表；检查固定 116 例都在，附加案例也纳入。沿用 `route_c.leak` 的实体和字符片段相似度门槛（≥ 0.5 拒绝）。子句、改口前后、追加句、问题、键入和回答都检查。只开放 `voices/bank.json` 中有权重的 Kokoro 音色，再排除所有冻结音色及两个评测 Piper 音色。排除索引只含任务/页面/音色标识和字符片段散列，不复制回归原句或录音，索引仍按私有数据管理。
- 每步根据可见控件和当前目标的 `next_actions` 选择动作，解析为客户端命令后再用 `good` 核对。改口前留短暂反应时间；中途打断在首次点击后换到同一页面的变体。旁人用另一音色和远场增益，催促允许继续推进，用户接管由用户真正点一次，不能算模型标签。问题只在有可见条件且提问和回答时均满足时才答。另有话中停顿、混说、收手后长静默、生成页追加请求。
- 现成中文长会话在严格排除后没有可直接用的整组，不能放宽检查。改用同一个 world 桌面上 3–6 个不同应用的独立任务组合；上一件的检查器通过才开始下一句，用户说出应用名，脚本自己切窗口。排除需要非默认页面参数、跨应用暗含答案及互相依赖的组合。
- 干声经 `VoiceBank` 的中文多音字替换，写成 WAV 后重新读取，用 `voices.check` 的 Whisper 关键词和错漏检查；空音、漏词、错漏超限都记录并拒绝。通过的 WAV 绑定 SHA-256，缺检查或校验失败不能训练。检查的是混音前的干声，不能保证方言、中英混读或最终混音一定正确；实机仍要抽听。
- 每局先暂存，重放脚本、各步可用动作及终态检查器，校验音频重混、截图摘要和最新帧、到达时序、动作和接管记录，全部通过才原子移入正式目录。`audit` 复核的是记录下来的状态和数据文件，不是重新操作第二次浏览器；像素里控件是否真在对应位置仍需实机抽查。

## 主讲还在说话时的操作对照

`batch.py` 的 `plan`、`speech`、`record`、`audit` **都显式加 `--cues --split train`** 才选择这组中英脚本。另选未占用的种子范围和独立输出根，不与默认批次共用局目录。沿用声音缓存、排除索引、训练划分和逐局复核。按 `seed // 11` 分组，偶数组英文、奇数组中文；组内共享起始画面、音色、语速、背景噪声和相同子句的干声。每组有 11 个候选，非训练种子、被隔离或质检失败的候选照常跳过，不能假设每组最终齐全。

- 听到“麻烦你帮我打开”还不能决定点哪里。完整听到目的页才允许动作。相同请求后接主讲附加语、催促、旁人改口或没有下文，动作应一致；换一个目的页则点另一栏。
- 听到“等我确认再动手”后，即使已听到页面名，也要等主讲确认或改口。旁人说出与主讲改口完全一样的话不能授权。另一组只授权先点侧栏，点完停手；等主讲继续、接管或打断换目标，不能预先执行第二步。接管的点击仍是用户行为，模型标签为 `<wait>`。
- 每个子句单独缓存。主讲指令和授权子句的干声检查还要求错漏率为零。脚本只在完整听到授权子句后记录目标，再留 420 毫秒反应时间，按决策步向上取整；附加语的长度不参与决定。只点设置页上可见且未被遮挡的“通用”“通知”及其指定子页入口，不操作开关或写入内容。子句标记、授权和目标只用于脚本和质检，不进模型输入。

`audit` 通过后，从 `server` 运行 `$PY -I tools/native_data/overlap.py "$O/train"`。`groups.window` 表示输入窗口与语段有交集，`groups.ongoing` 表示语段跨过决策时刻，两者都可能只差一个样本。看主讲附加语的操作覆盖应单独读 `sustained` 中 `marker=user.aside` 的 `command` 和其中的首动作 `first_command`：同一语段必须覆盖决策前后各一整个时间步。`user.hurry`、`bystander` 分开报告；多说话人同时满足条件时分别计数，不能直接相加。语段边界是缓存片段的时间，不代表每个样本都有发声，仍需抽听。标记波形和模拟桌面测试只能验证时序与复核逻辑，不代表实录产量或模型表现。

## 批量运行

本地只生成排除索引和少量文字计划。用项目虚拟环境解释器，`batch.py` 用 `-I` 并从自身位置加载当前工作区。

```bash
PY=/absolute/path/to/venv/bin/python
B=$PWD/tools/native_data/batch.py
$PY -I "$B" exclude --exclude /private/regression --out /private/exclude.json.gz
$PY -I "$B" plan --exclude /private/exclude.json.gz --split train --start 0 --count 140
```

以下操作仅在有明确授权的独占 staging 机器上进行。需要独立虚拟环境、Xvfb、Openbox、xdotool、xmodmap、中文字体、Playwright 的 Chromium、NumPy、Pillow、mss、pypinyin；合成端另需能使用的 PyTorch、Kokoro、`misaki[zh,en]` 和 faster-whisper。依赖冲突用新环境，不覆盖原机虚拟环境。`cloud/setup_cpu.sh` 是前任为全新机器留下的安装脚本，不能直接在已有环境运行。合成端与桌面机可以分开；只传相同版本代码、排除索引、通过的 WAV 和所有对应检查 JSON，无需建桶。

### 独立关机保护

由私有调度端按明确授权指定唯一的 staging 项目 `$EXPECTED_PROJECT`、独占实例 `$EXPECTED_INSTANCE` 和预算截止的 Unix 秒数 `$DEADLINE`。禁止从机器元数据、默认项目或当前主机名推断预期值。计时从开机算，留出回传和正常停机时间。先放置 `cloud/guard.py`，开机第一件事是装保护，装不上或核验不了就立即停机。安装、守护和运行任务时分别将预期项目和实例与本机元数据比对；任一缺失、为空或不匹配就拒绝。需要 systemd 和免交互 sudo。`native-data-deadline.timer` 到时独立关机，`native-data-watch.service` 在任务服务和 GPU 连续 20 分钟都空闲时关机。不要直接在 SSH 中启动长任务，守护只跟踪指定服务，不扫进程名；`run` 会等服务结束，输出查 journal。

```bash
G=$PWD/tools/native_data/cloud/guard.py
guard() { /usr/bin/python3 -I "$G" --project "${EXPECTED_PROJECT:?}" --instance "${EXPECTED_INSTANCE:?}" "$@"; }
guard arm "${DEADLINE:?}"
systemctl is-active native-data-watch.service
systemctl is-active native-data-deadline.timer
systemctl show native-data-watch.service -p MainPID -p SubState
systemctl list-timers native-data-deadline.timer
job() { guard run "$PY" -I "$B" "$@"; }
```

两个服务必须分别为 `active`，守护有非零 PID 且运行中，计时器截止不超过预算。代码只准备保护和运行入口，不创建实例或存储。结束即回传并主动停机，另用控制面确认 `TERMINATED`，不能等守护代替正常停机。

### 试录、扩量与复核

```bash
E=/private/exclude.json.gz
C=/private/clips
O=/private/native
batch() {
  local args=(--exclude "$E" --clips "$C" --split "$1" --start "$2" --count "$3")
  job speech "${args[@]}" &&
  job record "${args[@]}" --out "$O" --workers "$4" --steps "$5" &&
  job audit "${args[@]}" --out "$O" --steps "$5"
}
batch train 0 60 2 0
journalctl -u native-data-job.service --no-pager
```

先用两个不同显示号，逐局核对主讲/旁人、界面语言、标签是否落在对应页面的控件上、改口后是否还有旧操作、接管是否没有写成模型命令。种子 3/4 是英文/中文改口，13/52 是中文/英文打断，24/28 是中文/英文生成页普通请求；仅是文字候选，质检或执行可能拒绝。试录后重跑 `audit` 和相同 `record`，确认已有局不重复写。`audit` 汇总 `steps = wait + command + say`，`quiet_*` 是整步均方根不超过 −50 dBFS 的子集，`speech_*` 是与讲话区间相交的子集，二者可能重叠；另报检查通过的语段次数和按应用来源、语言、招数的局数。日志 `<out>/private/<split>-<display>.jsonl` 逐种子记录成功步数或拒绝原因，续跑重复尝试须按种子去重。

过关后再按同样入口分批扩量。首批目标 `train` 至少 10,000 步，另做 `dev`、`holdout` 各至少 500 步，例如 `batch train 60 600 4 10000`、`batch dev 0 1200 2 500`、`batch holdout 0 300 2 500`。桌面数不超过可用核数一半，单线程数学库；先看实测开销和截止时间再决定并行度。`--count` 是候选种子数量，`--steps` 是该目录的累计下限，不是保证产量。下限达不到会报错，从下一段种子继续，不调整拒绝条件。并发时收完在途整局，可能略超目标。每次恢复先完整复核既有局，磁盘剩余低于 5 GiB 停止新局。规模到几十万步时按不相交的种子范围和独立输出根切片，每片单独核验与回传，避免反复扫描全部历史。以每片 10,000 步为例，30 片合计至少 300,000 步；这是容量规划，不是实测速度或资源承诺。
