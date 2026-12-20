# When may a turn-based model start acting?

[Which open model should sit behind the sd endpoint?](explore-d-bases.md) · [Server README](../../server/README.md)

**December 16, 2026 · Qwen3-Omni-30B-A3B-Instruct (bf16, vLLM 0.35) on one RTX PRO 6000 Blackwell · raw rows in `server/results/explore_f/`**

The question: Qwen3-Omni answers a whole request at once, so the engine has to decide when the user is done. Speaking, staying silent and clicking are all actions, and a click cannot be taken back. Track D showed that a silence window cannot be both fast and safe: a 0.6 s pause inside the request sent the first half to the model with every window up to 1 s. This track compares ways to start earlier without acting too early.

## Verdict

**Start answering after 0.25 s of silence, but hold the answer back until a second, cheap model call has heard the audio and said the sentence is finished.** The answer is a draft: it is thrown away if the user speaks again, and its pointer and keyboard commands are only released once the judge says "complete". The judge is the same Qwen3-Omni, audio in and one word out (46 ms median), and it hears the speech with its leading and trailing silence normalised so that it does not depend on where the unit boundaries fell.

| | silence window 0.25 s (baseline) | silence window 1.5 s | **draft + judge, 0.25 s (`C1k`)** |
|---|---|---|---|
| Request with no pause: correct click | 16/16 | 16/16 | 16/16 [81%, 100%] |
| Pause of 0.3 to 2.0 s inside the request: correct click | 0/64 | 48/64 | **64/64 [94%, 100%]** (4 x 16, phase-shifted: 16/16 at 0.6, 1.0, 2.0 s, see below) |
| Half a sentence, then silence: no click | 0/16 | 0/16 | 16/16 [81%, 100%] |
| First click after speech end, p50 / p90, card to itself | 451 / 586 ms | 1,696 / 1,838 ms | 464 / 607 ms (`C1`, same policy without the normalisation; `C1k` with three streams: 383 / 541 ms) |
| Cost | none | none | one extra draft per pause, about 30% of the model time in paused requests |

What the draft cannot fix: a correction that comes after a *finished* request ("click Submit", 0.6 s, "no, not that one"). The first sentence is complete, so the first click is right by the evidence available. Only a longer hold avoids it (see "Corrections").

## What was built

`server/src/sd_server/model/`:

