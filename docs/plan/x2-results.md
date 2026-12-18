# 级联路线的识别改进：方案、实测和推荐

[路线图](sota-plan.md) · [第一轮评测](eval1.md) · [错词分析](x2-asr-errors.md) · [级联后端](route-b-cascade.md)

日期 2026-12-18。代码在分支 `x2`（基于 `sd-server` 的 `054fbb0`）。识别实验在 opendive-gpu-2（asia-east1-a，g4-standard-48，一张 96 GB RTX PRO 6000），卡上只有本实验的进程，但几组识别评测有时并行（见第七节），所以只有第二节最后一张延迟表是独占测的。

## 一、结论

1. **推荐打开新加的 `--screen-words ocr`**（默认仍是关，等端到端验证）：说话开始时用 OCR 读当前画面，把屏幕上的短文字作为上下文交给 Qwen3-ASR，识别后再把"读音和屏幕上某个标签完全一样、写法不同"的片段换成那个标签。模拟管线的 270 段 Piper 录音上，关键词全对从 88.5% 升到 93.0%，整句一致从 79.6% 升到 87.8%；识别延迟不变；OCR 在 CPU 上和识别并行。
2. **识别模型不换。** Qwen3-ASR-1.7B 在中文和真人录音上都是测过的 6 个模型里最准的；Whisper large-v3 / turbo 只在 Piper 英文上略好，中文差很多，而且慢 2–6 倍。
3. **"整段识别代替流式"不需要做**：级联后端本来就是每次起草都整段重识别，没有用流式。第一轮评测里像"流式错误"的现象是说话中间的停顿把一句话切成两个回合，属于轮次判断，不在本任务范围（记在 [错词分析](x2-asr-errors.md) 第六节）。
4. **合成语音上的 73% 不代表真人更差。** 同一个识别模型在真人朗读（LibriSpeech、FLEURS）上的词错率和 Piper 相当或更低；Piper 中文声音的错词其他 4 个识别模型也全错，是这个声音的问题。真人的自然口语、口音、噪声、远场麦克风都没测到。
5. **推算**：级联加 Qwen3.8 的任务完成率从 71%（192/270）约升到 74–75%；识别完美时的上限约 78–80%。都是推算，要端到端验证（第六节）。
6. **没效果或做不了的**：给识别多送句首前的音频（已删掉这个选项）；Paraformer 热词（参数没生效，格式待确认）；n-best 和置信度（SGLang-Omni 0.3.0 的 Qwen3-ASR 不支持束搜索、贪心解码不回置信度）；低置信度时先问一句（拿不到可靠的置信度，用两个模型不一致当代理会在约三成的正确句子上误报）。

## 二、识别模型和录音条件

### 录音

| 名称 | 内容 | 段数 |
| --- | --- | --- |
| Piper 管线 | 90 个任务句子，用第一轮评测的两个 Piper 声音（en_US-lessac-medium、zh_CN-huayan-medium）重新合成，再模拟管线：16 kHz → 48 kHz → Opus 96 kbps（aiortc 的设置）→ 16 kHz，按 0.25 秒单元从第一个响度 ≥ 0.01 的单元切到最后一个有声单元后再加一个单元；3 种单元相位 | 每种语言 135（45 句 × 3） |
| Piper 干净 | 同样的合成，整段不经过管线 | 每种语言 45 |
| Kokoro | Kokoro-82M 的 4 个英文声音（af_heart、am_michael、bf_emma、bm_george，美式和英式）和 4 个中文声音（zf_xiaobei、zf_xiaoni、zm_yunjian、zm_yunxi）合成同样的句子；中文的 zf_xiaoni 声音本身质量差（Whisper 字错率 51%），中文表格去掉它，只用 3 个 | 英 180，中 135 |
| LibriSpeech | test-clean（CC BY 4.0，真人朗读英文小说）里随机 200 段 6 秒以内的，平均 3.9 秒 | 200 |
| FLEURS 英 / 中 | google/fleurs test（CC BY 4.0，真人朗读维基句子，中文里夹英文人名地名）各随机 200 段 10 秒以内，平均 7.6 / 7.8 秒 | 各 200 |

Common Voice 现在要登录 Mozilla 的数据平台才能下载，没有用；SLURP（真人说的家居助手指令）的音频许可证是 CC BY-NC，没有用；AISHELL-1 只有 15 GB 的整包，超过下载上限，没有用。下载合计约 1.2 GB。

