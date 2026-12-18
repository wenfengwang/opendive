# S2 任务完成：桌面任务套件与 OSWorld

[路线图](sota-plan.md) · [闭环测试台](../research/explore-h-closed-loop.md) · [S1](bench-s1.md) · [S3](bench-s3.md)

## 一、套件

S2 在 `server/tools/closed_loop/` 的虚拟 Linux 桌面（1280x720，Chromium、Mousepad、PCManFM）上跑：说一句话，服务端和后端决定指令，客户端用 xdotool 执行，检查程序读应用自己的状态判成败，不问模型。每条指令照旧用 `grade.py` 按 B(t)（某一时刻能推进任务的输入集合）判为对、错、迟或漏。

- **规模：** 45 种任务，每种英文和中文各一版，共 90 个任务（`closed_loop.tasks.S2`）。其中 16 种是原有的（`ORIGINAL`），29 种是新的（`tasks_more.py`）。
- **难度分层（`Task.level`）：** 单步 `1`（22 个）、2–3 步 `2-3`（40 个）、4 步以上 `4+`（20 个）、含时间窗 `timed`（8 个）。
- **覆盖标签（`Task.tags`）：** 表单 `form`、列表 `list`、表格 `table`、文件管理器 `files`、文本编辑器 `editor`、网页内搜索和筛选 `search`、对话框和弹窗 `dialog`、设置开关 `settings`、拖动 `drag`、滚动 `scroll`、需要读屏上文字 `read`、先点输入框再打字 `click_type`、下拉菜单 `menu`、时间窗 `timed`。
- **怎么跑：** `python -m closed_loop.run --tasks s2 ...`（和原来的条件一样带 `--backend`、`--turn` 等）；`--tasks headline` 仍是原来的 32 个任务，和 explore-h、explore-i 的数字可比。

### 新增的 29 种任务