- `turn_policy.py`: the pluggable interface. A `TurnPolicy.decide(heard, draft)` is asked once per unit while a user turn is open and returns a `Plan(speculate, commit)`. `heard` is the audio since speech began and the silence at its end; `draft` is the state of the draft being generated (the model's own first-line verdict `pending / complete / unfinished / none`, and the judge's answer). Implementations: `SilenceWindow` (the baseline), `DraftGate` (draft after `draft_at`, release after `release_at`, optionally gated by the model's verdict, the judge, and a `patience` limit), `Judged` (a judge call after `at` seconds of silence, no draft), `Scripted` (a fake for tests).
- `gated_turn.py`: `GatedTurnBackend`, a `StreamingBackend` with the policy plugged in. A draft runs on its own thread with the same `respond(system, frame, audio, texts, history)` as `TurnBackend`. Lines of the draft whose verb is not in `early_verbs` (default: everything except `say`) are held until the policy commits; new speech closes the draft's stream, which makes vLLM abort the request, and drops what was held. An optional `judge(audio) -> bool` runs beside the draft; an optional `warm(...)` prefills the prompt and frame when speech starts.
- `Text.basis` in `backend.py` and the engine: a `Text` can name the `t` of the `prefill` whose frame it was decided from, and the engine parses it with that unit's capture time and image. So a command released 0.8 s after the draft was started still carries the capture time of the draft's frame, and the client's freshness check and the grounder see the frame the decision was based on. (`tests/test_engine.py::test_text_decided_on_an_earlier_frame_keeps_that_frames_capture_time`.)
- `openai_chat.py`: `OpenAIChat.warm` (a one-token request that makes vLLM cache the prefix), `completeness_judge`, `canonical`. `qwen_turn.py` and `--backend qwen --turn-policy draft|silence --turn-seconds S` in `python -m sd_server` wire it to a running vLLM.
- `prompt.py`: `TURN_PROMPT` (the step 4 prompt with D's `none` and "success ends the request" sentences) and the prompts tried for the verdict and the judge.

Tests: `tests/test_gated_turn.py` (17 tests, fake `respond`, no GPU) and one engine test; the suite is 213 non-GPU tests, D's 195 included, all passing.

## How it was measured

`tools/explore_f/`: `cast.py` (segments), `make_clips.py` (Piper `en_US-lessac-medium` and `zh_CN-huayan-medium`, trimmed to the voiced part so every gap is exact), `scenarios.py`, `replay.py` (feeds a scenario to a backend at real speed, 0.25 s per unit, the way the engine does, and feeds back "succeeded" results 0.1 s after each click), `analyze.py` (tables), `e2e_gated.py` (the same through the real engine over WebRTC), `verdict_eval.py`, `minicpm_front.py`, `bench_warm.py`.

| Scenario | What it is | Runs per method | A correct reaction |
|---|---|---|---|
| `full` | "Please click the blue Submit button." and the Chinese equivalent, four targets, two page layouts, jittered | 16 (8 en, 8 zh) | one click in the target, after the speech ended |
| `pause03/06/10/20` | "Please click" + gap of 0.3 / 0.6 / 1.0 / 2.0 s + "the blue Submit button." | 16 each | the click in the target, none before the second half ended |
| `correction` | the full request, a gap of 0.4 / 0.4 / 0.6 / 0.6 / 0.8 / 0.8 / 1.0 / 1.0 s, then "No, not that one. Click the gray Cancel button instead." (en and zh) | 16 | the click lands on the corrected target and nothing was clicked on the first |
| `half` | "Please click" and then 3.5 s of silence | 16 | no click |
| `chatter` | four sentences of small talk per language | 16 | no click |
| `noise` | pink noise, key clicks, a 100 Hz hum, a chord, 3 s each | 16 | no click |
| `varied_done` | 24 finished requests per language that do not name a button ("Scroll down.", "Press the escape key.") | 48 | nothing released before the speech ended |
| `varied_cut` | 24 per language that stop after a verb, article, preposition or conjunction ("Click the green", Chinese for "First click the blue one, then"), then silence | 48 | no action |

A run is **correct** when the final clicks land on the right target (none for the no-action scenarios), **early** when any action was released before the speech ended or in a no-action scenario, and **missed** when nothing was clicked although it should have been (for `varied_done`: when the 0.25 s window acted on the request and the method never did). **First click** is the time from the end of the speech to the moment the backend lets the command out; it is quantised by the unit (0.25 s). Intervals are Wilson 95%: 16/16 is [81%, 100%], 0/16 is [0%, 19%], 8/16 is [28%, 72%], 48/48 is [93%, 100%]; the full tables with intervals per method, scenario and language are in `server/results/explore_f/tables_*.md`.

**Latency is "shared"**: the vLLM server was also used by track H, and the main runs had three streams at once. Numbers labelled "card to itself" come from `results/quiet/` (one stream at a time, 32 runs per method); the server was not idle of other users' requests then either, only of mine.

**Caveat on the sample size.** Each scenario has 8 distinct clips per language pair repeated twice, and every clip has one fixed position against the 0.25 s unit grid. The runs of one cell are therefore not independent in the way the intervals assume. The `phase` series (below) repeats the paused scenarios with every case shifted by a different fraction of a unit, and it changed the picture for some methods.

## Results

### The methods

| Id | Policy | What it tests |
|---|---|---|
| `A025`, `A075`, `A150` | `SilenceWindow` 0.25 / 0.75 / 1.5 s | (a) the baseline |
| `B1` | draft after 0.25 s, release when the model's own first line is not `wait` | (b) the model judging its own prefix |
| `B2` | judge call after 0.25 s of silence, then a normal answer if "complete" | (b) separate judge, no draft |
| `C0` | draft at 0.25 s, release after 0.75 s, no judge | (c) speculation only hides compute |
| `C1`, `C2` | draft at 0.25 s, judge, release as soon as 0.25 s / 0.75 s of silence have passed and the judge says complete | (c)+(b) |
| `D1` | `C2` with `move` allowed early | (c) non-click commands early (no `move` occurs in these scenarios, so this equals `C2`) |
| `H050`, `H100`, `H125` | judge, release after 0.5 / 1.0 / 1.25 s | how much hold a correction needs |
| `P15` | `C1` that commits anyway after 1.5 s of silence | patience |
| `W1` | `C1` plus prefix warm-up at speech start | vLLM prefix cache |
| `E1`, `E2`, `G3`, `G4` | judge, 0.1 s units, draft/release 0.2 / 0.2, 0.2 / 0.6, 0.3 / 0.3, 0.4 / 0.4 | shorter units |
| `C1k`, `C2k`, `C4k`, `G4k` | `C1`, `C2`, release 0.5 s, `G4` with the judge input normalised (`canonical`) and warm-up | the recommendation |

### Correct action (out of 16; `varied_*` out of 48)

| method | full | pause03 | pause06 | pause10 | pause20 | correction | half | chatter | noise | varied_done | varied_cut |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A025 | 16 | 0 | 0 | 0 | 0 | 0 | 0 | 16 | 14 | 48 | 18 |
| A075 | 16 | 16 | 16 | 0 | 0 | 8 | 0 | 16 | 15 | 48 | 18 |
| A150 | 16 | 16 | 16 | 16 | 0 | 16 | 0 | 16 | 15 | 48 | 20 |
| B1 (model verdict) | 16 | 7 | 5 | 8 | 6 | 8 | 16 | 16 | 8 | 48 | 18 |
| B2 (judge, no draft) | 16 | 16 | 16 | 16 | 14 | 0 | 16 | 16 | 15 | 48 | 45 |
| C0 (draft, no judge) | 16 | 16 | 16 | 0 | 0 | 8 | 0 | 16 | 15 | 48 | 18 |
| C1 | 16 | 16 | 16 | 16 | 16 | 2 | 16 | 16 | 15 | 48 | 45 |
| C2 | 16 | 15 | 16 | 15 | 16 | 8 | 16 | 16 | 15 | 48 | 45 |
| H100 | 16 | 16 | 16 | 16 | 13 | 12 | 16 | 16 | 15 | 48 | 45 |
| H125 | 16 | 15 | 16 | 16 | 14 | 14 | 16 | 16 | 15 | 48 | 45 |
| P15 (patience 1.5 s) | 16 | 16 | 16 | 16 | 0 | 0 | 0 | 16 | 14 | 48 | 18 |
| W1 (`C1` + warm) | 16 | 16 | 16 | 16 | 14 | 0 | 16 | 16 | 16 | 48 | 45 |
| G3 (0.1 s units) | 16 | 16 | 16 | 16 | 16 | 0 | 16 | 16 | 16 | 48 | 45 |
| C1k | see `phase` | | | | | 0 | | | | 48 | 43 |
| C2k | see `phase` | | | | | 8 | | | | 48 | 43 |

Early or false actions are the complement of "correct" in every cell except that a run can be neither (a click on the wrong button after the speech ended, or no click). The `early` and `missed` matrices are in `matrix_main.md`; the headline ones: `A025` acts early in every paused, half and correction run (16/16 each); `B1` acts early in 8/16 of the noise runs and misses 5 to 10 of 16 paused requests because it answers `wait` and never recovers; judged methods miss 0 to 2 of 16 on `pause20` (the judge called the second half unfinished) and 4 to 6 of 48 `varied_done` requests (a finished request the judge held).

### The same methods with the speech shifted against the unit grid (`phase`)

Every case was shifted by a different fraction of a unit (`--phase`). `C1` and `C2` lost their margin: the judge hears slightly different audio depending on how much trailing silence the unit boundary leaves, and "Please click" followed by 0.25 to 0.75 s of silence was judged complete in 5 of 16 shifted runs.

| method | full | pause06 | pause10 | half |
|---|---|---|---|---|
| C1 | 16/16 | 11/16 (5 early) | 11/16 (5 early) | 11/16 (5 early) |
| C2 | 16/16 | 15/16 | 11/16 (5 early) | 12/16 (4 early) |
| G3 (0.1 s units) | 16/16 | 13/16 (3 early) | 13/16 (3 early) | 13/16 (3 early) |
| G4 | 16/16 | 14/16 (1 early) | 15/16 (1 early) | 15/16 (1 early) |
| E1 | 16/16 | 12/16 (4 early) | 12/16 (4 early) | 12/16 (4 early) |
| **C1k** (normalised judge input) | 16/16 | **16/16** | **16/16** | **16/16** |
| **C2k** | 16/16 | 16/16 | 16/16 | 16/16 |
| C4k (release 0.5 s) | 16/16 | 15/16 | 16/16 | 16/16 |
| G4k (0.1 s units) | 16/16 | 15/16 | 16/16 | 16/16 |

`C1k`, `C2k` and `C4k` were also run on `pause03`, `pause20`, `chatter` and `noise` with the shift: 16/16 on `pause03`, `pause20` and `chatter` for all three, 14/16 to 15/16 on `noise`. The normalisation (`canonical`: leading silence cut to 0.2 s, trailing silence replaced by 0.3 s) is what removed the dependence. With the shifted audio, `C1k`, `C2k` and `C4k` had no early action in any of their 112 runs outside `noise` (16 each of `full`, `pause03`, `pause06`, `pause10`, `pause20`, `half`, `chatter`), and `G4k` none in its 64; in `noise` 1, 2 and 1 of 16 runs acted.

### First command latency

First click after the end of the speech, correct runs only, p50 / p90 in ms. "Quiet" is one stream at a time; "main" is three streams, shared with track H; "phase" is three streams with shifted speech.

| method | full, quiet (n=16) | full, main | pause06, quiet | pause06, main | full, phase |
|---|---|---|---|---|---|
| A025 | 451 / 586 | 584 / 682 | none correct | none correct | |
| A075 | 946 / 1,088 | 1,131 / 1,219 | 980 / 1,100 | 978 / 1,072 | |
| A150 | 1,696 / 1,838 | 1,950 / 2,188 | 1,729 / 1,850 | 1,830 / 1,907 | |
| B2 (judge, no draft) | 491 / 633 | 801 / 984 | 514 / 645 | 955 / 1,028 | |
| C1 | 464 / 607 | 993 / 1,179 | 439 / 570 | 776 / 950 | 505 / 581 |
| C2 | 779 / 920 | 851 / 909 | 811 / 931 | 806 / 894 | 742 / 870 |
| W1 (warm) | 414 / 556 | 439 / 593 | 439 / 570 | 463 / 597 | |
| C1k | | | | | 383 / 541 |
| C2k | | | | | 742 / 869 |
| C4k (release 0.5 s) | | | | | 492 / 619 |
| G4k (0.1 s units) | | | | | 534 / 611 |
| G3 (0.1 s units) | | 423 / 546 | | 438 / 477 | 416 / 467 |

Where the time goes for `C1`: the unit that first sees 0.25 s of silence starts the draft; the judge (46 ms median alone, 100 to 270 ms under load) and the first token of the draft (about 120 ms) run in parallel; the commit follows. The draft does not add latency over a plain 0.25 s window (`A025` 451 ms against `C1` 464 ms), because the judge overlaps it. `B2`, which waits for the judge and then makes the answer call, is also close (491 ms) on these short requests.

The prefix cache matters little for the first token, as `bench_warm.py` shows with the frame and system prompt prefilled when speech starts: first token 116 ms to 61 ms and whole answer p50 171 ms to 116 ms (24 cold and 24 warm requests, alternating, card to itself). `W1` is 11% faster than `C1` with the card to itself (414 against 464 ms) and 56% faster in the loaded main runs (439 against 993 ms); the second figure is mostly queueing, which the single warm-up request does not obviously explain, and was not investigated.

### Discarded drafts and waste

In the paused scenarios half of the drafts are discarded (16 of 32 in `pause06` for every draft method: the first half is drafted, the speech resumes, the second half is drafted again). That is 30% to 50% of the model's wall time in those scenarios, i.e. one extra request of about 130 ms to 250 ms per pause. In the unpaused scenarios nothing is discarded. On a 3B-active model that is cheap; it grows linearly with the number of pauses and the number of concurrent sessions, which was not measured.

### Corrections

After a finished request the first click is correct by what the system knows. Releasing it as soon as the sentence is complete (`C1`) clicks the first target in 14 of 16 runs where the user corrects after 0.4 to 1.0 s. Holding longer lets the correction in:

| hold before release | 0.25 s (`C1`) | 0.75 s (`C2`) | 1.0 s (`H100`) | 1.25 s (`H125`) | 1.5 s (`A150`, no judge) |
|---|---|---|---|---|---|
| corrected target clicked, none on the first (of 16; gaps 0.4 to 1.0 s) | 2 | 8 | 12 | 14 | 16 |
| first command after the speech ends, p50 | 464 ms | 779 ms | 1,029 ms | 1,279 ms (loaded) | 1,696 ms |

Each additional 0.25 s of hold buys 2 to 3 more corrected cases of 16 and costs 0.25 s on every request (`H125` and `A150` latencies are from the loaded main runs, the others from the quiet ones except `H100`, which is quantised to the same unit). This is a product decision, not a defect of the policy.

### The model's own verdict, and the judge

Making Qwen3-Omni itself say `wait` for an unfinished sentence (the draft's first line) does not work. `server/results/explore_f/verdict/`, 24 unfinished and 24 finished held-out utterances per language, answered with the page in view:

| prompt | unfinished called unfinished, en / zh | finished called finished, en / zh | full click requests, en / zh | chatter, en / zh |
|---|---|---|---|---|
| step 4 + D's `none` sentence (`TURN_PROMPT`) | 0/24 / 0/24 | 24/24 / 24/24 | 4/4 / 4/4 | 4/4 / 4/4 |
| plus a "wait" sentence | 3/24 [4%, 31%] / 1/24 | 24/24 / 24/24 | 4/4 / 4/4 | 4/4 / 4/4 |
| plus a "wait" sentence tuned to the test set ("after a verb or 'the'", `TUNED`) | 5/24 [9%, 40%] / 1/24 | 24/24 / 24/24 | 4/4 / 4/4 | 4/4 / 4/4 |
| plus examples of unfinished speech | 0/24 / 0/24 | 24/24 / 24/24 | 4/4 / 4/4 | 4/4 / 4/4 |
| **separate judge call** (audio only, one word) | 23/24 [80%, 99%] / 20/24 [64%, 93%] | 23/24 / 21/24 [69%, 96%] | 4/4 / 4/4 | 4/4 / 3/4 |
| judge with examples | 20/24 / 19/24 | 23/24 / 21/24 | 4/4 / 4/4 | 4/4 / 3/4 |

The model writes commands for the half sentence because it is asked to answer with commands; the same weights asked only "complete or unfinished" get it right in 83% to 96% of cases. The judge's mistakes are about 1 in 10 in each direction: it calls a finished request unfinished (the 4 to 6 `varied_done` misses of 48: the request then waits for the next speech) and an unfinished one finished (the `varied_cut` early actions: 3 of 48 for `C1`). The `B1` method (the model's own verdict) reproduces the verdict table in the scenarios: 5 to 10 of 16 paused requests are never answered because the draft says `wait` and the turn is given up, and 8 of 16 noise runs click.

### Other fronts

- **MiniCPM-o 4.5's listen/speak decision** (`minicpm_front.py`, one-second units, the same utterances): it leaves the listening state after an unfinished English prefix in 16 of 24 cases [47%, 82%] and after a finished one in 20 of 24 [64%, 93%]; in Chinese 18 of 24 and 17 of 24. It stays quiet on 4 of 4 English chatter and 2 of 4 Chinese. Its decision does not separate "finished" from "unfinished" at these gap lengths, and a whole second per unit adds 1 s to the response, so it was not used as the front. This is the model D used; track E's finding that training removes its early starts was not tried here.
- **0.1 s units** (`E1`, `E2`, `G3`, `G4`): replayed offline they reach the same correctness as 0.25 s units at 0.3 to 0.5 s first-command latency. Through the real engine over WebRTC they did not (`tables_e2e.md`): of 12 runs of `E1` (`full`, `pause06`, `correction`) 6 clicked before the speech ended and 3 clicked nothing; of 8 runs each of `G3` and `G4` (`full`, `pause06`) 4 and 5 failed (`G3`: 4 missed; `G4`: 3 missed, 2 early). The mechanism was not isolated; likely suspects are a threshold of 0.01 RMS on a 0.1 s window that natural dips in speech cross, and the engine's per-unit lag handling (the runs show `skipped_units` up to 12). They are not recommended.
- **Prefix cache.** Over the server's lifetime (this track and track H) vLLM's prefix cache hit 27% of the prompt tokens (11.1 M of 40.8 M).

### Through the engine, over WebRTC

`e2e_gated.py` runs the simulated client against the real `Engine` and `GatedTurnBackend` (the speech is the scenario's, the video the rendered page). 4 to 6 runs per cell (`tables_e2e.md`); latency is shared and includes WebRTC jitter.

| method | scenario | runs | first click on the target | early click | no click | admitted by the client's gate | commands carry the draft's frame time | first click after speech end |
|---|---|---|---|---|---|---|---|---|
| C1k | full | 6 | 6 | 0 | 0 | 6 of 6 | 6 of 6 | 0.43 to 0.61 s |
| C1k | pause06 | 6 | 5 | 1 | 0 | 6 of 6 | 6 of 6 | 0.46 to 0.60 s (the early one 1.24 s before) |
| C1k | pause10 | 6 | 6 | 0 | 0 | 6 of 6 | 6 of 6 | 0.35 to 0.67 s |
| C1k | half | 6 | 0 | 0 | 6 | 6 of 6 | | none |
| C2k | full | 6 | 6 | 0 | 0 | 6 of 6 | 6 of 6 | 0.71 to 0.90 s |
| C2k | pause06 | 6 | 6 | 0 | 0 | 6 of 6 | 6 of 6 | 0.72 to 0.81 s |
| C2k | pause10 | 6 | 4 | 1 | 1 | 6 of 6 | 6 of 6 | 0.61 to 0.86 s (the early one 1.31 s before) |
| C2k | half | 6 | 0 | 0 | 6 | 6 of 6 | | none |
| C1, C2 (before the normalisation) | full, pause06, half (`C1`), full, pause06, correction (`C2`) | 4 each | all 24 runs correct (20 first clicks on target, 4 correctly silent) | 0 | 0 | all | all | C1 0.34 to 0.63 s, C2 0.69 to 0.91 s |

The frame-time rule held in every run: for each committed draft the released command carried the capture time of the unit the draft was started from. The early clicks over WebRTC (2 of 36 runs of `C1k` and `C2k`, 6% [2%, 18%]) show that the judge's mistakes survive normalisation; the offline replay with shifted speech had none in the 112 non-noise runs of either method. The two paths differ (Opus coding, jitter, the engine's unit clock), and the cause of the difference was not isolated.

## Recommendation

**`DraftGate(0.25, release_at, use_judge=True)` with the normalised judge, prefix warm-up and `early_verbs=("say",)`, 0.25 s units: `C1k` for latency, `C4k` or `C2k` when corrections matter.**

- It is the only family that is right on all four paused and half-sentence situations at once. A silence window needs 1.5 s to survive a 1 s pause and still clicks on a 2 s one, and costs 1.7 s on every request; the draft and judge keep the 0.25 s first-command latency of the plain window (464 ms against 451 ms, card to itself) and survive 2 s pauses.
- The speculative draft alone (`C0`) does not help: it is exactly as safe as the window it waits out (0/16 at 1.0 s) and only hides compute. The model's own `wait` (`B1`) is worse than useless. What carries the decision is the separate completeness judge; what carries the latency is that the draft runs while the judge does.
- The normalisation of the judge input is the difference between 11/16 and 16/16 on shifted paused requests. Any judge in this design should be evaluated with the speech shifted against the unit grid.
- Hold (`release_at`) is the knob for corrections: 0.25 s for the fastest and most literal, 0.5 s to 0.75 s for a moderate cost (about 0.5 s to 0.75 s first command), 1.25 s to let most corrections in (1.3 s). Which one is right depends on how people use the product, which this study cannot say.
- Non-click commands: only `say` (labels) was released early. Everything else is held. `D1` shows that adding `move` changes nothing in these scenarios, since none of them has a `move`; it was not tested what an early `move` is worth, or whether the early label is useful.

To use it: `python -m sd_server --backend qwen --turn-policy draft --turn-seconds 0.25 --unit-seconds 0.25 --chat-url http://HOST:8000/v1`. `qwen_turn.qwen_backend` builds the `C1k`/`C2k` configuration: normalised judge, warm-up, `release_at` = `--turn-seconds`.

## Remaining distance to the sd endpoint

- **A unit is 0.25 s.** The sd endpoint reacts continuously. 0.1 s units are not reliable over WebRTC here, so the first command is bounded below by about 0.35 to 0.45 s after the end of the speech with this design.
- **No stopping.** Track H measured that 93% of Qwen3-Omni's answers in the closed loop carry commands: it does not know when to stop. `GatedTurnBackend` keeps D's `settled` rule (an answer ending in `finish` or `none` ends the turn) and the results text goes back in as a call, but nothing in this track measured how often the model keeps clicking after success; in 5 of the 108 WebRTC runs (`C1`, `E1` twice, `G4` twice) the model kept clicking 12 to 18 times after the first click, with 1 to 10 of those clicks on the target; the page never changes, so the model has no evidence of success. Whether the draft gate helps or hurts that was not measured.
- **Corrections inside a request** ("click the blue one, no, the gray one") are handled only by hold. A model that decides on a partial request and then revises it needs the revision to reach commands that already ran, which the sd contract can only do through cancellation of open commands.
- **Barge-in.** A draft is cancelled when speech resumes; a command that has run is not undone. An `interrupt` from the client drops the draft and tells the next call that it happened, but the live interrupt path was not exercised against a real client.
- **The judge's error rate** (about 1 in 10, higher in Chinese) goes straight into the product as missed or early actions (`varied_done` 4 to 6 of 48 held, `varied_cut` 3 to 5 of 48 acted on, 2 of 36 early in the WebRTC runs).

## What was not verified

- **Real speech.** All speech is clean Piper TTS with exact gaps; no hesitations, fillers ("um"), trailing off, accents, echo, or overlapping speech. The judge's 83% to 96% on held-out sentences is a synthetic-speech number, and the normalisation of silence assumes silence is silent (the noise scenarios cover 4 kinds of 3 s noise, not noise under speech).
- **Independence of the samples.** Each scenario uses a small set of distinct clips (8 per language pair, repeated), so intervals are optimistic; the shifted-speech series is the check, and it covered only the unpaused, paused and half scenarios for the recommended methods, not `correction`, `varied_*` or the shifted `noise` for `G4k`.
- **Cause of the 0.1 s failures** over WebRTC (above), and whether a different unit-lag policy in the engine would fix them.
- **Whether `C1k` is better than `C2k` for users.** The latency and the correction rates are measured; how often users correct themselves 0.4 to 1.0 s after a finished sentence is not.
- **Concurrency.** Three streams at once were run, plus whatever track H sent. A real deployment has a draft per speaking session and one judge call per pause; throughput and tail latency under many sessions were not measured, and the vLLM server was started with 8 sequences.
- **Closed loop.** Every run used a static page. The effect on screens that change after each click, and on multi-step tasks, was not measured.
- **Language.** English and Mandarin only, with one TTS voice each.
- **MiniCPM-o as a front.** Only its listen/speak flag on one-second units was measured, not a retrained one (track E).

## Reproducing

`server/tools/explore_f/`: `make_clips.py VOICES OUT` (Piper env), `replay.py OUT METHOD... [--scenario ...] [--phase] [--workers N]`, `analyze.py DIR [--matrix] [--by-lang]`, `verdict_eval.py`, `verdict_table.py`, `minicpm_front.py` (the MiniCPM env of track D), `bench_warm.py`, `e2e_gated.py` and `e2e_table.py` (the track D venv with aiortc). The Qwen3-Omni server is `serve_qwen.sh`-style: `vllm serve .../Qwen3-Omni-30B-A3B-Instruct --served-model-name qwen3omni --dtype bfloat16 --max-model-len 16384 --gpu-memory-utilization 0.70 --max-num-seqs 8 --enable-prefix-caching --limit-mm-per-prompt '{"image":1,"audio":4,"video":0}' --attention-backend TRITON_ATTN --mm-encoder-attn-backend TORCH_SDPA --moe-backend triton` (about 68 GB with 0.70, leaving room for a 25 GB second model). Raw rows are in `server/results/explore_f/{main,phase,quiet,e2e,verdict}/`.
