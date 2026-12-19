# 同任务基模上限对照（仅开发实验）

先看给足时间、完整指令和最新截图时能不能做完，再看换成声音及持续交互后，同一道题丢在哪一步。不是产品输入方式，不改正式评测，也不使用正式评测选型。

## 跑之前

在 `server` 目录使用项目虚拟环境。`check` 不加载模型、不开桌面，输出题号、指令和隔离证据。下面的变量均为绝对路径；`PY` 是虚拟环境的 Python。`EXCLUDE` 是已有脱敏排除索引 `exclude.json.gz`，不是冻结题目录。`PILOT` 是审计过的试录根（含 `train/`、`dev/`）。**每增加一批已有录制，就加一次 `--recorded 根目录`**，涵盖训练、提示、开发及双工录制；不要传单条录制或分片里的 `train/`。所有臂用同一版根清单重新检查，未提供的外部数据不在检查范围内。

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 HF_HUB_OFFLINE=1
PYTHONPATH=src "$PY" -m pytest -q tests/test_ceiling.py tests/test_ceiling_isolation.py
lab=("$PY" -I -c 'import runpy,sys; sys.path[:0]=["src","tools"]; runpy.run_module("ceiling",run_name="__main__")')
guard=(--exclude "$EXCLUDE" --pilot "$PILOT")
# 有后续录制、其他预留音色时追加，例如：
# guard+=(--recorded "$TRAIN" --recorded "$DEV" --reserve-voice "$RESERVED_ID")
"${lab[@]}" --arm check "${guard[@]}"
```

页面和指令在 `cases.py` 独立定义，没有可采样的训练种子，不加入任务注册表。复用现有 `gen/app.html` 控件和评分器，按页面规格、目标、提交数据及渲染文件校验锁定指纹。检查正式任务、脱敏索引和上述录制的任务编号、指令近重复、录制音色和音频摘要；整个原生采集音色池（含尚未录制的预留音色）默认禁用。开发题、截图、录音和轨迹不回灌训练。页面机制跟开发生成器有交集，不能声称模型从未见过同类控件或预训练材料。

## 实测

**外层先隔离，内部检查不能替代外层授权与审计。** 只在获准且已验证的专用 Linux 环境中运行。外层须以非 root、无 capabilities、`NoNewPrivs=1`、独立网络和挂载命名空间启动，传入外层实际的 `PARENT_NET`、`PARENT_MNT` 命名空间标识供比较。只允许回环接口，不得有默认路由。根、`/tmp`、`/dev/shm` 使用私有 tmpfs，不得有共享挂载、宿主用户目录、宿主会话或现存 X 套接字；临时主目录在 `/tmp` 下。仅挂载审计过的必需只读输入和专用输出，外层负责限制设备、文件和进程。`CL_CHROME` 指向只读且经过验证的浏览器启动器，使用独立嵌套 PID 和文件系统隔离、空临时配置，不能关闭 Chromium 沙箱。不要手动伪造命名空间标识。缺 Git 时由外层提供实际代码版本 `SD_VERSION`。

备好 Xvfb、Openbox、Chromium、xdotool、字体、闭环及模型依赖。先用 `preflight` 在隔离环境确认真实页面和浏览器子进程保护，**不加载模型**。入口只接受本地开发页，去掉旧工具默认的 `--no-sandbox`，不修改共享参数；每次启动均检查所属 renderer 的嵌套 PID、额外 seccomp 过滤、无提权和无有效权限。任一条件不满足就退出，不能降级到旧入口或只用空闲显示号。当前没有通过实机预检的保证。固定代码、浏览器、字体、分辨率、显卡条件和本地模型快照；`REV` 为权重的确切版本，`GPU_USE` 为 `exclusive` 或 `shared`。`OUT` 在仓库外，每臂用新目录。`LIMIT` 必须设为获批的整批安全时限（GNU timeout 非零时长），不是模型反应时限。外层另按机时限制执行停机。超时、报错或中断留下未完成批次，不从中挑成功局。

```bash
# 每批在全新隔离环境内执行；实际入口在加载模型前也会重复预检。
timeout -s INT -k 30s "${LIMIT:?}" "${lab[@]}" "${guard[@]}" --display 292 --arm preflight
run=(timeout -s INT -k 30s "${LIMIT:?}" "${lab[@]}" "${guard[@]}" --display 292
     --model "$MODEL" --model-version "$REV" --gpu-use "$GPU_USE")
