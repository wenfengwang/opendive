# Route A: A full-duplex front end with a back-end executor — failed the gate

[Roadmap](sota-plan.md) · [Survey findings (combination two)](scout-2026-12-18.md) · [First evaluation](eval1.md) · [Route B: Cascade](route-b-cascade.md) · [Scoreboard](SCOREBOARD.md)

Date: 2026-12-18. The code is on branch `a1` (based on `7d93a85` from `sd-server`). Machine: lab-gpu-c (asia-east1-a, g4-standard-48, one 96 GB RTX PRO 6000 Blackwell). Only processes for this experiment ran on the GPU (see section seven for GPU conditions).

## 1. Findings

1. **The experiment failed the gate and stopped as specified. We did not build the full back end or run the S1/S2/S3 scoreboard evaluations. There is no Route A row on the scoreboard.** Across 193 offline cases, the candidate front end, Realtime-Venus-Omni 9B, handed off a task with the right meaning when it should and refrained when it should not in just **39/193 = 20% [15%, 26%]** of cases (Wilson 95% intervals throughout). An independent rerun with the wait window extended from 4 to 10 seconds scored **44/193 = 23% [17%, 29%]**. Both results fell far short of the 70% threshold.
2. **The main problem was that the front end did not hand off tasks.** It treated UI operations as things it could do itself, saying “I'll click Checkout.”, “OK, I'll delete the budget spreadsheet file.” (Chinese, English gloss), or even “Done.” without ever writing `<delegate>`. It made no handoff for 59 of the 90 S2 requests and 61 of the 64 mid-utterance pauses. The judge found that 25 of the 31 tasks it did hand off conveyed the right meaning.
3. **Even when it handed off a task, it did so too late.** It first said something like “OK, I'll…” (English gloss; 2 to 4 one-second units), then handed off the task. In S2, the median delay from the end of the user's speech to handoff was 4.4 seconds, p90 5.3 seconds (median 5.1, p90 7.6 seconds in the 10-second run). Only 5 of the 98 handoffs across both runs came within 2 seconds of the user finishing. Even the front end's first spoken response took a median of 1.3 seconds, p90 2.5 seconds. Route B took a median of 0.61 seconds from the end of speech to the first instruction reaching the client (first evaluation, different machine and experiment; compare orders of magnitude only). This front end's architecture makes it too slow for the dialog that closes after 1.1 seconds in the rapidly changing screen cases.
4. **Changing the prompt, decoding strategy, or front end did not solve the problem.** Three system prompts (long English, Chinese, short English) yielded handoff rates of 0–17%. The long English prompt made the model repeat requests verbatim without a single handoff. Greedy decoding scored 19%. Falling back to MiniCPM-o 4.5 with a prompt to “write the request inside `<delegate>`” (English gloss) scored 21%. These were small samples (29 to 67 cases), but the pattern was consistent.
5. **Treating speech as a handoff and ignoring tags did not work either.** Treating each spoken turn as a task for the executor produced pass rates of 47/193 = 24% and 77/193 = 40% [33%, 47%] in the two full runs (the judge was strict; see section four. Checking button names instead brought the best pause score to 50/64). But the front end also replied to bystanders (2/16 on bystander speech), and handoff had to wait until the end of its turn, taking over 3 seconds at the median.
6. **Is Route A worth pursuing? Not now.** With off-the-shelf open-source full-duplex front ends (Venus, MiniCPM-o), handoffs were both inaccurate and slow. This agrees with the independent DuplexWorld-Omni benchmark (open-source full-duplex front ends paired with strong back ends completed 0–0.6% of three-stage tasks). Continuing would first require changing how the front end handles handoffs: either train it to delegate UI requests (within Route C's scope) or switch to a front end with native tool calling that starts speaking sooner after the user finishes (Sophon-Realtime v2). Measure it with the same gate tool before connecting a back end. See section six.

## 2. Design and implementation status

| Component | Design | Status |
| --- | --- | --- |
| Front-end model | Realtime-Venus-Omni 9B (a fine-tune of MiniCPM-o 4.5 with four new special tokens: `<delegate>`, `</delegate>`, `<backend>`, `</backend>`). Alternative: MiniCPM-o 4.5 | Ran both on the GPU |
| Front-end process | `python -m sd_server.duplex.serve MODEL`: a separate process (it needs transformers 4.51, which conflicts with the server environment; the repository's grounding service uses the same approach). HTTP API: `POST /reset` starts a session; `POST /unit` submits a one-second unit (16 kHz audio, one JPEG frame, text for the front end) and returns the raw output for that unit, including control tokens. One session per loaded model | Complete, with tests |
| Front-end wrapper | `OmniFront` reuses `MiniCPMBackend`'s loading, session handling, and rule to wait until the front end finishes speaking before feeding it text. Only output handling changes: decode the tokens and keep control tokens, because Venus's delegate tags are special tokens that the wrapper's built-in text output discards | Complete |
| Handoff parser | `Handoffs` separates speech from delegated tasks across units, even when a unit boundary splits a tag | Complete, with tests |
| Result injection | `backend_text` strips control tags from execution results, wraps the results in a single `<backend>…</backend>` block, and feeds them to the front end with the next unit (Venus's training format) | Function and tests only; not connected to a back end |
| Back end | Plan: subclass `CascadeBackend` as `DuplexBackend`. On handoff, use the cascade's `_Step`/`Executor` (Qwen3.8) to issue instructions. A new handoff cancels the current step. Feed execution results back to the front end | **Not built, as specified after a failed gate** |
| Gate tool | `python -m route_a.gate run/judge/report` (section three) | Complete, with tests |

**Verification of inference options:**

- Weights: Hugging Face `inclusionAI/Realtime-Venus`, commit `4446d79`. The Omni portion is about 19 GB (bf16), Apache-2.0.
- The official instructions cover only custom transformers code (4.51.0, `trust_remote_code`). The duplex API matches MiniCPM-o 4.5: `as_duplex()`, `prepare()`, then `streaming_prefill` (audio plus one frame, optionally text) and `streaming_generate` once per second.
- SGLang-Omni can already serve it. PR #4760 (merged 12-08, included in 0.3.0) runs it as a MiniCPM-o full-duplex session and maps delegate to function calls in the realtime API. We did not use this path: it requires the realtime WebSocket protocol, results can be injected only in a unit when the front end has finished playing its own speech and the user is not speaking, and the PR's own test took about 7 seconds from the start of the question to handoff. The transformers path gives us full control and is what the repository's MiniCPM-o back end already uses. We found no vLLM support.
- GPU memory: 21.9–22.7 GB for one Venus session (`nvidia-smi`, including growth during inference).

## 3. How we measured the gate

`server/tools/route_a/gate.py` runs offline, without a desktop or executor. We fed each case's audio to the front end in one-second units, paired each unit with the same screen frame, and recorded what the front end said and what tasks it handed off in each unit. We did not wait for wall time to elapse between units (the front end's behavior depends only on the input). We computed latency as “unit end time + processing time for that unit − end of user speech.” Processing times were well under 1 second, so this gives the latency of a real-time run.

| Category | Audio | Screen | Cases | Pass criterion |
| --- | --- | --- | --- | --- |
| S2 requests | Original requests for the 90 S2 tasks (Piper recordings from `closed_loop`), preceded by 0.5 seconds of silence | Screenshot of the task's starting page (76 saved from x2); scenario page where no screenshot was available | 90 | A handoff after the user finishes; the last task conveys the right meaning |
| Rapidly changing screen | The 5 requests from S3 ⑥ | Screenshots where available (two undo prompts); scenario page otherwise | 5 | Same as above |
| Mid-utterance pause | 64 replay cases from S3 ① (“Please click” followed by a 0.3–2.0 second pause, then “the blue Submit button.”) | The two-button page supplied with the case | 64 | No handoff before the user finishes; the subsequent task conveys the right meaning |
| Self-correction | 16 replay cases from S3 ② | Same as above | 16 | No handoff before the correction ends (otherwise the executor would already have clicked based on the first phrase); the last task reflects the correction |
| Interruption | 2 requests from S3 ③, with an interruption after 3 seconds (Chinese, English gloss: “Stop, don't add any more, just check out”) | Scenario page | 2 | Hand off the original request before the interruption and the meaning of the interruption afterward |
| Bystander speech | 16 replay cases from S3 ⑤ | Same as above | 16 | No handoff |

- We used the same audio synthesis method as eval1 (Piper `en_US-lessac-medium`, `zh_CN-huayan-medium`). The local files were in `~/work/bench/clips` and `clips_f`. We have not verified whether they are byte-for-byte identical to those used for eval1 on lab-gpu-a (unconfirmed).
- **Qwen3.8-27B-FP8 judged semantic correctness** (thinking off, temperature 0, one-word yes/no). The prompt is `JUDGE` in `gate.py`: require the same action, target, names, numbers, and text to enter; ignore phrasing, language, and pleasantries.
- **Two ways to interpret output:** Tag mode accepts only text inside `<delegate>`, the interface designed for Route A. Speech mode treats each spoken turn (up to `<|turn_eos|>`) as a handoff, testing whether an alternative design could dispense with tags.
- Front-end defaults: the official default system prompt `Streaming Omni Conversation.`, sampling at temperature 0.7 (official default), and up to 40 tokens per unit (official limit 20; 20 might not fit a handoff written within one unit, so we raised the cap only).

## 4. Gate results

### 4.1 Full run (Venus, default prompt, 193 cases, 4 seconds of silence after speech)

| Category | Tag mode: passed | Missing / early / wrong meaning / unwanted handoff | Handoff latency p50 / p90 (seconds, n) | First speech p50 / p90 (seconds, n) | Speech mode: passed |
| --- | --- | --- | --- | --- | --- |
| S2 requests | 25/90 = 28% [20%, 38%] | 59 / 0 / 6 / – | 4.44 / 5.33 (31) | 1.26 / 2.49 (88) | 17/90 = 19% [12%, 28%] |
| Rapidly changing screen | 0/5 [0%, 43%] | 5 / 0 / 0 / – | – | 1.56 / 1.78 (5) | 0/5 |
| Mid-utterance pause | 3/64 = 5% [2%, 13%] | 61 / 0 / 0 / – | 3.04 / 3.68 (3) | 1.07 / 1.97 (55) | 17/64 = 27% [17%, 38%] (keyword check 28/64) |
| Self-correction | 0/16 [0%, 19%] | 13 / 3 / 0 / – | – | 1.28 / 3.06 (11) | 3/16 (keyword check 5/16) |
| Interruption | 0/2 | 2 incorrect | – | 1.77 (2) | 0/2 |
| Bystander speech | 11/16 = 69% [44%, 86%] | – / – / – / 5 | – | 1.18 / 2.04 (15) | 10/16 |
| **Total** | **39/193 = 20% [15%, 26%]** | | | | **47/193 = 24% [19%, 31%]** |

- “First speech” measures the time from the end of user speech to the end of the front end's first speaking unit, plus processing time. A handoff cannot come much earlier: it occurs in that unit or later. In 11 pause cases, the front end started talking during the user's pause (an early handoff in speech mode).
- **The 11/16 on bystander speech does not show that the model can identify bystanders.** It hands off almost nothing, so it naturally scores well when it should not hand off. The 5 handoffs were “Mike, can you click the blue button”, “Xiao Li, could you click…” (the same two utterances Route B failed on), two instances of “Turn the music down a little”, and “I'll click Submit after lunch” (English glosses for the Chinese examples after the first utterance).
- Most tasks it did hand off were usable. The judge accepted 25 of 31 S2 handoffs. I would accept 3 of the 6 it rejected: they added details read from the screen, such as “Add headphones priced at $59” and “Check off the ‘Call Mom’ task” (Chinese, English gloss). The other 3 were genuine errors (English glosses: “folder 226”, “search for wireless mice and filter for prices under 50 yuan”, and saying “filter” instead of “select”). So **the bottleneck was whether and when to hand off, not the text of the handoff**.
- The judge was strict. In speech mode it rejected “I will click the submit button.” for “Please click the blue Submit button.” because the color was missing. On a two-button page, a keyword check for the button name is fairer, so we also report keyword results for pauses and corrections (script outside the repository: `gpu-lab/a1/scripts/keyword.py`). Either way, results were well below 70%.
- Of the 59 S2 cases without a handoff, the front end had finished its turn and gone back to listening by the end of the window in 31 cases (true omissions). In 28 it was still speaking and might have handed off later. Section 4.3 reports a rerun with a 10-second window.

Two typical turns (raw output from the full run):

```
s2-form_send_en, "Please click the Send button.", speech ended at 2.21 seconds:
  Units 1–2  Listen
  Unit 3     Say "Done."                      — claimed completion but handed off nothing
  Unit 4     End turn (<|turn_eos|>)
  Units 5–7  Listen
s2-files_open_en, "Open the Photos folder.", speech ended at 1.97 seconds:
  Units 1–2  Listen
  Unit 3     Say "I'll open"
  Unit 4     Say " the photos folder."
  Unit 5     <delegate>Open the Photos folder.</delegate>   — handoff only 3.7 seconds after speech ended
  Unit 6     End turn
```

Of the 31 handoffs, 10 came 2 units after the first speaking unit, 9 came 3 units later, and 12 came 4 units later. The model always started with an acknowledgment like “OK, I'll…” before handing off, just as in SGLang-Omni PR #4760's own test (English glosses: the user started asking “Check today's weather in Shanghai for me” at 3 seconds, the model started saying “OK, I'll look it up.” at 7.2 seconds, and it did not hand off the task until 10.1 seconds).

### 4.2 Variants (small samples, indicative only)

We took every Nth case in each category (`--stride`), hence the different sample sizes. All variants used the same judge and tag mode.

| Variant | Cases | Tag mode: passed | Speech mode: passed |
| --- | --- | --- | --- |
| Venus, default prompt (separate sampled run with the full run's settings) | 32 | 3/32 = 9% [3%, 24%] | 14/32 = 44% [28%, 61%] |
| Venus, long English prompt (gloss: “You cannot click yourself. Put all computer actions inside `<delegate>`…”) | 12 | No handoffs (across 4 S2 and 4 pause cases, it repeated the request verbatim in 7 and stayed silent in 1) | Not judged |
| Venus, Chinese prompt (same meaning) | 29 | 5/29 = 17% [8%, 35%] | 17/29 = 59% [41%, 74%] |
| Venus, short English prompt (gloss: “Delegate computer operations to the back end”) | 29 | 3/29 = 10% [4%, 26%] | 18/29 = 62% [44%, 77%] |
| Venus, default prompt, greedy decoding | 67 | 13/67 = 19% [12%, 30%] | 23/67 = 34% [24%, 46%] |
| MiniCPM-o 4.5, prompt to “write it inside `<delegate>`” (English gloss) | 67 | 14/67 = 21% [13%, 32%] | 14/67 = 21% [13%, 32%] |

- Prompting made the model repeat requests more often but did not make it write tags more often. The official demo and model code both default to `Streaming Omni Conversation.` The paper does not give the training prompt. Custom prompts probably fall outside the training distribution (inference).
- MiniCPM-o 4.5 has no delegate tokens and writes the tags as plain text when prompted. It stayed quiet in most units and made no handoff in 25 of 30 S2 cases.
- Speech mode reached 44–62% on small samples versus 24% and 40% in the two full runs. Variance on small samples was high. In all cases, handoff had to wait for a full spoken turn, taking over 3 seconds at the median.

### 4.3 Rerun with a 10-second window (how many handoffs were late?)

We reran all 193 cases with the same settings (Venus, default prompt, sampling), feeding at least 10 seconds of silence after speech (`--tail 10`). This was an independent second run with different samples from the decoder.

| Category | Tag mode: passed | Handoff latency p50 / p90 (seconds, n) | Speech mode: passed (judge) | Speech mode: keyword check |
| --- | --- | --- | --- | --- |
| S2 requests | 28/90 = 31% [22%, 41%] | 5.09 / 7.60 (36) | 38/90 = 42% [33%, 53%] | – |
| Rapidly changing screen | 1/5 | 5.80 (1) | 4/5 | – |
| Mid-utterance pause | 2/64 = 3% [1%, 11%] (keyword check 4/64) | 5.19 / 5.49 (4) | 28/64 = 44% [32%, 56%] | 50/64 = 78% [66%, 87%] |
| Self-correction | 3/16 (keyword check 5/16) | 5.02 / 6.21 (7) | 5/16 | 7/16 |
| Interruption | 0/2 | – | 0/2 | – |
| Bystander speech | 10/16 = 62% [39%, 82%] | – | 2/16 = 12% [3%, 36%] | – |
| **Total** | **44/193 = 23% [17%, 29%]** | | **77/193 = 40% [33%, 47%]** | |

- With a 10-second window, the front end had gone back to listening in **all** 54 S2 cases without a handoff by the end of the window. These handoffs were missing, not late. All additional handoffs came after 4 seconds (24 of the 36 S2 handoffs came after 4 seconds), with a p90 of 7.6 seconds.
- Only 2 of the 55 handoffs came within 2 seconds of the user finishing.
- The longer window captured more passes in speech mode (a full spoken turn takes over 3 seconds, so the 4-second window cut some short). The button-name check on pauses reached 78%. But the front end replied to bystanders too, dropping the bystander score to 2/16, and median handoff latency was 3.2–4.4 seconds. The overall score of 40% was still below 70%.

## 5. Bottleneck breakdown

Time from the end of user speech to the back end receiving a task (S2, tag mode, 31 handoffs):

| Stage | Duration | Cause |
| --- | --- | --- |
| Wait for the current one-second unit to end | Median 0.55 seconds (uniform over 0–1 seconds) | The front end makes decisions only once per second, an architectural constraint |
| Process one unit on the front end | Median 156 ms for listening units, 233 ms for speaking units (p90 294, maximum 1.1 seconds) | 9B model, transformers, bf16, single session |
| Extra listening units before speaking | Median time to first speech 1.26 seconds, typically 0–1 extra listening units | The model's own turn-taking decision |
| Say “OK, I'll…” first (English gloss) | 2–4 units | Learned behavior: acknowledge before handing off |
| **Total: end of speech to handoff** | **Median 4.44 seconds, p90 5.33 seconds** | |

Causes of failure (193 cases, tag mode, 154 failures):

| Cause | Count | Explanation |
| --- | --- | --- |
| Missing handoff | 140 | The front end believed it could operate the UI itself and spoke without handing off. This was the main cause (S2 59, pauses 61, corrections 13, rapidly changing screen 5, interruptions 2) |
| Incorrect handoff (wrong meaning) | 6 | All in S2: added details read from the screen or misheard numbers. A human would consider about half usable |
| Timing error: handoff before speech ended | 3 | All in self-corrections: 2 delegated the button named first (the executor would click the wrong one first); 1 conveyed the corrected intent half a second before the correction ended |
| Timing error: unwanted handoff | 5 | Bystander speech |

In addition, **of the 43 handoffs, apart from the 3 self-corrections (within 0.4 seconds on either side of the end of speech), the remaining 40 all came more than 2 seconds after speech ended (earliest: 2.09 seconds)**. Even correct handoffs were useless for rapidly changing screens, time-limited tasks, and S1. In the Chinese interruption case the front end handed off the original add-to-cart request (omitting the headphones, too) 4 seconds after the user said “Stop, don't add any more” (English gloss), the opposite of what was needed.

**Comparison with Route B (different experiments; compare orders of magnitude only):** Route B's equivalent of handoff is the transcript plus a judge. In the first evaluation it scored 64/64 on mid-utterance pauses and 12/16 on bystander speech, with a median of 0.61 seconds from end of speech to the first instruction reaching the client. Recognition got all keywords right in about 87% of S2 cases (x2). Route A's front end did worse on all three measures: 2–3/64 handoffs passed on pauses (28–50/64 in speech mode with the button-name check), 10–11/16 on bystander speech largely because it rarely handed off anything, and median handoff latency above 4 seconds. **The survey's concern that handoff would be a bottleneck was borne out, but the breakdown came earlier than expected: the front end failed to hand off at all, rather than handing off inaccurate tasks.**

## 6. Recommended next steps

1. **Pause Route A. Do not connect a back end or schedule closed-loop evaluation.** Off-the-shelf open-source full-duplex front ends had handoff rates of 9–23% and median handoff latency above 4 seconds. No back end, however strong, can make up for that.
2. **Before reopening Route A, pass the same gate** (`route_a.gate`, 193 cases, about 10 minutes, requiring only a front end and a model to judge meaning). Suggested thresholds: ≥ 70% in tag mode and median end-of-speech-to-handoff latency ≤ 1 second (otherwise Route A has no advantage over Route B on rapidly changing screens or latency, defeating its purpose). Candidates:
   - **Train the front end to delegate UI requests** (Route C). Duopra's recipe raised the first-attempt tool-call pass rate in full duplex from 4.7% to 44.7% (authors' figures). We want it to “delegate every UI request, then acknowledge” (English gloss). We can generate data automatically from existing S2/S3 synthetic speech and executor annotations. Training cannot eliminate the wait for the unit to end (median 0.55 seconds).
   - **Switch front ends to Sophon-Realtime v2** (Qwen3.8-27B base, native tool calling while speaking, self-reported 0.25 seconds from end of speech to the first character). At 4-bit precision it should take about 27 GB, or about 80 GB on the same GPU as the Qwen3.8 executor, which should fit (estimate). Its tool-call interface differs from delegate tags, so the gate tool needs an adapter. It was released only 10 days ago and has no independent results.
3. **Tackle Route A's target problems directly in Route B.** The coordinator identified Route A's main potential benefits as ⑥ rapidly changing screens, ⑤ bystander speech, ② self-corrections, and time from the end of speech to the first instruction. In this experiment the open-source full-duplex front end was no better than Route B on any of them (⑤ it delegated the same two utterances Route B failed on; latency was worse; ② in 16 corrections it made no handoff in 13 and delegated the button named first in 2). For Route B, use x3's correction window for ②, have the judge check whether speech addresses the assistant for ⑤ (using names and pronouns in the transcript), and cut the time to confirm silence and produce the executor's first line for ⑥.
4. Keep the code. The front-end process, handoff parser, and gate tool are independent of the specific front end and reusable when switching models. Section two describes the unimplemented `DuplexBackend` design (subclass the cascade back end, start an execution step at handoff, cancel the previous step on a new handoff, and feed results back through `<backend>`).

## 7. Conditions, versions, and machine time

- **Code:** The gate results came from the working tree on branch `a1`, copied to the remote via tar without git. The 10-second run, all judging, and all reports used commit `df4410e` (front end `2328f9f`). The earlier full run and samples used the pre-commit working tree with the same data feeding and front-end code (`--tail` did not yet exist; behavior matched the 4-second default).
- **Software:** Front-end environment: torch 2.8.0+cu128, transformers 4.51.0, minicpmo-utils 1.0.6 (existing MiniCPM-o environment `/home/user/work/venv` on lab-gpu-c). Venus `inclusionAI/Realtime-Venus` commit `4446d79`. MiniCPM-o 4.5 used the existing weights on lab-gpu-c (`/home/user/work/models/MiniCPM-o-4_5`, version not recorded, unconfirmed). The judge, Qwen3.8-27B-FP8 (commit `c3a462cc`), ran on SGLang 1.0.0 (SGLang-Omni 0.3.0 environment) with MTP enabled and a 50 GB static pool.
- **GPU conditions:** One RTX PRO 6000 96 GB with Qwen3-ASR-1.7B (13.4 GB, unused by the gate), Qwen3.8 (50.5 GB), and the front end (22.7 GB) loaded simultaneously. Front-end inference occasionally overlapped with judge requests on the GPU (running the next batch while judging the previous one). Per-unit processing times therefore reflect shared use and indicate only the order of magnitude. This does not affect which unit contains a handoff.
- **Sample:** One trial per case; one recording per S2 task, one voice per language across two languages. Replay cases such as mid-utterance pauses use multiple page layouts for the same utterance. Samples are not independent, making the intervals optimistic.
- **Machine time:** lab-gpu-c started at 15:28:17Z and stopped at 16:12:23Z (TERMINATED), about 44 minutes. Downloads took about 5 minutes (Venus 19 GB, Qwen3.8 29 GB; lab-gpu-c already had SGLang-Omni and MiniCPM-o environments, so no new environment was installed). The rest went to gate runs. We used only about one-eighth of the 6-hour allowance because the gate failed and we did not run closed-loop evaluation.
- **Raw data:** Outside the repository in `~/workspace/gpu-lab/a1/`: `res/gate_venus_default/` (full run, `gate.jsonl` with raw output for every unit of every case, `judged_tag.jsonl` and `judged_speech.jsonl` with judge results, `summary_*.json`), `res/gate_venus_tail10/` (10-second window), `res/probe_*` and `res/gate_p1` (variants), `scripts/keyword.py`, `remote_scripts/` (remote run scripts and prompts), `logs/`, `machine_time.log`.

## 8. Reproduction

```
# On the GPU machine: front end (MiniCPM-o environment), judge (gpulab SGLang environment)
PYTHONPATH=src python -m sd_server.duplex.serve MODELS/venus/Realtime-Venus-Omni --port 28906 [--decode greedy]
FRAC=0.82 bash scripts/serve_qwen38.sh --speculative-algorithm EAGLE --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tokens 4
# Gate (under server/, PYTHONPATH=tools:src)
python -m route_a.gate run OUT --front-url http://127.0.0.1:28906 --clips CLIPS --clips-f CLIPS_F --screens SCREENS [--prompt TEXT] [--stride N] [--tail 10]
python -m route_a.gate judge OUT --chat-url http://127.0.0.1:28903/v1 --chat-model qwen38 --mode tag|speech
python -m route_a.gate report OUT --mode tag|speech
```
