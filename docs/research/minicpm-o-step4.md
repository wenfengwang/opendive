# MiniCPM-o 4.5 behind the sd endpoint: what ran and what it did

[Self-hosted omni models](self-hosted-omni-models.md) · [Session engine](../design/session-engine.md) · [Server README](../../server/README.md)

**December 16, 2026 · Measured on one RTX PRO 6000 Blackwell (96 GB, sm_120) · bf16 · 21 smoke runs and two benchmark runs, raw JSON in `server/results/step4/`**

The loop works end to end. A simulated OpenDive client sends a rendered page and synthetic speech over WebRTC. The server prefills one second of audio plus one frame per unit into MiniCPM-o 4.5, parses what the model writes into `computer.*` commands, stamps each with the capture time of its frame, and the client-side freshness rules accept them. Compute is not the limit: a unit costs about 175 ms when the model stays silent and about 290 ms when it writes. Accuracy is: clicks landed on the target in 4 of 12 attempts, and the first command comes about 1.5 s after the user stops speaking.

## A. Environment

| Item | Value |
| --- | --- |
| Machine | `lab-gpu-c`, g4-standard-48, Ubuntu 24.04, driver 580.196.07 |
| Python stack | Python 3.12, torch 2.8.0+cu128, transformers 4.51.0, minicpmo-utils 1.0.6, sdpa attention (no flash-attn) |
| Model | `openbmb/MiniCPM-o-4_5`, 19 GB on disk, loaded in bf16 |
| sm_120 | torch 2.8.0+cu128 and 2.11.0+cu128 both ran a bf16 8192x8192 matmul on the card; the card pins `torch<=2.8.0`, so 2.8.0 is used |
| Load | 2.0 s to load, 5.2 s until the duplex wrapper (with TTS init) is ready |
| GPU memory | 20.8 GB in torch after load without speech synthesis (22.1 GB with), peak 21.4 GB; `nvidia-smi` shows 22.6 GB during a run |

The model card's duplex example ran unchanged on its `omni_duplex1.mp4` (35 units):

| | With speech synthesis | Text only (`generate_audio=False`) |
| --- | --- | --- |
| `streaming_prefill`, one audio second + one frame | 129 ms median (vision 0.05 s feed + 0.02 s embed, audio 0.03 s) | 128 ms |
| `streaming_generate`, listening | 40 ms | 40 ms |
| `streaming_generate`, speaking | 366 ms median (TTS and token-to-waveform included) | 119 ms |
| First unit (cold) | 129 ms + 87 ms | |

`streaming_generate` returns one result per unit, not a token stream, so the text granularity is one unit. The model card's example takes `max_new_speak_tokens_per_chunk=20`.

## B. Adapter layer

`server/src/sd_server/model/`:

- `backend.py`: the `StreamingBackend` protocol and the `Text`, `Listening`, `TurnEnd` events.
- `fake.py`: a scripted backend for tests without a GPU.
- `minicpm.py`: the MiniCPM-o backend. Text input is held until the model's turn has ended, because fed mid-turn the model repeats it.
- `commandlang.py`: the grammar and the streaming parser. The prompt in `prompt.py` asks for `click X,Y`, `double`, `rclick`, `move`, `scroll DY`, `type "text"`, `press KEY`, `hotkey a+b`, `wait MS`, `say "text"` and `finish`, with X,Y on a 0..1000 grid. The parser scales to frame pixels. `type` and `say` stream as `begin`, `delta`, `ready`; the other verbs are `ready` when the line ends. `say` becomes a `computer.label`, because the client has no speech output.

Each update carries `input_video_capture_ntp_ms` of the frame of the unit where the command's verb appeared. This is passed in explicitly. A command that finishes two units later still names its first frame.

## C. Session wiring

`engine.py` runs the unit loop. Per unit: `audio.window(end - 1 s, end)`, `frame_at(end)`, prefill, generate, parse, emit. Command results and `input.text.append` become text for the next unit. `audio_clear` and an `interrupted` result call `interrupt()`, which cancels an open typing command and tells the model it was interrupted. A backend that falls behind skips units. The script stays as the default and as a test backend. 11 engine tests, 39 parser tests, and the original 105 pass without a GPU. `tests/test_gpu_smoke.py` is marked `gpu` and is deselected by default.

