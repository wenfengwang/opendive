# OpenDive Research Methodology

[#43](https://github.com/wenfengwang/opendive/issues/43) sets the current route, models and stages. This page covers only how we study the problem and judge the results. Older plans in `docs/plan` that differ from #43 are kept as a record, not as instructions.

[Our goal](PRINCIPLES.md) is to match OpenAI SkyDive at operating a computer by voice in real time, using only open-source technology and our own framework for testing, training and inference. You shouldn't have to plan the whole task, explain it in full and then wait for the computer to act. As you watch things change on the screen, you can add instructions, change your mind or call a halt at any time.

## Separate the questions

Suppose you're organizing invoices. You say, “Oh, just the PDFs,” but the model keeps moving images. Did it misunderstand you, or was it not listening at all while it worked? Did it understand you but forget the original task? Or did it never know how to tell file types apart?

If we test the hardest tasks and real-time interaction only together, it's hard to tell what to fix when something goes wrong. So we separate three questions:

- On simple tasks, **can we get continuous interaction to work at all?**
- As tasks get harder, **can the model keep interacting continuously without losing its original intelligence?**
- In everyday use, **can we match what it's like to use SkyDive in real life?**

These are questions to ask about any result, not stages or an order of work.

## Listen, watch and act at the same time

A task as simple as opening Settings already exposes the hardest part of continuous interaction: **before you finish speaking, some actions are already clear enough to take and others aren't.**

### What do we need to solve?

- How can the model understand [a continuous stream of audio](native-audio-alignment.md) directly, without a transcript?
- How can it keep watching and understanding changes on the screen so it knows what its actions did?
- How can it take in new information as it thinks, use it and still make progress on the task?
- How can the model decide for itself when to wait, when to act and when to ask?
- How can it hear you interrupt while it's acting or speaking and tell whether you're adding a detail, changing your mind or telling it to stop?
- How do we train the model to make decisions continuously, so it knows both what to do and when to do it?

### What should this feel like?

> You: “Open Settings and turn on…”
>
> The model has already opened Settings and is waiting for you to continue.
>
> You: “Bluetooth… actually, turn on Wi-Fi.”
>
> The model goes to the Wi-Fi page.
>
> Before it touches the switch, you say, “Wait, don't.”
>
> The model stops immediately. The switch stays as it was.

If the next thing you say is “Yes, turn it on,” the model should continue. A model that always waits for you to finish speaking before it acts hasn't learned this skill. Neither has one that stops every time it hears a new sound.

## Complete real computer tasks

A model can keep up every time you change your mind and still fail to finish the job. Harder tasks answer a key question: **If a model can already solve complex tasks, will it still be as smart once we give it full-duplex capabilities?**

### What do we need to solve?

- How do we preserve the model's ability to read the screen, reason and plan several steps ahead?
- How can it remember your goal over a long stretch of time and tell whether a new instruction adds a constraint, changes the order of the work or replaces the original plan?
- How can it work across apps and find the target again when windows switch or a list gets reordered?
- How can it tell when an action had no effect or when it made a mistake, and recover on its own?
- How can it ask when it genuinely needs more information, understand your answer and pick up where it left off?
- After a long interaction, what information still matters and what's no longer valid?

### What should this feel like?

> You: “Organize last week's invoices in my Downloads folder by company.”
>
> The model opens Downloads and starts looking for invoices.
>
> You: “Oh, just the PDFs. Leave the images alone.”
>
> You: “Do Microsoft's first.”

The model handles Microsoft's invoices first, then moves on to the other companies. Throughout, it organizes only last week's PDF invoices and leaves the images where they are. You don't have to explain the whole task again.

Here we need to distinguish two kinds of failure. In one, the original model couldn't do the task even with all the time it needed. In the other, it could do the task until we added continuous interaction. That's a capability we lost in the process. We can't hide that loss by switching to a stronger model.

## Match SkyDive in everyday use

In real work, you may not know what you want to do next until you see an intermediate result. The model has to solve hard problems and keep up with you the whole time it's thinking and acting.

### What do we need to solve?

- How do we preserve a strong base model's general intelligence so it can handle long, complex tasks across apps as your goal gradually becomes clear?
- How can it pick out fine details on the screen and understand what you mean by “this one” or “the one from a moment ago”?
- How can it reason through hard problems and still react immediately? It can take more time to think, but how do we make sure you never have to wait for it to stop?
- How can it hold a natural two-way conversation and know when to ask, when to explain and when to keep working quietly?
- How can it distinguish an idea you're discussing from an action you've authorized?
- Can we sustain this kind of interaction over long periods with the computing resources we'd have in practice?

### What should this feel like?

> “Help me with this… yes, the spreadsheet we were just looking at.”
>
> “Add the figures for the same period last year, too.”
>
> “Wait, doesn't this number look off? Find out why.”
>
> “Hmm, let's stick with the original formatting.”
>
> “Okay, send it to them.”

You don't have to write out a complete instruction in advance. The model follows the conversation, finds out why the numbers differ and keeps the original formatting. If it's unclear who should receive the spreadsheet, it asks first. It must also obtain any authorization and confirmation required to send it.

In the end, three things matter equally: **response speed, task success rate and how natural it feels to work with the model**. It must get started promptly, change course when you do and actually stop when you say “stop.” It must also get the job done right, without sending anything by mistake or making unintended changes. You shouldn't have to keep repeating yourself and correcting mistakes to keep the work moving.

## What carries over?

We can't assume that what works on one model will work on another. What matters is that we preserve the capabilities we've verified and stay clear about which problems remain unsolved.
