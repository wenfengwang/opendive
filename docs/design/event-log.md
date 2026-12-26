# Event log

Each episode on a test desktop writes one log. It puts everything on one timeline: what the user said, what the model was given, what the model said and did, and what changed on the desktop. Scoring, training data and delay measurements all read this log.

For every action, the log keeps three facts apart: the model asked for it, the desktop received it, and it happened.

[`eventlog.py`](../../server/src/sd_server/eventlog.py) writes, reads and checks logs. These examples were written by hand to show the format. Nothing in them was recorded and no model ran.

- [work-while-listening](event-log/work-while-listening.jsonl): the model acts while the user is still talking.
- [stop-while-typing](event-log/stop-while-typing.jsonl): the user says "stop" and the typing ends partway.
- [click-before-hearing](event-log/click-before-hearing.jsonl): the user takes a request back, but the click goes out before the model has been given those words.
- [correction-zh](event-log/correction-zh.jsonl): a Mandarin request that is corrected mid-sentence.

## File

A log is a UTF-8 text file with one JSON object per line. The first line describes the episode:

| Field | Meaning |
| --- | --- |
| `format` | `opendive-events/1`. The number goes up when the meaning of an existing field changes |
| `episode`, `task` | Names of this episode and of its task |
| `agent` | What operates the desktop: a model and its version, a reference solution, or a program that does nothing. The rest of this page calls it the model |
| `start` | Unix time at the start of the timeline |
| `err` | Error in seconds for every event that does not give its own |
| `pointer` | Optional. Whether the screenshots show the mouse pointer |

Every other line is an event, such as `{"event": "action.started", "t": 4.6737, "action": "cmd_1"}`.

- Lines are in the order they were written, which can differ from the order in which things happened. Sort by `t`.
- If an event is not in the log, it did not happen.
- If there is no `end` event, the episode crashed.
- Any line may have extra fields. Skip events and fields you do not know.

## Time

`t` is the number of seconds since the episode started, on the monotonic clock of the machine that runs the desktop. This clock never jumps, and all containers on one Linux machine read the same one.

`err` is a bound. The event happened at most `err` seconds before or after `t`, and the same goes for the other times in that event, such as `end`. The words of the user are the exception. Their times come from a program that finds words in speech, and up to 5% of them can be off by more than their `err`. One event certainly came after another only if they are further apart than both errors added together. If they are closer, the log cannot tell which came first.

Times read from another clock, such as that of a model server on a different machine, are converted before they are written. To compare two clocks, ask the other machine for its time and note when you asked and when the answer came. The other clock was read somewhere in between, so:

```text
offset = other clock - (asked + answered) / 2
err    = (answered - asked) / 2
```

This bound holds even when one direction takes longer than the other. `clock_offset` applies it to the fastest of many exchanges. Clocks drift, so compare them again during the episode. The error of a converted time is the usual error, plus the error of the comparison, plus how far the offset has moved between comparisons.

## Events

### What the user says and what changes

| Event | `t` | Other fields | Where the error comes from |
| --- | --- | --- | --- |
| `user.word` | The word starts to play | `end`, `text`, and `line`, the line of the script it belongs to | Word times within the speech clip, and playback running late |
| `user.sound` | Somebody began to speak into the microphone | `end` | The way from the microphone, and telling a voice from the room |
| `state` | The checker looked inside the applications | `value`, everything it saw | Time since it last looked |

`user.word` covers every word that was played, including fillers, repeats and words the user then takes back. It covers only the person giving the task, not other voices.

A real person has no script, so a log has `user.sound` instead of `user.word` then: when somebody was speaking, but not who it was or what they said. The time is when the model could hear it.

`state` is written at the start and after every change, always with the complete value. Each task defines what the value holds. It only holds what is in the applications. What the test keeps track of for itself, such as how many lines have been said, stays out, so nobody mistakes it for a change that the model made.

### What the model is given and what it says

| Event | `t` | Other fields | Where the error comes from |
| --- | --- | --- | --- |
| `screen` | The screenshot was taken | `id`, and optionally `size` and `file` | Time the capture took |
| `model.step` | The input of this step was fixed | `id`, and `end`, when the output was complete. `audio`, `screens` and `results` list the input | Clock comparison, if the model runs elsewhere |
| `model.speech` | The user could start to hear it | `end`, `text`, `step` | Playback running late |
| `model.status` | The model had written it | `status`: `finish` if the model says the task is done, `impossible` if it says the task can't be done. `step` | Clock comparison, if the model runs elsewhere |

