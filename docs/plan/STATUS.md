# 进度日志（只追加）

## 2026-12-18
- 方案落地（sota-plan.md）。P0 启动：基准测试台、开源模型调研、修"说完了吗"裁判缺陷，三个子 agent 并行。

- 12-18 owner 授权向上游推送：sd-server、explore-b-elements、explore-c-zoom 已推到 origin（分支，不是 main）。

- 12-18 合并 fix-judge：裁判判"没说完"的草稿静音满 2.5 秒照样放行（--turn-patience，默认 2.5，off 为旧行为）。测试 269 过。代价：只说半句就停的情况 2.5 秒后会照半句执行（推算，没测）。默认值待 GPU 验证：用基准测试台的 S3 和 fix-judge 里的 patience_gpu.sh 比 off 与 2.5。

- 12-18 合并 scout（开源模型与社区调研，docs/plan/scout-2026-12-18.md）。结论：没有开源模型能同时听和操作电脑；先试路线 B 的组合一（Qwen3-ASR + Qwen3.8-27B 关思考 + Holo + 反射层），再加全双工前台成路线 A。核实了 SGLive 原文：说完到首个动作 0.74-1.06 秒（4090 机器，6 个任务），无成功率；修正了调研里对 SGLive 硬件的描述。
- 12-18 派出：cascade 分支（路线 B 后端实现，无 GPU）、gpu-lab（GPU 环境准备和首次实测，结束必须停机）。bench 仍在做。

- 12-18 合并 cascade：路线 B 后端（--backend cascade）。全套 405 项过（原 269 + 新增 136），仅假识别和假执行服务验证，未上 GPU。待 GPU 验证：三个服务同卡显存（估约 76 GB）、关思考是否生效、说完到首行指令的分解、文字裁判正确率、取消是否真停、闭环冒烟、反射层误触发。测试收尾偶见 asyncio InvalidStateError 噪声，待查。

- 12-18 gpu-lab 完成（报告在 ~/workspace/gpu-lab/REPORT.md，不在仓库）：Qwen3.8-27B-FP8 + Qwen3-ASR + Holo 同卡 78 GB。单步：Qwen3.8 整步 382 ms（MTP 299 ms）、点中 79/80；Qwen3-Omni 168 ms、点中 78/80，ScreenSpot 88/96 对 87/96。结论：单步上 Qwen3.8 不更准、慢一倍多；价值要看多步闭环。机时 45 分钟，四台全部 TERMINATED。
- 决定：级联后端的执行器做成可换（Qwen3.8 或 Qwen3-Omni，都是 OpenAI 兼容接口）；基准测试台合并后，第一轮成绩单跑三组：旧默认 Qwen3-Omni、级联+Qwen3.8(MTP)、级联+Qwen3-Omni 执行器。

- 12-18 合并 bench（S1/S2/S3 测试台与统一入口 run_scorecard，SCOREBOARD 骨架）。全套 430 项过。测试台自检：脚本直点下限 4 ms（10,778 样本）；不含模型的整条管线下限约 243 ms（引擎 0.25 秒一个单元加执行器点击后固定等 0.14 秒；单元改 0.1 秒后 184 ms），所以要量 ≤300 ms 这档，得先改这两处。S2 扩到 45 种任务×中英文=90，顺手修了 xdotool 打中文丢最后一个字（之前 explore-h/i 的中文结果受影响，影响大小没重量）。命令语言新增 drag/release（只加不改）。OSWorld：本机无硬件虚拟化，只作外部对照，工作量约 7-11 人日，暂缓。待确认：默认提示词"命令成功就回答 none"在 S1 上可能点一次就停；提示词没教拖动。
- 下一步：eval1（GPU 评测 #1）：同一套成绩单跑三组，旧默认 Qwen3-Omni、级联+Qwen3.8(MTP)、级联+Qwen3-Omni 执行器。

- 12-18 待办（循环每次检查）：InstaBox 真机验证。owner 已同意租 Mac，但升级套餐只能用登录会话（仪表盘或 instabox login），API key 不能调计费接口，所以要 owner 在 instabox.sh 把 org "sxian.wang@gmail.com"（个人 org，org_9590...）升到 Pro（$20/月）。检查办法：`curl -s -H "X-API-Key: $(cat ~/.config/instabox/api-key)" https://api.instabox.sh/v1/orgs` 里 tier 不再是 free。升级后立刻派子 agent：租 macos 模板（--accept-24h-minimum，最低 $12，一个 24 小时租期内做完，结束删除），先查屏幕录制/麦克风/辅助功能权限、音频输入、桌面能否被程序控制，再编译运行 OpenDive 客户端并连我们 GPU 上的服务端做端到端。

