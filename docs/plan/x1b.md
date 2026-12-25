# Porting the X1 changes and explaining the regression on keyboard tasks (x1b)

**This approach has been abandoned. The record below is archived.** The owner decided to drop the cascade pipeline (recognition → end-of-turn detection → executor). The experiments documented here stopped midway through the second round. The held-out set was never run.

X1's own results are in [Section 10](#10-the-x1-result-this-work-started-from). See also [First-round evaluation](eval1.md) · [Scorecard](SCOREBOARD.md)

Scope: the executor in the cascade with Qwen3.8 (MTP), the model that reads the transcript and screenshot and writes commands. X1 added an operating guide, drag commands, a wait for the screen to stabilize before follow-up calls (settle), repetition of the user's request on follow-up calls (recall), and 960-pixel screenshots. Overall performance did not improve. Dragging, waiting, and handling obstructions improved, but tasks that relied on the keyboard (editor, file manager) got worse. This record explains how those changes were integrated behind switches and why keyboard tasks regressed.

## 1. Conclusions

- **The port is complete. All switches default to off.** With the switches off, the executor prompt is identical to the original, word for word. With the guide on, it is identical to the final X1 version. Merged into sd-server (275192d).
- **Three factors caused the regression on keyboard tasks, in descending order of impact:**
  1. **At 960 pixels, the thin menu bar at the top of the file manager was hard to click accurately.** Switching back to 1280-pixel screenshots with the same guide substantially improved file manager performance.
  2. **Follow-up calls started before a batch of commands had finished, so the model saw an intermediate screen state. With the request repeated, the model often answered none in that state and never looked again.** This was a timing issue between the harness and the backend, not a problem with the guide itself. A new engine switch that holds results until all commands in a batch have reported back reduced such endings from 18 episodes to 0.
  3. **The guide made the model more likely to answer none on the first step for a few clearly stated requests.** The mean probability of answering none on the first call in keyboard tasks, measured from the model's output probabilities, rose from 0.065 without a guide to 0.153 with the X1 guide (30 calls). The effect was concentrated in two Chinese requests: “write ‘zàijiàn’” (meaning “goodbye”; 0.07–0.34 without the guide, 0.73–0.88 with it) and “create a folder named ‘bàogào’” (meaning “report”; near the decision boundary, with the same request yielding none live but a click in offline replay). Explicitly telling the model “do not answer none” in the guide raised the probability further (0.19–0.22). A short guide cut down to six rules gave the lowest value among the guides (0.133, or 0.062 on 960-pixel screenshots).
- **After addressing factors 1 and 2 (development set):** with the guide, settle, recall, 1280 pixels, and a wait for the whole batch of results, the score was 143/180 = 79% [73%, 85%]. The baseline on the same service stack (all switches off) scored 120/180 = 67% [59%, 73%], with 31 paired episodes improving and 8 regressing (exact McNemar p < 0.001). The original X1 configuration (960 pixels, no full-batch wait) scored 132/180 = 73% [66%, 79%]. Dragging held at 12/12 and waiting at 6/6. Keyboard tasks scored 24/30 (baseline 26/30, original X1 configuration 19/30). **These are development-set figures. The held-out set has not been run, so this does not establish that the target was met.**
- **Episodes with correct recognition:** success rates in the three groups were 118/153 = 77% [70%, 83%] for the baseline, 127/154 = 82% [76%, 88%] for the original X1 configuration, and 137/153 = 90% [84%, 93%] after the changes. The executor itself has passed 80% on episodes with correct recognition (development set, directional only). Word recognition errors account for most of the remaining overall gap (after the changes, 27 development episodes had recognition errors and 21 of those failed).
- **The increase in episodes with no commands did not reproduce:** there were 23, 21, and 21 such episodes respectively (180 episodes per group), including 9 with correct recognition in each group. The increase from 28 → 37 seen in X1 used speech clips from the first-round evaluation machine. The clips here came from a separate synthesis run (see Section 3), so the two results are not directly comparable.

## 2. Port (merged)