`audio` is `[from, to]`: the stretch of the timeline whose sound the model was given in this step. A gap between two steps is sound the model never got. `screens` lists screenshots by `id`. `results` lists the actions whose results the model was given. A field is left out when there was no such input.

**The model is given only what `model.step` lists.** Everything else here, including the user's words as text, `state` and `action.visible`, is for scoring and must never reach it.

`model.status` is only what the model says. Nothing is sent to the desktop, and the episode goes on. Whether the task was really done is for the checker to decide, from `state`.

A step that no action, cancel, speech or status refers to is one where the model chose to wait.

### Actions

All of these have `action`, the id of the action.

| Event | `t` | Other fields | Where the error comes from |
| --- | --- | --- | --- |
| `action.requested` | The model had written the action | `command`, exactly as sent to the desktop, and `step` | Clock comparison, if the model runs elsewhere |
| `action.sent` | It left the model's side | | The same |
| `action.received` | The desktop read it | | Reading the clock |
| `action.started` | Just before its first input | | Reading the clock |
| `action.visible` | The first capture that differs from the last one before the action started, ignoring the pointer | | Time since the previous look at the screen |
| `action.put_back` | A drag had been stopped, and the desktop was about to take the pointer back | `at`, the pixel `[x, y]` where the button had gone down | Reading the clock |
| `action.finished` | The desktop was done with it. **No input from this action comes later** | `status`, and `code` with the reason if it did not succeed | Reading the clock |
| `action.result` | The result reached the model's side | | Clock comparison, if the model runs elsewhere |
| `cancel.requested`, `cancel.sent`, `cancel.received` | As for actions | `step` on the first one, if it was the model that asked | As for actions |

`action.visible` says when the screen changed. It does not prove that the action caused the change or did the right thing; use `state` for that. It is missing when nothing changed.

A drag is three actions with the same `step`: press the button, move, let go. If it is stopped in between, the desktop moves the pointer back to where the button went down and lets go there. These two inputs come between `action.put_back` and `action.finished` of the action that was stopped. They are part of stopping, not a new action, and the model did not ask for them.

A control that follows the pointer, such as a slider, goes back with it, which amounts to undoing the drag. Something can still be left behind: a card may drop to the end of its own column, a slider that was not grabbed at its center ends up slightly off, and if the pointer had hardly moved, the application sees a click. `state` shows what was left.

`step` is missing when a cancel came from the program running the episode, and for agents that do not work in steps, such as a reference solution.

| `status` | Meaning |
| --- | --- |
| `succeeded` | All of its input was delivered. Whether it was the right thing to do is a separate question |
| `interrupted` | It was stopped partway |
| `skipped` | It was dropped before any input |
| `failed` | The desktop could not do it |

A cancelled action that still `succeeded` was cancelled too late. One with no `action.sent` was withdrawn before it left the model's side.

### The episode itself

| Event | `t` | Other fields |
| --- | --- | --- |
| `clock` | Another clock was compared | `of`, the name of that clock, `offset` and `err`. A reading of that clock minus `offset` is a time on this timeline |
| `end` | The episode was over | `reason`: `finished`, `limit` when it ran out of time or steps, or `error` |

## Reading a log

- **Which words had the model heard when it asked for an action?** Those whose `end` is no later than the end of `audio` in the action's step. In `click-before-hearing`, the user finishes "No" at 2.31 and the click is requested at 2.466, but that step was only given sound up to 2.0.
- **What had the user said when an action happened?** The words whose `end` is before its `action.started`. This does not depend on what the model had been given.
- **How long did stopping take?** From the `end` of "stop" to the `action.finished` of the running action. In `stop-while-typing` that is 6.61 to 7.183, or 0.57 seconds.
- **Did the model speak and act at once?** The speech and the action have the same `step`.
- **Was the task done when the model said so?** Give the checker the last `state` before `model.status`.

```python
from sd_server import eventlog

episode = eventlog.load("docs/design/event-log/stop-while-typing.jsonl")
assert eventlog.check(episode) == []
stop = next(w for w in episode.all("user.word") if w["text"] == "Stop")
finished = episode.actions()["cmd_1"]["finished"]
print(finished["t"] - stop["end"], "±", finished["err"] + stop["err"])
```
