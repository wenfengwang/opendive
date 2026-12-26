"""Has an open model say what recorded tasks ask for, the way somebody talks to a computer, and keeps what holds up.

`settle` goes through these steps with one task:
1. The writer words the request from the goal and a few screens, up to three times, until wording_checks.py finds nothing wrong.
2. The reader, another model, says what is wrong with it (second_reader.py). An objection only falls if the writer and the
   reader both call it unfounded when they look at it alone.
3. If objections stand, the writer gets them and words the request once more. Then nothing falls any more.
4. A Mandarin request that still fails, and only because of its words, is worded in English, close to the goal. Nothing falls there.
"""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from PIL import Image

from public_data import open_model, rules, steps_said
from public_data.sample import rank
from public_data.second_reader import Ask, Objection, objections, objections_to_meaning, text, thing, unfounded
from public_data.sessions import listed, save_rows, speakable
from public_data.wording_checks import SAY, copied, faults, names_gone, refused, tidy, unheard

TRIES, ROUNDS, SCREEN = 3, 2, 896
COMPUTER = {
    "zh": {"Windows": "Windows 电脑", "Darwin": "Mac", "Ubuntu": "Ubuntu 电脑"},
    "en": {"Windows": "a Windows computer", "Darwin": "a Mac", "Ubuntu": "an Ubuntu computer"},
}

ASK = {
    "zh": """有人想让电脑做一件事。下面是别人替他写的说明，多半是英文，常常写得像操作手册，也可能有错字。

电脑：{computer}
说明：{goal}
{typed}附图是做这件事时的几张屏幕，按先后排列。

想象这个人坐在电脑前，开口对它说话。写出他说的话，用中文。

意思：
- 说明里要的每件事都要说到，先后不变。数字、日期、条件、范围、名字都和说明里一样。限定不能丢也不能换，例如 all、only、each、for everyone、recommended、at least；first word 是第一个词，不是第一个字；opacity 是不透明度。
- 不加说明里没有的事，不解释原因，也不替他算出说明里没写的日期。
- 屏幕上的名字照屏幕上的写：软件、网站、菜单、按钮、选项、文件名、地名、要搜的词。屏幕上是英文就保留英文，不翻译；屏幕上是中文就写中文。功能、工具、选项、样式、效果的英文名，拿不准中文怎么叫就直接说英文，例如 Posterize、Opacity。
- 打进电脑的字里有、说明里漏掉的内容，例如出发城市，自然地说进去。
- 附图只用来看名字怎么写、说明是什么意思。只在图里有、说明里没提的软件名、网站名、文件名、城市、选项，一律不说。

说法：
- 说的是想要什么，不是怎么点。把“点这个、点那个、选中、输入”并成平时说的一句话，只要结果和先后一样。
- 句子短，用常用词。{style}
- 数字用阿拉伯数字，日期和时间用中文习惯的写法，例如 1990 年 1 月 11 日、下午 3 点半、20%。
- 不加“嗯”“那个”这类口头语，不用“请”“您”“谢谢”，开头不加“能不能帮我”“我想让你”。不用引号和括号。

例子：
说明：Open Settings, click Privacy, click Location Services, turn off the location permission of Weather, then close the window.
他说：到 Settings 的 Privacy 里，把 Weather 的定位权限关掉，再把窗口关了。
说明：Search for cheap flights to Rome for 11 January 2026 using Kiwi website. 打进电脑的字："lond"；"rome"
他说：在 Kiwi 上找 2026 年 1 月 11 日从 London 到 Rome 的便宜机票。
说明：I opened notes.docx and changed the title to "Sales 2024", then I exported it as PDF.
他说：打开 notes.docx，标题改成 Sales 2024，再导出成 PDF。
说明：Please help me use the terminal to copy all the png files in the Pictures folder to the backup folder. 打进电脑的字："cp ~/Pictures/*.png ~/backup"
他说：用终端把 Pictures 文件夹里的 png 图片都复制到 backup 文件夹。

有下面的情况就不要写，在 problem 里选一个，request 留空：
- private：有邮箱、电话号码、账号、密码、住址、银行卡号或尾号、订单号、证件号，或者普通人的姓名。歌手、演员、历史人物这些名人可以留。
- typed：要打进电脑的内容很长，或者听了他的话也没法知道要打什么。
- unclear：说明看不懂、前后矛盾、看不出这个人到底想要什么，或者有一处只能靠猜。不要猜。
没有这些情况，problem 写 none。

用 JSON 回答。""",
    "en": """Someone wants a computer to do something. Below is a note that somebody else wrote for them. It often reads like a manual and may have mistakes.

Computer: {computer}
Note: {goal}
{typed}The pictures show some screens from doing it, in order.

Imagine this person sitting at the computer and talking to it. Write what they say, in English.

What they say:
- Everything the note asks for, in the same order. Numbers, dates, conditions, ranges and names stay the same, and so do words that limit something, such as all, only, each, for everyone, recommended or at least.
- Add nothing that is not in the note, give no reasons, and don't work out dates that the note doesn't give.
- Names on the screen stay as they are written there: programs, websites, menus, buttons, options, files, places, words to search for.
- If something typed on the way is not in the note but has to be known, for example the city to leave from, they mention it naturally.
- Use the pictures only to see how names are written and what the note means. Never mention a program, website, file, city or option that is only in the pictures and not in the note.

How they say it:
- They say what they want, not where to click. Don't copy the sentences of the note: nobody talks like a manual. Turn "click this, select that, enter this, finally search" into what people say, as long as the result and the order are the same.
- Short sentences and everyday words. {style}
- Numbers in digits, and dates and times the usual way, for example January 11, 1990, 3:30 PM, 20%.
- No "um" or "uh", no "please" or "thank you", no "could you help me" at the start. No quotation marks and no brackets.

Examples:
Note: Open Settings, click Privacy, click Location Services, turn off the location permission of Weather, then close the window.
They say: Under Privacy in Settings, turn off Location Services for Weather, then close the window.
Note: Search for cheap flights to Rome for 11 January 2026 using Kiwi website. Typed: "lond"; "rome"
They say: Find me cheap flights from London to Rome on Kiwi for January 11, 2026.
Note: Select Hotels in Booking, search for Lisbon, time from March 3 to March 6, Number of guests 2 adults, and finally click search. Typed: "lisb"
They say: Look up hotels in Lisbon on Booking for 2 adults, from March 3 to March 6.
Note: I opened notes.docx and changed the title to "Sales 2024", then I exported it as PDF.
They say: Open notes.docx, change the title to Sales 2024, and export it as a PDF.
Note: Please help me use the terminal to copy all the png files in the Pictures folder to the backup folder. Typed: "cp ~/Pictures/*.png ~/backup"
They say: Use the terminal to copy all the PNG files from Pictures to the backup folder.

In these cases write nothing. Choose one in "problem" and leave "request" empty:
- private: there is an email address, a phone number, an account name, a password, a home address, a card number or its last digits, an order or ID number, or the name of a private person. Famous people such as singers, actors and historical figures are fine.
- typed: what gets typed is long, or nobody could know from the request what to type.
- unclear: the note makes no sense, contradicts itself, doesn't show what the person wants, or has a part that can only be guessed at. Don't guess.
Otherwise "problem" is none.

Answer in JSON.""",
}

