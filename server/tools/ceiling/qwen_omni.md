# Qwen3-Omni Instruct 整句音画对照

仅限[同任务实验室](README.md)的 `text` 与 `audio`，使用 `--adapter ceiling.qwen_omni:factory`。保留公共隔离、语音质检、预检及任务判定，`--model` 指向已核验的本地只读完整快照，`--model-version` 填下列提交号。不接 `live`、产品或联网服务。它测的是给全指令后能不能做对，不测何时动手、改口或打断。

## 版本与资源

- [Qwen/Qwen3-Omni-30B-A3B-Instruct@26291f793822fb6be9555850f06dfe95f2d7e695](https://huggingface.co/Qwen/Qwen3-Omni-30B-A3B-Instruct/tree/26291f793822fb6be9555850f06dfe95f2d7e695) 公开、无需申请；[模型卡](https://huggingface.co/Qwen/Qwen3-Omni-30B-A3B-Instruct/blob/26291f793822fb6be9555850f06dfe95f2d7e695/README.md) 标为 `license: other`、`license_name: apache-2.0`。外层按[官方元数据](https://huggingface.co/api/models/Qwen/Qwen3-Omni-30B-A3B-Instruct/revision/26291f793822fb6be9555850f06dfe95f2d7e695?blobs=true)核验分片与词表；内部只核对配置、模板、权重索引和加载结果，不担保权重字节来源。
- 独立环境设 `HF_HUB_OFFLINE=1`，项目依赖外固定 [Transformers 4.57.6](https://pypi.org/project/transformers/4.57.6/)，需要 PyTorch、匹配的 torchvision、Accelerate、safetensors。候选 Python 3.11、torch 2.8.0+cu128、torchvision 0.23.0、accelerate 1.10.1，仅核对接口及包约束，未装机验证。无需 qwen-omni-utils、vLLM、语音识别或远程代码。
- [原始索引](https://huggingface.co/Qwen/Qwen3-Omni-30B-A3B-Instruct/blob/26291f793822fb6be9555850f06dfe95f2d7e695/model.safetensors.index.json)含 15 片 BF16 权重，共约 70.52 GB。前 12 片全为 Thinker（理解与决策），第 13 片混装，按分片大小估计 Thinker 约 56–61 GiB，**不是峰值显存**。单张支持 BF16 的 CUDA 卡，建议先在独占 96 GB 环境验证。构造前设 `enable_audio_output=False`，不建语音输出模块。加载后实际参数键必须与 19,743 个 `thinker.*` 键一致，未用键必须恰为 8,037 个 `talker.*` 和 230 个 `code2wav.*`；缺失、形状不合或留有未落地参数即停止。

## 决策与边界

[固定模板](https://huggingface.co/Qwen/Qwen3-Omni-30B-A3B-Instruct/blob/26291f793822fb6be9555850f06dfe95f2d7e695/chat_template.json)的单条用户消息原生支持图、文字、音频顺序排列。只按其无系统消息、无工具、默认生成前缀的分支序列化，不运行外部模板。每步只给当前 1280×720 RGB、公共说明与已执行的规范点击/滚动、完整文字或整段 16 kHz 单声道 float32 波形；语音组不给指令文字。波形本身不能证明采样率和上游完整性。超过 30 秒不裁剪，直接记截断；不超过 200 个采样无法按原生窗口反射填充，拒绝。

[原生处理器](https://github.com/huggingface/transformers/blob/v4.57.6/src/transformers/models/qwen3_omni_moe/processing_qwen3_omni_moe.py)一次接收图片和波形，提取声谱而非转写。核对完整提示回读、图像网格、声谱帧数、掩码与两类占位数；不匹配不降级。[Thinker](https://github.com/huggingface/transformers/blob/v4.57.6/src/transformers/models/qwen3_omni_moe/modeling_qwen3_omni_moe.py)在同一次预填前向写入图像与声音特征。每步留 `rgb_sha256`、原始小端波形 `audio_f32le_sha256`、采样数和输入 ID 摘要，波形摘要不是 WAV 文件摘要。同步串行调用；加载完成以及生成前后等待 CUDA 完成，`inference_ms` 仅计生成，公共 `policy_s` 还含预处理和解析。

贪心单束，最多 4096 个新增词元。只认末位 `<|im_end|>`（151645），最后一格正常结束有效；`<|endoftext|>` 是填充，不算结束。缺结束、输入超限、边界异常均不执行。核对输出前缀，只对新增 ID 计数和计算 `generation_sha256`（含结束符）。未预填思考；若生成思考，只接受开头一对原生标记，思考内容不出适配器。`raw` 保存最终原文，`line` 仅由公共规则接受一条动作；`finish` 不代表成功。

[历史实验](../../../docs/research/explore-d-bases.md)与[当时的服务配置](../explore_d/suite.sh)只证明另一套 vLLM 路径使用过图音输入，含回合等待，不能转用其成绩、延迟或显存。本适配器仅经静态核对与单线程替身测试。真实加载、峰值和效果待测；应先固定截图换语音目标，再固定语音换画面，验证两者都影响动作。
