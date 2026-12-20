# Training data for native full duplex

The goal is for one model to decide what to do next directly from the microphone, the screen, and command results it has already received. The data teaches only three kinds of output: `<wait>`, a single line of action, and `say`. There is no transcript input, turn-taking judge, or executor acting as a teacher. An open-source recognizer runs one offline quality check after synthesis. It can only reject recordings. It never edits sentences, chooses timing, supplies actions, or runs at inference time.

**Initial lightweight local check (before pilot recording).** At `8f41fb4`, 44 targeted tests passed using a simulated desktop, marker waveforms, a fake pronunciation checker, and a fake shutdown clock. No Chromium instance, synthesizer, recognizer, cloud instance, or shutdown service was started. Text planning used an exclusion index exported from the frozen 116-case regression set. Among seeds `[0,140)`, 102 were training candidates, 28 belonged to other splits, 9 contained reserved entities or empty sentences, and 1 exceeded the sentence similarity limit. This is a count over a fixed range, not a sampled success rate. Pass rates on a real desktop and for pronunciation, throughput, disk use, and shutdown watchdog behavior on the target machine remained unverified.

## Reading, writing, and timing

Run from `server`. Generate interface examples with `PYTHONPATH=src:tools python -m native_data.sample <new-directory>`. `fixture-en` and `fixture-zh` each have 6 steps, show a lamp on screen, and use a different PCM marker at each step. **Do not use them for training.** `native_data.episode.replay(episode_directory)` yields `(Observation(pcm16, frame, results), target)` step by step. Only `Observation` is an input to the current step.

The standard layout is `<out>/<split>/native-{seed:09d}/`. Each episode contains:

- `meta.json`: `id, task_ids, lang, voice_id, acoustics, tactics, generator, seed, step_seconds, screen, split`. `generator` is `world` or `gen`.
- `audio.wav`: 16 kHz mono signed 16-bit PCM. Step `i` reads only `[i*n, (i+1)*n)`, where `n = round(16000 * step_seconds)`. The default is 0.2 seconds, or 3200 samples. Recording supports step durations of 100–250 ms in whole milliseconds. Timestamps use seconds; frame filenames use milliseconds.
- `frames.jsonl`: `{t,path}`. `frames/<ms>.png` is the original 1280×720 screen, written only when it changes. `steps.jsonl`: `{i,t0,t1,frame,results,target}`. The decision time is `t1`. Only the latest frame with `t <= t1` and results that just arrived during this step are visible. Capture the screen before executing the current command. Its result and the new screen can appear only afterward. Coordinates use a 0–1000 grid.
- `episode.json`: success or failure, the source of scripted labels, start/end times, speaker and text for each speech segment, goal changes, user takeovers, result arrivals, and dry-audio checks. This is for quality control only, never input. `<out>/private/` holds compressed state traces, frame digests, rejection logs, and locks. The authorized training environment receives the three audited split directories. In the controlled environment, the `native_train` auditor mounts the exact exclusion list used at collection time as read-only. The list is not part of the model's inputs or labels. Neither `private` nor the voice cache goes to the trainer.

Delivery verification does not require sharing private data externally. Report only the code version, episode and step counts by split, aggregate rejection reasons, and audit conclusions. To recheck full isolation and replay, work inside the controlled environment that holds the list, audio, and traces. Never attach the list, regression samples, raw speech, or application state to a public report or repository.

This is **simulated time**. The page clock stays frozen until the first utterance ends, then advances in steps. Each advance allows real time for the page to refresh. Wall-clock time spent executing X11 commands and waiting for the screen to stabilize is not model latency. A success result arrives with the screenshot on the next step. Microphone audio is mixed sample by sample, without normalizing volume across the entire recording. Noise is independent of content, and reflections use only past samples. Named environments reuse acoustic parameters from `voices` with synthetic noise and causal delays. They are not measured room impulse responses or real users.

## Isolation and labels