"${run[@]}" --arm text --out "$OUT/text"
# 只有专用语音整套核验通过才能继续：
"${lab[@]}" --arm check "${guard[@]}" --audio "$AUDIO"
"${run[@]}" --arm audio --audio "$AUDIO" --out "$OUT/audio"
"${run[@]}" --arm live --audio "$AUDIO" --out "$OUT/live"
```

`text` 和 `audio` 默认 `--adapter ceiling.minicpm:factory`，用 MiniCPM-o 4.5 标准 `chat`。每步给整条指令、当前 RGB 截图和已执行的动作历史，重新解码一次。`audio` 直接给波形，不给指令文字、不转写。官方音频输入强制启用语音模板，故文字臂也设 `use_tts_template=True`，均不生成声音；两边 `enable_thinking=True`、`do_sample=False`、`num_beams=1`。核对实际提示后缀、记录去除请求内容后的模板摘要，同一动作历史下模板不同不得归因为听觉。单步最多 4096 个新词元，剩余上下文不足时下调。只从原始生成 ID 判断终止和动作，不用官方清洗后的字符串。完整 ID 只记计数和 `generation_sha256`（含结束词元的紧凑 JSON 数组摘要），不保存思考。只认末尾的官方结束词元，最后一格正常结束有效；未结束无论长度一律标截断并清空回答。语音模板分隔仅接受唯一的官方 `tts_eos` 词元紧挨终止词元，记录 `tts_separator`，模板分隔不属于最终原文，适配器只剥离一次。中间、拼造或重复标记、嵌套或未闭合思考、空思考、只有思考没有最终答案分开拒绝。

`live` 仅对同一 MiniCPM 基模的完整任务复用 `native_eval.timing.Live` 和 `closed_loop.session.run_episode`，显式 `segments` 布局，播放同一波形，沿用原生步长、输出和结束条件，不套整句预算。只有它在加载模型之前另用 aioice 检查隔离网络内实际可绑定的本机 UDP 候选，不使用外部 STUN、TURN 或默认路由。仅有常规回环地址可能被过滤；没有有效候选就是环境阻塞，不是模型无响应。三者共用同一 `Task`、`setup_app`、执行器与 `task.done`。不要拿其他模型的实时结果来凑配对。

专用语音放在 `$AUDIO`。`index.json` 为每个题号映射到一条记录；授权专用真人示例 `{"voice_id":"human-speaker01","dedicated":true,"consented":true}`，开源合成示例结构 `{"voice_id":"音色库中的独立ID","speed":1.0}`。同一目录不得混真人和合成。用 `native_data.script.Line(task.utterance, voice_id, float(speed))`（默认 1.0）及 `native_data.sound.clip_path(root,line)` 得到 WAV 路径，16 kHz 单声道 PCM16，最长 30 秒；同名 `.json` 复用 `clips_for` 的质检记录，须有对应 `key`、实际质检人或工具的 `checker`、`passed=true`、`error=0`、无缺词及原 WAV 的 `sha256`。先逐题独立质检内容、自然度、授权及说话人来源，再封存；工具校验记录绑定，不能代替听审。只接收语音库中许可且未占用的 Piper/Kokoro，或有授权的独立真人。没有合格声源时只报文字，语音标待测，不借正式音色、改 ID 或用文字顶替。

其他候选用独立模块 `--adapter 模块:函数`。加载函数接本地模型目录 `Path`，返回无跨题记忆的 `policy(*, image, request, history)`。输入仅当前 1280×720 PIL RGB、完整字符串或一维 16 kHz float32 波形、已执行规范行元组。只有明确设置 `factory.audio = True` 才接受音频，否则该栏不适用。可复用 `ceiling.commands.instruction(history)` 和 `decode(raw)`，或确定性映射模型原生动作。返回 `raw`（仅最终原文，保留首尾换行，不含思考及模板尾标）、`line`（无合法动作时为 null）、`new_tokens`、`max_new_tokens`、`truncated`、`generation_sha256`，另可标 `refusal`、`unsupported`、`failure`、`boundary_error`。预填思考起始标记时用 `decode(raw, prefilled=True)`；不要自行从思考中找命令，截断时必须清空 `raw` 与 `line`。仅允许 `click X,Y`（全屏 0..1000 整数，端点落到末像素）、`scroll DY`（非零整数，绝对值不超过 1000，正向下）和 `finish`。无正号、前导零或多行命令；拒绝越界，不吸附控件，不从候选目标代选。询问、输入、等待等在这组题的动作集外，不据此评价相应能力。

### 独立开发条件：固定预设语音

默认入口仍拒绝所有 Qwen3-TTS 预设。仅 `check`、`audio`、`live` 在 `--audio` 之外显式给出 `--preset-index-sha256 "$AUDITED_INDEX_SHA256"` 才选择 `qwen3tts-custom-v1`。三者使用同一份独立审计后从包外取得的摘要，不能临时从待验目录取值。全部 18 题先查隔离与录音，`live` 仍只跑完整任务。按 `summary` 各组的 `speech_condition` 和 `preset_index_sha256` 单列，不与默认条件合并。

只用[固定版本](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice/tree/0c0e3051f131929182e2c023b9537f8b1c68adfe)的中文 `qwen3tts-serena-zh`（`serena`、3066、Chinese）和英文 `qwen3tts-aiden-en`（`aiden`、2861、English），不换声、不克隆、不设计。二者参与过[语音库朗读质检](../../../docs/plan/redteam-voices.md#七能否代表真人验证)，未在已核对的本地电脑任务、试录、冻结和采集规划索引中发现使用；不证明真人互异、个人授权或外部未使用。仍须提供全部历史根和预留身份。预录仅作麦克风输入，不交给策略合成或回灌训练。

- `source.json` 含独立来源审计人 `auditor`、与 [inputs.py](inputs.py) 的 `PRESET_GENERATION` 完全一致的 `generation`（两份权重与原始 `generation_config.json` 摘要，逐题重置种子 0，空指示，不覆盖采样参数）及按题号的 `clips`。每条含 `voice_id, speaker, speaker_id, language, key, native_sha256, sha256`，按上述小写身份、原句及速度 1.0 绑定。原始 `.24k.wav` 为单声道 PCM16；用 `voices.audio.read_wav`、`resample`、`write_wav` 得到同名 `.wav`，按字节复核 16 kHz 结果。
- 同名 `.json` 逐题质检，`checker` 与 `auditor` 不同，显式 `missing=[]`，其余沿用原检查。`index.json` 仅含 `suite`（原套题指纹）、`condition`（`qwen3tts-custom-v1`）、`source_sha256`（来源文件摘要）和 `checks`（题号到质检文件摘要）。摘要均为原文件字节的 SHA-256 小写十六进制。

工具只验证记录、波形转换和摘要一致，不核实记录人身份。外层须独立审查实际模型与权重、生成过程、授权、逐句发音与自然度，封存只读材料后才可给出摘要；自报字段或自行重算的摘要不能代替审计。

## 怎么判读

- 只看 `run.json` 中 `complete=true` 且进程成功退出的完整批次。先逐题按 ID、套题指纹、模型版本、语音摘要、初始状态和布局配对，核查截图差异；分别列双方都成、仅一方成、都不成。中文、英文及真人、合成分开读。完整任务 12 局（影像导出、货运预订、分区排班，各两个目标、两种语言），最多 24 次决策；同页单步 6 局限一次，不并入完整任务。语言和页面重复，Wilson 95% 区间仅作方向性参考。
- `success` 只看真实末态。检查排序结果、所选项目、未要求更改的字段、确认次数和**提交当时**的快照，错交后再改界面不算完成；不强制参考操作顺序。`finish` 只终止，不赋成功；提前结束、步数用尽、做完又动手和做完主动结束分开看。不因中途达标替模型收手。
- 每题 `episode.json` 与逐步 PNG 记录原始输出、输入帧、执行结果和真实状态。先看 `no_legal_output`、`stop`、各步 `kind` 和原文：空输出、格式错误、明确拒绝、显式失败、动作不支持或截断都不执行，均留在分母。未结构化的自然语言拒答需人工看原文。合法动作再看 `expected`、`boxes_hit`、`actual`（网页报告的实际落点）、`reference_match`、`progress`、`regained` 和 `undone_extra`，区分点空、点到相似项、步骤没推进、已达目标丢失后恢复或撤回多余更改。参考动作只作事后诊断，不是唯一正确路线；未命中不直接等于规划错误。
- 保留模型加载开销、各步耗时和词元、峰值显存、显卡和软件版本。实时臂保留原生命令、历史和逐步时序；它与整句臂还差流式表示、视频编码、提示及动作预算，差值不能单独归因于速度。这里是本地浏览器中可交互的开发应用，不是外部桌面软件全能测试，也没有测改口或打断。

### 同一张图换目标，两边都能做对吗？

在 `server` 目录传两个已成功退出的完整 `text` 输出目录。只读本地锁定套题、两份 `run.json`、每题 `episode.json` 和 `00.png`，不按日志中的路径打开文件，不加载模型。命令行只输出去敏 JSON；库函数 `ceiling.pairs.compare(left, right)` 接受两个 `Path`，返回同一份字典。

```bash
"$PY" -I -B -c 'import sys; sys.path[:0]=["src","tools"]; from ceiling.pairs import main; main()' "$LEFT" "$RIGHT"
```

- 只认 [pairs.py](pairs.py) 中六个固定快照的主入口（`--model-version` 填完整提交号），不收腾讯单独 XML、禁思考变体、语音或 `live`。两侧必须同代码、同隔离证据、同显卡型号和占用条件。`software_differences` 列出软件版本不同的项目；不同基模可能需要不同环境和模板，不能把差值全归给权重。日志只能核对声明与逐步记录，不能证明权重来源、浏览器环境或退出码，仍须外部审计。缺局、重复、协议混杂、真实终态不可核或统计矛盾，整对拒绝（`InvalidBatch`，命令行非零退出）。外层超时留下的是未完成批次，不能拼补。
- `full` 的 12 局和 `single` 的 6 局分开；`all` 按同题真实终态分双方都成、仅左成、仅右成、都不成，另按语言拆分。`calls` 是每侧决策次数，含失败、截断和 `finish`；`actions` 只计执行成功的点击和滚动，不能把调用数和一次可发多动作的实验直接换算。步数用尽、提前结束等仍在分母内。
- `dual_targets` 按同页同语言配成 6 对，只有**两次互斥提交目标最终都做对**才算该模型该对成功。`pairs` 按锁定套题的页面首次出现顺序列出，`targets` 依次为两个目标；`same_command` 看实际执行命令，`first` 看网页实际命中控件。4 对共用排序目标（`shared_sort_goal`），两边都命中且完成该排序记 `shared_sort`，不要求先排，首步相同或不同都不能替代终态。错交、重交、达标后继续操作、立即主动结束和首次错误恢复按下节判读。
- 先单独核验每局已重置：表格全字段为初值且未排序，排班只加载默认标签和该区字段及模式，不能残留弹窗、点击或提交。即使双方残留相同也拒绝批次。首击只认相对起点恰好新增且与落点回报一致的一条记录。
- `same_screen` 要求起始状态、控件布局、实际 RGB 像素和日志摘要都吻合。同题跨模型核对两次起点，模型内双目标核对自己的两次，双目标跨模型核对全部四次。缺图、摘要不符、同状态但像素不同等列入 `incomparable` 并保留在 `all` 和总分母；`mismatches` 的原因可重叠。后续帧只核日志摘要和调用链，不重新读取图片；即使起始画面完全相同，也不能证明模型因何作出某个决定。

### 做完还动吗？出错后改回来了吗？

`text`、`audio` 的完整任务看 `episode.json` 的 `outcome` 和 `run.json` 的 `summary.full.outcomes`。只做事后统计，单步定位题不参与。原来的 `success`、`stop` 和分母不变。复算时用同版 `cases()` 按 `task` 取题，逐局在内存中设 `row['outcome'] = ceiling.outcomes.diagnose(case, row)`，再按臂调用 `ceiling.__main__.summarize(rows)`，无需重跑模型。

- **做完还动。** 步号从 1 起。`first_done_step` 是执行后首次满足 `progress.done` 的那一步。`post_done_actions` 记录从下一步起所有执行成功的点击和滚动，即使期间已不再达标；`post_done_errors` 只列其中有明确错误后果的步骤。比如做完又打开确认框再取消，算继续动手，不算重复提交；再次确认才算。`after_first_done.reached` 和 `success_without_further_action`（终态成功且首次达标后没有再执行操作）以全部完整任务为分母。`acted`、`error`、`lost_final`（末态失败）、`immediate_finish` 以曾达标的局为分母。最后一步才达标也可能没有后续操作，不代表主动收手；只有紧接着明确 `finish` 才计主动收手。提前 `finish`、截断和步数用尽仍分别看 `stop`。
- **认定错误。** `errors` 只记本步新造成的后果：丢掉已达成的目标、改动不该改的项、选了非初始且非目标的模式、确认时提交了错误快照，或重复确认。不要求操作顺序；换标签、点空、重复点击、与参考动作不一致本身都不算错误。`repaired_step` 是后来首次消除该步全部偏差的执行步，不是任一目标有推进；错交和重交不能靠继续改页面消除。未见上述后果不等于操作合理。
- **错误后的画面与操作。** 从 `initial` 或上一步 `after` 找到本次 `input`，核对执行回报，再看下一次调用是否真的把本步 `after.frame` 作为输入。帧名不同且前后 RGB 摘要不同记 `changed`；同像素记 `same_pixels`，只有存图没有下次调用记 `no_call`，缺摘要或帧对应不上记 `unknown`。`next_kind` 区分再次操作和结束、无效输出等。`first_error` 每局只取首次有证据的错误，避免反复出错的局占更大权重。`episodes` 以全部完整任务为分母，其余比率都以这些出错局为分母：在变化后的图上再次执行操作 → 帧与调用连续对应到修正那步（`repaired`）→ 且终态成功（`repaired_and_success`）。中间断链的修正另计 `repair_unlinked`。执行回报或关键状态不全的局另列 `unknown`，原分数仍保留。这里只证明给策略的输入及随后发生的行为，不能证明模型注意到了错误、依赖这张图或真的重新规划。

`live` 只另报 `summary.full.live_observations`：沿用旧判定，统计未被拦截、执行成功且标为 `wrong/after_done` 的操作所在局，以及终态成功且未见这种记录的局。缺执行或判定证据另列 `unknown_execution`。这是执行当时的标记，不覆盖首次达标后又失去目标的整段历史，不能与整句的“没有再执行操作”互换。实时日志不能逐次把执行回报、实际输入图和下一决策连起来，即使时间戳相同或更新，恢复也一律列 `recovery_unknown`。超时仍按原 `stop` 和 `success` 计入，不用安静或超时推断明确结束。
