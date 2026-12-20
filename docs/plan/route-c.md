# Route C, phase one: Distilling Qwen3.8's execution skills into a faster executor

[Roadmap](sota-plan.md) · [Scoreboard](SCOREBOARD.md) · [First evaluation](eval1.md) · [Cascade back end](route-b-cascade.md) · [S2 task suite](bench-s2-osworld.md)

**Status (2026-12-18 21:50 UTC): The data pipeline and the training, evaluation, and deployment scripts are complete and tested. After about 1 hour of productive teacher data collection, we lost contact with lab-gpu-g (gcloud authentication failed after preemption, we could not start the machine, and SSH timed out). The collected data and model-selection checkpoints remain on lab-gpu-g's disk and have not been copied back. Full training, closed-loop S2 evaluation, and latency measurements on a dedicated GPU are all outstanding. Section four reports the numbers available so far. Section five lists the recovery steps.**

## 1. Approach

Distillation with rejection sampling:

1. **Task generator** (`server/tools/route_c/gen.py`, `vocab.py`, page in `server/tools/closed_loop/static/gen/`): Each seed generates a realistic product page and a one-sentence request. There are 13 product domains (banking, travel, music, smart home, email, project management, food delivery, fitness, cloud storage, calendar, learning, customer support, store) and 29 task families (click a button, toggle a switch, tick a checkbox, select a radio button, use a dropdown, fill in and submit a form, use a stepper, drag a slider, switch tabs, use an accordion, open a list item, delete and confirm, sort and select table rows, search then open, scroll to find a button, deal with an obstructing banner, handle an initial pop-up, drag a card on a board, wait for a button to become clickable, act on a timed undo prompt, read a code on screen and enter it, chat without taking action, perform multiple tasks from one utterance, and handle a follow-up task after finishing one). Layout (navigation position, column count, card order, width), theme (accent color, light/dark mode, corner radius, font size, typeface), copy, and language (half Chinese, half English) vary with the seed. The page reports its state to the test harness. The checker reads only that state: all requested values must be correct, each requested button must be pressed exactly once, and nothing else may change (any unrequested value change, button press, deletion, or card move fails the episode). The state also determines B(t), the set of inputs that can advance the task at a given time, used to score each command and drive the scripted baseline.
2. **Speech** (`route_c/tts.py`): Multiple Piper voices (26 English, 1 Chinese), speaking rate 0.88–1.15, with disfluent pauses in 12% of utterances. **Neither evaluation voice is used** (lessac, huayan).
3. **Teacher data collection** (`route_c/collect.py`, `gpu/collect.sh`): The same cascade back end, executor system prompt, engine, and test harness as `cascade.worker`, with 16 virtual desktops in parallel. We record each executor call exactly as made: the request body (system prompt, 8 turns of text history, latest frame stored as the actual JPEG bytes sent), the command lines the executor released and when, and whether new speech canceled the call. We also log the text judge's questions and answers.
4. **Filtering for success** (`route_c/dataset.py`): Keep only calls from episodes the checker marked successful, and only if the call finished without cancellation and released at least one line. Chat-only episodes must have no action commands. Discard any call containing a command scored as incorrect. Each sample's input is the original request sent to the teacher; its output is the command lines the teacher released (the corresponding segment in the history of subsequent calls). This exactly matches what the live executor sees.
5. **Training** (`route_c/train.py`): Render requests with the student's own chat template (`enable_thinking=False`, matching the cascade's `chat_template_kwargs`), process images with the student's own processor, and compute loss only on the response. Freeze the vision tower.
6. **Evaluation:** Offline single-step agreement (`route_c/offline.py`, whether the student's first command on a held-out sample targets the same control as the teacher's); closed-loop scoreboard (`gpu/eval.sh`, same commit, same machine, exclusive GPU access).

## 2. Training and evaluation split

| | Training | Evaluation |
| --- | --- | --- |
| Pages | Generated page `static/gen/app.html` (rendered by seed) | S2's 16 hand-built pages, Mousepad, PCManFM; S3 case pages |
| Utterances | Generated utterances. Check character n-gram overlap with all 299 evaluation utterances (requests and follow-ups in `closed_loop.tasks.TASKS`, S3 replay utterances). Discard the seed if overlap is ≥ 0.5 or the utterance contains an entity specific to an S2 task (70 names, cities, products, IDs, etc.). This removes about 1% | 90 S2 tasks, S3 full-duplex suite (including the expanded s3x sample) |
| Voices | Piper voices other than lessac and huayan | lessac (English), huayan (Chinese) |
| Applications | Generated pages in the browser only; no Mousepad or PCManFM | Includes Mousepad and PCManFM |
| Seeds | `seed % 20 != 0` for training; `seed % 20 == 0` reserved for development (model selection, training curves) | — |

