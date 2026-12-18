# 成绩单

[路线图](sota-plan.md) · [S1 方法](bench-s1.md) · [S2 方法与 OSWorld](bench-s2-osworld.md) · [S3 方法](bench-s3.md)

每次实验后追加一行（`python -m bench.run_scorecard OUT --backend qwen --full --clips CLIPS --clips-f CLIPS_F --gpu "..." --note "..." --scoreboard docs/plan/SCOREBOARD.md`，在 `server/` 下运行，`PYTHONPATH=tools:src`）。不同测试台版本、不同参数的数字不混在一行里；冒烟（不带 `--full`，本机约 4 分钟）的行只说明测试台能跑，不算成绩。

各列：

- **日期**：运行日期。
- **后端版本**：仓库提交（`+dirty` 表示有未提交改动）和后端配置。
- **S1**：反应时间的平均、中位、第 90 百分位（毫秒），点中数/出现的目标数，漏掉数（目标寿命用完），误点数，总时长；括号里是同一台机器上 xdotool 直接点的测试台下限（中位）。默认参数见 bench-s1.md。
- **S2**：成功数/回合数、成功率和 Wilson 95% 区间、任务种数；后面按难度层分（`1`、`2-3`、`4+`、`timed`）。
- **S3**：六项各自的通过数/样本数：① 话中停顿不抢跑 ② 改口接住 ③ 被打断后停下并跟随 ④ 做完收手 ⑤ 旁人说话不响应 ⑥ 画面快速变化。置信区间和首条指令延迟在 `OUT/scorecard.json` 里。扩样本以后（[s3x.md](s3x.md)）的行在括号里另给第一版用例的数（`first suite x/y`），只有这个数能和更早的行比；③ 的判分从规则 v1 换成 v2，更早的行是 v1。
- **显卡条件**：型号、数量、是否和别的实验共用。
- **备注**：`full` 或 `smoke`，以及别的说明。

## 成绩

