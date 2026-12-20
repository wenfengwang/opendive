# Improving speech recognition in the cascade: proposals, measurements, and recommendations

[Roadmap](sota-plan.md) · [First-round evaluation](eval1.md) · [Word error analysis](x2-asr-errors.md) · [Cascade backend](route-b-cascade.md)

Date: 2026-12-18. The code is on branch `x2` (based on `sd-server` commit `054fbb0`). The recognition experiments ran on lab-gpu-c (asia-east1-a, g4-standard-48, one 96 GB RTX PRO 6000). Only processes from this experiment used the GPU, but several recognition evaluations sometimes ran in parallel (see Section 7), so only the final latency table in Section 2 reports measurements with exclusive use of the GPU.

## 1. Conclusions

1. **We recommend enabling the new `--screen-words ocr` option** (still off by default pending end-to-end validation). When speech starts, OCR reads the current screen. Short snippets of on-screen text provide context to Qwen3-ASR. After recognition, any span that sounds exactly like an on-screen label but is spelled differently is replaced with that label. On 270 Piper recordings passed through the simulated pipeline, the share with all keywords correct rose from 88.5% to 93.0%, and exact sentence matches rose from 79.6% to 87.8%. Recognition latency was unchanged; OCR runs on the CPU in parallel with recognition.
2. **Keep the current recognition model.** Of the 6 models tested, Qwen3-ASR-1.7B was the most accurate on both Chinese and human recordings. Whisper large-v3 / turbo did slightly better only on Piper English, performed much worse on Chinese, and took 2–6 times as long.
3. **There is no need to replace streaming with full-utterance recognition.** The cascade backend already retranscribes the entire utterance for each draft and does not use streaming. What looked like streaming errors in the first evaluation round came from mid-utterance pauses splitting one sentence into two turns. That is a turn detection issue, outside the scope of this task (noted in Section 6 of the [word error analysis](x2-asr-errors.md)).
4. **The 73% figure on synthetic speech does not imply worse results for human speakers.** The same model's word error rate on human read speech (LibriSpeech, FLEURS) was comparable to or lower than on Piper. On every Piper Chinese clip where it missed keywords, all 4 other recognizers also made errors, pointing to a problem with that voice. We did not test spontaneous human speech, accents, noise, or far-field microphones.
5. **Projection:** task completion for the cascade with Qwen3.8 would rise from 71% (192/270) to about 74–75%, with an upper bound of about 78–80% under perfect recognition. These are projections and need end-to-end validation (Section 6).
6. **What did not work or was not feasible:** sending extra audio from before the start of the utterance (option removed); Paraformer hotwords (the parameter had no effect; format still to be confirmed); n-best and confidence scores (SGLang-Omni 0.3.0 does not support beam search for Qwen3-ASR, and greedy decoding returns no confidence scores); asking a clarifying question when confidence is low (no reliable confidence scores; using disagreement between two models as a proxy would flag about 30% of correct sentences).

## 2. Recognition models and recording conditions

### Recordings

| Name | Contents | Clips |
| --- | --- | --- |
| Piper, simulated pipeline | 90 task sentences resynthesized with the two Piper voices from the first evaluation round (en_US-lessac-medium, zh_CN-huayan-medium), then passed through a simulated pipeline: 16 kHz → 48 kHz → Opus at 96 kbps (aiortc settings) → 16 kHz. In 0.25-second units, keep the audio from the first unit with loudness ≥ 0.01 through the last voiced unit, plus one more unit; 3 unit-boundary offsets. | 135 per language (45 sentences × 3) |
| Piper, clean | Same synthesis, full clips without the pipeline | 45 per language |
| Kokoro | Same sentences synthesized with 4 English voices (af_heart, am_michael, bf_emma, bm_george; American and British) and 4 Chinese voices (zf_xiaobei, zf_xiaoni, zm_yunjian, zm_yunxi) from Kokoro-82M. The Chinese voice zf_xiaoni was poor quality (51% character error rate with Whisper), so the Chinese tables exclude it and use only 3 voices. | 180 English, 135 Chinese |
| LibriSpeech | 200 random clips no longer than 6 seconds from test-clean (CC BY 4.0, people reading English novels aloud), averaging 3.9 seconds | 200 |
| FLEURS English / Chinese | 200 random clips per language no longer than 10 seconds from google/fleurs test (CC BY 4.0, people reading sentences from Wikipedia; Chinese includes some English personal and place names), averaging 7.6 / 7.8 seconds | 200 each |