The two sets intentionally share skill types (clicking buttons, filling in forms, dragging, etc.). They overlap in what the model needs to know how to do, not in which task it performs on which page.

## 3. Collection problems (fixed; recorded for next time)

- **Desktop mix-ups.** `argparse` allows prefix matching by default. The same parser's `--display-base` consumed the `--display N` intended for subprocesses. Every subprocess ended up on the same default desktop, `:90`, so clicks interfered with one another. The collector now uses `allow_abbrev=False`. `cascade.worker --workers N` has the same defect (outside this branch's scope; reported to the main agent).
- **Memory growth of about 200 MB per episode.** The closed-loop worker process grew with each episode (video frames, etc.). After 40 episodes on each of 20 desktops, each process used 8 GB. The machine exhausted its 176 GB of RAM, the watchdog killed the Qwen3.8 service, and all subsequent episodes were spurious failures. We now restart the process after at most 15 episodes per desktop per round (`MAXEP` in `gpu/collect.sh`). Before each round we check that both model services are up and available memory is > 20 GB, stopping otherwise. We removed the 139 episodes after the service died from the records and reran them.
- **End-of-episode quiet period too short.** The test harness ends an episode after several seconds of inactivity following the last command. With 20 concurrent desktops the teacher took 1–2 seconds per step. A 2.5-second quiet period cut off episodes while the teacher was still writing the second step (success rates near 0 for multi-step task families). Increasing it to 5 seconds raised overall success from 43% (771 episodes) to about 56% (we also reduced desktops from 20 to 16 at the same time; the two changes were not measured separately).
- **Too many speech synthesis threads.** Each of 40 Piper processes used all 48 threads, pushing load above 800 and making even SSH connections impossible. We pinned each process to two cores.
- **SGLang just-in-time compilation error.** pip pulled in version 13.5 of the CUDA headers `nvidia-cuda-crt`, incompatible with the compiler pinned to 13.0.88. FlashInfer failed to compile. We pinned the headers to 13.0.88 as well.
- **Preemption.** The only available g4 quota was preemptible. The machine was reclaimed once just 4 minutes after startup (no capacity in us-central1-b; restarted 3 minutes later). Collection can resume by skipping completed episodes. Training saves a checkpoint every 100 steps (`train.py --save-every`); rerunning with the same output directory resumes training.

## 4. Numbers so far (all indicative only)

Conditions: lab-gpu-g (g4-standard-48, one 96 GB RTX PRO 6000), **GPU shared with teacher data collection** (the Qwen3.8-27B-FP8 teacher with MTP was running concurrently on 16 desktops). The code was from a commit before `9c3f9fc` on branch `c1`, with the same generator version.

### 4.1 Teacher data collection

| Time interval | Episodes | Successes | Notes |
| --- | --- | --- | --- |
| 17:57–18:25 (2.5 seconds of inactivity, 20 desktops) | 771 | 334 = 43% [40%, 47%] | Multi-step task families were cut short. Episodes after 18:10 were deleted and rerun after the teacher service died; see section three |
| 18:30–18:58 (5 seconds of inactivity, 16 desktops) | About 1,090 | About 615, roughly 56% (not checked episode by episode) | Cumulative total by 18:58: 1,841 episodes, 949 successes |

After 18:30, throughput was about 2,500 episodes/hour (teacher GPU saturated), with about 2 usable samples per successful episode. About 44% of those samples were none responses after task completion. By 18:58 we had 1,434 samples (including 184 judge question-answer pairs). Collection continued until we lost contact with the machine. The final count is unconfirmed (data in `/home/user/work/c1/runs/teacher1/` on lab-gpu-g).

### 4.2 Model-selection experiment

**Offline single-step agreement:** Given a recorded request (same system prompt, history, and screenshot), does the student's first command match the teacher's? The verb must match; clicks must land inside the control the teacher clicked, or ≤ 40 pixels from the teacher's click if there is no control; typed text, key presses, and scroll direction must match. The latency column is unusable because the GPU was shared.

