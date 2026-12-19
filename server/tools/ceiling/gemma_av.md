# Gemma 4 12B Unified：整句音画对照

只用于研究。在同一批未见任务和相同历史下，分别给模型当前截图和完整文字、当前截图和整句自然语音。`ceiling.gemma_av:factory` 开思考，作为与视觉组同预算的上限对照；`ceiling.gemma_av:no_thinking_factory` 禁思考，作为单列诊断。按思考模式、语言、输入类型分别报告，不混合统计。它只输出下一步文本命令，不是实时全双工，不生成语音；`finish` 只是模型提出停止，是否完成由外部任务检查器判断。

## 快照和环境

- [指定快照](https://huggingface.co/google/gemma-4-12B-it/tree/43c9d014b231474fa7212dbb48a762566c2b255d) `google/gemma-4-12B-it@43c9d014b231474fa7212dbb48a762566c2b255d`。[HF 元数据](https://huggingface.co/api/models/google/gemma-4-12B-it/revision/43c9d014b231474fa7212dbb48a762566c2b255d) 为公开、无需申请访问；[Google 许可证](https://ai.google.dev/gemma/docs/gemma_4_license)为 Apache 2.0。单个 `model.safetensors` 的[仓库元数据](https://huggingface.co/api/models/google/gemma-4-12B-it/tree/43c9d014b231474fa7212dbb48a762566c2b255d)列出 23,919,549,408 字节，LFS SHA-256 为 `5a84cb313260ac447237b890387116dfa8682e49a6b44bc585ae8353abbff18d`，未下载或实测权重。
- 在**独立** Python 3.11 或 3.12 环境候选中锁定 [transformers==5.17.0](https://pypi.org/project/transformers/5.17.0/)（通用 wheel SHA-256 `78ec1ce21579b38dfb83950a0658cd119f87212a2fcfdff478096ce9d6c03801`）。快照记录的 `5.10.0.dev0` 是保存配置时的版本。建议配套 `torch==2.10.0`、`torchvision==0.25.0`、`accelerate==1.12.0`、`huggingface-hub==1.5.0`、`tokenizers==0.23.2`、`safetensors==0.8.0`、`Jinja2==3.1.6`，另需 NumPy 和 Pillow。这些版本仅核对了公开包元数据与接口，组合待安装验证。不要在 MiniCPM 或产品环境升级依赖。
- 在 `server/tools` 可导入且有公共 `ceiling.commands` 的环境，调用 `factory(Path('/absolute/local/snapshot'))`。由调用方核对并提供可信本地完整快照，包括模型、处理器、分词器、聊天模板和生成配置。加载时只读本地文件，不信任仓库代码。离线运行可设 `HF_HUB_OFFLINE=1`。

## 一步如何进入模型

`policy(image=screen, request=request, history=executed)` 只接收 1280×720 RGB 图片、完整文字或一维 16 kHz `float32` 波形、按执行顺序排列的规范点击和滚动行元组。数组本身不能证明采样率或录音在上游是否完整，调用方须保证原始音频未截断。模型不接收文件名、截图元数据、转写、任务编号、判分条件或历史画面。

1. 按[模型卡](https://huggingface.co/google/gemma-4-12B-it/blob/43c9d014b231474fa7212dbb48a762566c2b255d/README.md)和[模板](https://huggingface.co/google/gemma-4-12B-it/blob/43c9d014b231474fa7212dbb48a762566c2b255d/chat_template.jinja)的顺序组织一个用户回合：图、公共 `instruction(history)`，再附文字原文或原始波形。语音组不附任何任务文字。为小字读取，各组都用官方最高 1120 个视觉词元预算，关闭输入截断。渲染前核对本地模板与指定快照的 SHA-256 一致。开思考时官方模板在系统段写入 `<|think|>`；禁思考时预填空思考块。生成前核对实际输入的模式标记。
2. [Gemma4UnifiedProcessor](https://github.com/huggingface/transformers/blob/v5.17.0/src/transformers/models/gemma4_unified/processing_gemma4_unified.py) 生成图像位置、像素块和占位词元；[音频处理器](https://github.com/huggingface/transformers/blob/v5.17.0/src/transformers/models/gemma4_unified/feature_extraction_gemma4_unified.py)每 640 个采样分一帧，末帧补零。超过 30 秒不切片、不生成。生成前核对两种占位数、有效帧掩码、逐采样波形和末帧补零；缺失或错配即返回 `line=None` 和 `stop_reason`，不降级为纯文字或纯视觉。
3. 一次 `generate` 同时传入图像、波形与词元。[官方模型](https://github.com/huggingface/transformers/blob/v5.17.0/src/transformers/models/gemma4_unified/modeling_gemma4_unified.py)在同一次前向中分别把图像、音频特征写入词元嵌入，再交给语言模型。没有语音识别串联。两种模式均贪心单束，最多 4096 个新词元，计数包含思考和结束符。第 4096 个恰为 `<eos>` 或 `<turn|>` 算正常结束。没有有效文本结束符时 `truncated=True`、`raw=''`、`line=None`，工具调用与工具响应另标 `stop_reason`，一律不执行。
4. 按[原生响应格式](https://huggingface.co/google/gemma-4-12B-it/blob/43c9d014b231474fa7212dbb48a762566c2b255d/tokenizer_config.json)核对通道词元 100、101。开思考时只接受开头唯一且完整的 `<|channel>thought\n…<channel|>`，禁思考时不接受新增通道。`raw` 只留未经修改的最终答案；边界无法判定时留空并记录 `boundary_error`，不算拒答或等待。嵌套 `<think>` 不作二次解析执行。仅将分离后的最终答案交给公共 `decode` 判断命令。`enable_thinking` 记录模式，`thinking_tokens` 含生成的通道标记（边界不明时为空），`generation_sha256` 是完整新增词元 ID 列表（含结束符）的公共摘要。思考原文不出适配器，不进入历史或公共报告。

以上是接口核对和轻量替身测试，不是模型理解能力实测。[模型卡](https://huggingface.co/google/gemma-4-12B-it/blob/43c9d014b231474fa7212dbb48a762566c2b255d/README.md)中两项音频分数明确排除了中文。真实混合输入仍需在独立环境确认：同一截图仅改变语音目标，再固定语音仅交换目标位置，核查动作是否分别随声音和画面变化；中英文分开记录，不能从接口支持推断效果。
