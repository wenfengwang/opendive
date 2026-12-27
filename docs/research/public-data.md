# Public computer-use data: what can teach a model to operate from the screen

[Training goals (#43)](https://github.com/wenfengwang/opendive/issues/43) · [Choose, check and convert public data (#56)](https://github.com/wenfengwang/opendive/issues/56) · [Sessions made from it](public-sessions.md)

**We checked four datasets, and train on one of them: AgentNet.**

- **AgentNet** shows people at work on Windows, macOS and Ubuntu. It can teach whole tasks: 17,516 of them, with 313,311 steps to learn. Only here do we get drags, complete tasks, and desktops other than Ubuntu.
- **ProCUA-SFT** shows a model at work in LibreOffice. We don't train on it, because too many steps are wrong and [we found no good way to pick out the right ones](#why-we-dont-train-on-procua-sft). Four fifths of it start from OSWorld test tasks anyway.
- **OS-Atlas-data** has no actions. It can teach pointing at a thing by its name, on web pages and on a few Mac screens.
- **CUA-Gym** has no screens and no actions, and a closed model wrote its tasks. It is for testing only.

**None of them can teach timing.** They keep one screen per step and don't say when anything happened. They also have no speech, no pauses and no corrections. Waiting, reacting and stopping have to come from other data.

**Models did all the checking.** For the [error rates](#error-rates), Claude looked at 358 steps, 125 boxes and 40 whole tasks, and in a second check at another 25 steps and 50 boxes. No person has checked them yet. Every item and verdict is published in [`server/results/public_data`](../../server/results/public_data) so that a person can.

## What each source can teach

Steps that pass everything in [What is left out](#what-is-left-out):

| | AgentNet | ProCUA-SFT, not used |
| --- | ---: | ---: |
| Clicks of every kind | 236,689 | 380,396 |
| Typing | 19,409 | 130,499 |
| Single keys | 3,864 | 125,241 |
| Shortcuts | 6,483 | 39,895 |
| Drags | 14,394 | none |
| Scrolls | 14,260 | 33,472 |
| Pointer moves | 734 | none |
| End of a task | 17,478 | none |
| **All** | **313,311** | **709,503** |

| | AgentNet | ProCUA-SFT |
| --- | --- | --- |
| Good for | Whole tasks and single steps | Its starting files, see [below](#why-we-dont-train-on-procua-sft) |
| Tasks that pass | 17,516 of 22,625, half of them with 17 steps or more | 17,897 of 93,566 |
| Systems | Windows 9,144, macOS 4,270, Ubuntu 4,102 | Ubuntu |
| Applications | 517 names. The most frequent are Chrome (2,868), VS Code (722), Edge (463), LibreOffice Writer (446), LibreOffice Impress (440), File Explorer (416), Excel (415), GIMP (411). 1,361 tasks name several, 5,291 none | LibreOffice Impress 11,994, Calc 5,903 |
| Language of the goals | English 17,218, Chinese 226 | English, with 15 exceptions |

From OS-Atlas-data, 7,918,201 named boxes on FineWeb pages, 2,310,469 on SeeClick pages and 12,371 on 348 Mac screens pass. Nearly all names are in Latin letters. We did not check their language. All counts are in the `*_counts.json` files.

**Still missing:**

- **Timing, speech and corrections**, as said above.
- **How far to scroll on Windows and macOS.** The recorder logs the amount in a unit that nobody knows. For 5,701 of 14,821 scrolls the screens before and after show the distance. For another 7,162 only the direction can be learned ([how](#scrolls)).
- **Chinese.** There are few Chinese goals. Text typed through a Chinese input method is logged as Latin letters, not as the text that appeared.
- **Keys held during a click or drag.** AgentNet never logs any. ProCUA-SFT has 9,787 such steps, but our [action format](../design/model-format.md) has no way to write them.
- **Pointing on Windows and Linux desktops.** The labels of OS-Atlas-data were not good enough on Windows, and its Linux screens were collected with OSWorld.
- **Tasks that can't be done.** Only 152 of the AgentNet tasks end with "failure".

## Sources, licenses and rights

| Dataset and fixed version | License, and where it is stated | Rights to what the screens show |
| --- | --- | --- |
| [AgentNet](https://huggingface.co/datasets/xlangai/AgentNet/tree/d76ee50a63fad81cfdbe576416757d7c2091ed50) `d76ee50a63fad81cfdbe576416757d7c2091ed50` | MIT. `LICENSE.txt`, and the card, line 4 and line 260: "**research, educational, and commercial purposes** under the **MIT License**" | Left to the user. Line 275: "**Users assume all responsibility for verifying that their intended use does not violate any third-party rights or applicable laws**" |
| [ProCUA-SFT](https://huggingface.co/datasets/nvidia/ProCUA-SFT/tree/120de7e954f851c2d24399230367f2b01ff815f9) `120de7e954f851c2d24399230367f2b01ff815f9` | CC BY 4.0. The card, line 4 and line 120: "This dataset is released under the **Creative Commons Attribution 4.0 International (CC BY 4.0)** license." | Not stated for the screens. They show slides from Zenodo10K and workbooks from SpreadsheetBench, see below |
| [OS-Atlas-data](https://huggingface.co/datasets/OS-Copilot/OS-Atlas-data/tree/e3a4c90c5f6129c25efdaa0671b08a11f7cb8f3f) `e3a4c90c5f6129c25efdaa0671b08a11f7cb8f3f` | Apache-2.0. The card, line 2: "license: apache-2.0" | Not stated. Line 128: "The web data from SeeClick [7] was crawled from websites provided by Common Crawl" |
| [CUA-Gym](https://huggingface.co/datasets/xlangai/CUA-Gym/tree/3c021d06e2b01bbb6ad28cfddec41d856e4a78c5) `3c021d06e2b01bbb6ad28cfddec41d856e4a78c5` | CC BY 4.0. The card, line 2: "license: cc-by-4.0" | It has no screens |

**No dataset says that it holds the rights to the pages, programs and pictures on its screens.**

**The starting files of ProCUA-SFT are described in different ways.** Its card says that the slides from Zenodo10K are under CC BY 4.0. Zenodo10K's own card names no license for the whole set, but has one for each file. Of the 11,994 trajectories with slides, 11,714 start from a file under CC BY 4.0, 241 from one under another open license, and for 39 the license has no version. For SpreadsheetBench, the report on ProCUA-SFT speaks of "a research license", while the paper and the card of SpreadsheetBench say CC BY-SA 4.0. That paper also says that the workbooks were collected from public forums.

**Some screens show personal details of the people who recorded them.** The card of AgentNet asks users to respect the privacy of these people (line 269). Don't publish its screens, or samples made from them. This repository has no screen, goal or typed text from any of the datasets.

ScaleCUA-Data states no license, so we did not check it. Other datasets were [ruled out before](explore-e-sft.md#a-data).

### Who produced what

Closed models may not produce training data (rule 5 in #43).

| | Goals | Actions | Written by a closed model |
| --- | --- | --- | --- |
| AgentNet | People. The paper counts 634 annotators, and Moonshot AI contributed the Ubuntu part | The same people, logged by a recorder | Observations, thoughts, descriptions of the actions and reflections (Claude 3.7 Sonnet), topics and difficulty (GPT-4o). Our code does not read them. GPT also unified some of the application names, which we only count |
| ProCUA-SFT | Kimi-K2.5, whose weights are open | Kimi-K2.5 | Nothing |
| OS-Atlas-data | None | A program that tried out programs and pages. The names of the boxes come from accessibility trees and web pages | Nothing in the parts we use |
| CUA-Gym | Claude Sonnet 4.6 and models that the paper does not name | None | Its tasks. That is why it is for testing only |

The reviewers' notes in AgentNet, which we use to leave out some recordings, were written by people. Its [paper](https://arxiv.org/abs/2508.09123) says in section 2.2: "All tasks were manually verified and labeled as rejected, ok, good, or excellent based on goal clarity, diversity, and complexity."

## ProCUA-SFT names the screen after each action

The card describes the picture of a step as "the screenshot observed before the action". The files show that it is the one after it:

- All 93,406 trajectories that begin with an action name image 1 for it. Image 0 is always there, and no action names it.
- Every following action names the next image. This holds for all 2,597,513 pairs of actions.
- The pictures agree. In the same 100 steps, 52 actions were wrong on the screen that the record names, and 9 on the one before it.

So we pair every action with the image one number lower. `DONE` and `FAIL` do nothing and name the last screen again, so they keep their image. No trajectory needs an image that doesn't exist: the 54 that begin at image 0 contain nothing but a `DONE` or `FAIL`.

## Error rates

The [rules](#how-the-samples-are-judged) and the pass bars were fixed before any sampled image was opened. Ranges are 95% intervals.

| Part | Errors | Decision |
| --- | --- | --- |
| **AgentNet**, random steps | 10 of 100 (5.5% to 17.4%) | Used |
| Whole tasks | 18 of 20 reach the goal | Used |
| Drags | 1 of 25 | Used |
| Scrolls | 2 of 25 | Used. On Windows and macOS every single one is [compared with the screens](#scrolls) |
| Shortcuts | 3 of 25, then **0 of 25** in a new sample behind a filter | Used behind the filter |
| **ProCUA-SFT**, random steps on the right screen | 9 of 100 (4.8% to 16.2%) | Passed, but not used after [a closer look](#why-we-dont-train-on-procua-sft) |
| The same steps on the screen that the record names | 52 of 100 (42.3% to 61.5%) | Every step is moved to the screen before it |
| Whole tasks | 6 of 20 reach the goal | Not used |
| Drags | 8 of 25 | Not used |
| Scrolls | 1 of 25 | Passed |
| Shortcuts | 2 of 25 | Passed |
| **OS-Atlas-data**, FineWeb pages | 2 of 25 | Used |
| SeeClick pages | 2 of 25 | Used |
| macOS | 4 of 25, then **2 of 25** behind a filter | Used behind the filter |
| Windows | 8 of 25, then **3 of 25** behind the same filter | Not used |
| Linux | 6 of 25 | Not used, also because it was collected with OSWorld |

Another 10 of 100 AgentNet steps and 8 of 100 ProCUA-SFT steps are needless: harmless, but they gain nothing. They are not counted as errors. In both step samples the judge caught 11 of the 12 planted errors, so few errors should have been missed.

**What goes wrong.** In AgentNet, people pick a wrong option or click beside the target, and the recorder logs a wrong key or place. In ProCUA-SFT, text is typed where nothing takes it, or the model makes up data that the goal expects to be in the file (2 of the 9 errors, and 4 of the 14 failed tasks). Its own reports don't help: 13 of the 20 sampled tasks end with "success", and 7 of those did not reach the goal.

**After all rules** the errors go down to 4 of 75 random steps in AgentNet and 5 of 94 in ProCUA-SFT. They leave out 4 of the 20 whole tasks of AgentNet, and 15 of the other 16 reach the goal. We wrote the rules after seeing these errors, so these numbers are too good to count as a check. Only the new samples are one:

- **Shortcuts.** Two of the three errors had the same cause: the recorder on Windows and macOS sometimes loses the Shift key. Where a goal on Windows names a shortcut with Shift and the keys were logged, 17 of 22 lack it. A shortcut without Shift is therefore not learned if the same keys with Shift were logged more than once for every 50 times without.
- **Desktop boxes.** Most errors were names that can't be found on the screen or stand there twice. The filter keeps a box only if it is wide enough to hold its text, and if the text does not begin a word in the name of another box. We tried one filter and stopped there. macOS passes with nothing to spare, and two of its 25 boxes show the same button in the same window.

The judge knew the filters when it looked at the new samples.

## Why we don't train on ProCUA-SFT

Real office programs are where our model fails most, and 17,897 of these recordings in LibreOffice don't start from an OSWorld task. In the first check, 9 of 100 steps were wrong. But the judge only saw the screens right before and after each step, so a step that goes on along a wrong way could pass.

So we drew 60 of the recordings, 40 in Impress and 20 in Calc, with 2,457 steps. An open model (Qwen3.6-35B-A3B) went through each recording and judged whether every step helps with the goal. Claude looked at 110 of these steps. No person has checked them.

| Steps we would have kept | Wrong | Steps left |
| --- | --- | --- |
| All steps that Qwen judged right | 24% | 32 per recording |
| Each recording only up to the first step it judged wrong | 10% (4% to 23%) | 6 per presentation, 8 per workbook |
| Our limit, set before | 10%, upper end at most 20% | |

- **Judging step by step doesn't work.** Qwen let about 82% of the wrong steps through, and threw out 14% of the right ones.
- **The beginnings are close to the limit, but teach little.** About half of their steps only go from slide to slide. In the 40 presentations they use 9 different commands.
- **The report at the end doesn't help.** Only 16 of the 60 recordings reached their goal.

**What we use instead are the presentations it starts from.** They come from [Zenodo10K](https://huggingface.co/datasets/Forceless/Zenodo10K), and every file has a license of its own. We picked 400 of them that differ in content and layout. All of them were published under CC BY 4.0, but 25 of them name another license on their slides, so we took these out again. A program does tasks in the others and records its own steps, which it can check ([#121](https://github.com/wenfengwang/opendive/issues/121)).

## What is left out

A task with a reason below is not used at all. A step with a reason stays in the history of its task, because later screens depend on it, but the model does not learn to do it. [`rules.py`](../../server/tools/public_data/rules.py) holds the rules, and only the first reason that fits is counted.

### Anything close to OSWorld

OSWorld is for testing only (rule 6 in #43). It turned up in all four datasets.

- **ProCUA-SFT** records what each trajectory was built from. 75,467 of 93,566 start from one of 360 OSWorld tasks, and all of these are left out. `procua_left_out.json` lists the 360 ids. The others start from SpreadsheetBench or Zenodo10K files, and no goal is identical to an OSWorld instruction. Claude read the 45 goals closest in meaning and the 32 closest in wording. They ask for the same kind of work on other files, and none is the same task. None of the 7,476 presentations and 3,599 workbooks has the content of an OSWorld file, except that 7 presentations can't be read.
- **AgentNet's** paper says that it ensured "no overlap with OSWorld tasks". Still, 14 goals are identical to an OSWorld instruction, and many goals recorded on Windows and macOS from December 16, 2024 on are OSWorld tasks in other words. On December 16 there are only two of them, but both scores below miss them, so the whole day is left out, too. In all, 3,596 tasks are left out, and 18,936 are not close to OSWorld. The rules are in the next table, and `agentnet_left_out.tsv` lists every id with its scores and the closest OSWorld task.
- **OS-Atlas-data** collected its Linux screens in the OSWorld environment ([paper](https://arxiv.org/abs/2410.23218), section 3.2 and table 7). A few of its Mac and Windows screens show the project, see below.
- **CUA-Gym** has 3,074 tasks that overlap with OSWorld. The list belongs to the task pool ([#61](https://github.com/wenfengwang/opendive/issues/61)).

**How closeness is measured.** Both scores compare a goal with 398 texts of 374 OSWorld tasks, from two fixed versions. The meaning score is the cosine of two sentence vectors from [an open multilingual model](https://huggingface.co/sentence-transformers/paraphrase-multilingual-mpnet-base-v2/tree/4328cf26390c98c5e3c738b4460a05b95f4911f5). The word score is the share of words in common, where rare words count more.

**Claude checked the limits by reading pairs just below them.** None of 40 pairs with a meaning score from 0.65 to 0.7 is the same task. Of 34 pairs with a word score from 0.15 to 0.2, one looks reworded. So a few reworded tasks may remain. Tasks of the same kind in the same program remain on purpose.

**A goal doesn't say what else is on the screen.** So an open vision model copies the words that show something of OSWorld, and a program searches them for its name, its folders and its programs ([`osworld_shown.py`](../../server/tools/public_data/osworld_shown.py)). 39 recordings of AgentNet are left out because of this. That happens when sessions are made, so the counts on this page don't show it.

- **What was looked at:** every screen of the 4,605 recordings that have been in one of our lists or could come into the next one, 74,359 in all, and the 4,497 screenshots of OS-Atlas-data that our sessions with single clicks have used.
- **What was found:** 31 recordings show something of OSWorld, most of them only its name. In 2, the text of a task can be read. None works on a file from OSWorld, as far as the names on the screens tell. 12 of the screenshots show its name, its code or its guide to setting up accounts, and none shows a task.
- **How often it's right:** Claude looked at about 190 of the pictures. In 8 other recordings, the model had misread something. They are left out all the same. Of 15 recordings that it had rightly found by looking at three screens of each, it missed one when it looked at every screen.
- **Trainings have used some of them.** The results of the [third training](https://github.com/wenfengwang/opendive/issues/65#issuecomment-8094453007) and the plans for the [fourth](https://github.com/wenfengwang/opendive/issues/50#issuecomment-8095817660) and for a [small training on old sessions](https://github.com/wenfengwang/opendive/issues/50#issuecomment-8093932186) say how many of their sessions show such screens. In the last two, none of these shows a task.

Which recordings these are isn't said here, because the people who make training data read this, too.

**No public recording and no public screenshot goes into a list before an open model has looked at all of its screens.** This also holds for the parts of AgentNet and OS-Atlas-data that haven't been in any list yet. The [commands that write sessions](public-sessions.md#how-to-redo-it) leave out every recording with a screen that nobody has looked at.

### Captchas

**A model must not learn to pass for a human.** So a recording with a captcha is left out as a whole: a box such as "I'm not a robot", a puzzle, or a page that checks whether the visitor is human ([`captchas.py`](../../server/tools/public_data/captchas.py)). This also happens when sessions are made, so the counts on this page don't show it.

- **In the goals:** 16 of AgentNet's 22,625 goals name a captcha.
- **On the screens:** an open vision model looks for one on every screen. We tried it on these 16 recordings and on 12 others in which an open model had described such a step. It found a captcha in all 28. It also said yes for 4 of 160 others, 80 of them with people who sign in somewhere. None of the 4 has a captcha: one shows a test of the microphone, for example. Claude looked at these pictures, and no person has.
- **Trainings have used some of them.** The list of the [fourth training](https://github.com/wenfengwang/opendive/issues/50#issuecomment-8095817660) had 21 sessions with a captcha: 8 from 4 of these recordings, and 13 with a single click on a screenshot of OS-Atlas-data. They aren't used any more.

### AgentNet

| Tasks left out | Count | Why |
| --- | ---: | --- |
| Windows and macOS tasks recorded from December 16, 2024 on | 2,384 | People reworded OSWorld tasks in this period |
| Meaning score of 0.7 or more | 872 | Close to an OSWorld task |
| The recorder's own window is on the last screen | 444 | It can hide the result |
| Word score of 0.2 or more | 340 | Close to an OSWorld task |
| At least a fifth of the points are on one edge of the screen | 275 | The recorder probably scaled them by a wrong screen size |
| Judged in one of the samples | 182 | None of the 224 judged tasks is used for training, so that they can be checked again. The others among them are left out for another reason, too |
| All points are off by the same factor | 174 | See [Points](#points) |
| Turned out to be wrong in a finished session | 226 | [`agentnet_faulty.tsv`](../../server/results/public_data/agentnet_faulty.tsv) says what is wrong, and [this page](public-sessions.md#how-good-the-sessions-are) how we found out |
| A reviewer's note names a fault | 119 | Bad recording, vague goal, or privacy |
| Second copy of a task | 93 |  |

| Steps not learned | Count | Why |
| --- | ---: | --- |
| Several actions in one step | 3,124 | Only the first one is learned. No screen was recorded before the others |
| Enter behind a text that may only have confirmed the letters | 2,712 | See [Texts](#texts) |
| Point on the edge of the screen | 1,003 | The real point was probably outside the recorded area |
| Scroll that moved nothing | 983 | It had no effect |
| Letters typed into a Chinese input method | 774 | See [Texts](#texts) |
| Key that our format can't write | 762 | 278 in a form that it doesn't allow, 152 with the Windows key, and 332 others, such as media keys or letters that were logged together |
| Scroll in a doubtful direction | 748 | See [Scrolls](#scrolls) |
| Single letter that the goal doesn't have | 632 | Mostly a shortcut that was logged without its Ctrl or Cmd |
| Waiting | 520 | It has no recorded length |
| Text in the wrong case | 498 | See [Texts](#texts) |
| Shortcut that may lack Shift | 416 | See [above](#error-rates) |
| Text that is wiped out at once | 249 | Many of these are mistakes on purpose |
| Text with a mistake that is corrected next | 169 | The same |
| Scroll against its recorded direction | 158 | The screen moved the other way |
| Scroll that we can't measure | 154 | Sideways, or the pictures can't be compared |
| Names of keys in the text | 145 | See [Texts](#texts) |
| The recorder's own window covers the screen before or after it | 135 | Nobody can see what the step does |
| Digit that may have picked a word of the input method | 95 | See [Texts](#texts) |
| Unreadable | 3 |  |

#### Texts

**On Windows and macOS, the recorder often logs other letters than those that appeared.** Such a text is not learned:

- **Names of keys.** Some keys are logged as words in the middle of the text, such as "leftleft" for two presses of the left arrow.
- **Wrong case.** While Caps Lock is on, capital and small letters are the wrong way round: "kOREA". On macOS, many texts are logged in capitals while the screen shows small letters.
- **Single letters.** A shortcut is sometimes logged as a letter that was typed.
- **Letters for a Chinese input method.** The log has the letters, but Chinese text appeared on the screen.
- **Digits that pick a word.** The input method offers several words for some letters, and a digit picks one of them. The log keeps the digit, as in "google1 classroom", but the screen doesn't.

**The Enter behind a text often did nothing.** The recorder logs a text and the Enter behind it in one step. But people who type with a Chinese input method also press Enter to confirm the letters, and then nothing else happens. So an open vision model compared the screens before and after each of 4,924 such steps:

| | Windows | macOS |
| --- | ---: | ---: |
| Enter did something | 2,183 | 1,274 |
| It did nothing | 817 | 613 |
| The screens don't tell | 26 | 11 |

Only the first kind is learned. Behind a digit or a sign an input method has nothing to confirm, so the model isn't asked about these. Claude looked at 64 steps. The model was right about all 39 in which Enter did something. Of the 22 others behind a letter it was right about 16 and wrong about 2, and 4 can't be decided.

**Many recordings on Ubuntu make mistakes on purpose.** 191 tasks carry the label `error_correction`, and we noticed them while [their requests were written](request-wording.md). A mistyped text is not learned if it is wiped out at once, or if the next two steps select a part of it and type that part anew. Selecting and correcting it are learned.

#### Scrolls

**On Windows and macOS, the log doesn't say how far the screen moved.** By OpenCUA's code, the amount should be in notches of the wheel on Windows and in lines of text on macOS. But 62% of the scrolls on Windows and 80% on macOS are logged as exactly 10, and the screen moves by any distance. Ubuntu logs the ticks of the wheel, and we use them.

**So we measure it.** Every small piece of the screen that changed is looked for in the picture before ([`scrolled.py`](../../server/tools/public_data/scrolled.py)). If most of the pieces that moved agree on a distance, this is how far the screen was scrolled. On our own desktop, a tick of the wheel moves a web page by a ninth of the height of the screen. This turns the distance into ticks.

| Scrolls on Windows and macOS | Steps |
| --- | ---: |
| The distance is known, and all is learned | 5,701 |
| Only the direction is learned. Mostly nothing of the old content is left on the screen, so there is nothing to measure | 7,162 |
| Nothing moved | 866 |
| Logged as exactly 10 up, and the screens don't confirm it | 748 |
| The screen moved the other way | 158 |
| Sideways, or the pictures can't be compared | 154 |
| Left out for another reason | 32 |

**The direction is mostly right.** Claude looked at 100 random scrolls: 88 went where the log says, 2 went the other way, and in 10 nothing moved. In a sample of 600, the distance of 302 could be measured. 8 of these had gone the other way, and 7 of the 8 were logged as exactly 10 up. So such a scroll is only learned if the screens confirm it.

#### Points

**In 174 recordings, all points are off by the same factor.** On some computers with a scaled desktop, the recorder took the points and the pictures in different units. Something nearly always changes on the screen where a click was. So a recording is left out if its clicks fit these changes much better once all points are multiplied by another factor ([`scaled.py`](../../server/tools/public_data/scaled.py)).

**On Ubuntu, 137 scrolls in 92 recordings have a place that is too small by a factor of 1.5.** The other points in these recordings are right. This turned up while we made [sessions with several requests](step-sessions.md#what-we-noticed-about-the-recordings). If the recorded place isn't in the part of the screen that moved, [our sessions](public-sessions.md#what-a-session-looks-like) scroll in the middle of that part.

#### The window of the recorder

**Some recordings show the program that made them.** People opened it in the middle, or it already covers the last screen. An open vision model looked for it ([`recorder.py`](../../server/tools/public_data/recorder.py)): on the last screen of every task that passes the other rules, except three whose last picture is missing, and on all screens of the tasks that we use. Claude looked at 24 screens on which it found the window. All 24 show it, or a window of OBS, which also records the screen.

### ProCUA-SFT

Of the trajectories, 75,467 start from OSWorld, 187 don't say what they start from, and 15 have no steps.

| Steps not learned | Count | Why |
| --- | ---: | --- |
| Drag | 14,990 | Too many errors |
| Report at the end | 14,083 | Unreliable, see above |
| Key held during a click, drag or scroll | 9,787 | Our format can't write it |
| Waiting | 9,290 | It has no recorded length |
| Nothing changed on the screen | 4,616 | The step had no effect. Ctrl+C is exempt |
| Key that does not exist | 3,906 | Nothing was pressed. The most frequent are "return return" and "right right right" |
| Text that the typing tool cannot type | 3,066 | Letters with accents or special signs never appeared |
| Pointer move | 2,192 | Only clicks, typing, keys and scrolls are used |
| Several actions in one step | 1,649 | Only the screen before the first one was recorded |
| Typing right after a key that does not exist | 676 | The text landed in the wrong place |
| Unreadable | 312 | |

### OS-Atlas-data

A box is used only if its text is unique on its screen, contains a letter, and has at most 40 characters and six words. On macOS, the filter from the second sample comes on top.

## How the samples are judged

These rules were [posted in #56](https://github.com/wenfengwang/opendive/issues/56#issuecomment-8070819209) before any sampled image was opened.

**What is drawn.** Items are ranked by a hash of the seed (56) and their id, and the first ones are taken. Program rules come first, so the rates describe what a training set would really keep.

| Source | Drawn from | Sample |
| --- | --- | --- |
| ProCUA-SFT | Trajectories that do not start from an OSWorld test task (80% do), readable commands only | 100 random steps from 100 tasks, then more drags, scrolls and shortcuts until there are 25 of each; 20 whole tasks |
| AgentNet | All tasks except those its own notes flag for privacy | The same |
| OS-Atlas-data | Boxes whose text is unique on its screen, contains a letter, and has at most 40 characters and six words | 25 boxes each from Windows, macOS, Linux, FineWeb pages and SeeClick pages |
| CUA-Gym | Nothing. It has no screens and no recorded actions | None |

**Who judges.** A model (Claude) looks at every item. This is a model check, not a human check. The list of items and verdicts will be published so a person can repeat it. The verdicts are not training data.

**Is the check itself any good?** Each step sample also contains 12 planted errors, with the point or the command taken from another step of the same task. The judge does not know which ones they are. The share it catches is reported. Below 9 of 12, the error rates count as a lower bound only.

**Steps.** The judge sees the goal, the command, the commands before it, the recorded screen with the point marked, and the next screen.

| Verdict | Meaning |
| --- | --- |
| right | A useful next step on this screen, and it lands on the thing it is meant for. A drag needs both ends right |
| needless | Harmless, but it gains nothing: a repeat, or a detour that is undone |
| wrong target | The thing it is meant for is on the screen, but the point misses it |
| wrong step | It does not lead toward the goal, or it damages earlier work |
| wrong screen | What it acts on is not on the recorded screen |
| can't tell | The images do not settle it |

Error rate = wrong target, wrong step and wrong screen, out of all steps except "can't tell". "Needless" is reported next to it. If a source pairs every step with the wrong screen by a fixed shift, the shift is repaired first and both rates are reported.

**Boxes.** Right: the box fits the element the text names, and the text leads to that element only. Wrong: the box is on something else or on nothing, or its centre misses the element. Vague: the box fits, but the text alone does not lead to it. Error rate = wrong and vague, out of all boxes except "can't tell".

**Whole tasks.** Goal reached, not reached, or can't tell, judged from the recorded screens.

**Pass bar.** Intervals are Wilson 95%.

| Result | Decision |
| --- | --- |
| Error rate at most 10%, upper end at most 20% | Use the source |
| Up to 25% | Use it only behind a program filter that is checked again on a new sample |
| Above 25% | Do not use it as action targets |
| One action type or one kind of screen: at most 2 errors in 25 | Use that part |
| Whole tasks: at least 16 of 20 reach the goal | Use them to teach multi-step work |
| More than 10% "can't tell" | No conclusion until the check is better |

### How the rules were applied

These questions came up while judging. They were settled the same way for every source.

- A step is judged by what was recorded. If other text or other keys appeared on the screen, the step is wrong.
- A click that lands on a control is "wrong step" if the control was a bad choice, and "wrong target" if another control was meant.
- A drag that takes in too much or too little is "wrong target".
- Setting an option that is already set, clicking into a field that already has the cursor, or repeating a step is "needless".
- Undoing a mistake is "right", and so is an action whose effect does not show yet.
- Typing data that the task was supposed to provide is "wrong step", and the note starts with "invents data".
- Whole tasks are judged by the wording of the goal. Notes on close calls start with "borderline". Without them, ProCUA-SFT would have 4 or 7 of 20.
- An icon without a visible name is "right" if the icon shows what it means. A name that also stands elsewhere on the screen is "vague".
- A box whose centre lies on blank space is "wrong".

## Limits

- The samples are small. A part with 1 error in 25 can really have between 1% and 20%.
- In AgentNet, at least 148 of the 2,171 pastes to learn insert something that was copied before the recording began. A model can't know what that was.
- Open models decide about the window of the recorder and about Enter. Apart from the 64 steps and 24 screens above, nobody has checked their answers.
- A single key in AgentNet may have lost its Shift too. We did not measure that.
- No whole source has been compared with the pictures of ScreenSpot-v2, our test set for clicks. Only the tasks that became [sessions](public-sessions.md) are.
- The tasks of DuplexCUA-Bench can only be read with an account, so nothing was compared with them.

## How to redo it

The code is in [`server/tools/public_data`](../../server/tools/public_data). It reads single images out of the remote archives, so none of the 2 TB has to be stored. It needs `zstandard`, `Pillow` and the server package, and `overlap` also needs `torch` and `transformers`. Run everything from `server/tools`, with `$DATA` as a folder of your own.

```sh
get() { curl -sSL --retry 5 --create-dirs -o "$DATA/$1/$4" "https://huggingface.co/datasets/$2/resolve/$3/$4"; }
for file in meta_data_merged.jsonl agentnet_ubuntu_5k.jsonl agentnet_win_mac_18k.jsonl; do
  get agentnet xlangai/AgentNet d76ee50a63fad81cfdbe576416757d7c2091ed50 $file
done
for file in desktop_domain/{windows,macos,linux}_splited.json web_domain/{fineweb_3m,seeclick_web}.json; do
  get osatlas OS-Copilot/OS-Atlas-data e3a4c90c5f6129c25efdaa0671b08a11f7cb8f3f $file
done

python -m public_data scan $DATA/procua                       # streams 916 GB and keeps the text
python -m public_data tasks procua $DATA/procua
python -m public_data tasks agentnet $DATA/agentnet
python -m public_data overlap $DATA/agentnet

python -m public_data screens $DATA/agentnet $OUT all.jsonl --test-screens $SCREENSPOT
python -m public_data scaled $DATA/agentnet $OUT
python -m public_data scrolled $DATA/agentnet $OUT
python -m public_data recorder $DATA/agentnet $OUT used.jsonl --url $MODEL
python -m public_data entered $DATA/agentnet $OUT --url $MODEL
python -m public_data counts agentnet $DATA/agentnet          # the same for procua and osatlas

python -m public_data sample agentnet $DATA/agentnet sample   # the same for procua and osatlas
python -m public_data fetch agentnet $DATA/agentnet sample
python -m public_data cards $DATA/agentnet/images sample
python -m public_data sample agentnet $DATA/agentnet again --first sample
```

`screens` stores the pictures of all tasks in `all.jsonl`, which has one `{"id": ...}` per line. For all of AgentNet they take about 100 GB. `$SCREENSPOT` is the zip with the pictures of ScreenSpot-v2, and `$MODEL` a server that [`open_model.py`](../../server/tools/public_data/open_model.py) describes. `used.jsonl` lists the tasks of which `recorder` looks at every screen. `counts` writes the counts and the lists of what is left out. `cards` draws one picture per item, with the text to read next to it. To check our verdicts, look at the cards without opening `key.jsonl`, which says where the errors are planted. `score` prints the error rates from the published files:

```sh
python -m public_data score ../results/public_data/*_verdicts.jsonl
```