- 12-18 合并 macverify（InstaBox 真机验证，docs 之外的报告在 ~/workspace/macverify/，REPORT 全文在子 agent 回复里）。**真 OpenDive 客户端首次连上我们的服务端，五个验证点全过**：①WebRTC 握手和数据通道 ②H.264 1200x752 约 15 fps 加 Opus 48 kHz 到达服务端 ③点击、流式打字（含中文）、回车、快捷键、滚动、画标签在 Mac 上真实执行并回执 ④接管（cliclick 和 VNC 移鼠标）后命令回 skipped/user_input，客户端发"用户刚动过鼠标"通知 ⑤语音经 BlackHole 虚拟声卡到服务端，与原句频谱相关 0.909（未做识别核对）。客户端补丁很小：设置 OPENDIVE_SIGNALING_URL 和 OPENDIVE_DEV_TOKEN 时连该地址并跳过 ChatGPT 检查。Mac：macOS 26.6.2，SIP 关，sudo 免密，可直接写 TCC.db 授予屏幕录制/辅助功能/麦克风；只有 CLT 时要用 SDK 26.5 才能编译（全量约 25 秒）；444 个客户端测试过。花费约 $12（24 小时最低租期，待账单确认），机器已删除。
- 发现的客户端与服务端配合问题（待修，派 compat 子 agent）：1 点击切换 app 后立刻打字被拒（opendive_frontmost），加 300 ms 等待就好；2 静止画面客户端不发帧，服务端不能把"没新帧"当断流，指令的画面时间可能是 140 秒前；3 用户说完 15 秒内服务端必须有事件，否则客户端报"没有回应"；4 H.264 客户端要 High，服务端回 Baseline；5 客户端被杀时服务端关连接两次抛 InvalidStateError（和测试收尾的噪声可能是同一处）。
- 从 Mac 连云上 GPU 服务端：Mac 在 NAT 后，出站 UDP 可用，服务端侧需要公网可达 UDP 或 TURN。延迟没量。

- 12-18 事故：两个 Opus 子 agent（eval1、compat）中途因模型额度用尽失败（HTTP 403，"免费套餐本月 Paddock Cloud 模型额度用尽"，发送的模型是 claude-opus-5-5）。试了 Sonnet 能正常起子 agent，所以改用 Sonnet 接手：eval1（GPU 评测进程仍在 opendive-gpu-4 上跑，前任 09:07:51Z 开机，8 小时上限到 17:07Z）和 compat（分支已有 4 个提交加一批未提交修改）。注意：此后子 agent 一律用 model sonnet，直到 Opus 额度恢复；记忆里"所有工作用 Opus"的规则暂时无法满足。

- 12-18 Opus 额度已解除（owner 通知，探测子 agent 通过）。新派子 agent 恢复用 opus；eval1 和 compat 的 Sonnet 接手者继续跑，审核时加严（尤其评测分析部分）。

