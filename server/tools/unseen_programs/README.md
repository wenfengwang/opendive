# An exam in applications that no training has shown

A user asks for something aloud, in English or Mandarin, and the model does it with mouse and keyboard in an application that it has never seen in training. The exam shows how far a model gets with software that is new to it. The [rule for comparing two models](https://github.com/wenfengwang/opendive/issues/60#issuecomment-8095087171) was public before any model took it.

**This is for testing only.** We don't train on the eleven applications or on their branches: gnome-mpv (the older name of Celluloid), QWinFF (which MystiQ comes from) and ART (which comes from RawTherapee). The tasks are not in this repository, and nobody who makes training data gets to see them.

## The applications

We drew them and didn't choose them. We listed the open-source applications in Ubuntu 22.04's archive that anybody can use without a network, an account or a device, left out what a training of ours had shown, sorted the 111 that remained by package name and took every tenth. [This comment](https://github.com/wenfengwang/opendive/issues/116#issuecomment-8092345530) has the rule. The draw has two image viewers, two geometry programs and two converters, and we kept it like that.

| Application | Version of the package | License | Tasks |
| --- | --- | --- | --- |
| Celluloid, a video player | 0.20-2 | GPL-3+ | 10 |
| EasyTAG, which edits the tags of songs | 2.4.3-4build2 | GPL-2+ | 11 |
| GeoGebra, for geometry and functions | 4.0.34.0+dfsg1-9 | GPL-3+ | 11 |
| Gwenview, an image viewer | 4:21.12.3-0ubuntu1 | GPL-2+ | 10 |
| Kig, for geometry | 4:21.12.3-0ubuntu1 | GPL-2+ | 10 |
| LXImage-Qt, an image viewer | 0.17.0-0ubuntu1 | GPL-2+, LGPL-2.1+ | 10 |
| MystiQ, a media converter | 20.03.23-3 | GPL-3 | 8 |
| PDFsam Basic, which merges and splits PDFs | 4.2.12-1 | AGPL-3+ | 10 |
| RawTherapee, for developing photos | 5.8-3 | GPL-3+ | 10 |
| SoundConverter, an audio converter | 4.0.3-2 | GPL-3 | 10 |
| Xpad, for notes on the desktop | 5.4.0-2 | GPL-3+ | 10 |

## The tasks

There are 110 tasks, half of them in English and half in Mandarin. 55 change something the user made, such as a song, a photo, a note, a drawing or a PDF, and 55 change a setting. 44 take one to three actions, 44 take four to six, and 22 take seven or more.

- **All of them can be done.** Claude wrote the requests and carried out every one of them with nothing but mouse and keyboard on this desktop.
- **How long a task is** says how many actions Claude needed. A click, a double click, a shortcut, a typed text, a drag and a turn of the wheel count as one each.
- **The check is strict.** For each task, two or three results that are nearly right were made the same way, such as the wrong song, another value or a change that wasn't saved. The check refuses them all. It also refuses to call a task done in which nothing has happened.

## When a task is done

At the end, the application is closed as with its own button. Then a program lists what is in the user's files and settings, and compares that with the same desktop on which nobody has done anything. **All that the user asked for has to be different, and nothing else.** So a run fails if the model does what was asked and also changes one more thing.

These differences don't count:

- What programs write down by themselves: the size and place of windows, the files, folders and pages of the settings that were open last, and the lock file of an open document.
- What a task needs on the way: a side bar or a list that has to be open for it, and the format and the folder that a converter keeps for the next time. The quality of a converted file is up to the model.
- Capital letters in what the model types, as nobody hears them.
- What programs round: a picture may be a pixel larger or smaller and look a little different after saving, and a recording may be 0.3 seconds longer or shorter.

A run ends when the model says that it is finished or can't do it, after 30 seconds without an action, after 100 actions, or after 360 seconds.

## Run it

It takes rootless podman and the list, which has the folders `homes` and `starts` beside it. All commands here start in `server/`.

```bash
export PYTHONPATH=tools:src
python -m desktops build ubuntu
python -m desktops build ubuntu-unseen
python -m realtime_cost run RUNS --unseen LIST --clips CLIPS --sessions 3 -- python -m native_eval model "$MODEL_DIR" {links} --checkpoint CHECKPOINT
python -m realtime_cost score RUNS OTHER_RUNS
```

The second image adds the applications to the first and takes 0.7 GB more. The table has a column for each folder of runs. Below it, a second table says how much the two differ on the same tasks, with a 95% interval. The [server's README](../../README.md#what-working-in-real-time-costs) explains the commands.

## The list

The list that counts has the SHA-256 `b78c2c717b991fc86bb11d0e6a6c2d3da5ac412fd3cec5c452f0a9d006ec788c`. The first two models ran with an earlier one, in which the check of one task refused a right result. [Their results](https://github.com/wenfengwang/opendive/issues/60#issuecomment-8098077596) give both counts. Later models are compared with the corrected ones, 10 and 13 of 110.

Each line is a task.

| Field | What it says |
| --- | --- |
| `id`, `program`, `lang`, `kind` | its name, the application, `en` or `zh`, `content` or `settings` |
| `length` | how many actions Claude needed |
| `request` | what the user says |
| `home` | the folders in `homes` that are laid over one another for the user's files |
| `open`, `full`, `keys` | the command that opens the application, whether it fills the screen, and the keys that are pressed before the user speaks, such as the one that pauses a film |
| `start` | the file in `starts` that has what is there if nobody does anything |
| `ways` | the right results: for each, everything that it changes, with the value at the end |
| `free` | what may be different or not |

## Run the tests

```bash
python -m pytest -m container tests/test_unseen_programs.py
```
