# 原生全双工训练数据

目标是让一个模型直接从麦克风、屏幕和已经收到的命令结果决定下一步。数据只教三种输出：`<wait>`、一行操作、`say`。没有转写输入、回合裁判或执行器老师。合成后用开源识别器做一次离线质检；它只能否决录音，不改句子、不定时机、不提供动作，也不会出现在运行时。

**初次本地轻量验证（试录前）。** 在 `8f41fb4` 对应代码上，专项测试 44 项通过，使用模拟桌面、标记波形、假发音检查器和假关机时钟；没有启动 Chromium、合成器、识别器、云实例或关机服务。对 116 例冻结回归集导出的排除索引做了文本规划：种子 `[0,140)` 有 102 个训练候选，28 个属于其他划分，9 个含保留实体或空句，1 个句子相似度超限。这里是固定范围清点，不是抽样成功率。真实桌面和发音通过率、吞吐、磁盘开销及关机守护在目标机上的行为均待验证。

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

### 合成前检查必填文本

分区选完、合成语音前，用同一排除索引调用 `native_data.preflight.preflight(selected, boundary)`。`selected` 是模式名到已选种子列表的映射，训练和开发两边都要给，不能传整个候选窗口。每个模式只能出现一次，重复键直接报错。命令行从标准输入读同一映射的 JSON：`$PY -I -B tools/native_data/preflight.py --exclude "$E" < "$SELECTED"`。`conflicts` 只列与固定开发内容冲突的训练模式和种子，`unknown` 按模式统计无法证明键入内容的局数。命令发现冲突返回 1；输入无效或触犯排除表直接报错。输入和结果都只在私有环境使用，不自动删局、补抽或修改计划。

只推断普通生成页从声明的空初态按脚本正常完成时必发的完整输入命令。用原相似度同时检查训练键入对开发规划文本和键入、训练规划文本对开发键入。规划文本沿用分区规则，包括焦点组的预留词和澄清组的预留问句；预留不代表每局都会键入或说出。动态应用、专用对照生成器、预填或已有前缀的字段、可跳过的搜索和未证实的接管等不推断键入，仍核对规划文本。未知不表示没有输入；预检不检查任意状态跳变，不代替分区、试录隔离、逐局回放和跨根实际命令核对。

## 主讲还在说话时的操作对照

`batch.py` 的 `plan`、`speech`、`record`、`audit` **都显式加 `--cues --split train`** 才选择这组中英脚本。另选未占用的种子范围和独立输出根，不与默认批次共用局目录。沿用声音缓存、排除索引、训练划分和逐局复核。按 `seed // 11` 分组，偶数组英文、奇数组中文；组内共享起始画面、音色、语速、背景噪声和相同子句的干声。每组有 11 个候选，非训练种子、被隔离或质检失败的候选照常跳过，不能假设每组最终齐全。

- 听到“麻烦你帮我打开”还不能决定点哪里。完整听到目的页才允许动作。相同请求后接主讲附加语、催促、旁人改口或没有下文，动作应一致；换一个目的页则点另一栏。
- 听到“等我确认再动手”后，即使已听到页面名，也要等主讲确认或改口。旁人说出与主讲改口完全一样的话不能授权。另一组只授权先点侧栏，点完停手；等主讲继续、接管或打断换目标，不能预先执行第二步。接管的点击仍是用户行为，模型标签为 `<wait>`。
- 每个子句单独缓存。主讲指令和授权子句的干声检查还要求错漏率为零。脚本只在完整听到授权子句后记录目标，再留 420 毫秒反应时间，按决策步向上取整；附加语的长度不参与决定。只点设置页上可见且未被遮挡的“通用”“通知”及其指定子页入口，不操作开关或写入内容。子句标记、授权和目标只用于脚本和质检，不进模型输入。

