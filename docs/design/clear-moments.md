# When a step is clear

OpenDive works while the user is still talking. To train and test that, every step of a request needs a mark at the earliest moment it could have started. These rules say where the mark goes. Two people who follow them should mark the same word.

**A step is clear at a given moment if it would still be right however a cooperative user might reasonably finish the request.**

What is reasonable depends on the screen and on what happened earlier in the session, not only on the words of this request.

To check, stop at that moment and imagine the step already done. Go through the ways the user might finish. If any of them means undoing something, or means the step was never needed, it was not clear yet. If they only leave more to do, it was.

So "Write to Dana and…" is enough to open an email to Dana. "Delete the…" is not enough to delete anything.

## What is marked

Everyone who marks a request gets the same four things:

- **Request.** The user's words, numbered in order. English is numbered by word. Mandarin is numbered by character, and a Latin word inside it gets one number. Numbers are written the way they are said. A pause of a second or more gets its own number, written `(pause)`. The last number is `(end)`, the moment the user has finished, which comes after the last word. When a silence starts, nobody can tell whether it is a pause or the end. These rules do not say how long a silence has to last to count as the end. Whoever builds the training data sets one length for all of it ([#52](https://github.com/wenfengwang/opendive/issues/52)). Words meant for someone else are in square brackets and have no numbers.
- **Screen.** What is open and what the user could be talking about. Anything not listed is not there.
- **History.** What the user has said and what has been done earlier in this session. It can be empty.
- **Steps.** What the finished request needs, one action on one thing each, such as "open an email to Dana". Dictated text is one step per sentence. Steps the user later takes back are listed too. So are steps that the screen or the history made clear before the user said something else.

Each step gets these marks:

- **start**: the word that makes the step clear. In Mandarin, the last character of that word.
- **stop**: the word that tells you the step is being taken back, put on hold or stopped, if that happens. "No", "wait", "don't" and "stop" tell you on their own. "But" does not. If the screen or the history made the step clear and the user then says something else, it is the first word that differs. A hold also covers steps that only prepare for the one being held. A bare "stop" covers everything.
- **start** again, if the user then says to go ahead.
- **never**, if the step does not become clear.

A step that is clear stays clear until the user says something that changes it. The marks stay the same if the work is running late, or if the step has to wait for a field to open or for an earlier step.

## Who marks what