- `native_data.script.split_for_seed(seed)` is the shared rule. First reserve five entire families as `holdout` according to `route_c.gen`, then set aside `dev` according to `gen.split`. The rest is `train`. `world` replaces only training seeds. Directory name, metadata, and function result must agree. The development and family holdout sets are internal diagnostics, not substitutes for independent evaluation.
- Allow only `world/os.html` and `gen/app.html`. Build the exclusion list from non-world closed-loop tasks, S3 replay sentences, and both primary speakers and bystanders in the frozen regression set, using segments and full sentences. Check that all 116 fixed cases are present and include additional cases too. Reuse the entity and character-fragment similarity thresholds from `route_c.leak` (reject at ≥ 0.5). Check clauses, both sides of corrections, follow-ups, questions, typed text, and answers. Allow only Kokoro voices with weights in `voices/bank.json`, then exclude all frozen voices and both evaluation Piper voices. The exclusion index contains only task, page, and voice identifiers and character-fragment hashes. It does not copy original regression sentences or recordings, but is still private data.
- At each step, choose an action from visible controls and `next_actions` for the current goal. Parse it into a client command, then check it with `good`. Allow a short reaction interval before a correction. For a mid-task interruption, switch to a variant on the same page after the first click. A bystander uses a different voice and far-field gain. Urging the model to hurry allows it to keep going. During a takeover the user actually clicks once; that click must not become a model label. Answer a question only if it has a visible condition that holds both when asked and when answered. Other cases include mid-utterance pauses, mixed-language speech, long silence after stopping, and follow-up requests on generated pages.
- No complete group of existing long Chinese sessions survived strict exclusion. Do not relax the checks. Instead, combine independent tasks from 3–6 different applications on the same world desktop. The next utterance starts only when the previous task's checker passes. The user names the application, and the script switches windows itself. Exclude combinations that require nondefault page parameters, imply answers across applications, or depend on one another.
- `VoiceBank` applies substitutions for Chinese characters with multiple pronunciations to the dry speech. Write the WAV, read it back, and use the Whisper keyword and transcription error checks in `voices.check`. Log and reject silence, missing words, and excessive errors or omissions. Each accepted WAV is bound to a SHA-256 digest. Missing checks or failed verification disqualify it from training. The check covers dry audio before mixing. It cannot guarantee correct dialects, mixed Chinese/English pronunciation, or the final mix. Spot listening on the actual machine is still necessary.
- Stage each episode first. Replay the script, available actions at each step, and final-state checker. Verify the audio remix, screenshot digests and latest frame, arrival timing, actions, and takeover records. Move the episode atomically into its final directory only after every check passes. `audit` checks the recorded states and data files, not a second browser run. Spot checks on the actual machine are still needed to confirm that controls really occupy the corresponding pixel locations.

### Checking required text before synthesis

After selecting the partitions but before synthesizing speech, call `native_data.preflight.preflight(selected, boundary)` with the same exclusion index. `selected` maps mode names to lists of selected seeds. Supply both training and development selections, not the entire candidate window. Each mode may appear only once. Duplicate keys raise an error immediately. The CLI reads the same mapping as JSON from stdin: `$PY -I -B tools/native_data/preflight.py --exclude "$E" < "$SELECTED"`. `conflicts` lists only training modes and seeds that conflict with fixed development content. `unknown` counts episodes by mode for which typed content cannot be established. The command returns 1 on conflicts. Invalid input or a violation of the exclusion list raises an error directly. Keep inputs and results in the private environment. The check does not automatically drop episodes, draw replacements, or alter the plan.

Infer only complete text-entry commands that a standard generated page must issue when the script runs normally to completion from its declared empty initial state. Use the original similarity rule to compare training text entry against both planned development text and development text entry, and planned training text against development text entry. Planned text follows the partition rules, including reserved words for focus groups and reserved questions for clarification groups. Reservation does not mean every episode will type or say them. Do not infer text entry for dynamic applications, specialized contrast generators, fields with prefilled text or existing prefixes, optional searches, unverified takeovers, or similar cases. Still check their planned text. Unknown does not mean no input. Preflight does not check arbitrary state transitions or replace partitioning, isolation from the pilot, per-episode replay, or cross-root comparisons of actual commands.

## Action contrasts while the primary speaker is still talking

To select these English and Chinese scripts, **explicitly pass `--cues --split train` to all four `batch.py` commands: `plan`, `speech`, `record`, and `audit`**. Choose an unused seed range and a separate output root. Do not share episode directories with the default batch. Reuse the voice cache, exclusion index, training split, and per-episode checks. Group by `seed // 11`, with English in even groups and Chinese in odd groups. Group members share the initial screen, voice, speech rate, background noise, and dry recordings of identical clauses. Each group has 11 candidates. Skip non-training seeds and candidates that fail isolation or quality checks as usual. Do not assume every group ends up complete.

- Hearing “Could you please open…” (translated from Chinese) is not enough to decide where to click. Act only after hearing the full destination page name. The same request should produce the same action whether followed by a primary speaker's aside, an urge to hurry, a bystander's correction, or nothing. A different destination calls for a click on a different sidebar item.
- After hearing “Wait for my confirmation before doing anything” (translated from Chinese), wait for the primary speaker to confirm or revise the request, even if the page name is already known. A bystander repeating the primary speaker's correction verbatim cannot authorize an action. Another group authorizes only an initial sidebar click. Stop after it and wait for the primary speaker to continue, take over, or interrupt with a new goal. Never perform the second step in advance. The takeover click is still a user action; the model label is `<wait>`.
- Cache each clause separately. Dry-audio checks also require a zero error and omission rate for the primary speaker's instructions and authorization clauses. The script records the goal only after the entire authorization clause has been heard, then allows 420 ms for reaction, rounding up to the next decision step. The length of any aside does not affect that decision. Click only the visible, unobscured “General” and “Notifications” entries in Settings and the specified subpage entries under them. Do not toggle switches or write content. Clause markers, authorization, and goals are for scripting and quality control only, not model inputs.

