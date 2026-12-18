# 路线 B：级联后端（`--backend cascade`）

[路线图](sota-plan.md) · [调研结论（组合一）](scout-2026-12-18.md) · [部署和运行清单](../../server/tools/cascade/README.md) · [服务端说明](../../server/README.md)

## 一、目标

把调研结论里的"组合一"做成 sd 服务端的一个后端：流式语音识别，加 Qwen3.8-27B 关掉思考当执行模型（一行一个动作，一步最多流式 4 行），加 Holo-3.1-4B 定位，加规则"反射层"。客户端协议、会话、引擎、指令语言、定位器全部沿用，其他后端的行为不变。

状态：代码和测试完成（全部用假的识别服务和假的 OpenAI 兼容服务）；**还没有在显卡上跑过**，第七节是上机要验证的清单。

## 二、一次请求怎么走

```
麦克风音频（WebRTC）──► 引擎每 0.25 秒一个单元 ──► CascadeBackend.prefill：存最新一帧；有声就喂给识别的 Utterance
                                                     │
                       静音满 0.25 秒（DraftGate 说"起草"）
                                                     ▼
                     起草步骤（独立线程）：识别整段话 ──► 命中反射规则？──是──► 规则里的指令行
                                                     │否
                                                     ├──► 执行模型（文字 + 最新一帧 + 8 轮历史）流式出指令行
                                                     └──► 裁判（读识别出的文字，一个词：complete / unfinished）
                                                     ▼
                     Router：第一行之后，say 立即放出，其余扣住
                                                     ▼
                     DraftGate 说"提交"（裁判说完整且静音够 --turn-seconds；或静音满 --turn-patience）
                                                     ▼
                     扣住的行按顺序交给引擎 ──► commandlang 解析 ──► 引擎（要定位的先过 Holo）──► computer.commands
```

- 用户在提交前又开口：起草作废，它的识别、裁判、执行请求立刻取消（关闭连接）；同一段话继续累积，下次起草重新识别整段。
- 提交后执行模型还在写：每个单元最多花 `slice_seconds`（0.2 秒）把新到的行交出去就返回，让下一个单元能听到新的语音。这时用户开口，没写完的行作废，请求取消；已经交出去的行已经发给客户端，留在历史里；下一次调用会带上一句"用户又说话了，你没写完的指令已丢弃"。
- 指令执行结果回来（`computer.command.results`）：上一回合没有以 `finish` 或 `none` 结束、也不是反射规则时，用新的一帧、结果文字和历史再调一次执行模型，同样流式、同样可被新语音打断。
- 客户端接管（`audio_clear` 或 `interrupted` 回执）：取消所有在跑的步骤，下一次调用带上现有的"用户接管了"一句（`model/turn.py` 的 `INTERRUPTED`）。

## 三、接口

代码在 `server/src/sd_server/cascade/`。

| 模块 | 接口 | 说明 |
| --- | --- | --- |
| `asr.py` | `Transcriber.open() -> Utterance`；`Utterance.feed(audio, speech)`、`partial()`、`stable(token) -> Transcript`、`close()` | 一段话一个 `Utterance`。后端从第一个有声块起把每个 16 kHz 单声道块喂进去并标明是不是语音。`stable` 给出"到目前为止"的文字，这是投机结果：之后再喂进语音就作废，下次重新识别；之后只喂静音就复用（起草和提交共用一次识别）。`HttpTranscriber` 调 OpenAI 转写接口 `POST /v1/audio/transcriptions`（SGLang-Omni、vLLM、`qwen-asr-serve` 都提供），每次把整段话重新识别一遍，因为 Qwen3-ASR 走 HTTP 时没有可续的增量状态 |
| `judge.py` | `judge(said, audio, token) -> bool` | `TextJudge`：把识别文字发给执行模型所在的服务，关思考，最多 3 个令牌，读 complete / unfinished。`AudioJudge`：沿用 Qwen3-Omni 后端的音频裁判，需要一个能听音频的模型。反射规则命中或识别为空时不调裁判，直接算完整 |
| `executor.py` | `Executor.stream(system, said, frame, texts, history, token, mark) -> Iterator[str]` | 流式调用 OpenAI 兼容的聊天接口。输入：`The user said: …` 加结果文字、最新一帧（最长边缩到 1280，JPEG）、最近 8 轮文字历史（不带旧截图）。默认请求带 `chat_template_kwargs: {enable_thinking: false}`、温度 0、`max_tokens` 192。只把完整、合法的指令行（带换行）交出去：跳过客套话、代码围栏、列表编号、`<think>…</think>`；被 `max_tokens` 截断的半行丢弃；流正常结束时没有换行的最后一行照常解析；第 4 行（`--exec-lines`）或首行 `none` 之后关掉请求 |
| `prompt.py` | `executor_prompt(lines, described)`、`TEXT_JUDGE_PROMPT` | 两种指点：默认写 0..1000 网格坐标；加 `--grounder-url` 时改为写带引号的描述，由现有定位器在起草所用的那一帧上找位置。执行端两种写法都接受 |
| `reflex.py`、`reflex_rules.json` | `Reflex.match(said) -> Hit \| None`，`fired(hit)` | 规则表是数据。文字先做 NFKC、小写、去标点、去掉"请 / 帮我 / please / 一下 / 吧"之类前后缀，再要求整句匹配某条规则；更长或不同的话一律交给模型。规则的输出是指令语言的行，和模型的行走同一条门控、解析、`computer.commands` 路径。现有规则：上下滚动、"再多一点"（15 秒内重复上一次滚动）、回车、Esc、Tab、复制、粘贴、撤销、重做、全选、保存、新标签页、打开白名单应用（Spotlight 打开）。`--reflex off` 关掉 |
| `calls.py` | `Token.cancel(reason)`，`Call` | 每个步骤一个取消令牌。取消时直接关闭它名下所有请求的套接字，阻塞在连接或读取上的线程立刻醒来，服务端看到连接断开就中止生成 |
| `backend.py` | `CascadeBackend`（实现 `StreamingBackend`），`cascade_backend(...)` 工厂 | 见第二节；`trace` 每个步骤一条记录 |
| `fake.py` | `FakeTranscriber`、`FakeOpenAI` | 测试和无卡运行用的假服务：本地 HTTP 服务按脚本流式返回（可插入停顿），记录请求和被客户端提前关闭的流 |

