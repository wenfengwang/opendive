# Session files

Training and test data for the model is stored in the format on this page. A session is cut into units of one second. For each unit, the file says what arrived and what the model should write in answer. The [model format](model-format.md) defines what these parts mean and which unit something belongs to.

[`session_file.py`](../../server/src/sd_server/native/session_file.py) reads, writes and checks the files. There are two example lists, one for [training](session-file/train.jsonl) and one for [testing](session-file/test.jsonl). Their screens are drawings, and their recordings have beeps in place of words. Nothing in them was recorded and no model ran.

## Files

```text
my-data/
  train.jsonl           one session per line
  test.jsonl
  audio/000001.wav
  screens/000001.png
```

A list is a UTF-8 text file with one session per line, as a JSON object. Paths start at the folder that holds the list and can't lead out of it.

- Lists in the same folder can share recordings, screens and whole sessions, so a small and a large training set need no copies.
- An `id` stands for one session, and a list contains it only once.
- Pictures keep their original size. Don't scale or crop them.

## A session

This is one of the examples, spread over several lines:

```json
{
  "format": "opendive-session/1",
  "id": "page-5-en",
  "split": "train",
  "info": {"language": "en", "request": "Click page 5."},
  "sources": [{"name": "OpenDive examples", "version": "1", "license": "MIT", "item": "page-5-en"}],
  "unit_seconds": 1.0,
  "audio": "audio/page-5-en.wav",
  "units": [
    {"screen": "screens/page-1.png"},
    {"action": {"CLICK": [564, 903]}, "info": {"box": [547, 875, 581, 931]}},
    {"screen": "screens/page-5.png", "result": {"status": "succeeded"},
     "action": {"STATUS": "finish"}, "speech": "This is page five.", "speech_ends": true}
  ]
}
```

The user has finished speaking 1.2 seconds after the start. That is in the second unit, so the model clicks there. In the third unit the click has succeeded and page 5 is open, and the model says so.

