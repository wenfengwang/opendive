# Where a step's details end

Every step of a request needs a mark at the last word that adds any detail to it. These rules say where the mark goes. Two people who follow them should mark the same word.

## What is marked

Everyone who marks a request gets the same three things:

- **Request.** The user's words, numbered in order. English is numbered by word. Mandarin is numbered by character, and a Latin word inside it gets one number. A pause of a second or more gets its own number, written `(pause)`. The last number is `(end)`, the moment the user has finished, which comes after the last word. Words meant for someone else are in square brackets and have no numbers.
- **Screen.** What is open and what the user could be talking about. Anything not listed is not there.
- **Steps.** What the finished request needs, one action on one thing each. Steps the user later takes back are listed too.

Each step gets these marks:

- **start**: the last word in the whole request that adds any detail to the step. In Mandarin, the last character of that word.
- **stop**: the word that tells you the step is being taken back, put on hold or stopped, if that happens. "No", "wait", "don't" and "stop" tell you on their own. "But" does not. A hold also covers steps that only prepare for the one being held. A bare "stop" covers everything.
- **start** again, if the user then says to go ahead.
- **never**, if the words don't settle the step, because two things fit and the user doesn't say which, or if it is only mentioned to put it on hold.

## Where the start goes

A detail is anything that says what to do, what to do it to, which one, where, or with what value. Read the whole request, find every word that says something about this step, and mark the last one. Do this even when an earlier word already seemed to be enough.

These add nothing to a step:

- Reasons and explanations.
- Words that belong to another step, and the "and" or "then" that leads to it.
- Words that change the step later. They get a stop, and the changed step has its own line.

Two kinds of step are only marked at `(end)`:

- Anything that cannot be taken back. That is always sending, deleting and paying. It is also posting, submitting, booking, sharing, overwriting a file and closing without saving.
- Asking what the user meant.

## Examples

```text
1 Click  2 the  3 blue  4 button  5 on  6 the  7 left  8 and  9 print  10 the  11 page  12 (end)
  click the blue button         start 7
  print the page                start 11

1 Change  2 the  3 title  4 to  5 Weekly  6 report  7 because  8 it  9 goes  10 out  11 on  12 Fridays  13 (end)
  open the title field          start 3
  type "Weekly report"          start 6

1 选  2 中  3 五  4 月  5 的  6 文  7 件  8 然  9 后  10 打  11 印  12 (end)
  select the files from May     start 7
  print them                    start 11

1 标  2 题  3 改  4 成  5 周  6 报  7 不  8 对  9 月  10 报  11 (end)
  open the title field          start 4
  type "周报"                   start 6, stop 8
  type "月报"                   start 10

1 Change  2 the  3 title  4 to  5 Weekly  6 report  7 stop  8 (pause)  9 OK  10 go  11 on  12 (end)
  open the title field          start 3, stop 7, start 11
  type "Weekly report"          start 6, stop 7, start 11

1 Write  2 to  3 Alex  4 that  5 lunch  6 is  7 at  8 noon  9 (end)     (the contacts are Alex Chen and Alex Wood)
  open a new email              start 2
  enter the address             never
  type that lunch is at noon    start 8
  ask which Alex                start 9
```

## What the program adds

A model marks Mandarin requests by everything above. A program checks the marks afterwards and only ever moves one to a later character. The model does not see this section.

- **Nothing is clear before the verb.** After 把购物车里的咖啡 the user could want the coffee removed, doubled or kept for later. Every step for it waits for the verb, such as 删掉.
- **A verb alone makes nothing clear.** If its object comes after it, the step waits for the end of the object. In 打开设置 that is 置.
- **A step that decides where something goes waits for that place.** Clicking "Add to cart" waits for 购物车, and for the end if the user never says it. Opening the shop and searching do not wait.
- **A text to type, a time, a number and a name wait for their last character.** After 十点 it could still be 十点半.
- **If nobody knows what else is on the screen, a step also waits for what follows the verb.** In 把标题改成红色 even the click on the title waits for 色. The steps are in English, so the program cannot see which of them already contain the color.
- **Deleting, sending and paying wait for the end** even if the model did not see that they cannot be undone.
- **A step that the user does not mention waits for the next one that they do mention.** The two go out together, but the first one never before its own mark.
- **Some requests wait for the end as a whole.** That is so if the user puts something on hold, goes on after a stop or sets a condition. It is also so if one would have to ask them something first. The model decides that in a short extra question, but only if it has a list of everything on the screen. Without the list it would want to ask for things that can be seen there. In these requests the models agreed on too few of the marks.