| 日期 | 后端版本 | S1 | S2 | S3 | 显卡条件 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-18 | 0bc110c group A: Qwen3-Omni-30B-A3B (vLLM bf16), draft 0.25 s + audio judge, patience 2.5, stop none, temp 0.2 | mean 538 / median 494 / p90 527 ms, 328/331 hits, 0 missed, 15 misclicks, 180 s (floor 2 ms) | 131/270 = 49% [43%, 54%], 90 tasks; 1: 55/66, 2-3: 43/120, 4+: 18/60, timed: 15/24 | ① 40/64 ② 0/16 ③ 2/6 ④ 17/24 ⑤ 12/16 ⑥ 11/15 | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4), only this run on the card; Qwen3-ASR-1.7B and Qwen3-Omni both loaded | full; eval1 group A; S1 with the S1 task prompt; S2 3 reps x 90 tasks, 3 desktops in parallel; ①：同台同配置（patience 2.5）后来复测 3 次为 62/64、63/64、64/64，首跑 40/64（全是英文用例，裁判把 Please click 判成说完）原因待确认，见 eval1.md；S1 的 15 次误点和 B 的 51 次见 eval1.md |
| 2026-12-18 | 0bc110c group B: cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5 | mean 562 / median 492 / p90 714 ms, 282/288 hits, 3 missed, 51 misclicks, 180 s (floor 2 ms) | 192/270 = 71% [65%, 76%], 90 tasks; 1: 61/66, 2-3: 88/120, 4+: 30/60, timed: 13/24 | ① 64/64 ② 0/16 ③ 5/6 ④ 24/24 ⑤ 12/16 ⑥ 6/15 | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | full; eval1 group B; S1 with the S1 task prompt; S2 3 reps x 90 tasks, 3 desktops in parallel; S4 显存 64 GB（识别 10.7 + Qwen3.8 52.5） |
| 2026-12-18 | 0bc110c group C: cascade, Qwen3-ASR-1.7B + Qwen3-Omni executor (grid, <=4 lines, temp 0), text judge on Qwen3-Omni, reflex on, patience 2.5 | mean 548 / median 495 / p90 740 ms, 322/325 hits, 0 missed, 6 misclicks, 180 s (floor 2 ms) | 134/270 = 50% [44%, 56%], 90 tasks; 1: 55/66, 2-3: 47/120, 4+: 18/60, timed: 14/24 | ① 64/64 ② 0/16 ③ 6/6 ④ 13/24 ⑤ 12/16 ⑥ 8/15 | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4), only this run on the card; Qwen3-ASR-1.7B and Qwen3-Omni both loaded | full; eval1 group C; S1 with the S1 task prompt; S2 3 reps x 90 tasks, 3 desktops in parallel; 识别错词和执行器不收手是主要失败原因，见 eval1.md |
| 2026-12-18 | 0bc110c group A low-overhead: Qwen3-Omni draft+audio judge, patience 2.5, unit 0.1 s, click-delay 0, settle 0.03 s | mean 333 / median 292 / p90 474 ms, 471/477 hits, 3 missed, 60 misclicks, 180 s (floor 89 ms, scripted_low) | - | ③ 0/6 ④ 7/24 ⑥ 7/15（只跑了闭环三项，①②⑤ 回放不受这两个参数影响，未跑） | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4)，卡上只有本实验 | 低开销配置，和默认配置分开；S2 未跑；S3 闭环用提交 54f01d3 的 worker 选项 |
| 2026-12-18 | 0bc110c group B low-overhead: cascade Qwen3-ASR + Qwen3.8-27B-FP8 (MTP), unit 0.1 s, click-delay 0, settle 0.03 s | mean 660 / median 745 / p90 794 ms, 266/269 hits, 0 missed, 14 misclicks, 180 s (floor 89 ms, scripted_low) | - | ③ 3/6 ④ 16/24 ⑥ 4/15（19/45 局没有任何指令，默认配置 3/45；原因待确认） | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4)，卡上只有本实验 | 低开销配置，和默认配置分开；S2 未跑 |
| 2026-12-18 | 0bc110c group C low-overhead: cascade Qwen3-ASR + Qwen3-Omni executor, unit 0.1 s, click-delay 0, settle 0.03 s | mean 435 / median 393 / p90 565 ms, 359/365 hits, 3 missed, 92 misclicks, 180 s (floor 89 ms, scripted_low) | - | ③ 1/6 ④ 7/23（少记 1 局） ⑥ 5/15 | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4)，卡上只有本实验 | 低开销配置，和默认配置分开；S2 未跑 |
| 2026-12-18 | 0bc110c group A, --turn-patience off（首次，和 A 不是同一段时间） | - | 44/90 = 49% [39%, 59%], 90 tasks (1 rep); 1: 15/22, 2-3: 15/40, 4+: 8/20, timed: 6/8；没有任何指令 10/90 | ① 62/64 ③ 3/6 ④ 10/24 ⑥ 7/15 | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4)，卡上只有本实验 | patience 对照；S2 只跑 1 轮 |
| 2026-12-18 | 0bc110c group A, --turn-patience 2.5，同一次 Qwen3-Omni 服务内复测 | - | 44/90 = 49% [39%, 59%], 90 tasks (1 rep); 1: 18/22, 2-3: 15/40, 4+: 7/20, timed: 4/8；没有任何指令 5/90 | ① 63/64 和 64/64（两轮） ③ 0/6 ④ 14/24 ⑥ 11/15 | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4)，卡上只有本实验 | patience 对照，交替运行 |
| 2026-12-18 | 0bc110c group A, --turn-patience off，同一次 Qwen3-Omni 服务内复测 | - | 41/90 = 46% [36%, 56%], 90 tasks (1 rep); 1: 15/22, 2-3: 14/40, 4+: 8/20, timed: 4/8；没有任何指令 12/90 | ① 63/64 和 64/64（两轮） ③ 2/6 ④ 12/24 ⑥ 8/15 | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4)，卡上只有本实验 | patience 对照，交替运行 |
| 2026-12-18 | 0bc110c group A, S1 不加任务提示（--task-prompt off） | 1/11 hits (9 missed, 6 misclicks), mean 1416 ms, 1 run | - | - | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4)，卡上只有本实验 | 只跑 1 次：默认提示词的"成功就回答 none"使模型点一次就停 |
| 2026-12-18 | c0e2f0e eval2 old default: Qwen3-Omni-30B-A3B (vLLM bf16), draft 0.25 s + audio judge, patience 2.5, stop none, temp 0.2 | mean 350 / median 329 / p90 384 ms, 486/490 hits, 1 missed, 41 misclicks, 180 s (floor 2 ms) | 49/90 = 54% [44%, 64%], 90 tasks; 1: 20/22, 2-3: 17/40, 4+: 7/20, timed: 5/8 | ① 64/64 ② 0/16 ③ 28/60 (first suite 5/6) ④ 33/60 (first suite 14/24) ⑤ 38/56 (first suite 12/16) ⑥ 50/84 (first suite 11/15) | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3-Omni-30B-A3B (vLLM 0.80) loaded | full; eval2 旧默认复查；S2 只跑 1 遍；S3 是 s3x 扩大套件（括号里是第一版用例）；③ 按跑时的检查程序（只看结算），新检查程序为 24/60（第一版 1/6），见 eval2.md 第六节 |
| 2026-12-18 | a783656 eval2 new baseline: cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5; new switches off | mean 556 / median 528 / p90 558 ms, 307/311 hits, 1 missed, 30 misclicks, 180 s (floor 2 ms) | 206/270 = 76% [71%, 81%], 90 tasks; 1: 60/66, 2-3: 95/120, 4+: 34/60, timed: 17/24 | ① 64/64 ② 0/16 ③ 51/60 (first suite 6/6) ④ 58/60 (first suite 24/24) ⑤ 43/56 (first suite 12/16) ⑥ 31/84 (first suite 5/15) | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | full; eval2 级联新基线（级联路线最终存档）；S3 是 s3x 扩大套件；③ 用新检查程序（a783656）；同配置 S3 闭环复跑一次 ③ 46/60 ④ 59/60 ⑥ 34/84；S2 第 4 遍 70/90 |
| 2026-12-18 | a783656 eval2 switch executor guide on (x1 working rules + drag/release): cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5 | mean 566 / median 527 / p90 563 ms, 308/311 hits, 0 missed, 22 misclicks, 180 s (floor 2 ms) | 223/270 = 83% [78%, 87%], 90 tasks; 1: 59/66, 2-3: 109/120, 4+: 34/60, timed: 21/24 | ① 62/64 ② 1/16 ③ 43/60 (first suite 5/6) ④ 60/60 (first suite 24/24) ⑤ 43/56 (first suite 12/16) ⑥ 30/84 (first suite 6/15) | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | full; eval2 开关组：只开执行器指南（guide）；S2 3 遍 |
| 2026-12-18 | a783656 eval2 switch --screen-words ocr: cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5 | mean 576 / median 522 / p90 559 ms, 296/300 hits, 1 missed, 42 misclicks, 180 s (floor 2 ms) | 137/180 = 76% [69%, 82%], 90 tasks; 1: 42/44, 2-3: 62/80, 4+: 23/40, timed: 10/16 | ① 64/64 ② 0/16 ③ 44/60 (first suite 5/6) ④ 58/60 (first suite 24/24) ⑤ 43/56 (first suite 12/16) ⑥ 32/84 (first suite 6/15) | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | full; eval2 开关组：只开 --screen-words ocr；S2 2 遍；反射层 undo 规则在 8 局里把听对的 Undo that 变成 cmd+z，见 eval2.md |
| 2026-12-18 | a783656 eval2 switch --correction-window 1.0: cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5 | mean 555 / median 525 / p90 559 ms, 286/292 hits, 3 missed, 51 misclicks, 180 s (floor 2 ms) | 135/180 = 75% [68%, 81%], 90 tasks; 1: 40/44, 2-3: 64/80, 4+: 21/40, timed: 10/16 | ① 64/64 ② 12/16 ③ 48/60 (first suite 6/6) ④ 54/60 (first suite 24/24) ⑤ 44/56 (first suite 12/16) ⑥ 10/84 (first suite 3/15) | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | full; eval2 开关组：只开 --correction-window 1.0；S2 2 遍 |
| 2026-12-18 | a783656 eval2 switches rejoin window 1.0 + addressee text: cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5 | mean 548 / median 524 / p90 558 ms, 302/306 hits, 1 missed, 37 misclicks, 180 s (floor 2 ms) | 132/180 = 73% [66%, 79%], 90 tasks; 1: 40/44, 2-3: 60/80, 4+: 23/40, timed: 9/16 | ① 57/64 ② 1/16 ③ 39/60 (first suite 6/6) ④ 59/60 (first suite 24/24) ⑤ 54/56 (first suite 16/16) ⑥ 29/84 (first suite 6/15) | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | full; eval2 开关组：续接窗口 1.0 和对谁说（text）一起开；S2 2 遍 |
| 2026-12-18 | a783656 eval2 low-overhead: cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5; unit 0.1 s, click-delay 0, settle 0.03 s | mean 492 / median 391 / p90 731 ms, 355/358 hits, 0 missed, 41 misclicks, 180 s (floor 53 ms, scripted_low) | 127/180 = 71% [64%, 77%], 90 tasks (2 reps); 1: 39/44, 2-3: 59/80, 4+: 21/40, timed: 8/16 | ③ 48/60 (first suite 6/6) ④ 54/60 (first suite 24/24) ⑥ 30/84 (first suite 5/15)（①②⑤ 回放不受这三个参数影响，未跑） | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | eval2 低开销配置（X3 修复后）；没有任何指令 19/180，eval1 那次 19/45 的崩溃没再出现 |
| 2026-12-18 | a783656 eval2 switch settle 0.01 (follow-ups wait for a still screen): cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5 | - | 67/90 = 74% [65%, 82%], 90 tasks (1 rep); 1: 20/22, 2-3: 31/40, 4+: 11/20, timed: 5/8 | - | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | eval2 单开关 S2 1 遍（同提交基线第 0 遍 70/90），只看方向 |
| 2026-12-18 | a783656 eval2 switch recall (follow-ups repeat the request): cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5 | - | 67/90 = 74% [65%, 82%], 90 tasks (1 rep); 1: 19/22, 2-3: 31/40, 4+: 11/20, timed: 6/8 | - | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | eval2 单开关 S2 1 遍（同提交基线第 0 遍 70/90），只看方向 |
| 2026-12-18 | a783656 eval2 switch executor frame 960 px: cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5 | mean 474 / median 460 / p90 494 ms, 369/372 hits, 0 missed, 4 misclicks, 180 s (floor 2 ms) | 63/90 = 70% [60%, 78%], 90 tasks (1 rep); 1: 19/22, 2-3: 27/40, 4+: 12/20, timed: 5/8 | - | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | eval2 单开关 S2 1 遍（同提交基线第 0 遍 70/90），只看方向 |
| 2026-12-18 | a783656 eval2 new baseline, S2 4th rep (drift check, same service): cascade, Qwen3-ASR-1.7B + Qwen3.8-27B-FP8 executor (SGLang, thinking off, MTP; grid, <=4 lines, temp 0), text judge on Qwen3.8, reflex on, patience 2.5 | - | 70/90 = 78% [68%, 85%], 90 tasks (rep 3); 1: 20/22, 2-3: 32/40, 4+: 13/20, timed: 5/8 | - | RTX PRO 6000 Blackwell 96 GB x1 (opendive-gpu-4, spot), only this run on the card; Qwen3-ASR-1.7B and Qwen3.8-27B-FP8 (MTP) loaded | eval2 基线第 4 遍，在开关组之后跑（同一次服务）；基线前三遍 70、67、69/90 |

