# Model input and output format

Training, serving and evaluation all use the format on this page. It says what the model sees in each step, what it may write, and what stays in its history. The code is [`sd_server.native.format`](../../server/src/sd_server/native/format.py), which needs a tokenizer but no GPU and no model library.

The base model is MiniCPM-o 4.5. The format follows the one published with [DuplexOne](https://arxiv.org/abs/2612.40869), and [every difference](#differences-from-duplexone) is listed with its reason.

This page covers only the model's side. What really happened on the desktop is recorded in the [event log](event-log.md), and [one section](#how-it-lines-up-with-the-event-log) shows how the two line up.

## One unit

A session is a system prompt followed by units. A unit covers one second. It holds what arrived in that second, then what the model writes in answer, in one of two forms:

```text
<unit> [screen] audio [<tool_response>result</tool_response>]
       [<think>thought</think>] <|listen|> </unit>

<unit> [screen] audio [<tool_response>result</tool_response>]
       [<think>thought</think>] [<tool_call>action</tool_call>] [<|speak|>words[<|turn_eos|>]] <|chunk_eos|> </unit>
```

Square brackets mark optional parts. The spaces and line breaks are only for reading. The second form has an action, speech, or both.

The program around the model writes the input and the closing `</unit>`. The model writes the rest, and only that part counts in the training loss.

## What is fixed and what may change

Other work can build on these now:

- the two forms of a unit, the order of the parts and the tokens that mark them
- the JSON of actions and results
- one open action at a time, with exactly one result
- what stays in history
- which unit an event belongs to
- coordinates from 0 to 1000

These may still change. Read them from `Settings` or call the code, and don't copy the values:

| Part | Now | What may change it |
|---|---|---|
| Length of a unit | 1 second | After "stop", all input has to end within a second. With one-second units, up to a full second can pass before the model even hears the word, so units may have to get shorter. |
| Views per screen | Up to nine | How much the tiles help clicking, and whether nine views can be processed in time |
| When a screen counts as changed | Any difference in the picture | A blinking cursor or a clock would send a new screen every second |
| Length of an answer | 48 tokens in a unit, marks included, and 18 of them for speech | Decoding speed, real speech timing and the first training run. A unit has to be done within its second. In our real-time service, with one session on a 96 GB GPU, a unit with nine views and all 48 tokens took 0.88 seconds in the median when the context was nearly full. The slowest of 30 took 0.94 seconds. |
| System prompt | `PROMPT` in the module | The first training run |
| A full context | [Old screens go](#a-full-context) | Whether the model still follows a request from half an hour ago |
| The command for a scroll | 50 pixels for each wheel tick, positive `dy` is down. This number is only for the command. The model writes ticks, the desktop turns the wheel by as many, and the application decides how far the page moves. In Chromium it is 120 pixels per tick. | The Mac app reads `computer.scroll` as lines, and positive `dy` as up. The desktops have to agree first. |
| More kinds of action | Not supported | Holding a key during a click or drag, or several open actions. Several would need an id in each result. |

## Decisions

### Time

- **A unit is one second long, and the length is a setting.** The base model and DuplexOne both work in one-second steps, so what the base model has learned carries over. The length must be a multiple of 0.1 s, because one audio position covers 0.1 s.
- **Whatever arrives between second k and second k+1 belongs to unit k.** The model answers when the unit ends, so it is never trained on something that had not arrived yet. `Settings.unit_at(seconds)` gives the unit.
- **Words the model writes in one unit are heard during the next second.** To cut a recorded reply into units, count seconds from its start and put each word where it begins.

### Screen

- **A screen is an overview and up to eight tiles cut from the full-size picture, row by row.** The overview shows the layout, and the tiles keep small text readable. A line break between two rows of tiles tells the model where the next row begins. Each view takes 64 positions. The base model's own image processor cuts the tiles with `max_slice_nums=8`: six for 1280×720, eight for 1920×1080. Its default of 9 can give ten views.
- **A small screen that would give a single row of tiles is enlarged first.** 960×540 becomes 1920×1080, for example. Screens in the training data nearly always have two rows of tiles, and a model trained on them clicks at half the height when it sees only one. `encoder.enlarged` picks the smallest multiple that gives two rows or more, and the picture is scaled with bicubic interpolation. With it, four models hit 75 to 86% of 111 targets on such screens instead of 14 to 43% ([#49](https://github.com/wenfengwang/opendive/issues/49)). Coordinates stay the same, because they are shares of the screen.
- **A screen is sent in the first unit, whenever it has changed, and at least every 10 seconds.** An unchanged screen costs nothing, and the refresh keeps a recent one close by. `ScreenTimer` applies this rule to the newest picture at the end of each unit.
- **Pictures can be encoded one by one or in any batches.** This changes only rounding.

### Sound

- **Every unit has its second of microphone sound, even when it is silent.** Silence tells the model that time is passing and that the user has stopped talking.
- **The model's own voice must not be in that sound.** Its words are already in the history, and it could mistake itself for the user.
- **Sound is encoded second by second, in training too.** Every second goes through the base model's own streaming code, which remembers the seconds before it. Encoding a whole recording at once would let the features of one moment use sound that comes after it, which the live model has not heard yet.

### Listening, speaking and acting

- **Listening is the single token `<|listen|>`.** It is by far the most common answer, so it should be the cheapest.
- **Speaking is `<|speak|>` and about one second of words.** `<|turn_eos|>` ends the reply, and a longer reply goes on in the next unit. A unit without speech ends the reply too, so the model can fall silent at once when the user interrupts.
- **The model can act and speak in the same unit, and the action comes first.** It can be sent as soon as `</tool_call>` is written, so talking never slows it down.
- **One action is open at a time, from the unit that writes it to the unit that brings its result.** The model can listen, speak or interrupt in between, but not start another action. This way it is always clear what a result belongs to.
- **`{"STATUS":"interrupt"}` cancels the open action.** The result of that action then says whether it was stopped in time, so the model never has to assume. A new action can follow in the unit that brings the result.
- **`{"STATUS":"finish"}` says the task is done, and `{"STATUS":"impossible"}` says it can't be done.** Both go to the program, not to the desktop, and get no result. They tell a checker when to look. The session goes on, so the user can ask for more. When the user says "stop", the model interrupts instead of finishing.
- **The model may think before anything it writes.** A thought is short, because it delays everything after it in the unit. It is trained and stays in history like any other output.
- **What the model writes in one unit takes at most 48 tokens.** Thought, action, speech and all marks count. More would take longer than the unit and delay the ones after it. A longer thought goes on in the next unit, and longer text is typed with several actions.

### Waiting

- **Every waiting unit counts in the loss and stays in history.** Training is then one plain sequence with the same tokens as the live session, and nothing has to be hidden or taken back. It costs 13 positions a second.

### History

- **Only actions that were sent stay in history.** Sent means that the action left for the desktop. If it didn't, the program takes it out before the next unit, and a unit left without action and speech reads `<|listen|>`. Otherwise the model would believe it had done something that never left the program.
- **A result enters with the unit in which it arrives.** Putting it next to its action would show the model the future.
- **A result says what the desktop did, not whether it helped.** Only a later screen can show that, so the model reports success after seeing it.
- **History keeps the exact tokens the model wrote.** Decoding them and encoding them again can give different tokens.

### A full context

- **When the next unit no longer fits into the 40,960 positions, every screen in the first 32,768 is taken out.** Sound, results and everything the model wrote stay, so no request is lost. The last 8,192 positions are untouched. With nine views they hold at least the last 12 screens.
- **The history alone decides what goes.** Training and serving therefore do the same without having to agree on anything else.
- **No step has to wait for it.** A shortened history has to go through the model again from the start. But as soon as a history is longer than 32,768 positions, it is clear which screens will go. A server can read the rest in the background and has at least 12 units to do it.
- **In training, a long session becomes several sequences.** Each token is learned once, from the history it would have when serving.
- **A session can last 25 to 40 minutes.** After that, sound and text alone fill the context, and the next unit is refused. With nine views, the first screens go after about nine minutes if the screen is only refreshed, and after about two if it changes every two seconds.

### Coordinates

- **Points are whole numbers from 0 to 1000, across and down the full screen.** They mean the same at every resolution, and DuplexOne uses them too. `to_pixel` and `to_grid` convert.

## Actions and results

An action is a JSON object with one key. Training data uses the shortest spelling, shown here. The reader also accepts defaults that are written out, but no key may appear twice. `to_commands` turns an action into the commands the desktop already takes.

| Action | Spelling | Sent to the desktop |
|---|---|---|
| Click | `{"CLICK":[500,400]}`. Other buttons and counts: `{"CLICK":{"point":[500,400],"button":"right","count":2}}`, with `left`, `right` or `middle` and 1 to 3 | `computer.click` |
| Move the pointer | `{"HOVER":[520,180]}` | `computer.move` |
| Drag | `{"DRAG":{"from":[300,400],"to":[700,400]}}`, with an optional `button` | `computer.drag`, `computer.move` and `computer.release` |
| Scroll at the pointer | `{"SCROLL":{"axis":"y","delta":-3}}` in wheel ticks. Positive is up or right | `computer.scroll` |
| Type at the cursor | `{"TYPE":"hello"}`. A newline is the Enter key. About 190 characters of plain English or 70 of Chinese fit into a unit. `Codec.cut_text` turns longer text into several actions and cuts it between words, or between characters where there are no spaces | `computer.text` |
| Press keys | `{"PRESS":"enter"}`, `{"PRESS":"ctrl+shift+t"}`. The names are in `KEYS`, and held keys go in the order `ctrl`, `alt`, `shift`, `cmd` | `computer.press`, or `computer.hotkey` with held keys |
| Cancel the open action | `{"STATUS":"interrupt"}` | A cancel for that action |
| End the task | `{"STATUS":"finish"}`, `{"STATUS":"impossible"}` | Nothing |

`backspace` removes the character before the cursor and `delete` the one after it. Recordings from a Mac often call the first one `delete`.

Every action sent to the desktop gets exactly one result. The words are the ones the desktop reports:

| Result | Meaning |
|---|---|
| `{"status":"succeeded"}` | All of its input was delivered |
| `{"status":"interrupted","code":"cancelled"}` | It was stopped partway |
| `{"status":"skipped","code":"cancelled"}` | It was dropped before any input |
| `{"status":"failed","code":"secure_field"}` | The desktop could not do it |

Every status except `succeeded` has a `code` with the reason. `cancelled` follows an interrupt. The other codes come from the desktop, and new ones may appear. An action that `succeeded` after an interrupt was cancelled too late.

A drag is three commands but still one action with one result. `to_result` gives it: the drag is `interrupted` if only part of it was carried out. When a drag is stopped, the desktop has to move the pointer back to where the drag began and let go there, so nothing is dropped halfway. That is part of stopping it, not a new action. The Mac app doesn't do this yet and lets go where the pointer is.

If typed text spells a control token such as `</tool_call>`, every `<` in it is written as `\u003c`.

## Examples

`[screen]` and `[audio]` stand for the picture and sound embeddings. Lines starting with `#` explain what happens in that second.

### Listening and waiting

```text
# The user tells a colleague: "So we moved it to Friday."
<unit>[screen][audio]<|listen|></unit>
# Nobody speaks.
<unit>[audio]<|listen|></unit>
# A message pops up on the screen. Nobody asked for anything.
<unit>[screen][audio]<|listen|></unit>
```

### Speaking while acting

```text
# "Turn on dark mode." The click goes out before the first word is spoken.
<unit>[screen][audio]<tool_call>{"CLICK":[912,48]}</tool_call><|speak|>Sure, opening<|chunk_eos|></unit>
# Settings is open. The sentence goes on while the next click goes out.
<unit>[screen][audio]<tool_response>{"status":"succeeded"}</tool_response><tool_call>{"CLICK":[120,310]}</tool_call><|speak|> Settings for you.<|turn_eos|><|chunk_eos|></unit>
# The Appearance page is open. The model takes a moment to look.
<unit>[screen][audio]<tool_response>{"status":"succeeded"}</tool_response><|listen|></unit>
```

### The user changes their mind before the action has run

```text
# "Open the March report."
<unit>[screen][audio]<tool_call>{"CLICK":[310,420]}</tool_call><|chunk_eos|></unit>
# "No, April." The click has no result yet.
<unit>[audio]<tool_call>{"STATUS":"interrupt"}</tool_call><|chunk_eos|></unit>
# The click was dropped in time, so the right one can go out.
<unit>[audio]<tool_response>{"status":"skipped","code":"cancelled"}</tool_response><tool_call>{"CLICK":[310,465]}</tool_call><|speak|>Okay, April.<|turn_eos|><|chunk_eos|></unit>
# The April report is open.
<unit>[screen][audio]<tool_response>{"status":"succeeded"}</tool_response><|listen|></unit>
```

### The user says stop

```text
# "Write a thank-you note."
<unit>[screen][audio]<tool_call>{"TYPE":"Thank you for coming on Monday."}</tool_call><|chunk_eos|></unit>
# "Stop." Half of the sentence is on the screen.
<unit>[screen][audio]<tool_call>{"STATUS":"interrupt"}</tool_call><|speak|>Stopping.<|turn_eos|><|chunk_eos|></unit>
# Typing has stopped.
<unit>[screen][audio]<tool_response>{"status":"interrupted","code":"cancelled"}</tool_response><|listen|></unit>
# Nobody speaks. The model does not start again by itself.
<unit>[audio]<|listen|></unit>
```

### A task in several steps

```text
# "Find trains to Oslo."
<unit>[screen][audio]<think>The search box is at the top.</think><tool_call>{"CLICK":[480,90]}</tool_call><|speak|>Looking for trains.<|turn_eos|><|chunk_eos|></unit>
# The search box is active.
<unit>[screen][audio]<tool_response>{"status":"succeeded"}</tool_response><tool_call>{"TYPE":"trains to Oslo"}</tool_call><|chunk_eos|></unit>
# The words are in the box.
<unit>[screen][audio]<tool_response>{"status":"succeeded"}</tool_response><tool_call>{"PRESS":"enter"}</tool_call><|chunk_eos|></unit>
# Enter was pressed, but the page hasn't changed yet.
<unit>[audio]<tool_response>{"status":"succeeded"}</tool_response><|listen|></unit>
# The list of trains appears.
<unit>[screen][audio]<tool_call>{"STATUS":"finish"}</tool_call><|speak|>Here are the trains.<|turn_eos|><|chunk_eos|></unit>
```

### A result arrives late

```text
# "Save it."
<unit>[screen][audio]<tool_call>{"PRESS":"ctrl+s"}</tool_call><|chunk_eos|></unit>
# No result yet.
<unit>[audio]<|listen|></unit>
# "Is it saved?" There is still no result, and the model says so.
<unit>[audio]<|speak|>Not yet, I'm still waiting.<|turn_eos|><|chunk_eos|></unit>
# The result arrives, and the screen shows the saved file.
<unit>[screen][audio]<tool_response>{"status":"succeeded"}</tool_response><tool_call>{"STATUS":"finish"}</tool_call><|speak|>It's saved now.<|turn_eos|><|chunk_eos|></unit>
```

## What the program around the model does

- It reads the first output token from the last input token, whatever that is. The base model's own code reads it from the audio, which would skip a result that comes after.
- It lets the model choose among all tokens and never replaces its choice. The base model's own generation code has three rules against that, and every engine that runs this format has to turn them off:
  - Once the model has written anything but `<|listen|>` or `<|chunk_eos|>`, `<|listen|>` becomes `<|tts_bos|>` until `<|turn_eos|>` is written. With this rule the model could not go on listening after a thought, an action without speech or an unfinished reply.
  - 6,965 tokens can never be written, among them line breaks and parentheses.
  - A unit always ends at its 20th token.
- It sends an action as soon as `</tool_call>` is written, and only if the JSON is valid and no other action is open.
- If a token doesn't fit the unit's form, it drops the token and closes the unit. The closing token is `<|chunk_eos|>` if the unit already has an action or speech, and `<|listen|>` if not.
- It closes the unit when nothing more fits into the 48 tokens. A thought then ends with `</think>` and `<|listen|>`, and speech with `<|chunk_eos|>`. Speech also ends at its own limit.
- An action that is too long, isn't valid or can't be sent is taken out again from `<tool_call>` on, and the unit ends with `<|listen|>`. A thought before it stays.
- It makes sure that every sent action gets one result, and that no input from the action reaches the desktop after it. If the desktop doesn't answer in time, it cuts the action off and reports `{"status":"failed","code":"timeout"}`.
- When a unit without speech cuts a reply short, it stops the voice.

## How it lines up with the event log

The [event log](event-log.md) calls a unit a step. Each unit is one `model.step`:

| In the log | In the unit |
|---|---|
| `audio` | The second of sound that the unit covers |
| `screens` | Its screen, at most one |
| `results` | Its result, from `status` and `code` in `action.finished` |
| `action.requested` | Its action. `command` is what `to_commands` returns. A drag is three actions in the log, all with the same `step` |
| `cancel.requested` | `{"STATUS":"interrupt"}` |
| `model.speech` | Its speech |
| `model.status` | `{"STATUS":"finish"}` or `{"STATUS":"impossible"}` |
| none of the last four | `<\|listen\|>`: the model chose to wait |

Nothing else in the log may reach the model. The user's words as text, `state` and `action.visible` are only for scoring. A stopped drag also has an `action.put_back` in the log. The model sees only the drag's result.

## The same choices in training and serving

Training computes a whole session in one pass. Serving computes it step by step with a cache. In bf16 the two round differently, so two choices that are almost equal can swap.

**The last layer runs in float32, in training and in serving.** The rest stays in bf16. A trained model gives the digits of a point such high scores that bf16 rounds several of them to the same number. The first of them then wins, whichever was better. In float32 every token takes 0.8 ms longer.

This is the check for every trained model:

- Compute what the live session wrote again in one pass. Each token has to be the first choice there, or at least 60% as likely as the first choice.
- At most 1% of the tokens may miss. The first token of every unit, which decides between waiting, thinking, acting and speaking, and all later tokens are counted separately, and each group has to pass.

Tokens that missed so far:

| Model | Tokens | Last layer in bf16 | Last layer in float32 |
|---|---|---|---|
| The base model, 24 sessions | 1,786 first | 0 | 0 |
| | 14,577 later | 72 (0.49%) | 1 (0.01%) |
| A first LoRA trained on 160 sessions, 69 other sessions | 419 first | 0 | 0 |
| | 874 later | 16 (1.8%), all digits of points | 1 (0.1%) |

For the LoRA, the one pass always had its last layer in float32. For the base model it had the same as the live session.

With the whole base model in float32, both ways made the same choice at all 4,393 positions we compared, so the misses come from rounding. To look for a real difference, compare in float32 with TF32 turned off. There the scores of the two ways were never more than 0.015 apart.

## Differences from DuplexOne

| | DuplexOne | Here | Why |
|---|---|---|---|
| Speaking and acting | One or the other in each unit | Both in the same unit | Talking must not slow down the work |
| Outcome of a desktop action | Only the next screen | A short result as well | An action can be stopped, dropped or refused without a trace on the screen |
| Next action | Waits for a settled screen | Waits for the result | A program can't tell when a screen has settled. The model can look and decide |
| `interrupt` | A signal about the whole task | Cancels the open action | After "no, the other one" the task goes on |
| Markers for actions and results | New tokens, `<\|act\|>` and `<\|tres\|>` | `<tool_call>` and `<tool_response>` | The base model already knows them. Its token table is full, so new ones would mean resizing the model |
| Spelling of actions | Defaults written out, 28 tokens for a click | Same schema without defaults, 11 tokens | The click goes out sooner |
| Names of keys | Such as `CTRL_L` | Such as `ctrl` | The desktop commands already use these |
| `WAIT`, `continue` | Yes | No | Listening already means both |
| `POINT` | Marks a place without moving the pointer | No | It does nothing on a desktop |
| `SWITCH_WINDOW` and window data after `<\|ws\|>` | Yes | No | They need window titles from the system. The model works from sound, screens and results only |
| `need_feedback` | A status | No | The model asks out loud |
| Calls to other tools | `<\|delegate\|>` | No | One model does the work. They can be added later |
| Thinking | Trained in one phase, later an empty block written for the model | Optional in every unit, never written for the model | There is room to think when it helps and no cost when it doesn't |

There are also two differences from the base model's own live code:

- **It never lets the model fall silent in the middle of a reply.** Here it can, because that is what an interruption needs. [The program](#what-the-program-around-the-model-does) has to turn that rule off.
- **It writes no line break between two rows of tiles.** The base model's processor for complete requests does, and the model needs it: without training, it hit 72% of 1,000 targets in screenshots with the line break and 39% without.

## Using the module

```python
codec = Codec(tokenizer, Settings())
history = History(codec, codec.prefix())

history.observe(Unit(audio=sound, views=views))
history.answer(Reply(action=Click((500, 400)), speech="Opening it.", speech_ends=True))

history.observe(Unit(audio=sound, result=Result("succeeded")))
history.generated(token_ids)
```

- **Data** is a list of `Unit` and `Reply` pairs, stored in [session files](session-file.md). Don't store tokens or write them by hand.
- **Training** calls `answer` and reads `history.ids` and `history.labels`. With `answer(reply, learn=False)` a reply is part of the history but not learned. Each span names its part, so the loss can be split: `listen` is waiting, the first token of `action` is the start of an action, and `speech` is speech. `codec.read_action` tells a click from typing.
- **Serving** feeds the spans that `observe` returns and hands every token the model picks to a `Writer`. The `Writer` sends the action, keeps the output within the grammar, and says when the unit is complete. Its `ids` go to `generated`. `to_commands` and `to_result` translate for the desktop.
- **Both of them** first ask `history.fits(unit)`. If the answer is no, `history.shorten()` takes the old screens out, and the whole history has to go through the model again. `history.without_old_screens()` tells a server ahead of time what will be left.
- **[`stream.py`](../../server/src/sd_server/native/stream.py)** does this with the base model's own encoders and decoder. Other engines are compared with it. The [evaluation](../../server/README.md#tasks-for-a-trained-model) runs on it and gets each `Reply` from `codec.read_reply`.
- `audio` and `views` are passed through untouched as the payload of their spans, where the embeddings go. `views` has a row with only the overview, then the rows of tiles.
