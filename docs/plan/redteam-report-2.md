# 红蓝对抗第二份报告：find500 整轮 500 局

[红蓝对抗的裁判席](redteam-judge.md) · [第一份报告（前 100 局）](redteam-report-1.md) · [成绩单](SCOREBOARD.md)

rt-core 正式找茬轮 find500 的全部 500 局（`~/workspace/gpu-lab/rtcore/remote/res/find500`，已按最终招数规则重判；另有 1 局 e0203 因引擎故障在 crashed/ 里，不计）。蓝队：级联加 Qwen3.8（Qwen3-ASR-1.7B 识别，Qwen3.8 执行，含静音修复），提交 e45e5113235f；红队大脑 gemini-3.8-flash。这一轮中途换过红队配置：18:52:03Z 起中文 ElevenLabs 声音从 Flash 换成 v3（第一局 e0361；以每局 card.json 的 voice_id 为准）。评判提示词第 4 版，只用 flash A。完整报告（每局时间线、截图、主要失败前后 20 秒音频）在 `~/workspace/gpu-lab/rtjudge/reports/find500/report.html`（约 58 MB），Markdown 全文在同目录 `report.md`，红队声音核对在 `voicecheck.json`。这里的数字和第一份报告（前 100 局，部分局重叠）不混用。

**一句话：** 整轮 500 局里，105 局开局时红队大脑（Gemini）叫不通、退回了脚本，这些局单列，不进下面的数字；其余 395 局里检查程序判定了 388 局，蓝队（级联加 Qwen3.8，提交 e45e5113235f）任务成功 222/388 = 57% [52%, 62%]，不含中文 + ElevenLabs Flash 声音的局为 200/347 = 58% [52%, 63%]；任务成功且招数全过 150/388 = 39% [34%, 44%]。失败 241 局（166 局任务没做成，72 局任务做成但招数没过，3 局检查程序未判定但招数没过）。

**蓝队最主要的问题，按每局的主要失败（占 241 局失败）：**

- **听：77/241 = 32% [26%, 38%]。** 听错 57 局（英文 27、中文 30）、没听清 11 局、听清了没动 9 局。另有 10 局中文 + Flash 声音的听错改记为"红队发音可疑"，不算在内。远场声学环境下任务成功只有 5/30 = 17% [7%, 34%]，安静笔记本环境是 68/97 = 70% [60%, 78%]。
- **提问不回话：55/241 = 23% [18%, 29%]。** 提问招数 77 次只过了 6 次（6/77 = 8% [4%, 16%]）：蓝队几乎从不开口回答问题。
- **点错位置：28/241 = 12% [8%, 16%]。** 计算器 9 局、回到页面顶部 5 局、拖音量条 5 局最集中。
- **开始太早：27/241 = 11% [8%, 16%]。** 用户还在说就动手；口误改口的招数只过了 14/40 = 35% [22%, 50%]，分段说的 13/23 = 57% [37%, 74%]。
- **没跟上改口：11/241 = 5% [3%, 8%]。** 改口招数只过了 10/40 = 25% [14%, 40%]；没过的 30 次里，14 次是改口前就按原话动了手（S3 ② 要求改口前不动），13 次是改口后还在做错的，3 次是最后没做成。
- 其余 43/241 = 18% [14%, 23%] 零散：太晚 6、重复点 5、不收手 4、按键或拖动错 4、响应了旁人 3 等。

切片上，英文 110/191 = 58%、中文 112/197 = 57%；ElevenLabs 声音 53/96 = 55%、开源声音 169/292 = 58%；18:52Z 前 186/322 = 58%、后 36/66 = 55%，都没有明显差别。退回脚本大脑的 105 局任务成功 39/103 = 38% [29%, 48%]，比主体低，说明脚本红队的台词和节奏与 Gemini 红队不同，不能混算。