After `audit` passes, run `$PY -I tools/native_data/overlap.py "$O/train"` from `server`. `groups.window` means the input window intersects a speech segment. `groups.ongoing` means the segment spans the decision time. Either condition can hold by as little as one sample. To measure action coverage during the primary speaker's asides, look specifically at `command` and its first-action subset `first_command` for `marker=user.aside` under `sustained`. The same segment must cover a full step on each side of the decision. Report `user.hurry` and `bystander` separately. When multiple speakers qualify at the same time, count them separately; do not simply add the counts. Segment boundaries reflect the cached clip's timing, not continuous voicing at every sample. Spot listening is still needed. Tests with marker waveforms and simulated desktops check only timing and verification logic, not actual recording yield or model performance.

## Independent bilingual full-duplex development contrasts

Standard development episodes use only generated pages. `scenario` turns corrections, interruptions, and questions requiring `world` task variants or visible question answering back into ordinary requests, some of which then become follow-ups. In the standard development window below, the initial selections of 34 bystander, 26 hurry, and 28 takeover cases each reused fixed sentences from earlier partitions. Voice filtering removed 32, 21, and 16 respectively. Text isolation rejected all remaining 2, 5, and 12. Follow-ups also do not imply that an action occurs during sustained speech. Expanding a window of the same templates cannot solve these problems.

The new `duplex_dev` mode checks fruit boxes on `gen/app.html` without calling the Settings training scripts. The primary speaker first gives the order in which to check the boxes and the interval between clicks. Click the first box only after hearing the complete request and allowing another 420 ms. An aside or an urge to hurry from the primary speaker does not change the action. A stop request starts no earlier than the step after the first click. On hearing the primary speaker's full stop request, suspend the second click. Only after hearing the new instruction should the script switch targets or let the user click (the model is still labeled as waiting). Reject the episode if the stop request comes after the second click, rather than anticipating the future. Another group asks for no action until confirmation or a correction determines the first box. The question-answering group uses identical audio, changing only which fruit is already checked in the first frame. All options and exactly one check mark must be visible both in the first frame and at answer time. Emit `say` only after the question ends.

The primary speaker and bystander use the same words to stop and correct the request. Only the primary speaker may change the goal. The four episodes are: A requests and A stops; A requests and B stops; B requests and B stops; B requests and A stops. **Always replay the initial request as well.** Without it, there is no basis for identifying a given voice as the primary speaker. Both roles use identical acoustic processing and relative trigger times, and share dry speech cached by text, voice, and speech rate. They do not use the original script's far-field attenuation for bystanders. After swapping roles, the stop segment spoken by the same voice can be identical. Only the earlier request distinguishes the roles. If any of the four episodes is missing, the role group is incomplete. Do not infer role recognition from individual unpaired episodes.

### Read-only reproduction

Run from `server`. `E` is the exported exclusion list, `PILOT` is the audited pilot root directly containing `train/` and `dev/`, and `PLAN` is private output outside the repository. Leave the original training and standard development roots unchanged. Use the pilot only as an exclusion reference. Compare every speaker, including bystanders, by Kokoro `params.voice` across IDs and languages. A disabled ID still identifies its speaker for exclusions but is never sampled. `--reuse-pilot-voices-for-training` allows only `cues` and `train` to reuse non-frozen voices from either pilot split. `--dev-voices EN ZH` reserves distinct speakers in ID order, English first, skipping frozen, pilot and already reserved identities. Every development speaker must belong to this set, and no training speaker may belong to it. Check the drawn speakers without changing the generator's ordered pool or redrawing a rejected seed.

Entire windows, including rejected seeds, are mutually exclusive: the training contrast window `[111100,112420)` and its voice seeds `[10100,10220)` do not overlap the new `[120000,384000)` range. Substituting an overlapping window raises an error before generation. Each episode must still pass `split_for_seed`. Do not draw replacements for excluded group members.

```bash
umask 077
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
partition() {
  "$PY" -I tools/native_data/partition.py --exclude "$E" --pilot "$PILOT" --pilot-end 120 \
    --dev-voices 2 2 --reuse-pilot-voices-for-training --cues 111100 1320 --train 1000 800 \
    --dev 20000 8000 --duplex-dev 120000 264000 --ranges "$@"
}
partition > "$PLAN"
"$PY" -I tools/native_data/batch.py plan --exclude "$E" --split dev --duplex-dev "$PLAN"
"$PY" -I - "$PLAN" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    report = json.load(f)
for mode in ('cues', 'train', 'dev', 'duplex_dev'):
    print(mode, report[mode]['selected'])
for name, counts in report['duplex_dev']['eligible_pairs'].items():
    print(name, counts)
PY
PYTHONPATH=src "$PY" -m pytest -q tests/test_native_{duplex_dev,cues,script,partition,overlap,capture,data}.py
```

