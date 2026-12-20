# Red team voices: the voice bank, conversational speech, acoustics, and validation against human recordings

[Red team / blue team overview](redteam.md) · [Judging](redteam-judge.md) · [Recognition error analysis](x2-asr-errors.md) · [Recognition improvements and human vs. synthetic speech](x2-results.md)

2026-12-18. The code is in `server/tools/voices/` on branch `rtvoice` (based on `sd-server` at `668a8a3`). The validation scripts, raw results, and logs are outside the repository in `~/workspace/gpu-lab/rtvoice/`.

## 1. Findings

1. **The voice bank is complete.** It has 177 voices: 54 Piper, 16 Kokoro, 41 Qwen3-TTS, 30 VoxCPM2, and 18 ElevenLabs voices each available through both v3 and Flash. It includes female and male voices in English and Chinese. English has 19 accent groups (US, England, Northern England, Scotland, Ireland, Australia, New Zealand, South Africa, Canada, India, and native speakers of Chinese, Japanese, Korean, Vietnamese, Spanish, German, Russian, Arabic, and Hindi). Chinese has 8 (standard Mandarin, Beijing, Sichuan, Guangdong, Northeast China, Shandong, Taiwan, and Singapore). Of these, 116 are eligible for default sampling (open source, no known license conflict, and no failures that disqualified them in validation). The interface follows the agreed conventions, with `spoken()`, `prefetch()`, remote serving, and pregeneration tools added.
2. **How well can the voices stand in for human speakers?** We compared 934 public recordings of people reading aloud in different accents with about 6,400 synthetic readings of the same sentences, using one recognizer, Qwen3-ASR-1.7B.
   - **Clean synthetic speech was generally easier to recognize.** Average error rates across the accent groups each engine covered were 1.4–3.3 percentage points below the human rates.
   - **With simulated laptop acoustics, most accent groups were “close” to the original human recordings.** Volunteers recorded themselves in their own rooms on their own devices, so the fair comparison is synthetic speech with `laptop_office` (or `cafe`) versus unmodified human recordings. On that basis, Qwen3-TTS clones were close in 6–7/10 groups, Piper in 7/12 (office), Kokoro in 4/6 (cafe), and ElevenLabs v3 in 6/11. **The red team should use at least `laptop_office` by default.**
   - **Same speaker:** We cloned a volunteer's voice from one clip and synthesized other sentences that volunteer had read. Recognition error rates differed from the speaker's own by only 0.3–0.7 percentage points (40 pairs, 12 speakers, Chinese; intervals include 0; indicative only).
   - **Strongly accented non-native English remains out of reach.** For English spoken by native Chinese speakers and by non-native speakers from East Asia, commercial and open-source engines alike were too easy to recognize (synthetic 0%–4.4% vs. human 7%–9%). Cloning, explicit “strong accent” design prompts, and the ElevenLabs library's “Chinese-accented English” all had the same problem: the models normalized pronunciation. Only Piper's L2-ARCTIC voices, trained on recordings of non-native speakers, came close. The data license is noncommercial, their weight is 0, and **whether internal testing is permitted remains unresolved**.
   - **The same noise degraded recognition of human speech much more.** Adding office noise to both sides raised the human error rate from 4.2% to 11.5% in Chinese and from 5.8% to 9.6% in English. Synthetic rates barely changed. To simulate a person in a given environment, use the next heavier noise profile for synthetic speech.
   - **Unusable:** ElevenLabs Flash in Chinese (mispronounced characters, 12%–21% character error rate vs. just 3%–6% for the same voices on v3) and clones made from poor references (mumbling and garbled readings; removed).