### 指标

- **关键词全对**：每个任务写一张关键词表（例如 toast_undo_en 要有 undo，table_delete_zh 要有 郭靖），转写里关键词齐全才算对。在第一轮评测的 540 局上它和人工"意思有没有听错"的判断 537 局一致（[错词分析](x2-asr-errors.md) 第一节）。只用于任务句子（Piper、Kokoro）。
- **整句一致**：去标点、大小写、空白（中文繁转简）后和原文完全相同。对长句（FLEURS）很苛刻，只在同一组录音内比较。
- **词错率（英文）/ 字错率（中文）**：同样的规整，没有做数字和缩写的统一，所以数字写法（twelve / 12）也算错，各模型一视同仁。
- 置信区间是 Wilson 95%。Piper 和 Kokoro 的每个句子有 3 个相位或 4 个声音，不是独立样本，区间偏乐观。

### 主表（不加屏幕词）

关键词全对 / 词错率或字错率。

| 模型 | Piper 管线 英（135） | Piper 管线 中（135） | Kokoro 英（180） | Kokoro 中（135） | LibriSpeech（200） | FLEURS 英（200） | FLEURS 中（200） |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Qwen3-ASR-1.7B（现用） | 91.9% [86, 95] / 5.0% | 85.2% [78, 90] / 6.2% | 96.1% [92, 98] / 2.3% | 94.1% [89, 97] / 3.1% | 2.8% | 3.7% | **7.1%** |
| Qwen3-ASR-0.6B | 91.9% / 3.3% | 82.2% / 7.5% | 97.2% / 2.7% | 91.9% / 3.8% | 3.0% | 4.9% | 7.6% |
| Whisper large-v3 | 93.3% / 2.5% | 73.3% / 8.7% | 97.2% / 2.0% | 83.0% / 4.3% | 4.1% | 4.9% | 7.4% |
| Whisper large-v3 turbo | 95.6% / 1.9% | 74.1% / 9.7% | 94.4% / 2.3% | 78.5% / 5.2% | 4.9% | 4.8% | 8.1% |
| SenseVoice-Small | 84.4% / 7.0% | 61.5% / 9.4% | 76.1% / 6.3% | 87.4% / 3.7% | 5.3% | 8.0% | 7.6% |
| Paraformer-zh（只测中文） | — | 74.1% / 8.3% | — | 85.9% / 4.6% | — | — | 8.9% |

整句一致（只列现用模型）：Piper 管线 英 83.0%、中 76.3%；Kokoro 英 92.2%、中 88.9%；LibriSpeech 82.0%；FLEURS 英 56.5%、中 52.0%。

- 不指定语言（自动识别）。给 Qwen3-ASR 指定语言，准确率完全不变，每段快约 10 毫秒（26 对 36 毫秒）；但运行时不知道用户说哪种语言，没有采用。
- Whisper 用 transformers 的 `generate`（fp16，SDPA），没有用 CTranslate2 之类的加速实现，延迟偏高；但它的中文准确率不够，加速也不会改变结论。
- 没测：Qwen3-Omni 当识别器用（30B 模型，要再下 60 GB 以上；第一轮评测里直接听音频的旧默认在几个级联听错的任务上做对了，见错词分析第四节，算间接证据）、Parakeet（只有英文，要装 NeMo）、FireRedASR。

### 延迟和显存（独占，80 段 Kokoro：45 段英文、35 段中文）

| 模型 | 每段耗时 中位 / p90（毫秒），英 | 中 | 显存 |
| --- | --- | --- | --- |
| Qwen3-ASR-1.7B（SGLang-Omni，HTTP） | 31 / 44 | 35 / 48 | 服务进程 10.6 GB（`--mem-fraction-static 0.08` 的静态池，含权重 4.4 GB） |
| Qwen3-ASR-0.6B（同上） | 约 27 / 36（非独占） | 约 29 / 38 | 10.3 GB（同一比例） |
| Whisper large-v3 turbo | 70 / 81 | 81 / 98 | 1.6 GB（进程内峰值） |
| Whisper large-v3 | 152 / 188 | 202 / 259 | 3.4 GB |
| SenseVoice-Small | 24 / 25 | 25 / 25 | 0.9 GB |
| Paraformer-zh | 36 / 43 | 41 / 47 | 1.0 GB |

