# Can native action loss train an acoustic input to Qwen3.5?

This offline experiment asks whether a linear projection can connect continuous Voxtral features to the same Qwen3.5-4B decoder that sees the screen and predicts actions. There is no transcript, separate decision model or executor. This is a full-prefix reference, not a pretrained run or an end-to-end success rate.

## Caller contract

Supply trusted, verified, already loaded `Qwen3_5ForConditionalGeneration`, its processor, `VoxtralRealtimeFeatureExtractor` and `VoxtralRealtimeEncoder` on one device (Transformers 5.17). The tool loads no weights. `Bridge` freezes both models in place in evaluation mode. Only its bias-free FP32 projection is trainable; projected rows enter the decoder in its embedding dtype.

```python
import torch
from native_train.qwen35 import Bridge, train_batch

bridge = Bridge(model, processor, feature_extractor, encoder)
optimizer = torch.optim.SGD(bridge.projection.parameters(), lr=1e-3)
stats = train_batch(bridge, audited_train_paths, optimizer)

session = bridge.session()  # A separate recording, with weights now fixed.
session.observe(step)
candidate = session.propose()
```

Pass only complete, audited `train` recordings selected by `native_train.data.recordings`, never evaluation data or reference voices. `train_batch` uses `read_steps`, backpropagates each decision separately and divides accumulated gradients by the total supervised token count before one update. It returns `episodes`, `steps`, `tokens` and mean token `loss`. A bad example aborts the batch; empty recordings and batches are errors.

## Optional offline Voxtral input

Use [load_voxtral](../voxtral_weights.py) only with an approved, trusted **read-only, immutable local snapshot** of [mistralai/Voxtral-Mini-4B-Realtime-2602 at 8160ae27f7475eb76809dc4ac296817a05fc60e8](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602/tree/8160ae27f7475eb76809dc4ac296817a05fc60e8). Keep the files and any link targets fixed during verification, reopening and use. The loader does not fetch files or execute snapshot code. With Transformers 5.17.0, an already loaded Qwen model and its processor:

```python
from native_train.qwen35 import Bridge
from voxtral_weights import load_voxtral

frontend, encoder = load_voxtral(snapshot)
encoder.to(device=model.get_input_embeddings().weight.device)
bridge = Bridge(model, processor, frontend, encoder)
```