**埋点。** `backend.trace` 里每个步骤一条 `{"kind": "step", "source", "said", "reply", "outcome", "judged", "asr_ms", "judge_ms", "times": {...}}`。`times` 是墙钟时间：`speech_end`（最后一个有声单元的结束）、`started`（静音确认，开始起草）、`transcribed`、`judged`、`exec_started`、`first_token`、`first_line`、`committed`、`released`（第一行交给引擎）、`cancel_requested`、`ended`。取消延迟是 `ended − cancel_requested`。闭环工具把它写进每个回合的 `model_calls`，和回合的 `speech_end` 同一个时钟，分解脚本在部署清单里。

## 四、和现有后端的关系

- **沿用：** 引擎、会话、协议、`commandlang` 解析器、定位器（`grounding/`）、`turn_policy.DraftGate`（含 patience）、`gated_turn.Router`（按首行定 verdict、按动词扣行）、`INTERRUPTED`。门控参数和 Qwen3-Omni 默认做法一样：静音 0.25 秒起草，`--turn-seconds` 放行，`--turn-patience`（默认 2.5 秒）兜底，8 秒没新话放弃。
- **新写、没有复用 `GatedTurnBackend` 本身：** 它的草稿以音频为输入、历史里存音频、取消只在下一块文字到来时生效、提交后在一个单元里阻塞到流结束。级联需要文字历史、能立刻取消的请求、提交后还能被新语音打断的流，所以单写了一个状态机，但轮次规则和它保持一致。
- **没改的文件：** 其他后端、引擎、会话、`model/` 下全部文件。改动的旧文件只有 `__main__.py`（加 `--backend cascade` 和它的开关）、`pyproject.toml`（打包规则表）、`server/README.md`（后端表加一行）。
- **闭环工具：** `server/tools/cascade/worker.py` 把 `closed_loop.worker` 的后端和系统提示换成级联的，其余参数照传，不改 `tools/closed_loop/`。

## 五、开关

| 开关 | 默认 | 含义 |
| --- | --- | --- |
| `--chat-url`、`--chat-model` | — | 执行模型（也是文字裁判）的 OpenAI 兼容地址和模型名 |
| `--chat-extra` | `{"chat_template_kwargs": {"enable_thinking": false}}` | 合并进每个聊天请求的 JSON |
| `--exec-lines` | 4 | 一次调用最多几行 |
| `--asr-url`、`--asr-model`、`--asr-language` | `http://127.0.0.1:30001/v1`、`Qwen/Qwen3-ASR-1.7B`、自动 | 识别服务 |
| `--judge` | `text` | `text` / `audio`（配 `--judge-url`、`--judge-model`）/ `off`（只等静音窗口） |
| `--reflex`、`--reflex-rules` | `on`、内置表 | 反射层 |
| `--turn-seconds`、`--turn-patience` | 0.5（建议 0.25）、2.5 | 同 Qwen3-Omni 后端 |
| `--grounder-url` | 无 | 有它时提示词改为描述写法，Holo 定位 |
| `--screen-words` | `off` | `ocr`：开口时用 OCR 读画面，屏幕短行作为识别上下文，识别后把读音和屏幕标签相同的片段换成标签（[x2-results.md](x2-results.md)）；要装 `screen-words` 附加依赖 |

