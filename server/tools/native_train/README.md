# 原生单模型训练与单卡验收

目标是让同一个模型边听麦克风、边看屏幕，自己决定何时等待、操作或说话。当前候选为 MiniCPM-o 4.5；训练代码使用 `sd_server.native.base.load_base` 和线上同一套编码，不加载语音转写器、话轮裁判或另一个执行模型。

## 数据和训练边界

正式数据根目录必须包含 `train`、`dev`、`holdout` 三个非空目录，每局为 `native-{seed:09d}`。`dev` 留出种子，`holdout` 留出整个任务族。目录、`meta.split` 和 `native_data.script.split_for_seed` 必须一致。只收录脚本和规则标注、检查程序判定成功的 `world` 或 `gen` 录制，`world` 只进训练集。**`fixture-zh`、`fixture-en` 是标记波形，不是语音；只能验证接口，不能训练、选型或算成绩。**

在采集端用同一份排除清单、真实合成语音缓存和私有核验记录逐集审计，审计通过后冻结数据。训练端只需要三个录制目录和同一份排除清单，不把 `private/`、目标变化、用户原文或判分结果喂给模型。`EXCLUDE` 是 `native_data.batch exclude` 生成的压缩清单或冻结回归集根目录。

```bash
# SERVER、DATA、CLIPS、EXCLUDE 都指向绝对路径，SERVER 为已合入底座、录制和训练代码的 server 目录。
for split in train dev holdout; do
  python3 -I "$SERVER/tools/native_data/batch.py" audit --split "$split" \
    --out "$DATA" --clips "$CLIPS" --exclude "$EXCLUDE" --seconds 0.2 || exit 1
done
```

每步使用 `[t0,t1)` 的 16 kHz 单声道 PCM、截至 `t1` 已到达的命令结果和新画面。训练顺序为结果、可选图像、本步音频、目标行、结束符。只监督目标行和结束符，用前一位置预测后一词元。截断在看到当前答案前预留 `max_output`，按完整步重建到约半个窗口，保留首个剩余步骤当时的画面；重放历史不重复计损失。每局重建编码器。`--history-seconds 0` 只看本步，`1` 允许音频塔额外看最近一秒已收到的声音，只取本步投影。非整格在历史左端、本步右端分别补零，不借下一步数据；空包不补声音。

## 运行约定

以下训练和模型回放只在获准的单张 BF16 CUDA 卡上执行。使用固定底座 `openbmb/MiniCPM-o-4_5@fb09628e98b1f55d8d5b863e0eccfcdd11bff499`，与线上共用 PyTorch/torchaudio 2.8.0、Transformers 4.51.0、minicpmo-utils 1.0.6 和 Accelerate，训练与重载还需要 PEFT。记录实际安装版本、代码提交、显卡型号和是否独占。若传 `--model` 本地目录，必须先独立核对来源和版本；`layout.json` 校验预期版本，不校验本地权重文件本身。

```bash
native() {
  python3 -I -c 'import runpy,sys
from pathlib import Path
s = Path(sys.argv.pop(1)).resolve()
sys.path[:0] = [str(s/"src"), str(s/"tools")]
runpy.run_module("native_train." + sys.argv.pop(1), run_name="__main__")' "$SERVER" "$@"
}
common=(--data "$DATA" --regression "$EXCLUDE" --step-seconds 0.2 --max-output 48)
smoke=(--limit 2 --accum 1 --epochs 1 --eval-episodes 2 --save-every 1 --eval-every 1 --seed 0)
native train "${common[@]}" "${smoke[@]}" --history-seconds 0 --out "$RUN/a"
```

`RUN` 为新的绝对路径。以上只限制训练局数及开发集抽样，**最终仍评测整个 `holdout`**，单卡验证应使用预先审计并保留原始划分的小批真实录制。正式训练去掉 `smoke`，按显存和任务选择 `--context`、`--max-slice-nums`、`--rank` 和 `--accum`。累积单位是完整录制，局内可分多个窗口；按本次更新的有效目标词元总数归一化梯度。相同参数重启未完成的目录会读 `state.pt`，已有 `final/` 的目录不会覆盖。不要将不同历史长度、底座或数据混用同一个输出目录。

## 真实单卡验证清单

以下均需真实权重与真实录制；接口单测不能勾选这些项目。

