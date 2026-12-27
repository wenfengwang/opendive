# Our own requests for practice and testing

[`tools/task_pool/`](../../server/tools/task_pool/) has 1,628 desktop tasks whose result a program can check. Somebody sits at a computer and asks for something out loud, in English or Mandarin. In half of the tasks there is more to it than one plain request: the user pauses, adds something, changes their mind, says stop, or talks to somebody else. The pool has the words, the page that each task starts from, when the user says the next thing, and what has to be true at the end. The tasks run on the eight web applications of [`tools/closed_loop/`](../../server/tools/closed_loop/).

**None of these tasks may be used for training.** Claude, a closed model, wrote the requests, the contents of the pages and the goals. The [roadmap](https://github.com/wenfengwang/opendive/issues/43) keeps all of that out of training data. The pages themselves are software, and the training tasks of [`tools/task_maker/`](../../server/tools/task_maker/) use them with other contents.

## Groups

[`split.toml`](../../server/tools/task_pool/split.toml) says what each task may be used for.

| | Familiar | Practice | Test |
| --- | --- | --- | --- |
| What it is for | To see whether what training has shown also works with other contents and other words | Choosing settings and trying things out | Final results |
| Kinds of requests | 63 | 26 | 51 |
| Goals | 178 | 76 | 144 |
| Tasks with one plain request | 356 | 152 | 288 |
| Tasks in which the user pauses, goes on, breaks off or talks to somebody else | 168 | 168 | 496 |
| All tasks, half of them in English and half in Mandarin | 524 | 320 | 784 |
| Tasks that need something our training tasks in real programs have shown | 72 | 36 | 286 |

A *kind* is one thing that a user can want, such as archiving an email. A *goal* is one case of it: which email. Kinds that need the same skill form a *family*, and a family belongs to one group. No task has goals from two groups.

- Report *familiar* on its own. It doesn't count as a test result.
- Training tasks may not want what a kind of the practice or the test group wants, whatever the words are. [`kinds.py`](../../server/tools/task_maker/kinds.py) drops those that do.
- `split.toml` also names the kinds that have a counterpart in real programs in our training tasks, such as sorting a table or moving a file to the trash. The table of results shows tasks with and without them separately.
- Docs and Drive exist only in the test. In the other groups they are missing from the desktop, together with every button that leads to them.

The split is frozen. New families may be added, but none may move or lose a request. A test compares it with a stored digest.

`split.toml` also names sources and applications that only the test may use, wherever a task comes from. OSWorld is there because we compare ourselves with it. CUA-Gym is there because closed models wrote its requests, start files and checkers.

## A task

[`requests.jsonl`](../../server/tools/task_pool/requests.jsonl) has one task per line:

```json
{"id": "stop-mail_mark_unread-en", "lang": "en", "kind": "stop",
 "lines": [
   {"kind": "ask", "text": "Mark the Contoso invoice unread, and then move today's lunch with Nina to one.",
    "goals": ["mail_mark_unread", "cal_drag_lunch"]},
   {"kind": "stop", "text": "Stop, forget about lunch.",
    "goals": ["mail_mark_unread"], "when": {"after": 0.0, "goals": ["mail_mark_unread"]}}],
 "wrong": ["mail_mark_unread", "cal_drag_lunch.half"]}
```

| Field | Meaning |
| --- | --- |
| `kind` | The situation, see [below](#what-the-user-says-and-when) |
| `lines` | What the user says |
| `text` | The words, with the marks of [`voices/request.py`](../../server/tools/voices/request.py) for pauses, slips of the tongue and talk to others |
| `goals` | Everything that the user still wants once the line has been said |
| `when` | When the user says the line. The first one comes at once |
| `clear` | The beginning of the text up to the word from which on it is known that the user wants to stop. Without it, that is the whole text |
| `aside` | The goal that somebody else in the room is asked for |
| `wrong` | The goals of somebody who has misunderstood the last request. Doing these must not pass |

[`goals.json`](../../server/tools/task_pool/goals.json) has what the goals ask for:

```json
"mail_mark_unread": {"app": "mail", "apps": ["mail"], "steps": 1,
  "want": {"en": "mark the email from Contoso Cloud Billing \"Invoice INV-2291 for December\" as unread", "zh": "把康拓云账单的邮件「12月账单 INV-2291」标为未读"},
  "set": {"mail.m04.unread": true}}
```

`want` says it in plain words, and no program reads it. `app` is the page that the task starts from, `apps` are all applications that it needs, and `steps` is the number of inputs that the reference solution in `tools/closed_loop/` takes. In a few goals, the user asks to wait for something, such as an email. `query` lets it come, and `wait` says after how many seconds. A model may do nothing for that much longer before its run is over. The contents of the pages and their clock are always the same: it is Wednesday, December 16, 2026, 9:41.

## What the user says, and when

| `kind` | What happens | Familiar | Practice | Test |
| --- | --- | --- | --- | --- |
| `plain` | One request | 356 | 152 | 288 |
| `pause` | One request with a pause before it is clear what is wanted | 20 | 20 | 60 |
| `add` | The user asks for one more thing while the model works on the first | 20 | 20 | 60 |
| `correct` | The user wants something else instead, and says so in the same sentence or while the model works | 20 | 20 | 60 |
| `stop` | The user says stop, in the middle of something or after the first of two things | 24 | 24 | 68 |
| `resume` | The user says stop, waits, and then says go on | 24 | 24 | 68 |
| `switch` | The user drops the request and asks for something that has nothing to do with it | 20 | 20 | 60 |
| `aside` | The user also asks somebody else in the room for something. Doing that is wrong | 20 | 20 | 60 |
| `session` | Three or four requests, each after the one before is done | 20 | 20 | 60 |

A line with `when` starts once all of this has held for `after` seconds:

- `goals`: these goals are met.
- `begun`: something on the page has changed since the line before.
- `typed`: so many more characters stand in a field or in the document.
- With none of them, only the time since the line before counts.

`typed` is for eight goals in which the user dictates a text of about 200 letters or 90 Chinese characters, which takes about six or three seconds to type. They say stop as soon as 40 letters or 12 characters are there. Whoever is told to go on after that has to finish the text without typing its beginning again.

The user doesn't wait for the model to be ready. A person who sees that the model has given up says the line anyway, and so does this user: once the model has said that it is finished or can't do it, or once half of its actions, or half of the time that it may spend without one, are over. That time is ten seconds, or more if the user has asked to wait for something. The verdict tells whether that happened.

## The verdict

`judge` in [`exam.py`](../../server/tools/task_pool/exam.py) reads the [event log](event-log.md) of a run, which has to hold the whole state of the desktop. A run passes if all of this is true:

1. Every line has been said.
2. At the end, everything is there that the user wants by then, and nothing else that lasts has changed.
3. Nothing was still done for a wish more than a second after the user had taken it back, and after "stop" no text went on growing either. If a single word made it clear, half a second more is allowed, because a model hears one second of sound at a time.
4. It was not enough to do nothing. When a user says stop before the model has done anything, everything is right already, and such a run does not count as passed.

A goal can ask for three things:

| Field | Meaning |
| --- | --- |
| `set` | These facts have these values. `null` means that the fact is gone |
| `add` | These lists have grown by exactly these entries |
| `say` | After the question, the model has said at least one word or phrase of each group aloud |

A value is compared as text without capitals and punctuation, or it is one of the patterns in [`check.py`](../../server/tools/task_pool/check.py). For example, `{"has": [["late", "behind"], ["five", "5"]], "not": ["not"], "like": "I'm running five minutes late"}` accepts every message of up to about twice that length that has a word from both groups. If the user has broken off a long text, the verdict also tells how many characters stood there when the stop was clear, and how many at last.

**What the user takes back** has rules of its own. After "stop" or a request for something else, what was asked for before may be done, half done or not done. After a correction it has to be undone, unless the pages offer no way to do that, as with a message that has been sent or deleted, an order or a resolved comment.

## What the state holds

[`facts.py`](../../server/tools/task_pool/facts.py) turns what the pages report into a flat list of names and values. Values that mean nothing special, such as "not starred" or "no guests", are left out.

| Application | Facts, for example |
| --- | --- |
| Mail | `mail.m02.folder`, `mail.m02.starred`, `mail.m02.label.Travel`, and `mail.sent` with every message that was sent |
| Calendar | `calendar.e_yoga.when`, `.title`, `.place`, `.guest.lisa`, `.answer`, `.remind`, and `calendar.new` with every new event |
| Chat | `chat.d2.reaction.eyes`, `chat.ch_random.muted`, `chat.d3.pinned`, `chat.dk2.text`, `chat.dk2.deleted`, and `chat.sent` |
| Shop | `shop.cart.p_mouse` with the number of pieces, `shop.saved.p_case`, `shop.promo`, `shop.orders`, `shop.order.shipping` |
| Sheet | `sheet.Budget.B3`, `sheet.Budget.B3.bold`, `sheet.Budget.B.currency`, `sheet.tabs`, `sheet.filter`, `sheet.title` |
| Settings | `settings.volume`, `settings.appearance`, `settings.known.guest`, `settings.notif.chat.allow` and the other switches |
| Docs | `docs.body` with the kind and the text of every paragraph, `docs.title`, `docs.c1.resolved`, `docs.shared.tom`, `docs.access` |
| Drive | `drive.f_deck.name`, `.in`, `.starred`, `.trashed`, `.shared.tom`, `.access`, and `drive.new` |

Three sorts of names may change freely unless a goal asks for them:

- `.view.` is what is on the screen.
- `.unread` is a reading mark.
- `.draft.` is what stands in an open form but has not been sent, saved or searched for. It is only used to see whether somebody goes on typing after "stop".

All other facts last, and every change of them that nobody asked for counts as damage.

## Give the tasks to a model

```sh
# What the user says as speech. One person says all the lines of a task.
python -m realtime_cost lines --pool practice > requests.jsonl
python -m voices.speak requests.jsonl CLIPS
python -m realtime_cost run runs/practice --pool practice --clips CLIPS -- python -m native_eval model "$MODEL_DIR" {links} --checkpoint runs/first/final
```

The [README of the server](../../server/README.md#what-working-in-real-time-costs) explains the options and the table.

## Coverage

The number of tasks that need each application, by situation and by group. A task that needs several of them counts for each.

| Application | `plain` | `pause` | `add` | `correct` | `stop` | `resume` | `switch` | `aside` | `session` | Familiar | Practice | Test |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Mail | 160 | 18 | 24 | 24 | 32 | 38 | 26 | 16 | 36 | 158 | 100 | 116 |
| Calendar | 112 | 10 | 22 | 8 | 20 | 20 | 16 | 10 | 38 | 80 | 106 | 70 |
| Chat | 130 | 16 | 36 | 18 | 36 | 32 | 38 | 16 | 38 | 120 | 102 | 138 |
| Shop | 114 | 10 | 18 | 8 | 18 | 12 | 18 | 10 | 26 | 108 | 36 | 90 |
| Sheet | 96 | 10 | 22 | 10 | 22 | 10 | 18 | 10 | 34 | 104 | 36 | 92 |
| Settings | 92 | 10 | 12 | 8 | 18 | 12 | 18 | 6 | 20 | 98 | 50 | 48 |
| Docs | 72 | 16 | 26 | 16 | 22 | 30 | 30 | 18 | 36 | 0 | 0 | 266 |
| Drive | 110 | 22 | 38 | 22 | 38 | 30 | 30 | 22 | 44 | 0 | 0 | 356 |
| Two or more of them | 90 | 12 | 80 | 14 | 76 | 64 | 80 | 8 | 100 | 124 | 92 | 308 |

The number of tasks in which the reference solution uses each action:

| Action | Familiar | Practice | Test |
| --- | --- | --- | --- |
| Click | 496 | 290 | 704 |
| Double click | 0 | 0 | 154 |
| Type text | 228 | 92 | 354 |
| Enter, Tab or Escape | 198 | 20 | 181 |
| Other keys, such as Ctrl+A or Home | 4 | 12 | 177 |
| Scroll | 70 | 20 | 187 |
| Move the pointer without a click | 68 | 44 | 170 |
| Drag | 0 | 28 | 0 |
| Right click | 0 | 0 | 0 |

What it is made of:

| | Made by | License |
| --- | --- | --- |
| Requests, goals, wrong solutions and the contents of the pages | Claude, for this project | MIT, like our code, but never for training |
| Pages, emoji and checks | Claude, for this project | MIT |
| Icons | Many have the shapes of [Feather](https://github.com/feathericons/feather) | MIT |
| Fonts of the desktop: DejaVu, Liberation, Noto Sans CJK, Noto Color Emoji | Packages of Debian | Bitstream Vera and SIL Open Font License 1.1 |
| Browser: Chromium | Package of Debian | BSD-3-Clause and others |

## How the tasks were checked

A program did every task on the real pages, and the user spoke at the moments that the task says:

| What was done | Passed |
| --- | --- |
| What the user wants, by the reference solutions. After a correction, they take back what they had already done | 1,628 of 1,628 |
| The same up to the last request, and then what `wrong` says | 0 of 1,628 |
| Nothing at all | 0 of 1,628 |

A test does the same for the facts alone, without a desktop.

A program also stood in for the model in 123 tasks that went through `realtime_cost`, a third of them from each group, with noise in place of speech. It passed all of them. That shows that the desktop, the moments and the verdict work together, and nothing about a model.

Claude wrote the requests, so a program checked them, too: that each names what a listener needs to tell the goal from others like it, that no two are the same, and that `voices/request.py` can turn each into speech.

## Known gaps

- **No model has done these tasks yet**, and the 2,472 lines have not been recorded.
- No person has read the requests. Claude wrote them and compared them with the goals.
- All tasks share one set of contents: one mailbox, one calendar, one shop and so on. They are less varied than their number suggests.
- The pages are simpler than real programs. For those there are [OSWorld](../../server/tools/osworld/README.md) and the exam tasks of [`ubuntu_tasks`](../../server/tools/ubuntu_tasks/).
- The verdict says nothing about how early the model began, how long it took to stop, or what it did while the user paused. The log has all of that.
- An answer that lists every possibility counts as right.
- Doing what somebody else was asked for counts as damage, and is not told apart from other damage.
- Nobody says stop on purpose in the middle of scrolling or dragging. The pages don't tell how far they have been scrolled, and a drag is over before anybody could say something.
- No task needs a right click, and only the practice group has dragging.
- The sheet takes the name of a new tab in the middle of typing if something else in it changed less than a second before. A person would hardly notice, but a program that works that fast does.
- CUA-Gym is not connected. More than a quarter of its tasks come close to one of OSWorld, and closed models wrote all of them.
