# 完整文字和当前截图：下一步能否表达？

**语法可表示 ≠ 允许执行。** 这里只比较模型对同一请求、截图和已执行历史的单条提议。没有执行器、真实键鼠、任务判定或自动续步。与原 18 题、表单焦点、逐拍、语音和正式评测分开，不能混算。仅在内存里用加载替身核过接口，未验证真实权重或实际任务覆盖率。

先给出含具体参数的参考动作，用 `screen_actions.representable(line)` 检查它能否写成一条规范行，再判断模型提议是否合理。只有旧动作的种类、不知道文本、按键或坐标时，不能当作可表达。某条参考路径不能表示，也不能证明不存在其他路径。提议不符可能是读图、定位、规划或输出格式问题，不能只凭这一步给模型能力下结论。

## 能写什么

所有候选在生成前使用[同一提示、语法和历史检查](screen_actions.py)，保留各模型原生思考通道、终止和截断检查。下列规范行还要通过[真实解析器](../native_data/episode.py)，一次恰好得到一条完整命令，不接受待定位描述；仅核对解析，不传出命令对象。

| 提议 | 边界 |
| --- | --- |
| `click X,Y`、`double X,Y`、`rclick X,Y`、`move X,Y` | 左击、双击、右击、移动。左上原点，整图 0..1000 十进制整数，无符号、无前导零。解析器可把 1000 映射为宽或高本身，不修正坐标，不证明命中。 |
| `scroll DY` | 纵向像素，正下负上，绝对值 1..1000，不带横向分量。不能证明哪个区域会滚动。 |
| `type "TEXT"` | 1..64 个字符，至少一个 ASCII 字母、ASCII 数字或 U+4E00..U+9FFF 汉字。另只许普通半角空格、`,，。-`；保留引号内首尾和连续空格，解析后逐字核对。无转义、控制字符、路径分隔符、英文句点或模板标记。不证明焦点、输入法或落字结果。 |
| `press KEY` | `tab enter escape space left right up down home end pageup pagedown` 中的一个，不接受别名或修饰键。 |
| `hotkey COMBO` | 只认原样的 `ctrl+z`、`ctrl+shift+z`、`ctrl+a`、`ctrl+f`、`ctrl+b`、`ctrl+i`、`ctrl+u`、`shift+left`、`shift+right`、`shift+up`、`shift+down`、`shift+home`、`shift+end`、`ctrl+shift+left`、`ctrl+shift+right`。不按按键任意组合，不支持剪贴板、系统、运行、终端、启动、窗口切换或删除快捷键。 |
| `finish` | 模型认为已经完成，不是成功证据，不进历史。 |

没有三击、拖动、按住不放、自由代码、批量或多行操作。允许的普通文字仍可能有特殊含义，同一按键在不同应用里也可能提交、打开或改变内容。白名单不判断目标环境和安全性，不能拿来授权执行。

## 仅限进程内调用

`server/src` 和 `server/tools` 在模块路径上。只有在获准的离线隔离环境里，才能使用审计过的只读本地快照和依赖；不接宿主用户目录、密钥、显示或输入设备。MiniCPM 还需审计快照代码。示意中的 `model_dir` 为本地快照目录，`image` 为当前 1280×720 RGB 图，`request` 为非空完整文字：

```python
from pathlib import Path
from ceiling import screen_actions

propose = screen_actions.factory(model=Path(model_dir), adapter='visual_models')
result = propose(image=image, request=request, history=())
proposal = result['proposal']
```

`visual_models` 对应 Qwen3.8、Qwen3.6 和 UI-Mate 统一格式，不用腾讯 XML。其余选择 `gemma_av`（开思考）、`qwen_omni`、`minicpm`。只送像素副本、请求和按时间排列的已执行规范行元组；每次独立生成。历史的来源和真实性由调用方核实，不能把模型提议当成执行反馈。

入口只接受关键字参数，不是通用 `--adapter`。返回 `protocol="screen_actions"` 和 `proposal`，没有可供原闭环调用的 `line`。拒答、失败、截断、非法边界和不合语法时提议为空，不重试、不从原文捞命令。保留原生最终回答 `raw`、生成预算、终止原因及模型各自的核验字段。不得将原文或提议接到桌面。

在 `server` 下用项目虚拟环境跑[内存专测](../../tests/test_ceiling_screen_actions.py)：

```bash
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=src:tools \
  "$PY" -m pytest --noconftest -p no:cacheprovider -q tests/test_ceiling_screen_actions.py
```