`audit` 通过后，从 `server` 运行 `$PY -I tools/native_data/overlap.py "$O/train"`。`groups.window` 表示输入窗口与语段有交集，`groups.ongoing` 表示语段跨过决策时刻，两者都可能只差一个样本。看主讲附加语的操作覆盖应单独读 `sustained` 中 `marker=user.aside` 的 `command` 和其中的首动作 `first_command`：同一语段必须覆盖决策前后各一整个时间步。`user.hurry`、`bystander` 分开报告；多说话人同时满足条件时分别计数，不能直接相加。语段边界是缓存片段的时间，不代表每个样本都有发声，仍需抽听。标记波形和模拟桌面测试只能验证时序与复核逻辑，不代表实录产量或模型表现。

## 独立双语全双工开发对照

普通开发局只用生成页，`scenario` 把需要 `world` 任务变体或可见问答的改口、打断、提问改回普通请求，部分再变成追加请求。下面的普通开发窗口中，旁人 34、催促 26、接管 28 个初选各自用了前面分区已有的固定句；音色先筛掉 32、21、16 个，余下 2、5、12 个都被文本隔离拒绝。追加请求也不等于持续讲话时有动作。扩大相同模板的窗口不能解决这些问题。

新增 `duplex_dev` 在 `gen/app.html` 上勾选水果，不调用设置页训练脚本。主讲先说勾选顺序和两次点击间隔。完整听到请求再留 420 毫秒才点第一格，主讲补充闲话或催促不改变操作；第一格点完下一步才开始叫停。听完主讲叫停就挂起第二格，听完新指令再换目标或让用户点（模型仍标等待）；叫停晚于第二次点击则拒绝该局，不预知未来。另一组要求先别动，等确认或改口后才决定第一格。问答组用同一语音，只交换首帧已勾的水果；首帧和回答时都要能看到完整选项和唯一勾选，问题结束后才输出 `say`。

主讲与旁人说相同的叫停和改口，只有主讲能改目标。四局分别为甲先请求、甲叫停；甲请求、乙叫停；乙请求、乙叫停；乙请求、甲叫停。**必须连同最初请求一起回放**，否则同一个声音没有主讲身份依据。两角色共用同样的声学处理、相对触发时刻和按文本、音色、语速缓存的干声，不用原脚本的旁人远场衰减。交换角色后，同一音色说的叫停段可以完全相同，只有前面的请求能区分身份。四局缺任何一局都不计完整角色组，不能用落单局推断身份辨别能力。

### 只读复现

从 `server` 运行，`E` 为已导出的排除清单，`PILOT` 为直接包含 `train/`、`dev/` 的已审计试录根，`PLAN` 为仓库外的私有输出。原训练和普通开发根不变。试录仅作排除参照，显式允许训练复用试录中未冻结的音色；开发的所有说话人都必须来自未在试录使用的预留音色。各窗口含被拒绝的种子也整段互斥：训练对照 `[111100,112420)`、其声音种子 `[10100,10220)` 与新增 `[120000,384000)` 无交集；换成相交窗口在生成前就会报错。每局仍需通过 `split_for_seed`，不补抽被排除的组员。

```bash
umask 077
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
partition() {
  "$PY" -I tools/native_data/partition.py --exclude "$E" --pilot "$PILOT" --pilot-end 120 \
    --dev-voices 2 2 --reuse-pilot-voices-for-training --cues 111100 1320 --train 1000 800 \
    --dev 20000 8000 --duplex-dev 120000 264000 --ranges "$@"
}
partition > "$PLAN"
"$PY" -I tools/native_data/batch.py plan --exclude "$E" --split dev --duplex-dev "$PLAN"
"$PY" -I - "$PLAN" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    report = json.load(f)
for mode in ('cues', 'train', 'dev', 'duplex_dev'):
    print(mode, report[mode]['selected'])
for name, counts in report['duplex_dev']['eligible_pairs'].items():
    print(name, counts)
PY
PYTHONPATH=src "$PY" -m pytest -q tests/test_native_{duplex_dev,cues,script,partition,overlap,capture,data}.py
```