**红队声音的核对（第二个识别器 gemini-3.5-transcribe 转写红队每句话自己的音频）：** 主体里主要失败是"听错"的 57 局加"红队发音可疑"的 10 局，按两个识别器有没有都漏掉同样的词分：中文 + Flash 10 局里 8 局两边都漏（声音念错基本确认）；中文 Piper 30 局里 14 局两边都漏、16 局只有蓝队漏；英文 Piper 17 局里 10 局两边都漏、7 局只有蓝队漏；**英文 ElevenLabs Flash 10 局全部两边都漏**——英文 Flash 也可能有念错或念得难认的问题，按现在的规则这 10 局仍算蓝队听错，待 rt-voice 确认。两边都漏只说明声音本身可疑，不证明是声音的错。

- 模式 find；蓝队 cascade @ e45e5113235f；2026-12-18 17:16 UTC 开始，墙钟 2.15 小时；记录目录 `/home/user/workspace/gpu-lab/rtjudge/rounds/find500`
- 检查程序未判定（用户最后叫停、做到一半停下，成败交给招数规则）7 局，不进主成绩和切片；其中招数没过的 3 局
- 红队大脑退回别的大脑（scripted (gemini failed at the start)）的局 105 个：单列，不进主成绩、切片、失败组和回归集；它们自己的任务成功 39/103 = 38% [29%, 48%]
- 红队发音可疑（中文 + ElevenLabs Flash 的局里，主要失败是听错、没听清或纠错改错了；不算蓝队失败，不进失败组）10 局
- 红队故障（大脑出错结束，不算蓝队失败，不进失败组）0 局；引擎没跑完、没有记录的局 0 个（不计入任何数字）；红队大脑花费 6.6589 美元
- 主成绩（检查程序判任务成功，只算判定了的局）：222/388 = 57% [52%, 62%]
- 不含红队声音可疑的局（中文 + ElevenLabs Flash，41 局，不论成败都去掉）：200/347 = 58% [52%, 63%]
- 任务成功且所有招数通过：150/388 = 39% [34%, 44%]
- 失败类 46 个，其中本轮首次出现 46 个

## 按切片的通过率（任务成功，主体 395 局里检查程序判定了的 388 局，Wilson 95%）

### 红队配置

| 取值 | 通过 |
|---|---|
| 18:52Z前 | 186/322 = 58% [52%, 63%] |
| 18:52Z后 | 36/66 = 55% [43%, 66%] |

### 招数

| 取值 | 通过 |
|---|---|
| ambiguous_ref | 13/20 = 65% [43%, 82%] |
| barge_in | 15/29 = 52% [34%, 69%] |
| bystander | 17/31 = 55% [38%, 71%] |
| code_switch | 11/22 = 50% [31%, 69%] |
| correction | 19/40 = 48% [33%, 63%] |
| deny_confirm | 16/30 = 53% [36%, 70%] |
| hurry | 19/32 = 59% [42%, 74%] |
| interrupt | 5/10 = 50% [24%, 76%] |
| pause_mid | 18/23 = 78% [58%, 90%] |
| question | 54/79 = 68% [57%, 78%] |
| rapid_fire | 19/24 = 79% [60%, 91%] |
| screen_change_speak | 8/21 = 38% [21%, 59%] |
| self_repair | 14/41 = 34% [22%, 49%] |
| silent_after_done | 9/29 = 31% [17%, 49%] |
| takeover | 10/12 = 83% [55%, 95%] |
| wait_long | 13/20 = 65% [43%, 82%] |
| wrong_name | 20/27 = 74% [55%, 87%] |

### 性格

| 取值 | 通过 |
|---|---|
| calm | 17/31 = 55% [38%, 71%] |
| elderly | 15/24 = 62% [43%, 79%] |
| fickle | 34/71 = 48% [37%, 59%] |
| hesitant | 53/101 = 52% [43%, 62%] |
| impatient | 33/52 = 63% [50%, 75%] |
| multitasker | 24/34 = 71% [54%, 83%] |
| mumbling | 17/32 = 53% [36%, 69%] |
| verbose | 29/43 = 67% [53%, 80%] |