## 测试台下限（脚本对照，不是模型成绩）

| 日期 | 后端版本 | S1 | S2 | S3 | 显卡条件 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-18 | 42efc8d scripted policy (harness check, no model) | mean 243 / median 242 / p90 253 ms, 79/80 hits, 0 missed, 0 misclicks, 20 s (floor 4 ms) | 8/8 = 100% [68%, 100%], 8 tasks; 1: 2/2, 2-3: 3/3, 4+: 2/2, timed: 1/1 | ① 8/8 ② 2/2 ③ 2/2 ④ 8/8 ⑤ 2/2 ⑥ 4/5 | 无（本机 16 核 CPU，共用） | smoke; 测试台自检 |
| 2026-12-18 | 42efc8d qwen path against a stand-in endpoint (plumbing check, no model) | mean 242 / median 244 / p90 250 ms, 80/81 hits, 0 missed, 0 misclicks, 20 s (floor 4 ms) | 8/8 = 100% [68%, 100%], 8 tasks; 1: 2/2, 2-3: 3/3, 4+: 2/2, timed: 1/1 | ① 0/8 ② 0/2 ③ 2/2 ④ 8/8 ⑤ 2/2 ⑥ 5/5 | 无（本机 16 核 CPU，共用） | smoke; 管线自检 |