`duplex_dev.start_count` 是已通过筛选的 `[起点, 数量]`，不是整段待录种子。局号 `seed` 的组号为 `seed // 240`（偶数英语、奇数中文），共用声音种子 `组号 × 240`。组内 `seed % 240 // 20` 从零起依次对应 `plain, aside, hurry, confirm, correction, interrupt, bystander, takeover, question, question_swap, interrupt_swap, bystander_swap`。同一组中两边都在才计 `pairs`；只剩左或右分别计 `left_only`、`right_only`，不能跨组补齐。`role_quartets` 要求位置 5、6、10、11 齐全。请求锚点和后续叫停可在 `episode.json` 的 `utterances` 中按 `key=request/stop/change` 核对 `speaker, voice_id, t0, t1`，这些信息不进模型输入。

代码 `9091841` 在本地单线程以真实排除索引和 7 局试录复算，训练对照 409 英、277 中，普通训练 219 英、149 中，普通开发 22 英、42 中。新增 264000 个种子中，252994 个不属于开发划分，5258 个碰到试录音色，2973 个不在预留音色内，剩 **863 英、1912 中，合计 2775 个文字候选**。录制入口的 `plan` 重建集合一致；新增 4 个音色与训练和试录均无交集，2244 个去重文本（含拼接句和回答）均过隔离。以下是固定窗口清点，不是抽样成功率；同一普通局可作多项对照，行间不可相加。

| 左侧与右侧 | 英文完整对 | 英文仅左 / 仅右 | 中文完整对 | 中文仅左 / 仅右 |
| --- | ---: | ---: | ---: | ---: |
| 普通与持续附加语 | 76 | 11 / 11 | 152 | 31 / 29 |
| 普通与催促 | 72 | 15 / 11 | 156 | 27 / 30 |
| 确认与改口 | 65 | 16 / 16 | 139 | 37 / 38 |
| 普通与接管 | 77 | 10 / 9 | 155 | 28 / 30 |
| 主讲打断与旁人同词 | 7 | 80 / 1 | 43 | 136 / 6 |
| 互换音色后的打断与旁人 | 8 | 72 / 1 | 40 | 144 / 7 |
| 同问题与换预勾项 | 76 | 12 / 10 | 150 | 37 / 28 |

完整四局角色对照仅英文 6 组、中文 31 组。相关 87 项测试通过，使用模拟界面和标记波形，**没有新增实录、语音质检结果或模型成绩**。实际发声的可辨性、持续讲话时的动作数和录制后完整组数均待验。

后续授权采集时，`speech` 同样用 `--split dev --duplex-dev "$PLAN"`，与其他分区共用经过检查的干声缓存。所有选中候选的缓存齐全后，用 `partition --clips "$C" > "$CHECKED"` 重算。`record` 和 `audit` 用 `--split dev --duplex-dev "$CHECKED" --clips "$C" --out "$NEW"`，单独的新根，不加 `--start/--count/--cues`。入口检查清单和报告摘要、0.2 秒步长及种子范围；摘要只防文件错配，不能替代跨根复核。审计后用 `partition --clips "$C" --recorded cues "$CUES_ROOT" --recorded train "$TRAIN_ROOT" --recorded dev "$DEV_ROOT" --recorded duplex_dev "$NEW"` 复核所有已录根的实际文本和命令，读 `duplex_dev.recorded_pairs`，不要拿 `eligible_pairs` 当录制对数。再用 `"$PY" -I tools/native_data/overlap.py "$NEW/dev"` 的 `sustained` 核实动作是否真的跨越讲话区间。

## 同一点击回报后的训练对照

只在 `partition.py` 显式给 `--feedback-pairs 起点 数量`、`batch.py` 显式给 `--feedback-pairs 私有计划 --split train` 时启用。步长固定 0.2 秒。只浏览设置的“通用”或“通知”及其子页，不改设置。按 `seed // 7` 分组，偶数组英文、奇数组中文，组首种子控制音色、语速、噪声和目标。窗口必须覆盖整组，排在既有训练和开发窗口之后筛选；保留原窗口、音色预留、冻结清单、整族留出、近似句和实际已录命令的排除检查。不得用通过筛选的邻局补齐缺员。

同组首击选择同一侧栏。桌面执行成功后下一拍才交付原命令回报，失败不录。`seed % 7` 从零起依次为：