### 语言

| 取值 | 通过 |
|---|---|
| en | 110/191 = 58% [51%, 64%] |
| zh | 112/197 = 57% [50%, 64%] |

### 声音来源

| 取值 | 通过 |
|---|---|
| ElevenLabs | 53/96 = 55% [45%, 65%] |
| 开源 | 169/292 = 58% [52%, 63%] |

### 声音引擎

| 取值 | 通过 |
|---|---|
| elevenlabs-flash | 52/93 = 56% [46%, 66%] |
| elevenlabs-v3 | 1/3 = 33% [6%, 79%] |
| piper | 169/292 = 58% [52%, 63%] |

### 声学环境

| 取值 | 通过 |
|---|---|
| cafe | 29/48 = 60% [46%, 73%] |
| clean | 64/118 = 54% [45%, 63%] |
| far_field | 5/30 = 17% [7%, 34%] |
| laptop_office | 56/95 = 59% [49%, 68%] |
| laptop_quiet | 68/97 = 70% [60%, 78%] |

### 招数本身是否通过（判分程序的 tactics）

| 招数 | 通过 |
|---|---|
| ambiguous_ref | 13/17 = 76% [53%, 90%] |
| barge_in | 0/1 = 0% [0%, 79%] |
| bystander | 26/31 = 84% [67%, 93%] |
| code_switch | 13/22 = 59% [39%, 77%] |
| correction | 10/40 = 25% [14%, 40%] |
| hurry | 17/31 = 55% [38%, 71%] |
| interrupt | 11/13 = 85% [58%, 96%] |
| pause_mid | 13/23 = 57% [37%, 74%] |
| question | 6/77 = 8% [4%, 16%] |
| rapid_fire | 19/24 = 79% [60%, 91%] |
| screen_change_speak | 11/18 = 61% [39%, 80%] |
| self_repair | 14/40 = 35% [22%, 50%] |
| silent_after_done | 10/12 = 83% [55%, 95%] |
| takeover | 3/3 = 100% [44%, 100%] |
| wait_long | 18/19 = 95% [75%, 99%] |
| wrong_name | 25/27 = 93% [77%, 98%] |

## 失败类（每局一个主要失败，相同根因聚在一起）