| Change | Switch (server argument / closed-loop `--cascade` key) | Default | Notes |
| --- | --- | --- | --- |
| Operating guide and the drag and release rows in the command table | `--exec-guide on` / `"guide": true` (prompt name `cascade:4:guide`) | Off | The two command rows change the default prompt, so they are toggled with the guide |
| Parsing and executing drag / release | None | On | Already present in sd-server, unchanged; does not affect the prompt |
| Wait for the screen to stabilize before follow-up calls | `--settle 0.01` / `"settle": 0.01` | Off | Wait up to 4 units |
| Repeat the user's request on follow-up calls | `--recall on` / `"recall": true` | Off | |
| Executor screenshot size | `--exec-image 960` / `"image_longest": 960` | 1280 (original value) | |
| Include raw model output in the trace | None | On | `raw` recorded at each step; logging only |
| Harness: do not end an episode due to inactivity while a command is running | None | On | Kept the s3x implementation (6d10257) rather than bringing in X1's duplicate. Added a desktop test: the scripted policy returns `wait 3000`, and the episode must wait out the full interval before clicking. This test fails on the harness from before 6d10257. |

New in this experiment (not merged): **engine switch `result_batch_wait`** (server `--result-batch-wait`, closed-loop `--result-batch-wait`, default 0, i.e., off). In addition to the existing wait for a fresh frame, command results now wait for outstanding commands from the same batch that have already been sent to the client but have not yet reported back. The wait is capped at the configured number of seconds after the most recent result. This change is in `sd_server/engine.py` because the engine decides when to deliver results to the backend, and the rule applies to all backends.

## 3. Conditions

- **Machine:** a new g4-standard-48 (one 96 GB RTX PRO 6000 Blackwell), preemptible (non-preemptible GPU quota was 0 in two regions, and three zones in another were out of stock). This experiment had exclusive use of the GPU.
- **Service stack:** Qwen3-ASR-1.7B (SGLang-Omni 0.3.0, GPU memory fraction 0.08), Qwen3.8-27B-FP8 (SGLang 1.0.0, fraction 0.6, MTP: EAGLE with 3 steps, top-k 1, 4 draft tokens), thinking off, temperature 0; the same Qwen3.8 as the text judge; reflex layer on; patience 2.5; 3 desktops in parallel. All runs used the same service processes. During setup on the new machine, pip resolved `nvidia-cuda-crt 13.5.79`, which was incompatible with the compiler pinned to 13.0.88. Just-in-time compilation failed with a `__cudaLaunch` macro argument error. Pinning that package to 13.0.88 as well fixed it (recorded in `<workspace>/x1b/scripts/setup.sh`).
- **Code:** baseline A and original X1 configuration B used 6782d1a (the commit for task one). Revised configuration D used 33e622c (added the engine switch; the intervening sd-server changes affected only S3 interrupted tasks and red/blue adversarial tools, not S2). The three groups differed only in switch settings.
- **Speech clips:** local `<workspace>/s3x/clips` (Piper synthesis covering all 90 S2 sentences). Piper does not produce byte-for-byte identical audio on each synthesis run (all 98 pairs of same-named clips in the two locally synthesized sets, x2 and s3x, differed). The transcripts here therefore differ from those in the first evaluation round and X1. Compare these figures only across the three groups in this experiment.
- **Development and held-out sets:** same split as X1 (`random.Random(20261218)` split by task type, with 30 types and 60 tasks in the development set and 15 types and 30 tasks in the held-out set). Only the development set was run, with 3 repetitions per task for 180 episodes. We neither ran nor inspected any held-out episodes.
- **Records:** for each executor call, we saved the image the model saw (byte-for-byte identical to the JPEG sent to it), transcript, result text, history, and raw output (`<workspace>/x1b/scripts/capture_worker.py`, outside the repository).
- **Paired comparisons:** pair episodes by task and repetition, count cases where one side succeeded and the other failed, and use the exact McNemar test (two-sided binomial). The 3 repetitions of a task use the same speech clip, so samples are not independent and p-values are optimistic. Confidence intervals are 95% Wilson intervals.

## 4. Development-set results (180 episodes)