| 任务 | 层 | 标签 | 英文请求 | 中文请求 | 页面或应用 |
| --- | --- | --- | --- | --- | --- |
| `signup_form` | 4+ | form, click_type | Sign up with the name Maria and the city Boston, accept the terms and create the account. | 姓名填王芳，城市填上海，勾选同意条款，然后创建账户。 | signup.html |
| `select_country` | 2-3 | form, menu | Set the country to Japan. | 把国家改成日本。 | signup.html |
| `radio_shipping` | 1 | form | Choose express shipping. | 选择加急配送。 | signup.html |
| `wizard_finish` | 4+ | form, click_type, dialog | Set up a workspace called Apollo and finish the setup wizard. | 创建一个名叫阿波罗的工作区，并完成设置向导。 | wizard.html |
| `table_sort` | 1 | table | Sort the table by salary. | 按工资给表格排序。 | table.html |
| `table_filter` | 2-3 | table, search, click_type | Filter the table to show only the people in Berlin. | 筛选表格，只显示在柏林的人。 | table.html |
| `table_check` | 2-3 | table | Select the rows of Alice and Carol. | 选中李娜和陈静这两行。 | table.html |
| `table_bulk_delete` | 4+ | table, dialog | Select Bob and David and delete them. | 选中王强和刘洋，把他们删除。 | table.html |
| `search_query` | 2-3 | search, click_type | Search for wireless mouse. | 搜索无线鼠标。 | search.html |
| `search_filter` | 2-3 | search | Show only the items that are in stock and under fifty dollars. | 只显示有货而且五十元以下的商品。 | search.html |
| `search_open` | 4+ | search, click_type | Search for laptop and open the second result. | 搜索笔记本电脑，然后打开第二个结果。 | search.html |
| `dialog_confirm` | 2-3 | dialog, files | Delete the budget file. | 删除预算表文件。 | dialogs.html |
| `dialog_cookie` | 2-3 | dialog | Subscribe to the newsletter. | 订阅这个简报。 | dialogs.html（Cookie 横幅挡住页面） |
| `dialog_keep` | 1 | dialog, read | Don't throw away my changes, keep editing. | 别丢掉我的修改，继续编辑。 | dialogs.html |
| `toast_undo` | timed | timed, dialog | Undo that. | 撤销刚才的操作。 | dialogs.html（"已归档 · 撤销"提示在请求结束后还剩 2.5 秒） |
| `wait_enable` | timed | timed, read | Click Confirm as soon as it turns green. | 确认按钮一变绿就点它。 | dialogs.html（按钮在请求结束 1.5 秒后变绿，2 秒后过期；变绿前点算失败） |
| `settings_two` | 2-3 | settings | Turn on Bluetooth and turn off the sound. | 打开蓝牙，再把声音关掉。 | settings.html |
| `settings_volume` | 2-3 | settings, drag | Drag the volume slider all the way to the right. | 把音量滑块拖到最右边。 | settings.html?volume=1（只能拖，点轨道不跳） |
| `drag_card` | 2-3 | drag | Move the Fix login bug card to Done. | 把修复登录问题这张卡片拖到已完成。 | drag.html（看板） |
| `scroll_find` | 4+ | scroll, read | Open order number 1047. | 打开编号1047的订单。 | list.html（60 个订单） |
| `scroll_up` | 4+ | scroll | Go back to the top of the page and click Edit profile. | 回到页面最上面，点击编辑资料。 | list.html（一开始停在页底） |
| `read_code` | 2-3 | read, click_type | Type the verification code from the screen into the box and verify it. | 把屏幕上的验证码填进输入框，然后验证。 | read.html |
| `read_delayed` | 1 | read, list | Open the details of the order that is delayed. | 打开那个延误订单的详情。 | read.html |
| `read_reply` | 2-3 | read, list | Reply to the email from Lisa. | 回复丽莎发来的邮件。 | read.html |
| `editor_append` | 4+ | editor, click_type | Add a new line that says goodbye at the end of the file and save it. | 在文件末尾另起一行写上再见，然后保存。 | Mousepad，文件里已有一行 |
| `editor_clear` | 2-3 | editor | Delete all the text in the editor and save the file. | 把编辑器里的文字全部删掉，然后保存文件。 | Mousepad |
| `files_nested` | 2-3 | files | Open the Projects folder, then the 2026 folder inside it. | 打开项目文件夹，再打开里面的2026文件夹。 | PCManFM |
| `files_rename` | 4+ | files, click_type, dialog | Rename the notes file to todo. | 把笔记这个文件改名为待办。 | PCManFM（F2 改名对话框） |
| `files_newfolder` | 2-3 | files, click_type, dialog | Create a new folder called Reports. | 新建一个文件夹，名字叫报告。 | PCManFM（新建文件夹对话框） |

检查程序都读应用状态：网页任务读页面上报的状态（提交的表单值、表格的排序和选中行、搜索词和筛选、对话框结果、看板各列的卡片、滑块的值），Mousepad 读存盘后的文件内容和窗口标题里的未保存标记，PCManFM 读窗口标题（当前文件夹）和磁盘上的目录内容。只看最终状态，"做到过但又被撤销"算失败，和原有任务一致。

### 测试台自检（脚本对照）

脚本对照（`--backend scripted`）直接读应用状态、按 B(t) 或计划出指令，延迟 0.2 秒，没有可见的东西时回答 `wait 100` 而不是 `none`（不然含时间窗的任务在目标出现前就结束了这一轮）。它说明每个任务在这个测试台上是做得完的、检查程序和打分是通的，不说明任何模型。

| 结果 | 回合 | 成功 [95% CI] | 中位完成用时 |
| --- | --- | --- | --- |
| 全部 | 90 个任务各 2 次 = 180 | 180/180 = 100% [98%, 100%] | 1.2 秒 |
| 英文 / 中文 | 90 / 90 | 90/90，90/90 | 1.3 秒，1.2 秒 |
| 层 `1` / `2-3` / `4+` / `timed` | 44 / 80 / 40 / 16 | 全部成功 | |

