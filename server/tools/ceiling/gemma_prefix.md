# Gemma 4 Unified：只重算已经到达的决策前缀

这是验证每拍能看见什么、历史是否能重放的研究参照，不是实时后端。一个主干同时接收原始波形、屏幕、已经收到的操作结果和自己提交过的动作。没有转写、语音端点、任务答案、外接决策器或桌面派发。它不修改[整句对照](gemma_av.md)的提示、加载或判分。

## 每局怎么用

`ceiling.gemma_prefix.factory(本地快照路径)` 接受 `Path`，只加载一次处理器和模型，返回 `new_policy`。每局用 `policy = new_policy()`，按顺序调用 `policy.decide(step)`，可用 `policy.interrupt()` 取消正在生成的回答。最后一次解码完成后，中断与动作提交在同一把锁下决定先后：先中断就不提交，先提交就不能事后撤销，空闲时的中断不影响下一拍。这是同步参考实现，不要并发调用同一局的 `decide`。真实权重入口未经实测；下面的离线测试不调用它。

`step` 是 `sd_server.native.layout.Step`，只有本拍新到的内容。拍内顺序沿用该布局：`results`（按到达顺序的字符串元组）→ `frame`（新 1280×720 RGB 屏幕或 `None`）→ `audio`（16 kHz 单声道一维 `float32`，可以为空）。不同到达顺序应拆成不同拍。结果按 JSON 数组写入，尖括号转义以避免注入模型控制符。已提交的命令不代表执行成功，不推测回报，也不重复插入旧图。

- 默认合同不变：`line` 只能是 `<wait>`、一条合法 `click X,Y`、`scroll DY`、`finish` 或 `None`。只有模型明确选择的 `<wait>` 才是等待。`raw` 只保留能分离出的最终回答，不提交临时读出、拒答、失效、截断或中断的助手内容。一旦提交 `finish`，本局关闭；后续拍不再接收观察或推理，返回 `stop_reason='finished'`、`line=None`、`evaluated=False`。结束本局不代表通过任务检查。
- 纯空拍、还没收到图或声音时 `evaluated=False`、`line=None`，见 `stop_reason`。即使只有一个新采样点，也可以在有图时读出；已经有声音和图时，单独回报或换图也能触发决策。`invalid` 区分无效输入或回答，`refusal` 标记拒答，`truncated` 标记截断，`interrupted` 标记已取消。中断不会撤销观察。输入无效、处理器校验不符或前缀超限会终止本局，不能跳过坏数据继续动作；输出无效不阻止下一拍。
- `input_sha256` 覆盖送入主干前的全部处理器张量（按键排序，含形状、类型和数据），`input_tokens` 包括本次临时读出。`audio_segments` 给出各段真实采样点数，`held_samples` 是决策后尚未固定的点数，`observation_padding` 是本拍收到回报或新图时固定的补零点数，`action_padding` 是本拍提交动作时固定的补零点数，`sealed_padding` 是两者之和。不计临时右补零和批内对齐用的无效帧。