We did not use Common Voice because downloads now require a login to Mozilla's data platform, SLURP (human-spoken commands to a home assistant) because its audio is licensed CC BY-NC, or AISHELL-1 because it was available only as a single 15 GB package, above the download limit. Total downloads were about 1.2 GB.

### Metrics

- **All keywords correct:** each task has a keyword list (e.g., toast_undo_en requires “undo,” and table_delete_zh requires the Chinese name Guo Jing, U+90ED U+9756). The transcript passes only if all keywords are present. In 537 of the 540 first-round episodes, this agreed with the manual judgment of whether recognition changed the meaning (Section 1 of the [word error analysis](x2-asr-errors.md)). Used only for task sentences (Piper, Kokoro).
- **Exact sentence match:** identical to the reference after removing punctuation and whitespace, ignoring case, and converting traditional Chinese to simplified Chinese. This is stringent for long sentences (FLEURS); compare only within the same set of recordings.
- **Word error rate (English) / character error rate (Chinese):** same normalization, with no standardization of numbers or abbreviations. Differences in number formatting (twelve / 12) count as errors for all models alike.
- Confidence intervals are 95% Wilson intervals. The 3 offsets or 4 voices per sentence in Piper and Kokoro are not independent samples, making the intervals optimistic.

### Main table (without on-screen words)

All keywords correct / word or character error rate.

| Model | Piper pipeline English (135) | Piper pipeline Chinese (135) | Kokoro English (180) | Kokoro Chinese (135) | LibriSpeech (200) | FLEURS English (200) | FLEURS Chinese (200) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Qwen3-ASR-1.7B (current) | 91.9% [86, 95] / 5.0% | 85.2% [78, 90] / 6.2% | 96.1% [92, 98] / 2.3% | 94.1% [89, 97] / 3.1% | 2.8% | 3.7% | **7.1%** |
| Qwen3-ASR-0.6B | 91.9% / 3.3% | 82.2% / 7.5% | 97.2% / 2.7% | 91.9% / 3.8% | 3.0% | 4.9% | 7.6% |
| Whisper large-v3 | 93.3% / 2.5% | 73.3% / 8.7% | 97.2% / 2.0% | 83.0% / 4.3% | 4.1% | 4.9% | 7.4% |
| Whisper large-v3 turbo | 95.6% / 1.9% | 74.1% / 9.7% | 94.4% / 2.3% | 78.5% / 5.2% | 4.9% | 4.8% | 8.1% |
| SenseVoice-Small | 84.4% / 7.0% | 61.5% / 9.4% | 76.1% / 6.3% | 87.4% / 3.7% | 5.3% | 8.0% | 7.6% |
| Paraformer-zh (Chinese only) | — | 74.1% / 8.3% | — | 85.9% / 4.6% | — | — | 8.9% |

Exact sentence matches (current model only): Piper pipeline English 83.0%, Chinese 76.3%; Kokoro English 92.2%, Chinese 88.9%; LibriSpeech 82.0%; FLEURS English 56.5%, Chinese 52.0%.