## 六、已知风险

- **延迟地板。** 静音确认 0.25 秒（单元量化，最多再晚 0.25 秒）+ 整段识别 0.11–0.45 秒 + 裁判（和执行并行，但放行要等它）+ 执行首行约 0.2 秒（SGLive 在 H200 上一步 228 毫秒）。说完到第一条指令预计 0.7–1.1 秒，压不到 0.5 秒以下。
- **整段重识别。** 每次起草都把整段话重新识别；话越长越慢，用户中途停顿几次就识别几次。SGLang-Omni 的实时 WebSocket（`/v1/realtime?intent=transcription`）能边听边出可修订的部分结果，可以写成第二个 `Transcriber` 实现。
- **文字丢语气。** "说完了吗"只看文字：语调、拖长音看不到；识别结果可能给没说完的半句也加上句号（未验证）。裁判的错误率要重新测，不能沿用音频裁判约十分之一的数字。
- **关思考后的执行质量未知。** 84.3 的 OSWorld 成绩是作者自报，没说开没开思考；多步任务里会不会循环、做完不收手，要在闭环上测。
- **识别错词直接变成错动作。** 比如把"搜索 vLLM"识别成"LLM"（SGLive 评论里报告过）。反射层只认整句，错词多半落到模型那边。
- **反射层误触发。** 规则保守，但"保存""复制"这类单词在别的语境里也可能只是在说话；Spotlight 打开应用依赖 macOS 的 cmd+space。
- **多行一次写完的风险。** 4 行里后面几行是按第一行之前的画面写的；画面变了它们照样执行。SGLive 在执行器里遇到滚动、回车、打开应用会提前结束这一步，我们目前只限制行数。
- **长会话。** 历史只留 8 轮文字，不带旧截图；没有做更长的摘要。
- **显存估算没上机。** 三个进程共卡时 SGLang 静态池的分配依赖启动顺序，算法是推断。

## 七、需要显卡验证的清单

1. 三个服务按部署清单在一张 96 GB 卡上同时起来：实际显存、KV 令牌数、`--mem-fraction-static` 是否要调。
2. 关思考是否生效：流里没有思考内容；首个令牌时间和每步时间（对照 SGLive 的 94 毫秒和 228 毫秒）。
3. Qwen3-ASR 转写接口的实际返回格式（是否带 `language …<asr_text>` 前缀）、1–5 秒话的识别耗时、中英文准确率。
4. 文字裁判：在 F 轨的停顿、半句、改口场景上的正确率和耗时，对照音频裁判。
5. 说完到第一条指令落地的延迟分解（按第三节的埋点），p50 和 p90。
6. 取消：新语音到请求真正被服务端中止的时间；被取消的请求是否真的释放了 GPU。
7. 执行质量：闭环 S2 冒烟（先 `--reps 1`），再和 Qwen3-Omni 默认做法同台比成功率；`--exec-lines 1` 和 4 的对比。
8. 反射层：命中率和误触发，在真实识别文字上（不是我们写的标准句子）。
9. 描述写法加 Holo 定位，对照网格坐标写法的点中率。
10. 多路会话：一张卡能撑几路（S4）。

## 八、待确认的设计取舍

- **识别接口按"整段重识别"实现。** `Utterance` 是按块喂入、可出部分结果的形状，但现在唯一的实现每次都重识别整段。是否值得先做实时 WebSocket 版，要看第 3 项的识别耗时。
- **裁判默认用文字、发给执行模型所在的服务。** 省了一个模型，但多一次请求；另一个选择是让执行模型第一行自己判断（SGLive 的做法：去掉单独路由，连同另两项改动，说完到第一个动作从 2–3 秒降到约 1 秒），可以用现有 `DraftGate(use_verdict=True)` 接上，没有做。
- **反射命中直接算"说完了"，不再问裁判。** 规则要求整句匹配，所以默认它是完整的；用户在"往下滚"后停顿再补"到底部"时，会先滚一次。
- **提交后的流可被新语音打断。** 这和 Qwen3-Omni 后端（提交后一直跟到流结束）不同；代价是一声咳嗽也会让一步里没写完的行作废。
- **停止策略（`--stop loop` 等）没有接到级联后端。** 等闭环数据说明需要再加。
