# 原生单模型训练与单卡验收

同一个模型边听麦克风、边看屏幕，自己决定何时等待、操作或说话。当前候选为 MiniCPM-o 4.5；训练与线上共用 `sd_server.native.base.load_base`、编码器和前缀布局，不加载语音转写器、话轮裁判或另一个执行模型。

## 数据和训练边界

训练使用 `train` 和 `dev`；`dev` 留出种子。`holdout` 留出整个任务族，**仅在模型和参数锁定后显式指定才读取**。每局路径为 `<数据根目录>/<划分>/native-{seed:09d}`，目录、`meta.split` 和 `native_data.script.split_for_seed` 必须一致。只收录脚本和规则标注、检查程序判定成功的 `world` 或 `gen` 录制，`world` 只进训练集。`fixture-zh`、`fixture-en` 是标记波形，不是语音；只能验证接口，不能训练、选型或算成绩。

采集端用同一份排除清单、真实合成语音缓存和私有核验记录审计，审计通过后冻结数据。训练端不把 `private/`、目标变化、用户原文或判分结果喂给模型。`EXCLUDE` 是 `native_data.batch exclude` 生成的压缩清单或冻结回归集根目录。以下路径都用绝对路径，`SERVER` 为已合入底座、录制和训练代码的 `server` 目录。

```bash
for split in train dev; do
  python3 -I "$SERVER/tools/native_data/batch.py" audit --split "$split" \
    --out "$DATA" --clips "$CLIPS" --exclude "$EXCLUDE" --seconds 0.2 || exit 1
done
```

每步使用 `[t0,t1)` 的 16 kHz 单声道 PCM、截至 `t1` 已到达的命令结果和新画面。训练顺序为结果、可选图像、本步音频、目标行、结束符。只监督目标行和结束符，用前一位置预测后一词元。训练文本和实际生成的正文都禁止模型控制词元；线上整行拒绝，不能剥除控制词元后继续执行。

截断在看到当前答案前预留 `max_output`，按完整步重建到约半个窗口，保留首个剩余步骤当时的画面；重放历史不重复计损失。每局重建编码器。`--history-seconds 0` 只看本步，`1` 允许音频塔额外看最近一秒已收到的声音，只取本步投影。非整格在历史左端、本步右端分别补零，不借下一步数据；空包不补声音。

## 自动单卡验收

以下训练和模型回放只在获准的单张 BF16 CUDA 卡上执行。使用固定底座 `openbmb/MiniCPM-o-4_5@fb09628e98b1f55d8d5b863e0eccfcdd11bff499`，与线上共用 PyTorch/torchaudio 2.8.0、Transformers 4.51.0、minicpmo-utils 1.0.6 和 Accelerate，训练与重载还需要 PEFT 和 safetensors。记录实际安装版本、代码提交、显卡型号和是否独占。自动验收只走固定底座；普通训练若传 `--model` 本地目录，须独立核对来源和版本，`layout.json` 不校验本地权重文件本身。

至少准备两局真实训练录制和两局真实开发录制。`RUN` 下每个验收子目录必须不存在。以同一数据和不同目录分别检查两种音频历史。每次只同时占用一张卡，后续进程等前一进程退出才启动。

```bash
common=(--data "$DATA" --regression "$EXCLUDE" --step-seconds 0.2 --max-output 48)
for history in 0 1; do
  python3 -I "$SERVER/tools/native_train/verify.py" "${common[@]}" \
    --history-seconds "$history" --out "$RUN/check-$history" || exit 1
done
```

`verify.py` 复用 `train.fit` 和线上 `NativeBackend`，启用确定性算法，按顺序执行四个独立进程：