| Field | Meaning |
|---|---|
| `format` | `opendive-session/1`. The number goes up when the meaning of a field changes |
| `id` | Name of the session |
| `split` | `train`, `dev` or `test`, explained [below](#training-and-test-data) |
| `sources` | [What the session was made from](#sources) |
| `unit_seconds` | Length of a unit. Only a model with the same setting can use the session |
| `audio` | The recording of the whole session |
| `units` | One object for each unit, in order |
| `info` | Optional [extra fields](#extra-fields) |

The recording is a WAV file with 16,000 samples a second, one channel and 16 bits. It starts with the first unit and holds only what the microphone hears: the user, other people and noise. The model's own voice is in it only if it comes back from the loudspeaker. If it ends before the last unit, silence follows. It can't be longer than the session.

## A unit

Every field is optional. An empty unit, `{}`, means that only sound arrived and the model should keep listening.

| What arrives | |
|---|---|
| `screen` | The newest picture of the screen at the end of the unit. The first unit needs one. After that, give a picture only when the screen has changed |
| `result` | The outcome of the open action, in the unit in which it arrives |

| What the model should write | |
|---|---|
| `thought` | A short thought |
| `action` | An action, spelled as in the [model format](model-format.md#actions-and-results) |
| `speech` | The words for one second. A longer reply goes on in the next unit exactly where this one stops, including the space |
| `speech_ends` | `true` if the reply is complete |

A unit can also have `info` and `learn`:

- **`"learn": false`** keeps what the model writes in this unit out of training, but the units after it still see it. This is for steps that belong to a task and are not good enough to learn from.
- **`learn` can also be a number,** the [weight](../training.md#weights) of this unit in training. `true`, the default, is 1, and `false` is 0. With 2, the unit counts twice as much. With a negative number, the model learns to write this less often.

The rules of the model format apply. There is one open action at a time, only an open action can get a result, and what the model writes in one unit has a length limit. A session may end while an action is still open.

The file doesn't store tokens, the system prompt, the number of views or how often an unchanged screen is sent again. Training adds them, so the same data works with other settings.

## Sources

`sources` lists the data sets, recordings and voices in a session, and every model that wrote or spoke part of it.

| Field | Meaning |
|---|---|
| `name` | Name of the source, always spelled the same way |
| `version` | The exact version, such as a release or a commit |
| `license` | Its license, such as `CC-BY-4.0` |
| `item` | Optional. Which speaker, picture or recording of the source was used |

## Training and test data

| `split` | Use |
|---|---|
| `train` | The model learns from it |
| `dev` | The model doesn't learn from it. Its loss is watched during training |
| `test` | Measures the finished model |

Nothing from a `test` session may appear in `train` or `dev`. The check compares pictures by their pixels, recordings by their samples, and sources by `name` and `item`. It can't tell that two pictures are almost the same, or that one speaker has two names. Whoever builds a test set has to look for that.

## Extra fields

`info` can hold anything else worth keeping, for a session or for a unit. Training ignores it and the model never sees it. An unknown field anywhere else is an error, so a misspelled name can't go unnoticed.

Use these names where they fit:

| Where | Field | Meaning |
|---|---|---|
| Session | `language` | Language of the user, such as `en` or `zh` |
| Session | `request` | What the user says, as text |
| Session | `words` | The words of the user, without those of other people, with seconds from the start of the recording: `[{"t": 0.2, "end": 0.45, "text": "Click"}]` |
| Session | `requests` | Start, end and text of each request: `[{"starts": 0.2, "ends": 1.2, "text": "Click page 5."}]`. Needed if there is more than one, or if the user goes on to talk to somebody else |
| Session | `midway` | What else the user says while the model works: `{"said": [{"starts": 7.1, "ends": 7.5, "text": "Wait."}]}` |
| Session | `kind` | `remark` if the user says something and asks for nothing, `unfinished` if the request never gets complete |
| Session | `app` | The program, such as `scalc`. If each request has its own, it goes into `requests` |
| Session | `first` | What the first step needs in a made application, such as `scroll` |
| Session | `wrong_places` | How many wrong places in a row the model goes to before it finds the right one |
| Unit | `box` | Target of the click: `[left, top, right, bottom]`, each from 0 to 1000 |
| Unit | `target` | Name of the control that the action is for |
| Unit | `what` or `about` | What the step is, in words, if there is no `target` |
| Unit | `mark` | From when on the step is [clear](clear-moments.md). `{"word": 3}` counts `words` from 0. With `"pause": true` the step goes out in the pause after that word, and with `"hold": true` once the user has finished. `"undo": false` says that it can't be taken back, also without a `word` |
| Unit | `amount unknown` | `true` if the recording shows in which direction something was scrolled, but not how far. The number in the action is an estimate then, and shouldn't be learned |

## Using the module

Write a list:

```python
write("my-data/train.jsonl", [
    Session(
        id="000001",
        split="train",
        sources=(Source("My screens", "2", "CC-BY-4.0", item="shop-17"), Source("My voices", "1", "CC0-1.0", item="anna")),
        audio="audio/000001.wav",
        units=(
            StoredUnit(screen="screens/000001.png"),
            StoredUnit(reply=Reply(action=Click((564, 903))), info={"box": [547, 875, 581, 931]}),
        ),
        info={"language": "en", "request": "Click page 5."},
    ),
])
```

Check all lists of a data set together, because test sessions are compared with the others. This needs the `transformers` package and the base model's `tokenizer.json`, but no GPU:

```bash
python -m sd_server.native.session_file my-data/train.jsonl my-data/test.jsonl --tokenizer tokenizer.json
```

It names the file and line of every session that

- has a missing or unknown field, or a picture or recording that can't be read
- breaks a rule of the model format, including the length limits
- gives a new picture that looks the same as the one before
- shares something with a `test` session

If nothing is wrong, it counts the sessions, languages, actions and sources in each list and adds up their length.

It then tries to guess in each unit whether the model should wait, act or finish, from one simple cue at a time: the last action, how loud the sound is, how large the screen is, the number of actions so far, or the time since the start or the last screen, result or action. It names every cue that does clearly better than always giving the most common answer. Some of them are fair, because after a finish it is right to wait. Others point to a hole in the data. For example, if every second after a finish is completely silent, a model can learn that silence means waiting, and that doesn't help in a real room.

Two questions should be answered by the screen alone: whether a task is finished after one, two or more actions, and whether to go on when an action has a result but no new screen comes. The program prints how often "yes" is right at each point. If that is nearly always or never the case somewhere, the model learns it as a habit. In one of our lists, the right answer from the fourth second on was always to wait, and the model often waited until the time was up.

Compare the list with the one of the last training:

```bash
python tools/list_totals.py last.jsonl next.jsonl
```

This prints the same tables for both lists, with the numbers next to each other:

- where the sessions come from, and in which programs the learned actions are
- what the first step of a request needs, and how many wrong places the model goes to first
- what the model does in the second in which the first step is clear
- how often it acts or waits after the user has been quiet for some time
- how many steps come before the model says that it's done or that it can't be done, and how often a list has that without teaching it
- how long the user has been quiet before a step that can't be taken back

It needs the extra fields `requests`, `kind`, `app`, `first`, `wrong_places`, `target` and `mark`.

Then look for changes that nobody has thought of:

```bash
python tools/list_signals.py last.jsonl next.jsonl
```

It counts what a list teaches right after each word that the user says and after each kind of step, and prints

- after which words the next list teaches something else than the last one, such as going on instead of waiting. The words for which this changes the most sessions come first
- the same for steps
- after which steps the model nearly always says that it's done, or nearly always goes on

It can't show what both lists teach wrong, what depends on when somebody speaks, or a new word with fewer than 40 sessions. It needs the extra fields `requests`, `midway`, `app`, `target` and `what`.

Turn a session into tokens:

```python
for session in read("my-data/train.jsonl"):
    history = History(codec, codec.prefix())
    for unit, reply, learn in replay(session, "my-data", codec.settings, views):
        if not history.fits(unit):
            history.shorten()
        history.observe(unit)
        history.answer(reply, learn)
```

`replay` cuts the recording into units and decides which units carry a screen. `views` is a function that cuts a picture file into the views of a `Unit`. In a long session, `shorten` [drops old screens](model-format.md#a-full-context) when the context is full.