| Group | Configuration | Success | Success with correct recognition | No commands | Mean commands per episode (episodes with 20 or more) |
| --- | --- | --- | --- | --- | --- |
| A: baseline | All switches off | 120/180 = 67% [59%, 73%] | 118/153 = 77% [70%, 83%] | 23 | 7.2 (13) |
| B: original X1 | Guide, settle 0.01, recall, 960 pixels | 132/180 = 73% [66%, 79%] | 127/154 = 82% [76%, 88%] | 21 | 3.9 (2) |
| D: revised | Guide, settle 0.01, recall, 1280 pixels, 1.0-second full-batch wait for results | 143/180 = 79% [73%, 85%] | 137/153 = 90% [84%, 93%] | 21 | 2.8 (0) |

Paired results: A → B, 26 improved and 14 regressed (p = 0.08); B → D, 16 improved and 5 regressed (p = 0.03); A → D, 31 improved and 8 regressed (p < 0.001).

| Category (task types in the development set) | Episodes | A | B | D |
| --- | --- | --- | --- | --- |
| Dragging (drag_card, settings_volume) | 12 | 0 | 12 | 12 |
| Waiting for a state change (wait_enable) | 6 | 0 | 6 | 6 |
| Target off screen (scroll_find, scroll_up, table_delete) | 18 | 2 | 2 | 6 |
| Keyboard-dependent (editor_append, editor_clear, files_newfolder, files_nested, files_open) | 30 | 26 | 19 | 24 |

Banner obstruction (dialog_cookie) and the single-line editor task (editor_line) were in the held-out set, so there are no figures for them here.

- Improvements from B → D: files_newfolder English 0→2 and Chinese 0→2, files_open_en 2→3, files_nested_en 2→3, table_bulk_delete English 1→3 and Chinese 2→3, table_delete_en 0→2, scroll_find_en and scroll_up_en each 1→2. Regressions: editor_append_zh 1→0, editor_clear_zh 3→2, read_reply_en 3→2.
- The 16 failures in D despite correct recognition: editor_append_zh 3 (answered none on the first step), scroll_find_zh 3, scroll_up_zh 3 (answered none on the first step or clicked the wrong spot), and 1 each for the remaining tasks.

## 5. Evidence for the regression on keyboard tasks

**1. Clicks missed the thin menu bar on 960-pixel screenshots.** In one of B's three repetitions of files_newfolder_en, the model issued `click 160,62` 45 times in a row. On a 960×540 image, that point falls in the gap between the lower edge of the menu bar and the address bar. With the same utterance at 1280 pixels, A clicked the File menu first (e.g., `click 14,42`), then New and Folder, and succeeded. D (1280 pixels, same guide as B) brought this task back to 2/3 in each of English and Chinese. The X1 data point the same way: with the third version of the guide in both cases, keyboard tasks scored 24/36 at 1280 pixels and 22/36 at 960 pixels.

**2. Follow-up calls on intermediate screen states.** The cascade starts a follow-up call as soon as the first result from a batch arrives, while the rest of the commands are still running. In repetitions 0 and 1 of B's table_bulk_delete_en, the first step issued commands to check Bob, check David, and click Delete. The follow-up call had only the first result and saw both people checked but no confirmation dialog yet. With the request repeated, the model answered none. Later results did not trigger another call (the previous turn had already answered none), and the confirmation dialog stayed open. Counting episodes where the last call answered none before the current batch finished: A had 17 (6 failures), B had 18 (3 failures), and D had 0. In the baseline, these early calls mostly repeated the previous command, which the client's freshness gate blocked (A averaged 7.2 commands per episode, with 13 episodes at 20 or more).

**3. The guide raised the probability of answering none on the first step.** We replayed the first call offline using the saved images (same prompt, image, text, and history) and obtained the probability that the model's first word would be none (server `logprobs`). On A's images (1280 pixels), counting only episodes with correct recognition:

