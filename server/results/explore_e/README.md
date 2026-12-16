# explore_e: LoRA SFT of MiniCPM-o 4.5

Raw outputs of the experiment described in `docs/research/explore-e-sft.md`. Weights are not in the repository; see the path below.

| Path | Content |
| --- | --- |
| `compare_single_step.md` | Single-step click and command evaluation, baseline against the v1 adapter, per group |
| `rejudge_open_loop.json` | Open-loop turn tests (pauses inside a request, interrupts), per run, scored from the text the model wrote per unit (`ev3_*` English, `ev3zh_*` Mandarin interrupts) |
| `compare_single_step_v3_subset.md` | The same single-step tables on the 217 cases shared by base, v1 and v3 |
| `e2e_summary.json`, `e2e2/` | End-to-end smoke (`tools/scenario.py single`), base against v3b |
| `forget_*.json` | General-question check, in `raw/` |
| `scn_summary.json` | Closed-loop form and interrupt scenarios (`tools/scenario.py`), per configuration |
| `raw/` | Per-case single-step runs (`base_eval`, `v1_eval`, `v3_eval`), `open_loop/` runs, training logs (`train_*_log.jsonl`), forgetting checks |
| `scn/` | Closed-loop scenario reports (one JSON per cell) |

Machine paths (`opendive-gpu-3`, project `paddock-staging-261123`, zone `us-central1-f`):

| What | Path |
| --- | --- |
| LoRA adapters | `/home/user/work/trackE/adapters/` (`v1_step1000`: command syntax and clicks; `v3_final`: v1 plus pauses and interrupts, 300 steps; `v3b_final`: v3 plus one-command-per-turn multi-step) |
| Training checkpoints with optimizer state | `/home/user/work/trackE/runs/{v1,v3,v3b}/step-*` |
| Data lists, frames, speech, embedding caches | `/home/user/work/trackE/data/`, `/home/user/work/trackE/cache/` (45 GB) |
| Code copy | `/home/user/work/trackE/code/server/` |
| Python environments | `/home/user/work/trackE/venv` (training, evaluation), `/home/user/work/trackE/venv_tts` (Kokoro) |
