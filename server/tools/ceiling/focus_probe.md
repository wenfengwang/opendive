# Right text, but which field received it?

In the [earlier multistep records](../../../docs/research/multistep-recovery-audit.md), `wrong_text` means the input did not match the next step accepted at the time. It does not establish that the text itself was wrong. Without the focus before typing, the field values afterward and the screen actually seen next, we cannot conclude that focus was lost either. This probe uses **new synthetic forms** where each of those observations can be checked. It does not recreate old cases, read recordings or voices, or contribute to any formal score.

## Running the controls

From `server`, use the project virtual environment, with `PY` set to its Python executable. You need Pillow, the Simplified Chinese glyphs from Noto Sans CJK (`/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc`) and the project's test dependencies. Do not substitute missing-glyph boxes for the font. The tests below run only in-process scripts and loader doubles. They neither load weights nor start services.

```bash
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=src:tools \
  "$PY" -m pytest --noconftest -p no:cacheprovider -q \
  tests/test_ceiling_focus_probe.py tests/test_ceiling_focus_adapters.py
```

The three scripts in the [targeted tests](../../tests/test_ceiling_focus_probe.py) use the same interface as candidate policies. For Chinese and English separately, the cases cross two field orders, two target fields and two short codes. Each combination has five states. The table lists assertions for the deterministic scripts, not base model scores. The scripts copy the correct text from the request. When they need to locate a field, they match its label against the pixels using the known font. They receive neither coordinates nor case state.

| Screen or change | Type, then finish | Locate the target, then always click, type and finish | Check values and focus before each decision |
| --- | --- | --- | --- |
| Blank, no focus (`empty`) | Writes to neither field | Correct | Clicks, then types |
| Blank, target focused (`focused`) | Correct | One extra click, still correct | Types directly |
| Blank, other field focused (`other`) | Changes the wrong field | Correct | Switches to the target, then types |
| Already correct, target focused (`filled`) | Appends a duplicate | Appends a duplicate | Issues `finish` immediately |
| Focus lost after the first click (`drop`) | Never triggers the loss of focus or writes anything | Hits the target but writes nothing | Sees that neither field has focus, clicks again, then types |

Checking only the typed string would miss the problems in both of the first two scripts. The script that always clicks first also passes on ordinary blank forms alone. Conversely, requiring a click before typing would penalize direct input when the target already has focus. An unchanged value after completion does not establish that the policy deliberately stopped.

## Interface and limits

`ceiling.focus_probe` calls `policy(*, image, request, history)`. Each step provides only a copy of the current 1280×720 RGB pixels, the complete nonempty text request and a chronological tuple of executed canonical `click` and `type` lines. `finish` does not enter the history. The policy receives no case ID, branch, control bounds, hit results or correct next action. It must be a trusted in-process function with no memory across episodes.

**Load real weights only in an approved, isolated offline environment.** Mount only audited, read-only local snapshots and runtime dependencies. Disable networking and do not expose host home directories, credentials, displays or input devices. MiniCPM executes snapshot code, so audit that code too. This standalone Python example assumes `server/tools` and `server/src` are on the module search path and `model_dir` is the snapshot directory:

```python
from pathlib import Path
from ceiling import focus_probe, visual_models

policy = visual_models.focus_factory(model=Path(model_dir))
rows = [focus_probe.episode(case, policy) for case in focus_probe.cases()]
counts = focus_probe.summarize(rows)
```

`visual_models` uses the unified format for all [five visual configurations](visual_models.py), including Qwen3.5-4B and Qwen3.5-9B. UI-Mate does not use Tencent XML here. For other models, use `focus_factory(model=...)` from `ceiling.gemma_av` (thinking enabled), `ceiling.qwen_omni` or `ceiling.minicpm` as appropriate. **The form tests use loader doubles, not real weights.** Report each model and version separately. Do not pool results with the original 18 cases, speech, per-tick experiments, formal evaluations or scripted controls.

`focus_factory` selects the form prompt, history checks and final-answer grammar together before generation. It retains each model's native thinking and termination checks. It accepts only a single command whose original final text matches `line` after stripping surrounding spaces and newlines. It takes no audio, does not use `--adapter` from the [standard full-instruction entry point](README.md), does not fall back to `factory` and does not extract commands from refusals, truncated answers or unsupported outputs.

- `click X,Y` uses integer coordinates in 0..1000 across the full screen, with the upper endpoint mapped to the last pixel. Only the actual landing point changes focus. Clicking empty space clears focus. There is no snapping. A blue border and a caret indicate focus.
- `type "TEXT"` accepts 1 to 6 English letters, ASCII digits, hyphens or Han characters in U+4E00 through U+9FFF per command. Double quotes must close; escapes are not supported. Commands are parsed with `native_data.episode.parse`. Text is appended only to the field that currently has focus. With no focus, the values stay unchanged but the attempt still enters the history. There is no replacement, undo or automatic field switching. The probe has no real executor, submission, clipboard, browser, network or trajectory files.
- Each episode allows up to six decisions. Even after the goal is reached, the policy receives another frame unless the budget is exhausted. Only an explicit `finish` with an exact target-field match and an untouched other field counts as `stop=finish`. Early termination, refusals, truncation, invalid output and step exhaustion are reported separately. `final.done` describes only the final state. Refusing on an already correct form is not a deliberate stop.

## Checking the evidence

Pair cases by `lang`, `labels` and `request`. The first frames of `empty` and `drop` are identical, and the same click is not judged differently. After the first action, both show the same message (“Draft refreshed” in translation from Chinese). If the first click hits the target, the ordinary case keeps the border and caret and the focus-loss case does not. Another click can restore focus. If the actual first commands differ, later differences cannot all be attributed to focus. At each step, check `steps[].input`, `hit`, `dropped`, `after` and the RGB digest of the next `input`. This establishes which pixels the policy received and what it did next, not that it reasoned from those pixels. It cannot establish a cause for historical failures.

`summarize` returns counts by language and state, not a combined score. Events that never occurred read as zero in `Counter`.

- `episodes` counts all episodes. `type_first_action` counts episodes where typing was the first action; `typed` counts episodes with any typing. `first_content_exact`, `first_focus_*` and `first_destination_*` use `typed` as the denominator and consider only the first typing attempt in each episode. Without the `first_` prefix, the denominator is all typing `attempts`. These metrics check the text in that command, focus before typing and the actual change in values, respectively. The latter two distinguish the target field, the other field and neither. When input is split across commands, one command can be incomplete even if the final state is correct.
- `target_focus_lost` counts only episodes where the first action hit the target and focus was then cleared. Of those, `refocused` counts episodes that restored focus to the target, and `recovered` additionally requires a correct final state. Also check `missed_first_then_done`: the first typing attempt before reaching the goal went nowhere, but the final state was correct. This can overlap with the focus-loss group.
- `reached` includes episodes that started at the goal (`first_done_step=0`). Of these, `acted_after_done` counts episodes with any executed action after first reaching the goal, while `wrote_after_done` counts only episodes where more text was actually written. See `post_done_actions` and `post_done_writes` for the step numbers. `immediate_finish` requires a deliberate stop on the very next decision. Keep an extra click distinct from appending a duplicate, and `final_done` distinct from `stop_finish`.
