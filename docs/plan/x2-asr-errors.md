# Speech recognition errors in the cascade (first-round evaluation logs)

[Roadmap](sota-plan.md) · [First-round evaluation](eval1.md) · [Cascade backend](route-b-cascade.md) · [Proposed improvements and measurements](x2-results.md)

Date: 2026-12-18. The data come from the raw task-completion logs for the first evaluation round (eval1, code `0bc110c`): 270 episodes each for the cascade with Qwen3.8 (hereafter “cascade Qwen3.8”) and the cascade with the Qwen3-Omni executor (“cascade Omni”), for a total of 540. Both groups used the same recognition service (Qwen3-ASR-1.7B, SGLang-Omni 0.3.0, exclusive use of lab-gpu-a) and the same batch of Piper-synthesized speech (one English voice, en_US-lessac-medium, and one Chinese voice, zh_CN-huayan-medium). Each of the 90 task sentences had just one recording, reused for all 3 repetitions, so there were only 90 independent recordings across the 540 episodes. The same recording can yield different transcripts across the 3 repetitions (see Section 5), but these are not independent samples, so the confidence intervals below (95% Wilson) are optimistic.

The analysis scripts and intermediate results are outside the repository: `~/workspace/gpu-lab/x2/scripts/` (`asr_pairs.py` for extraction, `labels.py` for the manual classification table, `analyze.py` for statistics, `keys.py` for the keyword lists, `upper.py` for projections) and `~/workspace/gpu-lab/x2/episodes_labeled.json`.

## 1. What counts as correct recognition?

An episode can have several recognition steps. When the user pauses mid-sentence, the backend drafts a transcript of the first part. If it hears the rest, it discards that draft (`discarded`) and transcribes the whole utterance again. If the first part has already been released (sent to the executor), the rest becomes the next turn and is transcribed separately. This gives us three measures:

| Measure | Definition | Cascade Qwen3.8 | Cascade Omni |
| --- | --- | --- | --- |
| First-round evaluation measure | The text from the first recognition step in each episode matches the original utterance exactly, ignoring punctuation and case | 195/270 = 72% (the evaluation report gives 199; the difference comes from details of punctuation and whitespace handling) | 189/270 = 70% |
| Text the executor actually received | Exclude discarded drafts, concatenate all released segments, then compare with the original utterance | 197/270 = 73% [67%, 78%] | 196/270 = 73% [67%, 78%] |
| Meaning changed (manual) | See the categories below; only errors that change the meaning of the task count | Errors: 34/270 = 12.6% [9%, 17%] | Errors: 36/270 = 13.3% [10%, 18%] |

**A sentence accuracy of about 73% does not mean that the other 27% all contain word recognition errors.** More than half of the differences do not affect the task: a missing “the,” number formatting (1047 rendered as one thousand forty-seven), Checkout rendered as check out, or the first part of a sentence released ahead of the rest. Recognition changed the meaning of the task in 12–13% of episodes.

Reliability of the manual classification: we also wrote a keyword list for each task (e.g., toast_undo_en requires “undo,” and table_delete_zh requires the Chinese name Guo Jing, U+90ED U+9756) and checked automatically whether all keywords were present. This agreed with the manual judgment of whether the meaning changed in 537 of 540 episodes. The 3 disagreements were “Alter the table…”: the manual judgment was that the meaning was intact, but the keyword check flagged an error. All subsequent recognition experiments use these lists to score keyword accuracy automatically.

## 2. Error categories

We classified the text the executor actually received, assigning one primary category per episode (540 episodes across both groups; counts in parentheses are for the 270 cascade Qwen3.8 episodes). Chinese examples below use pinyin, with English glosses in parentheses and code points where needed to distinguish spellings.