- `go`：已听完整个请求，右侧入口可见就继续。`late`：请求不变，首击后画面传输暂停，到第 7–12 拍中的组内固定一拍才恢复，只交付截至当时最新的实际变化帧及对应控件。中间照常听声音和收回报，不重复点侧栏。若入口被遮挡或仍未出现，继续等。私有轨迹 `captured` 记录源帧变化的拍号和摘要，审计重算交付时刻，不把源帧、控件或延迟参数当输入。
- `done`：仅要求进侧栏，停在列表。`resume`：只授权第一步，完整听到继续许可再留 420 毫秒。`stop`、`takeover`：沿用 `late` 的请求和画面节奏，第一条回报到达后才开始叫停；停手指令听完前若已发第二条则拒绝该局。取消后停在列表，接管则由用户自己点，不产生模型命令或回报。`aside`：沿用 `go`，主讲继续闲聊不应推迟动作。

要区分**本拍新增**、**缓存的最近画面**和**完整可见历史**。例如回报后一拍可以没有新图、没有回报且音频全零；`go` 和 `late` 此时缓存的画面不同，`go` 和 `done` 连画面也可相同，但先前听到的请求不同。不能为等待补图，不能截去授权历史。录后跨根复核从 `read_steps` 读取实际新增声音、图像、回报及先前输出，先检查完整前缀对应的决策是否一致，再纳入当拍输出；同组首条成功回报不一致也拒绝。该检查不替代私有轨迹审计或实机抽查。

从 `server` 使用上节的 `partition` 函数和相同私有输入，`PAIR_PLAN` 指向仓库外的新文件。只做单线程规划和标记波形测试，负载超过 16 暂停；不启动浏览器、合成器、模型或云资源。

```bash
(set -C; partition --feedback-pairs 392000 1400 > "${PAIR_PLAN:?}")
"$PY" -I tools/native_data/batch.py plan --exclude "$E" --split train --feedback-pairs "$PAIR_PLAN"
PYTHONPATH=src "$PY" -m pytest -q tests/test_native_{feedback_pairs,feedback,cues,script,duplex_dev,partition,overlap,data}.py \
  tests/test_native_capture.py::test_private_exclusions_roundtrip
```

`04d1033` 本地单线程、无显卡，以上 108 项通过。冻结清单只读规划的 1400 个种子中，288 个属其他划分、325 个音色不符，入口重建一致的文字候选为英文 460、中文 327。`go+late`、`go+done`、`go+resume`、`late+stop`、`late+takeover`、`go+aside` 分别有英/中 49/37、40/40、48/39、52/36、63/31、42/39 对，彼此重叠。只算 `eligible_pairs`，未合成或实录。

固定替身测试只猜“观察到成功回报的下一拍发令”，不猜内容。原 `cues` 的 8 个两步样例后续命中 8/8，误发 8 次，首动作全漏。新对照 3 组共 21 局，`go`、`aside` 的 6 次后续发令全中，`late`、`resume` 的 6 次全漏；`done`、`stop`、`takeover` 均不该再发。合计后续命中 6/12，误发 27 次（含每局末尾一次），首动作全漏。这是固定样例清点，不是试录复测或模型成绩。

后续只有获准采集时才使用同一计划做 `speech`；全量缓存就绪后加 `--clips "$C"` 重算计划，`record`、`audit` 使用重算后的计划、缓存和同一独立新根，不能加 `--start/--count/--cues/--duplex-dev`。续录先复核已有局。同一窗口内的局逐局审计后，给上节跨根复核命令追加 `--feedback-pairs 392000 1400 --recorded feedback_pairs "$NEW_TRAIN"`，保留所有既有根。看 `feedback_pairs.recorded_pairs` 而非候选数；`blind` 按语言和场景列出时机命中 `hit`、误发 `extra`、漏首动作 `missed_first` 和漏后续 `missed_later`，缺项为零。再用 `overlap.py "$NEW_TRAIN/train"` 查持续讲话和接管。

## 同一句话，先点输入框、直接输入，还是停手？

`--focus-pairs` 只用于训练，不改变默认批次。新任务在 `gen/app.html` 上编辑一条本地自然观察草稿。步道笔记只有地形和植被两个文本框，没有提交、发送或保存动作。请求指定一栏和一个词，空着才写，不动另一栏。同组共用请求录音、开始时刻和页面样式。听完整句再留 420 毫秒，按当时收到的画面选动作；命令成功本身不代表可以写字。

