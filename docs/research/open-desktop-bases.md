# 全双工桌面模型：先比较谁能把事做对

**首轮测 Qwen3.8-27B、UI-Mate-27B、Gemma 4 12B Unified。** 我会先押 UI-Mate 的桌面能力：有跨应用、无示范、核验最终状态的证据。最可能推翻它的是：给足时间后，通用 Qwen 更会处理歧义、失败恢复和收手；或 Gemma 在这些任务上不落后，且换真人语音仍能做对。那就分别改从通用视觉或原生音画起步。MiniCPM 只作现有基线。

截至 2026-12-19，仅查公开资料，未下载权重或实测。下列模型链接固定到所查版本。外部成绩是原作者或第三方报告，不是 OpenDive 成绩；未披露的实际样本、重复次数、显卡独占情况、运行版本和置信区间均待确认，不从四舍五入的均分反推成功次数。

## 三个不同的问题

**桌面专项训练能否解决长任务？** [tencent/UI-Mate-27B](https://huggingface.co/tencent/UI-Mate-27B/tree/3ade2378fc84032d5017c1a9c93c4eaa77d65e57)（[论文](https://arxiv.org/abs/2608.15930)与[权重上传](https://huggingface.co/tencent/UI-Mate-27B/commits/main)均为 2026-08-16，首次公开时刻待确认）从 Qwen3.6-27B 做示范监督微调，再在可执行桌面做在线强化学习。选普通版，不用 `democua`。指令、截图、交互历史进，结构化键鼠动作出。

- [论文表 2 与 §7.1.3](https://arxiv.org/html/2608.15930v1#S7.T2)：OSWorkerBench 的 100 个任务、无示范、最多 200 步，严格成功率 UI-Mate 为 41.00%，Qwen3.6 为 23.33%；前者保留思考历史，基线沿用各自的交互配置，不是只换权重。OSWorld-Verified 用官方 Docker/AWS 环境和判分器，不能把 200 步套过去。未找到这个权重独立的单点定位成绩。
- [腾讯参考实现](https://github.com/Tencent/UI-Mate/blob/1cb9e1e44ce856e23b593992b02efbd489943fcb/agents/ui_mate_agent.py#L529-L534)将截图尺寸对齐到 32 的倍数，保留首帧、默认共 5 图；XML 坐标 0–999，按原宽高除以 999，端点要检查越界。直接保留模型发出的 `call_user`，不要照搬[把提问折成结束或失败的规则](https://github.com/Tencent/UI-Mate/blob/1cb9e1e44ce856e23b593992b02efbd489943fcb/agents/ui_mate_agent.py#L689-L716)。

**新一代通用模型能否胜过专项版？** [Qwen/Qwen3.8-27B](https://huggingface.co/Qwen/Qwen3.8-27B/tree/37561816e66b5b9153b1b64c10968c18c1e6f4a0)（[2026-08-14 发布](https://github.com/QwenLM/Qwen3.8/blob/main/README.md#L48-L50)）。与 UI-Mate 同属 `Qwen3_5ForConditionalGeneration`，均为视觉编码器加稠密语言主干，交替使用门控增量网络和完整注意力；**都不接收原生音频**。Qwen 的音频占位符不是听觉编码器。

[GUI-JEV 论文表 1](https://arxiv.org/html/2611.35786v1#S6.T1)另测 Qwen3.8：ScreenSpot-Pro 74.89（[原集](https://arxiv.org/html/2504.07981v1)为 1,581 条指令，单截图预测点是否落入目标框），OSWorld-Verified 60.11。是否全量、缩放、工具与步数未核清；[Qwen 卡](https://huggingface.co/Qwen/Qwen3.8-27B/blob/37561816e66b5b9153b1b64c10968c18c1e6f4a0/README.md)也未说明其 OSWorld 成绩是否只用截图。两者都不能当作我们的完成率或排名依据。

**不经过转写，模型能否听懂要点哪个？** [google/gemma-4-12B-it](https://huggingface.co/google/gemma-4-12B-it/tree/43c9d014b231474fa7212dbb48a762566c2b255d)（[2026-06-03 发布](https://blog.google/innovation-and-ai/technology/developers-tools/introducing-gemma-4-12b/)）把图块和波形直接投影到同一语言主干。选 12B 而非不带音频的 26B/31B。**只输出文本，未证明能边听边操作，更没有原生语音回复。** 未找到该版本可靠的单点和多步桌面成绩。

[谷歌模板](https://huggingface.co/google/gemma-4-12B-it/blob/43c9d014b231474fa7212dbb48a762566c2b255d/chat_template.jinja#L331-L341)允许同条消息按序放图和声音；[Transformers 实现](https://github.com/huggingface/transformers/blob/v5.17.0/src/transformers/models/gemma4_unified/modeling_gemma4_unified.py#L1027-L1079)在同一次前向中分别填入同一序列。**这是接口证据**，[示例](https://github.com/huggingface/transformers/blob/v5.17.0/docs/source/en/model_doc/gemma4_unified.md#L74-L121)分开调用。先固定一张图换口令，再固定口令互换目标位置，要求点击同时随声音和画面改变。[单声道音频上限 30 秒](https://gemma.ai/get-started/capabilities/audio/)，[16 kHz、每 640 点一块](https://huggingface.co/google/gemma-4-12B-it/blob/43c9d014b231474fa7212dbb48a762566c2b255d/processor_config.json)，40 毫秒不是响应延迟。桌面用静态截图，先给足 1,120 个视觉词元，再对照默认 280，避免把小字看不清误判为不会规划。

## 怎么判定换底座

按[研发原则](../plan/PRINCIPLES.md)重置同一批未见真实任务，锁定原始屏幕、历史帧、允许动作和步数，只适配格式。完整文字指令先不限思考时间，禁用网页结构、无障碍树、命令行、外部定位或裁判。先看目标找对但点偏，还是选错下一步；再看同名收件人会不会问、文件重排后能否纠错、喊停后有无延迟误发。按实际状态逐任务配对，记录超时、额外操作和副作用，不信模型自报。旧[级联结果](../plan/eval1.md)不计入比较。

- **选型**看三个成品；**归因**另用 [Qwen/Qwen3.6-27B](https://huggingface.co/Qwen/Qwen3.6-27B/tree/1cda14dd71a3f47115850eb790f416f165da1cb5)（2026-04-22）与 UI-Mate 配对，固定提示、推理预算、截图处理和解析，单列格式失败。腾讯未指明起训提交，仍不能把差值分给某个训练阶段。3.8 与 3.6 的差异不能归因于桌面训练。
- 接着换完整真人语音，再做持续交错、最后加真实时限。缺听觉的记作尚不支持，不用转写补齐。若完整指令能做对、交错才失手，先解决听看时机；若给足时间仍反复走错步骤，就换底座。比较反应、最终成功、交互自然度，文字轮只诊断。

## 预算、许可与值得冒险的一步

独占一张 96 GB、单会话、约 16K 总词元，按模型库参数量 × 2 字节估 BF16 权重：UI-Mate 54.7、Qwen 两版各 55.6、Gemma 23.9 GB。另假设缓存、图像中间量与运行开销合计 20 GB，逐个推理有望装下，不代表实时。先冻结主干，只训投影或低秩增量，短序列、单样本、重算激活，峰值待测；全量 Adam 按每参数 16 字节，最小者也约 191 GB，不考虑单卡全参训练。

[腾讯权重与推理代码](https://github.com/Tencent/UI-Mate/blob/1cb9e1e44ce856e23b593992b02efbd489943fcb/LICENSE)、[Qwen 3.8](https://huggingface.co/Qwen/Qwen3.8-27B/blob/37561816e66b5b9153b1b64c10968c18c1e6f4a0/LICENSE)、[3.6](https://huggingface.co/Qwen/Qwen3.6-27B/blob/1cda14dd71a3f47115850eb790f416f165da1cb5/LICENSE)、[Gemma 4](https://gemma.ai/resources/apache-2/) 均为 Apache-2.0，非完整训练数据和配方开放的证明。[Transformers](https://github.com/huggingface/transformers/blob/v5.17.0/LICENSE) 同许可，[Qwen](https://github.com/huggingface/transformers/blob/v5.17.0/src/transformers/models/qwen3_5/modeling_qwen3_5.py#L1877) 和 [Gemma](https://github.com/huggingface/transformers/blob/v5.17.0/src/transformers/models/gemma4_unified/modeling_gemma4_unified.py#L1341) 均有训练损失接口；Gemma 要有 `Gemma4UnifiedForConditionalGeneration`（[5.10.0 已有](https://github.com/huggingface/transformers/blob/v5.10.0/src/transformers/models/gemma4_unified/modeling_gemma4_unified.py#L1197)，5.17.0 为静态核对版本，拟独立环境验证，不改 MiniCPM 环境）。[PyTorch](https://github.com/pytorch/pytorch/blob/main/LICENSE) 主体及 [torchvision](https://github.com/pytorch/vision/blob/main/LICENSE) 为 BSD 三条款，[Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE) 为 HPND，[librosa](https://github.com/librosa/librosa/blob/main/LICENSE.md) 为 ISC，[Accelerate](https://github.com/huggingface/accelerate/blob/main/LICENSE) 为 Apache-2.0；实际运行版本和传递依赖待锁定。

**值得证伪：保留 Qwen3.8-27B 的视觉和桌面能力，只补原生听觉。** [DuplexJev-27B v2.0](https://huggingface.co/adventists-ai/DuplexJev-27B/blob/6ab434d9ec7708280ff7b0ca1d4212201686f962/README.md#L149-L165)把 Qwen3-ASR-0.6B 编码器的连续特征投给语言主干，但成品去掉了视觉编码器和多词预测头。[代码和 27B 权重](https://github.com/adventists-ai/duplexjev/blob/0317460742c343150b8d3d9f0531eaa85463e623/README.md#L593-L600)为 Apache-2.0，不外推到旧版连接层。以下只做静态核对，未下载权重或运行模型。

[DuplexJev](https://huggingface.co/adventists-ai/DuplexJev-27B/blob/6ab434d9ec7708280ff7b0ca1d4212201686f962/model.safetensors.index.json) 和 [Qwen3.8](https://huggingface.co/Qwen/Qwen3.8-27B/blob/37561816e66b5b9153b1b64c10968c18c1e6f4a0/model.safetensors.index.json) 的索引统一前缀后，64 层连同嵌入、末端归一化和输出头共 851 个语言键一一对应。[14 片](https://huggingface.co/api/models/adventists-ai/DuplexJev-27B/revision/6ab434d9ec7708280ff7b0ca1d4212201686f962?blobs=true)与 [18 片](https://huggingface.co/api/models/Qwen/Qwen3.8-27B/revision/37561816e66b5b9153b1b64c10968c18c1e6f4a0?blobs=true)的摘要均不同，但键的分组也不同，不能据此判定语言权重是否相同。四个投影张量和语言层同在第 14 片，未见独立的 27B 投影包。[27B 配置](https://huggingface.co/adventists-ai/DuplexJev-27B/blob/6ab434d9ec7708280ff7b0ca1d4212201686f962/config.json)和[投影代码](https://github.com/vllm-project/vllm/blob/v0.29.0/vllm/model_executor/models/ultravox.py#L431-L489)表明两帧拼接后在投影前和中间归一化，输出宽度 5120 与[视觉输出](https://huggingface.co/Qwen/Qwen3.8-27B/blob/37561816e66b5b9153b1b64c10968c18c1e6f4a0/config.json#L122-L139)一致。尺寸可接，实际尺度和语义是否对齐待确认，不能从同架构推到 Qwen3.6 或 UI-Mate。

27B 用 `<|audio|>`（248077），不是 [Qwen 的 `<|audio_pad|>`（248076）](https://huggingface.co/Qwen/Qwen3.8-27B/blob/37561816e66b5b9153b1b64c10968c18c1e6f4a0/tokenizer_config.json)，与图片、视频占位编号不冲突。但[纯听觉实现](https://github.com/adventists-ai/duplexjev/blob/0317460742c343150b8d3d9f0531eaa85463e623/vllm_plugin/duplexjev_vllm/model.py#L96-L132)把三个位置轴都设成序号，音画交错时必须保留[图像网格和后续位置偏移](https://github.com/huggingface/transformers/blob/v5.17.0/src/transformers/models/qwen3_5/modeling_qwen3_5.py#L1444-L1469)。

**不能把每包声音独立编码后直接追加，当作连续听。** 按 [27B 的计长规则](https://github.com/adventists-ai/duplexjev/blob/0317460742c343150b8d3d9f0531eaa85463e623/vllm_plugin/duplexjev_vllm/processing.py#L82-L95)，[一秒出 13 帧](https://github.com/adventists-ai/duplexjev/blob/0317460742c343150b8d3d9f0531eaa85463e623/vllm_plugin/duplexjev_vllm/modeling_qwen3_asr_encoder.py#L28-L51)，[两帧一组、末帧补零](https://github.com/vllm-project/vllm/blob/v0.29.0/vllm/model_executor/models/ultravox.py#L341-L359)得 7 个词元；两包各一秒得 14 个，连续两秒却只有 13 个。且[窗口内注意力非因果](https://github.com/adventists-ai/duplexjev/blob/0317460742c343150b8d3d9f0531eaa85463e623/vllm_plugin/duplexjev_vllm/modeling_qwen3_asr_encoder.py#L123-L137)，后到的声音可能改变前面的表示。若前缀改变，后续注意力键值和[卷积、递归状态](https://github.com/huggingface/transformers/blob/v5.17.0/src/transformers/models/qwen3_5/modeling_qwen3_5.py#L574-L654)都不能直接沿用。

下一轮用同一主干在真实文件管理器打开两个近名文件之一。先用文字核对原有能力，再固定画面互换真人口令、固定口令互换文件位置，最后让同一段声音分包到达、中途重排文件。核验实际打开的文件，不转写、不接旁路语义裁判。换声音不换目标、重排仍点旧位置或原有视觉任务退化，就否定直接复用；整段能做对、分包才错，先查听觉边界和缓存。

两个容易误选的近邻：[Holo4-27B](https://huggingface.co/Hcompany/Holo4-27B/blob/4de03cfeee1d930b616bfd4817570293f29ad8b9/README.md) 虽同源于 3.8，却限非商用；[DuplexOmni](https://huggingface.co/MuyeHuang/DuplexOmni/tree/b8a5ff6395ae51460d0402424fbd3359614a901a) 确有音画双工权重，但[复杂任务可外委](https://github.com/MuyeHuang/DuplexOmni)、[启动脚本分两组共八卡](https://github.com/MuyeHuang/DuplexOmni/blob/6d1a7357c7f09c8b31208bdd39ab45adeb7cdb25/inference_framework/realtime_serving/start_thinker_talker_stack.sh)，单卡单模型独立操作桌面待证。