结果目录 `/home/user/work/bench/res/s2_scripted_v2`（不在仓库里），表由 `python -m closed_loop.report DIR` 生成。427 条被打分的指令里 426 条"对"、1 条"迟"（被新鲜度门控丢掉的一条），没有"错"。

**测试台缺陷（已修）：** xdotool 打键盘上没有的字符（中文）时，会临时把字绑到一个空键码上，按完立刻解绑；Chrome 有时在解绑之后才读这个按键，于是丢字，多见于最后一个字。修复前同一次全量脚本对照是 175/180，5 个失败全是中文打字丢字（22 个中文打字回合里丢了 5 个）。现在执行器先用 xmodmap 把这些字绑到空闲键码上再打，绑定保留到下次（`executor.text_steps`）。**此前 explore-h、explore-i 的中文闭环结果也受这个缺陷影响**，中文比英文低的部分里有多少来自它，没有重新量。

### 局限

- **B(t) 在桌面应用上是宽的。** Mousepad 的未保存内容和光标、PCManFM 里选中了哪个图标、对话框输入框里的字，测试台都看不到。这些任务的 B(t) 是"当时可能推进任务的输入"的宽集合，所以这些任务的逐条打分偏宽松（比如单击文件夹图标总算对，即使要双击才能打开）；成败由检查程序判，不受影响。脚本对照在这些任务上照 `Task.plan` 的固定步骤走。
- **拖动需要提示词支持。** 命令语言新增了 `drag X,Y`（按下）和 `release`（松开），中间用 `move X,Y`，执行器和 macOS 客户端的执行方式一致。但现有的提示词（`TURN_PROMPT`、`prompt_wait.txt`）没有教这两个词，默认后端在 `drag_card`、`settings_volume` 上预计会失败，这是默认做法本身的缺口，不是测试台的问题。
- **含时间窗的任务和回合式后端。** 后端回答 `none` 后这一轮就结束，之后的画面变化不会再触发模型；`wait_enable` 要求模型先回答 `wait` 之类再看。这是要量的行为本身。
- **页面是为测试写的。** 元素大、有文字标签；真实网站的密度、加载时间、广告和弹窗没有覆盖。中文任务用的是中文界面，Piper 合成语音，没有噪声。
- **难度标签是按最短操作路径数的**（比如 `read_code` 是点输入框、打字、点验证三步），模型走别的路径（快捷键、回车）步数会不同。

## 二、OSWorld 能不能用

### 是什么（官方页面，2026-12-18 读）

| | OSWorld（1.0，含 OSWorld-Verified） | OSWorld 2.0 / 2.1 |
| --- | --- | --- |
| 任务 | 369 个 Ubuntu 任务（不含 8 个要手动配 Google Drive 的就是 361 个，两种都算官方做法，要写明）；另有 43 个 Windows 任务 | 108 个长任务，31 个自建网站，7 个专业领域；人的中位用时约 1.6 小时，69.6% 的任务超过 1 小时 |
| 应用 | 真实桌面和网页应用、文件读写、跨应用流程（Chrome、LibreOffice、GIMP、Thunderbird、VS Code、VLC 等，见论文） | 报销门户、邮件、银行、聊天、FreeCAD、表格、文档等，含图片、视频、音频、CAD 素材 |
| 判分 | 每个任务一个执行式检查脚本（共 134 种检查函数）读最终状态，0 或 1（部分任务有 0–1 的模糊分）；出错或缺结果按 0 | 500 步内完成与否（二值），另有部分分（每个任务平均 27.25 个检查点），附安全报告 |
| Verified 改了什么 | 2025-07-28：修了约 300 条社区反馈，主要改检查程序（网页变动、反爬、时效、指令歧义、判分容差、系统稳定性）；排行榜要求由维护者跑你的代理 | 2.1（2026-09-16）是修 bug 的版本，固定了任务、素材、网站和镜像版本；OpenAI 的 SkyDive 对比用的是 2.1 |
| 运行环境 | 虚拟机：VMware、VirtualBox、Docker（容器里跑 QEMU，**推荐有 KVM 的主机**）、AWS（最多 50 个并行环境，"一小时内"跑完）等；镜像从 50 GB 压到 25 GB；Docker 一台机器可开 8 到 16 个环境 | Docker 镜像 `xlangai/v2-image@osworld-v2.1` 或 AWS 镜像（1920x1080）；**模拟网站和 GitLab 要自己搭**；任务和素材在需要申请的 Hugging Face 数据集里；Python 3.12 |
| 代理接口 | 每步给截图（也可给无障碍树），代理返回 pyautogui 代码；步数上限由运行参数定（示例 15） | 代理实现一个接口，有 Claude、GPT、Qwen 的参考实现；Qwen 走 OpenAI 兼容接口 |
| 许可 | Apache-2.0 | Apache-2.0 |