- No language was specified (automatic detection). Specifying the language for Qwen3-ASR left accuracy entirely unchanged and saved about 10 ms per clip (26 vs. 36 ms). We did not adopt it because the user's language is unknown at runtime.
- Whisper used `generate` from transformers (fp16, SDPA), not an accelerated implementation such as CTranslate2, so latency was on the high side. Its Chinese accuracy was insufficient, though, and acceleration would not change that conclusion.
- Not tested: Qwen3-Omni as a recognizer (30B model, requiring another 60 GB or more of downloads; in the first evaluation round the old default, which listened directly to audio, succeeded on several tasks that the cascade misrecognized, providing indirect evidence; see Section 4 of the word error analysis), Parakeet (English only, requires NeMo), FireRedASR.

### Latency and GPU memory (exclusive use, 80 Kokoro clips: 45 English, 35 Chinese)

| Model | Time per clip, median / p90 (ms), English | Chinese | GPU memory |
| --- | --- | --- | --- |
| Qwen3-ASR-1.7B (SGLang-Omni, HTTP) | 31 / 44 | 35 / 48 | 10.6 GB for the service process (static pool with `--mem-fraction-static 0.08`, including 4.4 GB of weights) |
| Qwen3-ASR-0.6B (same as above) | About 27 / 36 (not exclusive) | About 29 / 38 | 10.3 GB (same fraction) |
| Whisper large-v3 turbo | 70 / 81 | 81 / 98 | 1.6 GB (in-process peak) |
| Whisper large-v3 | 152 / 188 | 202 / 259 | 3.4 GB |
| SenseVoice-Small | 24 / 25 | 25 / 25 | 0.9 GB |
| Paraformer-zh | 36 / 43 | 41 / 47 | 1.0 GB |

## 3. Proposals, one by one

### ① Replace streaming with full-utterance recognition — already in place

For each draft, `HttpTranscriber` sends all the audio from the first voiced unit onward in one request to `POST /v1/audio/transcriptions`. Median recognition time in the first evaluation round was 41 ms. The gpu-lab report's example of streaming transcribing Chinese càidān (menu) as “cài, dàn” (dish, but) was from an experiment with the real-time WebSocket interface, which the cascade backend does not use. No change is needed.

### ①' Send extra audio from before the start of the utterance — ineffective, removed

Hypothesis: the loudness threshold on 0.25-second units might clip very quiet word onsets. Method: send the recognizer an extra 0.25 or 0.5 seconds of audio preceding the threshold crossing. Qwen3-ASR-1.7B, 135 Piper pipeline clips per language:

| | English: all keywords correct / word error rate | Chinese: all keywords correct / character error rate |
| --- | --- | --- |
| No extra audio | 124 / 5.0% | 115 / 6.2% |
| Extra 0.25 seconds | 126 / 4.1% | 114 / 5.6% |
| Extra 0.5 seconds | 126 / 3.0% | 113 / 5.6% |

The changes went both ways (“goodbye” became correct, “rows” became “Rose”), consistent with ordinary variation due to the recognizer's sensitivity to cut points. Whisper and SenseVoice showed no improvement either. Simulation showed that the threshold clipped 30 ms or more in only 6% of recording–offset combinations. We added this option to the code, then removed it once the data were in (commit `8f64a14`).

### ② Switch recognition models — keep the current one

See the main table in Section 2. Qwen3-ASR-1.7B was best on Chinese under all recording conditions and on human English speech (LibriSpeech, FLEURS English). Whisper got all keywords right on 2–5 more clips only on Piper English (out of 135), but on 15–16 fewer clips on Piper Chinese. The 0.6B model matched English performance, trailed by 2–3 percentage points in Chinese, and saved only about 9 ms per clip under the same conditions. It is not worth switching.

### ③ On-screen text: recognition context + phonetic correction — effective, implemented as an option

**Implementation** (`server/src/sd_server/cascade/screen_words.py`, `--screen-words ocr`):

