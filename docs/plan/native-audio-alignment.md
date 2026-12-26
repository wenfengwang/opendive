# Can Qwen3.5-4B follow a spoken correction?

**Stage 1 experiment proposal.** Suppose the user says “Open Bluetooth… actually, open Network.” Would the model still choose Network if the two options traded places? Would it change its choice if the user reversed the correction?

The [Qwen3.5 training reference](../../server/tools/native_train/qwen35.md) can train a projection from streaming Voxtral features into a frozen decoder using action loss. The [acoustic state checks](native-acoustic-state.md) show how to test whether sound changes the scores. Here we ask whether the scores change **in the right direction** and whether that helps the same model act while listening.

## First isolate the meaning of the speech

Record the same speaker asking for opposite outcomes with the same two targets. Present each recording twice in fresh sessions. The table illustrates a Mandarin pair in English.

| Recording | A = Bluetooth, B = Network | A = Network, B = Bluetooth |
| --- | --- | --- |
| “Open Bluetooth… actually, open Network.” | B | A |
| “Open Network… actually, open Bluetooth.” | A | B |

Ask which option the speaker finally chose. Give the model only the fixed question, the audio and the two written options. Score once at a fixed cutoff after the request. A correct answer here tells us nothing about how early the model could act.

Compare the next-token scores for A and B using the frozen language head. Verify that both labels are single tokens. Count a tie, missing answer or invalid output as a miss. No screen or action is needed for this diagnostic. It needs a separate training entry point because the existing bridge requires a screen and supervises action lines.

**One pair passes only if all four choices are correct.** Always choosing A gets two answers right and passes no pairs. Also report correct answers, pairs correct in each order, and the signed A minus B scores. Keep every pair in the denominator, including failures on the text control. Four presentations of one pair are one test of consistency.

## Collect the pilot before scaling up

Start with 32 training pairs and 32 development pairs in Mandarin. In each split, two speakers each record four pairs of targets in four sentence patterns. Record both outcomes for each combination. This gives 128 clips in all. Include requests that select the first item, select the last, negate a choice or correct an earlier request. Vary where the decisive words occur. Use different speakers and wording families across splits. Reserve new combinations of familiar targets and a third set of speakers for a later blind check.

Collect 16 kHz mono PCM with the speakers’ consent. Listen for clipping, substitutions and incomplete corrections. Replace a defective pair together before freezing the manifest. Check duplicate waveforms, speaker aliases, duration and recording conditions across labels. Keep synthetic voices in a separate pipeline check. Exclude reserved evaluation voices and text using the [data isolation rules](native-data.md). Report actual counts and exclusions by split.

Use transcripts from this independent pilot only as training targets or in the separate text control. Keep the original instructions, quality-control records, private traces, evaluation scripts and voice cache from desktop collection out of this dataset. Never feed a transcript to the action model at inference.

## Compare acoustic inputs at the same time boundary

