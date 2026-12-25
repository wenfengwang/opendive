# Voice references

Only synthetic VoiceDesign samples are bundled with the default voice bank.
Earlier experiments also used Common Voice and speechocean762 recordings,
which are excluded from the default manifests. A dataset license does not
establish a speaker’s consent to voice cloning.

Results from those experiments cannot be reproduced directly with the current
default voice bank.

## Cloned voices for spoken requests

`python -m voices.speak` clones the people in [`people.jsonl`](../people.jsonl),
each from one clip of 4 to 10 seconds:

| Language | Corpus | License of the recordings | Training | Test |
|---|---|---|---|---|
| English | LibriTTS-R | CC BY 4.0 | 203 people | 57 people |
| Mandarin | AISHELL-3 | Apache-2.0 | 173 people | 34 people |

The licenses cover the recordings. They do not show that anyone agreed to have
their voice cloned, and the people on the list have not been asked. Therefore:

- The voices are for internal training and tests only.
- The reference clips, speech made from them and voice embeddings are not
  published. Neither is data or a model trained on them until that has been
  decided separately.
- The list in this repository has corpus ids, gender, age group, accent, the
  words said in each clip, where the clip comes from and its checksum. It has
  no audio and no names.

Nobody moves between training and test or leaves the list, and new people are
added at the end. Two limits to know about:

- Only 6 of the 34 Mandarin test voices are men, so report results for women
  and men separately.
- AISHELL-3 gives age groups. Its group under 14 is left out, but some people in
  its group from 14 to 25 may be under 18.