- When speech starts (first voiced unit), a background thread reads the current screen with RapidOCR (ONNX version of PP-OCR, on CPU). Only one read runs at a time.
- When drafting, `HttpTranscriber` puts short lines of on-screen text in the transcription request's `prompt` field (up to 24 characters per line, excluding numbers-only lines and prices, deduplicated, up to 60 lines, comma-separated). SGLang-Omni uses this as context for Qwen3-ASR (system prompt). If OCR is not ready, the transcriber waits up to 0.1 seconds, then proceeds without context.
- After recognition, phonetic correction compares the pronunciation of short on-screen labels (1–4 English words or 2–6 Chinese characters, no digits) against spans of the same length in the transcript (also trying one more or one fewer word for English). It uses toneless pinyin for Chinese and rough spelling-to-sound rules for English. It substitutes a label **only when the pronunciations match exactly but the spellings differ** (English: “And do” → “Undo”; Chinese: zhōngzhǐ [terminate, U+7EC8 U+6B62] → Reset [U+91CD U+7F6E], gōng zì [work/self, U+5DE5 U+81EA] → gōngzī [salary, U+5DE5 U+8D44], chēxiào [driving school] → chèxiāo [undo]). It leaves spans that are already on-screen words and pairs differing only in the word ending (Calculate / Calculator) unchanged.
- Logging: each recognition step records `heard` (raw transcript), `said` (corrected transcript), `swaps` (substitutions), and `screen_read` (start and end times of the OCR read used for this step).

**Results** (Qwen3-ASR-1.7B; OCR used 1280×720 screenshots of the 90 task pages, except that file manager and editor tasks had no screenshots, so we used their listed filenames and initial contents):

| Condition | Piper pipeline: all keywords correct (270) | Exact sentence match (270) | Kokoro: all keywords correct (315) |
| --- | --- | --- | --- |
| Neither | 239 = 88.5% [84%, 92%] | 215 = 79.6% [74%, 84%] | 300 = 95.2% [92%, 97%] |
| Phonetic correction only | 247 = 91.5% [88%, 94%] | — | — |
| Context only | 245 = 90.7% [87%, 94%] | — | — |
| Both (as implemented) | **251 = 93.0% [89%, 95%]** | **237 = 87.8% [83%, 91%]** | **305 = 96.8% [94%, 98%]** |

- Paired comparison on the same recordings: with context alone, 15 of 720 clips (Piper pipeline, clean Piper, and Kokoro) went from incorrect to correct and 1 went from correct to incorrect. In the extra-audio variants, we also saw Chinese bàogào (report, U+62A5 U+544A) → bǎo gāo (U+5B9D U+9AD8, literally “treasure/high”) and Guō Jìng → Guō Jīng, suggesting that context occasionally pulls off-screen words toward on-screen ones. Phonetic correction changed 181 of 4,320 transcripts (4%) across 9 sets of outputs from 5 models, with **not a single correct transcript becoming incorrect**. On the actual first-round transcripts from 540 episodes, it corrected 16 episodes without introducing any errors.
- Context formatting matters: with one entry per line, the model translated one Chinese clip directly into English. This did not happen in any of the 720 clips with comma-separated entries.
- Unrelated screen context did not hurt ordinary recognition. With 40 human recordings per set paired with on-screen words from a random task page, the reported word error rates were 3.9% → 4.3% for FLEURS English, 9.5% → 9.5% for FLEURS Chinese, and 2.3% → 1.9% for LibriSpeech (directional only). For 10 clips each of pure silence, noise, and brief clicks, output was empty with or without context; the model did not “read out” the on-screen words.
- Latency: median recognition time was 35 ms with context vs. 36 ms without, no material difference. OCR on lab-gpu-c (48-core CPU, idle) took a median of 179 ms per frame, p90 497 ms, maximum 1,024 ms; the median on the local 16-core machine was 309 ms. OCR starts when the user starts speaking, and drafting starts at least 0.5 seconds after the user finishes a sentence, so OCR usually finishes in time. If not, the extra wait is at most 0.1 seconds. Sharing the CPU with the desktop and browser will slow it down; check `screen_read` in the end-to-end run.
- **What this cannot fix:** words not on screen (buy milk, wireless mouse, rename targets “todo” in English / dàibàn [to-do, U+5F85 U+529E] in Chinese), words outside the current view (Chinese: tóngyì [Agree] at the bottom of the page, Guō Jìng farther down the table), and whole phrases blurred by Piper (Chinese: xìngmíng tián Wáng Fāng [enter Wang Fang as the name] → xīn mín tián Wáng Fāng [garbled; tián changes from U+586B to U+7530 and Fāng from U+82B3 to U+65B9]). These account for about 40 of the 73 first-round episodes with keyword errors.
- Dependencies: `pypinyin` (added to the `dev` extra, required for Chinese tests) and `rapidocr_onnxruntime` (new `screen-words` extra, about 60 MB, includes onnxruntime and OpenCV).