- 12-18 合并 compat（Sonnet 接手完成，我审过并自己跑测试：451 项全过，收尾噪声消失）：①点击后键盘命令前补 200 ms sleep（扣掉已过时间，不报给模型）②静止画面：用视频流的 RTCP 发送报告证明"这段时间没发新帧"，才把最新帧的采集时间标为报告时间减 0.5 秒（basis still_since_capture），否则仍用真实采集时间；"等首帧"告警只在一帧都没收到时才响 ③模型听到但沉默且 5 秒无事件时发 input.accepted 作心跳（客户端当空操作并复位 15 秒计时）④H.264 应答改 Constrained High ⑤连接只关一次（Session.close 不再取消自己，pc.close 加 shield）。隐患：静止画面逻辑读了 aiortc 私有属性 _RTCRtpReceiver__rtx_ssrc，升级 aiortc 会碎；0.5 秒发送延迟是假设值。仍需真机复验：点击后立刻打字不再 opendive_frontmost；静止 30 秒后指令的采集时间接近当前；说完后模型不动作不弹"没有回应"；真客户端 SDP 里 video 为 640c1f；杀客户端后服务端无 InvalidStateError。级联后端一步超过 15 秒仍会触发"没有回应"（有意留的）。
- 12-18 eval1 完成（报告 docs/plan/eval1.md，数字追加在 SCOREBOARD.md）：三组各 270 局任务完成、六项全双工行为、反应速度、S4、低开销配置。**任务完成：级联 + Qwen3.8（MTP）71% [65%, 76%]，旧默认 49%，级联 + Omni 50%**；主要差别是做完收手（Qwen3.8 自己会回答 none）。反应速度默认配置三组都约 490 毫秒中位（被引擎单元和执行器固定等待锁住，分不出模型），都达到 G1。全双工行为没有一组达到 G1：改口 0/16（设计上 0.5 秒放行，来不及听到改口），画面快速变化最好的是旧默认 11/15、级联 + Qwen3.8 6/15。识别错词是级联最大损失（整句准确约 73%，听对 80% 成功、听错 45%）；合成语音上的数字。turn-patience：保留 2.5（话中停顿相同，没有指令的局 18/360 对 22/180）。低开销配置（单元 0.1 秒）只对 S1 有利，在 S3 闭环三项里三组都变差，两个级联后端没有指令的局从 3–5/45 涨到 18–19/45，原因待确认，不能当默认。旧默认的话中停顿首跑 40/64 之后复测 62–64/64，原因待确认。机时：gpu-4 本轮 3 小时 48 分钟（加 gpu-lab 45 分钟），已停机。

- 12-18 合并 eval1（Sonnet 接手完成，我用原始数据复算：S2 三组 131/270、192/270、134/270 与报告一致，配对看级联加 Qwen3.8 在 39 个任务上更好、9 个更差；合并时 session.py 与 compat 冲突，保留 compat 的 shield 版；453 项测试过）。第一份成绩单（同一套 90 个任务×3 遍，GPU 独占，版本 0bc110c）：任务完成：旧默认 Qwen3-Omni 49%，级联加 Qwen3.8(MTP) 71%，级联加 Omni 执行器 50%（所以收益来自执行模型，不是级联架构）；反应速度（默认配置）三组中位约 492-495 ms，被引擎 0.25 秒单元和执行器固定等待锁死；全双工行为 S3 没有一组达到 G1：改口接住三组都是 0/16（按设计说完 0.5 秒就动手），拖动 0/12（提示词没教），识别错词是级联最大损失（Qwen3-ASR 对合成语音整句准确率约 73%）；turn-patience 保留 2.5；低开销配置（单元 0.1 秒）S1 只对旧默认有利、S3 闭环变差（级联加 Qwen3.8 有 19/45 局没指令），原因待查。机时 gpu-4 共约 4 小时 33 分，全部 TERMINATED。
- 下一批（Opus）：X1 执行器质量（S2 失败分析、教拖动、接收手策略，目标 S2 不低于 80%，GPU 用 gpu-4）；X2 识别准确率（Qwen3-ASR 错词分析、真人语音、改进方案，GPU 用 gpu-2 仅识别服务）；X3 低开销配置根因加改口和话轮设计（先不用 GPU，验证排 GPU 队）。子 agent 共用规则在 /home/user/workspace/agent-rules.md。

- 2026-12-18 14:1x UTC: merged x3 (468 tests pass). Finding: the engine lost the last ~70 ms of every unit's audio (29% of speech at 0.25 s units, 66% at 0.1 s units), which is why the low-overhead config got worse, and the default lost audio too. Fix: each unit takes all audio since the last one; command results wait up to 0.3 s for a frame captured after them. Optional `--correction-window` (cascade, default off): fake-model correction catch 16/16 (was 0/16). Not yet verified on GPU: S1/S3 command lists are in x3-lowoverhead.md section 5 and x3-correction.md section 6; queue on gpu-4 after X1 finishes.

- 2026-12-18 cycle: X1 (e156d1b, guide revisions from the dev subset) and X2 (8f64a14, ASR pre-roll option dropped, OCR screen-words kept) still running; gpu-2 and gpu-4 in use by them; nothing to merge.