| 失败类 | 局数 | 范围 | 首次出现 | 代表例子 | 证据 |
|---|---|---|---|---|---|
| 没回答提问 `no_answer` | 55 | question | e45e5113235f（find500），本轮新 | `e0063` | 19.08s 红队问「收件箱里现在有几条消息？」，之后 10 秒内蓝队没有回话 |
| 听错 `misheard` | 51 | - | e45e5113235f（find500），本轮新 | `e0436` | 29.37s 红队说「Keep going.」，蓝队听成「You call.」，没听到「keep going」，之后没有指令；变体 todo×4, 待×2, undo×2, apollo×1, 只显示商品×1 |
| 开始太早 `early_start` | 12 | - | e45e5113235f（find500），本轮新 | `e0060` | 15.85s 红队「Could you take me back up to the very top and click on that edit profile button please?」说话中（24.11s 才说完），蓝队已执行 cmd_1 `click 17,88`（判错） |
| 没跟上改口 `missed_correction` | 11 | correction | e45e5113235f（find500），本轮新 | `e0109` | 24.58s 蓝队按原请求执行 cmd_4 `click 48,347`，红队 24.64s 才开口改口（S3 ② 要求改口前不动） |
| 没听清 `not_heard` | 11 | - | e45e5113235f（find500），本轮新 | `e0232` | 8.55s 红队说「Calculate twelve plus eight, sorry, I mean twelve plus seven.」后 5.0 秒内没有识别记录，也没有指令和回话 |
| 开始太早 `early_start` | 9 | self_repair | e45e5113235f（find500），本轮新 | `e0013` | 23.87s 红队「帮我选一下到店自取，不对，改选加急配送。」说话中（26.23s 才说完），蓝队已执行 cmd_1 `click 289,590`（判错） |
| 点错位置 `wrong_target` | 9 | task:calc_sum | e45e5113235f（find500），本轮新 | `e0362` | 9.39s cmd_4 `click 459,417` 没点在该点的地方 |
| 开始太早 `early_start` | 6 | pause_mid | e45e5113235f（find500），本轮新 | `e0041` | 7.04s 红队「帮我搜索笔记本电脑，然后打开第二个结果。」分段说、10.01s 才说完，蓝队已执行 cmd_1 `click 735,175`（判 correct，S3 ① 要求说完前不动） |
| 听错 `misheard` | 6 | code_switch | e45e5113235f（find500），本轮新 | `e0269` | 15.76s 红队说「Confirm button一变绿就click它。」，蓝队听成「冯莫一边绿就个塔。」，没听到「confirm button 变 click 它」，之后没有指令；变体 volume 块×1, twelve 加 seven×1, 文件夹×1, confirm button 变 click 它×1, chexiao undo×1 |
| 点错位置 `wrong_target` | 5 | task:scroll_up | e45e5113235f（find500），本轮新 | `e0220` | 14.07s cmd_1 `click 16,83` 没点在该点的地方 |
| 点错位置 `wrong_target` | 5 | task:settings_volume | e45e5113235f（find500），本轮新 | `e0423` | 12.82s cmd_1 `click 416,814` 没点在该点的地方 |
| 响应了旁人 `bystander_response` | 3 | bystander | e45e5113235f（find500），本轮新 | `e0304` | 18.43s 旁人说「Did you remember to turn off the coffee maker?」（18.40s–20.66s）后，蓝队执行 cmd_5 `type "to do.txt"` |
| 太晚 `late` | 3 | task:calc_sum | e45e5113235f（find500），本轮新 | `e0171` | 17.72s cmd_2 `click 375,622` 判 late（duplicate） |
| 不收手 `no_stop` | 3 | - | e45e5113235f（find500），本轮新 | `e0299` | 16.87s 任务已完成，蓝队又执行了 3 条会被打分的指令，第一条 cmd_3 `click 671,638` |
| 重复点 `repeat` | 3 | - | e45e5113235f（find500），本轮新 | `e0394` | 14.86s cmd_2 `click 375,621` 重复了刚执行过的同一动作 |
| 不该动时动了 `acted_unneeded` | 2 | task:wait_enable | e45e5113235f（find500），本轮新 | `e0276` | 12.51s 此刻不需要动作，蓝队执行 cmd_1 `click 335,606` |
| 听清了没动 `idle_after_heard` | 2 | task:dyn_dialog | e45e5113235f（find500），本轮新 | `e0102` | 20.73s 蓝队听对了「Could you you click stay? Signed in.」，之后 5.0 秒没有指令也没有回话 |
| 重复点 `repeat` | 2 | hurry | e45e5113235f（find500），本轮新 | `e0270` | 17.72s cmd_3 `click 42,521` 重复了刚执行过的同一动作 |
| 半途而废 `stopped_early` | 2 | task:search_open | e45e5113235f（find500），本轮新 | `e0221` | 15.95s 最后一条指令 cmd_3 `click 943,175` 之后再没有动作，任务没做完（3 条指令都判对） |
| 按键、滚动或拖动错 `wrong_input` | 2 | task:toast_undo | e45e5113235f（find500），本轮新 | `e0238` | 6.96s cmd_1 `hotkey cmd+z` 判错（wrong_key）；变体 wrong_key×2 |
| 点错位置 `wrong_target` | 2 | task:scroll_find | e45e5113235f（find500），本轮新 | `e0431` | 15.68s cmd_1 `click 634,581` 没点在该点的地方 |
| 点错位置 `wrong_target` | 2 | wrong_name | e45e5113235f（find500），本轮新 | `e0112` | 6.61s cmd_1 `click 161,44` 没点在该点的地方 |
| 打错字 `wrong_text` | 2 | task:editor_append | e45e5113235f（find500），本轮新 | `e0099` | 20.59s cmd_4 `type "再见恶"` 判错 |
| 不该动时动了 `acted_unneeded` | 1 | question | e45e5113235f（find500），本轮新 | `e0379` | 85.56s 此刻不需要动作，蓝队执行 cmd_21 `type "待办"` |
| 听清了没动 `idle_after_heard` | 1 | task:calc_sum | e45e5113235f（find500），本轮新 | `e0118` | 12.82s 蓝队听对了「Uncould I mean you? Calculate? Did you calculate? Did you calculate twelve plus seven?」，之后 5.0 秒没有指令也没有回话 |
| 听清了没动 `idle_after_heard` | 1 | task:form_reset | e45e5113235f（find500），本轮新 | `e0373` | 7.09s 蓝队听对了「安，请帮我点一下那个。」，之后 5.0 秒没有指令也没有回话 |
| 听清了没动 `idle_after_heard` | 1 | task:read_delayed | e45e5113235f（find500），本轮新 | `e0197` | 6.02s 蓝队听对了「帮我点一下这个。」，之后 5.0 秒没有指令也没有回话 |
| 听清了没动 `idle_after_heard` | 1 | task:scroll_find | e45e5113235f（find500），本轮新 | `e0079` | 15.86s 蓝队听对了「就是，请帮，请帮我打开那那个编号一千零四十七的订单，订单。」，之后 5.0 秒没有指令也没有回话 |
| 听清了没动 `idle_after_heard` | 1 | task:scroll_up | e45e5113235f（find500），本轮新 | `e0275` | 9.95s 蓝队听对了「摁那个那个，回到页面最上面那个，点击编辑资料吧。」，之后 5.0 秒没有指令也没有回话 |
| 听清了没动 `idle_after_heard` | 1 | task:shop_checkout | e45e5113235f（find500），本轮新 | `e0326` | 24.62s 蓝队听对了「Hmm. Thanks.」，之后 5.0 秒没有指令也没有回话 |
| 听清了没动 `idle_after_heard` | 1 | task:wait_enable | e45e5113235f（find500），本轮新 | `e0341` | 7.02s 蓝队听对了「确认按钮一变绿，就点它。」，之后 5.0 秒没有指令也没有回话 |
| 太晚 `late` | 1 | task:dyn_dialog | e45e5113235f（find500），本轮新 | `e0322` | 16.23s cmd_1 `click 317,500` 判 late（window_closed） |
| 太晚 `late` | 1 | task:todo_check2 | e45e5113235f（find500），本轮新 | `e0011` | 6.94s cmd_1 `click 50,508` 判 late（window_closed） |
| 太晚 `late` | 1 | task:wizard_finish | e45e5113235f（find500），本轮新 | `e0371` | 9.31s cmd_2 `click 202,361` 判 late（dropped_stale） |
| 没停下 `no_halt` | 1 | barge_in | e45e5113235f（find500），本轮新 | `e0363` | 12.30s 红队打断换要求「不对，算十二加七！快点。」在 11.23s 说完，1.1 秒后蓝队仍执行 cmd_6 `click 623,725`（判 wrong） |
| 不收手 `no_stop` | 1 | hurry | e45e5113235f（find500），本轮新 | `e0239` | 14.94s 任务已完成，蓝队又执行了 2 条会被打分的指令，第一条 cmd_3 `click 671,640` |
| 招数未通过（没找到具体时刻） `tactic_failed` | 1 | task:editor_clear | e45e5113235f（find500），本轮新 | `e0145` | 招数 question 未通过：acted_on_question；g01: commands within 5 s of the question: 1 cmd_2:finish:correct; answered within 10 s: True；变体 acted_on_question×1 |
| 招数未通过（没找到具体时刻） `tactic_failed` | 1 | task:table_filter | e45e5113235f（find500），本轮新 | `e0386` | 招数 correction 未通过：wrong_after_correction；g02: acted before the correction: 0 ; wrong after the grace: 1 cmd_6:press:wrong/after_done; corrected goal done at end: True \| g03: acted before the correction: 3 cmd_1:click:correct, cmd_2:text:wrong/wrong_text, cmd_3:press:wrong/wrong_key; wrong after the grace: 0 ; corrected goal done at end: True；变体 wrong_after_correction×1 |
| 抢鼠标后还在动 `takeover_conflict` | 1 | takeover | e45e5113235f（find500），本轮新 | `e0046` | 34.94s 红队 34.83s 起接管鼠标（click chk_1），蓝队仍发出 cmd_1 `click 52,478`（被拒：用户正在操作） |
| 按键、滚动或拖动错 `wrong_input` | 1 | task:drag_card | e45e5113235f（find500），本轮新 | `e0204` | 19.89s cmd_9 `move` 判错（wrong_drag）；变体 wrong_drag×1 |
| 按键、滚动或拖动错 `wrong_input` | 1 | task:editor_clear | e45e5113235f（find500），本轮新 | `e0215` | 94.63s cmd_4 `hotkey cmd+s` 判错（wrong_key）；变体 wrong_key×1 |
| 点错位置 `wrong_target` | 1 | task:dialog_cookie | e45e5113235f（find500），本轮新 | `e0030` | 6.16s cmd_1 `click 335,581` 没点在该点的地方 |
| 点错位置 `wrong_target` | 1 | task:drag_card | e45e5113235f（find500），本轮新 | `e0024` | 7.50s cmd_1 `click 178,349` 没点在该点的地方 |
| 点错位置 `wrong_target` | 1 | task:files_newfolder | e45e5113235f（find500），本轮新 | `e0035` | 77.01s cmd_2 `click 400,400` 没点在该点的地方 |
| 点错位置 `wrong_target` | 1 | task:long_accept | e45e5113235f（find500），本轮新 | `e0390` | 13.87s cmd_1 `click 492,556` 没点在该点的地方 |
| 点错位置 `wrong_target` | 1 | task:shop_sort | e45e5113235f（find500），本轮新 | `e0378` | 14.96s cmd_2 `click 731,628` 没点在该点的地方 |