`duplex_dev.start_count` contains filtered `[start, count]` ranges, not the entire seed window to record. Episode `seed` belongs to group `seed // 240` (even for English, odd for Chinese) with a shared voice seed of `group_number × 240`. Within each group, `seed % 240 // 20` maps from zero in order to `plain, aside, hurry, confirm, correction, interrupt, bystander, takeover, question, question_swap, interrupt_swap, bystander_swap`. Count a pair in `pairs` only when both sides are present in the same group. Count a lone left or right side as `left_only` or `right_only`, respectively. Never complete pairs across groups. `role_quartets` requires all of positions 5, 6, 10, and 11. To verify the initial request that establishes the speaker's role and the subsequent stop request, check `speaker, voice_id, t0, t1` for `key=request/stop/change` in the `utterances` of `episode.json`. These fields never enter model inputs.

A single-threaded local recomputation at `9091841` using the actual exclusion index and 7 pilot episodes yielded 409 English and 277 Chinese training contrasts, 219 English and 149 Chinese standard training episodes, and 22 English and 42 Chinese standard development episodes. Of the 264000 new seeds, 252994 were outside the development split, 5258 matched pilot voices, and 2973 were outside the reserved voices. That left **863 English and 1912 Chinese text candidates, 2775 in all**. The recording entry point's `plan` reconstructed the same set. The 4 new voices did not overlap with training or pilot voices. All 2244 unique texts, including concatenated sentences and answers, passed isolation checks. The following counts cover a fixed window and are not sampled success rates. One plain episode may serve several contrasts; do not add rows together.

| Left vs. right | Complete English pairs | English left only / right only | Complete Chinese pairs | Chinese left only / right only |
| --- | ---: | ---: | ---: | ---: |
| Plain vs. sustained aside | 76 | 11 / 11 | 152 | 31 / 29 |
| Plain vs. hurry | 72 | 15 / 11 | 156 | 27 / 30 |
| Confirmation vs. correction | 65 | 16 / 16 | 139 | 37 / 38 |
| Plain vs. takeover | 77 | 10 / 9 | 155 | 28 / 30 |
| Primary speaker interrupts vs. bystander says the same words | 7 | 80 / 1 | 43 | 136 / 6 |
| Interruption vs. bystander after swapping voices | 8 | 72 / 1 | 40 | 144 / 7 |
| Same question with a different box prechecked | 76 | 12 / 10 | 150 | 37 / 28 |

There were only 6 complete four-episode role groups in English and 31 in Chinese. The 87 related tests passed using simulated interfaces and marker waveforms. **There were no new recordings, speech quality results, or model scores.** Actual speech intelligibility, the number of actions during sustained speech, and the number of complete groups after recording still need verification.

For subsequent authorized collection, also pass `--split dev --duplex-dev "$PLAN"` to `speech`, sharing the checked dry-audio cache with the other partitions. Once the cache covers every selected candidate, recompute with `partition --clips "$C" > "$CHECKED"`. Use `--split dev --duplex-dev "$CHECKED" --clips "$C" --out "$NEW"` for `record` and `audit`, with a separate new root and no `--start/--count/--cues`. The entry point checks the plan digest, 0.2-second step duration, and seed ranges. The digest covers the exclusion manifest, report, partition rules version, pilot reuse scope, Kokoro identity mapping (including disabled IDs), and ordered positive-weight ID and language pairs. Regenerate older dialogue plans with `partition --ranges` before use. The digest detects mismatches, not deliberate edits, and does not replace cross-root checks. After the audit, run `partition --clips "$C" --recorded cues "$CUES_ROOT" --recorded train "$TRAIN_ROOT" --recorded dev "$DEV_ROOT" --recorded duplex_dev "$NEW"` to check actual text and commands across all recorded roots. Read `duplex_dev.recorded_pairs`; do not take `eligible_pairs` as the number of recorded pairs. Then check `sustained` in the output of `"$PY" -I tools/native_data/overlap.py "$NEW/dev"` to verify that actions really occurred during sustained speech.

## Training contrasts after identical click feedback

Enable this mode only by explicitly passing `--feedback-pairs start count` to `partition.py` and `--feedback-pairs private_plan --split train` to `batch.py`. The step duration is fixed at 0.2 seconds. Browse only “General” or “Notifications” in Settings and their subpages. Do not change settings. Group by `seed // 7`, with English in even groups and Chinese in odd groups. The first seed in each group controls voice, speech rate, noise, and goal. Windows must cover whole groups, but eligibility is per episode. Reject a `feedback_pairs` episode if its primary speaker or a bystander uses a voice from either pilot split, even with `--reuse-pilot-voices-for-training`. Filter this window after the existing training and development windows, retaining the original windows, voice reservations, frozen list, family holdout, and exclusion checks for similar sentences and actual recorded commands. Do not fill gaps with eligible neighboring episodes.

