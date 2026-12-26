# Training sessions made from AgentNet

[Choose, check and convert public data (#56)](https://github.com/wenfengwang/opendive/issues/56) · [What the public data can teach](public-data.md) · [How the requests are worded](request-wording.md) · [Session files](../design/session-file.md)

A recorded task of AgentNet becomes one session: someone says what they want, the recorded actions follow one by one, each with its result and the new screen, and `finish` ends it. This teaches the model to go on after each step and to stop when the task is done.

**These sessions can't teach timing.** AgentNet doesn't say when anything happened, so all waiting times below are set by us. Every session says so in its `info`.

## Which tasks are used

Of the 18,517 tasks that are left after [all rules](public-data.md#what-is-left-out), 17,573 can become a session: our format can write every action, and the task ends with success. In 9,794 of them, the model learns every action.

**In the others, some actions are not learned.** They stay in the history. The model sees that they were done and goes on from there, but it isn't trained to do the same ([`"learn": false`](../design/session-file.md)). These are:

- scrolls on Windows and macOS, points on the edge of the screen, shortcuts that may lack Shift, and letters typed into a Chinese input method ([why](public-data.md#agentnet))
- all but the first of several actions in one step, because no screen was recorded before them
- waiting, because it has no recorded length

**At least 70% of the actions of a task have to be learned.** This leaves 16,411 tasks: Windows 8,720, Ubuntu 3,903 and macOS 3,788. They have 290,181 actions to learn and 18,103 that aren't learned.

**Enter right behind a text is typed with it**, as a line break. In the recording, both are one step, without a screen between them. So nobody can check whether the screen changed in between, and we keep them as one step too.

The lists below are older. They only have tasks in which every step could be learned, and Enter was not joined yet: 8,021 tasks with 131,702 steps.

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

Every task becomes one session at most, in English or in Mandarin. Chance decides which. If no Mandarin request passes the checks, the task may still be asked in English.

| List | Requests | Sessions | Hours | Actions |
| --- | --- | ---: | ---: | ---: |
| First training list | English, the goals as they are | 1,000 | 9.5 | 15,757 |
| Test list, never in training | English, said by other people | 100 | 1.0 | 1,738 |
| Second training list | English and Mandarin | 2,207 | 20.1 | 32,104 |

The first list only has goals that can be spoken as they are. In the second one, 700 requests are such goals. An open model [wrote the others from the goals](request-wording.md), 671 in English and 836 in Mandarin.

**A third of the goals don't fit their recording.** Two open models compared 1,007 English goals with the recorded steps before we used them as requests. 221 goals leave out something that the recording does, and 124 can't be understood. All of these tasks were left out.

The first list was only checked after it had been used. 322 of its 1,000 requests leave something out, 59 can't be understood, and 30 have personal details. Later trainings use the other 589 sessions, which are 5.4 hours with 8,870 actions. In the test list, 57 of the 100 requests fit their recording, 36 leave something out, and 7 can't be understood. All 100 stay in the list, and [each has a mark](../../server/results/public_data/agentnet_test_requests.jsonl), so that the 57 can be scored on their own. Two open models checked them twice, and Claude decided. No person has checked them.

## What a session looks like

- **Request.** `voices.speak` says it. The user is quiet for 0.5 to 2.5 seconds first. The request never ends right at the border between two units.
- **First action** in the unit in which the request ends, even if people go on talking to each other after it.
- **Result** in the next unit. Typing takes one second for every 30 characters.
- **New screen** together with the result in 60% of the steps, one second later in 30%, and two seconds later in 10%.
- **Next action** as soon as the new screen is there. If the screen stays the same, it comes one second after the result.
- **Long texts** are typed in several actions, because the model can write 48 tokens per unit. No screen comes between them.
- **Quiet noise** at −60 dBFS runs from the first to the last second, so that silence gives nothing away. Louder noise in a clip would end together with the request, so a clip may have none. 171 clips had been recorded with background noise. `voices.speak` had mixed it in, so it was known to the sample and could be taken out again. Before the first word, in every pause and after the last word, these clips are now within 1 dB of −60 dBFS.

All random choices depend on the id of the task only. The same command writes the same files.

## A sentence before every action

**The sentences didn't help enough, so later lists have none.** A second version of the sessions has a short thought before every action, such as "Open the Extensions menu." Everything else is the same. The same model was trained with and without them ([result in #50](https://github.com/wenfengwang/opendive/issues/50#issuecomment-8079822832)). With them, 3.0 points fewer clicks were close to the recorded place (95% interval: 0.2 to 6.0 fewer). On our own desktop tasks there was no clear difference: 107 of 287 done with sentences, 102 without.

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

`goals` picks the tasks for which an open model writes the request, and `personal` leaves out those with personal details. A task can have another session with another request, for example in the other language: its clip has an id of its own and names the task in `task`.