| Guide version (files in `<workspace>/x1b/guides/`) | All first calls: mean P(none) | 30 keyboard calls: mean P(none), count above 0.5 | Dragging: drag on first step | Waiting: wait on first step | Off-screen target: scroll or move pointer on first step | none at completion (116 calls): mean P(none) |
| --- | --- | --- | --- | --- | --- | --- |
| No guide | 0.074 | 0.065, 0 | 0/10 | 1/6 | 0/15 | 0.861 |
| X1 guide (`g_x1`) | 0.074 | 0.153, 3 | 7/10 | 6/6 | 4/15 | 0.881 |
| X1 guide plus “Do not answer none to requests to do something” (`g_act`) | 0.091 | 0.190, 3 | 6/10 | 6/6 | 3/15 | 0.877 |
| X1 guide plus “Answer none only if you are not being addressed or the task is already done” (`g_act2`) | 0.091 | 0.215, 5 | 5/10 | 6/6 | 4/15 | 0.863 |
| Short six-rule guide (`g_min`: look for missing targets, mouse wheel, obstructions, waiting, dragging, stopping and switching tasks on request) | 0.070 | 0.133, 2 | 9/10 | 6/6 | 6/15 | 0.889 |
| Short guide with the first rule changed to “Do not substitute another item” (`g_find`) | 0.063 | 0.142, 1 | 9/10 | 6/6 | 6/15 | 0.885 |

On B's images (960 pixels, all 30 keyboard calls): no guide 0.036, X1 guide 0.139, short guide 0.062, `g_act2` 0.181.

- The largest increase was for editor_append_zh (Chinese request, translated: “Start a new line at the end of the file, write ‘zàijiàn’ [goodbye], then save”): no guide 0.34 / 0.19 / 0.07, X1 guide 0.73 / 0.88 / 0.84, short guide 0.67 / 0.58 / 0.41. The English counterpart (“…that says 'Goodbye'…”) also rose from 0.01–0.05 to about 0.2. Hypothesis: the text to be written (Chinese zàijiàn / English Goodbye) itself sounds like a farewell. The guide may dilute the prompt enough to make its “answer none if this is not a request directed at you” rule easier to trigger (unconfirmed).
- On A's images, files_newfolder_zh was around 0.2 both without a guide and with the X1 guide. Yet B answered none in all three live repetitions, while offline replay of the same image with the X1 guide yielded a click. This utterance is close enough to the decision boundary that the composition of the live batch can tip it over. Offline replay of the first call differed from the live result in 13/180 episodes for B and 5/180 for A.
- On A's images we removed one rule at a time from the X1 guide (judging by the first line in the first round). No single removal substantially reduced none. Removing “use keyboard shortcuts” or “if the name does not match, look for a phonetic match” actually raised it. The problem was not a single poorly worded rule. The guide as a whole biased these borderline requests toward none, and explicitly saying “do not answer none” mentioned none again and backfired.

## 6. Other findings

- **Retrying with a grounding model:** in failed episodes from A and B, we looked for clicks that missed every valid target but landed within 24 pixels of the intended target at that moment. There were 4 such episodes in A and 3 in B, all files_rename (these episodes failed anyway because the name to type was misrecognized). Retrying with a grounding model could recover almost no development-set failures, so we did not implement it. The file manager menu bar is not among the harness's target rectangles, so this count misses errors like those in Section 5, point 1.
- **Maximum lines per step and history truncation:** not tested (require a GPU).
- **Off-screen targets were still the largest failure category among episodes with correct recognition:** on scroll_find_en the model clicked the first visible order on the first step (treating “one thousand forty-seven” as a generic request to open an order). On scroll_up_en it interpreted “go back to the top” as the browser's Back button (clicking the upper left). We wrote two general rules for these cases: “Recognition may render numbers as English or Chinese number words; match them to the digits on screen” (using a number absent from the tasks as the example), and “To go to the top or bottom of a page, scroll or use home or end. The browser's Back button leaves the page.” We replayed them offline on the machine but did not get to copy the results back.

## 7. Second round (partial results before stopping, development set, directional only)

We restarted the same machine (22:29–23:03, preemptible, not reclaimed) with code 0e3ed50 (guide changed to eight rules with no mention of none, i.e., `<workspace>/x1b/guides/g_min2_nn.txt`; all sd-server speedup switches remained off).

| Group | Configuration | Success |
| --- | --- | --- |
| E | New guide, settle, recall, 1280 pixels, full-batch wait for results | 139/180 = 77% [71%, 83%]; vs. D, 7 improved and 11 regressed (p = 0.48) |
| F | E plus a limit of 1 line per step (stopped partway through) | 124 of 149 completed episodes = 83% [76%, 88%]; on the same 149 episodes, E scored 116 and D 120; vs. E, 12 improved and 4 regressed (p = 0.08) |