The loader checks the exact bytes of `config.json` and `processor_config.json` and streams **all 8,859,446,848 bytes** of `model.safetensors` through SHA-256 against the [published LFS digest](https://huggingface.co/api/models/mistralai/Voxtral-Mini-4B-Realtime-2602/revision/8160ae27f7475eb76809dc4ac296817a05fc60e8?blobs=true). A matching header alone cannot detect different values with identical shapes. This reads the entire file but materializes only the encoder's named BF16 tensors on CPU. It does not use `consolidated.safetensors`, the ASR decoder, tokenizer or original four-row projector. Move the encoder by device only to keep its rotary buffers in FP32.

The published header matches all 421 encoder entries by name and shape after removing `audio_tower.` once. There is no Q/K permutation. The official audio configuration uses rotary theta 1,000,000, not the 10,000 in the small streaming test. The optional `OD_VOXTRAL_WEIGHTS_CPU=1` test in `test_voxtral_weights.VoxtralWeightsCPU` uses a newly created two-layer fixture, not the checkpoint. Neither metadata checks nor a fixture roundtrip establish pretrained output quality or speech understanding.

## What a decision sees

- Use one serial session per recording. Each `Step` carries only newly arrived mono float32 PCM at 16 kHz, an optional new 1280×720 RGB screen and results already received. The latest screen is current. Empty steps are invalid. A decision requires a screen and at least one complete acoustic row.
- `VoxtralStream` retains its own acoustic history. The first row is final at 360 samples, then one every 320. `covered_samples` and `held_samples` track finalized coverage and the pending tail. Never pad or flush the tail, even at EOF.
- Qwen recomputes the full prefix with visual grid positions and no decoder cache. `context` counts positions including the temporary readout and `max_output` reserve; overflow fails rather than truncating. Optional `session.internal()` records a private step: replay feeds the preceding normalized hidden vector back with gradients intact. `train_batch` does not insert these steps.
- `session.loss(line)` returns summed cross-entropy and token count without writing history. The last readout position predicts the first action token; each subsequent position sees only the preceding answer tokens. Training always ends with the tokenizer's verified `<|im_end|>`. Generation also accepts `<|endoftext|>` only when configured by the model. Both must round-trip as single tokens when enabled.
- `propose()` is a greedy trial, not a write. Call `session.commit(candidate)` once **only after** the current non-wait action was actually written. Another proposal, observation or internal step invalidates it. Neither readouts nor `<wait>` enter history. During training, a recorded non-wait action enters history only after its loss, as demonstrated intent, not a live write or evidence of execution. Neither these recordings nor this experiment define `<cancel>` semantics.

## Incremental inference on the same fixed Bridge

```python
live = bridge.interleave()
live.observe(step)
live.internal()  # Optional retained feedback, not an action.
ticket = live.read()
if ticket.status == 'candidate':
    written = live.write(ticket, try_write)
```

Use one consumer. `observe(Step)` and `interrupt()` can also run during a forward. `observe` takes a copy. The next computation takes the backlog in order, preserving every result, image and finalized acoustic row without generating a decision per packet. Only new positions enter the running decoder. `internal()` returns whether it appended a feedback position. An interrupt revokes the offer and interrupts an active read, not completed computation, incoming observations or confirmed writes.

Before copying, the inbox checks a lower bound against the context budget: finalized acoustic rows, merged screen positions including markers, and at least one position per report group. The consumer still checks actual layouts and token counts. This is not a byte limit. As in `Session.commit`, a last write does not reserve another decision. Its history is retained even if the next observation or computation would exceed context and fail before advancing the decoder.

`read()` returns `missing_media`, `interrupted`, `stale`, `invalid`, `wait` or `candidate`. Its temporary branch copies the mutable convolution and recurrent states. Only old K/V tensors are shared: Transformers 5.17 replaces them on append. After a screen, result or newly complete acoustic row arrives, a fresh branch scores the entire draft in parallel against the updated prefix. At the first disagreement it replaces that token, drops the suffix **and** discards the branch. With an unchanged prefix it normally feeds only the last token. The read stops after at most `2 * max_output` rounds, each with at most one retained decoder forward and one trial forward. A stable draft can progress as sound arrives. If input keeps changing during every final check, or ingestion alone cannot keep up, the result can still be `stale`. There is no wait for silence or real-time guarantee.

At return, `arrived_samples` counts accepted PCM, `streamed_samples` counts PCM passed to `VoxtralStream`, and `covered_samples` ends at its last finalized row. Only the last count represents decoder coverage. An incomplete tail may arrive during the final check without changing the model input. **After publication, any observation, even one sample, revokes the ticket.** Another read or internal step revokes it too.

`write` checks ticket identity and calls `try_write(line)` at most once under the same gate as observation acceptance. The callback must be nonblocking and must not call back into the session. Return exactly `True` for a completed write or `False` for no write. Only `True` records intent, before later observations. A revoked ticket returns `False` without invoking the callback. An exception or unknown outcome is terminal; do not retry. This tool provides no executor.

Compare the same causal steps and confirmed history with `bridge.session()` on independently approved inputs. Check positions exactly and raw scores before token selection. Count actual decoder input positions, `passes` (trial forwards), `rechecked_tokens`, `corrections`, stale reads, revoked writes and coverage gaps. Measure synchronized latency and peak memory separately on the target device. The tiny CPU checks below are numerical and scheduling checks, not evidence of speed or task quality.

## Controlled research dispatch

For one isolated research client with an already prepared `closed_loop.session.Context` and a trusted fixed Bridge, set `ctx.native = native_train.qwen35_dispatch.Trial(bridge)` and pass `ctx.native.config()` to `closed_loop.session.run_episode`. Use a dedicated context, one episode at a time. Do not expose the service or connect a user's device. There is no loader or product switch. The projection created by `Bridge` alone is untrained.

Fixed sampling can advance while the single inference worker reads. The model receives only new PCM, changed screens and verified, sampled command reports. An offer can write one direct batch, not a queued promise. Full capacity drops it; takeover, stalled input and closing fence out old work. `<wait>` does nothing and this bridge does **not** support `<cancel>` or automatically release inputs. A successful `finish` ends inference. An ambiguous write or inference failure invalidates the trial. A recording failure after a write does not undo that write but also invalidates the trial.

Inspect `ctx.native.last['reads']` and `['commands']` separately. Several samples can feed one read. A written intent is not proof of receipt or execution; the command timeline uses the existing client's observations and server-accepted reports. These are not fixed-step benchmark timings or scores.

## Why `context=8192` by default?

Four pilot recordings had 41, 40, 45 and 25 steps of 200 ms each. After deduplication, `read_steps` kept 3, 6, 7 and 3 screens, respectively. With the standard Qwen3.5-4B image processor, the full Voxtral prefix and the `max_output=48` reserve, the final decisions need at least 3103, 5739, 6671 and 2943 positions before any text. Two already exceed 4096.

Each screen costs 880 visual positions plus two markers. At step `s`, the continuous stream has `10*s - 1` complete acoustic rows. For text, allow one position per UTF-8 byte: 639 for the header and readout, up to 96 per click including its simulated result, and up to 372 for the one short reply and its result. The recordings had 1, 4, 5 and 1 clicks; the reply was in the last recording. Even counting every action in history, the largest bound is `7*882 + 449 + 48 + 639 + 5*96 = 7790`.

These bounds cover the four recordings without optional internal steps. They do not establish that each target fits in 48 positions including its terminator, that GPU memory is sufficient or that training succeeds.

## Opt-in numerical checks

From `server/` in a trusted, isolated CPU environment with dependencies already installed, run only the tiny random-network tests. They use generated arrays and images, not pretrained weights. This command does not authorize a pretrained run.

```sh
HF_HUB_OFFLINE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  OD_QWEN35_CPU=1 PYTHONPATH=src:tools:tests \
  python -m unittest -v test_native_train_qwen35.Qwen35CPU
```
