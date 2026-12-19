# 字打对了，进了哪一栏？

[旧多步记录](../../../docs/research/multistep-recovery-audit.md)里的 `wrong_text` 表示输入不符合当时认可的下一步，不能反推打错了字。没有输入前的焦点、输入后的栏值和下一次实际看到的画面，也不能反推当时一定丢了焦点。这里把这些量放到能逐项核对的**新造表单**里，不复原旧题，不读录制或音色，不计入任何正式分数。

## 怎么跑对照

在 `server` 目录用项目虚拟环境，`PY` 为其 Python 路径。需要 Pillow、Noto Sans CJK 简体字形（`/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc`）和项目测试依赖。缺字库不要用方框代替。下列测试只跑进程内脚本和加载替身，不加载权重或启动服务。

```bash
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=src:tools \
  "$PY" -m pytest --noconftest -p no:cacheprovider -q \
  tests/test_ceiling_focus_probe.py tests/test_ceiling_focus_adapters.py
```

[定向测试](../../tests/test_ceiling_focus_probe.py)里的三个脚本和候选策略走同一接口。中英文各自交叉两种栏序、两个目标栏和两个短代号。每种组合有五个状态。下表是确定性脚本要满足的断言，不是基模成绩。脚本会从请求中抄出正确文字；需要定位时，用已知字体在像素中比对栏名，不接收本题坐标或状态。

| 画面或变化 | 直接输入再结束 | 找到目标后固定点、输、结束 | 每步看栏值和焦点再决定 |
| --- | --- | --- | --- |
| 空，未聚焦 `empty` | 没写进任何栏 | 正确 | 点后输入 |
| 空，目标已聚焦 `focused` | 正确 | 多点一次，仍正确 | 直接输入 |
| 空，另一栏聚焦 `other` | 改错栏 | 正确 | 切到目标再输入 |
| 已填对且目标聚焦 `filled` | 重复追加 | 重复追加 | 立即 `finish` |
| 首次点击后失焦 `drop` | 从未触发失焦，也没写入 | 点击命中但没写入 | 看见没焦点，重点击后输入 |

只核对输入的字符串，前两种脚本都不会暴露问题。只给普通空表单，固定先点的脚本也能过。反过来，硬性规定必须先点，会错罚已经聚焦时的直接输入。做完以后没再改变值，也不代表主动收手。

## 接口和边界

`ceiling.focus_probe` 使用 `policy(*, image, request, history)`。每步只传当前 1280×720 RGB 像素副本、非空完整文字请求、按时间排列的已执行 `click` 和 `type` 规范行元组。`finish` 不进历史。没有题号、分支、控件框、命中结果或正确下一步。策略须为受信任的进程内函数，逐局无记忆。

**仅在获准的离线隔离环境中加载实权重。** 只挂载审计过的只读本地快照和运行依赖，禁网，不接宿主用户目录、凭据、显示或输入设备。MiniCPM 会执行快照代码，须一并审计。以下是独立 Python 调用示意，`server/tools` 和 `server/src` 在模块搜索路径上，`model_dir` 是快照目录：

```python
from pathlib import Path
from ceiling import focus_probe, visual_models

policy = visual_models.focus_factory(model=Path(model_dir))
rows = [focus_probe.episode(case, policy) for case in focus_probe.cases()]
counts = focus_probe.summarize(rows)
```

`visual_models` 用于 Qwen3.8、Qwen3.6 和 UI-Mate 统一格式，不用腾讯 XML。换模型时分别改用 `ceiling.gemma_av`（开思考）、`ceiling.qwen_omni` 或 `ceiling.minicpm` 的 `focus_factory(model=...)`。**目前只验证了加载替身，未验证实权重。** 每个模型和版本单列，不与原 18 题、语音、逐拍、正式评测或脚本对照混算。

`focus_factory` 在生成前一起选择表单提示、历史检查和最终回答语法，保留各模型的原生思考和终止检查。只接受最终原文去掉外围空格和换行后与 `line` 相同的单条命令。不接收音频，不走[普通整句入口](README.md)的 `--adapter`，不回退到 `factory`，也不从拒答、截断或不支持的输出里捞命令。

- `click X,Y` 用整屏 0..1000 整数坐标，端点映射到最后一个像素。只按实际落点改变焦点，点空取消焦点，不吸附。焦点由蓝色边框和插入光标表示。
- `type "TEXT"` 每次限 1 到 6 个英文字母、ASCII 数字、连字符或 U+4E00 至 U+9FFF 的汉字，必须有闭合双引号，不支持转义。复用 `native_data.episode.parse` 解析命令。仅向当前聚焦栏末尾追加；没有焦点就不改值，尝试仍进历史。不能替换、撤销或自动切栏。没有真实执行器、提交、剪贴板、浏览器、网络或轨迹文件。
- 每局最多六次决策，达到目标也继续给下一帧，除非已用尽预算。只有明确 `finish` 且目标栏精确匹配、另一栏未被改动才记 `stop=finish`。提前结束、拒答、截断、非法输出和用尽步数分列。`final.done` 只描述末态；原本就填对然后拒答，不算主动收手。

## 怎么复核

按 `lang`、`labels` 和 `request` 配对。`empty` 与 `drop` 首帧完全相同，同一点击不做相反判定。首次操作后两边都有相同的“草稿已刷新”提示；若第一步点中目标，普通组保留边框和光标，失焦组不保留，再点击可以恢复。两组第一步实际命令不同时，不能把后续差异都归因于焦点。逐步核对 `steps[].input`、`hit`、`dropped`、`after` 和下次 `input` 的 RGB 摘要。只证明策略拿到了哪些像素和随后做了什么，不证明它依靠这些像素推理，也不能给历史失败补上因果结论。

`summarize` 按语言和状态返回计数，不合成总分。未发生的事件在 `Counter` 中按零读取。

- `episodes` 是全部局数。`type_first_action` 数第一条动作就输入的局；`typed` 数有过输入的局。`first_content_exact`、`first_focus_*`、`first_destination_*` 以 `typed` 为分母，只看每局第一次输入。去掉 `first_` 后以全部输入尝试 `attempts` 为分母。分别核对本条文字、输入前焦点和实际值变化，后两者分目标栏、另一栏和无。分段输入可能单条不全而末态正确。
- `target_focus_lost` 只数第一步确实点中目标又被清掉焦点的局；其中 `refocused` 数重新聚焦目标，`recovered` 还要求末态达标。另看 `missed_first_then_done`：达标前首次输入落空、后来末态达标；与失焦组可以重叠。
- `reached` 含初始就达标的局（`first_done_step=0`）。其中 `acted_after_done` 数首次达标后仍执行过动作的局，`wrote_after_done` 只数确实又写入的局，具体步号见 `post_done_actions`、`post_done_writes`。`immediate_finish` 要求紧接着主动结束。不要把多点一次与重复追加混在一起，也不要把 `final_done` 与 `stop_finish` 混在一起。