脚本对照在 ⑥ 里过不了 1.1 秒的对话框是预期的：回合式后端要等 0.5 秒静音，再加 0.3 秒延迟，点击落下时对话框已经关了（见 bench-s3.md）。`fake` 行的 ①② 是 0 也是预期的：假服务的裁判总说"说完了"，停顿和改口时都会抢跑；它的 ⑥ 能过 1.1 秒对话框，因为起草路径在一个 0.25 秒静音单元后就出指令。S1 的约 243 毫秒是整条管线（引擎 0.25 秒单元加执行器固定等待）不含模型的下限（见 bench-s1.md）。

## S4 成本（eval1，2026-12-18，版本 0bc110c，显卡独占）

显存是闭环运行中 `nvidia-smi` 的读数（含识别服务）。每步延迟取自闭环轨迹：`call wall` 是一次执行调用从发出到结束，`first piece` 是第一块输出。每个并发度跑 8 种任务，每种 N 遍（N=并发路数），所以样本很少，只看量级。

| 组 | 显存 | 并发 | 局数/成功 | call wall p50 / p90 ms (n) | first piece p50 / p90 ms |
| --- | --- | --- | --- | --- | --- |
| A Qwen3-Omni | 88.8 GB（识别 10.7 + Omni 78.0，vLLM 0.80） | 1 | 8 / 3 | 183 / 199 (69) | 134 / 142 |
| | | 2 | 16 / 8 | 184 / 227 (179) | 135 / 143 |
| | | 4 | 32 / 16 | 184 / 291 (227) | 134 / 182 |
| B 级联 + Qwen3.8 MTP | 64.0 GB（识别 10.7 + SGLang 52.5 + 0.8） | 1 | 8 / 8 | 310 / 398 (21) | 218 / 236 |
| | | 2 | 16 / 14 | 329 / 481 (35) | 234 / 354 |
| | | 4 | 32 / 30 | 357 / 642 (80) | 234 / 429 |
| C 级联 + Omni 执行器 | 88.8 GB | 1 | 8 / 4 | 167 / 174 (119) | 111 / 113 |
| | | 2 | 16 / 8 | 167 / 291 (98) | 112 / 121 |
| | | 4 | 32 / 16 | 166 / 323 (101) | 107 / 149 |