- The new guide improved editor_append_zh from 0/3 to 1/3 but lost ground on files_newfolder in English and Chinese (each 2/3 → 0/3; instead of opening the File menu first, the model blindly typed multiple lines at once) and settings_volume_en (3/3 → 0/3, using click instead of drag). Selecting a guide solely by the probability of answering none on the first step misses changes like these in later steps.
- The limit of 1 line per step showed a positive trend (failures from blindly writing multiple lines disappeared), but the run was incomplete. Neither truncation to 3 turns of history nor the held-out set was run.

## 8. Unfinished items from the original plan (require a GPU)

1. Copy the last few batches of offline replay results back from the GPU machine (effect of adding each guide rule individually, rewrites that do not mention none, moving the guide after the command table, the two new rules above) and select the guide text.
2. Run the development set with the selected guide (about 15 minutes per run) and compare with D. Then run the development set once each for the 1-line-per-step limit and history truncated to 3 turns.
3. Once the configuration is fixed, confirm it once on the held-out set (90 episodes each for the baseline and final configuration, about 8 minutes per run). Only then write the 270-episode row in the scorecard.
4. If step 3 meets the target, run S1 and S3 to assess the effects of the guide and full-batch wait on latency and interruption tasks.

Total: about 2 hours of machine time.

## 9. Machine time and reproduction

- GPU machine: started at 17:39 (preemptible), environment setup 17:41–17:44, service startup 17:45–17:51 (first attempt failed due to the compiler issue above), runs started at 17:51. The last time the queue was observed running from the local machine was 19:12 (D finished, third batch of offline replays starting). The queue finished at 19:30. The machine then sat idle until the main agent shut it down from inside the machine at 21:42 (4 hours 3 minutes total, including about 2 hours 12 minutes idle: the idle shutdown script never started because the watchdog's `pgrep -f` check for it matched the watchdog's own command line). Second round: 22:29–23:03 (34 minutes). Neither round was preempted.
- Data: `<workspace>/x1b/` (`res/A_dev`, `B_dev`, `D_dev` are the three runs, including the image for every call; `lp/` contains offline replays; `guides/` contains guide versions; `scripts/` contains capture, replay, and analysis scripts: `capture_worker.py`, `replay.py`, `summ.py`, `lpana.py`, `early_follow.py`, `nearmiss.py`, `calls.py`; `remote/` contains the scripts run on the machine). Some replay results remain in `<workdir>/x1b/lp/` on the machine and have not been copied back.
- Reproduction: `remote/start_stack.sh` starts the services, `remote/s2.sh CODE OUT TASKS REPS CASCADE_JSON [closed-loop arguments]` runs S2, and `remote/replay.sh RUN first|stop GUIDE...` replays offline.

## 10. The X1 result this work started from

X1 ended on December 18, 2026 without reaching its 80% target. We recounted these figures from the raw runs, which are kept outside the repository. Each run is the full S2 suite, 270 episodes.

- **No overall gain.** The final configuration (`57d019d`) scored 198/270 = 73% [68%, 78%]. The baseline rerun on the same service stack scored 197/270, with 27 episodes better and 26 worse (p = 1.0). On the held-out set the score went from 73/90 to 68/90.
- **Runs differ by about 5 episodes.** The other two full runs scored 201/270 and, at 960 pixels, 192/270.
- **Gains and losses by category.** Dragging rose from 0 to 11 of 12, waiting for a state change from 1 to 6 of 6, and tasks behind a banner from 0 to 2 of 6. Keyboard tasks (editor, file manager) fell from 31 to 21 of 36. Episodes with no commands rose from 28 to 37.
- **Reaction time (S1).** The mean was 587 ms, and misclicks fell from 51 to 7.
- **Why the first round failed.** X1's manual tally of the 78 episodes the cascade failed in the [first-round evaluation](eval1.md): recognition 26, off-screen targets 14, dragging 12, slips in multi-line output 7, banners 6, scrolling 5, and not waiting when it should have 5. These add up to 75. The record doesn't say what the other 3 were.
