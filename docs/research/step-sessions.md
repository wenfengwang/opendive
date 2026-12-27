# One request after another, and users who interrupt

[Choose, check and convert public data (#56)](https://github.com/wenfengwang/opendive/issues/56) · [Whole tasks from AgentNet](public-sessions.md) · [Session files](../design/session-file.md)

**These sessions teach the model to stop when a request is done, and to stop when the user says so.** They are made from the same recorded tasks as the [whole tasks](public-sessions.md), which teach neither. In the list that an early model had learned from, all 2,348 seconds with a new screen after the first action had another action or the end of the task in them. On 22 tasks that need a single click, that model answered 129 of 133 new screens after the click with another click.

| List | English | Mandarin | Hours | What happens |
| --- | ---: | ---: | ---: | --- |
| One request after another | 286 | 251 | 14.2 | The user asks for one to five steps at a time, and does others alone |
| Interruptions | 407 | 383 | 15.6 | The user says something while the model works |

It isn't known yet how much this helps. No model has been compared with and without these lists.

**The times are set by rule.** AgentNet doesn't say when anything happened. Every session says so in its `info`.

## One request after another

A task is cut into parts of one to five steps, half of them with one step. Before each part the user says what they want. The model does it, writes `finish` and listens until the next request.

**The user also does parts alone.** The screen changes, nobody has asked for anything, and the model does nothing. This happens for 4,762 new screens. A part gets no request if one of its steps can't be learned, if it types a text that nobody would dictate, or if no request passes the checks.

| Steps | 1 | 2 | 3 | 4 | 5 | All |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Requests | 1,793 | 587 | 208 | 121 | 66 | 2,775 |

### Who writes the requests

[Qwen3.6-35B-A3B-FP8](https://huggingface.co/Qwen/Qwen3.6-35B-A3B-FP8/tree/c653bba46dfa06e9658dcc0b0dc87fe4685f14a2) (Apache-2.0), an open vision model.

1. **It looks at each step twice.** Once it sees the screens before and after, and says what the action was aimed at and what it did. Once it sees only the screen before, and says what the action will do. If the two don't agree, nobody asks for this step.
2. **It writes what the user said**, from the recorded actions, the screens and the earlier requests of the session. Half of the requests say what to do ("open the File menu"), half say what for ("save it as a PDF"). Mandarin is written directly, not translated.
3. **It checks the sentence.** Does it ask for all that was done and for nothing else? Would somebody else find the same place on the screen from these words? Programs look for names, places on the screen and numbers that nobody would say.

From 564 tasks came 6,337 parts. 3,388 had a request that passed these checks. Later checks took out another 613: the target found from the words alone wasn't where the recording clicked, the last screen didn't show what had been asked for, or the recorded speech couldn't be read back.

### How good they are

Claude looked at them together with the screens. No person has checked them.

- **3 of 72 were wrong** in the last random sample (4%, Wilson 95%: 1% to 12%). They were taken out.
- After that Claude looked at the exact place of all 3,950 clicks and took out another 15 requests. Most of them said "column D" or "this item" where the recording clicked a single cell or the item next to it.
- An open model that sees a close-up of the clicked place doubted 7.6% of 3,236 clicks. About a third of these were really wrong.

### Requests that lean on what was said before

441 requests are short because something came before: "and the one below", "close it again", "the third one". The recording decides where this is possible. A program compares the two steps and finds the same switch, the next row, a window that was just opened or a menu that has just come up, and the model says the request again that way. The request before stays as it was.

**Only 73 of them need what happened before.** The others can be understood from the screen alone. So this list teaches a way of speaking, not remembering.

### When to act

- **A request can end anywhere in a second.** Each tenth of a second has 9% to 11% of the ends.
- **With less than 0.15 seconds left in that second, the first action comes in the next one.**
- **Some first actions come 1 to 3 seconds late**, 14% of the rest. The late action is learned, the seconds before it aren't.
- **What was said completely is begun in a pause, even if more follows.** "Open the Insert menu… and choose Pivot Table" opens the menu in the pause. This happens for 245 actions. Nothing is called finished before the user has been quiet for a second.
- **What can't be taken back waits for a full second of quiet**: sending, publishing, paying, deleting for good and inviting. There are 18 such requests.
- **If something is still missing, the model waits.** "Set the font size to…" is no request yet. 879 pauses of 0.2 to 1 seconds teach this, and after 2,073 pauses of that length the model acts because all it needs has been said.
- **After `finish` the model listens.** With 1 to 2 seconds of quiet there are 1,522 seconds with an action or an end and 1,655 without, with 2 to 3 seconds 1,026 and 1,743.

An open model says which words are a whole request and what can't be taken back. It often got the second wrong: at first it counted "Open VLC media player". So it writes down what will have happened, judges that, and a list of words such as "submit" has to agree. Claude read all 245 early actions and looked at 24 of them on the screen. All were right.

## Interruptions

A session with one request, in which the user speaks again while the model works.

| | English | Mandarin | What the model does |
| --- | ---: | ---: | --- |
| "Stop", and nothing more | 80 | 81 | Nothing new, from the second in which this is clear until the end |
| "Stop", and later "go on" | 82 | 73 | The same. Then it goes on with the next step |
| Something that changes nothing, such as talk with somebody else, a word to oneself or praise | 167 | 159 | It works on as if nothing had been said |
| The same with a word like "stop" or "wait" in it: "we stopped by the store" | 78 | 70 | It works on |

- **Nothing but the words tells them apart.** All four come at random moments, with at least two actions still to do. Results and screens are late by random amounts in all four alike, and the noise in the room is the same before and after.
- **New screens still arrive after "stop".** The model must not take them as a sign to go on. In some sessions the user does the next steps by hand.
- **If an action is open at that moment, the model writes `interrupt`.** Half of the time this comes too late and the action succeeds, as the [format](../design/model-format.md) allows.
- **While it is stopped, the user may say something else**, such as "let me think". It still waits.
- **An action in a second in which "stop" has only begun stays**, but it isn't learned.

The open model wrote 4,172 sentences for all this. It then judged each one again, without being told what it had been written for: does it mean stop, wait, or go on? 1,737 were left. Claude read all that were used, among them 173 English and 165 Mandarin ways to say stop, and took out 26 that were ambiguous or clumsy. Another 21 were taken out because they came close to a sentence of our tests. Tasks that are close to our tests are not used at all: shopping carts, switches, deleting, signing up, forms, sending and sorting.

A program that reads only the finished sessions checked that no new action comes after any "stop", and that in the other sessions every action is there as recorded.

### "Stop" in any finished session

The sessions above are put together from the recordings of AgentNet. [`stops.py`](../../server/tools/public_data/stops.py) lets the user say "stop" in the middle of any finished session, whatever program it was recorded in. It cuts the session between two steps and uses its own pictures and its own sound. Only what the user says is new.

| The user | What the model does | Sessions |
| --- | --- | ---: |
| says "stop", is quiet for 2 to 6 seconds, and says "go on" | Nothing, and then the next step | 190 |
| says "stop", and then talks to somebody else, or to themselves | Nothing | 120 |
| says "stop", and that the rest isn't needed any more | After a second of quiet, it says that it's done. What has been done stays | 90 |
| says "stop", and after 2 to 7 seconds what they want instead | Nothing, and then the new thing | 218 |
| says something short and hurried that isn't for the computer, like "Be right there" | It works on | 110 |

- **Why:** in the list of the fifth main training, users tell the model to stop in 427 sessions while something is left to do. In only 102 (24%), it then holds still until they speak again. In all the others, they say in the same breath what to do next: something else, the same without one part, or take everything back. With these 728, it holds still in 610 of 827 (74%).
- **The 218 were made from such sessions:** only the pause between "stop" and the rest is new.
- **They are about** our own desktops, LibreOffice, other real programs and small applications. 371 are in Mandarin and 357 in English.
- **The open model was asked six times about each sentence** that ends the work or isn't for the computer, three of them after thinking. It had to be right at least five times. "Never mind" and similar words are left out there, because they could also mean that something should be undone.
- **No model has learned from them yet.** Whether they help is what a small training has to show.

## What we noticed about the recordings

- **The tool that recorded AgentNet can cover the last screen.** In 53 of 4,124 tasks its own window hides the result, so a model would learn to end a task when it sees that window. These tasks are left out.
- **Some scrolls are in the wrong place.** In 92 Ubuntu recordings the point is at two thirds of where it should be.

## What is missing

- **People.** Voices, requests and times are all made. Nobody in these sessions changes their mind about a request or complains about a mistake.
- **Memory.** See [above](#requests-that-lean-on-what-was-said-before).
- **Mistakes.** The model always does the recorded step, so it never sees what a wrong click leads to.

## How to redo it

Run everything from `server/tools`, after the steps in [How to redo it](public-data.md#how-to-redo-it) and the first four in [Training sessions made from AgentNet](public-sessions.md#how-to-redo-it). `$MODEL` is a server that [`open_model.py`](../../server/tools/public_data/open_model.py) describes.

```sh
python -m public_data parts $DATA/agentnet $OUT chosen.jsonl parts.jsonl --url $MODEL
python -m public_data follow $DATA/agentnet $OUT parts.jsonl followed.jsonl --url $MODEL
python -m public_data lines followed.jsonl lines.jsonl
python -m voices.casual lines.jsonl speech
python -m public_data talks $DATA/agentnet $OUT followed.jsonl --speech speech --name talks --count 1000 --tokenizer $TOKENIZER

python -m public_data remarks remarks.jsonl --url $MODEL
python -m public_data plan plan.jsonl said.jsonl --sessions $OUT/list.jsonl --speech $SPEECH --remarks remarks.jsonl --count 800
python -m voices.speak said.jsonl said
python -m public_data midway plan.jsonl $OUT --sessions $OUT/list.jsonl --speech $SPEECH --said said --name midway --tokenizer $TOKENIZER

python -m public_data remarks orders.jsonl --kinds stop rest "go on" shout --named --url $MODEL
python -m public_data stops orders-plan.jsonl $STOPS --sessions list.jsonl --said orders-said --name stops
```

`stops` takes a list from before background noise is added, and a plan with a row for each new session. The docstring of `write` says what is in it. The program that wrote our plan is not in the repository.

`parts --turns` takes a table of the steps that went to a [wrong place](public-sessions.md#recordings-with-a-wrong-turn). It uses only these places, and asks for what the person did right after leaving them.

These commands put the first action into the second in which the request ends. The pauses, the late first actions and everything else under [When to act](#when-to-act) were put into the finished lists by programs that are not in the repository, and so were the last checks of the clicked places.