- [ ] **输入与截断。** 逐步比对同一录制的训练前缀和线上前缀，包括词元、图像与音频向量；修改后续声音和画面不能改变之前的前缀。选一段会触发截断的长录制，检查每个答案只计损失一次，换局无残留。分别以 `--history-seconds 0` 和 `1` 在不同输出目录跑同一批数据，记录有效目标数、峰值显存、步耗时和开发集指标。
- [ ] **反传。** 检查 `curve.jsonl` 中 `trainable`、`target_tokens` 均大于零，训练 `loss` 和裁剪前 `grad_norm` 有限，梯度范数非零。保存第一、第二次更新的真实状态，确认至少一组 LoRA 参数实际改变、优化器一阶矩非零，训练参数仅在语言模型的 LoRA 层；检查音频塔、视觉塔和投影层没有梯度。不能只凭损失降低判为通过。
- [ ] **恢复一致。** 在运行 A 第一次保存后、第二次保存前用另一个终端执行 `mkdir -p "$RUN/b"; ln "$RUN/a/state.pt" "$RUN/b/state.pt"`（同一文件系统）。保存使用原子替换，硬链接保留原快照。核对 B 的快照步号是 1，否则本次对照作废。A 连续完成；再用新进程执行同一命令，仅将 `--out` 换成 `"$RUN/b"`。B 必须从 1 恢复，下一批顺序、目标数、学习率、损失、梯度范数以及最终权重、优化器和随机状态都应一致。逐张量比较，不比较序列化文件字节或耗时。出现差异先定位非确定性，不报通过。另用副本分别只换录音和只换引用画面，均须拒绝恢复；只搬目录应可恢复。
- [ ] **导出重载。** `final/layout.json` 应与训练记录中的布局一致，`final/adapter/` 应包含 PEFT 配置和 `adapter_model.safetensors`。不复用训练进程，在新进程用线上 `NativeBackend` 加载、合并到相同底座，回放同一批观测；与导出前对同一底座合并适配器后的贪心输出逐步核对，比较结束符、非法行、截断与换局。步长、输出预算或底座版本不符应拒绝加载。仅检查文件存在不算通过。
- [ ] **按动作类型评估。** 记录 `<wait>`、直接命令、`say` 各自命中数、总数和整行准确率，另记录应等待却输出非等待的次数及非法行数。每类必须有实际样本，缺类标为未覆盖，不填零分或满分。给出评测集、局数和步数；同一局的连续步骤相关，不把它们当作独立任务样本。

真实断点对照示例，在 A 完成、B 尚未开始时执行。仅加载本次可信运行产生的状态。

```bash
python3 -I - "$RUN" <<'PY'
import sys, torch
from pathlib import Path
root = Path(sys.argv[1])
def load(name):
    return torch.load(root/name/'state.pt', map_location='cpu', weights_only=True)
a, b = load('a'), load('b')
assert (a['step'], b['step']) == (2, 1) and a['run'] == b['run']
assert a['weights'] and all('lora_' in k for k in a['weights'])
assert any(not torch.equal(v, b['weights'][k]) for k, v in a['weights'].items())
assert any(v['exp_avg'].count_nonzero().item() for v in a['optimizer']['state'].values())
PY
native train "${common[@]}" "${smoke[@]}" --history-seconds 0 --out "$RUN/b"
python3 -I - "$RUN" <<'PY'
import sys, torch
from pathlib import Path
root = Path(sys.argv[1])
a, b = [torch.load(root/name/'state.pt', map_location='cpu', weights_only=True) for name in ('a','b')]
assert a['step'] == b['step'] == 2 and a['run'] == b['run']
for key in ('weights', 'optimizer', 'cpu', 'cuda'):
    torch.testing.assert_close(a[key], b[key], rtol=0, atol=0)
PY
```

## 三种结果不能互换

1. `curve.jsonl` 的 `teacher_forced`：给定录制的正确历史和当前答案此前的正确词元，统计下一词元和整行（含结束符）是否命中。训练期间用 `dev`，结束时另测 `holdout`。只用开发集选参数。
2. `native evaluate` 的 `open_loop`：模型逐步生成并保留自己的历史，后续声音、屏幕和命令结果仍来自原录制。非法输出即使回退为等待也算错。下列两次命令分别测未训练候选和导出物，默认未训练候选只看本步音频；对比其他布局时须注明配置差别。

   ```bash
   native evaluate "${common[@]}" --split holdout
   native evaluate "${common[@]}" --split holdout --checkpoint "$RUN/a/final"
   ```

3. **真实闭环**：模型实际操作桌面，画面和命令结果由实际操作改变，任务成败由测试台检查。须另跑线上后端的闭环套件；前两项都不能替代它。

## 已知的底座接口实测范围

据架构组在 `gpu-2` 上对 `1e80ea2 + 3cde85d + f820fea` 的联调记录，历史 0 秒和 1 秒时，空包均无音频投影，3200 个样本得到 `[2, 4096]`，2900、6700 和 1 个样本分别得到 2、5、1 个投影。1280×720 单图得到 `[64, 4096]`，加图像边界共 66 个位置；`<wait>` 占 3 个词元，结束符 ID 为 151645。加载后 PyTorch 已分配约 18.14 GB，**不是训练峰值**。这些是候选版本的形状和加载检查，不能硬编码成通用布局，也不证明反传、断点恢复、导出重载、时延或任务质量已通过。