1. `continuous/` 连续更新两步，保留初始、第 1 步和最终状态。每步一局，按完整两步计算学习率。
2. `restart/` 从相同底座和种子开始，按相同顺序训练，在第 1 步保存 `state.pt` 并退出，不导出。对比两条路径的初始状态和第 1 步，逐张量检查所有可训练参数、优化器、CPU 和 CUDA 随机状态，容差为零。
3. 在新进程中恢复 `restart/state.pt`。在下一次更新前保存 `entry-1.pt`，确认读入的是第 1 步状态；再做第 2 步。逐步核对局 ID、窗口数、有效目标数、学习率、损失和梯度范数，再对照最终状态。每步须有非零有限梯度范数、非零优化器一阶矩和实际改变的 LoRA 参数；只有语言模型 LoRA 可训练，冻结塔和投影层不得有梯度。**导出之前**原地合并刚训练的适配器，用线上后端在两局开发录制上自主生成；随后取消合并，导出并逐张量核对 `final/adapter/adapter_model.safetensors` 与内存中的适配器。
4. 新进程用线上 `NativeBackend` 读取 `restart/final/`，重放相同开发录制。对照导出前后的每步摘要，包含原始行、实际返回行、结束符是否出现、非法输出、上下文重建、输入输出和缓存长度。不比较耗时。

只有上述检查全部完成才写 `verified.json`。缺少真实数据、少步、空输出、全为非法输出、状态或生成不一致、子进程异常均不算通过。保留失败现场，换新目录重跑。`teacher_forced` 与 `generated.open_loop` 分开记录；`uncovered` 列出未覆盖动作，缺类不能视为该类通过。两局只验工程链路，不证明模型好用，不替代长序列、延迟、闭环和完整开发集评测。轻量单测使用替身，只验证检查逻辑，不能作为真实模型验收结果。

## 常规训练和评测

```bash
native() {
  python3 -I -c 'import runpy,sys
from pathlib import Path
s = Path(sys.argv.pop(1)).resolve()
sys.path[:0] = [str(s/"src"), str(s/"tools")]
runpy.run_module("native_train." + sys.argv.pop(1), run_name="__main__")' "$SERVER" "$@"
}
native train "${common[@]}" --history-seconds 0 --out "$RUN/model"
native evaluate "${common[@]}" --checkpoint "$RUN/model/final"
```

按显存和任务选择 `--context`、`--max-slice-nums`、`--rank` 和 `--accum`。累积单位是完整录制，局内可分多个窗口；按本次更新的有效目标词元总数归一化梯度。`--stop-after N` 的 N 是未到达的绝对更新步号，须小于计划总步数；暂停不缩短学习率计划，不提前导出。去掉此参数，以其余相同参数和未完成的输出目录重启，从 `state.pt` 继续。已存在的 `final/` 不覆盖；不要混用不同底座、布局和数据。

三种结果不可互换：

1. 训练 `curve.jsonl` 的 `teacher_forced`：给定录制的正确历史和当前答案此前的正确词元，统计下一词元和整行（含结束符）命中。调参只看 `dev`。明确锁定配置的最终训练可指定 `--final-holdout`，仅在全部更新后另测一次完整 `holdout`。
2. `native evaluate` 的 `open_loop`：模型保留自己生成的历史，后续声音、屏幕和命令结果仍来自原录制。非法输出即使回退为等待也算错。默认 `dev`，最终验收才显式指定 `--split holdout`，事先在采集端同样审计该划分。
3. 真实闭环：模型实际操作桌面，画面和命令结果由实际操作改变，任务成败由测试台检查。须另跑线上后端的闭环套件。

分别报告 `<wait>`、直接命令、`say` 各自命中数、总数和整行准确率，另记录应等待却输出非等待的次数及非法行数。缺类标为未覆盖，不填零分或满分。给出评测集、局数和步数；同一局的连续步骤相关，不把它们当作独立任务样本。长录制另查首个保留画面和历史截断是否正确、每个答案是否只计一次损失，并记录训练峰值显存与耗时。

## 已知的底座接口实测范围

据架构组在 `gpu-2` 上对 `1e80ea2 + 3cde85d + f820fea` 的联调记录，历史 0 秒和 1 秒时，空包均无音频投影，3200 个样本得到 `[2, 4096]`，2900、6700 和 1 个样本分别得到 2、5、1 个投影。1280×720 单图得到 `[64, 4096]`，加图像边界共 66 个位置；`<wait>` 占 3 个词元，结束符 ID 为 151645。加载后 PyTorch 已分配约 18.14 GB，**不是训练峰值**。这些是候选版本的形状和加载检查，不能硬编码成通用布局，也不证明反传、断点恢复、导出重载、时延或任务质量已通过。