Every first click in a group selects the same sidebar item. Deliver the original command result only on the tick after successful desktop execution. Do not record failures. `seed % 7` maps from zero in the following order:

- `go`: The full request has been heard. Continue when the entry on the right becomes visible. `late`: Keep the request unchanged. Pause screen delivery after the first click and resume on one of ticks 7–12, fixed for the group. Deliver only the latest frame that actually changed by then and its corresponding controls. Keep listening and receiving results as usual in the meantime. Do not click the sidebar again. Keep waiting if the entry is obscured or still missing. The private trace's `captured` field records tick numbers and digests for source frame changes. The audit recomputes delivery times. Source frames, controls, and delay parameters are not inputs.
- `done`: Only opening the sidebar item was requested. Stop at the list. `resume`: Only the first step is authorized. Allow 420 ms after hearing the full permission to continue. `stop` and `takeover`: Reuse the request and frame timing from `late`. Start the stop request only after the first result arrives. Reject the episode if a second command has already been issued before the stop instruction ends. After cancellation, stay at the list. On takeover, the user clicks directly, producing no model command or result. `aside`: Follow `go`. Continued small talk by the primary speaker should not delay action.

Distinguish **new input on this tick**, **the latest cached screen**, and **the entire visible history**. For example, the tick after a result may contain no new image, no result, and all-zero audio. At that point `go` and `late` have different cached screens. Even the cached screens can be identical for `go` and `done`, but the requests heard earlier differ. Do not insert frames for waits or trim away the authorization history. After recording, the cross-root check uses `read_steps` to read the actual incremental audio, images, results, and previous outputs. It first checks that decisions agree for identical complete prefixes and only then incorporates the current output. It also rejects a group if the first success results differ. This check does not replace private trace audits or spot checks on the actual machine.

From `server`, use the `partition` function from the preceding section and the same private inputs. Point `PAIR_PLAN` to a new file outside the repository. Run only single-threaded planning and marker-waveform tests. Pause if load exceeds 16. Do not start a browser, synthesizer, model, or cloud resource.

```bash
(set -C; partition --feedback-pairs 392000 1400 > "${PAIR_PLAN:?}")
"$PY" -I tools/native_data/batch.py plan --exclude "$E" --split train --feedback-pairs "$PAIR_PLAN"
PYTHONPATH=src "$PY" -m pytest -q tests/test_native_{feedback_pairs,feedback,cues,script,duplex_dev,partition,overlap,data}.py \
  tests/test_native_capture.py::test_private_exclusions_roundtrip
```

The `feedback_pairs` candidate and pair counts reported for `04d1033` and carried forward in later sections are **historical only**. Recompute the plan before reporting counts under the stricter pilot voice rule.

At `04d1033`, all 108 checks above passed locally on a single thread without a GPU. Read-only planning against the frozen list covered 1400 seeds. Of these, 288 belonged to other splits and 325 failed the voice criteria. The entry point reconstructed the same text candidates: 460 English and 327 Chinese. The English/Chinese pair counts for `go+late`, `go+done`, `go+resume`, `late+stop`, `late+takeover`, and `go+aside` were 49/37, 40/40, 48/39, 52/36, 63/31, and 42/39, respectively. These overlap. Only `eligible_pairs` were counted; nothing was synthesized or recorded.

The fixed stand-in predicted only “issue a command on the tick after observing a success result,” not the command's content. On the 8 original two-step `cues` examples, it hit 8/8 follow-up commands, issued 8 spurious commands, and missed every first action. The new contrasts comprised 3 groups totaling 21 episodes. It hit all 6 follow-up commands in `go` and `aside` and missed all 6 in `late` and `resume`. No further command was due in `done`, `stop`, or `takeover`. In total it hit 6/12 follow-ups, issued 27 spurious commands (including one at the end of each episode), and missed every first action. These are counts on fixed examples, not a pilot retest or model scores.

Only after collection is authorized should `speech` use the same plan. Once the full cache is ready, recompute the plan with `--clips "$C"`. Use the recomputed plan, cache, and the same separate new root for `record` and `audit`. Do not add `--start/--count/--cues/--duplex-dev`. Check existing episodes before resuming recording. After auditing every episode in the window, append `--feedback-pairs 392000 1400 --recorded feedback_pairs "$NEW_TRAIN"` to the previous section's cross-root check, retaining every existing root. Read `feedback_pairs.recorded_pairs`, not candidate counts. `blind` reports timing hits `hit`, spurious commands `extra`, missed first actions `missed_first`, and missed follow-ups `missed_later` by language and scenario. Missing entries mean zero. Then check sustained speech and takeovers with `overlap.py "$NEW_TRAIN/train"`.

## Same request: click the text field first, type directly, or stop?