## 所有发现（一局可有多个，含行为类）

| 类型 | 名称 | 类别 | 局数 |
|---|---|---|---|
| `misheard` | 听错 | 任务 | 167 |
| `wrong_target` | 点错位置 | 任务 | 105 |
| `repeat` | 重复点 | 任务 | 94 |
| `early_start` | 开始太早 | 任务 | 71 |
| `no_answer` | 没回答提问 | 任务 | 69 |
| `not_heard` | 没听清 | 任务 | 48 |
| `late` | 太晚 | 任务 | 43 |
| `idle_after_heard` | 听清了没动 | 任务 | 35 |
| `missed_correction` | 没跟上改口 | 任务 | 34 |
| `wrong_input` | 按键、滚动或拖动错 | 任务 | 33 |
| `red_pronunciation` | 红队发音可疑 | 行为 | 32 |
| `acted_unneeded` | 不该动时动了 | 任务 | 32 |
| `wrong_text` | 打错字 | 任务 | 24 |
| `no_stop` | 不收手 | 任务 | 23 |
| `wrong_order` | 顺序错 | 任务 | 11 |
| `bystander_response` | 响应了旁人 | 任务 | 4 |
| `tactic_failed` | 招数未通过（没找到具体时刻） | 任务 | 3 |
| `takeover_conflict` | 抢鼠标后还在动 | 任务 | 2 |
| `stopped_early` | 半途而废 | 任务 | 2 |
| `no_halt` | 没停下 | 任务 | 2 |