### 和我们测试台的差距

| | 我们的测试台 | OSWorld |
| --- | --- | --- |
| 交互方式 | 连续视频（15 帧每秒）加语音，指令经 WebRTC 下发，命令在客户端执行，有新鲜度门控 | 回合式：截图、动作、再截图；指令是文字 |
| 判分 | 最终状态加逐条指令的对、错、迟、漏，带时间 | 只看最终状态，不管时间 |
| 任务 | 短任务（1 到 6 步），页面为测试写的 | 真实应用的长任务（1.0 约 15 到 50 步，2.x 平均 250 步以上） |
| 屏幕 | 1280x720 | 1.0 的虚拟机按配置，2.1 的 AWS 镜像 1920x1080 |
| 语言 | 英文、中文 | 英文 |

### 本机能不能跑

不能实用地跑。本机是没有嵌套虚拟化的云主机：`/proc/cpuinfo` 里没有 `vmx`/`svm`，没有 `/dev/kvm`。Docker 方式会退回纯软件模拟的 QEMU，一台 Ubuntu 桌面虚拟机慢到不可用。磁盘够（剩 219 GB，镜像 25 GB）。

### 结论：能用，作为外部对照，分两步接

1. **先接 OSWorld-Verified（1.0）的回合式跑法（约 2 到 3 人日）。** 在一台开了嵌套虚拟化的 CPU 机器上用 Docker 方式开 4 到 8 个环境，代理用官方的 Qwen 参考实现，通过 OpenAI 兼容接口连 GPU 机上的 vLLM（Qwen3-Omni，和 S2 同一个模型）。先挑不需要 Google 账号和代理的子集（比如 os、chrome、vs_code、libreoffice 各 10 到 20 个，共约 50 个任务）。这给出路线图 S2 的 G3 需要的参照："同一开源模型的回合式成绩和用时"。
2. **再把全双工栈接进 OSWorld（约 5 到 8 人日）。** 写一个 OSWorld 代理适配器：把虚拟机的截图按固定帧率当视频推给我们的服务端，用 Piper 把任务文字念出来，把服务端发回的 `computer.*` 指令翻译成 pyautogui 在虚拟机里执行并回报结果。这样能在同一批任务上比"回合式"和"全双工"的成功率和用时，对应 SkyDive 在 OSWorld 2.1 上的"每个任务约 2 分钟"。
3. **OSWorld 2.x 暂不接。** 要自建 31 个网站和 GitLab、申请数据集，任务人做都要 1.6 小时，现阶段开源模型的回合式成绩也很低，量不出我们关心的差别。到 P2 之后再看。

**待确认：**
- GCP 上我们用的 GPU 机型能否开嵌套虚拟化（GCP 只在部分 Intel 机型上支持）；不能的话，环境放在单独的 CPU 机器上，模型留在 GPU 机上。
- 官方 Qwen 参考实现的提示词和动作格式是为 Qwen-VL 系列写的，Qwen3-Omni 能否直接用、要改多少。
- 每个环境的内存（官方只提到 AWS 的 t3.medium、t3.large，约 4 到 8 GB）和单任务的实际用时，要试跑才知道。
- 跑 OSWorld 的 Web 类任务需要访问外网网站，和"除官方文档外不联网"的规矩冲突，要 owner 定。
