# Why the low-overhead configuration hurt full-duplex behavior and how it was fixed

[First evaluation](eval1.md) · [Reaction speed test](bench-s1.md) · [Full-duplex behavior tests](bench-s3.md) · [Cascade backend](route-b-cascade.md) · [Correction design](x3-correction.md)

The low-overhead configuration shortens the engine unit (0.25→0.1 seconds), the xdotool delay after a click (40→0 ms), and the wait between execution and reporting the result (the "report delay" below, 0.1→0.03 seconds). In the first evaluation it made the old default faster on S1, but all three groups got worse on the three closed-loop full-duplex items (interruption, stopping on completion, rapid screen changes). Episodes with no commands rose from 3–5/45 to 18–19/45 in the two cascade groups. The cascade + Qwen3.8 actually got slower on S1 (median 745 ms).

The raw data here come from `<workspace>/eval1/remote/res/` in the first evaluation (code `0bc110c`, options from `54f01d3` for the low-overhead closed-loop items, exclusive use of the GPU). Local reproduction used this branch on a 16-core machine without a GPU, shared with other sessions (load 20–25). The analysis scripts are outside the repository in `<workspace>/x3/scripts/`.

## 1. Findings

1. **The main cause was audio loss in the engine. The loss rate scaled with unit length, and the default configuration also lost audio.** Each engine unit read audio from the time window `[unit end − unit length, unit end]`. But audio reached the server about 70 ms after capture (aiortc's audio jitter buffer collects 4 packets of 20 ms each before releasing the first). When the unit read the audio, the last ~70 ms had not arrived. The next unit started reading from the end of the previous one, so those 70 ms were lost for good. The engine padded the start with zeros to make up the missing length. Local measurements: with 0.25-second units, median leading zero padding was 74 ms per unit, **losing 29% of speech**; with 0.1-second units, padding was 67 ms, **losing 66%**.
   - Cascade: the recognizer received fragmented speech. Exact whole-utterance matches (the final transcript matched the original word for word) fell from 31/45 and 32/45 at default settings to 11/45 and 12/44 at low overhead. Every episode with no commands had a recognition error (examples: "Undo that." → "Do that.", "Click Stay signed in." → "Excited.", and, originally in Chinese, "Please turn on dark mode." → "Please turn on letter mode.").
   - Old default (Qwen3-Omni listening directly to audio): the audio judge heard fragmented speech. Episodes judged "unfinished" rose from 6/45 to 34/45, leaving only the 2.5-second fallback to release output. Median first-command latency went from 0.41 seconds to 2.33 seconds, causing failures on rapid screen changes and interruptions.
   - **The 29% loss at default settings could also help explain the roughly 73% whole-utterance recognition accuracy in the first evaluation** (e.g., "Add"→"At" and "Undo"→"And do" occurred at default settings too). Accuracy could rise substantially after the fix, pending a GPU rerun. This mechanism also fits the explore-f observation that 0.1-second units were unreliable over WebRTC for unknown reasons (inference, not rerun).
2. **A 0.03-second report delay let the next step see a stale screen. This is why the cascade + Qwen3.8 got slower on S1.** After the execution result came back, the next unit often used a frame captured before the click or before the page had repainted after the click. Working from the stale screen, the model clicked the same dot again (already gone, so scored as a miss or a late click), taking two steps per target. For the cascade + Qwen3.8, one step took about 372 ms and two took about 745–785 ms, matching its low-overhead median. This happened half as often in the run with 0.1-second units where recognition was a little slower (median 424).
3. **Not the cause:** silence confirmation splitting speech mid-utterance ("treating the utterance as finished before recognition produced any text"). The number of split episodes was the same at default and low-overhead settings (3/45 for the cascade + Qwen3.8 in both, 0/45 for the cascade + Omni in both). Nor was the 0 post-click xdotool delay a cause on its own. It only shortens execution. Its effect on whether the next frame is fresh combines with that of the report delay; there is no separate evidence for it.
4. **Fixes (both in the engine):** each unit gives the backend all audio received since the previous unit, instead of slicing by time window. After an execution result comes back, wait for a frame captured after the result arrived before feeding the backend (wait at most `result_frame_wait`, default 0.3 seconds). Start a unit as soon as that frame arrives, without waiting for a unit boundary.
5. **With the fixes, low overhead was faster than the default on S1 with a local mock model** (clicking a red dot in a screenshot, fixed step duration). At 0.215 seconds per step, mean / median were 382 / 326 ms (default 457 / 457, low overhead before the fixes 550 / 586). At 0.372 seconds per step they were 458 / 454 (default 583 / 578, before the fixes 496 / 499). The three closed-loop items need a GPU rerun (commands in Section 5). Once recognition and judging recover, the expectation is that they will be no worse than the default. On a very busy machine, a 0.03-second report delay does not allow enough time for the page to repaint; see Section 4.

## 2. Evidence

### 2.1 Audio loss (reproduced locally, no GPU needed)

`<workspace>/x3/scripts/audio_loss.py`: add a backend that only records audio on the server. Use the repository's `SimClient` as the client (same-machine WebRTC, Opus), send a continuous 440 Hz sine wave for 6 seconds, and inspect the audio in each unit:

| Unit | Units | Leading zero padding per unit (median / p10 / p90, ms) | Speech lost | Median unit RMS (intact sine wave 0.212) |
| --- | --- | --- | --- | --- |
| 0.25 s (old engine) | 15 | 74 / 64 / 76 | 29% | 0.178 |
| 0.1 s (old engine) | 50 | 67 / 64 / 68 | 66% | 0.121 |

The lower root mean square (RMS) per unit makes the speech detector (RMS ≥ 0.01) more likely to classify quiet speech as silence. The same measurement on the new engine showed no zero padding (covered by the tests below).

### 2.2 Recognition and judging (first evaluation logs, 45 closed-loop episodes per group, same tasks)

`<workspace>/x3/scripts/aggregate.py`:

| Group | Successes | No commands | Last transcript before end of speech matched the original | Recognition steps committed before the request ended | Median silence confirmation (end of speech to start of drafting) | Episodes with a draft judged "unfinished" | Median time to first command |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Cascade + Qwen3.8, default | 35 | 3 | 31/45 | 3/45 | 0.251 s | - | 0.55 s |
| Cascade + Qwen3.8, low overhead | 23 | 19 | 11/45 | 3/45 | 0.302 s | - | 0.59 s |
| Cascade + Omni, default | 30 | 5 | 32/45 | 0/45 | 0.252 s | - | 0.45 s |
| Cascade + Omni, low overhead | 16 | 18 | 12/44 | 0/44 | 0.302 s | - | 0.45 s |
| Old default, default settings | 33 | 2 | - | - | - | 6/45 | 0.41 s |
| Old default, low overhead | 22 | 3 | - | - | - | 34/45 | 2.33 s |

- Inspecting the transcripts of all 19 and 18 episodes without commands in the two cascade groups showed wrong words or partial utterances in every case (`timeline.py` output, e.g., "Add the headphones, the keyboard, the mouse, the webcam and the speaker to the cart." → "At the headphones." and "They'll speak the card."; "Please click the Send button." → "Please click the search button."; originally in Chinese, "Undo the last action." → "As luck would have it, the escape just now.").
- The two configurations had the same number of commits before the request ended, so shorter units did not trigger silence confirmation earlier. The long request in the interruption task pauses for about 0.3 seconds at a comma. Both configurations (including the default) split it there. That is a separate issue unrelated to low overhead.
- Silence confirmation went from 0.25 to 0.30 seconds: with 0.1-second units it takes 3 silent units to reach 0.25 seconds (0.2 is not enough). Low overhead is actually 50 ms later. Left unchanged (see Section 4).

### 2.3 Stale screens (first evaluation S1 logs)

`<workspace>/x3/scripts/s1_stats.py`: how long after the previous click completed was the frame used for the next decision captured?

| Group, run | Median reaction time (ms) | Next frame captured within 50 ms of click | Clicked the same point as before |
| --- | --- | --- | --- |
| Cascade + Qwen3.8, low overhead, run 1 | 744 | 62/88 | 62 |
| Cascade + Qwen3.8, low overhead, run 2 | 424 | 39/107 | 43 |
| Cascade + Qwen3.8, low overhead, run 3 | 764 | 64/87 | 69 |
| Cascade + Qwen3.8, default, three runs | 489–498 | 0/112, 0/113, 0/108 | 26, 11, 2 |
| Old default, low overhead, three runs | 289–296 | 71/154, 12/190, 13/189 | 83, 29, 29 |

Across nine runs in six groups, we bucketed all pairs of consecutive clicks by the time from click completion to frame capture. For frames captured within 20 ms, 40%–55% of decisions were to click the same point again. For frames captured after 20 ms, only 5%–15% were repeats (baseline: retrying misses). So on this GPU machine, page repaint plus screenshot took about 20 ms. Frames captured after a 0.03-second report delay were generally fresh. The old engine did not wait for a fresh frame. At the unit boundary it simply used the latest frame on hand, usually captured before the click.

④ Stopping on completion: for the extra commands from the old default at low overhead, the decision frames were captured 27–107 ms after completion (231–289 ms at default settings). With the cascade + Omni at low overhead, extra commands in 3/11 episodes were based on frames captured before completion. Small sample, directional only.

## 3. Fixes

`server/src/sd_server/engine.py`:

- **Resume audio reads by sequence number.** The engine remembers the last audio sequence number read by the previous unit. Each unit gives the backend all samples received since that point (the first unit takes the most recent unit's worth). Concatenating the units covers each sample exactly once. Length fluctuates around one unit with packet arrival times (±20 ms packets), with no more zero padding. Cost: the audio each unit sees lags the unit's end time by about 70 ms, so end-of-speech detection is correspondingly later. Previously the 70 ms that had not arrived yet were counted as silence, which was itself wrong.
- **Wait for a fresh frame after an execution result.** When the session receives an execution result, the engine records its arrival time (converted to the client clock) and holds the result text until a frame captured after that time is available (the static-screen rule still applies). It waits at most `result_frame_wait` seconds (default 0.3, 0 for the old behavior). As soon as such a frame arrives, start a unit and time the next unit from there. Give the backend the result text and that frame together.

Options: `python -m sd_server --result-frame-wait S` (default 0 for the MiniCPM backend, which takes audio in whole-second chunks); closed-loop tools `closed_loop.worker/run --result-frame-wait S`; S1 harness `bench.s1 --result-frame-wait S`.

Tests (`server/tests/test_engine_timing.py`, all without a GPU): with 0.25- and 0.1-second units, concatenated audio has no gaps and its total length equals elapsed time (the old engine failed both cases, with maximum gaps of 1311 and 1277 samples); with 0.1-second units, the cascade runs recognition only once and receives the full 1.2 seconds of speech without gaps (old engine failed: a gap of 1319 samples); the frame used after a result arrives is captured after the result and a unit starts immediately; if the screen is static and no new frames arrive, the wait is at most 0.3 seconds; with a wait of 0, the engine feeds the backend at the next unit boundary as before. The test in `test_engine.py` that used to assert "exactly 4000 samples per unit" now allows one packet in either direction and disables the result wait (it tests unit cadence).

## 4. S1 with a local mock model (directional)

With no GPU, `<workspace>/x3/scripts/vision_fake.py` stood in for the model. This OpenAI-compatible mock service **actually inspects the screenshot in the request**. If it finds a red dot, it writes `click` at its center; otherwise it writes `wait 100`. Before answering, it sleeps for a fixed time to simulate one step (0.372 seconds for Qwen3.8, 0.215 seconds for Omni). Everything else was real: Chromium page, Xvfb, WebRTC video at 15 frames per second, engine, cascade backend (recognition and judging also used mock services) and xdotool. Each condition had 1 run of 30 seconds, alternating old code (`sd-server` branch) and new code. Machine load was 3–11 (shared with other sessions). Results: `<workspace>/x3/res/s1_quiet`; script: `s1_fake.sh`.

| Time per step | Configuration | Old code, mean / median (ms) | New code, mean / median | New code, audio fix only (`--result-frame-wait 0`) |
| --- | --- | --- | --- | --- |
| 0.372 s | Default (unit 0.25 s, click delay 40 ms, report delay 0.1 s) | 733 / 740 (41 targets) | 583 / 578 (51) | - |
| 0.372 s | Low overhead (unit 0.1 s, 0, 0.03 s) | 496 / 499 (60) | **458 / 454** (64), 4 repeat clicks on the same point | 643 / 505 (47), 19 repeat clicks on the same point |
| 0.215 s | Default | 505 / 492 (59) | 457 / 457 (65) | - |
| 0.215 s | Low overhead | 550 / 586 (54), 24 repeat clicks on the same point | **382 / 326** (77), 11 repeat clicks on the same point | 541 / 589 (55), next frame captured within 25 ms of click in 37/61 cases, 42 repeat clicks on the same point |

- **After the fixes, low overhead was faster than the default** at both step durations and faster than either configuration before the fixes. The default also gained 50–150 ms because a unit starts as soon as the result and a fresh frame arrive, instead of waiting for the 0.25-second unit boundary.
- With only the audio fix and no wait for a fresh frame, low overhead still produced many repeat clicks on stale screens (37/61 decisions used frames captured within 25 ms of the click) and slowed back down. **Waiting for a fresh frame is the part of the fix that addresses S1.**
- Under high machine load (20–25), repaint plus screenshot took over 60 ms. Even frames captured after a report delay of 0.03 seconds could be stale, and low overhead was slower than the default again (`<workspace>/x3/res/s1_matrix`, 2 paired runs: at 0.372 seconds per step, new code at low overhead 763 / 614, default 608 / 594). The problem disappeared when the report delay was raised to 0.08 seconds (376 / 375 at 0.215 seconds per step). In the first evaluation on the GPU machine, this threshold was about 20 ms, so 0.03 seconds may suffice, **pending GPU confirmation**. If not, raise the harness report delay to 0.05–0.08 seconds (a harness client parameter; post-click repaint time on the Mac client needs separate measurement).
- Each condition had only 1 run of 30 seconds (40–77 targets), on a machine shared with other sessions. The numbers are directional only.

**GPU expectations (inference, pending rerun):** on S1 at low overhead, the old default should have a median around 300 ms and a mean ≤ 400. The cascade + Qwen3.8 should take only one step per target, with a median around 450–500 and a mean around 460–520 (borderline for "mean ≤ 500," to be confirmed). The cascade + Omni should be around 330–400. On the three low-overhead S3 closed-loop items, once recognition recovers, episodes with no commands should return to the default level (3–5/45). The old default's judge should stop frequently misclassifying requests as unfinished and time to first command should return to about 0.4 seconds. Performance is therefore expected to be no worse than at default settings. Recognition accuracy and S2 at default settings may also improve (the same audio loss).

## 5. Verification requiring a GPU (ready-to-run command checklist)

On the GPU machine, use the code on this branch (`x3`) and start the services with the same setup and environment as the first evaluation (`remote/env.sh`), then run:

```
# S1: three groups × {default, low overhead}, 3 runs each; control: low overhead with --result-frame-wait 0 (audio fix only)
for G in A B C; do  # A: --driver qwen; B, C: --driver cascade --cascade "$CASC_B" / "$CASC_C"
  python -m bench.s1 $DRIVER --reps 3 --out res/x3/$G/s1      --clips $E/clips
  python -m bench.s1 $DRIVER --reps 3 --out res/x3/$G/s1_low  --clips $E/clips $LOW
  python -m bench.s1 $DRIVER --reps 3 --out res/x3/$G/s1_low0 --clips $E/clips $LOW --result-frame-wait 0 --cond low_nowait
done
# Is the report delay long enough? Add one condition for B only with --settle-seconds 0.06
python -m bench.s1 --driver cascade --cascade "$CASC_B" --reps 3 --out res/x3/B/s1_low_s60 --clips $E/clips --unit-seconds 0.1 --click-delay-ms 0 --settle-seconds 0.06

# Three S3 closed-loop items: three groups × {default, low overhead}, 3 repetitions per task
T=$(python -c "from bench.s3 import LOOP; print(','.join(t for i in ('interrupt','stop','fast') for t in LOOP[i]))")
python -m closed_loop.run --workers 3 --display-base 250 --cond s3_low --out res/x3/$G/s3_low/loop --clips $E/clips --tasks $T --reps 3 <backend arguments for each group> --turn-seconds 0.25 --turn-patience 2.5 $LOW
python -m closed_loop.run ... --out res/x3/$G/s3/loop ... (without $LOW)

# Optional: rerun S2 once for the cascade + Qwen3.8 at default settings (check if the audio fix improves recognition accuracy)
python -m closed_loop.run --workers 3 --cond s2_x3 --out res/x3/B/s2 --clips $E/clips --tasks s2 --reps 1 --backend cascade --cascade "$CASC_B" --turn-seconds 0.25 --turn-patience 2.5
```

`$LOW` = `--unit-seconds 0.1 --click-delay-ms 0 --settle-seconds 0.03`. Metrics to read:

- S1: mean, median and p90 from `python -m bench.s1_report DIR`; "next frame captured within 25 ms of click" and "clicked the same point again" from `python3 -I <workspace>/x3/scripts/s1_stats.py DIR/s1.jsonl` (both should be close to 0 with the new code). Target: low-overhead mean ≤ 500 ms, old default median near 300.
- S3: ③④⑥ from `python -m bench.s3 report res/x3/$G/s3_low`; "no commands," "last transcript matched the original," "draft judged unfinished" and "median time to first command" from `python3 -I <workspace>/x3/scripts/aggregate.py res/x3/$G/s3_low/loop res/x3/$G/s3/loop`. Target: low overhead no worse than the default, episodes with no commands back to ≤ 5/45.
- Estimated machine time: per group, six S1 runs × 1 minute + two S3 runs × about 8 minutes. About 1.5 hours for all three groups including service switches.

## 6. Work not done and open questions

- Silence confirmation with 0.1-second units takes 0.30 seconds (3 units), 50 ms later than with 0.25-second units. It could use the trailing silence within a unit (in 20 ms increments). Not implemented because it affects only the first command after speech ends, not the root cause here.
- The Mac client only sends frames when something changes. If the screen stays the same after a click, there is no fresh frame and the result will be held for the full 0.3 seconds. Neither the post-click report delay nor repaint time has been measured on the Mac client. The server converts the result arrival time to the sender's clock using the clock offset estimate from RTCP sender reports.
- The old default's 40/64 on its first run of ① in the first evaluation is unrelated (replay bypasses the engine). The cause is still unknown.
- The long request in the interruption task gets split into segments at commas under both configurations. That is a turn-taking issue and was not addressed here.
- The existing test `test_cascade_backend.py::test_every_stage_of_a_committed_step_is_stamped_in_order` was already flaky on the `sd-server` branch (3 failures in 8 local runs). It required "end" to be later than "release," but those timestamps are recorded on different threads with no ordering guarantee. A separate commit removed the comparison for that pair.