Freeze the [Qwen3.5-4B decoder](https://huggingface.co/Qwen/Qwen3.5-4B/tree/851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a) and both candidate encoders. Train only the projection for the selected input. Keep gradients through the decoder to the projection. Cast projected rows to the decoder’s embedding dtype and keep trainable parameters in FP32.

| Input | Rows available to the decoder | Purpose |
| --- | --- | --- |
| [Voxtral stream](../../server/tools/voxtral_stream.py) | First row at 360 samples, then one every 320. Leave the tail pending. | Existing causal reference |
| [Qwen3-Omni audio tower](https://huggingface.co/Qwen/Qwen3-Omni-30B-A3B-Instruct/tree/26291f793822fb6be9555850f06dfe95f2d7e695), whole clip | Encode the entire recording once. | Offline diagnostic at the end of the request only |
| Same Omni tower, fixed blocks | Encode each complete 3,200-sample block independently. Release its three rows together at the block end. | Test the cost of breaking acoustic context every 200 ms |

Feed the same 16 kHz mono waveform to each frontend. For streaming, compare at the same sample cutoffs and never flush an incomplete block on a pause. Include sufficient recorded trailing audio for the last word to reach both frontends. Log received, covered and pending samples, rows and elapsed time. At 200 ms Voxtral has nine rows and Omni has three. These runs compare complete input paths with different context costs. A difference cannot be attributed to the encoder alone.

For the audio-only task, place projected rows between the same audio markers for both encoders. Keep the chat template and readout fixed. Omni emits 2,048 values per row. Its internal width of 1,280 would give the wrong projection shape. A future adapter must supply its output width, row counts and coverage to both full-prefix and incremental paths. The [current bridge](../../server/tools/native_train/qwen35.py) uses Voxtral’s rules.

Since [extending audio can revise earlier features](../../server/tools/ceiling/qwen_omni_prefix.md), never slice a whole-clip encoding to simulate live input. Check that changing future samples leaves all released rows unchanged and that different packet boundaries preserve the rows and the sample counts required to finalize them.

## Train one change at a time

1. **Check the wiring.** Overfit four training pairs for up to 100 updates. Require all four pairs to pass. Check nonzero finite projection gradients, unchanged frozen weights and matching scores after reload. If this fails, inspect the audio spans, target shift and gradients before collecting more data. Discard this checkpoint.
2. **Establish the baseline.** Use a bias-free linear map to 2,560 dimensions for each input. Start with Voxtral and fixed-block Omni. Include the whole-clip condition as a diagnostic. Train with cross-entropy over A and B. Average the four presentations within each pair, then average over pairs.
3. **Test transcription as a training aid.** For each input, compare 80 choice updates with 40 transcription updates followed by the same 80 choice updates. Predict each transcript token and its terminator from preceding positions only. Normalize by supervised tokens. Use the same recordings in the first 40 updates of a 120-update choice-only control. Restart the optimizer after those 40 updates in both runs. This controls for the number of updates, though the token budgets differ. Report processed audio seconds, supervised tokens and runtime for each run.
4. **Test projection capacity separately.** For fixed-block Omni, repeat the choice-only baseline with layer normalization, a 2,048 → 2,560 linear layer, SiLU, a 2,560 → 2,560 linear layer and final layer normalization. Scale the output by the root mean square of the first 4,096 frozen token embeddings. Keep the data and optimizer fixed.

Proposed pilot settings are AdamW at `1e-4`, weight decay `0.01`, gradient norm limit `1.0` and four complete pairs per update. Cycle through shuffled pairs. A transcription batch uses each of the eight clips once, without the two option lists. Run seeds 11, 23 and 47 with matched initializations for equal shapes and matched choice batches. Reset optimizer state at the start of each choice phase. Report the final scheduled checkpoint for every seed. Do not pick the best step retrospectively.

## Decide whether to try desktop actions

Run three controls on the same questions. Substitute the verified wording for audio in a separate text run. Replace each waveform with silence of the same length and re-encode it. Finally, score the original audio with the untrained projection. Break down successes by speaker and sentence pattern. Check whether failures follow the first word, the last word or the letter. If the text control fails, review the task before blaming the acoustic input.

**Proposed pilot threshold.** Advance a streaming condition only if **each seed** passes at least 24 of 32 development pairs, passes at least 10 of 16 for each speaker and beats both silence and the untrained projection. Otherwise report where it failed. Two development speakers cannot establish broad generalization. Lock the configuration before the blind check and repeat the same scoring on fresh speakers and target combinations.

For the next experiment, compare the selected initialization against a fresh projection with the same frontend and an equal budget of native action updates. Use only [audited training episodes](../../server/tools/native_train/README.md). Select checkpoints on development data. Open the native holdout once, by explicit request after the configuration is locked. Replay only audio, screen changes and results received by each decision. Compare the incremental path with full-prefix replay on identical observations and committed actions. Check positions exactly and record score differences before testing delivery.

Test a shared spoken prefix followed by a correction, a stop or an unrelated aside. Report early actions, correct actions during continued speech, changes of target, missed stops and false stops. Separate proposals, confirmed writes and observed desktop effects. A wait cannot withdraw an outstanding command. Report teacher-forced scores, open-loop replay and [closed-loop task success](native-eval.md) separately. Only a closed loop can show what the model’s actions changed on the desktop.
