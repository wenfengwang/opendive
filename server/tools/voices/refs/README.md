# Voice references

Only synthetic VoiceDesign samples are bundled with the default voice bank.
Earlier experiments also used Common Voice and speechocean762 recordings,
which are excluded from the default manifests. A dataset license does not
establish a speaker’s consent to voice cloning.

Results from those experiments cannot be reproduced directly with the current
default voice bank.

## Cloned voices for spoken requests

`python -m voices.speak` clones the voices in [`people.jsonl`](../people.jsonl),
each from one clip of 4 to 10 seconds:

| Language | Where the voices come from | License | Training | Test |
|---|---|---|---|---|
| English | LibriTTS-R | CC BY 4.0 | 106 women, 97 men | 25 women, 32 men |
| Mandarin | AISHELL-3, people of 26 and older | Apache-2.0, and no commercial use without permission (see below) | 28 women, 9 men | 6 women |
| Mandarin | made from descriptions, nobody behind them | Apache-2.0 | 45 women, 32 men | 12 women, 18 men |

The licenses cover the recordings. They do not show that anyone agreed to have
their voice cloned, and the people on the list have not been asked. Therefore:

- The voices of LibriTTS-R and AISHELL-3 are for internal training and tests
  only.
- Their reference clips, speech made from them and voice embeddings are not
  published. Neither is data or a model trained on them until that has been
  decided separately.