## D. Smoke runs

Setup: loopback WebRTC on the GPU machine, a 1280x720 page (a large blue Submit button, a smaller gray Cancel button, two fields) or a 1920x1080 page with 110x44 px OK and Help buttons, espeak-ng speech (16 kHz) after 8 s of silence, one unit per second.

### Timing

| Measure | Result |
| --- | --- |
| Prefill per unit | 133 ms median (123 to 160) over 313 units |
| Generate per unit, listening | 39 ms median (37 to 41) |
| Generate per unit, speaking | 157 ms median (40 to 261) |
| Skipped units | 0 in all runs |
| Speech end to first `ready` command | 1.5 s median over 18 runs, range 0.2 s to 4.4 s; one command came before the utterance ended |
| Frame age when the client receives a command | 0.29 to 0.47 s when the model closes its turn in the same unit, 1.2 to 1.4 s when it closes it one unit later |
| Capture time vs the frame the client sent | 1 to 3 ms off in all 9 runs that logged it |
| Client freshness (Python port of `LiveActionGate`) | Every command from every run is admitted |

The latency is dominated by when the model decides the user has finished, not by compute. A command is only known to be complete when the model closes its turn. If that token is not in the same unit, the line stays open until the next unit comes back silent, which adds one unit (the 1.2 to 1.4 s frame ages).

### Behaviour

| Request | Result |
| --- | --- |
| "Click the blue Submit button" (large button, 7 runs) | A click in the right area every time; inside the button 4 of 7. The misses were 14 to 43 px above its top edge |
| "Click the gray Cancel button" (2 runs) | 0 of 2: y was 311 and 338 against a button at 446 to 518 |
| "Click the blue OK button" on 1080p, 110x44 px (3 runs plus one parse failure) | 0 of 3 |
| "Type hello world" (2 runs) | `type "hello world"` and `type Hello World`; both streamed |
| "Scroll down" | `scroll 150` |
| "Press the enter key" | `press enter` |
| "Click the Name field, then type John, then press tab" | In one run all three were written in order, with results fed back between them; in another only the click was written |
| Chinese (gloss): "Please click the blue Submit button." | `type 312f 5dc91 44 f 0a3`: the speech was heard (energy in the audio windows) but the output is garbage |
| 24 s of silence | No output; one run only |

### Failure modes

1. **Coordinates are imprecise.** The model sees about 448 px on its long side in duplex. Output lands near the target and often just outside it, mostly too high. It cannot read small labels, so the 110x44 px OK button on 1080p was never hit. There is no GUI-grounding training behind the numbers.
2. **A number can straddle two units.** The model wrote `click 860,8` and ` 20` in separate units; the space is a real token. Spaces inside X,Y are now ignored in the parser. Without that the command was dropped.
3. **Turns do not end at a newline.** Commands are separated by the model's own turn and chunk tokens, not by `\n`. In one run `press tab` ran into text the server had injected. A line is closed on `<|turn_eos|>` or on a silent unit.
4. **Injected text is repeated when it arrives mid-turn.** The model wrote `Command results: key_1 pressed: succeed` back as its own output. Text input is therefore held until the turn has ended. Text is out-of-distribution for the duplex format either way.
5. **Spoken Chinese produced garbage** with the English prompt.
6. **Interruption is unproven with the real model.** The loop, the cancel of an open command and the note to the model are tested with the fake backend. In the one real run the audio clear arrived after the command had finished.
7. **Stochastic.** The same request gave different clicks and, once, a different number of commands at temperature 0.7.
8. **The model reached its internal audio cache limit** (`audio_past_key_values length 1502 exceed 1500, reset`) after about 30 s in the card's example; the effect on a longer session was not studied.

## Where things are

On `lab-gpu-c` under `/home/user/work/`: `venv/` (Python environment), `models/MiniCPM-o-4_5/` (19 GB weights), `server/` (copy of this repo's `server/src` and `server/tools`), `smoke/`, `smoke2/`, `smoke3/` (run reports and logs), `bench_audio.log`, `bench_text.log` and the matching `.jsonl` files. The disk has 244 GB free. The machine is left running.
