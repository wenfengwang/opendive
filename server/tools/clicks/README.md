# Clicks

Scores how well a model clicks what a user asks for. Each test session is one screenshot, one request and about 8 seconds to act, stored as a [session file](../../../docs/design/session-file.md). [Issue #49](https://github.com/wenfengwang/opendive/issues/49) uses it to compare one picture of the screen with up to nine.

All commands start in `server/` with `PYTHONPATH=tools:src`. Scoring and training need a GPU, judging doesn't.

```bash
python -m clicks.reference TEST.jsonl SCORES/reference.jsonl --model MINICPM_O
python -m clicks.score TEST.jsonl SCORES/nine-6000-s0.jsonl --model MINICPM_O --checkpoint RUN/final
python -m clicks.judge TEST.jsonl SCORES/*.jsonl
```

- `score` writes down the first action of the model in each session. It sends many sessions through the model at once, so it says nothing about speed. Pictures, sound and tokens are made by the same code as in training.
- `reference` asks the untrained model the usual way: one screenshot, one complete request, one answer. The request is typed, or spoken with `--spoken`. `--form` and `--think` change how the model is asked to answer.
- `judge` counts hits and compares setups by the rules in the issue. A file of answers is named `<setup>-s<seed>.jsonl`, and the untrained model is `reference.jsonl`.
- `train` trains on the same sessions in another layout, such as `typed` or `offline`: `python -m clicks.train typed TRAIN.jsonl OUT --model MINICPM_O`. Score such a model with the same `--layout`.

## OSWorld-G

[OSWorld-G](https://github.com/xlang-ai/OSWorld-G) asks for 564 single clicks on Ubuntu screens. DuplexOne was tested on it with spoken instructions, so its scores can be compared with ours. The rules and the differences are in the issue. **It is for testing only.**

```bash
python -m clicks.reference OSWORLD_G.jsonl SCORES/untrained.jsonl --model MINICPM_O
python -m clicks.score OSWORLD_G.jsonl SCORES/main-2.jsonl --model MINICPM_O --checkpoint RUN/final
python -m clicks.osworld_g OSWORLD_G.jsonl BENCHMARK SCORES/*.jsonl
```

`BENCHMARK` is the folder `benchmark` of its repository at commit `daa6bd8e0e629f0917ad2984df930bf0bd967540` (Apache-2.0). In these sessions, `target` is the benchmark's id of the instruction. With screens of several sizes in one list, `size` says which one it is, and each gets its own score.

## What a session needs

`judge` and the layouts read these fields in `info`:

| Field | Meaning |
| --- | --- |
| `kind` | `plain`, `paused`, `unfinished`, `remark`, `quiet`, or `held` for extra targets that don't count in the score |
| `language`, `platform` | Results are reported for each |
| `target` | The same for all sessions that ask for the same thing |
| `request`, `typed` | What is said, and how the same request is written |
| `ends` | When the request ends, in seconds |
| `views` | How many pictures the screen gives with up to nine. Optional |
| `speaker` | `person` or `generated`: whose voice it is. Optional |
| `box` | In the unit in which the request ends: left, top, right, bottom on the grid from 0 to 1000 |