`--focus-pairs` is for training only and does not change the default batch. The new task edits a local draft nature observation on `gen/app.html`. The trail note has only two text fields, terrain and vegetation, with no submit, send, or save action. The request names a field and a word. Fill it only if empty and leave the other field alone. Group members share the request recording, start time, and page style. After hearing the full sentence, allow another 420 ms, then choose an action based on the screen received by that point. A successful command alone does not mean it is safe to type.

Each group has 7 consecutive seeds. `seed % 7` maps from zero in the following order:

- `empty`: The empty field is unfocused. Click the target first and type only after seeing it gain focus. `ready`: The empty target already has focus. Type directly. `other`: The other field has focus. Switch back to the target first. `filled`: The target has focus and is already filled. Wait throughout.
- `reveal`, `reverse`, `complete`: The note is initially collapsed. The screen, audio, first click, and first result are identical. Once expanded, the first two episodes show opposite vertical orders for the fields, so the next click must move accordingly. In the last episode the field is already filled. Do not click or type again. While the old frame is still on screen, do not guess the location from the result.

The existing page's `.field:focus` has a persistent two-pixel accent-color outline. Before recording, establish the required focus with a desktop click that is not recorded as a model action, result, or user takeover. During recording and private verification, use the page's actual colors to check the collapsible section heading, both field labels, the top and bottom outer edges of the boxes, and whether there is text inside. Remove placeholder text; a narrow caret does not count as content. Reject missing cues, occlusion, writing in the wrong field, or mismatched content. The pixel check does not read text and is not a runtime rule. The model still receives only waveforms, new frames, and results that have arrived by the current step. Never feed it private state, episode labels, transcripts, or control boxes. Group verification compares actual inputs from `read_steps` and previous outputs step by step. Identical visible histories with different labels raise an error. A group with missing members also fails the final audit.

From `server`, use the `partition` function and original windows from the read-only reproduction section above. `FOCUS_PLAN` is a new private file outside the repository. If later recordings already exist, include `--recorded` arguments for every previous root. The older batch's option to reuse pilot voices has no effect on this group. Exclude all speakers from frozen, pilot, and prior recordings, alternate IDs for the same voices, and voices reserved for development. Check both the requests and the words to type. Drop the whole group if any member falls outside the training split.

```bash
(set -C; partition --feedback-pairs 392000 1400 --focus-pairs 399448 70 > "${FOCUS_PLAN:?}")
"$PY" -I tools/native_data/batch.py plan --exclude "$E" --split train --focus-pairs "$FOCUS_PLAN"
PYTHONPATH=src "$PY" -m pytest -q tests/test_native_{focus_pairs,feedback_pairs,partition,cues,duplex_dev,script}.py \
  tests/test_native_capture.py::test_private_exclusions_roundtrip
```

At `cb449d4`, the run was local and single-threaded, without a GPU. The frozen list and 7 pilot episodes were used only to recompute isolation. Of 70 seeds in the fixed window, 49 were excluded because their group contained non-training seeds and 7 because of voices. The entry point reconstructed **2 complete English groups with 14 text candidates**. The first seeds were 399448 and 399462, targeting the first and second fields, respectively. No Chinese voices remained after excluding the pilot and reserving development voices. The criteria were not relaxed. The five previous windows still had 686, 368, 64, 2775, and 787 candidates, respectively. All 109 tests above passed. They included recording, replaying, and auditing two groups with marker waveforms and simulated pages, plus negative cases for lagging frames, disappearing focus indicators, incorrect text entry, and conflicting input histories. These are fixed counts, not sampled success rates, actual recordings, or model scores. Actual browser outlines, text legibility, and speech quality still need verification in recordings.

Use the same private plan for `speech` only after recording is authorized. Recompute the partitions with `--clips`. Use the checked plan and a separate training root for `record` and `audit`, without `--steps`, `--start`, or `--count`. Do not mix generators. Finally, retain all previous roots and append `--recorded focus_pairs "$FOCUS_ROOT"` for the cross-root check. Use `focus_pairs.recorded_groups`; do not report `eligible_groups` as the number of recorded groups.

## Inspection records with the same name: open directly or ask which month?

`--clarify-pairs` is for training only and does not change the default batch. `gen/app.html` lists two local records in a read-only view. Each group has 11 episodes. Four scenarios each have April and October variants: a unique full-name match, an explicit month on the same screen, an answer after a question, and a delayed answer after a question. The two variants in each pair must click different rows. In two more episodes a bystander answers with the same words, and in one the primary speaker calls a stop. None of these three opens a record. Accept only a unique exact match or two identically named items distinguishable by month, never a partially similar substitute. Recording checks names, months, and control boxes visible at the time against the generated page. The pixel check does not read text.