- The publisher of AISHELL-3 says two things on
  [one page](https://web.archive.org/web/20230401223314/https://www.aishelltech.com/aishell_3):
  "License: Apache License v.2.0" and "支持学术研究，未经允许禁止商用", that is, free
  for academic research, no commercial use without permission.
  [OpenSLR](https://www.openslr.org/93/) has only the first. No model trained on
  these voices is published before this is settled.
- The list in this repository has corpus ids, gender, age group, accent, the
  words said in each clip, where the clip comes from and its checksum. It has
  no audio and no names.

Nobody moves between training and test, and new voices are added at the end.
Somebody leaves the list only if the voice must not be used for anything any
more.

**AISHELL-3's people under 26 are never used**, not for training, not for tests
and not for trials. The corpus gives age groups, and some people in its group
from 14 to 25 may be under 18. With this group, almost all Mandarin voices were
also those of young women. LibriTTS-R gives no ages.

### Voices made from descriptions

`python -m voices.design` adds Mandarin voices, because few of the people of 26
and older in AISHELL-3 are men. A program writes the descriptions: an age from
26 to 70, gender, pitch, pace and timbre. Qwen3-TTS VoiceDesign says one
sentence in that voice. The list has the description, the seed, the playing
speed, the version of the model and the checksum of the clip. The clips
themselves are not in this repository.

- A clip is used only if a speech recognizer hears exactly its words, if it
  sounds like the gender it was made for to a classifier fitted to the real
  people on the list, and if no voice of the other split is more like it than
  the two most similar real Mandarin speakers on the list are like each other:
  0.675 on the scale of a speaker recognition model.
- The voices differ less than real people do. The median likeness of two women
  is 0.47, against 0.33 for two real Mandarin speakers, and that of two men
  0.39, against 0.24. Without a change of playing speed it was about 0.6.
- The voices for training and for tests come from the same model. A test with
  them says less about new people than one with the six real test speakers, so
  report those six separately.

### What a listener found

A native speaker of Mandarin listened to 40 requests in test voices. All 20
English ones sounded natural. Of the 20 Mandarin ones 14 sounded natural and 6 a
little odd, one of them "a bit like a broadcaster" and one "like reading a
novel". None was unusable.

- All six odd clips have a voice made from a description, and so do nine of the
  natural ones. The five clips with the voice of a real person were natural.
- Seven clips have a voice described as deep or with a regional accent, and six
  of them were odd. The other eight clips from descriptions were natural.
- Five of the nine clips in men's voices were odd, and one of the eleven in
  women's.
- The pitch moves faster in the odd clips than in most natural ones.
- Pauses, corrections, noise, distance, and the pace and playing speed of the
  reference clip do not tell odd clips from natural ones.

This is little evidence. A random choice of five voices fits two words of the
descriptions as well in one case out of ten. Training does without such voices
all the same. Of 156 voices made for it, 58 were left out because they are
described as deep or with an accent. Another 21 were left out because their
pitch moves faster than in any voice that sounded natural, when every voice says
the same four sentences. `design.py` no longer asks for deep voices or accents,
but it does not measure how the pitch moves. Nobody has listened to the training
voices yet.

The test group stays as it is, because results have been measured with it. The
odd clips are by design-009, design-015 (two), design-016, design-025 and
design-030.

### When a voice sounds like somebody else

Now and then a request comes out in a voice that doesn't sound like the one the
speech model was given. `voices.speak` compares every turn that has at least 1.5
seconds of speech with the reference clip of its voice, before the room is added.
If a speaker recognition model finds the two less than 0.5 alike, the turn is said
again. Shorter turns have too little sound for that.

How often this happens was measured on clips recorded before there was this check:
8,001 without a room, up to 20 for each of the 410 voices.

- 72 clips (0.9%) are under 0.5. The median of all is 0.74.
- 58 of the 72 have a voice made from a description. That is 2.7% of the clips in
  such voices, against 14 of 5,866 (0.2%) in the voices of real people.
- Another speaker recognition model compared the same clips with others in the same
  voice: CAM++, `campplus.onnx` from `FunAudioLLM/CosyVoice2-0.5B` at revision
  `eec1ae6c7987`, Apache-2.0. It agrees on 51 of the 58, but only on 2 of the 14, so
  most clips of real people that are said again were probably fine. It also names 18
  clips that are over 0.5 here.
- Nobody has listened to these clips.

### What the voices misread

Some strings come out wrong when the voices get them as they are written.
[`reading.py`](../reading.py) hands these over the way they are said. The text of
the request stays as it is.

| Written | What was heard | What the voice gets now |
|---|---|---|
| `xlsx`, `vlc`, `qwer`, `njct` | letters lost or added: "XXS", "VLAC", "Q" | one letter after the other |
| `libreoffice`, `winrar`, `pycharm`, `vscode`, `gimp`, `macos`, `docx` | "Labor Office", "Wira" | LibreOffice, Win Rar, Pie Charm, VS Code, GIMP, Mac O S, doc X |
| `A7` in English | the A as short as in "a table" in 35 of 36 sentences | Eigh seven |
| `AH13` | "Awe 13", "a thirteen" | one letter after the other |
| 行, a row in a table | *xíng*, as in "all right", in 216 of 3,176 clips, such as 那行, 五行 or 往下移一行 | 航, which is always *háng* |
| 重命名, "rename" | *zhòng*, as in "heavy", in 27 of 100 clips | 虫命名 |
| 调出, "bring up" | *tiáo*, as in "adjust", in 32 of 96 clips | 掉出 |

With these rules a speech recognizer heard 80 of 82 test sentences right. They
have 41 such strings, each in an English and in a Mandarin sentence. Only `aaaa`
and `bbbb` lost a letter in Mandarin.

**Names of cells**, such as `C7`, `AH13` or `B3 to D9`, were tried in 180 English
and 180 Mandarin sentences, with the rules for `A7` and `AH13`. Another recognizer
than the one that checks every clip, Qwen3-ASR, listened to the 357 that were
recorded.
The cell was right in 179 of 180 in English and in 174 of 177 in Mandarin. B, D, E
and G were never taken for each other. What sounds the same counts as right, such
as `D8` and 第八, the eighth. In an earlier test, Mandarin voices said J like G in
2 of 134 sentences.

The check in `voices.speak` doesn't notice a wrong letter in a long sentence. If
the cell matters, compare its name in a second transcript.

**行 as a row.** A transcript can't tell how it was said, because both ways are
written 行. So Qwen3-ASR said which fits the sound better in that place, 航 (*háng*)
or 形 (*xíng*). It was right for all 167 clips with words that are only said one
way, such as 银行 and 执行. With the rule, 172 rows in 200 newly recorded sentences
were all *háng*. [`is_row`](../reading.py) decides from the characters around it.

**重命名 and 调出** were checked the same way. With the rule, none of 45 and none of 42
newly recorded sentences were wrong. Other words with these characters, such as 重复,
重新 and 调整, are said right and stay as they are.

**Write these out the way they are said**, because no rule covers them:

- `555-1234` is read as "555 to 1234".
- `H.264` is read as "H dot two hundred sixty-four".
- `D11格` sounds like 第十一格, the eleventh cell.

**Mandarin requests with English names** say a name wrongly in 4% to 7% of the
clips. This is an estimate from 30 clips that a second recognizer also heard.

A file with a word that has no sound, such as one with Vietnamese letters, is
refused before anything is spoken.

### Models, rooms and noise

| Used for | Source | License |
|---|---|---|
| Speech | Qwen3-TTS 1.7B Base | Apache-2.0 |
| Voices from descriptions | Qwen3-TTS 1.7B VoiceDesign | Apache-2.0 |
| Likeness of voices | WeSpeaker ResNet221-LM, trained on VoxCeleb | Apache-2.0 |
| Time of every word | Qwen3-ForcedAligner 0.6B | Apache-2.0 |
| Checking the words | Whisper large-v3-turbo | MIT |
| Rooms | RIRS_NOISES, OpenSLR 28, simulated rooms only | Apache-2.0 |
| Background noise | DEMAND | CC BY-SA 3.0 |

`speak.py`, `likeness.py`, `people.py` and `fetch.py` pin the versions, and every clip
lists its own sources.
DEMAND is share-alike: before any recording with this noise is made public, that
condition has to be dealt with first.

### Text written by a model

An open-weight model wrote what bystanders say and what the user answers them,
in [`bystanders.jsonl`](../bystanders.jsonl), and the sentences of the voices made
from descriptions: Qwen3.6-35B-A3B (Apache-2.0), as the GGUF file `UD-IQ4_NL` from
`unsloth/Qwen3.6-35B-A3B-GGUF` at revision `a483e9e6cbd5`, run by llama.cpp
b13709 without thinking at temperature 1.

Of 960 exchanges with a bystander, 857 are in the file: 368 English and 345
Mandarin ones for training, 70 and 74 for tests, on other topics. A program
dropped 54 that were repeated and 10 that were too long, crude, about the
computer or in the wrong script. The same model dropped 39 because a voice
assistant could take a line for a command. Another model (Claude) looked at
samples. No person has read them.
