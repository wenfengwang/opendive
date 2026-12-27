# How recorded goals become spoken requests

[Natural spoken requests, with the time of every word (#57)](https://github.com/wenfengwang/opendive/issues/57) · [Training sessions made from AgentNet](public-sessions.md) · [Voices](../../server/tools/voices/refs/README.md)

People wrote a goal for every recorded task of AgentNet. Many goals read like a manual, and at least a quarter don't fit what the recording shows. An open model words them the way somebody talks to a computer, in English or in Mandarin. A program and a second open model then check every request.

**A request has to ask for everything that the recording does, and for nothing else.** If it leaves something out, the model learns to do things that nobody asked for.

## What became of the goals

4,744 recorded tasks went through all steps for the [second training list](public-sessions.md). Fewer than half of them could be used:

| What became of the goal | Goals | Share |
| --- | ---: | ---: |
| In the training list | 2,207 | 47% |
| Passed later, or has no good recording | 111 | 2% |
| **Something is done, but not said** | 1,199 | 25% |
| Nobody can tell what is wanted | 553 | 12% |
| The wording changes something or leaves it out | 267 | 6% |
| A program refused it: strings that have to be spelled out, long texts to type, a missing name or number | 282 | 6% |
| Personal details or a password | 112 | 2% |
| Not finished | 13 | 0% |

"Done, but not said" means that the recording does something that the request doesn't ask for: it picks a colour, a date or a seat, or it switches something else off as well. Most of the time the goal itself leaves it out, so no other wording can help.

**Of 200 more tasks, 90 passed.** 50 of 91 goals could be said as they are, and 40 of the other 109 were worded: 31 at the first try, 3 at the second, and 6 in English after Mandarin had failed. In half of these 200 tasks some steps can't be learned from. That made no difference: 47 of them passed, and 43 of the others.

## How a request is made

`python -m public_data wording` does all of this for one list of tasks:

1. **Goals that can be spoken stay as they are**, if the request is to be in English. The other goals are worded by Qwen3.6-35B-A3B. It sees the goal, what was typed, and up to four screens.
2. **A program checks the wording.** The model has three tries. Numbers, dates, texts in quotation marks and names of the goal have to be there, and no other names. Details of private people, long texts to type, and strings that have to be spelled out are refused. So are goals that the writer itself calls unclear.
3. **The same model says in words what was done at each step.** It sees a close-up of every place that was clicked, and the last screen. Each answer carries the number of its step ([why](#steps-that-were-described-wrongly)).
4. **A second model, Gemma 4 12B, compares goal, steps and request part by part.** What is missing, different or added? What was done or typed that nobody could know from the request? It isn't told who wrote the request. **It never sees the pictures.** Our server for Gemma only takes text, so it knows the recording from what Qwen wrote about it. All checks with pictures on this page are Qwen's, the model that also words the requests.
5. **It then translates a Mandarin request back into English without seeing the goal**, and only then compares the two. When it saw both at once, it overlooked wrong names for functions. A program also lists the words of the goal that are gone, and the model says for each whether something is lost.
6. **Both models look at every objection once more, alone.** It only falls if both call it unfounded. If the objection is about a name, and the name really isn't in the request, it never falls.
7. **If objections stand, the first model gets them and words the request once more.** Then no objection may fall, because with every try it gets easier for a mistake to slip through.
8. **A Mandarin request that fails only because of its words is worded in English**, close to the goal.

Goals that are said as they are go through steps 3, 4 and 6. They are left out if both models find something that was done and not said, or if the goal is unclear or has personal details.

**Time.** Wording and checks take about one second of a 96 GB GPU per task, if the servers are kept busy: 0.4 seconds for Qwen and 0.6 for Gemma. Speaking takes 1.3 seconds for each clip of 11 seconds on average, with three processes on one GPU.

## How good the requests are

Claude read random requests next to the goal, the typed text and the steps. No person has checked them. A batch was only used if at most 1 of 20 had changed its meaning.

| Requests | Read | Changed |
| --- | ---: | ---: |
| Worded once or twice, no objection, and those worded in English instead of Mandarin or a third time | 163 | 0, and 2 are arguable |
| Objections that both models called unfounded | 20 | 1 |
| Goals said as they are, with objections to their wordings | 49 | 1 |
| Mandarin requests for tasks that are also asked in English | 20 | 1 |
| Won back because the recording disproves the objection (see below) | 44 | 1 |
| The 90 of the 200 more tasks | 20 | 1 |
| The same 90, another 20 drawn and read by a second Claude agent | 20 | 3, and one of them is the 1 above |
| A second wording of the Mandarin requests above | 20 | 2, so none was used |
| Goals that leave something out, worded so that they ask for it | 20 | 2 to 4, so none was used |

**Small steps that nobody asked for still slip through.** The two readings of the 90 found three wrong requests in all. Their recordings put the product into the cart, marked a review as helpful, and picked a recipient by typing one letter. The steps say so, but Gemma writes its own list of what they led to, and left these out. So there was no objection. Letting it give a verdict on every single step finds them, but also objects to 48 of 57 requests that are fine. The numbers in the other rows may be too good for the same reason.

The one in 44 had lost "full screen". The program now looks for these words, and for "word" said as "字" (character).

**What was thrown out is often fine.** Of 30 goals that were left out because something was done and not said, about 20 really were wrong. Of 16 unclear ones, about half could be understood. We did not relax the checks for that. Better evidence is safer:

- **Selected, not moved.** A close-up from right before a drag can't show whether the text was moved or only selected, and the model wrote "moved". We showed it the same place before and after 132 such drags: 82 had only selected something, 28 had moved it, and 22 had done something else.
- **Typed and deleted again.** Nobody has to ask for a mistyped word that was deleted right away.

With these steps corrected, Gemma read 156 requests again. Its objections fell from 56 to 10 of the 56 with a selection, and from 64 to 7 of the 100 with a deleted text. That brought back 44 worded tasks and 16 goals that are said as they are.

## Steps that were described wrongly

**The numbers above were made with descriptions of which many belonged to another step.** The model saw the list of all steps, but was only asked about those with the mouse, and answered with a plain list. It often wrote an entry for a typed text or a pointer move as well. Then every later entry was one step off, and the last ones were lost.

We described the steps of 551 tasks in mail programs, media players, image editors and code editors on Ubuntu again, with the number of the step in every answer. A program counted the texts that can't belong to their step, such as "type 100" for a drag. It doesn't see a text that fits the kind of action but names the wrong thing, so the real shares are higher.

| | Plain list | With the number of the step |
| --- | ---: | ---: |
| Steps with the mouse whose text can't be right | 881 of 4,958 (18%) | 147 of 7,039 (2%) |
| Tasks with such a text | 270 of 406 (67%) | 62 of 551 (11%) |

The plain list could only be compared in 406 tasks, because in the others the number of texts didn't match the number of steps.

So some of the goals in the table at the top were probably left out for something the recording doesn't do, and some objections were missed. `steps_said` now asks for the numbers. The requests of the older training lists were compared with new descriptions: 1,016 of 2,961 don't fit what was done. From the fourth training list on, nothing that was done for these is learned.

## What did not work

- **Asking for what the goal leaves out.** 433 goals were worded so that they also ask for what was done and not said. 32 passed every check, but the close-ups are not good enough to say what was done: a selection became "move K to the right of B", and a shortcut became "type AltT".
- **A third wording.** It brought 30 of 1,058 tasks into the training list and none of 33 later, so the command stops after the second.
- **Finding out from the pictures what was wanted.** We tried this for the recordings whose old request doesn't fit. Qwen didn't see the goal or the old request, only the pictures and its own descriptions of the steps. It had to say what the person was after, and to word that ([results](#requests-from-the-pictures-alone)).
- **One model as its own judge.** Gemma's objections alone were right in 5 of 24 cases when Qwen disagreed, so neither of them decides alone.

## Requests from the pictures alone

Claude read these requests next to the pictures of the recordings, not only next to the steps.

| Recordings | Tried | Got a request | Read | Don't fit |
| --- | ---: | ---: | ---: | ---: |
| Old request doesn't fit, first try | 100 | 50 | 13 | at least 5 |
| Old request doesn't fit, another 100 with more checks, stopped early | 57 | 22 | 22 | 4 |
| Somebody took a wrong turn and came back | 66 | 17 | 17 | 2 |

**We stopped the first two, and none of their requests is used.** At this rate at most 280 of the 715 recordings without wrong clicks would have come back. That is too little for the work, because every batch has to be read next to its pictures.

**What went wrong:**

- **The description of a step was wrong.** An icon was aligned to the right and then to the top. The description said "right" twice, so the request only asked for the right.
- **The description left something out.** It didn't say which add-on was selected when Disable was clicked. So the request didn't name it.
- **Nobody had changed it.** One request asked for a setting that had been like this from the start.
- **The request wasn't exact.** It didn't say which file it was about, or it said "invert" where the recording used Value Invert.

Most checks read the same descriptions, so they agreed. For the 17 requests we added one that doesn't:

1. Qwen looks at every step again, without any description, and says what is different after it.
2. It says for each part of the request which step brought it about, and for each change whether the request asks for exactly this.
3. It looks at the pictures of each doubtful step five times. One vote against the request is enough to leave it out.

This found both wrong requests. It also objected to one of the 15 good ones, because a value had been set wrongly first and then corrected. We chose the limit of one vote after we had seen the votes, and only tried it on these 17.

**4 of the 66 recordings are used.** One of the two wrong requests was replaced by a shorter one that Qwen had written earlier, and the other one was dropped. Of the rest, 2 had another wrong click, and 7 do the same as a task of OSWorld. 3 failed later checks: one names something that isn't on the screen yet, one says something that isn't right, and one reads out a path with all its signs.

## Saying them

`voices.casual` adds pauses, corrections and words such as "um". They are never in the text above. After `voices.speak` a speech recognizer writes down every clip. A clip is left out if more than a tenth of its words differ, or if more than two words are extra. Names in the other language don't count, because the recognizer writes them in many ways.

Between 4% and 7% of the Mandarin clips with English names say a name wrongly. This is an estimate from 30 clips that a second recognizer also heard. [What the voices misread](../../server/tools/voices/refs/README.md#what-the-voices-misread) is in the voices' notes.

## How to redo it

Run everything from `server/tools`, after the steps in [How to redo it](public-data.md#how-to-redo-it). `$WRITER` and `$READER` are two vLLM servers. [`open_model.py`](../../server/tools/public_data/open_model.py) has the versions of both models. `$SCREENSPOT` is the zip with the pictures of ScreenSpot-v2.

```sh
python -m public_data goals $DATA/agentnet goals.jsonl --count 5000
python -m public_data personal goals.jsonl chosen.jsonl --url $WRITER
python -m public_data screens $DATA/agentnet $OUT chosen.jsonl --test-screens $SCREENSPOT
python -m public_data osworld $DATA/agentnet $OUT chosen.jsonl --url $WRITER
python -m public_data captchas $DATA/agentnet $OUT chosen.jsonl --url $WRITER
python -m public_data wording $DATA/agentnet $OUT chosen.jsonl requests.jsonl --url $WRITER --reader $READER
python -m voices.casual requests.jsonl marked.jsonl
python -m voices.speak marked.jsonl speech
python -m public_data sessions $DATA/agentnet $OUT requests.jsonl --speech speech --name spoken --count 5000 --tokenizer $TOKENIZER
```

`requests.all.jsonl` says for every task what became of it. A second run goes on from there.

**`wording` itself has only been run on 24 tasks**, with Qwen as both models. 13 of them got a request. All numbers above come from the same steps, run one by one with scripts that are not in the repository. The rules became stricter along the way, so another run won't give exactly the same requests.
