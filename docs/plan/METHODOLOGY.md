# OpenDive Research Methodology

**Small models tell us whether the method works. Midsize models tell us whether it preserves their intelligence. Large models tell us what we can ultimately achieve.**

[Our goal](PRINCIPLES.md) is to match OpenAI SkyDive at operating a computer by voice in real time, using only open-source technology and our own framework for testing, training and inference. You shouldn't have to plan the whole task, explain it in full and then wait for the computer to act. As you watch things change on the screen, you can add instructions, change your mind or call a halt at any time.

## Why three stages?

Suppose you're organizing invoices. You say, “Oh, just the PDFs,” but the model keeps moving images. Did it misunderstand you, or was it not listening at all while it worked? Did it understand you but forget the original task? Or did it never know how to tell file types apart?

If we start with the strongest model, the hardest tasks and real-time interaction all at once, it's hard to tell what to fix when something goes wrong. So we separate three questions:

1. On simple tasks, **can we get continuous interaction to work at all?**
2. As tasks get harder, **can the model keep interacting continuously without losing its original intelligence?**
3. With the most capable open-source models, **can we match what it's like to use SkyDive in real life?**

All three stages focus on native full duplex and end-to-end computer use from day one. The same model keeps listening, watching, thinking, talking with you and acting. We won't transcribe speech, decide whether you've finished speaking and then hand the task to another model.

## Stage 1: Teach the model to listen, watch and act at the same time

**Model size: 2B–4B. Our first choice is Qwen3.5-4B. We'll compare it with Gemma 4 E4B, which natively accepts audio and images.**

We're not trying to maximize intelligence yet. We use small models because we need to try different ideas repeatedly. A task as simple as opening Settings already exposes the hardest part of continuous interaction: **before you finish speaking, some actions are already clear enough to take and others aren't.**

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

## Stage 2: Let the model complete real computer tasks on its own

**Model size: 8B–14B. Our first choice is Qwen3.5-9B. We'll compare it with Gemma 4 12B.**

A model can keep up every time you change your mind and still fail to finish the job. We use midsize models from the same families to answer a key question on harder tasks: **If a model can already solve complex tasks, will it still be as smart once we give it full-duplex capabilities?**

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

Here we need to distinguish two kinds of failure. In one, the original model couldn't do the task even with all the time it needed. In the other, it could do the task until we added continuous interaction. That's a capability we lost in the process. We can't hide that loss by switching to a bigger model.

## Stage 3: Match SkyDive in everyday use

**Model size: 27B–35B or larger sparse models. Our first choice is Qwen3.8-27B. We'll compare it with Qwen4-35B-A3B on the same tasks and use UI-Mate-27B as a point of comparison specifically for computer use.**

At this stage, we want to know how far we can go. In real work, you may not know what you want to do next until you see an intermediate result. The model has to solve hard problems and keep up with you the whole time it's thinking and acting.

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

## What carries over from one stage to the next?

We want to develop a method for turning strong open-source base models into native full-duplex models for computer use. Along the way, we want to collect data from real interactions, build task environments and develop our own framework for testing, training and inference. We're not gradually training a small model into a large one. Nor can we assume that what works on one model will work on another.

The research questions build on one another, but the work doesn't have to happen in sequence. While we test how well small models handle continuous interaction, it's worth comparing the capabilities of large models on real computer tasks. We can also start collecting data and building environments that all three stages can use. The models we've named are starting points and can change as we learn more. What matters is that we preserve the capabilities we've verified and stay clear about which problems remain unsolved.