| Category | Episodes | Of which, meaning changed | Description and representative examples |
| --- | --- | --- | --- |
| Exact match | 393 (197) | — | |
| Homophones and near-homophones | 43 (23) | 32 (17) | English errors often involved short verbs at the start: Undo that → And do that / I do that (6/6 episodes); Add a task called buy milk → At a task called by milk (6/6); wireless mouse → wireless melts / belts / smells (6/6); Rename … to todo → Name … to do; Delete → State; Check off → She called. Chinese: chèxiāo (undo) → chēxiào (driving school), dàibàn (to-do, U+5F85 U+529E) → dàibān (cover a shift, U+4EE3 U+73ED), nǐ hǎo shìjiè (hello, world) → nǐ hǎo shíjiān (hello, time), quèrèn ànniǔ yí biàn lǜ (as soon as the Confirm button turns green) → quèrèn ān yǒu yì biàn lǜ (garbled; “button” is lost and lǜ changes from “green,” U+7EFF, to “rate,” U+7387). Another 11 episodes had similar-sounding substitutions that preserved the meaning (English: Alter the table…, In the details…; Chinese: nàge zhǐ xiǎnshì [that one only shows] → shì xiǎnshì [is showing]). |
| UI text (button, menu, or card labels) | 20 (9) | 20 (9) | Chinese: Reset (U+91CD U+7F6E) → zhōngzhǐ (terminate, U+7EC8 U+6B62) / zhōngzhǐ (suspend, U+4E2D U+6B62) / tōngzhī (notify) (6/6 episodes); tóngyì (agree) → tǒngyī (unify); àn gōngzī (by salary) → àn gōng zìjǐ / bàngōng zìjǐ (garbled, literally “by work self” / “office work self”). English: Stay signed in → Say sign in / they signed in; Fix login bug → fix love and bug / fixed lovin' bug. **The correct spelling in this category is right there on the screen.** |
| Personal names and other proper nouns | 12 (6), plus 2 that also had a sentence split | 14 (7) | Chinese: Guō Jìng → Guō Jīng / Guō Jīn / Guō Dīng (6/6); xìngmíng tián Wáng Fāng, chéngshì tián Shànghǎi (enter Wang Fang as the name and Shanghai as the city) → xīn mín tián Wáng Fāng chéng shì tián Shànghǎi (garbled, 6/6; the entire opening “enter … as the name” was misheard. Despite identical pronunciations, both instances of tián changed from “enter” [U+586B] to “field” [U+7530], Fāng in Wáng Fāng from U+82B3 to U+65B9, and chéngshì from “city” [U+57CE U+5E02] to U+6210 U+662F); Chén Jìng → Chén Jǐng. English: Apollo → Paulo; Anna → "app". |
| Number formatting | 15 (8) | 0 | 1047 → one thousand forty-seven (English) / yī qiān sì shí qī (Chinese); 2026 → èr qiān èr shí liù (Chinese). The meaning was intact. The low success rate (4/15) reflects task difficulty (finding an order requires scrolling first; Section 9 of the evaluation report), not the numbers. |
| English capitalization, spelling, and word boundaries | 12 (5) | 3 (1) | Checkout → check out and Projects → project's were harmless; **todo → to do / "To Do." / "Do."** was not: on the file-renaming task, the executor typed "To Do" verbatim (3 episodes). |
| Function words added or omitted | 13 (6) | 0 | Missing the / a, or "and" transcribed as "to". |
| Sentence split (a mid-utterance pause creates two turns) | 29 (15), plus 3 that also had other errors | 3 | In long sentences with a pause at a comma, the first part was released to the executor and the rest was transcribed separately as the next turn. Examples: “Set up a workspace called Apollo.” plus “And finish the setup wizard.”; in Chinese, “Dǎkāi xiàngmù wénjiànjiā, zài dǎkāi lǐmiàn de èr qiān.” (Open the Projects folder, then open the two thousand…) plus “Èr shí liù wénjiànjiā.” (…twenty-six folder.) Releasing the first part early was usually harmless on its own (15/15 successes for cascade Qwen3.8), but harmful in combination with word errors. |
| Mixed Chinese and English | 0 | 0 | None of the 90 task sentences mixed Chinese and English, so this was not tested. |

By language, episodes where the meaning changed were evenly split between English and Chinese (cascade Qwen3.8: 17 English, 17 Chinese). Chinese errors clustered around UI text and personal names; English errors clustered around short words at the start and content supplied by the user (buy milk, wireless mouse, todo).

**Errors depended heavily on the recording itself.** Of 90 tasks × 2 groups = 180 task–group pairs, 146 had no meaning-changing errors in any of the 3 repetitions, 16 had errors in all 3, and only 18 had a mix of correct and incorrect results across the 3 repetitions. In other words, most word errors were characteristic of a particular recording rather than random. Section 5 checks this with other recognition models and clean recordings.

## 3. How recognition errors affected task success