## 三、方案逐个

### ① 整段识别代替流式 —— 现状已经是

`HttpTranscriber` 每次起草把从第一个有声单元起的全部音频整段发给 `POST /v1/audio/transcriptions`；第一轮评测识别耗时中位 41 毫秒。gpu-lab 报告里"流式把菜单识别成菜，但"是实时 WebSocket 接口的实验，级联后端没用它。不需要改。

### ①' 给识别多送句首之前的音频 —— 没效果，已删

假设：0.25 秒单元的响度门限可能把很轻的词头切掉。做法：识别时多送门限前 0.25 或 0.5 秒的音频。Qwen3-ASR-1.7B，Piper 管线每种语言 135 段：

| | 英 关键词全对 / 词错率 | 中 关键词全对 / 字错率 |
| --- | --- | --- |
| 不多送 | 124 / 5.0% | 115 / 6.2% |
| 多送 0.25 秒 | 126 / 4.1% | 114 / 5.6% |
| 多送 0.5 秒 | 126 / 3.0% | 113 / 5.6% |

变化在两个方向都有（"goodbye"变对，"rows"变成"Rose"），是识别器对切点敏感的正常波动；Whisper 和 SenseVoice 上也没有改善。模拟显示门限只在 6% 的录音-相位组合里切掉 30 毫秒以上。这个选项先加进代码，数据出来后删掉了（提交 `8f64a14`）。

### ② 换识别模型 —— 不换

见第二节主表。Qwen3-ASR-1.7B 中文在所有录音条件下最好，真人英文（LibriSpeech、FLEURS 英）也最好；Whisper 只在 Piper 英文上关键词多对 2–5 段（135 段里），但 Piper 中文少对 15–16 段。0.6B 英文持平、中文差 2–3 个点，同条件下每段只快约 9 毫秒，不值得换。

### ③ 屏幕文字：识别上下文 + 读音纠错 —— 有效，已实现为选项

**实现**（`server/src/sd_server/cascade/screen_words.py`，`--screen-words ocr`）：

- 说话开始（第一个有声单元）时，后台线程用 RapidOCR（PP-OCR 的 ONNX 版，CPU）读当前画面；同时只有一个读取在跑。
- 起草时 `HttpTranscriber` 把屏幕上的短行（每行不超过 24 个字符，去掉纯数字和价格，去重，最多 60 行，逗号分隔）放进转写请求的 `prompt` 字段；SGLang-Omni 把它作为 Qwen3-ASR 的上下文（系统提示）。OCR 还没读完就最多等 0.1 秒，再不行就不带上下文。
- 识别完后再做读音纠错：屏幕上的短标签（1–4 个英文词或 2–6 个汉字，不含数字）和转写里同样长度的片段（英文还试多一个或少一个词）比读音——中文用不带声调的拼音，英文用一个粗略的拼写转读音规则——**读音完全相同、写法不同**才替换（"And do"→"Undo"，终止→重置，工自→工资，车校→撤销）。已经是屏幕上词的片段、只差词尾的（Calculate / Calculator）不换。
- 记录：每个识别步骤的 `heard`（原始转写）、`said`（纠正后）、`swaps`（替换了什么）、`screen_read`（这次用到的 OCR 起止时刻）。

**效果**（Qwen3-ASR-1.7B，OCR 用的是 90 个任务页面在 1280×720 下的截图；文件管理器和编辑器任务没有截图，用的是它们列出的文件名和初始内容）：

| 条件 | Piper 管线 关键词全对（270） | 整句一致（270） | Kokoro 关键词全对（315） |
| --- | --- | --- | --- |
| 不用 | 239 = 88.5% [84%, 92%] | 215 = 79.6% [74%, 84%] | 300 = 95.2% [92%, 97%] |
| 只做读音纠错 | 247 = 91.5% [88%, 94%] | — | — |
| 只给上下文 | 245 = 90.7% [87%, 94%] | — | — |
| 两者都做（实现的做法） | **251 = 93.0% [89%, 95%]** | **237 = 87.8% [83%, 91%]** | **305 = 96.8% [94%, 98%]** |

