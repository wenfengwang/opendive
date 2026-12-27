# Sessions in which nobody asks for anything

[Training lists for the first model](https://github.com/wenfengwang/opendive/issues/50) · [How to record them](../../server/README.md) · [Session files](../design/session-file.md)

**These sessions teach the model to leave things alone until somebody asks.** Every other session of our lists has a request in it, so a model can learn that a changed screen means that there is something to do. An early model was left alone for a minute in 24 test runs. It acted in 16 of them, each time in the second in which something came up. In 4 it did harm: it placed two orders, sent a message and answered a mail.

It isn't known yet how much these sessions help. A later model that hasn't learned from them already acted in only 1 of the 24 runs, and did no harm.

| Sessions | English | Mandarin | Hours | What happens |
| --- | ---: | ---: | ---: | --- |
| Nobody asks | 71 | 78 | 2.4 | Things come up on our own desktop for 30 to 90 seconds, and nobody says a word |
| The user asks later | 110 | 121 | 3.7 | The same, but after 15 to 60 seconds the user asks for something else, and the model does it |
| The user asks about what has just come up | 33 | 26 | 0.8 | "Close that dark mode pop-up", "open the message from Barry" |
| Somebody else is working | 42 | 58 | 1.5 | The screens of a [recorded task](public-sessions.md) without its request and actions |

Without a request the model only listens: for 24,589 seconds, 2,451 of them with a new screen.

## Only the words say that there is something to do

A model could also learn that a quiet beginning means that nothing will ever be asked. So two runs of the same task begin in the same way: the same screens, the same things that come up at the same times, the same place of the pointer. In one of them the user speaks at some point.

147 such pairs were compared second by second, 5,094 seconds in all, until the user speaks. **The model listens in both, always.** The screens are the same in 135 pairs. In 4 pairs one change came a second earlier or later, in 5 four pixels differ by an amount that can't be seen, and in 3 one run shows the time as 3 PM and the other as 15:00.

## What comes up

Up to eight things in one run: windows in the middle, in a corner or across the page, notifications, mails and chat messages. 60% of the windows go away by themselves after 3 to 20 seconds. A window that is in the way is closed, but only once the user has asked for something.

[Qwen3.6-35B-A3B-FP8](https://huggingface.co/Qwen/Qwen3.6-35B-A3B-FP8/tree/c653bba46dfa06e9658dcc0b0dc87fe4685f14a2) (Apache-2.0), an open model, wrote the texts and what somebody would say about each window. Of 512 texts, 387 of 42 kinds were fit for use. The others came close to something that our tests let come up, had the name of a real company, or repeated another one. Of 868 sentences about the windows, 669 were clear enough when the model read them again.

**What our tests let come up is left out**, such as an incoming call, a survey or a website that wants to know where the user is. A list of words and a reading of all texts look for it.

## What was wrong

Claude looked at random sessions and at the last screen of every request about a message or a mail. No person has checked them. 17 of 556 sessions were taken out:

- Four asked for a message that had come without a notification. Nothing on the screen said which channel it was in.
- In five the thing to click on was cut off by the edge of its list and couldn't be read.
- Two ended although the message wasn't on the screen.
- One asked for "that notification" while another one was there, and one was a complaint rather than a request.
- Four showed an offer that comes close to one in our tests.

The program now rules out three of these: a message that can't be found, a message in a conversation that is already open behind the window, and two notifications of which either could be meant. It doesn't notice a thing that is cut off, or a complaint.

## What is missing

- **The room is quiet in all of them.** People who talk to each other are added later, when the training list is put together.
- **The times in the recorded tasks are set by rule**, because AgentNet doesn't say when anything happened.
- **Windows and notifications come from our own desktop only.** Those of Windows, macOS and real websites look different.