Success rates by whether recognition changed the meaning (270 episodes per group):

| Text received by the executor | Cascade Qwen3.8 success | Cascade Omni success |
| --- | --- | --- |
| Exact match | 158/197 = 80% [74%, 85%] | 110/196 = 56% [49%, 63%] |
| Different wording, same meaning | 17/24 = 71% [51%, 85%] | 13/24 = 54% [35%, 72%] |
| Sentence split (first part released early) | 15/15 = 100% [80%, 100%] | 7/14 = 50% [27%, 73%] |
| Meaning changed | **2/34 = 6% [2%, 19%]** | **4/36 = 11% [4%, 25%]** |
| First-round evaluation measure: exact sentence match at the first step / mismatch | 156/195 = 80% / 36/75 = 48% | 108/189 = 57% / 26/81 = 32% |

The first-round report's “45% success with recognition errors” counted many harmless differences as errors. **Almost all episodes where recognition actually changed the meaning failed (only 2 successes in 34 episodes for cascade Qwen3.8).**

By task difficulty (cascade Qwen3.8; “correct” means an exact match or unchanged meaning):

| Difficulty | Correct | Meaning changed | Sentence split |
| --- | --- | --- | --- |
| One step | 57/57 = 100% [94%, 100%] | 1/6 | 3/3 |
| Two to three steps | 81/103 = 79% [70%, 85%] (excluding drag tasks: 81/93 = 87%) | 1/11 | 6/6 |
| Four or more steps | 24/43 = 56% [41%, 70%] | 0/11 | 6/6 |
| Time-limited | 13/18 = 72% [49%, 88%] | 0/6 | — |

## 4. How many more tasks could perfect recognition complete? (Projection)

Method: for each episode where recognition changed the meaning, we estimated its probability of success under correct recognition from the success rate of correctly recognized repetitions of the same task in the same language. If none were recognized correctly, we used the same task in the other language. If neither language had a correct repetition (all 6 English and Chinese repetitions of files_rename were misrecognized), we used the average for correctly recognized episodes at the same difficulty level. This last assumption is optimistic: files_rename scored 0/6 in all three groups and would probably still fail.

| Group | Observed | Meaning always correct (projected) | Only cases with data for the same task (conservative) |
| --- | --- | --- | --- |
| Cascade Qwen3.8 | 192/270 = 71.1% | About 215/270 = 79.7% (+23 episodes) | About 211/270 = 78.3% (+19.5 episodes) |
| Cascade Omni | 134/270 = 49.6% | About 148/270 = 54.9% (+14 episodes) | — |

This is an upper bound for perfect recognition, projected from Piper-synthesized speech. Of the 90 recordings, 16 were misrecognized at least once, and the gains are concentrated in those 16 tasks (about +3 episodes each for search_query_en, toast_undo_en, form_reset_zh, and signup_form_zh; about +2 each for todo_add_en and table_sort_zh, etc.). Tasks such as dragging and deleting a member (Guō Jìng in table_delete_zh) failed even with correct recognition and already count as 0 in the projection.

For comparison, the old default (Qwen3-Omni listening directly to audio, with no intermediate text) did better on several tasks the cascade misrecognized: form_reset_zh 3/3 (cascade Qwen3.8 0/3), table_sort_zh 3/3 (1/3), toast_undo_en 2/3 (0/3), signup_form_zh 2/3 (0/3). The model listening to audio also sees the screen and can match what sounds like “Terminate button” (Chinese: zhōngzhǐ, U+7EC8 U+6B62) to the only “Reset” button on screen (U+91CD U+7F6E). Once the cascade commits to a transcript, its executor lacks that opportunity. This is indirect evidence for letting the executor use the screen to correct recognition errors (directional only; just 3 episodes per cell).

## 5. Do word errors come from the synthesized speech or the recognizer?

On lab-gpu-c, we resynthesized the same 90 task sentences with the same two Piper voices (Piper synthesis is stochastic, so the recordings were not byte-for-byte identical to those in the first evaluation round). We then simulated the pipeline (Opus round trip at 96 kbps, a loudness threshold on 0.25-second units, one trailing silent unit, 3 unit-boundary offsets) and fed the audio to 5 recognition models. We also synthesized the same sentences with 8 Kokoro voices. See Section 2 of [x2-results.md](x2-results.md) for the full tables and conditions. Findings relevant here:

- **The simulated pipeline reproduced the scale of the first-round results.** Qwen3-ASR-1.7B got all keywords right on 239/270 = 88.5% of the simulated pipeline recordings, versus 235/270 = 87.0% for the text the executor actually received in the first round.
- **Most Chinese word errors were due to the Piper Chinese voice.** On the 20 simulated pipeline recordings in Chinese (7 sentences) where Qwen3-ASR missed keywords, **all four** other models (Whisper large-v3, Whisper large-v3 turbo, SenseVoice, Paraformer) also made errors. With the same 7 Chinese sentences synthesized by 4 Kokoro Chinese voices, Qwen3-ASR still made errors in only two categories. Overall Chinese keyword accuracy: 85.2% for Piper, 94.1% for the 3 usable Kokoro voices.
- **The remaining errors involve genuine ambiguities of sound or spelling and persist across voices.** Chinese: dàibàn (to-do, U+5F85 U+529E) → dàibàn (handle on someone's behalf, U+4EE3 U+529E) for 4/4 Kokoro Chinese voices; Reset (U+91CD U+7F6E) → zhòngzhí (plant crops) / zhōngzhǐ (terminate, U+7EC8 U+6B62) for 3/4. English: todo → To Do for 4/4 Kokoro English voices. Only context (on-screen text, the task) disambiguates these.
- **More of the English errors were attributable to the recognizer itself.** Of the 11 simulated pipeline recordings in English where Qwen3-ASR missed keywords, Whisper and SenseVoice also missed the “buy milk” sentence (Piper pronounced Add like At). Whisper large-v3 and turbo both got the rest right (goodbye, Fix login bug, todo).
- Clipping the start of the utterance at the loudness threshold had little effect. Sending the recognizer an extra 0.25 or 0.5 seconds of pre-threshold audio changed the count of recordings with all keywords correct by +2 in English and −1 to −2 in Chinese for Qwen3-ASR. This is ordinary variation due to the recognizer's sensitivity to cut points, not the recovery of clipped words (see Section 3 of x2-results.md).

## 6. How this relates to streaming recognition

- The cascade backend **does not use streaming recognition**. For every draft, `HttpTranscriber` sends the recognition service all the audio for the utterance from the first voiced unit onward in one request (`POST /v1/audio/transcriptions`). If the user resumes speaking before finishing, it discards the draft and starts over. The 2.0% character error rate in the gpu-lab report, where streaming turned Chinese càidān (menu) into “cài, dàn” (dish, but), came from a different experiment (the real-time WebSocket interface) and is unrelated to the first-round word errors. The proposed improvement of retranscribing the full utterance when silence is confirmed is already how the backend works.
- The closest issue to streaming is **sentence splitting**. Of the 22 Piper sentences with commas, the longest mid-sentence pause ranged from 0.02 to 0.36 seconds; in 6 sentences it exceeded 0.25 seconds. If a pause at a comma fills a 0.25-second silent unit, drafting begins. If the judge decides the user has finished, the draft is released another 0.25 seconds later. The rest of the sentence becomes the next turn and loses context when transcribed separately (Chinese: “èr qiān” [two thousand] plus “èr shí liù wénjiànjiā” [twenty-six folder]; English: “And fish set up wizard”). This is an end-of-turn detection problem, not a recognizer problem. Fixing it was outside the scope of this task; we note it here for those working on turn detection.
- In each episode, the audio sent for recognition starts at the first 0.25-second unit with loudness above 0.01; earlier units are discarded. A very quiet word onset in the preceding unit will be clipped. Simulation showed little impact on these recordings (only 6% of recording–offset combinations lost 30 ms or more, concentrated in a few Chinese sentences), and restoring that audio did not improve measured results (previous section).

## 7. Limitations

- All speech was synthesized with two Piper voices. Each recording was used 3 times, leaving only 90 independent samples.
- One person judged whether recognition changed the meaning and also wrote the keyword lists. The two checks corroborate each other but are not independent annotations.
- The projection assumes that correcting recognition would yield the same success rate as observed for correctly recognized episodes of the same task. It does not account for other problems that might have affected the misrecognized episodes. With 1–3 episodes per cell, only the rough magnitude is informative.
- We analyzed only the two cascade groups. The old default listened directly to audio and produced no transcript, so it cannot be compared on the same basis.