- 同一批录音成对比较：只给上下文，720 段（Piper 管线、Piper 干净和 Kokoro）里 15 段由错变对、1 段由对变错（在多送音频的变体里还见到"报告"→"宝高"、"郭靖"→"郭晶"这类，说明上下文偶尔把屏幕外的词往屏幕词上拉）。读音纠错在 5 个模型、9 组输出共 4,320 段转写上改动了 181 段（4%），**没有一段由对变错**；在第一轮评测的 540 局真实转写上改对 16 局，也没有改错。
- 上下文的格式有影响：一行一个时，有一段中文被模型直接译成了英文；逗号分隔的 720 段里没有出现。
- 和画面无关的上下文不伤害普通识别：真人录音每组 40 段配一个随机任务页面的屏幕词，词错率 FLEURS 英 3.9% → 4.3%、FLEURS 中 9.5% → 9.5%、LibriSpeech 2.3% → 1.9%（方向性）；纯静音、噪声、短促的咔哒声各 10 段，带不带上下文都输出空文字，没有"读出"屏幕词。
- 延迟：带上下文的识别中位 35 毫秒，不带 36 毫秒，没有差别。OCR 在 gpu-2（48 核 CPU，空闲）上每帧中位 179 毫秒、p90 497 毫秒、最大 1,024 毫秒；在本机 16 核上中位 309 毫秒。它从开口就开始读，用户说完一句至少 0.5 秒才起草，多数时候来得及；来不及时最多多等 0.1 秒。和桌面、浏览器共用 CPU 时会更慢，要在端到端里看 `screen_read`。
- **管不到的**：屏幕上没有的词（buy milk、wireless mouse、改名的目标 todo / 待办）、不在当前画面里的（页面底部的"同意"、表格下面的"郭靖"）、Piper 把整段读糊的（姓名填王芳 → 新民田王方）。在第一轮评测关键词错的 73 局里约占 40 局。
- 依赖：`pypinyin`（加入 `dev` 附加依赖，跑中文的测试要装）和 `rapidocr_onnxruntime`（新的 `screen-words` 附加依赖，约 60 MB，带 onnxruntime 和 OpenCV）。

### ④ 让执行器看着屏幕纠正识别文字 —— 只设计，没实现

最直接的做法是在执行器的输入里说明"这段文字来自语音识别，可能有同音错，按屏幕上的内容理解"，或附上 n-best。前者要改执行器提示词，按分工不归本任务（x1、x3 在改）；后者拿不到：SGLang-Omni 0.3.0 对 Qwen3-ASR 不支持束搜索（`beam_width > 1 requires a beam-search capability`），贪心解码的回复里也没有概率。间接证据：第一轮评测里直接听音频、同时看着屏幕的 Qwen3-Omni 在 form_reset_zh（3/3 对 0/3）、table_sort_zh（3/3 对 1/3）、toast_undo_en（2/3 对 0/3）上比级联好。建议由改提示词的人在同一套端到端里加一组"提示词加一句识别可能有同音错"的对照（第六节第 5 项）。

### ⑤ 识别没把握时先问一句 —— 不推荐

现在拿不到识别置信度（同上）。代理信号"Qwen3-ASR 和 Whisper turbo 的转写不一致"：在 630 段（Piper 管线和 Kokoro）上，抓到 54 段关键词错里的 40 段，但同时在 576 段正确的里误报 172 段（30%）；收紧阈值后抓到的错误掉得比误报快。照这个信号问用户，约三分之一的请求会多问一句，体验上不可接受。

## 四、推荐配置

| 项 | 推荐 | 现在的默认 | 说明 |
| --- | --- | --- | --- |
| 识别模型 | Qwen3-ASR-1.7B，自动识别语言 | 同 | 不换 |
| `--screen-words` | `ocr` | `off` | 需要 `pip install "sd-server[screen-words]"`（或 `pypinyin rapidocr_onnxruntime`）；端到端验证后再改默认 |

用法：`python -m sd_server --backend cascade ... --screen-words ocr`；成绩单测试台用 `--cascade '{"chat_url": ..., "screen_words": "ocr"}'`；闭环工具 `python -m cascade.worker ... --screen-words ocr`。

## 五、推算的任务完成率（不是实测）

