# Training sessions made from AgentNet

[Choose, check and convert public data (#56)](https://github.com/wenfengwang/opendive/issues/56) · [What the public data can teach](public-data.md) · [How the requests are worded](request-wording.md) · [Session files](../design/session-file.md)

A recorded task of AgentNet becomes one session: someone says what they want, the recorded actions follow one by one, each with its result and the new screen, and `finish` ends it. This teaches the model to go on after each step and to stop when the task is done.

**These sessions can't teach timing.** AgentNet doesn't say when anything happened, so all waiting times below are set by us. Every session says so in its `info`.

## Which tasks are used

Of the 17,762 tasks that are left after [all rules](public-data.md#what-is-left-out), 16,946 can become a session: our format can write every action, and the task ends with success. In 10,485 of them, the model learns every action.

**In the others, some actions are not learned.** They stay in the history. The model sees that they were done and goes on from there, but it isn't trained to do the same ([`"learn": false`](../design/session-file.md)). These are:

- steps that [our rules](public-data.md#agentnet) doubt, such as points on the edge of the screen, shortcuts that may lack Shift, and mistyped texts
- all but the first of several actions in one step, because no screen was recorded before them
- waiting, because it has no recorded length

**At least 70% of the actions of a task have to be learned.** This leaves 16,336 tasks: Windows 8,521, macOS 3,929 and Ubuntu 3,886. They have 300,827 actions to learn and 13,627 that aren't learned.

**Enter right behind a text is typed with it**, as a line break. In the recording, both are one step, without a screen between them, so we keep them as one. Sometimes Enter only confirmed the letters in a Chinese input method. [A model compared the screens](public-data.md#texts) to find out.

These are left out:

| Left out | Why |
| --- | --- |
| Requests of more than 60 words | Too long to say at once |
| The same goal or the same recording as another task | AgentNet has 338 of these recordings twice, with different goals |
| Email addresses, phone numbers, accounts, passwords, home addresses, and names of ordinary people in the goal or in the typed text | Privacy. Names that everybody knows, such as singers, may stay. Patterns find addresses and numbers, and an open model finds the rest. It is asked a second time only for names, because it overlooked 13 tasks with names at first. Unclear cases are left out |
| A screen that looks like one of ScreenSpot-v2 | It is our test set for clicks. The outlines of both pictures, at 192 × 108 pixels, may agree by at most 0.6 |
| A screen or a request that is almost the same as one in our own test sessions | The outlines agree by 0.95 or more, or the requests share 60% of their words |
| The recording does something that the request doesn't say, or the goal is unclear | The model would learn to do things that nobody asked for. Two open models [compare every step with the request](request-wording.md) |
| Random letters are typed | Nobody can tell from the request what to type |
| Longer than the context of the model | |
| The recording turned out to be wrong in a finished session | [`agentnet_faulty.tsv`](../../server/results/public_data/agentnet_faulty.tsv) lists 147 of them, see [below](#how-good-the-sessions-are) |

The request is in English or in Mandarin, and chance decides which. If no Mandarin request passes the checks, the task may still be asked in English.

| List | Requests | Sessions | Hours | Actions |
| --- | --- | ---: | ---: | ---: |
| First training list | English, the goals as they are | 1,000 | 9.5 | 15,757 |
| Test list, never in training | English, said by other people | 100 | 1.0 | 1,738 |
| Second training list | 1,371 English, 836 Mandarin | 2,207 | 20.1 | 32,104 |
| Tasks that passed the checks later | 66 English, 25 Mandarin | 91 | 1.0 | 1,547 |
| A second request for tasks that are also asked in English | Mandarin | 287 | 2.2 | 3,716 |
| Office programs | 228 English, 109 Mandarin | 337 | 4.6 | 7,408 |

- **The first list** only has goals that can be spoken as they are. In the second one, 700 requests are such goals. An open model [wrote the others from the goals](request-wording.md), 671 in English and 836 in Mandarin.
- **The office programs** are those of Microsoft, WPS, Apple and LibreOffice. 337 of 1,142 recordings passed all checks. 579 of the 7,408 actions aren't learned. The other lists have only 5 such actions.
- **337 sessions with scrolls were written again**, because the first two lists are older than the [rules for scrolls](#what-a-session-looks-like). Later trainings use the new ones.

**More recordings of this kind didn't help the model.** It learned from 2,726 tasks instead of 1,115, and did 97 of our own 287 desktop tasks. The model before had done 108, which counts as no clear difference ([result in #50](https://github.com/wenfengwang/opendive/issues/50#issuecomment-8083246384)). So we stopped after the office programs, where the model fails most. Most of the 16,336 tasks above are not used.

**A third of the goals don't fit their recording.** Two open models compared 1,007 English goals with the recorded steps before we used them as requests. 221 goals leave out something that the recording does, and 124 can't be understood. All of these tasks were left out.

**The first list was only checked after it had been used.** 322 of its 1,000 requests leave something out, 59 can't be understood, and 30 have personal details. Later trainings use the other 589 sessions, which are 5.4 hours with 8,870 actions. In the test list, 57 of the 100 requests fit their recording, 36 leave something out, and 7 can't be understood. All 100 stay in the list, and [each has a mark](../../server/results/public_data/agentnet_test_requests.jsonl), so that the 57 can be scored on their own. Two open models checked them twice, and Claude decided. No person has checked them.

## How good the sessions are

Claude looked at random sessions of the later lists, step by step, together with the screens. No person has checked them.

| List | Looked at | Wrong |
| --- | ---: | ---: |
| Second training list | 20 | 3 |
| Another 200 tasks, of which 79 became sessions. None is used | 20 | 5 |
| Office programs, first part | 20 | 1, and 1 undecided |
| Office programs, second part | all 37 | 11, which were taken out |

**There are five kinds of mistakes:**

- The recording does something that the request doesn't ask for. It downloads a file, or puts the product into the cart.
- The last screen shows an error, but the recording says that the task is done.
- The result can't be seen at the end, because the song isn't playing yet or the recorder's own window covers it.
- The recorder missed steps. Something is pasted that was never copied.
- All points are off by the same factor.

**So we searched all lists for them again:**

- **Points and the recorder's window** are [rules](public-data.md#points) now. A last check of the finished sessions found 10 more that end with this window, which are out, and 106 steps right before or after it, which aren't learned.
- **Errors on the last screen.** An open model looked for them in every session, and Claude looked at what it found. In 33 sessions, about 1.2%, the task had failed. This only finds clear error messages.
- **Things that nobody asked for.** Two open models compared 2,585 sessions with their requests once more. 103 sessions are out, because both found something. In another 115, only one of them did, and the 155 actions that it named aren't learned. Claude read 40 of the 103: 31 were really wrong, 6 were fine, and 3 are unclear.

**Some are still wrong.** The last check finds only about a third of such sessions, so about 7% of the others may still do more than was asked.

## What a session looks like

- **Request.** `voices.speak` says it. The user is quiet for 0.5 to 2.5 seconds first. The request never ends right at the border between two units.
- **First action** in the unit in which the request ends, even if people go on talking to each other after it.
- **Result** in the next unit. Typing takes one second for every 30 characters.
- **New screen** together with the result in 60% of the steps, one second later in 30%, and two seconds later in 10%.
- **Next action** as soon as the new screen is there. If the screen stays the same, it comes one, two or three seconds after the result, in 20%, 60% and 20% of the steps. In the first two lists it always comes after one second.
- **Scrolls** happen where the pointer is. If it was last outside of what the scroll moved, it is moved there first: to the recorded place, or to the middle of what moved if the recorded place is outside, too. A tick of the wheel is a ninth of the height of the screen. If the recording [only shows the direction](public-data.md#scrolls), the unit has `"amount unknown": true` in its `info`, so that training can leave out the number.
- **Long texts** are typed in several actions, because the model can write 48 tokens per unit. No screen comes between them.
- **Later trainings change some of these waits.** A model that had learned from the second list often did nothing at all if it missed the second in which the request ended. So [some actions now come later](https://github.com/wenfengwang/opendive/issues/50#issuecomment-8083533097).
- **Quiet noise** at −60 dBFS runs from the first to the last second, so that silence gives nothing away. Louder noise in a clip would end together with the request, so a clip may have none. 171 clips had been recorded with background noise. `voices.speak` had mixed it in, so it was known to the sample and could be taken out again. Before the first word, in every pause and after the last word, these clips are now within 1 dB of −60 dBFS.

**Sources.** A session names AgentNet and the id of the recording, the voice, and the model that wrote the request.

All random choices depend on the id of the task only. The same command writes the same files.

## A sentence before every action

**The sentences didn't help enough, so later lists have none.** A second version of the sessions has a short thought before every action, such as "Open the Extensions menu." Everything else is the same. The same model was trained with and without them ([result in #50](https://github.com/wenfengwang/opendive/issues/50#issuecomment-8079822832)). With them, 3.0 points fewer clicks were close to the recorded place (95% interval: 0.2 to 6.0 fewer). On 507 desktop tasks there was [no clear difference](https://github.com/wenfengwang/opendive/issues/50#issuecomment-8084594261): 169 were done with sentences and 158 without.

**Who writes it.** An open vision model, [Qwen3.6-35B-A3B-FP8](https://huggingface.co/Qwen/Qwen3.6-35B-A3B-FP8/tree/c653bba46dfa06e9658dcc0b0dc87fe4685f14a2) (Apache-2.0). AgentNet has thoughts of its own, but a closed model wrote them, so we don't read them.

**What the model sees.** The request, the earlier actions with its own sentences, the screen before the action with a ring around the recorded point, a close-up of that place, and the screen right after the action. It never sees anything later. The screen after the action is there so that the model knows what was clicked. The sentence may only say what can be known before.

**What a program checks.** A sentence that fails is asked for again, up to four times:

- at most 20 tokens, and at most 48 together with the action
- no numbers except those written on the target, in the request or in the typed text, so no coordinates
- no mention of the ring or the pictures
- before `finish`, it says what shows that the task is done

**How good it is.** Claude looked at 100 random sentences, together with the screens before and after. **6 were wrong** (Wilson 95%: 2.8% to 12.5%), and the bar was 10. No person has checked them.

| Wrong | Example |
| ---: | --- |
| 4 | It names another thing than the one that was clicked: the profile picture instead of the bell next to it |
| 1 | It selects a paragraph and calls it the heading |
| 1 | It ends the task because of a message that is no longer on the screen |

Two more are loosely worded but name the right thing. The most frequent cause is a target without any text of its own.

**A second look.** These 100 sentences are from the first list. In the second list, 5 of the first 21 that we looked at were wrong. The model sees its own earlier sentences, and it repeats a mistake over several steps. So we ask it again without them: what is in the ring, what does the sentence name, and is it the same thing? It said no for 9% of the clicks, among them all 5 wrong sentences and none of the 16 right ones. These sentences are written again, and the new one has to pass the same question. This check is not in the repository, because the sentences are no longer used.

- Of the 32,021 sentences in the second list, 2,778 were replaced. 114 of the 2,207 sessions still have a sentence that doesn't pass. They only exist without sentences.
- For drags the question is a poor judge: 14 of 24 sentences that it refused were right. For `finish`, the new sentences were often worse. Both keep their first sentence unless a simple rule finds a fault.
- Claude then looked at 40 new random sentences. **2 were wrong** (Wilson 95%: 1.4% to 16.5%), and the bar was 2. No person has checked them.

**What did not help:**

- **Not showing the screen after the action.** In 41 steps that we compared, about 10 sentences were wrong without it, and about 5 with it.
- **Asking first what the target is, and then for the sentence.** Where the two ways named different things in 314 steps, asking once was wrong in 6 of 33 cases, and asking twice in 13 to 18.
- **Letting the model reason first.** It named more targets wrongly, and it was twice as slow.
- **Other close-ups.** On 360 boxes with known text the model reads 84.4% with a ring. A closer view or the point as numbers did not do better.

## How to redo it

Run everything from `server/tools`, after the steps in [How to redo it](public-data.md#how-to-redo-it). `$SCREENSPOT` is the zip with the pictures of ScreenSpot-v2, and `$MODEL` a server that [`open_model.py`](../../server/tools/public_data/open_model.py) describes.

```sh
python -m public_data requests $DATA/agentnet requests.jsonl --count 1000
python -m public_data screens $DATA/agentnet $OUT requests.jsonl --test-screens $SCREENSPOT
python -m voices.speak requests.jsonl speech
python -m public_data sessions $DATA/agentnet $OUT requests.jsonl --speech speech --name plain --count 1000 --tokenizer $TOKENIZER

python -m public_data thoughts $DATA/agentnet $OUT thoughts.jsonl requests.jsonl --url $MODEL --after --tokenizer $TOKENIZER
python -m public_data sessions $DATA/agentnet $OUT requests.jsonl --speech speech --name with-thoughts --count 1000 --thoughts thoughts.jsonl --tokenizer $TOKENIZER
```

`--apart` takes the lists of the test sessions, and `--alike 0.95` also keeps out screens and requests that are almost the same.

`goals` picks the tasks for which an open model writes the request, and `personal` leaves out those with personal details. [`wording`](request-wording.md) then writes the requests. A task can have another session with another request, for example in the other language: its clip has an id of its own and names the task in `task`.