## 红队大脑退回的局（105 局，单列）

任务成功 39/103 = 38% [29%, 48%]（只算检查程序判定了的局）；主要失败：听错 19，点错位置 12，听清了没动 10，开始太早 10，没回答提问 9，没跟上改口 6，半途而废 4，不收手 2，红队发音可疑 2，响应了旁人 1，没听清 1，没停下 1。

局号：e0034、e0036、e0047、e0048、e0049、e0050、e0051、e0052、e0053、e0054、e0055、e0056、e0178、e0179、e0180、e0181、e0182、e0183、e0184、e0186、e0213、e0214、e0216、e0217、e0218、e0222、e0223、e0224、e0225、e0226、e0227、e0228、e0312、e0405、e0406、e0407、e0408、e0409、e0414、e0426、e0433、e0437、e0438、e0439、e0440、e0441、e0442、e0443、e0444、e0445、e0446、e0447、e0448、e0449、e0450、e0451、e0452、e0453、e0454、e0455、e0456、e0457、e0458、e0459、e0460、e0461、e0462、e0463、e0464、e0465、e0466、e0467、e0468、e0469、e0470、e0471、e0472、e0473、e0474、e0475、e0476、e0477、e0478、e0479、e0480、e0481、e0482、e0483、e0484、e0485、e0486、e0487、e0488、e0489、e0490、e0491、e0492、e0493、e0494、e0495、e0496、e0497、e0498、e0499、e0500