| 做法 | 级联加 Qwen3.8 任务完成 |
| --- | --- |
| 第一轮评测实测 | 192/270 = 71.1% |
| 把第一轮评测的真实转写过一遍读音纠错（OCR 屏幕词），被改对的 8 局按同任务听对时的成功率计 | 约 200/270 = 74.1% |
| 按模拟管线上"两者都做"让关键词错误减少 39%（31 → 19 段）折算：第一轮评测关键词错 35 局 × 39% ≈ 14 局改对，每局成功率从 8.6% 升到 80.4% | 约 202/270 = 74.8% |
| 识别完全听对（上限，见错词分析第四节） | 约 211–215/270 = 78–80% |

这几行都假设"听对之后的成功率等于同任务听对时的成功率"，样本小（每个任务 3 遍、同一段录音），只能看量级。级联加 Omni 执行器同样做法约 49.6% → 51%。

## 六、端到端验证清单（需要 gpu-4 和 Qwen3.8，由主 agent 排队）

目的：在同一份代码、同一次服务里比"关"和"开"屏幕词，看任务完成率和延迟。x1、x3 也在改提示词和计时，**对照组和实验组必须用同一个提交**。

```
# 0. 本机：把 x2 分支（或合并后的提交）的 server/ 拷到 gpu-4，记下提交号
git -C ~/workspace/opendive archive x2 server | gcloud compute ssh opendive-gpu-4 --zone europe-west4-a --project paddock-staging-261123 \
  --command 'rm -rf /home/user/work/x2e2e && mkdir -p /home/user/work/x2e2e && tar x -C /home/user/work/x2e2e'
# 1. gpu-4：装依赖（只进闭环测试台的环境）
/home/user/work/trackH/venv/bin/pip install pypinyin rapidocr_onnxruntime
# 2. 起服务（同 eval1 的 phase_b.sh）：先识别、再 Qwen3.8 加 MTP
cd /home/user/work/gpulab && FRAC=0.08 bash scripts/serve_asr.sh && FRAC=0.6 bash scripts/serve_qwen38.sh \
  --speculative-algorithm EAGLE --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tokens 4
# 3. 跑：同一次服务内，对照、实验、对照（时间够再跑第二个实验）
. /home/user/work/eval1/env.sh; export E=/home/user/work/x2e2e SD_VERSION=<提交号>; cd $E/server; export PYTHONPATH=$E/server/tools:$E/server/src
B='"chat_url":"http://127.0.0.1:28903/v1","chat_model":"qwen38","asr_url":"http://127.0.0.1:28902/v1","asr_model":"Qwen/Qwen3-ASR-1.7B"'
GPU="RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4), only this run on the card"
$PY -u -m bench.run_scorecard $E/res/ctrl1 --backend cascade --cascade "{$B}" --parts s2 --s2-reps 3 $CL --gpu "$GPU" --label "x2 control"
$PY -u -m bench.run_scorecard $E/res/ocr   --backend cascade --cascade "{$B,\"screen_words\":\"ocr\"}" --parts s2 --s2-reps 3 $CL --gpu "$GPU" --label "x2 screen words"
$PY -u -m bench.run_scorecard $E/res/ctrl2 --backend cascade --cascade "{$B}" --parts s2 --s2-reps 3 $CL --gpu "$GPU" --label "x2 control again"
# 4. 反应速度和"画面快速变化"不能变差：两组各跑一次
$PY -u -m bench.run_scorecard $E/res/ctrl_s1s3 --backend cascade --cascade "{$B}" --parts s1,s3 $CL --gpu "$GPU" --label "x2 control"
$PY -u -m bench.run_scorecard $E/res/ocr_s1s3  --backend cascade --cascade "{$B,\"screen_words\":\"ocr\"}" --parts s1,s3 $CL --gpu "$GPU" --label "x2 screen words"
# 5.（可选，给改提示词的人）同样的 ctrl / ocr，加一组 --cascade 里换成"提示词说明识别可能有同音错"的版本
# 6.（可选，合成多样性）把 --clips 换成 Kokoro 合成的任务句子 ~/workspace/gpu-lab/x2/clips_kokoro_s2/（index.json 格式，英 af_heart、中 zm_yunjian，只有 90 个任务句子、没有 S3 的插话句），先 --s2-reps 1 冒烟
# 7. 本机读数（结果拷回 ~/workspace/gpu-lab/<名字>/ 后）
python3 -I ~/workspace/gpu-lab/x2/scripts/e2e_readout.py RES/ctrl1 RES/ocr RES/ctrl2
```