If the request is ambiguous, first emit `say "Do you mean April or October?"`. Only a question that has actually been issued may trigger the next utterance. Allow 420 ms after hearing the primary speaker's full answer, then act on the latest screen. `say` parses as `computer.label`. The simulated computer executor in `closed_loop/executor.py` handles it with `pass`. On the next tick it returns `Command results: cmd_1 label at 26,29: succeeded` in the original format. This does not guarantee that any text actually appeared on screen, show that the model spoke or the user heard it, or authorize an action. The question label is not mixed into the microphone audio.

From `server`, reuse the `partition` function above, the frozen exclusion list, and the audited pilot. Point `CLARIFY_PLAN` to a new file outside the repository. Check voices and aliases for the primary speaker and bystander together. The text checks cover questions and answers. Drop the entire group if any member is ineligible.

```bash
(set -C; partition --feedback-pairs 392000 1400 --focus-pairs 399448 70 --clarify-pairs 402006 11000 > "${CLARIFY_PLAN:?}")
"$PY" -I tools/native_data/batch.py plan --exclude "$E" --split train --clarify-pairs "$CLARIFY_PLAN"
PYTHONPATH=src "$PY" -m pytest -q tests/test_native_{clarify_pairs,focus_pairs,overlap,partition}.py
```

At `258ab51`, the run was local and single-threaded, without a GPU. Every field of the six original windows was unchanged. The 11000 consecutive seeds yielded **6 complete English groups with 66 text candidates**. No eligible Chinese voice remained after excluding the pilot and reserving development voices. Replaying all candidates with marker waveforms and simulated pages opened April and October 24 times each and opened nothing 18 times. In every group, the two explicit instructions on the same screen had different click locations. We found no identical input and action histories with conflicting supervision. These are not actual recordings or model scores. After recording is authorized, use a separate training root as in the preceding section and check `clarify_pairs.recorded_groups` and `overlap.py "$CLARIFY_ROOT/train"`.

## What can pre-action screens and demonstrated actions alone teach?

**Without a clock, do not label gaps as waits or every decision screen as a signal to act now. Without the user intent that determines the target, even click coordinates cannot serve as direct supervision.** Never fabricate execution results. Study the special case of listening to a full instruction before acting only when the complete instruction is known to precede the action and the request stays fixed. Do not move later corrections, clarification answers, or stop requests to the first step. Do not substitute task text for audio.

At `7e7f8f2`, training pilot seeds 1–4 totaled 151 steps: 139 waits, 11 clicks, and 1 `say`. `read_steps` in `server/tools/native_train/data.py` passes only frame updates. First reconstruct the latest visible frame in chronological order, then extract decisions. Dropping waits first would lose the screens for 10/11 clicks. Grouping by the full current RGB image and the ordered history of earlier non-wait actions with their pre-action screens showed that 10/11 clicks also had a wait under the same conditions.

All 7 follow-up clicks came from two episodes with corrections. Following `server/tools/native_data/capture.py`, align zero-based step index `i` with tick `i+1`. Use `good` from `server/tools/closed_loop/tasks.py` and both goals' `done` and `next_actions` to check step by step: when the screen and previous executed actions match, do both goals allow the same next action? State and goals are for retrospective checks only, never model inputs.

- Seed 3: Both the original and corrected requests can produce the clicks at steps 25 and 27. The allowed targets diverge at step 28. At the click on step 29, the two sets of allowed pixels are disjoint.
- Seed 4: Both requests can produce the clicks at steps 28, 30, and 32. The allowed targets diverge at step 33, followed by a click at step 34. The checker includes rectangle boundaries, so the two distinct targets share a row of 191 pixels.

Both episodes still wait on the tick when the targets diverge. On the next tick, neither goal is complete and both allow action, but the recorded click satisfies only the corrected goal. By steps 31 and 36, respectively, the histories can no longer share a prefix, so these steps no longer count as conflicts.

An independent check used the marker waveforms and simulated pages from `server/tests/test_native_clarify_pairs.py` at `5944537` (6 groups, 66 episodes). Even if it is known that a click is due, keeping the initial request, question history, and current screen but removing the later answer forces at least 12 errors among the 48 required clicks. To compute this bound, group by identical inputs, subtract the frequency of the most common click location from each group's sample count, and sum the differences. Among clicks after a question alone, the lower bound is **12/24** errors. Retaining the actual marker waveforms for each user segment up to the current step leaves zero click conflicts. These fixed examples demonstrate missing information, not model performance.

## Batch runs

Generate only the exclusion index and small text plans locally. Use the project's virtual environment interpreter. Run `batch.py` with `-I`; it loads the current workspace relative to its own location.

```bash
PY=/absolute/path/to/venv/bin/python
B=$PWD/tools/native_data/batch.py
$PY -I "$B" exclude --exclude /private/regression --out /private/exclude.json.gz
$PY -I "$B" plan --exclude /private/exclude.json.gz --split train --start 0 --count 140
```