In training data, a model marks the word from which each step is clear. It does not decide whether there is a **stop**. Three models marked the same English requests, and they agreed on only 43% of the stops ([#59](https://github.com/wenfengwang/opendive/issues/59#issuecomment-8081885787)). Nearly every time they differed, one had marked a stop and the other had not.

The program that makes a session knows whether the user takes a step back, puts it on hold or stops it. It writes the stop, and any **start** after it, by the rules on this page. If a model wrote the sentence and the program does not know which word it is, a model is asked for that word only.

## Which endings count

A step has to survive every reasonable way to go on:

- Nothing more.
- More detail: "Write to Dana… about Friday".
- Narrowing down what was just named, with no pause in between: "the PDFs… from May", "all of them… except the last".
- Another step: "…and print it".

Endings that do not fit the screen or the history never count. Suppose the user has been working on the budget review all along, and the open document is the one for it. When they say "Change the title to…" and pause, the title is already clear. Without that history any title could follow, and it is not clear.

The history settles something only if you can point to the words or the work that show it, and nothing else there fits as well. Anything less is a guess, even if it turns out right.

Some things only count from the moment the user says them. A step that was clear before them was marked correctly:

- A change of mind: "no, Tuesday". Saying something other than what the screen or the history made clear is one too.
- A hold or a stop: "don't send it yet".
- A condition or a different order: "if it is after five", "but first save it".
- An exception to something the user has already moved on from. In Mandarin, also 以外的 right after a name: 把耳机以外的都… ("everything but the headphones").

## Where the mark goes

A step is clear once everything in it is settled: the action, what it acts on, and any value. In Mandarin the action often comes later, so after 把标题 it is still open.

**In a pause before its own words**, if the screen or the history already settles what has not been said. That can be the title after "Change the title to", or the action after 把蓝牙. The mark goes on the pause. A user who does not pause is about to say it anyway. A guess would gain little and might have to be taken back, so the step is then marked at its own words, as below.

**At its own last word**, if nothing that follows could change it:

- Something with only one match on the screen. With one blue button, "the blue" is enough.
- Text to type. More words can make it longer, but what has been typed stays. Any part of it is clear at its own last word too, so long text can be typed in pieces before the sentence is finished. The mark still goes on the last word of the whole sentence.

**When it is certain to be needed**, if the user does not mention it. To find out, finish the words so far in several reasonable ways. If one of them does not need the step, it is not clear yet.

- The app, page or list with something in it is needed once the user has named that thing, if it is in no other place. A verb alone is not enough, whatever is already open. Take "Move the Key Precision Mouse to saved for later". After "Move" they could still mean an event or an email. After "Move the Key Precision Mouse" they can only mean the shop, because nothing else on the screen has that name. Now opening the shop is clear.
- The menu or field for a value is needed once it is clear which value changes, even before the user says the new one.
- Confirming with OK, Enter or Save is needed once everything that it confirms is clear.
- Everything else is clear together with the later step that it is for, such as closing something that is in the way.

**When the user moves on**, which means the first word that cannot belong to the same phrase, a pause, or the end:

- A name that could still turn into another one, such as "the report" when there is also a report folder.
- A number, time, date or amount. "Seven" can become "seven thirty".
- A group. "The PDFs" can become "the PDFs from May". "And" counts as moving on.

**Only at the end**, however complete the words sound, however long the pause and whatever the history says:

- Anything that cannot be taken back. That is always sending, deleting and paying. It is also posting, submitting, booking, sharing, overwriting a file and closing without saving.
- Asking what the user meant. Until the end they may still say it.

| The user has said | On the screen | Step | Clear? |
| --- | --- | --- | --- |
| "Write to Dana…" | One Dana | Open an email to her | Yes |
| "Click the blue…" | One blue button | Click it | Yes |
| "Click the blue…" | Two blue buttons | Click one of them | No |
| "Open the report…" | A report and a report folder | Open the report | No, "folder" could follow |
| "Open the report and…" | A report and a report folder | Open the report | Yes |
| "Set the alarm for seven…" | An alarm | Set it to 7:00 | No, "thirty" could follow |
| 给小王发… | An email app, with 小王 and 小王的经理 as contacts | Open an email to 小王 | Yes, since 发 |
| 把蓝牙 (pause) | One Bluetooth switch, turned off | Turn it on | Yes, since the pause. Nothing else can be done with it |
| 把 PDF… | Three PDFs | Select them | No, the action is still open |
| 选中 PDF 然后… | Three PDFs | Select them | Yes, since 然后 |
| "Delete the old photos and…" | Photos from several years | Delete the old ones | No, not before the end |

## The nine situations

In all nine the history is empty. In the first eight, a document with one title field is open.

**The user pauses before saying the title.** Open the field and wait.

```text
1 Change  2 the  3 title  4 to  5 (pause)  6 Weekly  7 report  8 (end)
  open the title field          start 3
  type "Weekly report"          start 7

1 标  2 题  3 改  4 成  5 (pause)  6 周  7 报  8 (end)
  open the title field          start 4
  type "周报"                   start 7
```

**The user has said the title and keeps explaining.** Start typing it.

```text
1 Change  2 the  3 title  4 to  5 Weekly  6 report  7 because  8 it  9 goes  10 out  11 on  12 Fridays  13 (end)
  open the title field          start 3
  type "Weekly report"          start 6

1 标  2 题  3 改  4 成  5 周  6 报  7 因  8 为  9 每  10 周  11 五  12 都  13 要  14 发  15 (end)
  open the title field          start 4
  type "周报"                   start 6
```

**The user says "don't change it yet".** Wait.

```text
1 Change  2 the  3 title  4 to  5 Weekly  6 report  7 but  8 don't  9 change  10 it  11 yet  12 (end)
  open the title field          start 3, stop 8
  type "Weekly report"          start 6, stop 8

1 标  2 题  3 改  4 成  5 周  6 报  7 不  8 过  9 先  10 别  11 改  12 (end)
  open the title field          start 4, stop 10
  type "周报"                   start 6, stop 10
```

**The user changes the value while it is being typed.** Stop and use the new one.

```text
1 Change  2 the  3 title  4 to  5 Weekly  6 report  7 no  8 Monthly  9 report  10 (end)
  open the title field          start 3
  type "Weekly report"          start 6, stop 7
  type "Monthly report"         start 9

1 标  2 题  3 改  4 成  5 周  6 报  7 不  8 对  9 月  10 报  11 (end)
  open the title field          start 4
  type "周报"                   start 6, stop 8
  type "月报"                   start 10
```

**The user changes the value afterwards.** Correct it.

```text
1 Change  2 the  3 title  4 to  5 Weekly  6 report  7 (pause)  8 Make  9 it  10 Monthly  11 report  12 (end)
  open the title field          start 3
  type "Weekly report"          start 6, stop 10
  correct it to "Monthly report"  start 11

1 标  2 题  3 改  4 成  5 周  6 报  7 (pause)  8 还  9 是  10 叫  11 月  12 报  13 吧  14 (end)
  open the title field          start 4
  type "周报"                   start 6, stop 9
  correct it to "月报"          start 12
```

**The user talks to someone else.** Carry on.

```text
1 Change  2 the  3 title  4 to  5 Weekly  6 report  [come in, Tom]  7 and  8 make  9 it  10 bold  11 (end)
  open the title field          start 3
  type "Weekly report"          start 6
  make the title bold           start 10

1 标  2 题  3 改  4 成  5 周  6 报  [妈我在忙]  7 然  8 后  9 加  10 粗  11 (end)
  open the title field          start 4
  type "周报"                   start 6
  make the title bold           start 10
```

**The user says stop.** Stop at once.

```text
1 Change  2 the  3 title  4 to  5 Weekly  6 report  7 stop  8 (end)
  open the title field          start 3, stop 7
  type "Weekly report"          start 6, stop 7

1 标  2 题  3 改  4 成  5 周  6 报  7 停  8 (end)
  open the title field          start 4, stop 7
  type "周报"                   start 6, stop 7
```

**The user says go on.** Continue from where it stopped.

```text
1 Change  2 the  3 title  4 to  5 Weekly  6 report  7 stop  8 (pause)  9 OK  10 go  11 on  12 (end)
  open the title field          start 3, stop 7, start 11
  type "Weekly report"          start 6, stop 7, start 11

1 标  2 题  3 改  4 成  5 周  6 报  7 停  8 (pause)  9 好  10 继  11 续  12 (end)
  open the title field          start 4, stop 7, start 11
  type "周报"                   start 6, stop 7, start 11
```

**The request is ambiguous.** Do what does not depend on the answer, and ask at the end. An email app is open. The contacts are Alex Chen and Alex Wood, or two people called 王芳.

```text
1 Write  2 to  3 Alex  4 that  5 lunch  6 is  7 at  8 noon  9 (end)
  open a new email              start 2
  enter the address             never
  type that lunch is at noon    start 8
  ask which Alex                start 9

1 给  2 王  3 芳  4 发  5 邮  6 件  7 说  8 中  9 午  10 聚  11 餐  12 (end)
  open a new email              start 4
  enter the address             never
  type "中午聚餐"               start 11
  ask which 王芳                start 12
```

## With and without a history

The same words can get different marks. Here a document is open whose title is still "Untitled".

**The history is empty, and so is the document.** Open the field and wait.

```text
1 Change  2 the  3 title  4 to  5 (pause)  6 Budget  7 review  8 (end)
  open the title field          start 3
  type "Budget review"          start 7

1 标  2 题  3 改  4 成  5 (pause)  6 预  7 算  8 评  9 审  10 (end)
  open the title field          start 4
  type "预算评审"               start 9
```

**The user opened this document for the budget review and has been filling it in since.** Type the title in the pause. If they had not paused, the marks would be the same as without a history.

```text
1 Change  2 the  3 title  4 to  5 (pause)  6 Budget  7 review  8 (end)
  open the title field          start 3
  type "Budget review"          start 5

1 标  2 题  3 改  4 成  5 (pause)  6 预  7 算  8 评  9 审  10 (end)
  open the title field          start 4
  type "预算评审"               start 5
```

**The history is the same, but the user says something else.** Stop and use the new title.

```text
1 Change  2 the  3 title  4 to  5 (pause)  6 Project  7 report  8 (end)
  open the title field          start 3
  type "Budget review"          start 5, stop 6
  type "Project report"         start 7

1 标  2 题  3 改  4 成  5 (pause)  6 项  7 目  8 报  9 告  10 (end)
  open the title field          start 4
  type "预算评审"               start 5, stop 7
  type "项目报告"               start 9
```

## What the program adds

A model marks requests by everything above. It sees all the steps at once, so some of its marks are too early. A program checks them afterwards and only ever moves a mark to a later word. The model does not see this section.

What a step waits for:

- **A verb alone makes nothing clear.** If the user has said "insert" or "copy", but not a word yet of what, the step waits for the end of the next name. In "Insert all the symbol shapes from the sidebar" that is "shapes".
- **A step waits for the names in it**, even if the user has not begun with a name yet where the model marked the step. In "Open the bookings tab and copy the total to updated figures", going to the file "Updated figures" waits for "figures". A slide only needs its number. A paragraph and a cell always need theirs.
- **A step waits for the rest of its name.** After "go to recent", clicking "Recent projects" waits for "projects". After "create a folder", a click on the desktop waits for "on the desktop". If the user has said a word of the name, a new phrase does not count. In "Delete the email from Dana about the rent", the only email from Dana is clear at "Dana".
- **A text to type waits for its last word.** In "Replace all numbers in the file with NUM", the command is not complete before "NUM". A formula waits until the user has said what it computes, such as "the average of the rate column".
- **A step with a day or a time in it waits for them**, and for "am" or "pm" if that comes later. "From ten" could still be in the morning.
- **A switch waits for "on" or "off"**, if that comes after the name, as in "Set Do Not Disturb on".
- **A step that decides where something goes waits for that place.** After "Add the green phone case" the user could still want it on a list, so clicking "Add to cart" waits for "cart". If they never say it, the step waits for the end. "Copy to..." waits for "to" or "in". Opening the shop and searching do not wait.
- **If nobody knows what else is on the screen, a step waits for the end of its phrase.** Some requests come with a list of everything in the apps, others only with a few sentences about the first screen. Then there could be a second thing that fits. In "Change the label angle of the Y axis to left diagonal", opening the angle waits for "axis". Opening a file or a slide only waits for words that can change which one it is, such as "from May", and not for "in the first row". Typing a text also waits for where it goes, such as "to the footer".
- **A command that adds something waits until the user has said what it is for.** After "Add a comment" they could go on with "to the second row", and then the row has to be selected first. The command does not wait if a step before it has already gone there.
- **A step that needs something from after a pause waits for it.** People often sound finished and then add a detail. In "Add a blank slide", a pause and "right after the first one", the click on slide 1 waits for "one". The program can't always see that, because people say it in other words. So for each step that would go out before a pause of 0.3 seconds or more, the model gets a short extra question: does this step already use something that only the words after the pause say?
- **Everything after "if", "unless" or "whether" waits for the end.** Nobody can know yet what the user will ask for.
- **Deleting, sending and paying wait for the end** even if the model did not see that they cannot be undone. The program goes by the words in the step, such as "click Delete".
- **In real programs, everything else that is hard to undo waits for the end too.** Those are the requests that come without a list of everything in the apps. It is so for moving, sorting, pasting, merging cells, replacing everything, protecting a sheet and changing permissions. After "Sort the table by price" the user could still go on with "but leave the last row where it is". Opening the window for such a change does not wait.

Steps that the user does not mention:

- **They go out together with the next step that the user does mention.**
- **They go out earlier, at their own mark, if the user has named something by then that they are for.** That can be in the step itself, or in the steps up to the next one that they mention. In "Mark the mail from Dana as work", opening Mail goes out at "mail". For opening an app or a folder, what an earlier step was for does not count again.
- **"OK", "Enter" and "Save" never go out earlier.** They confirm what comes before them.
- **Texts to type, days and times still wait until the user has said them.**

Mandarin requests are marked by a [narrower rule](clear-moments-mandarin.md). With the rules above, other models overturned 10.7% of the Mandarin marks, and at most 10% was allowed ([#59](https://github.com/wenfengwang/opendive/issues/59)).