3. **Engine comparison.** Qwen3-TTS designed voices and Kokoro in English had the highest predicted naturalness scores (UTMOS, 4.3–4.4); human recordings had the lowest (2.3–2.7). This score measures how much speech sounds like a studio recording, not how much it sounds like a real user. Piper took 0.06–0.15 seconds per sentence on the local CPU and Kokoro 0.13 seconds on a GPU. Time to first streaming chunk was 0.19 seconds for ElevenLabs Flash and 0.42–0.72 seconds for v3. Qwen3-TTS and VoxCPM2 took 2–4 seconds per sentence on an L4, requiring advance or batched synthesis.
4. **Recommended default mix.** Allocate open-source voices by accent group, then split each group equally among engine families ([Section 8](#8-recommended-default-mix)). ElevenLabs is not sampled by default. Select v3 by ID for emotion or maximum naturalness and Flash for low-latency English interruptions. Do not use Flash for Chinese.
5. **Conversational speech and acoustics.** Fillers, repetitions, false starts, mid-sentence pauses, and emotion are implemented and reproducible. Emotion is native in v3; other engines adjust rate, pauses, and volume according to a table. Five acoustic profiles use public impulse responses and noise recordings. **The conversational features have not been compared with spontaneous human speech.** We found no suitably licensed spontaneous speech data with accent information. We can claim implementation, not realism.
6. **Chinese characters with multiple readings ([Section 12](#12-pronunciation-ambiguous-characters-and-self-checks)).** Piper's Chinese huayan voice uses espeak's Mandarin rules without contextual disambiguation. In 76 UI commands, it misread 19 of 69 checkable occurrences of words with ambiguous characters (28%; e.g., the first syllable of *chóngzhì*, “reset,” came out as *zhòng*). Kokoro misread 16 (23%); chaowen and xiao_ya, which use g2pW for disambiguation, misread 6 (9%). For these 8 voices, synthesis now substitutes single-reading characters with the same sound and tone (e.g., in “reset,” replace the character for “again” with the homophone for “insect”). All substituted readings passed the front-end check. Only “template” and “stuck” lacked substitutes. A post-synthesis pronunciation check is also on by default: local Whisper transcribes the clip, and missing keywords trigger a retry, a voice change, or rejection. Measuring mispronunciations for Qwen3-TTS, VoxCPM2, and ElevenLabs requires a GPU. **Those measurements were still pending because gcloud authentication had expired.**
7. Machine time was 2 hours 33 minutes (10-hour cap); final state: TERMINATED. The ElevenLabs task ledger recorded about 63,622 characters (150,000 cap).

## 2. Usage

```python
import random
from voices import Style, VoiceBank, apply_acoustics, PROFILES

bank = VoiceBank.load()                                   # Only voices from engines available here
rng = random.Random(seed)
voice = bank.sample("zh", rng, accent="sichuan")          # Weighted; get() can still fetch zero-weight voices
style = Style(rate=1.1, disfluency=0.4, emotion="impatient")
# Chinese input: bǎ shēnsè móshì dǎkāi (English gloss: “Turn on dark mode”)
text = "\U0000628a\U00006df1\U00008272\U00006a21\U00005f0f\U00006253\U00005f00"
said = voice.spoken(text, style)                          # Log the actual wording, including fillers such as “um”
audio = voice.synthesize(text, style)                     # float32, 16 kHz, mono
heard = apply_acoustics(audio, "laptop_office", rng)      # About 0.1 s longer than the input (reverb tail)
```

- **Cache:** Each segment is cached in `$VOICES_HOME/cache/<engine>/` (default home: `~/.cache/opendive/voices`). The key consists of the engine, voice, parameters, segment text, native engine rate, and native engine emotion. The voice, text, and style determine the random seed for conversational rewrites. The same sentence in the same style always yields the same audio for regression replay. Volume and non-native rate adjustments happen after caching.
- **Batch pregeneration:** `python -m voices.pregen --lines common --voices ID,ID --styles plain,hesitant,impatient [--out DIR]`. `--lines common` uses `voices/lines.json` (30 common interruptions in each language; English glosses include “Wait a second,” “Not this one,” and “Hurry up”). `--lines tasks` covers all closed-loop task utterances. You can also supply your own JSON. Engines with a batch interface (Qwen3-TTS) automatically synthesize in batches. For ElevenLabs, the tool counts uncached characters first, refuses to run if that would exceed the ledger budget or remaining account balance, and prints account usage before and after the run.
- **Remote GPU engines:** Run `python -m voices.serve --port 8790` in a GPU environment with qwen-tts / voxcpm installed. Set `VOICES_SERVER=http://HOST:8790` on the client. `VoiceBank.load()` connects to engines available on the server but not locally; the cache stays local.
- **Acoustic assets:** `python -m voices.fetch` downloads SLR28 (1.3 GB) and five DEMAND scenes (about 470 MB) and produces about 53 MB of impulse responses and noise in `$VOICES_HOME/acoustics/`.
- **ElevenLabs:** The key is read only from `~/.config/elevenlabs/api-key`; without that file, the engine is not listed. Each request's character count goes into `$VOICES_HOME/elevenlabs/usage.jsonl`. Requests beyond `ELEVENLABS_CHAR_BUDGET` (default 150000) are rejected outright. Network timeouts and 409, 429, and 5xx responses trigger up to 4 automatic retries, without duplicate ledger charges for retries. `engine.stream()` returns 16 kHz audio in chunks; `render()` is non-streaming.
- **Pronunciation self-check:** `voice.check(text, style)` returns `passed`, the recognizer's transcript `heard`, the `keywords` to check, words not heard (`missing`), and the number of `attempts`. Log it alongside `voice.spoken()`. If the check fails, `bank.say(voice, text, style, rng)` tries other voices with the same accent. If none pass, it raises `Unpronounceable` (discard or rephrase the sentence). The check defaults to on when `faster-whisper` is installed. Disable it with `VOICES_CHECK=off` or `VoiceBank.load(check=False)`. Configure the recognizer with `VOICES_CHECK_MODEL` (default large-v3-turbo) and `VOICES_CHECK_DEVICE` (default automatic, using a GPU if available).
- **Dependencies:** None were installed in the shared venv, so the test that performs actual synthesis skips automatically. Piper requires `piper-tts`; its Chinese voices also need `unicode_rbnf sentence_stream transformers` and `pip install --no-deps g2pw`. Kokoro requires `kokoro "misaki[zh,en]"`; with newer torch versions, uninstall `spacy-curated-transformers curated-transformers curated-tokenizers` because they use the removed `torch.jit.script`. Qwen3-TTS needs `qwen-tts` and a GPU. VoxCPM2 needs `voxcpm`, a GPU, torch 2.8, and Python headers (`python3.12-dev`, required by torch.compile).

## 3. Voice bank

`server/tools/voices/bank.json` contains 177 voices. Four more voices cloned from 2 bad reference clips were removed (see [Section 7](#7-validation-against-human-recordings)). Each entry specifies the engine, language, accent, gender, age range, sampling weight, parameters, and source.

| Engine | English F/M | Chinese F/M | Notes |
| --- | --- | --- | --- |
| Piper | 22 / 29 | 2 / 1 | Real-time on the local CPU. VCTK and CMU ARCTIC multispeaker models cover Indian, Australian, New Zealand, South African, Irish, Scottish, and Canadian accents. The 24 non-native L2-ARCTIC speakers (native Chinese, Korean, Vietnamese, Arabic, Hindi, and Spanish speakers) have weight 0 because the data license is noncommercial. |
| Kokoro-82M | 6 / 5 | 2 / 3 | US and British English; also Hindi, Chinese, and Japanese voices with English pronunciation rules for an “accented” timbre. |
| Qwen3-TTS 1.7B | 9 / 11 | 9 / 12 | 20 clones from human references (two speakers per accent group), 11 presets (including Sichuan's Eric, Beijing's Dylan, Japan's Ono_Anna and Korea's Sohee speaking English), and 10 text-designed voices (female voices from Sichuan, Guangdong, Northeast China, and Shandong; English with Chinese, Japanese, Korean, Spanish, German, and Russian accents). |
| VoxCPM2 | 6 / 8 | 7 / 9 | The same cloning and design references as Qwen3-TTS. |
| ElevenLabs v3 | 6 / 6 | 2 / 4 | Official default voices (US, British, Australian) and shared voices (Indian English; English with Chinese, Japanese, Korean, Spanish, and German accents; standard Mandarin, Beijing, Sichuan, Taiwan, Singapore). |
| ElevenLabs Flash v2.5 | 6 / 6 | 2 / 4 | The same 18 voices as above. |

By accent (counts include voices with weight 0):

| Language | Accent | Engines and voice counts |
| --- | --- | --- |
| English | US | Piper 9, Kokoro 4, Qwen3-TTS 4, VoxCPM2 2, ElevenLabs 2+2 |
| English | England / Northern England / Scotland / Ireland | Piper 1/1/3/2, Kokoro 2, Qwen3-TTS 2, VoxCPM2 2, ElevenLabs 1+1 |
| English | Australia / New Zealand / South Africa / Canada | Piper 2/1/2/2, ElevenLabs 1+1 (Australia) |
| English | India | Piper 4, Kokoro 2, Qwen3-TTS 2, VoxCPM2 2, ElevenLabs 2+2 |
| English | Native Chinese speakers | Piper 4 (weight 0), Kokoro 2, Qwen3-TTS 5, VoxCPM2 3, ElevenLabs 2+2 |
| English | Japanese / Korean / Vietnamese | Kokoro 1, Qwen3-TTS 2/2, VoxCPM2 1/1, ElevenLabs 1+1 / 1+1, Piper Korean 4 and Vietnamese 4 (weight 0) |
| English | Spanish / German / Russian / Arabic / Hindi | Qwen3-TTS and VoxCPM2 each have 1 per accent (Spanish, German, Russian), ElevenLabs 1+1 each for Spanish and German, Piper 4 Spanish, 4 Arabic, and 4 Hindi (weight 0) |
| Chinese | Standard Mandarin | Piper 3, Kokoro 5, Qwen3-TTS 3, ElevenLabs 1+1 |
| Chinese | Beijing / Sichuan / Guangdong / Northeast China / Shandong / Taiwan | Qwen3-TTS 3/4/3/3/3/2, VoxCPM2 2/3/3/3/3/2, ElevenLabs Beijing 1+1, Sichuan 1+1, Taiwan 2+2 |
| Chinese | Singapore Mandarin | ElevenLabs 1+1 |

Cloning references (`voices/refs/`, 30 clips, about 2 MB, individual sources in `refs/SOURCES.json`): We selected speakers from the Common Voice 17.0 test split **who were not in the validation sample**. For each group, we chose the cleanest 4–10 second clips by signal-to-noise ratio, aiming for one male and one female speaker. For English spoken by native Chinese speakers, we used two speakers from the speechocean762 training split, with no speaker overlap with the test split used for validation. The other 10 clips came from text prompts to Qwen3-TTS VoiceDesign and involved no human speakers. No public figures' voices were used.

## 4. Conversational speech (Style)

`Style(rate, disfluency, emotion, volume)` first rewrites the text into what will actually be spoken (available through `voice.spoken()`), then synthesizes it in segments with silence between them. The voice, text, rate, disfluency level, and emotion determine the rewrite seed. Identical inputs always produce identical wording and pauses, so regression replays use the same audio. Chinese examples below are romanized or glossed in English.

| Feature | Method | Approximate frequency at d=1 |
| --- | --- | --- |
| Sentence-initial fillers | English: uh / um / so / okay so / hmm; Chinese: *en / e / nage / jiushi / en nage*. Lowercase the original first word in English. | 70% per sentence |
| Mid-sentence fillers | English: uh / um / er / like / you know / I mean; Chinese: *en / e / nage / jiushi / zhege / ranhou*. Insert commas on both sides. | 22% per word boundary |
| Repetition | Repeat one short English word (“the the”) or one or two Chinese characters (*qǐng diǎn, qǐng diǎn yíxià*, “please click, please click once”). | 50% per sentence |
| False start (self-correction) | Speak the first one to three words, break off, then start over (“Open the— Open the settings”; *dǎkāi… dǎkāi shèzhì*, “Open… open settings”). | 40% per sentence |
| Mid-sentence pause | Split the sentence partway through. End the first segment with “...” / “……” to elicit unfinished intonation, then insert 0.3–1.4 seconds of silence. | 50% per sentence, plus 12% per boundary |

- Chinese segmentation uses no word tokenizer. It splits on punctuation and common cue words (*bǎ / zài / dào / gěi / diǎn / dǎkāi / zhǎo / xuǎn / gǎichéng / jiào / de / zài* “again” */ ránhòu / lǐmiàn*). Fillers go after a cue, as in *ránhòu bǎ, en, shēnsè móshì dǎkāi* (“Then, um, turn on dark mode”).
- Content-level slips (Chinese gloss: “Click the red one, no, the blue one”), wrong button names, and switching between Chinese and English are tactics. The red team's decision layer writes them into the text; this component does not.

**Rate:** Piper (`length_scale`), Kokoro (`speed`), and ElevenLabs Flash (`voice_settings.speed`, 0.7–1.2, with additional time stretching outside that range) use native controls. ElevenLabs v3, Qwen3-TTS, and VoxCPM2 have no reliable rate parameter, so WSOLA (waveform-similarity overlap-add) adjusts duration after synthesis without changing pitch.

**Emotion:** ElevenLabs v3 is the only engine with native support, via square-bracket audio tags (`[impatient] Hurry up.`). The other engines use text rewrites and audio assembly according to this table:

| emotion | Rate | Pauses | Volume | Disfluency level |
| --- | --- | --- | --- | --- |
| impatient | ×1.15 | ×0.5 | ×1.1 | −0.2 |
| hesitant | ×0.88 | ×1.6 | ×0.9 | +0.35 (even when disfluency=0) |
| annoyed | ×1.05 | ×0.7 | ×1.15 | 0 |
| confused | ×0.92 | ×1.3 | ×1.0 | +0.25 |
| excited | ×1.1 | ×0.7 | ×1.1 | 0 |
| tired | ×0.85 | ×1.4 | ×0.85 | +0.1 |
| calm | ×0.95 | ×1.0 | ×1.0 | 0 |

By convention, engines that do not support an emotion ignore its name if it is not in the table.

## 5. Acoustic environments (apply_acoustics)

Processing order: normalize speech to −26 dBFS → convolve with a room impulse response chosen by distance → add scene noise (apply the microphone frequency response before setting the noise level by signal-to-noise ratio) → add microphone self-noise (−72 dBFS) → apply laptop automatic gain control → soft-limit the signal. All random choices use the caller's `rng`, so the same seed gives human and synthetic recordings the same room, noise segment, and microphone.

| Profile | Source distance | Noise | Signal-to-noise ratio | Mic response | Automatic gain | Use |
| --- | --- | --- | --- | --- | --- | --- |
| clean | — | — | — | — | — | Return the input unchanged |
| laptop_quiet | 0.4–0.8 m | Quiet living room (DEMAND DLIVING) | 32–42 dB | Yes | Yes | Speaking to a laptop at home |
| laptop_office | 0.4–0.8 m | Office, meeting room (OOFFICE, OMEETING) | 14–24 dB | Yes | Yes | Open-plan office |
| cafe | 0.4–0.8 m | Cafeteria, restaurant (PCAFETER, PRESTO, including speech babble) | 6–14 dB | Yes | Yes | Cafe |
| far_field | 2.0–4.5 m | Living room or office | 22–30 dB (relative to the distant speaker's own voice) | Yes | No | Bystander interruption: 10–16 dB below the near speaker. Do not boost it again before mixing into the main audio. |

- **Room impulse responses:** Simulated small rooms from OpenSLR SLR28 (image-source method; length and width 1–10 m, height 2–5 m). We kept only rooms with both horizontal dimensions at least 2.5 m and an absorption coefficient no greater than 0.5. We inferred source distance from direct-path delay and sampled 40 responses per 0.5 m bin from 0 to 5 m, for 399 in total. Median reverberation time was about 0.26 seconds (10th–90th percentiles: 0.16–0.36 seconds), typical of ordinary offices and living rooms.
- **Microphone frequency response:** A parametric model of a laptop MEMS microphone and the opening in its housing: a fourth-order high-pass filter at 120–260 Hz, a 2–6 dB resonance at 2.5–4.5 kHz, and roll-off above 5.5–7 kHz. Parameters are drawn randomly each time. This is an unverified model, not measured laptop microphone data; we found no suitably licensed public measurements.
- **Automatic gain control:** Frames are 10 ms, the target is −23 to −19 dBFS, and the gain range is −12 to +24 dB. Gain falls quickly when the signal grows louder (50% of the gap per frame) and rises slowly when it gets quieter (1.2% per frame, a time constant of about 0.8 seconds). Noise gradually rises after speech stops, producing the “breathing” audible on real laptops.
- **Not simulated:** Browser and OS noise suppression and echo cancellation (probably enabled for most users, so these noise profiles are harder than reality), Opus encoding (already part of the closed loop), and localized sources such as keyboards and fans.

**Note for the red team:** During pauses in `cafe` and `laptop_office`, automatic gain raises the noise to between −26 and −35 dBFS, above the closed-loop loudness threshold of 0.01 (−40 dBFS). The blue team's “someone is speaking” detector will keep firing. This is realistic, not a malfunction.

## 6. Engine selection survey

We screened open-source cloning models for licensing that permits internal tests, naturalness, Chinese and accent support, and the ability to run on a single 24 GB L4 (public information as of 2026-12):

| Model | License | Standing in published evaluations | Chinese dialects and accents | Decision |
| --- | --- | --- | --- | --- |
| Qwen3-TTS-12Hz-1.7B (Base for cloning, CustomVoice for presets, VoiceDesign for text-described voices) | Apache-2.0 | Highest UTMOSv2 (automatically scored naturalness) in a third-party evaluation | Presets include Sichuan (Eric) and Beijing (Dylan); VoiceDesign accepts text descriptions of accents | **Selected** |
| VoxCPM2 (2B) | Apache-2.0; impersonation and fraud prohibited | Higher speaker similarity than Qwen3-TTS and F5-TTS in the dots.tts report | 9 dialects (including Sichuan, Cantonese, Wu, and Northeastern), 30 languages | **Selected** |
| Fun-CosyVoice3-0.5B | Apache-2.0, but the model card says “for academic demonstration only” | Among the best for character error rate and similarity | 18 or more dialects and accents | Not selected: commercial use unclear given the academic-use statement; installation requires conda and Python 3.10 |
| IndexTTS2 | Custom bilibili license | Best emotion cloning | Chinese and English | Not selected: license restrictions need clarification |
| F5-TTS | MIT code, CC BY-NC weights (trained on Emilia) | Prone to failure on long sentences | — | Not selected: noncommercial |
| Fish-Speech / OpenAudio S1-mini, Spark-TTS, MaskGCT, Llasa | Mostly CC BY-NC(-SA) weights | — | — | Not selected: noncommercial |

Sources: the VoxCPM2 and Qwen3-TTS Hugging Face model cards; “Iterate to Differentiate” (arXiv 2603.24430); the dots.tts technical report (arXiv 2606.07080); Raon-OpenTTS (arXiv 2605.20830); and cekura.ai's open-source TTS license list. These evaluations used standard read-speech datasets. They do not establish whether the voices resemble real people talking to a computer. [Section 7](#7-validation-against-human-recordings) reports our own validation.

We integrated ElevenLabs `eleven_v3` (most expressive, with audio tags) and `eleven_flash_v2_5` (low latency on the order of 75 ms, half price). The documentation also lists the `eleven_v4` family, which was outside the assignment and was not integrated.

## 7. Validation against human recordings

### Method

- **Human recordings (all public, with licenses permitting use):** We used accent-labeled clips from the Common Voice 17.0 test split (CC0, via the Hugging Face mirror fsicoli/common_voice_17_0). English groups used volunteers' self-reported accents: US, England, Australia, Canada, India and South Asia, South Africa, Ireland, Scotland, non-native speakers from East and Southeast Asia, and non-native speakers from Europe. Chinese groups used self-reported birthplace: Beijing/Tianjin/Hebei, Sichuan/Chongqing, Guangdong/Hong Kong, the three northeastern provinces, Shandong, and unlabeled. The Taiwan group used speakers born in Taiwan from the zh-TW test split. For English spoken by native Chinese speakers, we used adults in the speechocean762 test split (CC BY 4.0). We randomly sampled 60 clips per group, using all available clips for smaller groups and limiting each speaker to one clip where possible. We kept only clips with at least 2 upvotes and 0 downvotes. Volunteers read Wikipedia sentences on their own computers or phones. **This is read speech, not commands addressed to a computer.** Recording conditions varied widely, which matters for the comparisons below.
- **Synthesis:** Each voice read the same texts as its accent group (40 sentences per voice for Piper, Kokoro, Qwen3-TTS, and ElevenLabs; 20 for the slower VoxCPM2). This paired human and synthetic recordings by sentence. Traditional Chinese text was converted to simplified Chinese before synthesis.
- **Recognition:** Qwen3-ASR-1.7B, the same model and revision (`7278e1e`) as in the closed loop, with automatic language detection, greedy decoding, and no context. We used the qwen-asr package's transformers backend. The closed loop uses SGLang-Omni with the same weights and decoding, though there may be very small numerical differences. Recognition shared the single L4 on lab-gpu-f with synthesis. This did not affect recognition accuracy, but speed figures from the shared run are not meaningful.
- **Metrics:** Word error rate for English and character error rate for Chinese. We removed punctuation, converted traditional to simplified Chinese, and did not normalize how numbers were written. For each group we divided total errors by total reference words or characters. We used Wilson intervals for the proportion of sentences with any error. Four error classes were tracked: similar-sounding substitutions (including Chinese syllables differing only in tone and English words with the same consonant skeleton), other substitutions, deletions, and insertions.
- **Criteria for similarity:** For the same set of sentences, we computed synthetic error rate minus human error rate and a 95% interval by bootstrapping sentences (2000 resamples). We called a result “close” if the interval included 0 and the absolute difference was less than half the human error rate. An interval entirely below 0 meant “easier” (synthetic speech was easier to recognize), and one entirely above 0 meant “harder”; all other cases were “inconclusive.” Two supplementary measures were Jensen–Shannon (JS) divergence between error-type distributions (0 for identical proportions, 1 for completely different ones) and rank correlation of per-sentence error rates (whether sentences that were difficult for human recordings were also difficult for synthetic speech).
- **Acoustics:** We ran the human recording and every synthetic reading of a given sentence through `apply_acoustics` with the same random seed (same room, noise segment, and microphone parameters). We compared two conditions: applying the same profile to both sides, and applying it only to synthetic speech while leaving the human recording unchanged. The original human recordings already captured the volunteers' devices and environments; processing them again adds a second layer.

### Human baseline (clean, Qwen3-ASR-1.7B)

| Group | Clips | Error rate | Sentences with errors [Wilson 95%] | Error types: similar-sounding / other substitution / deletion / insertion |
| --- | --- | --- | --- | --- |
| en/au | 50 | 3.3% | 20% [11, 33] | 0.25 / 0.50 / 0.19 / 0.06 |
| en/ca | 60 | 4.1% | 27% [17, 39] | 0.42 / 0.38 / 0.04 / 0.17 |
| en/gb | 60 | 4.1% | 22% [13, 34] | 0.25 / 0.46 / 0.25 / 0.04 |
| en/gb_scottish | 24 | 6.1% | 33% [18, 53] | 0.36 / 0.57 / 0.00 / 0.07 |
| en/ie | 21 | 5.4% | 38% [21, 59] | 0.33 / 0.50 / 0.08 / 0.08 |
| en/in | 60 | 5.0% | 30% [20, 43] | 0.21 / 0.55 / 0.14 / 0.10 |
| en/l2_east_asian | 60 | 6.8% | 47% [35, 59] | 0.20 / 0.63 / 0.07 / 0.10 |
| en/l2_eu | 45 | 6.8% | 38% [25, 52] | 0.33 / 0.47 / 0.10 / 0.10 |
| en/l2_zh | 60 | 10.4% | 30% [20, 43] | 0.11 / 0.79 / 0.04 / 0.06 |
| en/us | 60 | 6.6% | 33% [23, 46] | 0.10 / 0.54 / 0.21 / 0.15 |
| en/za | 32 | 4.4% | 28% [16, 45] | 0.40 / 0.53 / 0.07 / 0.00 |
| zh/beijing | 60 | 4.9% | 38% [27, 51] | 0.65 / 0.33 / 0.00 / 0.03 |
| zh/cantonese | 60 | 6.3% | 45% [33, 58] | 0.68 / 0.32 / 0.00 / 0.00 |
| zh/northeast | 59 | 2.5% | 27% [17, 40] | 0.74 / 0.17 / 0.04 / 0.04 |
| zh/shandong | 60 | 3.6% | 32% [21, 44] | 0.76 / 0.24 / 0.00 / 0.00 |
| zh/sichuan | 43 | 3.7% | 28% [17, 43] | 0.54 / 0.38 / 0.08 / 0.00 |
| zh/taiwan | 60 | 5.1% | 15% [8, 26] | 0.43 / 0.48 / 0.00 / 0.09 |
| zh/unlabeled | 60 | 3.2% | 30% [20, 43] | 0.68 / 0.26 / 0.00 / 0.06 |

- Similar-sounding substitutions accounted for 60%–70% of Chinese errors. For example, *fǎnyìng* “reaction” became *fǎnyìng* “reflection,” a homophone written with a different final character. This agrees with the first evaluation's findings on Piper. Other substitutions predominated in English.
- The regional Chinese groups differed little in error rate (2.5%–6.3%), with most intervals overlapping. Common Voice volunteers were reading aloud, generally without strong accents. The difficult groups were native Chinese speakers reading English (speechocean762, 10.4%) and non-native English speakers from East Asia and Europe (6.8%).
- The US group (6.6%) was harder than the England group (4.1%) because of recording conditions, not accent. The US sample included several clips recorded with poor equipment and high background noise. This matters for later comparisons: **a substantial part of the difficulty of human recordings comes from equipment and environment, not just accent.**

### Engine by accent group (paired on the same sentences)

Difference = synthetic error rate minus human error rate, in percentage points. Brackets give 95% intervals from sentence-level bootstrapping. The `laptop_office` columns compare synthetic speech with the laptop office profile against the original human recordings; only the synthetic side was processed.

| Engine | Accent group | Texts | Readings | Human error rate | Synthetic error rate (clean) | Difference (clean) [95%] | Result | Synthetic error rate (laptop_office) | Difference vs. original human [95%] | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| elevenlabs-flash | au | 40 | 40 | 3.7 | 2.1 | -1.6 [-3.9, 0.5] | close | 1.9 | -1.9 [-4.3, 0.5] | inconclusive |
| elevenlabs-v3 | au | 40 | 40 | 3.7 | 1.9 | -1.9 [-4.8, 0.6] | inconclusive | 2.1 | -1.6 [-4.2, 0.8] | close |
| piper | au | 40 | 120 | 3.7 | 4.9 | 1.2 [-1.1, 3.6] | close | 5.4 | 1.7 [-0.9, 4.2] | close |
| elevenlabs-flash | beijing | 40 | 40 | 5.7 | 20.7 | 15.0 [9.2, 21.3] | harder | 22.3 | 16.6 [11.0, 22.9] | harder |
| elevenlabs-v3 | beijing | 40 | 40 | 5.7 | 3.1 | -2.6 [-5.2, -0.5] | easier | 3.1 | -2.6 [-5.1, -0.6] | easier |
| qwen3tts:clone | beijing | 40 | 80 | 5.7 | 3.2 | -2.5 [-5.2, -0.4] | easier | 3.6 | -2.1 [-4.8, 0.1] | close |
| qwen3tts:preset | beijing | 40 | 40 | 5.7 | 3.1 | -2.6 [-5.7, 0.2] | close | 2.7 | -2.9 [-5.9, -0.5] | easier |
| voxcpm2:clone | beijing | 20 | 40 | 8.2 | 2.7 | -5.4 [-10.0, -1.3] | easier | 2.5 | -5.6 [-10.2, -1.6] | easier |
| piper | ca | 40 | 80 | 5.8 | 3.7 | -2.1 [-4.5, -0.3] | easier | 6.1 | 0.3 [-2.1, 2.7] | close |
| qwen3tts:clone | cantonese | 40 | 80 | 6.0 | 3.1 | -2.8 [-5.0, -1.1] | easier | 3.2 | -2.7 [-4.9, -0.7] | easier |
| qwen3tts:design | cantonese | 40 | 40 | 6.0 | 2.7 | -3.3 [-5.5, -1.4] | easier | 2.8 | -3.1 [-5.2, -1.3] | easier |
| voxcpm2:clone | cantonese | 20 | 40 | 7.8 | 3.8 | -4.1 [-8.0, -1.5] | easier | 3.8 | -4.1 [-8.1, -1.3] | easier |
| voxcpm2:design | cantonese | 10 | 10 | 5.8 | 3.8 | -1.9 [-4.5, 0.0] | close | 4.3 | -1.4 [-3.8, 0.0] | close |
| elevenlabs-flash | gb | 40 | 40 | 3.2 | 1.5 | -1.7 [-3.6, 0.0] | inconclusive | 2.2 | -1.0 [-2.4, 0.2] | close |
| elevenlabs-v3 | gb | 40 | 40 | 3.2 | 1.5 | -1.7 [-3.8, 0.0] | inconclusive | 1.7 | -1.5 [-3.5, 0.0] | close |
| kokoro | gb | 40 | 80 | 3.2 | 2.0 | -1.2 [-2.8, 0.2] | close | 2.2 | -1.0 [-2.7, 0.6] | close |
| piper | gb | 40 | 80 | 3.2 | 2.9 | -0.4 [-1.9, 0.9] | close | 3.5 | 0.2 [-1.4, 1.7] | close |
| qwen3tts:clone | gb | 40 | 80 | 3.2 | 2.2 | -1.0 [-2.7, 0.6] | close | 2.4 | -0.9 [-2.4, 0.6] | close |
| voxcpm2:clone | gb | 20 | 40 | 4.8 | 3.1 | -1.7 [-4.3, 0.5] | close | 4.3 | -0.5 [-3.4, 2.6] | close |
| piper | gb_scottish | 24 | 72 | 6.1 | 5.2 | -0.9 [-4.2, 2.1] | close | 8.1 | 2.0 [-1.2, 5.5] | close |
| piper | ie | 21 | 42 | 5.4 | 4.5 | -0.9 [-2.7, 0.6] | close | 4.1 | -1.4 [-3.0, 0.0] | close |
| elevenlabs-flash | in | 40 | 80 | 3.9 | 3.0 | -0.9 [-2.8, 0.8] | close | 3.5 | -0.4 [-2.1, 1.0] | close |
| elevenlabs-v3 | in | 40 | 80 | 3.9 | 3.8 | -0.1 [-2.1, 1.6] | close | 4.2 | 0.3 [-1.6, 1.9] | close |
| kokoro | in | 40 | 80 | 3.9 | 3.6 | -0.3 [-2.3, 1.7] | close | 4.2 | 0.3 [-1.8, 2.2] | close |
| piper | in | 40 | 320 | 3.9 | 3.8 | -0.1 [-1.9, 1.3] | close | 6.6 | 2.7 [0.4, 4.9] | harder |
| qwen3tts:clone | in | 40 | 80 | 3.9 | 3.8 | -0.1 [-1.8, 1.4] | close | 9.4 | 5.5 [1.7, 10.4] | harder |
| voxcpm2:clone | in | 20 | 40 | 2.4 | 6.8 | 4.4 [0.8, 9.3] | harder | 13.0 | 10.7 [3.1, 21.8] | harder |
| elevenlabs-flash | l2_east_asian | 40 | 80 | 7.4 | 2.0 | -5.3 [-8.7, -2.6] | easier | 2.0 | -5.3 [-8.6, -2.7] | easier |
| elevenlabs-v3 | l2_east_asian | 40 | 80 | 7.4 | 2.0 | -5.3 [-8.8, -2.5] | easier | 1.8 | -5.6 [-9.2, -2.6] | easier |
| kokoro | l2_east_asian | 40 | 40 | 7.4 | 2.3 | -5.1 [-8.7, -2.1] | easier | 2.8 | -4.6 [-8.2, -1.6] | easier |
| piper | l2_east_asian | 40 | 320 | 7.4 | 5.1 | -2.3 [-5.5, 0.1] | close | 7.1 | -0.3 [-3.5, 2.5] | close |
| qwen3tts:design | l2_east_asian | 40 | 80 | 7.4 | 2.5 | -4.8 [-8.4, -1.9] | easier | 2.7 | -4.7 [-8.2, -1.8] | easier |
| qwen3tts:preset | l2_east_asian | 40 | 80 | 7.4 | 3.6 | -3.8 [-7.5, -0.5] | easier | 3.6 | -3.8 [-7.6, -0.3] | easier |
| voxcpm2:design | l2_east_asian | 10 | 20 | 6.7 | 0.0 | -6.7 [-14.3, -1.1] | easier | 0.0 | -6.7 [-14.3, -1.1] | easier |
| elevenlabs-flash | l2_eu | 40 | 80 | 6.6 | 3.7 | -2.9 [-5.9, -0.4] | easier | 4.6 | -2.0 [-5.1, 0.6] | close |
| elevenlabs-v3 | l2_eu | 40 | 80 | 6.6 | 3.3 | -3.3 [-6.3, -0.6] | easier | 4.3 | -2.3 [-5.1, 0.3] | close |
| piper | l2_eu | 40 | 320 | 6.6 | 7.5 | 0.9 [-2.0, 3.9] | close | 10.7 | 4.0 [0.5, 7.6] | harder |
| qwen3tts:design | l2_eu | 40 | 120 | 6.6 | 3.0 | -3.7 [-6.1, -1.6] | easier | 3.1 | -3.5 [-5.9, -1.4] | easier |
| voxcpm2:design | l2_eu | 10 | 30 | 10.4 | 1.4 | -9.0 [-14.6, -3.1] | easier | 1.7 | -8.7 [-14.4, -2.4] | easier |
| elevenlabs-flash | l2_zh | 40 | 80 | 9.4 | 1.5 | -7.9 [-15.3, -2.2] | easier | 1.5 | -7.9 [-15.4, -2.1] | easier |
| elevenlabs-v3 | l2_zh | 40 | 80 | 9.4 | 0.8 | -8.6 [-15.9, -3.1] | easier | 1.3 | -8.1 [-15.4, -2.5] | easier |
| kokoro | l2_zh | 40 | 80 | 9.4 | 2.9 | -6.6 [-14.0, -0.5] | easier | 4.4 | -5.1 [-12.4, 0.7] | inconclusive |
| piper | l2_zh | 40 | 160 | 9.4 | 2.3 | -7.2 [-14.5, -1.7] | easier | 4.0 | -5.5 [-12.9, 0.2] | inconclusive |
| qwen3tts:clone | l2_zh | 40 | 80 | 9.4 | 2.2 | -7.2 [-14.8, -1.3] | easier | 2.2 | -7.2 [-14.8, -1.3] | easier |
| qwen3tts:design | l2_zh | 40 | 40 | 9.4 | 0.3 | -9.1 [-16.3, -3.7] | easier | 0.7 | -8.8 [-16.1, -3.1] | easier |
| qwen3tts:preset | l2_zh | 40 | 80 | 9.4 | 1.7 | -7.7 [-14.7, -2.3] | easier | 2.2 | -7.2 [-14.2, -1.8] | easier |
| voxcpm2:clone | l2_zh | 10 | 20 | 5.3 | 0.7 | -4.7 [-12.0, 1.4] | inconclusive | 0.7 | -4.7 [-12.0, 1.4] | inconclusive |
| voxcpm2:design | l2_zh | 10 | 10 | 5.3 | 0.0 | -5.3 [-12.3, 0.0] | inconclusive | 0.0 | -5.3 [-12.3, 0.0] | inconclusive |
| qwen3tts:clone | northeast | 40 | 80 | 3.2 | 2.4 | -0.8 [-2.2, 0.4] | close | 2.1 | -1.1 [-2.5, 0.0] | close |
| qwen3tts:design | northeast | 40 | 40 | 3.2 | 2.4 | -0.8 [-2.5, 1.0] | close | 1.7 | -1.4 [-2.8, -0.3] | easier |
| voxcpm2:clone | northeast | 20 | 40 | 3.2 | 3.6 | 0.4 [-1.3, 2.2] | close | 3.7 | 0.5 [-1.6, 2.6] | close |
| voxcpm2:design | northeast | 10 | 10 | 2.7 | 3.6 | 0.9 [0.0, 2.2] | close | 3.6 | 0.9 [0.0, 2.8] | close |
| qwen3tts:clone | shandong | 40 | 80 | 3.3 | 2.8 | -0.6 [-1.8, 0.8] | close | 3.0 | -0.3 [-1.6, 1.0] | close |
| qwen3tts:design | shandong | 40 | 40 | 3.3 | 2.9 | -0.5 [-1.6, 0.7] | close | 3.2 | -0.2 [-1.4, 1.0] | close |
| voxcpm2:clone | shandong | 20 | 40 | 3.1 | 2.5 | -0.6 [-1.6, 0.0] | close | 2.2 | -0.9 [-1.9, -0.2] | easier |
| voxcpm2:design | shandong | 10 | 10 | 2.1 | 2.8 | 0.7 [0.0, 2.2] | close | 2.8 | 0.7 [0.0, 2.2] | close |
| elevenlabs-flash | sichuan | 40 | 40 | 4.0 | 16.3 | 12.3 [7.3, 17.6] | harder | 17.0 | 12.9 [6.6, 20.9] | harder |
| elevenlabs-v3 | sichuan | 40 | 40 | 4.0 | 4.4 | 0.3 [-2.6, 3.1] | close | 4.0 | 0.0 [-2.9, 3.0] | close |
| qwen3tts:clone | sichuan | 40 | 80 | 4.0 | 2.0 | -2.0 [-4.6, 0.2] | inconclusive | 2.4 | -1.6 [-4.2, 0.6] | close |
| qwen3tts:design | sichuan | 40 | 40 | 4.0 | 4.4 | 0.3 [-2.8, 3.8] | close | 2.7 | -1.3 [-3.8, 0.8] | close |
| qwen3tts:preset | sichuan | 40 | 40 | 4.0 | 7.4 | 3.4 [0.0, 7.2] | inconclusive | 8.4 | 4.4 [0.7, 8.4] | harder |
| voxcpm2:clone | sichuan | 20 | 40 | 5.2 | 2.6 | -2.6 [-6.5, 0.9] | inconclusive | 2.4 | -2.7 [-6.5, 0.6] | inconclusive |
| voxcpm2:design | sichuan | 10 | 10 | 3.7 | 2.1 | -1.6 [-5.7, 1.5] | close | 2.1 | -1.6 [-5.7, 1.5] | close |
| elevenlabs-flash | taiwan | 40 | 80 | 2.9 | 12.6 | 9.7 [4.5, 15.1] | harder | 14.2 | 11.3 [5.6, 17.5] | harder |
| elevenlabs-v3 | taiwan | 40 | 80 | 2.9 | 3.2 | 0.3 [-2.6, 2.7] | close | 4.1 | 1.3 [-2.3, 4.5] | close |
| qwen3tts:clone | taiwan | 40 | 80 | 2.9 | 2.1 | -0.8 [-3.6, 1.4] | close | 3.5 | 0.6 [-2.1, 3.2] | close |
| voxcpm2:clone | taiwan | 20 | 40 | 4.8 | 2.7 | -2.1 [-7.4, 1.6] | close | 3.0 | -1.8 [-7.3, 1.9] | close |
| elevenlabs-flash | unlabeled | 40 | 80 | 3.6 | 17.2 | 13.5 [8.9, 19.2] | harder | 18.5 | 14.9 [10.1, 20.6] | harder |
| elevenlabs-v3 | unlabeled | 40 | 80 | 3.6 | 5.4 | 1.8 [-0.2, 4.2] | inconclusive | 5.6 | 2.0 [0.2, 4.2] | harder |
| kokoro | unlabeled | 40 | 200 | 3.6 | 3.5 | -0.1 [-2.6, 2.1] | close | 3.3 | -0.3 [-2.8, 1.8] | close |
| piper | unlabeled | 40 | 120 | 3.6 | 5.5 | 1.8 [-0.0, 4.2] | inconclusive | 6.7 | 3.0 [0.9, 5.4] | harder |
| qwen3tts:preset | unlabeled | 40 | 120 | 3.6 | 4.0 | 0.4 [-1.6, 2.3] | close | 4.3 | 0.7 [-1.4, 2.6] | close |
| elevenlabs-flash | us | 40 | 80 | 7.3 | 2.0 | -5.3 [-9.8, -2.0] | easier | 2.1 | -5.2 [-9.6, -1.9] | easier |
| elevenlabs-v3 | us | 40 | 80 | 7.3 | 2.1 | -5.2 [-9.7, -1.8] | easier | 2.0 | -5.3 [-9.8, -2.0] | easier |
| kokoro | us | 40 | 160 | 7.3 | 1.8 | -5.5 [-9.8, -2.1] | easier | 2.0 | -5.3 [-9.5, -1.9] | easier |
| piper | us | 40 | 360 | 7.3 | 2.1 | -5.2 [-9.3, -2.0] | easier | 2.4 | -4.9 [-9.0, -1.7] | easier |
| qwen3tts:clone | us | 40 | 80 | 7.3 | 1.7 | -5.6 [-9.9, -2.2] | easier | 1.7 | -5.6 [-9.7, -2.3] | easier |
| qwen3tts:preset | us | 40 | 80 | 7.3 | 1.8 | -5.5 [-9.7, -1.9] | easier | 2.1 | -5.2 [-9.5, -1.6] | easier |
| voxcpm2:clone | us | 20 | 40 | 5.1 | 0.0 | -5.1 [-12.2, -0.7] | easier | 0.3 | -4.8 [-11.2, -0.7] | easier |
| piper | za | 32 | 64 | 4.4 | 3.2 | -1.2 [-4.1, 1.3] | close | 4.4 | 0.0 [-3.0, 2.7] | close |

### Summary rankings across the accent groups covered by each engine

| Engine | Clean | Office on synthetic vs. original human | Cafe on synthetic vs. original human | Office on both |
| --- | --- | --- | --- | --- |
| elevenlabs-flash | 2/11 close, 4 easier, 4 harder; mean difference +2.2, mean absolute difference 6.9 | 3/11 close, 3 easier, 4 harder; mean difference +2.9, mean absolute difference 7.2 | 2/11 close, 2 easier, 5 harder; mean difference +5.8, mean absolute difference 8.8 | 2/11 close, 7 easier, 0 harder; mean difference -3.2, mean absolute difference 6.2 |
| elevenlabs-v3 | 3/11 close, 5 easier, 0 harder; mean difference -2.4, mean absolute difference 2.8 | 6/11 close, 4 easier, 1 harder; mean difference -2.1, mean absolute difference 2.8 | 4/11 close, 4 easier, 1 harder; mean difference -0.3, mean absolute difference 3.5 | 1/11 close, 8 easier, 0 harder; mean difference -8.2, mean absolute difference 8.2 |
| kokoro | 3/6 close, 3 easier, 0 harder; mean difference -3.1, mean absolute difference 3.1 | 3/6 close, 2 easier, 0 harder; mean difference -2.7, mean absolute difference 2.7 | 4/6 close, 1 easier, 0 harder; mean difference -0.6, mean absolute difference 1.9 | 0/6 close, 6 easier, 0 harder; mean difference -6.7, mean absolute difference 6.7 |
| piper | 8/12 close, 3 easier, 0 harder; mean difference -1.4, mean absolute difference 2.0 | 7/12 close, 1 easier, 3 harder; mean difference +0.2, mean absolute difference 2.2 | 1/12 close, 1 easier, 7 harder; mean difference +3.5, mean absolute difference 4.5 | 8/12 close, 4 easier, 0 harder; mean difference -4.3, mean absolute difference 4.3 |
| qwen3tts:clone | 5/10 close, 4 easier, 0 harder; mean difference -2.3, mean absolute difference 2.3 | 6/10 close, 3 easier, 1 harder; mean difference -1.5, mean absolute difference 2.8 | 7/10 close, 2 easier, 1 harder; mean difference +0.6, mean absolute difference 3.7 | 1/10 close, 7 easier, 0 harder; mean difference -7.4, mean absolute difference 7.4 |
| qwen3tts:design | 3/7 close, 4 easier, 0 harder; mean difference -3.1, mean absolute difference 3.2 | 2/7 close, 5 easier, 0 harder; mean difference -3.3, mean absolute difference 3.3 | 3/7 close, 4 easier, 0 harder; mean difference -2.7, mean absolute difference 2.7 | 0/7 close, 6 easier, 0 harder; mean difference -7.2, mean absolute difference 7.2 |
| qwen3tts:preset | 2/6 close, 3 easier, 0 harder; mean difference -2.6, mean absolute difference 3.9 | 1/6 close, 4 easier, 1 harder; mean difference -2.4, mean absolute difference 4.0 | 3/6 close, 1 easier, 1 harder; mean difference -0.5, mean absolute difference 2.9 | 1/6 close, 4 easier, 0 harder; mean difference -8.8, mean absolute difference 8.8 |
| voxcpm2:clone | 4/10 close, 3 easier, 1 harder; mean difference -2.1, mean absolute difference 3.1 | 3/10 close, 4 easier, 1 harder; mean difference -1.4, mean absolute difference 3.6 | 6/10 close, 1 easier, 1 harder; mean difference +2.2, mean absolute difference 5.3 | 2/10 close, 4 easier, 0 harder; mean difference -4.4, mean absolute difference 6.0 |
| voxcpm2:design | 4/7 close, 2 easier, 0 harder; mean difference -3.3, mean absolute difference 3.7 | 4/7 close, 2 easier, 0 harder; mean difference -3.2, mean absolute difference 3.6 | 3/7 close, 2 easier, 1 harder; mean difference -2.9, mean absolute difference 3.6 | 3/7 close, 3 easier, 0 harder; mean difference -5.1, mean absolute difference 5.3 |

How to read the results:

1. **Clean synthetic speech was generally easier to recognize.** Almost every engine had a negative difference in most groups. Piper (8 of 12 groups close, mean absolute difference 2.0 percentage points) and Qwen3-TTS clones were closest to human recordings. ElevenLabs Flash was furthest away because of mispronunciations in Chinese (see below).
2. **The fairest comparison adds laptop office acoustics to synthetic speech and leaves the human recordings untouched.** The latter already reflect volunteers' devices and rooms. Most groups were then “close” for Qwen3-TTS clones, ElevenLabs v3, and Piper. With cafe acoustics, Piper became noticeably harder (its voices degraded fastest in noise), while Kokoro and Qwen3-TTS clones came closest.
3. **When both sides received the same noise profile, synthetic speech was much more robust.** With office noise, human error rates rose from 4.2% to 11.5% in Chinese and from 5.8% to 9.6% in English. Synthetic rates barely moved (2%–4%). To simulate a person in a noisy setting, the red team needs a heavier profile for synthetic speech than the actual setting would suggest (e.g., use `cafe` to model an office).
4. **Strong accents were not reproduced.** For native Chinese speakers reading English (human 9.4%) and non-native speakers from East Asia reading English (human 7.4%), **nearly all engines were easier** (synthetic 0%–4.4%). This held for clones from native Chinese speakers in speechocean762, voices advertised as “Chinese-accented English” in the ElevenLabs library, and VoiceDesign prompts explicitly requesting a “strong accent.” The models normalized pronunciation. The only exception was Piper's L2-ARCTIC voices, trained on recordings of non-native speakers. Of 16 native Korean, Vietnamese, Spanish, and Arabic speakers, 12 were “close” (Vietnamese 4.3%–8.7%, Arabic 6.6%–8.9%, vs. 7.4% and 6.6% for the respective human groups). All 4 native Chinese voices were still too easy. The data license is noncommercial, the weights are 0, and permission for internal testing remains unresolved. Some human errors also came from misreading or skipping words (speechocean762 is a pronunciation assessment dataset), mistakes that synthesis does not make. The red team can therefore only approximate strongly accented users and will underestimate the true difficulty. This is the most important negative finding of the validation.
5. **ElevenLabs Flash is unusable for Chinese.** The 6 Chinese voices had character error rates of 12%–21%, more than 10 percentage points above the human rates. The issue was misread characters, not accent (romanized examples: *zhī jiā* “know + fine” → *zhī jiā* “of + home”; *dēng* “ascend” → *děng* “wait”). The same voices on v3 scored just 3%–6%. Flash worked normally in English.
6. **Reference quality determined whether cloning worked.** We first chose two speechocean762 test clips (4.1 and 9.1 seconds, speakers excluded from validation) without consulting pronunciation scores. Qwen3-TTS produced indistinct “ah ah ah / heh heh heh” sounds, with recognition error rates of 87% and 31%. Switching to two speakers from the training split with high pronunciation scores (10 for completeness, 8 for accuracy) restored normal results (1%–3%). We suspect a mismatch between the non-native speakers' actual readings and the reference text, but this is unconfirmed. VoxCPM2 cloned the same two references without failing (1.4% and 2.8%). The bad voices have been removed. Newly added clones must first pass this validation (`voices.realism` and the procedure above).
7. **Error types:** For engines classified as close, JS divergence from the human error-type distribution was usually below 0.1. The proportions of similar-sounding substitutions, other substitutions, deletions, and insertions were much alike. Per-sentence rank correlations of 0.3–0.8 indicate that sentences difficult in human recordings also tended to be difficult in synthesis, largely because of the text itself (unusual place and personal names).

### VoxCPM2 (20 sentences per voice, 10 for designed voices; smaller samples, indicative only)

- Clones were close for England, Northeast China, Shandong, and Taiwan; easier for Beijing, Guangdong, and the US; and harder for India (`voxcpm2-in-1` scored 10.1% vs. 2.4% for human recordings, with a short 4.5-second reference). The 0.3 downweighting rule was applied to that voice.
- Designed female voices were close for Guangdong, Northeast China, Shandong, and Sichuan. As with Qwen3-TTS, non-native English was too easy, sometimes with no errors at all.
- **VoxCPM2 clones also picked up recording conditions.** Their predicted naturalness (2.65 for Chinese) was closest to the original human recordings (2.26), compared with 3.22 for Qwen3-TTS clones. VoxCPM2 carried over the background noise, room acoustics, and device coloration from the reference. It sounded more like a volunteer's own recording, while Qwen3-TTS sounded more like a studio.
- It was slow: 2–4 seconds per sentence on an L4, with no batching. Qwen3-TTS took about 1 second per sentence in batches of 24.

### Same speaker: a clone and its source speaker reading the same sentences

For each of 12 Common Voice volunteers (two each from Beijing, Sichuan, Guangdong, Northeast China, Shandong, and Taiwan), we used one recording as a reference and synthesized other sentences the volunteer had read in the test split. We compared these 40 sentences with the speakers' own recordings:

| Environment | Engine | Sentences | Speaker error rate | Clone error rate | Difference [95%] |
| --- | --- | --- | --- | --- | --- |
| Clean | Qwen3-TTS | 40 | 3.5% | 3.2% | −0.3 [−2.0, 1.1] |
| Clean | VoxCPM2 | 40 | 3.5% | 2.8% | −0.7 [−2.2, 0.6] |
| Office on both | Qwen3-TTS | 40 | 8.3% | 2.7% | −5.7 [−17.4, 0.2] |
| Office on both | VoxCPM2 | 40 | 8.3% | 3.0% | −5.3 [−16.6, 0.3] |
| Cafe on both | Qwen3-TTS | 40 | 7.3% | 2.8% | −4.5 [−8.3, −1.7] |
| Cafe on both | VoxCPM2 | 40 | 7.3% | 5.5% | −1.8 [−4.0, 0.0] |

Under clean conditions, clones and their source speakers were almost equally difficult to recognize. Adding the same noise hurt recognition of the source speakers more (point 3 in the summary above). VoxCPM2 clones degraded more than Qwen3-TTS clones and were closer to their source speakers. We also ran recognition on the references themselves. Of 32 reference clips, only two from Shandong exceeded 10% error. They contained uncommon chemical and plant names, and the recognizer rendered *yì* “ytterbium” as *yǐ* “second.” The audio did not disagree with the reference text.

### Predicted naturalness, speed, and cost

UTMOS22 predicts a mean opinion score from 1 to 5; higher scores indicate speech that sounds more like a clean studio recording. We scored up to 10 sentences per voice and 10 human clips per group. Brackets show 95% bootstrap intervals; parentheses give clip counts. **This measures clean, natural audio quality, not resemblance to a person speaking to a computer.** Human recordings actually scored lowest.

| Engine | English | Chinese | Latency per utterance (median, 10 short interruptions) | Real-time factor (synthesis time / audio duration) | Cost | Emotion | Rate |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Human recordings | 2.74 [2.60, 2.88] (110) | 2.26 [2.12, 2.39] (70) | — | — | — | — | — |
| Piper | 3.90 [3.87, 3.92] (510) | 3.51 [3.36, 3.66] (30) | 0.06–0.15 s (shared local CPU) | 0.06–0.10 | Free | Rewriting and assembly | Native |
| Kokoro | 4.27 [4.25, 4.30] (110) | 3.49 [3.38, 3.59] (50) | GPU 0.13 s; shared local CPU 7–15 s | GPU 0.07 | Free | Rewriting and assembly | Native |
| Qwen3-TTS clones | 3.80 [3.65, 3.95] (80) | 3.22 [3.16, 3.30] (120) | 2.6–4.4 s (L4, one at a time); about 1 s each in batches of 24 | 2.5 | Free, GPU required | Rewriting and assembly | Time stretching |
| Qwen3-TTS presets | 4.05 [3.92, 4.16] (60) | 3.18 [3.03, 3.31] (50) | 2.9 s | 2.6 | As above | As above | Time stretching |
| Qwen3-TTS designed | 4.38 [4.32, 4.41] (60) | 3.85 [3.74, 3.97] (40) | As for clones | As for clones | As above | As above | Time stretching |
| VoxCPM2 clones | 3.18 [3.00, 3.35] (80) | 2.65 [2.57, 2.74] (120) | 2.1–2.4 s (L4) | 1.3 | Free, GPU required | Rewriting and assembly | Time stretching |
| VoxCPM2 designed | 4.11 [4.04, 4.17] (60) | 3.50 [3.34, 3.65] (40) | As above | As above | As above | As above | Time stretching |
| ElevenLabs v3 | 4.03 [3.95, 4.12] (120) | 3.53 [3.43, 3.64] (60) | First streaming chunk 0.42 s (English) / 0.72 s (Chinese); non-streaming 0.69 / 0.85 s | — | 1 credit per character | Native audio tags | Time stretching |
| ElevenLabs Flash | 3.93 [3.86, 4.01] (120) | 3.45 [3.37, 3.53] (60) | First streaming chunk 0.19 s; non-streaming 0.19–0.21 s | — | About 0.5 credits per character | Rewriting and assembly | Native 0.7–1.2 |

- Latency conditions: Piper and Kokoro (CPU) ran locally alongside other jobs. Kokoro (GPU), Qwen3-TTS, and VoxCPM2 ran on the L4 on lab-gpu-f, with exclusive use of the GPU during latency measurements. ElevenLabs was accessed over the local machine's network, with 10 utterances per cell. One 82-second outlier in v3 Chinese (a retry) did not affect the median.
- ElevenLabs v3 vs. Flash: v3 scored slightly higher for English naturalness (4.03 vs. 3.93, with intervals just short of overlap). Flash had less than half the latency and cost half as much. Flash misread Chinese characters and is unsuitable for Chinese.
- In the red team design, synthesis starts as soon as the slow layer writes the next utterance, so even open-source clones taking 2–4 seconds are usable. For immediate interruptions, use Piper, Kokoro on a GPU, Flash (English), or pregenerated common interruptions.

## 8. Recommended default mix

The `weight` values in `bank.json` were computed from the validation results by `~/workspace/gpu-lab/rtvoice/scripts/weights.py` using these rules:

1. Set a target share for each accent group within each language. English: US 20%, India 15%, England 12%, native Chinese speakers 12%, Australia 6%, Japanese and Korean 5% each, Canada 4%, Spanish and German 3% each, Russian 2%, Ireland, Scotland, and South Africa 3% each, Northern England and New Zealand 2% each. Chinese: standard Mandarin 30%, Sichuan, Guangdong, Northeast China, and Taiwan 12% each, Beijing 10%, Shandong 8%.
2. Within a group, split the weight equally among engine families (Piper, Kokoro, Qwen3-TTS clones, Qwen3-TTS presets, Qwen3-TTS designed voices, VoxCPM2 clones, VoxCPM2 designed voices), then equally among voices in each family. This prevents Piper's 9 US voices from dominating English.
3. Assign weight 0 to all ElevenLabs voices (each new utterance costs credits; select by ID as needed, as recommended below), Piper voices trained on noncommercial data (24 L2-ARCTIC voices and xiao_ya), and voices whose clean error rate is at least twice the human rate and at least 8 percentage points higher (mispronunciation or mumbling). Apply the 0.3 downweighting rule to voices significantly harder than human recordings in clean conditions (the entire interval for the difference is above 0). It is preferable to err on the easy side rather than count synthesis errors as blue team failures.
4. `VoiceBank` lists only engines available in the current environment. On CPU-only machines this effectively means Piper plus a slow Kokoro. Connecting to `VOICES_SERVER` makes Qwen3-TTS and VoxCPM2 available there.

Results (weights are relative and comparable within each language):

| Language | Piper | Kokoro | Qwen3-TTS clones | Qwen3-TTS presets | Qwen3-TTS designed | VoxCPM2 clones | VoxCPM2 designed | ElevenLabs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| English: total weight (count) | 33.7 (27) | 14.0 (11) | 12.8 (8) | 8.9 (6) | 8.9 (6) | 11.4 (8) | 8.9 (6) | 0 (24) |
| Chinese: total weight (count) | 6.5 (2) | 10.0 (5) | 19.7 (12) | 15.7 (5) | 10.4 (4) | 19.7 (12) | 10.4 (4) | 0 (12) |

Open-source voices downweighted or zeroed by these rules: `piper-chaowen` (clean 7.4% vs. human 3.6%, mispronunciations, 0.3 downweighting), `voxcpm2-in-1` (0.3 downweighting), `piper-xiaoya` and 24 L2-ARCTIC voices (noncommercial, 0).

**Selecting ElevenLabs by ID:** For the most natural and expressive speech (`emotion` uses v3 audio tags), use v3: `elevenlabs-v3-neha`/`-adil` (Indian English, close), `-lee` (Sichuan accent, close), `-katie`/`-mikekuo` (Taiwan accent, close), `-roger`/`-jessica` (US), `-alice` (British), `-charlie` (Australian). For low-latency English interruptions, use Flash (about 0.19 seconds to the first chunk). **Do not use Flash for Chinese.** We pregenerated all common interruptions (`--lines common`, 30 English utterances) in plain, impatient, and hesitant styles for `elevenlabs-v3-roger` and `elevenlabs-v3-alice` (90 clips each), plus 15 clips for `elevenlabs-v3-neha`. We skipped the other 6 voices, stopping at the end of the run to save credits. The clips are cached in `~/workspace/gpu-lab/rtvoice/home/cache/elevenlabs-v3/`. Copy the cache into the client's `$VOICES_HOME/cache/` to reuse them at no extra charge.

### Guidance for the red team

- **Use `laptop_office` by default** and `cafe` to simulate a person in a noisy place. Clean synthetic speech is easier to recognize than human recordings, and noise hurts it less. Use `far_field` for bystander interruptions without adding gain before mixing into the main audio.
- **Sample with `bank.sample(lang, rng, accent=...)`.** Weights already account for accent groups. Use `exclude` so the red team user and bystander do not get the same voice in a session.
- **Log `voice.spoken(text, style)` in the `red_say_start` event.** It contains the actual wording, including fillers and false starts. Scoring and misrecognition analysis should compare what the blue team heard with this text, not the original script.
- **Emotion:** For genuine expressive intonation (impatience, hesitation), use `elevenlabs-v3-*` with audio tags. On open-source engines, `emotion` only adjusts rate, pauses, volume, and disfluency level.
- **Do not use ElevenLabs Flash for Chinese.** It mispronounces characters. Use v3 when a commercial Chinese voice is needed.
- **The difficulty of strongly accented speech will be underestimated.** No default voice for non-native English currently matches the difficulty of the human recordings. Read reported accent-related failure rates as lower bounds.
- **Synthesize in advance.** Call `synthesize()` as soon as the slow layer writes the next utterance. The result is cached and can play immediately when triggered. Qwen3-TTS and VoxCPM2 take 2–4 seconds per sentence and depend on this or batching via `prefetch()`. For immediate interruptions, use Piper, Kokoro on a GPU, or Flash (English).
- **Connect to a GPU service for clones.** Run `python -m voices.serve` in a GPU environment and set `VOICES_SERVER` in the red team process. Without the service, these voices disappear from the list automatically.
- **Log `voice.check()` alongside `spoken`.** For sentences that fail the check (`passed` is false), rt-judge should not blame the blue team for misrecognition. Prefer `bank.say()` so failed utterances are tried with another voice or discarded instead of played to the blue team.
- **Validate new voices first.** Bad references can produce garbled, indistinct clones. Compare the same sentences against human recordings using `voices.realism` and the procedure in [Section 7](#7-validation-against-human-recordings) before assigning weights.

## 9. License inventory

| Asset | License | Use and key terms |
| --- | --- | --- |
| Piper software (piper-tts 1.9.2) | GPL-3.0 | Runs only on the test side; not included in the blue team or distributed |
| Piper voices: VCTK multispeaker | Data: CC BY 4.0 | Usable |
| Piper voices: original seven CMU ARCTIC speakers (awb, bdl, clb, jmk, ksp, rms, slt) | CMU license, any purpose | Usable; 11 other speakers had “no license statement” and were excluded from the bank |
| Piper voices: lessac, ryan, amy, joe, alan, alba, northern_english_male | Individual model cards (lessac uses Blizzard 2013 research data) | Each card still needs checking; test equipment only |
| Piper voices: 24 L2-ARCTIC speakers | Data: CC BY-NC 4.0 (noncommercial) | Weight 0, not sampled by default; whether the noncommercial terms permit internal testing remains unresolved |
| Piper voice: huayan | Data license “unknown” | Test equipment only; pending clarification |
| Piper voice: chaowen | Data: CC0 | Usable |
| Piper voice: xiao_ya | DataBaker BZNSYP, noncommercial | Weight 0 |
| Kokoro-82M v1.0 | Apache-2.0 | Usable |
| Qwen3-TTS-12Hz-1.7B (Base, CustomVoice, VoiceDesign) | Apache-2.0 | Usable |
| VoxCPM2 | Apache-2.0; the model card prohibits impersonation, fraud, and false information and requires labeling AI-generated content | Clone only anonymous dataset speakers and designed voices; synthetic audio stays in the test harness |
| ElevenLabs | Commercial service, Creator plan | Only voices from the library (official defaults and shared voices, billing multiplier 1.0); no cloning; stay within plan credits |
| Cloning references: Common Voice 17.0 (en, zh-CN, zh-TW test splits via the HF mirror fsicoli/common_voice_17_0) | CC0 | Mozilla's terms prohibit attempting to identify speakers. We use only anonymous clips and do not attempt identification. |
| Cloning references and validation: speechocean762 | CC BY 4.0 (HF lists Apache-2.0) | Adults only; attribution in refs/SOURCES.json |
| Designed references (Qwen3-TTS VoiceDesign) | Model: Apache-2.0; no human speakers | Usable |
| Room impulse responses: simulated portion of OpenSLR SLR28 | Apache-2.0 | Usable; the real impulse responses in SLR28 (RWCP research only, AIR unspecified) were not used |
| Noise: DEMAND | CC BY-SA 3.0 | Generate test audio locally only; no distribution of adaptations |
| Validation recognizer: Qwen3-ASR-1.7B | Apache-2.0 | Same as the closed loop |
| Pronunciation checker: Whisper (faster-whisper wrapper, large-v3-turbo weights) | MIT | Transcribes only the red team's own synthetic speech on the test side |
| g2pW in Piper's Chinese pinyin front end (ONNX version, downloaded via piper-tts) | Apache-2.0 | Same use as Piper |
| Naturalness prediction: UTMOS22 (SpeechMOS wrapper) | Wrapper code: MIT; weight license still to be confirmed | For reference only; not used as a decision criterion for any conclusion |

## 10. Versions, machine time, and credits

- Code: branch `rtvoice`; the commit was referenced in the closing reply. Synthesis and recognition ran on lab-gpu-f (us-west1-b, g2-standard-8, one 24 GB L4, preemptible). They shared the GPU during the task, so shared-run speed figures indicate only the order of magnitude. Software: piper-tts 1.9.2, kokoro 0.9.4, qwen-tts (torch 2.16), voxcpm (torch 2.8), qwen-asr (torch 2.16), Qwen3-ASR-1.7B `7278e1e`.
- Machine time: lab-gpu-f started at 2026-12-18 16:08:51Z (preemptible instance; the first two start attempts found no capacity, then a retry succeeded) and stopped at 18:41:51Z, totaling 2 hours 33 minutes against a 10-hour cap. Setup and model downloads took about 15 minutes. Results were copied back locally before shutdown. Final state: TERMINATED.
- ElevenLabs: the account had used 17,609 characters at the start (300,000 monthly allowance, Creator plan). The task ledger recorded 63,622 characters, including conservative double counting during retries. Flash was billed at half price, so the actual account deduction was lower. The last account reading was 73,931 characters used, including concurrent rt-core use that could not be separated out. Usage stayed within the plan.
- Raw data and results: `~/workspace/gpu-lab/rtvoice/` (`data/eval/` human validation clips and manifests, `synth/` synthesis by engine, `res/asr_stage*.jsonl` one recognition result per clip per environment, `res/an*_*.json` analyses, `scripts/` and `remote/` scripts, `machine_time.log`).

## 11. Limitations and open questions

- The human recordings are **readings of Wikipedia sentences**, not conversational commands directed at a computer. This evaluation **did not compare conversational features** (fillers, pauses, false starts) against human speech. We found no suitably licensed public data combining spontaneous speech and accent information. EdAcc consists of CC BY-SA conversation recordings and could be used for a later comparison. We can claim that the features are implemented, not that they sound realistic.
- There were 20–40 sentences per engine/accent group and at most 60 human clips per group, so intervals are wide. A few poor recordings strongly influenced the difficulty of the US group. Results for the small English groups (Ireland 21 clips, Scotland 24, South Africa 32) are indicative only.
- Regional Chinese accents were grouped by birthplace alone. Accent strength was not checked by human listeners.
- Recognition used the transformers backend rather than the closed loop's SGLang-Omni. Audio did not pass through Opus encoding or the closed-loop loudness gate.
- The microphone response was modeled, not measured. Browser noise suppression and echo cancellation were not simulated.
- Kokoro took 7–15 seconds per sentence on the shared local CPU. Real-time use requires a GPU or `voices.serve`.
- For characters with multiple readings, the audit checked only syllable initials and finals. Tone errors did not count (e.g., a third-tone *zhuǎn* for the second syllable of the word for “rotate”). Mispronunciation rates for end-to-end models (Qwen3-TTS, VoxCPM2, ElevenLabs) and the self-check's false-positive rate on actual synthesized speech still require GPU measurements.
- License questions remain for huayan (unknown data license), the individual model cards of single-speaker Piper voices such as lessac, the applicability of L2-ARCTIC's noncommercial terms to internal testing, and IndexTTS2 (not used).

## 12. Pronunciation: ambiguous characters and self-checks

### Problem and cause

When rt-judge checked the first 100 sessions with a second recognizer, both recognizers heard *chóngzhì* (“reset”) as *zhōngzhǐ* (“middle finger”). The cause was Piper's Chinese text front end, which converts written characters to pronunciations:

| Voice | Front end | Disambiguation of characters with multiple readings |
| --- | --- | --- |
| piper-huayan | espeak-ng Mandarin rules (`phoneme_type: espeak`) | Only a few built-in espeak dictionary entries; g2pW has no effect |
| piper-chaowen, piper-xiaoya | Pinyin front end with g2pW (BERT-based disambiguation model, ONNX) | Active but imperfect |
| 5 Chinese Kokoro voices | misaki's pypinyin plus dictionary | Partial |
| Qwen3-TTS, VoxCPM2, ElevenLabs | End-to-end, with no separately inspectable front end | Can only be checked by recognizing the synthesized output |

In default red team sampling, huayan has the highest weight among Chinese Piper voices, so it likely accounts for most red team mispronunciations. It misread two closed-loop S2 task utterances. In `form_reset_zh`, “reset” (*chóngzhì*) was recorded in the first evaluation as a recognition error: “reset” → “terminate” / “suspend” (both *zhōngzhǐ*, written differently). In fact, Piper had said *zhòng zhì*. In `table_check_zh`, it read the second syllable of *liǎng háng* (“two rows”) as *xíng*.

### Front-end audit

`voices/pronounce.py` lists 91 common UI terms containing characters with multiple readings and gives their correct pronunciations. English glosses include reset, again, third row, two rows, press and hold, adjust, invoke, restore, upload, photo album, rotate, upper-right corner, role, descending order, space, music, template, set as, calibrate, application, load, show only, select, stuck, pop up, resolution, symmetry, inexpensive, and collapse. The 76 commands covered 78 of these terms. For each term with a substitute (a single-reading character with the same pronunciation and tone, such as *chóng* “again” → *chóng* “insect” or *háng* “row” → *háng* “navigate”), we compared the original and respelled sentence's phonemes after stripping tone and stress marks. A difference meant the front end had misread the original syllable's initial or final. This deterministic method needs neither synthesis nor recognition. For chaowen, it agreed with direct pinyin comparison (6 vs. 6).

| Front end | Occurrences checked | Misread | Wilson 95% | Misread terms (English glosses; incorrect readings in parentheses) |
| --- | --- | --- | --- | --- |
| huayan (espeak) | 69 | 19 = 28% | [19%, 39%] | Reset, restart, retry, rename, redo (*zhòng*); first/second/third row, row height, line break, row number (*xíng*); turn up, turn down, raise, brighten (*diào*); role (*jiǎo*); pop-up window (*dàn*); inexpensive (*biàn*) |
| Kokoro (misaki) | 69 | 16 = 23% | [15%, 34%] | Reset, retry, rename, redo; first/second/third row, row height, row number; press and hold (*zhǎng*); turn up, turn down, raise, brighten; pop up, pop-up window (*dàn*) |
| chaowen, xiao_ya (g2pW) | 69 | 6 = 9% | [4%, 18%] | Line break (*xíng*), turn down (*diào*), invoke (*tiáo*), calibrate (*xiào*), pop-up window (*dàn*), symmetry (*chēng*); also template (*mó*) and stuck (*kǎ*), which had no substitutes |

A term occurring in two sentences counted twice. Tone errors did not count; for example, both huayan and Kokoro gave the second syllable of *shèwéi* (“set as”) the fourth tone.

### Fix: substitute homophones

For voices with `params.respell` set to true, the engine receives respelled forms of the listed terms before synthesis. The wording returned by `spoken()` and recorded in logs stays unchanged. Examples, with English glosses to distinguish identical sounds: *chóngzhì* “reset” (“again” → “insect”), *dì sān háng* “third row” (“row” → “navigate”), *cháng'àn* “press and hold” (“long” → “often”), and *tánchū* “pop up” (“spring” → “talk”). This is enabled in `bank.json` for all 8 Chinese Piper and Kokoro voices. After substitution, direct pinyin comparison for chaowen found 79 correct readings in 81 occurrences. Only “template” and “stuck” lacked suitable substitutes. For huayan and Kokoro, the replacement characters have only one reading, and all audited misreadings disappeared. Substitution is off for end-to-end engines: their error rates need measuring first, and the replacements could make their intonation worse.

### Pronunciation self-check (`voices/check.py`)

- **Recognizer:** Whisper (faster-whisper, MIT), default large-v3-turbo, with the language specified, greedy decoding, and no preceding context. It is independent of the blue team's Qwen3-ASR so that shared model bias cannot hide a red team mispronunciation combined with a blue team recognition error. SenseVoice was not used because its custom model license did not specify whether commercial use was allowed.
- **What it checks:** Caller-supplied keywords plus any listed terms with ambiguous characters that appear in the sentence. A Chinese keyword counts as spoken if the transcript contains the term itself or a sequence of characters that can be pronounced as the correct reading, ignoring tone. Homophonic spelling errors therefore pass. But “reset” (*chóngzhì*) pronounced *zhòng zhì* and transcribed as “middle finger” (*zhōngzhǐ*) fails. English requires the same word to appear. The check also fails if more than one third of the original words or characters are missing or wrong, excluding inserted fillers, to catch garbled speech.
- **On failure:** Stochastic engines (Qwen3-TTS, VoxCPM2, ElevenLabs) resynthesize with a new seed up to 2 more times. For deterministic engines (Piper, Kokoro), retries are pointless, so failure is recorded immediately. If the check still fails, `bank.say()` tries other voices in the same language and accent, raising `Unpronounceable` if none pass. The result is cached with the chosen synthesis attempt, avoiding repeated recognition of the same sentence in the same style.
- **Local validation** (shared CPU, load above 90, indicative only): Without substitution, huayan's *chóngzhì* “reset” was heard as *zhōng zhī* (“clock + of”), *dì sān háng* “third row” as *dì sān xíng* (“third shape”), and *tánchū* “pop up” as *pán chù* (“tray + place”). The check failed all three. Of chaowen's first 12 sentences (1 front-end misreading), large-v3-turbo passed 10 and small passed 8, hence the large-v3-turbo default. CPU time was 19–31 seconds per sentence on a machine saturated with other jobs, not representative of normal speed. GPU speed was not measured.
- **End to end** (same shared CPU, 4 sentences): With substitution enabled, huayan passed all three commands glossed as “Please click the reset button,” “Select the two rows for Li Na and Chen Jing,” and “Close the window that popped up.” The transcripts contained “reset,” “two rows,” and “pop up,” respectively. With substitution enabled, chaowen's *zài zhèlǐ huànháng* (“Insert a line break here”) was heard as *zài zhèlǐ huànhǎo* (“Finish changing it here”) and failed. The front end had the correct reading (the substitute *háng* “navigate,” pronounced *hang* without tone), so this was a false positive. False positives do occur; estimating their rate requires a large GPU run. Until then, treat failed utterances as suspect (switch voices or discard them) rather than downweighting voices on this basis.

### Work still pending at the time of the report (awaiting a GPU)

- Mispronunciation rates by engine and accent: the plan was to synthesize the 76 commands containing ambiguous characters and the closed-loop task utterances with all Chinese voices (and English voices), enable self-checks, and count the proportions failing on the first attempt and still failing after retries. The same run would estimate the checker's false-positive rate using chaowen after substitution, with readings verified at the front end. The script was ready (`python -m voices.pregen` includes the check result in each output line, and tasks can supply `keywords`). The run on lab-gpu-f was pending restoration of gcloud authentication, with an estimated duration of under 2 hours.
- No weight changes yet: Chinese Piper and Kokoro voices already synthesize after substitution. Further decisions on weights were deferred until mispronunciation rates were available for the end-to-end engines.
