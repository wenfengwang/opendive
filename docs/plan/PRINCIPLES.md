# OpenDive's North Star

**Match OpenAI SkyDive at operating a computer by voice in real time, using only open-source technology and our own framework for testing, training and inference.**

We're dropping the cascade. We won't build a pipeline that first recognizes speech, then decides whether you've finished speaking and finally hands off to an executor to issue commands.

**We're all in on one model that listens, watches and acts at the same time.**

Our goal is a single open-source model for real-time, end-to-end computer use with native full duplex.

It should be able to:

1. Keep listening to you and watching the screen at the same time.
2. Start acting on what's already clear before you finish your sentence.
3. Understand new instructions while it works.
4. Change its plan immediately when you change your mind.
5. Stop immediately when you say “stop.”
6. Complete complex, multi-step tasks on its own based on what actually changes on the screen.
7. Talk with you naturally and ask questions when it needs to.
8. Match SkyDive in response speed, task success rate and how natural it feels to work with.

Compatibility with the OpenDive client isn't the goal. MiniCPM isn't the goal. 200ms isn't the goal. Even training a model isn't the goal. These are all means to an end.

## What we won't compromise on

The same open-source model must understand you, read the screen and decide when to ask, where to click and when to stop. At any given moment, it can base its decisions only on the audio, screen images and action results it has actually received so far, plus its own history. No separate model judges what you meant or locates targets on the screen. The executor doesn't make decisions for it either.

You can take over at any time. The model must never bypass your permissions or safety restrictions.

## Intelligence and real-time interaction

We start with open-source base models that have a real shot at full duplex in real time. The first thing we look at is the upper limit of each model's intelligence. Given all the time it needs to think, can it understand your goal, make sense of what's on a real screen and complete a complex, multi-step task on its own? Can it spot and correct its own mistakes?

Figuring out what to do next, finding the right place to click, understanding what you mean and knowing when to act are different skills. A model can click quickly and precisely and still do the wrong thing.

Real time doesn't mean the model has to figure everything out in 200ms. It should act promptly on simple requests and take more time to think through hard ones. Even while it thinks, it must keep listening and watching. You can interrupt at any time. If you change your mind, it adjusts. If you say “stop,” it stops immediately.

## How we'll know we've matched SkyDive

You start saying, “Write an email to Alex…” and the compose window opens while you're still talking. There are two people named Alex, so the model asks which one you mean before going any further. As it picks an attachment, you change “this week's quote” to “last week's,” and it switches to the right file. If you say “stop,” the email must not go out. You shouldn't have to grab the mouse to prevent it.

We compare three things on the same real tasks. All three matter equally:

- **Response speed:** The model acts as soon as your request is clear, changes course when you do and stops immediately when you tell it to.
- **Task success rate:** It does what you most recently asked, without sending anything by mistake or making unintended changes.
- **Natural interaction:** You can jump in at any time without having to repeat yourself. When the model needs more information, it asks. You don't have to watch its every move to catch mistakes.

## Freedom to explore

**We can explore. We can fail. We don't assume we know the technical answers up front.** Within the bounds of our goal and the approach we've committed to, we encourage trying different base models, architectures, training methods and ways to run inference.

Not every experiment has to improve the final results directly. Confirming or disproving an important hypothesis, ruling out a dead end or uncovering a problem we didn't know about all count as valuable research.

When the evidence shows an approach won't work, we change course. The time and resources we've already spent are no reason to keep going.
