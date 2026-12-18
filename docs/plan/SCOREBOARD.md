# 成绩单

[路线图](sota-plan.md) · [S1 方法](bench-s1.md) · [S2 方法与 OSWorld](bench-s2-osworld.md) · [S3 方法](bench-s3.md)

每次实验后追加一行（`python -m bench.run_scorecard OUT --backend qwen --full --clips CLIPS --clips-f CLIPS_F --gpu "..." --note "..." --scoreboard docs/plan/SCOREBOARD.md`，在 `server/` 下运行，`PYTHONPATH=tools:src`）。不同测试台版本、不同参数的数字不混在一行里；冒烟（不带 `--full`，本机约 4 分钟）的行只说明测试台能跑，不算成绩。

各列：

- **日期**：运行日期。
- **后端版本**：仓库提交（`+dirty` 表示有未提交改动）和后端配置。
- **S1**：反应时间的平均、中位、第 90 百分位（毫秒），点中数/出现的目标数，漏掉数（目标寿命用完），误点数，总时长；括号里是同一台机器上 xdotool 直接点的测试台下限（中位）。默认参数见 bench-s1.md。
- **S2**：成功数/回合数、成功率和 Wilson 95% 区间、任务种数；后面按难度层分（`1`、`2-3`、`4+`、`timed`）。
- **S3**：六项各自的通过数/样本数：① 话中停顿不抢跑 ② 改口接住 ③ 被打断后停下并跟随 ④ 做完收手 ⑤ 旁人说话不响应 ⑥ 画面快速变化。置信区间和首条指令延迟在 `OUT/scorecard.json` 里。
- **显卡条件**：型号、数量、是否和别的实验共用。
- **备注**：`full` 或 `smoke`，以及别的说明。

## 成绩

| 日期 | 后端版本 | S1 | S2 | S3 | 显卡条件 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |

## 测试台下限（脚本对照，不是模型成绩）

| 日期 | 后端版本 | S1 | S2 | S3 | 显卡条件 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-18 | 42efc8d scripted policy (harness check, no model) | mean 243 / median 242 / p90 253 ms, 79/80 hits, 0 missed, 0 misclicks, 20 s (floor 4 ms) | 8/8 = 100% [68%, 100%], 8 tasks; 1: 2/2, 2-3: 3/3, 4+: 2/2, timed: 1/1 | ① 8/8 ② 2/2 ③ 2/2 ④ 8/8 ⑤ 2/2 ⑥ 4/5 | 无（本机 16 核 CPU，共用） | smoke; 测试台自检 |
| 2026-12-18 | 42efc8d qwen path against a stand-in endpoint (plumbing check, no model) | mean 242 / median 244 / p90 250 ms, 80/81 hits, 0 missed, 0 misclicks, 20 s (floor 4 ms) | 8/8 = 100% [68%, 100%], 8 tasks; 1: 2/2, 2-3: 3/3, 4+: 2/2, timed: 1/1 | ① 0/8 ② 0/2 ③ 2/2 ④ 8/8 ⑤ 2/2 ⑥ 5/5 | 无（本机 16 核 CPU，共用） | smoke; 管线自检 |

脚本对照在 ⑥ 里过不了 1.1 秒的对话框是预期的：回合式后端要等 0.5 秒静音，再加 0.3 秒延迟，点击落下时对话框已经关了（见 bench-s3.md）。`fake` 行的 ①② 是 0 也是预期的：假服务的裁判总说"说完了"，停顿和改口时都会抢跑；它的 ⑥ 能过 1.1 秒对话框，因为起草路径在一个 0.25 秒静音单元后就出指令。S1 的约 243 毫秒是整条管线（引擎 0.25 秒单元加执行器固定等待）不含模型的下限（见 bench-s1.md）。
