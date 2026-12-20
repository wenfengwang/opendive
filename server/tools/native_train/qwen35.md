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

## What a decision sees

- Use one serial session per recording. Each `Step` carries only newly arrived mono float32 PCM at 16 kHz, an optional new 1280×720 RGB screen and results already received. The latest screen is current. Empty steps are invalid. A decision requires a screen and at least one complete acoustic row.
- `VoxtralStream` retains its own acoustic history. The first row is final at 360 samples, then one every 320. `covered_samples` and `held_samples` track finalized coverage and the pending tail. Never pad or flush the tail, even at EOF.
- Qwen recomputes the full prefix with visual grid positions and no decoder cache. `context` counts positions including the temporary readout and `max_output` reserve; overflow fails rather than truncating. Optional `session.internal()` records a private step: replay feeds the preceding normalized hidden vector back with gradients intact. `train_batch` does not insert these steps.
- `session.loss(line)` returns summed cross-entropy and token count without writing history. The last readout position predicts the first action token; each subsequent position sees only the preceding answer tokens. Training always ends with the tokenizer's verified `<|im_end|>`. Generation also accepts `<|endoftext|>` only when configured by the model. Both must round-trip as single tokens when enabled.
- `propose()` is a greedy trial, not a write. Call `session.commit(candidate)` once **only after** the current non-wait action was actually written. Another proposal, observation or internal step invalidates it. Neither readouts nor `<wait>` enter history. During training, a recorded non-wait action enters history only after its loss, as demonstrated intent, not a live write or evidence of execution. Neither these recordings nor this experiment define `<cancel>` semantics.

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
