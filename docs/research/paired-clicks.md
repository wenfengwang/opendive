# Did Gemma 4 12B keep the clicks E4B got right?

**On ScreenSpot-v2, 12B hit 16 more targets than E4B, but 22 of its 68 hits came with additional input commands.** Counting hits without those commands reverses the comparison: 46/96 for 12B versus 52/96 for E4B. On the rendered desktop scenes, only 2 of 38 hits came with additional inputs. There the gain holds up: 36/60 versus 19/60. For a request to click one target, check what else the model proposes alongside the click before choosing a larger model.

This is a post hoc analysis of [OpenDive's December 16, 2026 measurements](explore-d-bases.md#where-the-click-lands) of Gemma 4 E4B-it, Gemma 4 12B-it and Qwen3-Omni-30B-A3B-Instruct, not a new run. The original scores stand. The [requests](../../server/tools/explore_d/hit_duplex.py) asked for a click. The [system prompt](../../server/src/sd_server/model/prompt.py) allowed multiple commands, one per line. These are parsed proposals, not actions executed on a device, evidence of harm or closed-loop task results.

## What counted as a hit?

The original test looked for the **first click** anywhere among commands the parser marked `ready`. It checked the coordinates against the target box, not the button or click count. The other rows below ask separate questions about that same hit:

- **First ready:** Was the click the first ready command?
- **Only ready:** Was it the sole ready command? This also excludes a click followed only by `finish`.
- **No extra input:** Was there no other click, typing, keypress or scroll? These were the additional input types observed. We track speech labels, waits, `finish` and pointer moves separately rather than treating them as violations.

For each test, **lost** means E4B passed and 12B did not; **gained** means the reverse. The net change is gained minus lost. All Gemma clicks were single left clicks, including when a reply contained multiple separate clicks.

| Set | Test | Both passed | Lost | Gained | Neither passed | Net |
|---|---|---:|---:|---:|---:|---:|
| ScreenSpot-v2, 96 | First click (original) | 45 | 7 | 23 | 21 | +16 |
| | First ready | 44 | 8 | 23 | 21 | +15 |
| | Only ready | 16 | 36 | 10 | 34 | -26 |
| | No extra input | 30 | 22 | 16 | 28 | -6 |
| English desktop scenes, 60 | First click (original) | 15 | 4 | 23 | 18 | +19 |
| | First ready | 15 | 4 | 23 | 18 | +19 |
| | Only ready | 8 | 11 | 10 | 31 | -1 |
| | No extra input | 14 | 5 | 22 | 19 | +17 |
| English buttons, 36 | First click / first ready / no extra input | 35 | 0 | 1 | 0 | +1 |
| | Only ready | 32 | 3 | 1 | 0 | -2 |
| Chinese buttons, 36 | Each of the four tests | 0 | 29 | 0 | 7 | -29 |

On ScreenSpot, 12B lost 5 of E4B's 20 original icon hits and 2 of its 32 text hits. With no extra input, icon hits went from 20 to 15 and text hits from 32 to 31, out of 48 each. On the Chinese buttons, 12B missed all 36 first clicks. Every reply also proposed typing, a keypress and at least one more click.

## What came with the hit?

Every E4B hit was the only ready command. Here is the breakdown for 12B, with each hit counted once.

| Set | Original hits | Click alone | Only auxiliary commands in addition | Additional inputs, with or without auxiliary commands |
|---|---:|---:|---:|---:|
| ScreenSpot-v2 | 68 | 26 | 20 | 22 |
| English desktop scenes | 38 | 18 | 18 | 2 |
| English buttons | 36 | 33 | 3 | 0 |
| Chinese buttons | 0 | 0 | 0 | 0 |

On ScreenSpot, 18 of the 22 replies proposed keypresses, 14 typing, 8 further clicks and 1 scrolling. These counts overlap. One began with a pointer move before the hit. The additional inputs followed the hit and **preceded** `finish` in 18 replies; the other 4 had no `finish`. Both desktop cases added typing and a keypress, one before `finish` and one without it. No ready command followed `finish` in any set. The auxiliary-only cases added `finish`, once with a wait. Rejecting every extra command would therefore obscure the difference between the two sets.

**Qwen comparison.** On the desktop scenes Qwen kept all 19 E4B hits and gained 39. On ScreenSpot it kept 50, lost 2 and gained 37. All 58 and 87 hits respectively were the only ready command. One ScreenSpot hit was a right click, leaving **86/96** if the hit must be a single left click. One other case had no ready click and stays in the denominator. No model proposed a double click. We exclude Qwen's button sets from pairing: the clip directory references differed, as did the speech-end unit in 12 English cases and the generation unit in 6 Chinese cases.

## How to check the counts

The [suite](../../server/tools/explore_d/suite.sh) used Piper synthetic speech, static images and one generation per case after the complete utterance had been presented to the adapter. The model received an image followed by buffered audio, not a live duplex stream. ScreenSpot images fit within 1280 × 720; the native-size run is excluded. The [Gemma](../../server/src/sd_server/model/hf_turn.py) and [Qwen](../../server/src/sd_server/model/openai_chat.py) adapters encode inputs differently.

The 684 archived case rows are not public. Within each comparison, `(meta.set, meta.zh, id)` was unique and matched in order, with no missing cases. We verified equality of `group`, `target`, `box`, `size`, `utterance`, `meta.clips`, `speech_end_unit` and the unit with `total_ms`. The records lack media hashes, so we cannot verify byte-identical audio or images.

```text
ready = flatten units[].ready in order, attaching each unit index; check against commands
i = index of first computer.click in ready, if any
hit = i exists and ready[i].at is inside box, including its edges
single_left = hit and ready[i].button == "left" and ready[i].get("count", 1) == 1
first_ready = hit and i == 0
only_ready = hit and length(ready) == 1
inputs = {computer.click, computer.text, computer.press, computer.scroll}
no_extra_input = hit and no other index j has ready[j].type in inputs
for each test, count paired (E4B result, 12B result) by set and language
```

As in the [original report code](../../server/tools/explore_d/report.py), a missing click counts as a miss. Only `ready` commands enter the diagnostics, not rejected output. Some cases reuse a screen or spoken instruction, so these are descriptive paired counts, not independent trials or a causal estimate of model size.