- 2026-12-18: merged x2 (478 pass; test_media timing test flaky under load, passes alone 3/3). Findings: of the 73 percent sentence accuracy, most differences are harmless (number format, small words, case, a request split in two turns); only 12 to 13 percent change the meaning (sound-alikes, UI text, names). Keyword-all-correct 88.5 percent now, 93.0 percent [89, 95] with `--screen-words ocr` (OCR of the screen as ASR context plus replacing spans that sound like an on-screen label), no wrong replacement in 4,320 transcripts. No ASR model beats Qwen3-ASR-1.7B overall (Whisper turbo better on English, worse on Chinese). Pre-roll option dropped (no effect). Real-human read speech: WER 2.8 to 7.1 percent, so the synthetic voices are the harder case, but no conversational/noisy speech tested. Projected S2 for cascade+Qwen3.8: about 74 to 75 percent (estimate, not measured). End-to-end validation (x2-results.md section 6) queued for gpu-4 after X1. Shared venv needed pypinyin installed (now in dev extras).

- 2026-12-18 cycle: only X1 still running (92fa744, optional recall of the request in follow-up calls); gpu-4 in use by it, others TERMINATED; X2/X3 validation queued behind it.

- 2026-12-18 15:3x UTC: dispatched a1 (route A minimal: open full-duplex front + Qwen3.8 executor, gate on handover accuracy first, same-machine comparison with route B; gpu-2, 6 h cap) and s3x (S3 items 3/4/5/6 to at least 40 samples each, root cause of interrupt failures, fix behind a flag; no GPU). X1 still on gpu-4. eval2 (X1+X2+X3 combined, plus ablations) goes on gpu-4 after X1.

- 2026-12-18 15:4x UTC: dispatched osw (OSWorld-Verified turn-based baseline with Qwen3.8 via the official Qwen agent, about 50 tasks without accounts; gpu-3 for the model, one new CPU VM opendive-osworld-1 with nested virtualization in staging; OSWorld VMs may reach the internet; step 2, the duplex adapter, design only).

- 2026-12-18 16:0x UTC: owner asked for a red-blue team (a simulated user sharing the screen and talking to our agent) and said not to start from minimal versions. Dispatched four parallel agents on a shared contract (/home/user/workspace/redteam-design.md, outside the repo): rtcore (red-team engine: slow Gemini planner, fast frame-level trigger layer, takeover, bystander, dynamic grading, exploration and frozen-regression modes; new GPU VM opendive-gpu-5 for the blue side), rtvoice (voice bank with accents, disfluency, acoustic environments, open cloning TTS and ElevenLabs, validation against real accented speech; gpu-1), rtworld (8+ realistic offline apps and 120+ tasks, suite world), rtjudge (soft-metric judge, failure clustering, reports, regression-set management). ElevenLabs key provided by owner (Creator plan, 300k chars/month, no overage allowed).

- 2026-12-18 15:54 UTC cycle: 8 agents running, none finished. x1 7 commits (latest: executor frame-size option), rtworld 2, rtjudge 1, others none yet. VMs: gpu-4 (X1), gpu-2 (A1), gpu-3 + osworld-1 (OSW) running; gpu-5 created by rtcore, now TERMINATED; gpu-1 TERMINATED. Red-blue record contract settled (blue_heard, command grade+reason, takeover start/end pair, goal_change reasons, run.json, case.json owned by rtcore).

- 2026-12-18: merged the rtvoice interface commit 45e0a56 (voices package: Style, VoiceBank, apply_acoustics with 5 profiles, Piper engine, 54 Piper voices of which 25 weighted 0 for non-commercial data licences; 18 tests pass, 1 skipped without piper-tts) so rtcore can build on it. Note from rtvoice: in the cafe and laptop_office profiles the automatic gain lifts pauses to -26 to -35 dBFS, above the cascade's 0.01 RMS speech threshold, so the blue side will hear 'speech' all the time there; that is realistic and is itself a finding to test.

- 2026-12-18: merged rtvoice b03ec46 (ElevenLabs engines elevenlabs-v3 and elevenlabs-flash, streaming, 36 voice entries: 18 library voices x 2 models incl. Indian, Chinese-, Japanese-, Korean-, Spanish-, German-accented English and standard, Beijing, light Sichuan, Taiwan and Singapore Mandarin; key read only from file, sent only in the header; per-VOICES_HOME ledger refuses requests beyond ELEVENLABS_CHAR_BUDGET, default 150000; 23 tests pass, 1 skipped). First-chunk latency, 1 sample each, local network: Flash 0.17-0.18 s, v3 0.41-0.49 s.
