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

What a step waits for:

- **Nothing is clear before the verb.** After 把购物车里的咖啡 the user could want the coffee removed, doubled or kept for later. Every step for it waits for the verb, such as 删掉. Characters that only look like a verb do not count, such as 统计 in 统计表.
- **Two kinds of step do not need the verb.** The way to a place is clear once the user has said that something is in it. In 把购物车里的咖啡删掉, opening the cart waits for 里. Going to a slide or a tab that they have named changes nothing, so it does not wait either.
- **Every part of a request needs its own verb.** People often say several things in a row without a pause. A part ends with its verb, or with the name or number that something is changed to or put into. In 音量调到三十购物车里的咖啡删掉 the coffee waits for 删掉.
- **Finding something is not yet doing something with it.** After 找到第二段, selecting the paragraph waits for the next verb.
- **A verb alone makes nothing clear.** If its object comes after it, the step waits for the end of the object. In 打开设置 that is 置.
- **A step that sets a value waits for the value.** In 把音量调到三十, opening the sound settings is clear at 调到, but not setting the volume. A menu command also waits for the value, unless the user has said what kind of value it is. 把标题改成 can go on with a color or a font, and 把标题的颜色改成 only with a color.
- **Names, texts, numbers, days, times and colors in a step wait for their last character**, wherever the user says them. After 十点 it could still be 十点半. A formula waits for what it computes, such as 平均. The model's tokenizer tells the program where a word ends.
- **A step that decides where something goes waits for that place.** Clicking "Add to cart" waits for 购物车, and for the end if the user never says it. Opening the shop and searching do not wait.
- **If nobody knows what else is on the screen, a step that was marked at a verb also waits for what follows it.** In 把标题改成红色 even the click on the title waits for 色. The steps are in English, so the program cannot see which of them already contain the color.
- **A step that needs something from after a pause waits for it.** People often sound finished and then add a detail. After 新建一张空白幻灯片, a pause and 放在第一张后面, the click on slide 1 waits for 面. For each step that would go out before a pause of 0.3 seconds or more, the model gets a short extra question: does this step already use something that only the words after the pause say?
- **Deleting, sending and paying wait for the end** even if the model did not see that they cannot be undone.
- **In real programs, everything else that is hard to undo waits for the end too**, such as moving, sorting, pasting, merging cells, replacing everything, protecting a sheet and changing permissions. After 把表格按价格排序 the user could still go on with 最后一行不要动. Opening the window for such a change does not wait.

Steps that the user does not mention:

- **They go out together with the next step that the user does mention.**
- **They go out earlier, at their own mark, if the user has named something since the last step that they mentioned, or if that step goes out at the same character.** A verb or a word such as 然后 is not enough. Opening another app, menu or window needs a word for it, such as 邮件 for Mail, or a name in the steps up to the next one that they mention. The name of a person is not enough, because people are in the mails and in the chats.
- **"OK", "Enter" and "Save" never go out earlier.** They confirm what comes before them.
- **Texts to type, days and times still wait until the user has said them.**

Some requests wait for the end as a whole, because the models agreed on too few of their marks. That is so if the user puts something on hold, goes on after a stop or sets a condition. It is also so if one would have to ask them something first. The model decides that in a short extra question, but only if it has a list of everything on the screen. Without the list it would want to ask for things that can be seen there.