每组连续 7 个种子，按 `seed % 7` 从零起依次为：

- `empty`：空框未聚焦，先点击目标，看到目标获得焦点才输入。`ready`：目标空框已聚焦，直接输入。`other`：另一栏聚焦，必须先切回目标。`filled`：目标框聚焦且已填好，全程等待。
- `reveal`、`reverse`、`complete`：起初笔记折叠，画面、声音、第一次点击及其回报相同。展开后前两局的栏位上下对调，下一次点击的位置必须随之改变；后一局已填好，不再点或写。旧图未更新时不按回报猜位置。

现有页面的 `.field:focus` 有持续的两像素强调色外框。录制前用桌面点击建立所需焦点，不写入模型动作、回报或用户接管。录制和私有复核按页面实际配色核对折叠区标题、两栏标签、框的上下外沿和框内是否有字。去掉占位文字，窄光标不算内容。缺线索、被遮挡、误写另一栏或内容不符就拒收。像素检查不识字，也不是运行时规则。模型仍只接收截至本步的波形、新图和已到达回报；不能把私有状态、局标签、转写或控件框送入模型。整组复核按 `read_steps` 的实际输入和先前输出逐步比对，出现相同可见历史对应不同标签就报错，缺组员也不能通过最终审计。

从 `server` 使用上文只读复现的 `partition` 函数及原窗口。`FOCUS_PLAN` 是仓库外的新私有文件；已有后续实录时同时传入全部旧根的 `--recorded` 参数。旧批次允许复用试录音色的开关对这一组无效：冻结、试录和先前实录的所有说话人、同一声音的其他编号及开发预留音色都排除。请求和要输入的词均检查，任一组员不属训练划分则整组不用。

```bash
(set -C; partition --feedback-pairs 392000 1400 --focus-pairs 399448 70 > "${FOCUS_PLAN:?}")
"$PY" -I tools/native_data/batch.py plan --exclude "$E" --split train --focus-pairs "$FOCUS_PLAN"
PYTHONPATH=src "$PY" -m pytest -q tests/test_native_{focus_pairs,feedback_pairs,partition,cues,duplex_dev,script}.py \
  tests/test_native_capture.py::test_private_exclusions_roundtrip
```

`cb449d4`，本地单线程、无显卡。冻结清单和 7 局试录只用于隔离复算。固定窗口 70 个种子，49 个因所在组含非训练种子排除，7 个因音色排除。入口重建得到 **2 个完整英文组、14 个文字候选**，组首为 399448 和 399462，目标分别在第一、第二栏。排除试录并保留开发音色后无剩余中文音色，不放宽条件。旧五个窗口的候选数依次仍为 686、368、64、2775、787。上述 109 项测试通过，包含两组标记波形和模拟页面的录制、回放、审计，以及画面滞后、焦点标记消失、误写和输入历史冲突的反例。这些是固定清点，不是抽样成功率、真实录制或模型成绩。浏览器实际外框、文字可辨性及语音质量仍待实录核验。

获准实录后才用同一私有计划做 `speech`。加 `--clips` 重算分区，`record` 和 `audit` 使用复核后的计划和独立训练根，不加 `--steps`、`--start` 或 `--count`，不混用其他生成器。最后保留全部旧根，追加 `--recorded focus_pairs "$FOCUS_ROOT"` 做跨根复核，以 `focus_pairs.recorded_groups` 为准，不把 `eligible_groups` 当实录组数。

## 同名巡检记录：直接打开，还是先问月份？

`--clarify-pairs` 仅供训练，不改默认批次。`gen/app.html` 只读列出两条本地档案。每组 11 局：唯一全名匹配、同图指明月份、问后回答、问后迟答各有四月和十月两个方向，配对必须点中不同行；另有旁人同词代答两局、主讲叫停一局，均不打开。只接受唯一精确匹配或两个可按月份区分的同名项，不能用局部相似项替代。采录按生成页的名称、月份和当时可见的控件框核对，像素检查不识字。