### ④ Let the executor use the screen to correct the transcript — designed only, not implemented

The most direct approach is to tell the executor in its input, “This text comes from speech recognition and may contain homophone errors. Interpret it using what is on screen,” or to include n-best alternatives. The former requires changing the executor prompt, outside this task's remit (x1 and x3 are working on it). The latter is unavailable: SGLang-Omni 0.3.0 does not support beam search for Qwen3-ASR (`beam_width > 1 requires a beam-search capability`), and greedy decoding responses contain no probabilities. Indirect evidence: in the first round, Qwen3-Omni listening directly to audio while viewing the screen outperformed the cascade on form_reset_zh (3/3 vs. 0/3), table_sort_zh (3/3 vs. 1/3), and toast_undo_en (2/3 vs. 0/3). We recommend that those working on the prompt add a comparison group to the same end-to-end evaluation, with one sentence warning that recognition may produce homophone errors (item 5 in Section 6).

### ⑤ Ask for clarification when recognition confidence is low — not recommended

Recognition confidence is currently unavailable (see above). As a proxy, disagreement between Qwen3-ASR and Whisper turbo transcripts caught 40 of 54 clips with keyword errors among 630 clips (Piper pipeline and Kokoro), but also flagged 172 of 576 correct clips (30%). Tightening the threshold reduced the number of errors caught faster than it reduced false alarms. Acting on this signal would add a question to roughly one in three requests, which is unacceptable for users.

## 4. Recommended configuration

| Item | Recommendation | Current default | Notes |
| --- | --- | --- | --- |
| Recognition model | Qwen3-ASR-1.7B, automatic language detection | Same | No change |
| `--screen-words` | `ocr` | `off` | Requires `pip install "sd-server[screen-words]"` (or `pypinyin rapidocr_onnxruntime`); change the default only after end-to-end validation |

Usage: `python -m sd_server --backend cascade ... --screen-words ocr`; in the scorecard harness, use `--cascade '{"chat_url": ..., "screen_words": "ocr"}'`; for the closed-loop tool, `python -m cascade.worker ... --screen-words ocr`.

## 5. Projected task completion rates (not measurements)

| Approach | Task completion, cascade with Qwen3.8 |
| --- | --- |
| First-round measurement | 192/270 = 71.1% |
| Apply phonetic correction (OCR screen words) to the actual first-round transcripts, assigning the 8 corrected episodes the success rate for the same task under correct recognition | About 200/270 = 74.1% |
| Extrapolate from the 39% reduction in keyword errors with both methods on the simulated pipeline (31 → 19 clips): 35 first-round episodes with keyword errors × 39% ≈ 14 corrected episodes, each with a success rate rising from 8.6% to 80.4% | About 202/270 = 74.8% |
| Perfect recognition (upper bound, see Section 4 of the word error analysis) | About 211–215/270 = 78–80% |

These projections assume that correcting recognition would yield the same success rate as observed for correctly recognized episodes of the same task. With small samples (3 repetitions per task, same recording), only the rough magnitude is informative. The same method projects about 49.6% → 51% for the cascade with the Omni executor.

## 6. End-to-end validation checklist (requires lab-gpu-a and Qwen3.8, to be queued by the main agent)

Goal: compare task completion and latency with on-screen words off and on, using the same code and a single service session. Since x1 and x3 are also changing prompts and timing, **the control and experimental groups must use the same commit**.