| Candidate | Sample set | Before training | After LoRA on 800 samples for 100 steps |
| --- | --- | --- | --- |
| Qwen3.5-4B | 300 steps sampled randomly from the teacher data | 168/300 = 56% [50%, 62%] | — |
| Qwen3.5-9B | Same 300 steps | 246/300 = 82% [77%, 86%] | — |
| Qwen3.5-4B | 55 development steps (seed %20==0) | 35/55 = 64% [50%, 75%] | 55/55 = 100% [93%, 100%] |
| Qwen3.5-9B | Same as above | Incomplete (lost contact with the machine at training step 90/100) | Incomplete |

- 4B LoRA: rank 64, alpha 128, learning rate 1e-4 with cosine schedule, 8 gradient accumulation steps, 184 judge samples, only 35% of none samples retained. Training took 8.4 minutes (shared GPU), with peak GPU memory of 16.9 GB. Training loss per response token fell from 0.58 (step 10) to 0.35 (step 100). On the development set with teacher forcing, token accuracy rose from 0.76 → 0.87 and full-response exact match from 0.29 → 0.51.
- **55/55 on the development set says nothing about generalization.** The training and development sets use the same generator and task families; only the seeds differ. After the main agent pointed this out, we added two checks (code written and tested, but no time to run on the GPU): a development set holding out entire families (`gen.HOLDOUT`: dragging cards on a board, sliders, search, deletion with confirmation, tabs; samples from these five families are marked `holdout` in the dataset, and training uses only `train`); and teacher steps on S2 (`runs/s2_teacher`, evaluation only, samples marked `other` and ignored by the training script). We recorded the teacher on S2 for 1 run of 90 episodes, with 44/90 successes (shared GPU, 4-second lead-in, 3-second quiet period; conditions differ from eval1, so this cannot be compared with 71%). It yielded 92 steps.
- **Model selection is still open.** Before training, 9B already agreed with the teacher much more often than 4B (82% versus 56%), but 9B was slower per step. We need latency on a dedicated GPU and agreement on held-out families and S2 steps.

### 4.3 Deployment

The training script merges LoRA into the weights, saves them in standard Hugging Face format, and copies the base model's multi-token prediction layers (MTP, 15 tensors) unchanged so SGLang can still use speculative decoding. In the model-selection experiment, SGLang 1.0.0 successfully loaded the fine-tuned 4B (merged weights plus MTP) and served 55 requests with MTP on (the 55/55 above). This verifies loading for that model, not for 9B or the outputs of full training. To use it as the cascade executor, start the service with `gpu/serve_student.sh` and use `--chat-url http://127.0.0.1:28906/v1 --chat-model student`.

## 5. Recovery steps (once someone with gcloud access can start the machine)

1. Start the machine: `gcloud compute instances start lab-gpu-g --zone us-central1-b --project PROJECT_ID`. `collect.sh` checks that the services are running before each round. They do not restart automatically after preemption.
2. Copy `/home/user/work/c1/runs/teacher1` (collected data, several GB, mostly images), `runs/s2_teacher`, `runs/sel_*`, `data/`, `logs/` → local `gpu-lab/c1/`.
3. Run `bash scripts/resume.sh select` (starts recognition and the teacher; `select.sh` resumes the 9B evaluation), then `select2.sh` (held-out families and S2 steps). Finally, stop the teacher and run `latency.sh qwen38 q4b q9b omni` (exclusive GPU access).
4. Once the student is selected, run full training: `dataset.py ... --judge`, then `train.py --mode lora --keep-none 0.35 --epochs 1`. As soon as the student is ready, run the full closed-loop S2 suite with `gpu/eval.sh`. Use the same commit for the teacher, untrained student, and trained student (`git archive` to `evalcode/<commit>`).

## 6. Unfinished work

- Full training and training curves (only the 100-step model-selection curve exists).
- The full S2 suite for 3 runs, response speed, and the s3x full-duplex suite: none of the three groups (teacher, untrained student, trained student) has run these evaluations.
- Single-step latency comparison with exclusive GPU access (Qwen3.5-4B / 9B, Qwen3.8, Qwen3-Omni).
- Second round (retrain on the student's own successful trajectories).
- Neither the rt-world suite (usable directly as a source of training tasks once the main agent merges it) nor public GUI datasets were used. Public datasets have lower priority because they first need conversion to the exact request format the live executor sees and lack closed-loop success checks.
- The student was trained only with the default executor configuration (without the operating rules, request repetition, or 960-pixel screenshots added in X1). If the main branch adopts those options, the executor's inputs will change and the data will need to be recollected or rendered again with the new settings.