**读什么指标、预期：**

| 指标 | 从哪来 | 对照（第一轮评测的数） | 预期（推算） |
| --- | --- | --- | --- |
| 任务完成 | 成绩单 S2 | 71.1%（192/270） | 约 74–75%；差距只有 10 局左右，270 局的置信区间约 ±5 个点，**一次运行很可能分不出来**，要看两次对照夹一次实验的一致性，再看下一行 |
| 关键词全对的局 | `e2e_readout.py` | 235/270 = 87.0% | 约 92%（+约 14 局），这一项比任务完成灵敏 |
| 关键词对时 / 错时的成功率 | 同上 | 80.4% / 8.6% | 不应明显变化；如果"对时"下降，说明纠错把别的东西改坏了，查 `swaps` |
| 有替换的局数、替换内容 | `e2e_readout.py`、轨迹里的 `swaps` | 0 | 约 4%（第一轮评测转写回放时 540 局改了 20 局）；逐条看有没有改错 |
| OCR 来不及的步骤 | `screen_read` 的结束晚于 `started` 的个数 | — | 少于一成；多的话说明 CPU 被桌面和浏览器抢，考虑把 OCR 放到 GPU |
| 识别耗时、识别到执行开始的间隔 | `e2e_readout.py`（`asr_ms`、`transcribed → exec_started`） | 41 / 98 毫秒；1.9 毫秒 | 不变 |
| 反应速度（S1）、画面快速变化（S3 ⑥） | 成绩单 | 562 毫秒；6/15 | 不变差（OCR 占 CPU 是唯一可能的代价） |

## 七、条件、版本、机时

- 软件：SGLang-Omni 0.3.0（SGLang 1.0.0、torch 2.14.1）；Qwen3-ASR-1.7B 版本 `7278e1e`，Qwen3-ASR-0.6B 取当天 main；Whisper 和 FunASR 一组用 torch 2.8.0+cu128、transformers 5.27.1、funasr 1.4.29；RapidOCR `rapidocr_onnxruntime` 1.4.4；Kokoro-82M（hexgrad，CPU 合成）。
- **新坑：** 新装的 SGLang-Omni 0.3.0 拉进来的 `nvidia-cuda-nvcc` 13.5 和 `nvidia-nvvm` 13.5 都要降到 13.0.88（只降 nvcc 会报 "Unsupported .version 9.5"），再重建 `cuda13/`。gpu-4 上的旧环境不受影响。
- 机时：opendive-gpu-2 13:14:29Z 开机，14:26:52Z 停机，约 1 小时 12 分钟；装环境和下载约占前 45 分钟。识别评测之间有并行（Whisper、SenseVoice、Paraformer 的一些运行和 Qwen3-ASR 的运行重叠），所以第二节主表里的耗时只看量级，延迟以独占的那张表为准。结束时 TERMINATED。
- 原始结果、脚本、日志在仓库外：`~/workspace/gpu-lab/x2/`（`res/` 每个模型每段录音一行，`scripts/` 分析脚本，`remote_back/` 远端脚本和日志，`machine_time.log`）。

## 八、局限

- 任务句子的录音全是合成的：Piper 只有两个声音，Kokoro 八个；真人录音（LibriSpeech、FLEURS）是安静环境下的母语朗读，不是对电脑说话的口语，没有口音、噪声、远场麦克风、中英混说的指令。"桌面指令词汇"只在合成语音上测了，"真人"只在通用句子上测了，两者没有交叉。
- 屏幕文字来自任务页面在打开时刻的截图；真实桌面上字更多、更小、会变化，OCR 的错字和漏字会更多。读音纠错在真实转写上没有改错过，但设计时看过第一轮评测的转写（规则是通用的，可那批数据不算独立验证）；在新录音和其他模型的输出上也没有改错，这一部分是独立的。
- 关键词表和"意思是否听错"的人工判断是同一个人做的。
- 推算的任务完成率只是量级；真正的数要看第六节的端到端。
- 测试：`test_cascade_backend.py::test_every_stage_of_a_committed_step_is_stamped_in_order` 偶尔失败（"released"和"ended"两个时刻的先后），在 `sd-server` 原样代码上也能复现（6 次 2 次），不是本分支引入的，待确认。