STYLES = {
    "zh": (
        *("直接说要做什么。",) * 4, *("说明里提到软件、网站或文件的，先说在哪里，再说要做什么；没提到的就直接说。",) * 2,
        "用“帮我”开头。", "语气随便一点，可以带“一下”“吧”“就行”。", "拆成几个短句。",
    ),
    "en": (
        *("They say directly what to do.",) * 4, *("If the note names a program, website or file, they say that first, then what to do.",) * 2,
        'They sound relaxed, for example with "just" or "go ahead and".', 'They start with "I need" or "I want".', 'They use a few short sentences joined by "then" and "after that".',
    ),
}

CLOSE = """This time stay close to the note. Keep its words for things, places, options, colours, positions, amounts and conditions, and keep every single thing it asks for. Change only what is needed so that somebody could say it out loud: leave out "please", "help me" and "could you", brackets and list numbers, correct wrong grammar and obvious typing mistakes, and join the short commands into a few plain sentences. If you are not sure what a word means, keep the word."""

REPAIR = {
    "zh": """上一次写的是：{said}
实际做的步骤（另一个模型看录像写的，个别地方可能有错）：{steps}
比过以后，还有这些问题：
{found}
重新写，每一条都要改掉：漏了的补上；说错的改对，照说明来；多说的删掉；“做了，但请求里听不出来”的，自然地说进去，名字照步骤里的写。功能、工具、菜单、按钮、选项、样式、效果的名字，说明里或者屏幕上写着英文原名的，直接说英文原名，不要翻成中文，例如 Posterize、Opacity、Wrap Text；加粗、居中、字号、保存这类人人都懂的常用词照旧说中文。没有问题的地方不改，还是像平时说话，句子要短。""",
    "en": """Last time you wrote: {said}
The steps that were really done (another model wrote them down from the recording, and may be wrong in places): {steps}
After comparing them, these problems are left:
{found}
Write it again and settle every one of them: add what is missing, correct what is wrong, going by the note, and take out what is too much. Work what was "done, but nobody could know it from the request" into the request naturally, with the names from the steps. Change nothing where there is no problem, keep the sentences short, and keep it sounding like somebody talking.""",
}