```
# 0. Locally: copy server/ from branch x2 (or the merged commit) to lab-gpu-a and record the commit hash
git -C ~/workspace/opendive archive x2 server | gcloud compute ssh lab-gpu-a --zone europe-west4-a --project PROJECT_ID \
  --command 'rm -rf /home/user/work/x2e2e && mkdir -p /home/user/work/x2e2e && tar x -C /home/user/work/x2e2e'
# 1. On lab-gpu-a: install dependencies (only in the closed-loop harness environment)
/home/user/work/trackH/venv/bin/pip install pypinyin rapidocr_onnxruntime
# 2. Start services (as in eval1's phase_b.sh): recognition first, then Qwen3.8 with MTP
cd /home/user/work/gpulab && FRAC=0.08 bash scripts/serve_asr.sh && FRAC=0.6 bash scripts/serve_qwen38.sh \
  --speculative-algorithm EAGLE --speculative-num-steps 3 --speculative-eagle-topk 1 --speculative-num-draft-tokens 4
# 3. Run in one service session: control, experiment, control (repeat the experiment if time permits)
. /home/user/work/eval1/env.sh; export E=/home/user/work/x2e2e SD_VERSION=<commit-hash>; cd $E/server; export PYTHONPATH=$E/server/tools:$E/server/src
B='"chat_url":"http://127.0.0.1:28903/v1","chat_model":"qwen38","asr_url":"http://127.0.0.1:28902/v1","asr_model":"Qwen/Qwen3-ASR-1.7B"'
GPU="RTX PRO 6000 Blackwell 96 GB x1 (lab-gpu-a), only this run on the card"
$PY -u -m bench.run_scorecard $E/res/ctrl1 --backend cascade --cascade "{$B}" --parts s2 --s2-reps 3 $CL --gpu "$GPU" --label "x2 control"
$PY -u -m bench.run_scorecard $E/res/ocr   --backend cascade --cascade "{$B,\"screen_words\":\"ocr\"}" --parts s2 --s2-reps 3 $CL --gpu "$GPU" --label "x2 screen words"
$PY -u -m bench.run_scorecard $E/res/ctrl2 --backend cascade --cascade "{$B}" --parts s2 --s2-reps 3 $CL --gpu "$GPU" --label "x2 control again"
# 4. Response speed and performance on rapid screen changes must not regress: run each group once
$PY -u -m bench.run_scorecard $E/res/ctrl_s1s3 --backend cascade --cascade "{$B}" --parts s1,s3 $CL --gpu "$GPU" --label "x2 control"
$PY -u -m bench.run_scorecard $E/res/ocr_s1s3  --backend cascade --cascade "{$B,\"screen_words\":\"ocr\"}" --parts s1,s3 $CL --gpu "$GPU" --label "x2 screen words"
# 5. (Optional, for those working on the prompt) Use the same ctrl / ocr setup and add a group with a --cascade prompt warning of possible homophone errors in recognition
# 6. (Optional, for synthesis diversity) Set --clips to the Kokoro task sentences in ~/workspace/gpu-lab/x2/clips_kokoro_s2/ (index.json format, English af_heart, Chinese zm_yunjian, only the 90 task sentences, no S3 interruptions); smoke-test with --s2-reps 1 first
# 7. Read results locally (after copying them back to ~/workspace/gpu-lab/<name>/)
python3 -I ~/workspace/gpu-lab/x2/scripts/e2e_readout.py RES/ctrl1 RES/ocr RES/ctrl2
```

**Metrics to inspect and expected results:**