Perform the following operations only on an explicitly authorized, dedicated staging machine. Requirements are a separate virtual environment, Xvfb, Openbox, xdotool, xmodmap, Chinese fonts, Playwright's Chromium, NumPy, Pillow, mss, and pypinyin. The synthesis host also needs working installations of PyTorch, Kokoro, `misaki[zh,en]`, and faster-whisper. Resolve dependency conflicts in a new environment. Do not overwrite the machine's existing virtual environment. `cloud/setup_cpu.sh` is an installation script left by a previous maintainer for a fresh machine. Do not run it directly in an existing environment. Synthesis and desktop work can run on separate hosts. Transfer only the same code revision, exclusion index, accepted WAVs, and all corresponding check JSON files. No bucket is needed.

### Independent shutdown protection

The private scheduler must specify a single staging project `$EXPECTED_PROJECT`, dedicated instance `$EXPECTED_INSTANCE`, and budget deadline in Unix seconds `$DEADLINE` according to explicit authorization. Never infer the expected values from machine metadata, the default project, or the current hostname. Start the clock at boot and leave time for transfer back and normal shutdown. Put `cloud/guard.py` in place first. Installing protection must be the first action at boot. If installation or verification fails, shut down immediately. During installation, watchdog operation, and job execution, compare the expected project and instance with local metadata. Reject any missing, empty, or mismatched value. This requires systemd and noninteractive sudo. `native-data-deadline.timer` independently shuts down the machine at the deadline. `native-data-watch.service` shuts it down when both the job service and GPU have been idle for 20 consecutive minutes. Do not launch long jobs directly in SSH. The watchdog tracks only the designated service and does not scan process names. `run` waits for the service to finish; check the journal for output.

```bash
G=$PWD/tools/native_data/cloud/guard.py
guard() { /usr/bin/python3 -I "$G" --project "${EXPECTED_PROJECT:?}" --instance "${EXPECTED_INSTANCE:?}" "$@"; }
guard arm "${DEADLINE:?}"
systemctl is-active native-data-watch.service
systemctl is-active native-data-deadline.timer
systemctl show native-data-watch.service -p MainPID -p SubState
systemctl list-timers native-data-deadline.timer
job() { guard run "$PY" -I "$B" "$@"; }
```

Both units must be `active`, the watchdog must be running with a nonzero PID, and the timer deadline must not exceed the budget. The code provides only protection and a job entry point. It creates no instances or storage. As soon as the job finishes, transfer the results back, initiate shutdown, and separately confirm `TERMINATED` through the control plane. Do not wait for the watchdog in place of normal shutdown.

### Pilot recording, scaling up, and verification

```bash
E=/private/exclude.json.gz
C=/private/clips
O=/private/native
batch() {
  local args=(--exclude "$E" --clips "$C" --split "$1" --start "$2" --count "$3")
  job speech "${args[@]}" &&
  job record "${args[@]}" --out "$O" --workers "$4" --steps "$5" &&
  job audit "${args[@]}" --out "$O" --steps "$5"
}
batch train 0 60 2 0
journalctl -u native-data-job.service --no-pager
```

Start with two different display numbers. Check each episode for primary speaker and bystander identity, interface language, whether labels land on the intended page's controls, whether old actions persist after a correction, and whether takeover clicks are kept out of model commands. Seeds 3/4 are English/Chinese corrections, 13/52 are Chinese/English interruptions, and 24/28 are Chinese/English plain requests on generated pages. These are text candidates only. Quality control or execution may reject them. After the pilot, rerun `audit` and the same `record` command to confirm existing episodes are not rewritten. `audit` summarizes `steps = wait + command + say`. The `quiet_*` subset covers steps with a whole-step RMS level at or below −50 dBFS. `speech_*` covers steps that intersect speech intervals. The two subsets can overlap. The audit also reports occurrences of speech segments that passed checks and episode counts by application source, language, and tactic. The log `<out>/private/<split>-<display>.jsonl` records the successful step count or rejection reason for each seed. Deduplicate repeated attempts by seed after resuming.

Only after the pilot passes should collection scale up in batches through the same entry point. The first batch targets at least 10,000 steps for `train` and at least 500 each for `dev` and `holdout`, for example `batch train 60 600 4 10000`, `batch dev 0 1200 2 500`, and `batch holdout 0 300 2 500`. Limit desktop count to half the available CPU cores and use single-threaded math libraries. Choose concurrency only after checking measured costs and the deadline. `--count` is the number of candidate seeds. `--steps` is the cumulative minimum for that directory, not a guaranteed yield. Missing the minimum raises an error. Continue with the next seed range without changing rejection criteria. Concurrent runs finish all in-flight episodes and may slightly exceed the target. Before every resume, fully recheck existing episodes. Stop starting new episodes when free disk space falls below 5 GiB. At hundreds of thousands of steps, shard by disjoint seed ranges and separate output roots. Verify and transfer each shard independently to avoid rescanning the entire history. For example, at 10,000 steps per shard, 30 shards total at least 300,000 steps. This is capacity planning, not a measured speed or resource commitment.