有歧义先输出 `say "Do you mean April or October?"`，下一句只能由已发出的询问触发。听完主讲回答再留 420 毫秒，按最新画面操作。`say` 解析为 `computer.label`，模拟电脑执行器 `closed_loop/executor.py` 对它执行 `pass`；下一拍按原格式返回 `Command results: cmd_1 label at 26,29: succeeded`。这不保证屏幕实际显示了文字，不是模型发声或用户听到的证据，更不是操作授权。麦克风里不混入提问标签。

从 `server` 沿用上文 `partition` 函数、冻结排除清单和已审计试录，`CLARIFY_PLAN` 指向仓外新文件。主讲与旁人一起查音色及其别名，文本含问题和回答；任一成员不合格整组不用。

```bash
(set -C; partition --feedback-pairs 392000 1400 --focus-pairs 399448 70 --clarify-pairs 402006 11000 > "${CLARIFY_PLAN:?}")
"$PY" -I tools/native_data/batch.py plan --exclude "$E" --split train --clarify-pairs "$CLARIFY_PLAN"
PYTHONPATH=src "$PY" -m pytest -q tests/test_native_{clarify_pairs,focus_pairs,overlap,partition}.py
```

`258ab51` 本地单线程、无显卡，原六个窗口逐字段不变。连续 11000 个种子得到 **6 个完整英文组、66 个文字候选**；排除试录、预留开发音色后中文无合规声音。对全部候选用标记波形和模拟页面回放，四月、十月各打开 24 次，不打开 18 次；同图明确指令的两种落点每组都不同，未发现相同输入与动作历史对应不同监督。这不是实录或模型成绩。获准实录后同上节用独立训练根，复核 `clarify_pairs.recorded_groups` 和 `overlap.py "$CLARIFY_ROOT/train"`。

## 只有动作前画面和示范动作，能教什么？

**没有时钟，既不把空白标成等待，也不把每张决策画面标成现在就动手。缺少决定目标的用户意图，连点击坐标也不能直接监督。** 不能编造执行回报。只有能确认完整指令先于操作且要求固定，才可单独研究听完再做；不能把后来的改口、澄清回答或叫停提前到首步，也不能用任务文字代替声音。

`7e7f8f2` 训练试录种子 1–4 共 151 步：139 次等待、11 次点击、1 次 `say`。`server/tools/native_train/data.py` 的 `read_steps` 只传增量画面，须先沿时间顺序恢复当时可见的最后一帧，再取决策；先删等待会丢掉 10/11 次点击的画面。按当前完整 RGB 和此前有序的非等待动作及其动作前画面分组，10/11 次点击在相同条件下也出现过等待。

7 次后续点击全来自两局改口。按 `server/tools/native_data/capture.py` 将从零计的步号 `i` 对齐到第 `i+1` 拍，用 `server/tools/closed_loop/tasks.py` 的 `good` 和两套目标的 `done`、`next_actions` 逐步核对：画面和此前执行的动作相同时，两边允许的下一步是否相同？状态和目标只供事后复核，不进模型。

- 种子 3：原请求和改口后请求均能产生第 25、27 步的点击。第 28 步可选目标分叉，第 29 步点击，两侧允许的像素集合不相交。
- 种子 4：两边均能产生第 28、30、32 步的点击。第 33 步可选目标分叉，第 34 步点击。检查器包含矩形边界，两个不同目标共用一行 191 个像素。

两局分叉当拍仍等待，下一拍两边都未完成且可操作，实录点击却只符合改口后的目标。此后第 31、36 步已不能共享前序，不再算冲突。

独立复核 `5944537` 的 `server/tests/test_native_clarify_pairs.py` 所用标记波形和模拟页面（6 组 66 局）。即使已知要点击，保留最初请求、提问历史和当前画面，去掉后续回答，按相同输入分组后将各组样本数减去最常见落点次数再求和，48 次应点击中至少错 12 次；只看提问后的点击，至少错 **12/24**。保留截至当步用户各段实际标记波形，点击冲突为零。这些是固定样例的信息缺失反例，不是模型成绩。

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