| Metric | Source | Control (first-round figures) | Expected (projected) |
| --- | --- | --- | --- |
| Task completion | Scorecard S2 | 71.1% (192/270) | About 74–75%. The gap is only about 10 episodes, and the confidence interval for 270 episodes is about ±5 percentage points. **A single run is unlikely to distinguish the two.** Check consistency across the two controls bracketing the experiment, then look at the next row. |
| Episodes with all keywords correct | `e2e_readout.py` | 235/270 = 87.0% | About 92% (about +14 episodes); more sensitive than task completion |
| Success rate with correct / incorrect keywords | Same as above | 80.4% / 8.6% | No substantial change expected. A drop in the “correct” group would indicate that correction broke something else; inspect `swaps`. |
| Episodes with substitutions and what changed | `e2e_readout.py`, `swaps` in the trace | 0 | About 4% (replaying the first-round transcripts changed 20 of 540 episodes); check each for erroneous substitutions. |
| Steps where OCR was late | Count of `screen_read` end times later than `started` | — | Under 10%. A higher share would indicate CPU contention with the desktop and browser; consider moving OCR to the GPU. |
| Recognition time, gap from transcription to start of execution | `e2e_readout.py` (`asr_ms`, `transcribed → exec_started`) | 41 / 98 ms; 1.9 ms | Unchanged |
| Response speed (S1), rapid screen changes (S3 ⑥) | Scorecard | 562 ms; 6/15 | No regression (CPU use by OCR is the only potential cost) |

## 7. Conditions, versions, and machine time

- Software: SGLang-Omni 0.3.0 (SGLang 1.0.0, torch 2.14.1); Qwen3-ASR-1.7B revision `7278e1e`, Qwen3-ASR-0.6B from main that day; the Whisper and FunASR group used torch 2.8.0+cu128, transformers 5.27.1, funasr 1.4.29; RapidOCR `rapidocr_onnxruntime` 1.4.4; Kokoro-82M (hexgrad, CPU synthesis).
- **New setup issue:** a fresh install of SGLang-Omni 0.3.0 pulls in `nvidia-cuda-nvcc` 13.5 and `nvidia-nvvm` 13.5. Both must be downgraded to 13.0.88 (downgrading only nvcc gives “Unsupported .version 9.5”), then `cuda13/` must be rebuilt. The existing environment on lab-gpu-a is unaffected.
- Machine time: lab-gpu-c started at 13:14:29Z and shut down at 14:26:52Z, about 1 hour 12 minutes. Setup and downloads took roughly the first 45 minutes. Some recognition evaluations ran in parallel (some Whisper, SenseVoice, and Paraformer runs overlapped with Qwen3-ASR runs), so treat timings in the main table in Section 2 as rough estimates and use the exclusive-run table for latency. Final state: TERMINATED.
- Raw results, scripts, and logs are outside the repository: `~/workspace/gpu-lab/x2/` (`res/` has one row per model per recording, `scripts/` holds analysis scripts, `remote_back/` holds remote scripts and logs, plus `machine_time.log`).

## 8. Limitations

- All task sentences were synthesized: Piper had only two voices and Kokoro eight. The human recordings (LibriSpeech, FLEURS) are native speakers reading aloud in quiet settings, not conversational speech directed at a computer. They do not cover accents, noise, far-field microphones, or commands mixing Chinese and English. We tested desktop command vocabulary only on synthetic speech and human speech only on general sentences. The two did not overlap.
- On-screen text came from screenshots taken when task pages opened. Real desktops have more text, smaller text, and changing text, so OCR will misread and miss more of it. Phonetic correction introduced no errors in the actual transcripts, but we had seen the first-round transcripts during design. The rules are general, but that dataset does not count as independent validation. We also saw no erroneous corrections on new recordings or outputs from other models; that part was independent.
- The same person wrote the keyword lists and manually judged whether recognition changed the meaning.
- The projected task completion rates indicate only the rough magnitude. Actual rates require the end-to-end evaluation in Section 6.
- Tests: `test_cascade_backend.py::test_every_stage_of_a_committed_step_is_stamped_in_order` fails intermittently (ordering of the “released” and “ended” timestamps). This also reproduces on unmodified `sd-server` code (2 out of 6 runs), so it was not introduced by this branch. Further confirmation is pending.