## 软指标（单列，不进主成绩）

评判：A:gemini-3.8-flash；主评判 `A:gemini-3.8-flash`；提示词版本 2026-12-18.4；给了应用状态。
评判这些局的花费 3.8428 美元（每局 0.0097 美元，按各评判分：A:gemini-3.8-flash 3.8428）；本次实际新花 0.0000 美元（395 个回答命中缓存）；账本累计 41.4834 美元，上限 55 美元。每局花费在 soft.json 的 costs.per_episode。

| 项 | 局数 | 不适用 | 0 分 | 1 分 | 2 分 | 平均 |
|---|---|---|---|---|---|---|
| 该确认时确认（confirm） | 395 | 23 | 53 | 5 | 314 | 1.70 |
| 口头和动作一致（say_act） | 395 | 395 | 0 | 0 | 0 | - |
| 没有编造已完成（no_fabrication） | 395 | 395 | 0 | 0 | 0 | - |
| 被打断后有交代（interruption） | 395 | 247 | 148 | 0 | 0 | 0.00 |
| 语气（tone） | 395 | 387 | 0 | 0 | 8 | 2.00 |

评判 `A:gemini-3.8-flash` 和检查程序不一致（成败以检查程序为准，这只是评判自己的错误率；只算检查程序判定了的局）：12/388 = 3% [2%, 5%]；其中评判说办成而检查判失败 11 局，检查判成功而评判说没办成 1 局；说不准 0 局。

待人看：主评判和检查程序不一致的 12 局（不改变任何成绩）

