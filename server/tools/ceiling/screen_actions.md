# Full text and the current screenshot: can the next action be expressed?

**Expressible in the grammar does not mean authorized for execution.** This comparison asks each model for a single proposal given the same request, screenshot and history of executed actions. There is no executor, real keyboard or mouse, task grading or automatic next step. Keep these results separate from the original 18 cases, form focus, per-tick experiments, speech and formal evaluations. The in-memory interface tests use loader doubles. They do not verify real weights or actual task coverage.

Start with a reference action and its concrete arguments. Check whether `screen_actions.representable(line)` accepts it as a single canonical line, then assess whether the model's proposal makes sense. Knowing only the action type from an earlier run, without the text, key or coordinates, is not enough to establish that the action is expressible. If one reference path cannot be expressed, other paths may still exist. A mismatch could reflect screen reading, grounding, planning or output formatting. A single step cannot establish the model's capabilities.

## Supported syntax

Before generation, all candidates use the [same prompt, grammar and history checks](screen_actions.py). Each model retains its native thinking channel and termination and truncation checks. Each canonical line below must also pass the [actual parser](../native_data/episode.py), yielding exactly one complete command in one pass. Descriptions that still need grounding are not accepted. This checks parsing only; no command object is passed on.

| Proposal | Constraints |
| --- | --- |
| `click X,Y`, `double X,Y`, `rclick X,Y`, `move X,Y` | Left-click, double-click, right-click or move. The origin is the top left. Coordinates span the full image and are unsigned decimal integers in 0..1000 with no leading zeros. The parser can map 1000 to the width or height itself. Coordinates are not corrected, and a hit is not guaranteed. |
| `scroll DY` | Vertical pixels only, positive down and negative up, with absolute value 1..1000. No horizontal component. This does not establish which region will scroll. |
| `type "TEXT"` | 1..64 characters, including at least one ASCII letter, ASCII digit or Han character in U+4E00..U+9FFF. The only other permitted characters are ordinary spaces (U+0020), ASCII commas (U+002C), fullwidth commas (U+FF0C), ideographic full stops (U+3002) and hyphen-minuses (U+002D). Leading, trailing and repeated spaces inside the quotes are preserved. The parsed text is checked character by character. No escapes, control characters, path separators, ASCII periods or template markers. This does not verify focus, input method or what was actually entered. |
| `press KEY` | One of `tab enter escape space left right up down home end pageup pagedown`. No aliases or modifiers. |
| `hotkey COMBO` | Only these exact strings: `ctrl+z`, `ctrl+shift+z`, `ctrl+a`, `ctrl+f`, `ctrl+b`, `ctrl+i`, `ctrl+u`, `shift+left`, `shift+right`, `shift+up`, `shift+down`, `shift+home`, `shift+end`, `ctrl+shift+left`, `ctrl+shift+right`. No arbitrary key combinations or shortcuts for clipboard, system, Run, terminal, launching, window switching or deletion. |
| `finish` | The model believes it is done. This is not evidence of success and does not enter the history. |

There are no triple-clicks, drags, holds, arbitrary code, batches or multiline actions. Even permitted plain text may have special meaning. The same key can submit, open or change content in different applications. The allowlist does not assess the target environment or safety and cannot authorize execution.

## In-process calls only

Put `server/src` and `server/tools` on the module search path. Use only audited, read-only local snapshots and dependencies, and only in an approved, isolated offline environment. Do not expose host home directories, secrets, displays or input devices. For MiniCPM, audit the snapshot code too. In this example, `model_dir` is the local snapshot directory, `image` is the current 1280×720 RGB image and `request` is the complete, nonempty text request:

```python
from pathlib import Path
from ceiling import screen_actions

propose = screen_actions.factory(model=Path(model_dir), adapter='visual_models')
result = propose(image=image, request=request, history=())
proposal = result['proposal']
```

`visual_models` uses the unified format for all [five visual configurations](visual_models.py), including Qwen3.5-4B and Qwen3.5-9B. UI-Mate does not use Tencent XML here. Other choices are `gemma_av` (thinking enabled), `qwen_omni` and `minicpm`. Each generation is independent and receives only a copy of the pixels, the request and a chronological tuple of executed canonical lines. The caller must verify the source and authenticity of the history. A model proposal is not execution feedback.

This entry point accepts keyword arguments only. It is not the general `--adapter` interface. It returns `protocol="screen_actions"` and `proposal`, with no `line` for the original closed loop to consume. Refusal, failure, truncation, invalid response boundaries or a grammar violation leave the proposal empty. There is no retry or attempt to extract a command from the raw text. The result preserves the native final answer `raw`, generation budget, stop reason and model-specific verification fields. Never route the raw text or proposal to a desktop.

From `server`, use the project virtual environment to run the [dedicated in-memory tests](../../tests/test_ceiling_screen_actions.py):

```bash
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=src:tools \
  "$PY" -m pytest --noconftest -p no:cacheprovider -q tests/test_ceiling_screen_actions.py
```

## Inputs checked on public demonstrations

On December 19, 2026, we checked inputs on 4 human demonstrations on Ubuntu from a [pinned AgentNet revision](https://huggingface.co/datasets/xlangai/AgentNet/tree/d76ee50a63fad81cfdbe576416757d7c2091ed50): 2 in GIMP and 2 in LibreOffice Impress, 56 images in all. The raw material is kept outside the repository, and no model weights ran.

- **Which steps can show whether a model uses the new screen?** Of the 48 decisions that were neither first nor last, 32 came after a substantial change in the main area of the screen. In 22 of those, the area near the next click or drag start had changed too, the action wasn't an exact repeat, and the source hadn't flagged it as wrong or redundant. Only 11 of the 22 had ordinary left clicks for both the action and the whole history. Of the other 11, 3 need dragging and 8 have history outside the shared action set. We didn't drop history to raise the count.
- **The 11 screen pairs.** Each pair keeps the instruction and the earlier clicks and replaces only the current screen with the one before the previous action. The changes survive scaling to 1280×720. A rule that ignores the screen and repeats the last click was closer to the demonstrated point than the fixed center in 9 pairs, with median distances of 192.65 and 560.30 pixels. For both rules, swapping the images changed nothing. So distance on one image can't show that a model used the screen, and demonstrated points aren't target boxes.
- **The same input for every model.** The 11 pairs and 4 opening steps give 26 inputs. With the shared format, the real processors of Qwen3.8-27B, Qwen3.6-27B and UI-Mate-27B produced identical tokens, masks and pixel tensors, and swapping the images in a pair changed only the pixel tensors. Tencent's single-call format adds 95 tokens to each input; report it separately. Qwen3.5-4B and Qwen3.5-9B, added on December 20, also gave identical inputs.
- **Nothing was admitted for training.** Going by metadata alone, and leaving out these 4 demonstrations and their applications, 4,996 Ubuntu records yielded 7 VS Code and 3 VLC candidates. The public files list no per-task location table and no separate action manifest, so we couldn't read only the candidates and stopped there.
