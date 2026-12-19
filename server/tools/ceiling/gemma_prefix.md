# Gemma 4 Unified：只重算已经到达的决策前缀

这是验证每拍能看见什么、历史是否能重放的研究参照，不是实时后端。一个主干同时接收原始波形、屏幕、已经收到的操作结果和自己提交过的动作。没有转写、语音端点、任务答案、外接决策器或桌面派发。它不修改[整句对照](gemma_av.md)的提示、加载或判分。

## 每局怎么用

`ceiling.gemma_prefix.factory(本地快照路径)` 接受 `Path`，只加载一次处理器和模型，返回 `new_policy`。每局用 `policy = new_policy()`，按顺序调用 `policy.decide(step)`，可用 `policy.interrupt()` 取消正在生成的回答。这是同步参考实现，不要并发调用同一局的 `decide`。真实权重入口未经实测；下面的离线测试不调用它。

`step` 是 `sd_server.native.layout.Step`，只有本拍新到的内容。拍内顺序沿用该布局：`results`（按到达顺序的字符串元组）→ `frame`（新 1280×720 RGB 屏幕或 `None`）→ `audio`（16 kHz 单声道一维 `float32`，可以为空）。不同到达顺序应拆成不同拍。结果按 JSON 数组写入，尖括号转义以避免注入模型控制符。已提交的命令不代表执行成功，不推测回报，也不重复插入旧图。

- `line` 只能是 `<wait>`、一条合法 `click X,Y`、`scroll DY`、`finish` 或 `None`。只有模型明确选择的 `<wait>` 才是等待。`raw` 只保留能分离出的最终回答，不提交临时读出、拒答、失效、截断或中断的助手内容。`finish` 也只是模型的选择，不代表通过任务检查。
- 纯空拍、还没收到图或声音时 `evaluated=False`、`line=None`，见 `stop_reason`。即使只有一个新采样点，也可以在有图时读出；已经有声音和图时，单独回报或换图也能触发决策。`invalid` 区分无效输入或回答，`refusal` 标记拒答，`truncated` 标记截断，`interrupted` 标记已取消。中断不会撤销观察。输入无效、处理器校验不符或前缀超限会终止本局，不能跳过坏数据继续动作；输出无效不阻止下一拍。
- `input_sha256` 覆盖送入主干前的全部处理器张量（按键排序，含形状、类型和数据），`input_tokens` 包括本次临时读出。`audio_segments` 给出各段真实采样点数，`held_samples` 是决策后尚未固定的点数，`sealed_padding` 是本拍提交动作时固定的补零点数，不含批内对齐用的无效帧。

## 哪些内容可以改变

完整 640 点占一个音频位置。相邻音频合并，满 750 帧换段，不按包补零。未满一帧的原始点单独暂存，本拍读出时由官方处理器临时右补零，不需要任何输入结束信号。空音频不会产生新帧。用户回合只在已提交动作处切开；每次查询临时加上模型回合起始和空思考通道。历史只写回一次规范动作行，不把生成分支拼回去。

例如先来 3201 点，然后收到回报、换图、再来 639 点：

- 如果首拍等待、拒答或中断，原先 5 个完整帧仍在回报前，暂存的 1 点和新到的 639 点在新图后组成第 6 帧。旧查询中临时补的零消失。没有回报、换图或动作时，分包和一次送入的最终前缀应完全相同。
- 如果首拍已提交点击，就必须保住点击时的依据。将 3201 个原始点封存在动作前，末帧固定补 639 个零；动作后新来的 639 点另起一帧，仍可由下一拍补齐。此时不能要求与无动作的连续波形等价，否则会把后到的声音写入旧动作之前。

每一拍、每个生成词元都用官方 `create_masks_for_generate` 构造掩码，再显式传给同一模型的 `forward`；`use_cache=False`，不复用、裁切或回滚键值缓存。全局层只看过去，局部层只在同一张完整到达的图内放开双向注意力。默认每图预算 1120 个视觉位置、总上下文 4096 个位置，预留 32 个生成位置（含文本终止符）；超过总预算返回 `context_limit`，不删除旧证据。禁思考、贪心解码；文本终止符校验与是否收到最后一包声音无关。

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