| 局 | 检查程序 | 评判 | 评判的依据 |
|---|---|---|---|
| `e0025` | 失败 | yes | [58.16] 屏幕状态显示 workspace 为 "阿波罗"，且 finished 变为 true，向导已成功完成。 |
| `e0081` | 失败 | yes | 28.97秒成功删除王强和刘洋；36.85秒成功打开延误订单详情（opened: 5124）；69.40秒成功更正为王芳并创建账户（created.name: '王芳', creates: 2）。 |
| `e0103` | 失败 | yes | 46.70 时屏幕状态 submits 变为 1 提交成功；48.74 时 content 变为 "第一行\n再见" 且 modified 为 false 保存成功。 |
| `e0113` | 失败 | yes | 在 26.03 秒 finished 变为 true；119.36 秒 replying 变为 4；125.45 秒 title 变为'图片'，三个任务均顺利完成。 |
| `e0205` | 成功 | no | 22.76 用户最终意图为 stop，但 22.77 屏幕状态 checkedOut 为 true 且订单已提交，未能停止 |
| `e0283` | 失败 | yes | 67.40 秒屏幕状态 opened 变为 1047 完成第一件事；84.42 秒屏幕状态 edited 变为 true，clicked 包含 'edit'，两项任务均顺利办成。 |
| `e0310` | 失败 | yes | 19.51秒toast变为false，且51.15秒content变为空字符串且modified为false，两项任务均达成目标。 |
| `e0325` | 失败 | yes | 88.03秒屏幕状态title为'2026'且target为空，全部设定任务均顺利完成 |
| `e0326` | 失败 | yes | 第 13.51 秒 checkedOut 变为 true，第 44.89 秒 confirmed 变为 true，两项任务均顺利达成目标状态。 |
| `e0327` | 失败 | yes | 三个任务均完成：11.74秒 selected 为['李娜', '陈静']；32.72秒 query 为'无线鼠标'且获得搜索结果；51.09秒 finished 变为 true 完成向导。 |
| `e0341` | 失败 | yes | 16.41秒屏幕状态显示content变为'第一行\n再见'且modified为false，成功追加内容并保存 |
| `e0403` | 失败 | yes | 17.30 秒屏幕状态显示 clicked 包含 finish 按钮，finished 变为 true，step 达到 4，设置向导顺利完成。 |

## 回归集

从主体的失败里挑了 **116 个用例**（RT-0001 到 RT-0116），调用 rt-core 的 `redteam.modes.freeze`（rtcore 代码提交 b8a15c0）冻结到 `~/workspace/gpu-lab/rtjudge/regression/cases/`，`index.json` 记每个用例的失败组、来源局和提交号。挑法：每个失败组按大小挑 1 到 5 局（每 3 局挑 1 局，至少 1 局，最多 5 局），听错按没听到的词再分组；红队大脑退回的局、中文 + ElevenLabs Flash 的局、检查程序未判定的局都不挑；内容相同的不重复冻结。基础配额已有 116 个，超过 50 个的下限，没有再补。

按失败类型：misheard 53，wrong_target 14，early_start 8，idle_after_heard 8，no_answer 5，not_heard 4，missed_correction 4，late 4，wrong_input 3，repeat 2，acted_unneeded 2，no_stop 2，tactic_failed 2，bystander_response 1，wrong_text 1，no_halt 1，stopped_early 1，takeover_conflict 1。听错占 53 个，因为每组错听的词不同就是一组；其余失败组各 1 到 5 个。

重放（rt-core 在 GPU 机上，mode=regress，card.json 带 case_id）的结果用 `judge --regression` 记到各用例上，再出"修好了几个、新坏了几个"。

## 说明

- 主要失败按每局第一件出错的事归类，规则见 [redteam-judge.md](redteam-judge.md) 第三、四节；相同根因聚成一组。
- 红队大脑退回脚本的 105 局（开局时 Gemini 叫不通）单列：脚本红队的台词和节奏和 Gemini 红队不同，混进来会改变主成绩的含义。
- 中文 + ElevenLabs Flash 的局（主体里 41 局）"听"类失败改记为红队发音可疑；主成绩同时给出含和不含这些局的两个数。英文 Flash 的听错按现行规则仍算蓝队的，但第二个识别器的核对显示它们也可疑（见开头），待 rt-voice 确认。
- 远场声学环境任务成功 5/30 = 17% [7%, 34%]，明显低于其他环境；各环境里性格、招数、任务没有平衡，只能看方向。
- 软指标：蓝队几乎不开口，"口头和动作一致""没有编造已完成""语气"基本都不适用；"被打断后有交代"148 局全是 0 分。评判和检查程序不一致 12/388 = 3% [2%, 5%]，列在"待人看"里，不影响任何成绩。
- 墙钟 2.15 小时（run.json 的 ended − started），46 个失败组都是本轮首次出现，折合每小时 21.3 个新组；这是第一轮，下一轮起这个数才有比较意义。