WRONG = {
    "zh": {
        "left out": "没说到：{}", "different": "说得不一样：{}", "added": "说明里没有，不该说：{}", "untold": "要打进电脑、但听不出来的字：{}",
        "unsaid": "做了，但请求里听不出来：{}", "missing": "说明里的这些词，请求里听不出来：{}",
    },
    "en": {
        "left out": "left out: {}", "different": "different from the note: {}", "added": "not in the note, shouldn't be there: {}", "untold": "typed, but nobody could know it from the request: {}",
        "unsaid": "done, but nobody could know it from the request: {}", "missing": "these words of the note are nowhere in the request: {}",
    },
}
LAST = {"zh": "上一次写的是：{}\n看看这些地方是不是要改，改好后重新写：{}", "en": "Last time you wrote: {}\nCheck whether this has to change, and write it again: {}"}
TYPED = {
    "zh": ("打进电脑的字，按先后，可能只打了开头几个字母，也可能是命令，只用来核对：{}\n", "；"),
    "en": ("Typed on the way, in order (perhaps only the first letters, or a command; only for you to check): {}\n", "; "),
}


def settle(task: dict, screens: list[Image.Image], done: list[str], writer: Ask, reader: Ask, close: bool = False) -> dict:
    """The request for a task, or why it has none. A task has id, lang, system, goal and typed. `done` says in words what was done."""
    last = None
    for turn in range(1, 2 if close else ROUNDS + 1):
        said, problem = word(writer, task, screens, done, last, close)
        if problem:
            return {"id": task["id"], "left out": problem}
        found = objected(task, said, done, writer, reader, strict=close or turn == ROUNDS)
        if found is None:
            return {"id": task["id"], "left out": "unclear, private or unnatural"}
        standing, cleared = found
        if not standing:
            return {"id": task["id"], "lang": task["lang"], "text": said, "round": turn, "cleared": cleared}
        last = said, standing
    if task["lang"] == "zh" and not {"unsaid", "untold"} & {kind for kind, _ in standing}:
        return settle(task | {"lang": "en"}, screens, done, writer, reader, close=True) | {"switched": True}
    return {"id": task["id"], "left out": "objections", "objections": standing}


def objected(task: dict, said: str, done: list[str], writer: Ask, reader: Ask, strict: bool = False) -> tuple[list[Objection], list[Objection]] | None:
    """The objections that stand and those that fell. The meaning is only compared if nothing stands before."""
    cleared: list[Objection] = []
    for look in (lambda: objections(reader, task, said, done, unheard(task, said)), lambda: objections_to_meaning(reader, task, said, done)):
        found = look()
        if found is None:
            return None
        fell = [] if strict else [one for one in found if all(unfounded(ask, task, said, done, one) for ask in (writer, reader))]
        cleared += fell
        if standing := [one for one in found if one not in fell]:
            return standing, cleared
    return [], cleared


def as_written(task: dict, done: list[str], writer: Ask, reader: Ask) -> dict:
    """The same check for a goal that is said as it is. It is left out if both models say that something was done that it does not ask for."""
    goal = task["goal"]
    found = objections(reader, task, goal, done, unheard(task, goal))
    if found is None:
        return {"id": task["id"], "left out": "unclear or private"}
    doubted = [one for one in found if one[0] in ("unsaid", "untold") and not any(unfounded(ask, task, goal, done, one) for ask in (writer, reader))]
    return {"id": task["id"], "left out": "objections", "objections": doubted} if doubted else {"id": task["id"], "lang": "en", "text": goal}