仅限离线研究，禁止真实执行。调用 `factory(snapshot, short_type=True)` 或直接构造 `Policy(processor, net, short_type=True)`，才会额外接受单行 `type "TEXT"`，双引号内限 1～6 个 ASCII 字母、数字、连字符或 U+4E00～U+9FFF 汉字。两条逐拍参照共用[短文本输入的选择与提交规则](qwen_omni_prefix.md#可选的短文本输入)。

## 哪些内容可以改变

完整 640 点占一个音频位置。只允许续写历史末尾的连续音频段，满 750 帧换段。未满一帧的真实采样点暂存在原位，读出时由官方处理器临时右补零。遇到回报、新图或提交动作，旧音频段就此封存，新声音不能再填进旧段。空音频不产生新帧或标志，不需要任何输入结束信号。用户回合只在已提交动作处切开；每次查询临时加上模型回合起始和空思考通道。历史只写回一次规范动作行，不把生成分支拼回去。

例如先来 3201 点，再来 639 点：

- 中间只有等待、无效回答、中断或空拍，且没有回报或新图时，两包合成 6 个完整帧，不永久补零。分包和一次送入的最终前缀应完全相同。
- 如果中间来了回报或新图，前 3201 点必须全部留在它之前，末帧固定补 639 个零；后到的 639 点另起一段。即使只有一个点且下拍只有回报，也不能把它挪到回报后。
- 如果首拍已提交点击，3201 点在点击处就已封存，后来的回报、新图不再重复计补零。若首拍等待、第二拍先换图再来 639 点并提交点击，则同一拍封存两次：图前补 639 个零，动作前补 1 个零。这些情形只检验因果顺序和重放一致性，不与无事件的连续波形强求等价。

每一拍、每个生成词元都用官方 `create_masks_for_generate` 构造掩码，再显式传给同一模型的 `forward`；`use_cache=False`，不复用、裁切或回滚键值缓存。全局层只看过去，局部层只在同一张完整到达的图内放开双向注意力。默认每图预算 1120 个视觉位置、总上下文 4096 个位置，预留 32 个生成位置（含文本终止符）；超过总预算返回 `context_limit`，不删除旧证据。禁思考、贪心解码；文本终止符校验与是否收到最后一包声音无关。

## 三局开发录制的覆盖范围

**短文本合同让两边都能回答输入那一拍；下一拍挡住 Gemma 的是第四张图带来的上下文开销。** 三局共 91 拍、8 个推进动作。单线程 CPU 串行运行真实处理器，不加载模型权重。每拍只给截至该拍的麦克风波形、原图、已交付回报和已提交历史。核验输入后，才用当拍标签驱动回答替身。遇到不支持的动作或超限就停止该局，不跳过动作继续喂回报。

| 实验条件 | 可调用替身的拍数 | 可重放的推进动作数 |
| --- | ---: | ---: |
| `b243716`，两边默认合同 | 80/91（79.64%～93.11%） | 6/8（40.93%～92.85%） |
| `0be7e44`，只开短文本，Qwen3-Omni | 91/91（95.95%～100%） | 8/8（67.56%～100%） |
| `0be7e44`，只开短文本，Gemma 默认 4096 | 81/91（80.94%～93.92%） | 7/8（52.91%～97.76%） |
| `0be7e44`，保留短文本，仅把 Gemma 上下文改为 8192 | 91/91（95.95%～100%） | 8/8（67.56%～100%） |

原合同核验了 81 拍输入，其中 5.4 秒的短文本动作不支持，未调用替身。开启后，这 81 拍各自的音画、回报和先前动作不变，输入只多了提示中的一行，两边各增加 39 个位置。5.6 秒收到输入回报和第四张图，Gemma 需要 4877 个输入位置加 32 个预留生成位置，超过 4096 共 813 个位置。该拍只完成预处理，没有生成。

最后一行是直接构造 `Policy(processor, net, short_type=True, context=8192)` 从头重放的独立对照。`context` 不是 `factory` 参数，8192 也不代表真实权重的上下文上限。图像、音频、历史和生成预算不变，两个 Gemma 条件共有的 82 拍处理器张量摘要完全相同，包括超限那一拍。

括号为 Wilson 95% 区间，仅作方向性描述，三局内的拍和动作不独立。覆盖只说明输入放得下、合同能表达示范动作，不能推断模型能否写对、及时停手或完成任务。录制中的等待不等于 `finish`。

## 离线复跑

在 `server` 目录，仓库已有环境可只跑轻量替身和未改动的整句回归：

```sh
PYTHONPATH=src python -m pytest -q tests/test_ceiling_gemma_prefix.py tests/test_ceiling_gemma_av.py
```

真实处理器测试使用已核验的独立环境与 `google/gemma-4-12B-it@43c9d014b231474fa7212dbb48a762566c2b255d` 本地处理器、分词器、模板和生成配置，不需要权重。设置 `OD_GEMMA_PROCESSOR` 为该目录的绝对路径；未设置时普通测试会跳过这组。实测环境为 Python 3.12.3、transformers 5.17.0、torch 2.8.0、tokenizers 0.23.3、NumPy 1.26.4，CPU 单线程，无 GPU。以下命令使用已经具备这些依赖的解释器：

```sh
export OD_GEMMA_PROCESSOR=/absolute/local/processor
export CUDA_VISIBLE_DEVICES='' HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=1
python -I -B - "$PWD" <<'PY'
import pathlib, sys, unittest, torch
torch.set_num_interop_threads(1)
server = pathlib.Path(sys.argv[1]).resolve()
sys.path[:0] = [str(server / p) for p in ('src', 'tools', 'tests')]
from test_ceiling_gemma_prefix_cpu import UnifiedCPU
suite = unittest.defaultTestLoader.loadTestsFromTestCase(UnifiedCPU)
result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(not result.wasSuccessful() or bool(result.skipped))
PY
```

测试使用官方 `Gemma4UnifiedForConditionalGeneration` 随机两层、隐藏宽度 16、种子 2026、单精度。交错测试每图预算 70，直接记录语言主干收到的输入嵌入、实际掩码、隐藏状态和首词分数。无事件时，3841 点一次到齐与分包到达的最终输入、隐藏状态和分数逐元素相同。换图、回报、后续声音一起改变时，动作之前的输入与旧动作处的隐藏状态在测试容差内不变，后续分数变化。合法动作和拒答用指定词元触发历史分支，不是随机模型学会了这些操作；另有不指定回答的生成、首词中断、480001 点跨段和上下文上限检查。

**不要把整句默认生成和这里的显式掩码视为同一实验条件。** 在同一随机模型、一张合成图、640 点、原整句提示、1120 预算（1100 个有效图块）下，分别检查开、关思考的首步。默认 `generate` 实际启用动态缓存；相较显式路径，它的全局层多出 604450 条同图内向后看边，局部层多出 2926 条同图内超出滑窗的回看边。首词分数最大绝对差分别约为 `7.30e-7`、`1.15e-6`，首选词相同。差异只涉及已经收到的整张图，不能据此推断看到了未来拍，也不能把两条路径的差异算成流式损失。这些是固定输入的结构核验，不是任务成功率、真实模型能力或延迟评测。