B 的服务端 `max_running_requests=5`，4 路时每路同时有执行和文字裁判两个请求，所以 p90 变长是排队，不是算力用完；一张卡最多撑几路这次没有测到上限。

## 红蓝对抗

红队（会看屏幕、随机应变的假用户）和蓝队（被测系统）对话的轮次，方法见 [redteam-judge.md](redteam-judge.md)。每轮判完后追加一行（在 `server/` 下运行，`PYTHONPATH=tools:src`）：

```
python -m redteam_judge judge RUN --soft [--regression SET]
python -m redteam_judge scoreboard RUN --scoreboard ../docs/plan/SCOREBOARD.md --gpu "..." --note "..."
```

各列：主成绩是检查程序读应用状态判的任务成功（Wilson 95%）；"任务成功且招数全过"另外要求判分程序给的每个招数都通过；失败类是按根因聚的组数，括号里是本轮首次出现的组数和按局时长折算的每小时新组数；回归集是"红蓝对抗回归集"在本版本上的通过数和对上一版本的修好、新坏；软指标由评判模型打分（0–2 分），单列，不进主成绩。样例轮次和从别的测试台转换来的轮次不进这张表（命令会拒绝）。

| 日期 | 蓝队版本 | 轮次 | 主成绩：任务成功 | 任务成功且招数全过 | 失败类（本轮新，新类每小时） | 回归集 | 软指标（单列，不进主成绩） | 显卡条件 | 备注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