def word(writer: Ask, task: dict, screens: list[Image.Image], done: list[str], last: tuple[str, list[Objection]] | None = None, close: bool = False) -> tuple[str, str | None]:
    """The request in the writer's words, or the reason why there is none. `last` is the request before with the objections to it."""
    lang, notes = task["lang"], [CLOSE] if close else []
    if last:
        kinds = {kind: "; ".join(dict.fromkeys(what for other, what in last[1] if other == kind)) for kind, _ in last[1]}
        found = "\n".join(f"- {WRONG[lang][kind].format(what)}" for kind, what in kinds.items())
        notes.append(REPAIR[lang].format(said=last[0], steps="; ".join(done)[:3000], found=found))
    asked = [question(task), *notes]
    for attempt in range(TRIES):
        problems = ["none"] if attempt or last else ["none", "private", "typed", "unclear"]
        answer = writer(screens, "\n\n".join(asked), thing(problem={"enum": problems}, request=text(700)), tokens=400, temperature=0.6 if attempt else 0.0)
        said = tidy(answer.get("request", ""))
        if (problem := answer.get("problem", "none")) != "none":
            return "", problem
        wrong, gone = faults(task, said), names_gone(task, said)
        missing = [SAY[lang]["gone"].format(", ".join(gone))] * bool(gone)
        if close:
            wrong, hints = wrong + missing, []
        else:
            hints = [] if attempt or last else missing + [SAY["en"]["copied"]] * copied(task, said)
        if not wrong and not hints:
            return said, None
        asked = [question(task), *notes, LAST[lang].format(said, "; ".join(wrong + hints))]
    return "", f"refused by the program: {'; '.join(wrong)}"


def question(task: dict) -> str:
    lang = task["lang"]
    start, between = TYPED[lang]
    typed = between.join(json.dumps(part.strip()[:200], ensure_ascii=False) for part in [part for part in task["typed"] if part.strip()][:12])
    style = STYLES[lang][int(rank(f"style/{task['id']}", 57), 16) % len(STYLES[lang])]
    return ASK[lang].format(computer=COMPUTER[lang][task["system"]], goal=task["goal"], typed=start.format(typed) if typed else "", style=style)


def shown(steps: list[dict], most: int = 4) -> list[str]:
    """The names of the first screen and of a few on which something is clicked or typed, spread over the task."""
    used = [index for index, step in enumerate(steps) if step["actions"][0]["kind"] in ("click", "type", "drag")] or [0]
    picked = {0} | {used[round(part * (len(used) - 1) / (most - 2))] for part in range(most - 1)}
    return list(dict.fromkeys(steps[index]["image"] for index in sorted(picked)))


def asker(url: str, model: str, priority: int = 0) -> Ask:
    def ask(images: list[Image.Image], question: str, shape: dict, tokens: int = 200, temperature: float = 0.0) -> dict:
        found = open_model.ask(url, images, question, shape, temperature, tokens=tokens, priority=priority, model=model)
        return found[0] if found else {}

    return ask


def request(folder: Path, row: dict, task: dict, writer: Ask, reader: Ask) -> dict:
    """The request for one task. A goal that can be spoken stays as it is if its request is to be in English."""
    if reason := refused(row):
        return {"id": row["id"], "left out": reason}
    row = row | {"typed": steps_said.typed(task)}
    done = steps_said.said(writer, folder, task)
    if done is None:
        return {"id": row["id"], "left out": "no steps"}
    if row["lang"] == "en" and speakable(row["goal"]):
        return as_written(row, done, writer, reader) | {"as_written": True}
    screens = [steps_said.opened(folder, name) for name in shown(task["steps"])]
    for screen in screens:
        screen.thumbnail((SCREEN, SCREEN))
    return settle(row, screens, done, writer, reader)


def write(root: Path, folder: Path, chosen: Path, out: Path, writer: Ask, reader: Ask, jobs: int) -> Counter:
    """Writes the requests to `out`, ready for voices.casual. OUT.all.jsonl keeps what became of every task, and a second run goes on from there."""
    notes = out.with_suffix(".all.jsonl")
    done = {row["id"] for row in listed(notes)} if notes.exists() else set()
    rows = {row["id"]: row for row in listed(chosen) if row["id"] not in done}
    tasks = [task for task, _ in rules.kept("agentnet", root) if task["id"] in rows]
    with ThreadPoolExecutor(jobs) as pool, open(notes, "a", encoding="utf-8") as sink:
        for found in as_completed([pool.submit(request, folder, rows[task["id"]], task, writer, reader) for task in tasks]):
            sink.write(json.dumps(found.result(), ensure_ascii=False) + "\n")
            sink.flush()
    found = listed(notes)
    save_rows(out, ({"id": row["id"], "lang": row["lang"], "split": "train", "text": row["text"]} for row in found if "text" in row))
    return Counter(row.get("left out", row.get("lang")).split(":")[0] for row in found)
