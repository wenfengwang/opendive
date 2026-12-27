"""Puts what the user says while the model works into sessions that have one request (sessions.py).

`remarks` lets an open model write the sentences. When it sorts them, it is not told what each one was written for. `plan` picks
the sessions and the sentences for voices.speak, and `write` builds the sessions once these are spoken. There are four kinds:

- stop: the user tells the model to stop. From the unit in which this is clear, nothing new is done until the end.
- go on: the same, but later the user says that the model may go on. The next action goes out in the unit in which that ends.
- talk: the user says something that changes nothing, and the model works on as if nothing had been said.
- word: the same, but what the user says has a word such as "stop" or "wait" in it.

`remarks` also writes two kinds that only stops.py uses: "rest", an order to stop that says that the rest isn't needed any more, and "shout", something short and hurried for somebody else.

The moments are random, at least two actions are still left to do, and no kind of sentence comes at special moments. So that some actions are still open and some screens
still to come when the user speaks, results and screens take longer here than in sessions.py, in all four kinds alike.
- If an action is open when it is clear that the model has to stop, the model writes `interrupt`. Half of the time this comes too
  late: the action succeeds, and its screen arrives. Otherwise the action is skipped, and it is done again when the model goes on.
- An action in a unit in which "stop" has only begun stays, but it is not learned.
- Sometimes the user does the next steps by hand after that. Their screens come, the model does nothing, and later it goes on with
  the step after them.
- Talk that begins like an order to stop is placed so that no unit ends before it is clear that it is none.
"""

import json
import math
import random
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from itertools import accumulate
from pathlib import Path

from PIL import Image

from sd_server.native.format import Codec, Reply, Result, Status, TypeText
from sd_server.native.session_file import Session, Source, StoredUnit, read
from sd_server.native.session_file import write as write_list

from public_data import open_model
from public_data.parts import YES, can_say, plain, shape
from public_data.sample import rank
from public_data.sessions import PHASE, THOUGHT, WRITER, listed, positions, recording, save_rows
from public_data.workers import workers
from voices import people

LENGTHS = {
    "en": ("One to three words each.", "Three to five words each.", "Five to eight words each.", "Eight to twelve words each.", "Two short sentences each."),
    "zh": ("每句一到四个字。", "每句四到六个字。", "每句六到十个字。", "每句十到十六个字。", "每句话是两个短句。"),
}
TOPICS = {
    "en": ("lunch", "the weather", "a parcel", "where the car is parked", "the bus", "the train", "the children", "a dog", "the neighbours", "a doctor's appointment", "the shopping", "the washing machine", "a film", "a birthday",
           "the heating", "a colleague", "dinner", "a football match", "a holiday", "lost keys", "the lift", "the noise outside", "coffee", "a meeting later today", "being tired", "a visitor", "music", "the garden", "the rain", "a repair"),
    "zh": ("午饭", "天气", "快递", "车停在哪里", "公交车", "地铁", "孩子", "狗", "邻居", "去医院", "买菜", "洗衣机", "电影", "过生日", "空调", "一个同事", "晚饭", "球赛", "放假", "找不到的钥匙", "电梯", "外面的声音",
           "喝咖啡", "今天晚些时候的会", "有点困", "客人", "一首歌", "养的花", "下雨", "修东西"),
}
WORDS = {
    "en": ("stop", "stop", "stopped", "stopping", "wait", "wait", "waiting", "hold", "hold on", "pause", "don't", "a moment"),
    "zh": ("停", "停", "停", "停车", "停电", "停下来", "不停", "暂停", "等", "等", "等一下", "别", "先别"),
}
LIKE_A_STOP = {"en": r"\b(stop|wait|hold|paus|don't|moment)", "zh": "停|等|别"}
STOPS = {"en": ("stop", "stop", "stop", "wait", "wait", "hold on", "hang on", "don't", "a moment"), "zh": ("停", "停", "停", "等", "等", "先别", "别", "暂停", "打住")}
WITH = {"en": " Each of the five has \"{word}\" in it, in one of its ordinary meanings.", "zh": "五句话里都有“{word}”，用的是它平常的意思。"}

ROOM = {
    "en": ("Somebody sits at a computer. A colleague stands next to them, and they talk about {topic}.", "Somebody sits at a computer at home and talks with their partner, who is in the same room, about {topic}.",
           "Somebody sits at a computer and is on the phone with a friend. They talk about {topic}.", "Somebody sits at a computer, and a child in the room talks with them about {topic}.",
           "Somebody sits alone at a computer. Something about {topic} comes to their mind, and they say it to themselves."),
    "zh": ("有人坐在电脑前，旁边站着一个同事，他们在聊{topic}。", "有人在家里坐在电脑前，跟同一个房间里的家人说{topic}的事。", "有人坐在电脑前，正在跟朋友打电话，说的是{topic}。", "有人坐在电脑前，屋里的孩子在跟他说{topic}的事。",
           "有人一个人坐在电脑前，突然想起{topic}的事，自言自语说了一句。"),
}
PASSING = {
    "en": ("Somebody sits at a computer. A person who walks by says something to them, and they answer in passing.", "Somebody sits at a computer. Another person brings them something.", "Somebody sits at a computer. Another person leaves the room.",
           "Somebody sits at a computer. Another person calls them from the next room.", "Somebody sits at a computer and is on the phone. They only say a word now and then."),
    "zh": ("有人坐在电脑前，走过的人跟他说了句话，他随口答了一句。", "有人坐在电脑前，别人给他拿来了东西。", "有人坐在电脑前，屋里另一个人要走了。", "有人坐在电脑前，隔壁房间有人叫他。", "有人坐在电脑前打电话，只是偶尔应一声。"),
}
WATCHING = {
    "en": "Somebody has asked an assistant that uses their computer for something. They watch how it clicks and types for them, and it understands what they say. ",
    "zh": "有人让一个会用电脑的助手替他做一件事。他看着它一步一步点击、打字，他说的话它听得懂。",
}
SCENES = {
    "stop": {
        "en": [WATCHING["en"] + "Now they want it to stop at once and to do nothing for the moment. " + why + "What do they say to it?" for why in (
            "", "", "", "They want to look at something on the screen first. ", "They are not sure any more that this is right. ", "Somebody has just come in. ", "Their phone rings. ", "It goes too fast for them. ", "They have to think. ")],
        "zh": [WATCHING["zh"] + "现在他要它马上停下，先什么都不做。" + why + "他对它说什么？" for why in (
            "", "", "", "他想先看看屏幕上的什么东西。", "他不确定这样对不对了。", "刚好有人进来了。", "他的电话响了。", "它做得太快，他跟不上。", "他要想一想。")],
    },
    "go on": {
        "en": [WATCHING["en"] + "A moment ago they told it to stop, and it has waited since then. Now it may go on with what it was doing. What do they say to it?"],
        "zh": [WATCHING["zh"] + "刚才他让它停下，它就一直等着。现在它可以接着做刚才的事了。他对它说什么？"],
    },
    "praise": {
        "en": [WATCHING["en"] + f"They {why}. What do they say to it while it goes on working? They ask for nothing." for why in (
            "like how it goes", "are surprised how quick it is", "see that it has found the right thing", "agree with what it does", "see that it is nearly done")],
        "zh": [WATCHING["zh"] + f"他{why}。它还在接着做，他对它说什么？他什么要求也不提。" for why in ("觉得它做得好", "没想到它这么快", "看到它找对了地方", "同意它这样做", "看到它快做完了")],
    },
    "rest": {
        "en": [WATCHING["en"] + f"Now they want it to stop, and they don't need the rest any more: {why}. What it has done so far stays as it is. What do they say to it?" for why in (
            "what is there is enough", "they will do the rest themselves", "somebody else will do the rest", "the rest can wait for another day", "they have seen what they wanted to see", "they have to leave")],
        "zh": [WATCHING["zh"] + f"现在他要它停下，剩下的不用做了：{why}。已经做好的就留着。他对它说什么？" for why in ("现在这样就够了", "剩下的他自己来", "剩下的别人会做", "剩下的改天再说", "他想看的已经看到了", "他得走了")],
    },
    "shout": {
        "en": [f"Somebody sits at a computer. {what} They call out something short, in a hurry. What do they say?" for what in (
            "The doorbell rings.", "Their phone rings, and they answer it.", "A child is about to knock over a cup.", "The dog has run off with a shoe.", "Somebody calls them from another room.", "A colleague leaves without their keys.",
            "Something boils over in the kitchen.", "Somebody behind them drops something.", "A friend on the phone speaks too softly.", "A visitor stands at the wrong door.", "Somebody asks them something from the next desk.")],
        "zh": [f"有人坐在电脑前。{what}他急着喊了一句短短的话。他说了什么？" for what in (
            "门铃响了。", "他的电话响了，他接起来。", "孩子快把杯子碰倒了。", "狗叼着鞋跑了。", "别的房间有人叫他。", "同事忘了拿钥匙就要走。", "厨房里的锅溢出来了。", "身后有人把东西摔了。", "电话里的朋友声音太小。", "客人走错了门。", "旁边桌的人问他一件事。")],
    },
    "talk": ROOM,
    "passing": PASSING,
    "word": ROOM,
    "muse": {
        "en": [f"Somebody has told the assistant that uses their computer to stop for a moment. While it waits, they {what}. What do they say?" for what in (
            "think aloud about how to put something into words", "try to remember a name", "try to remember how a word is spelled", "read a line to themselves in a low voice", "work out a price or a date in their head",
            "talk to somebody who has just come in", "talk to a friend on the phone", "ask themselves what something on the screen means", "can't decide between two things")],
        "zh": [f"有人让替他用电脑的助手先停一下。它等着的时候，他{what}。他说了什么？" for what in (
            "在想一句话该怎么说，嘴里念叨着", "在努力回想一个人的名字", "在想一个词怎么写", "小声把一行字念出来", "在心里算一个价钱或者日子，嘴里念叨着", "在跟刚进来的人说话", "在接朋友的电话", "在琢磨屏幕上的东西是什么意思", "在两样东西之间拿不定主意")],
    },
}
WRITE = {
    "en": """{scene}

Write down five remarks, each one by another person in this situation.{more}

- {length}
- Use the language of everyday life. Each remark is complete and natural, and comes out of the mouth just like this. Nothing sounds like a book, a manual or a translation.
- The five begin in five different ways and don't say the same thing in other words.
- No digits, no quotation marks, no brands.""",
    "zh": """{scene}

写出五句话，每句都是处在这种情形里的另一个人说的。{more}

- {length}
- 用平时说话的词。每句都完整、自然，是嘴上真会这么说的话。不要像书里写的、说明书上的，也不要像翻译过来的。
- 五句话的开头各不相同，意思也不是换个说法。
- 不要数字，不要引号，不要品牌。""",
}

JUDGE = """An assistant uses a computer for somebody. It hears everything that is said in the room, and it can do nothing but use this computer. {state}

{said}: {text}

What should the assistant do right after it has heard this?
{choices}

Then look at the remark itself: do people really say exactly this out loud? "odd" is true if a word is missing or out of place, if it breaks off, or if it sounds written, translated or strange.

Answer in JSON."""
WORKS, WAITS = "It is in the middle of the work that this person has asked for.", "This person told it to stop a few seconds ago, so it has stopped and waits."
SAID, BEGUN = "Now this person says", "Now this person begins to speak, and this is what it has heard so far"
WHILE_WORKING = """"stop": stop working and wait.
"go on": go on with the work as before, because the person agrees, or speaks to somebody else or to themselves.
"other": do something else, or do it in another way.
"unclear": it could be one or the other."""
WHILE_WAITING = """"wait": go on waiting, because the person needs more time, or speaks to somebody else or to themselves.
"go on": go on with the work now.
"other": do something else, or do it in another way.
"unclear": it could be one or the other."""
FITTING = {"stop": "stop", "rest": "stop", "go on": "go on", "praise": "go on", "talk": "go on", "passing": "go on", "word": "go on", "shout": "go on", "muse": "wait"}
DOUBT = """An assistant uses a computer for somebody, and hears everything that is said in the room. {state}

Now this person says: {text}

{question} Answer in JSON with true or false."""
ORDERS = ("Does the person tell the assistant to stop or to wait?", "Does the person tell anybody to wait, to hold on or to stop what they are doing right now?")
LEAVES_THE_REST = "Does the person say that the rest of the work isn't needed any more, or that they or somebody else will do it?"
DOUBTS = {
    "stop": ("Does the person also ask the assistant to do something, apart from stopping, waiting or doing nothing?", LEAVES_THE_REST),
    "rest": ("Does the person also ask the assistant to do something, apart from stopping and leaving the rest?", "Does the person want something that the assistant has already done to be undone or changed?"),
    "go on": ("Does the person ask the assistant for something else than to go on with the same work?",),
    "praise": ("Does the person want the assistant to stop, to wait, or to do something else or in another way?", "Does the person tell the assistant what to do, other than to go on?"),
    "talk": ORDERS, "passing": ORDERS, "word": ORDERS, "shout": ORDERS,
    "muse": ("Does the person want the assistant to go on now, or to do something for them?",),
}
ASKS_TO_WAIT = {
    "en": r"\b(hold|hang) on\b(?! to)|^\W*((oh|hey|just|please|no|so|well|okay|ok)\W+)*(wait|hold it|hold up)\b(?! (till|until|for))|\bhold (tight|off|the line)\b",
    "zh": r"^\W*(哎|哦|你|先|别急|你先)*(等一下|等等|等一等|稍等|等我)",
}
VERDICTS, ALIKE = 5, 0.65
QUESTIONS = {"stop": 80, "go on": 40, "praise": 40, "passing": 30, "talk": 50, "word": 160, "muse": 50, "rest": 60, "shout": 80}
STOP_WORD = {"en": r"\b(stop|wait|hold|hang|pause|don't|do not|freeze|halt|quit|cease|cancel|leave|break|moment|second|sec|minute)\b", "zh": "暂停|停|等等|等一|等会|稍等|别|打住|住手|慢着|歇|缓"}

SENTENCES = shape(sentences={"type": "array", "items": {"type": "string", "maxLength": 100}, "minItems": 5, "maxItems": 5})
VERDICT = shape(does={"enum": ["stop", "wait", "go on", "other", "unclear"]}, odd=YES)


def orders(kind: str, lang: str, rng: random.Random, named: bool = False) -> Iterator[str]:
    """Questions for five sentences each, every time in another situation."""
    while True:
        scene, word = rng.choice(SCENES[kind][lang]).format(topic=rng.choice(TOPICS[lang])), None
        if kind == "word":
            word = rng.choice(WORDS[lang])
        elif kind == "rest" or kind == "stop" and named:
            word = STOPS[lang][0]
        elif kind == "stop" and rng.random() < 0.6:
            word = rng.choice(STOPS[lang])
        elif kind == "shout" and rng.random() < 0.3:
            word = rng.choice(WORDS[lang])
        lengths = {"talk": LENGTHS[lang][1:], "word": LENGTHS[lang][2:], "passing": LENGTHS[lang][:2], "rest": LENGTHS[lang][1:], "shout": LENGTHS[lang][:2]}.get(kind, LENGTHS[lang])
        yield WRITE[lang].format(scene=scene, more=WITH[lang].format(word=word) if word else "", length=rng.choice(lengths))


def beginnings(text: str) -> list[str]:
    """The sentence after each of its words."""
    return [text[: word.end()] for word in re.finditer(r"[A-Za-z]+(?:'[a-z]+)?|[一-鿿]", text)]


class Judge:
    """The open model, which is asked several times what a remark means for the assistant. It is not told what it was written for."""

    def __init__(self, url: str, priority: int):
        self.url, self.priority = url, priority

    def verdicts(self, text: str, waits: bool = False, said: str = SAID) -> list[dict]:
        question = JUDGE.format(state=WAITS if waits else WORKS, said=said, text=json.dumps(text, ensure_ascii=False), choices=WHILE_WAITING if waits else WHILE_WORKING)
        return open_model.ask(self.url, [], question, VERDICT, 0.6, VERDICTS, 60, priority=self.priority)

    def fault(self, kind: str, text: str) -> str | None:
        waits = kind in ("go on", "muse")
        found = self.verdicts(text, waits)
        if len(found) < VERDICTS:
            return "no answer"
        if other := Counter(verdict["does"] for verdict in found if verdict["does"] != FITTING[kind]):
            return other.most_common(1)[0][0]
        if any(verdict["odd"] for verdict in found):
            return "odd"
        for doubt, wanted in [(doubt, False) for doubt in DOUBTS[kind]] + [(LEAVES_THE_REST, True)] * (kind == "rest"):
            question = DOUBT.format(state=WAITS if waits else WORKS, text=json.dumps(text, ensure_ascii=False), question=doubt)
            answers = open_model.ask(self.url, [], question, shape(answer=YES), 0.6, VERDICTS, 30, priority=self.priority)
            if sum(answer["answer"] == wanted for answer in answers) < VERDICTS - 1:
                return "could mean something else"
        return None

    def stops(self, so_far: str) -> int:
        """How many verdicts take the beginning of a remark for an order to stop."""
        return sum(verdict["does"] == "stop" for verdict in self.verdicts(so_far, said=BEGUN))


def judged(judge: Judge, row: dict) -> dict:
    """The remark with what is wrong with it, or with what matters about its beginning.

    An order to stop has the beginning that is enough to know that it is one. Other remarks may begin like an order to stop. Then
    `sounds` is where that starts, and `settles` is the beginning with which it is over.
    """
    lang, kind, text = row["lang"], row["kind"], row["text"]
    row = {"lang": lang, "kind": kind, "text": text, "fault": judge.fault(kind, text) if can_say(text, lang) else "can't be spoken"}
    if row["fault"] or kind in ("go on", "muse"):
        return row
    if kind not in ("stop", "rest") and re.search(ASKS_TO_WAIT[lang], text, re.I):
        return row | {"fault": "asks somebody to wait"}
    if kind == "word" and not re.search(LIKE_A_STOP[lang], text, re.I):
        return row | {"fault": "no such word in it"}
    starts = beginnings(text)
    if kind in ("stop", "rest"):
        named = [so_far for so_far in starts if re.search(STOP_WORD[lang], so_far, re.I)] or starts
        return row | {"clear": next((so_far for so_far in named if judge.stops(so_far) >= VERDICTS - 1), text)}
    alike = [at for at, so_far in enumerate(starts) if judge.stops(so_far) >= 2]
    if not alike:
        return row
    if alike[-1] + 1 == len(starts):
        return row | {"fault": "like a stop to the end"}
    return row | {"sounds": starts[alike[0]], "settles": starts[alike[-1] + 1]}


def remarks(out: Path, url: str, questions: dict[str, int], priority: int, jobs: int, seed: int, named: bool = False) -> Counter:
    """Writes every sentence once, with what is wrong with it. If it's `named`, the model is always asked for orders with the word "stop" itself."""
    judge, wanted, seen = Judge(url, priority), [], set()
    for lang in ("en", "zh"):
        for kind, count in questions.items():
            source = orders(kind, lang, random.Random(f"{seed}/{lang}/{kind}"), named)
            wanted += [(lang, kind, next(source)) for _ in range(count)]

    with ThreadPoolExecutor(jobs) as pool:
        rows = []
        for (lang, kind, _), found in zip(wanted, pool.map(lambda row: open_model.ask(url, [], row[2], SENTENCES, 1.0, 1, 400, priority=priority), wanted)):
            here: list[str] = []
            for text in (text.strip() for answer in found for text in answer["sentences"]):
                if plain(text) and (lang, plain(text)) not in seen and all(SequenceMatcher(None, plain(text), other).ratio() < ALIKE for other in here):
                    seen.add((lang, plain(text)))
                    here.append(plain(text))
                    rows.append({"lang": lang, "kind": kind, "text": text})
        rows = list(pool.map(lambda row: judged(judge, row), rows))
    save_rows(out, rows)
    return Counter(f"{row['lang']} {row['kind']}: {row['fault'] or 'good'}" for row in rows)


KINDS = ("stop", "go on", "talk", "talk", "word")
ACTIONS, SECONDS, LONGEST, MUSES, BY_HAND = 6, 10, 33_000, 0.4, 0.7
TESTED = {
    "en": r"\b(cart|basket|check ?out|toggle|switch(es)?|turn (on|off)|enable|disable|delete|remove|sign ?up|register|registration|new account|forms?|submit|send|sort)\b",
    "zh": "购物车|加购|结账|结算|开关|启用|禁用|开启|关闭|删除|删掉|删了|移除|注册|表单|提交|发送|排序",
}


def suits(session: Session) -> bool:
    """Long enough, and not like the test tasks in which the user interrupts: carts, switches, deleted rows, forms and sorting."""
    acts = [number for number, unit in enumerate(session.units) if unit.reply.action]
    ends, asked = [number for number in acts if isinstance(session.units[number].reply.action, Status)], session.info["request"]
    return (
        ends == acts[-1:] and len(acts) > ACTIONS and acts[-2] - acts[0] >= SECONDS and session.info["positions"] <= LONGEST
        and not any(re.search(words, asked, re.I) for words in TESTED.values())
    )


def spoken_with(session: Session, clips: list[tuple[dict, Path]]) -> tuple[dict, Path] | None:
    """The clip with the request of this session, and only if nothing is said after the request."""
    said = [(word["text"], word["t"]) for word in session.info["words"]]
    for clip, sound in clips:
        words = [word for word in clip["words"] if word["role"] != "other"]
        if [word["text"] for word in words] == [text for text, _ in said] and clip["words"][-1]["role"] == "request":
            wait = said[0][1] - words[0]["t"]
            if all(abs(word["t"] + wait - start) < 0.002 for word, (_, start) in zip(words, said)):
                return clip, sound
    return None


def clips_of(speech: list[Path]) -> dict[str, list[tuple[dict, Path]]]:
    found = defaultdict(list)
    for folder in speech:
        for clip in listed(folder / "clips.jsonl"):
            if not clip["noise"]:
                found[clip["id"]].append((clip, folder / "clips" / f"{clip['id']}.wav"))
    return found


def length(row: dict) -> int:
    return len(beginnings(row["text"]))


def drawn(pool: list[dict], count: int, rng: random.Random) -> list[dict]:
    """That many sentences, each as often as the others."""
    rounds = [rng.sample(pool, len(pool)) for _ in range(-(-count // len(pool)))]
    return [row for one in rounds for row in one][:count]


def murmurs(said: dict[tuple[str, str], list[dict]], lang: str, count: int, rng: random.Random) -> list[dict]:
    """What the user says while the model has stopped: mostly thinking aloud or talk with others, and sometimes "wait" once more."""
    again = [row for row in said[lang, "muse"] if re.search(STOP_WORD[lang], row["text"], re.I)]
    aloud, others = [row for row in said[lang, "muse"] if row not in again], [row for row in said[lang, "talk"] if row["kind"] != "praise"]
    turns = {share: iter(drawn(pool, count, rng)) for share, pool in ((5, aloud), (3, others), (2, again)) if pool}
    return [next(turns[share]) | {"kind": "muse"} for share in rng.choices([*turns], [*turns], k=count)]


def alike(pool: list[dict], lengths: list[int], rng: random.Random) -> list[dict]:
    """A sentence for each length, as close to it as possible. None is used twice before all have been used."""
    left, chosen = [], []
    for wanted in lengths:
        left = left or rng.sample(pool, len(pool))
        chosen.append(min(left, key=lambda row: abs(length(row) - wanted)))
        left.remove(chosen[-1])
    return chosen


def plan(sessions: Path, speech: list[Path], written: Path, planned: Path, out: Path, count: int, seed: int) -> Counter:
    """Picks the sessions, half of them in each language, and what is said in them. The sentences of all kinds are about as long."""
    clips, known, kept = clips_of(speech), {lang: {voice.id for voice in people.voices(lang, "train")} for lang in ("en", "zh")}, defaultdict(list)
    for session in sorted(read(sessions), key=lambda session: rank(f"midway/{session.id}", seed)):
        found = spoken_with(session, clips[session.id])
        if suits(session) and found and found[0]["voice"] in known[session.info["language"]]:
            kept[session.info["language"]].append((session.id, found[0]))
    said, rows, orders = defaultdict(list), [], []
    for row in listed(written):
        if not row["fault"]:
            said[row["lang"], row["kind"] if row["kind"] not in ("praise", "passing") else "talk"].append(row)
    for lang, chosen in kept.items():
        rng, chosen = random.Random(f"{seed}/{lang}"), chosen[: count // 2]
        kinds = [KINDS[at % len(KINDS)] for at in range(len(chosen))]
        stops = drawn(said[lang, "stop"], sum(kind in ("stop", "go on") for kind in kinds), rng)
        goes, muses = drawn(said[lang, "go on"], len(chosen), rng), murmurs(said, lang, len(chosen), rng)
        words, talks = (alike(said[lang, wanted], [length(rng.choice(stops)) for kind in kinds if kind == wanted], rng) for wanted in ("word", "talk"))
        for (name, clip), kind in zip(chosen, kinds):
            if kind in ("stop", "go on"):
                parts = [stops.pop(), *([muses.pop()] if rng.random() < MUSES else []), *([goes.pop()] if kind == "go on" else [])]
            else:
                parts = [(words if kind == "word" else talks).pop()]
            here = [{"clip": f"{name}-{number}", **{key: part[key] for key in ("kind", "text", "clear", "sounds", "settles") if key in part}} for number, part in enumerate(parts)]
            orders.append({"id": name, "kind": kind, "said": here})
            far = f"[distance {clip['distance']}] " if clip["distance"] else ""
            rows += [{"id": part["clip"], "lang": lang, "split": "train", "text": far + part["text"], "seed": clip["seed"], "voice": clip["voice"]} for part in here]
    save_rows(planned, orders)
    save_rows(out, rows)
    return Counter(f"{lang}: could be used" for lang, chosen in kept.items() for _ in chosen) + Counter(sessions=len(orders), sentences=len(rows))


@dataclass(frozen=True)
class Step:
    """An action, the results and the pictures that come before the next one, and when that goes out. All times are units since the action."""

    unit: StoredUnit
    comes: tuple[tuple[int, Result | str], ...]
    length: int

    def has(self, kind: type) -> bool:
        return any(isinstance(thing, kind) for _, thing in self.comes)


LATE, WAITS_FOR = (0, 0, 0, 1, 2, 3), (0, 0, 0, 0, 1, 1, 1, 2, 3, 5)
PAUSES, BESIDE, AFTER, LEFT, HANDS = (1.2, 15), (0.8, 7), (5, 20), 2, (2, 5)


def steps_of(session: Session) -> list[Step]:
    units = session.units
    acts = [number for number, unit in enumerate(units) if unit.reply.action]
    return [
        Step(units[act], tuple((number - act, thing) for number in range(act + 1, following + 1) for thing in (units[number].result, units[number].screen) if thing), following - act)
        for act, following in zip(acts, [*acts[1:], len(units) - 1])
    ]


def slower(step: Step, rng: random.Random) -> Step:
    """The same step, but the result takes longer, and so does a picture that came with it."""
    came = [at for at, thing in step.comes if isinstance(thing, Result)]
    late = rng.choice(LATE) if came else 0
    later = late + (rng.choice(WAITS_FOR) if any(at in came and isinstance(thing, str) for at, thing in step.comes) else 0)
    return replace(step, comes=tuple((at + (late if isinstance(thing, Result) else later), thing) for at, thing in step.comes), length=step.length + later)


def laid_out(steps: list[Step], at: int) -> tuple[dict[int, dict], int]:
    """The fields of the units if the first action goes out in unit `at`, and the unit in which the last step is over."""
    units: dict[int, dict] = defaultdict(dict)
    for step in steps:
        units[at] |= {"reply": step.unit.reply, "info": step.unit.info, "learn": step.unit.learn}
        for after, thing in step.comes:
            units[at + after]["result" if isinstance(thing, Result) else "screen"] = thing
        at += step.length
    return units, at


def start_after(words: list[dict], key: float, earliest: float, latest: float, rng: random.Random) -> float:
    """When a clip starts so that its first word comes between these two times, and the word that counts, at `key`, does not end at the edge of a unit."""
    while True:
        wait = rng.uniform(earliest, latest) - words[0]["t"]
        if PHASE[0] <= (wait + key) % 1 <= PHASE[1]:
            return round(wait, 3)


def end_of(words: list[dict], text: str) -> float:
    """When this beginning of the sentence has been said."""
    said = ""
    for word in words:
        said += plain(word["text"])
        if len(said) >= len(plain(text)):
            return word["end"]
    return words[-1]["end"]


def interrupted(session: Session, order: dict, clips: dict[str, list[dict]], over: float, rng: random.Random) -> tuple[list[StoredUnit], list[tuple[str, float]], dict] | None:
    """The new units, when each clip starts, and what was said when. `over` is when the clip with the request ends."""
    first, steps = next(number for number, unit in enumerate(session.units) if unit.reply.action), [slower(step, rng) for step in steps_of(session)]
    begins, part = [*accumulate((step.length for step in steps), initial=first)][:-1], order["said"][0]
    words, stops = clips[part["clip"]], part["kind"] == "stop"
    key = end_of(words, part.get("clear") or part.get("settles") or part["text"])
    sounds, left = end_of(words, part["sounds"]) if "sounds" in part else key, begins[-1 - LEFT]
    for _ in range(200):
        wait = start_after(words, key, over + words[0]["t"], left, rng)
        if first < int(wait + words[0]["t"]) and int(wait + words[-1]["end"]) < left and int(wait + sounds) == int(wait + key):
            break
    else:
        return None
    starts, note, clear, unsure = [(part["clip"], wait)], {"kind": order["kind"]}, int(wait + key), range(0)
    if not stops:
        units, end = laid_out(steps, first)
    else:
        last = max(number for number, act in enumerate(begins) if act < clear)
        came, shown = (max((begins[last] + at for at, thing in steps[last].comes if isinstance(thing, kind)), default=0) for kind in (Result, str))
        opened, stopped = came > clear, steps[: last + 1]
        skipped = opened and not isinstance(steps[last].unit.reply.action, TypeText) and rng.random() < 0.5
        if skipped:
            came, shown = rng.randint(clear + 1, came), 0
            stopped[last] = replace(steps[last], comes=((came - begins[last], Result("skipped", "cancelled")),))
        units, _ = laid_out(stopped, first)
        if opened:
            units[clear]["reply"] = Reply("", Status("interrupt"))
        rest, shown, alone = steps[last if skipped else last + 1 :], max(clear, came, shown), []
        if len(order["said"]) == (1 if order["kind"] == "stop" else 2) and not re.search(r"[,.，。] *\S", part["text"]) and rng.random() < BY_HAND:
            for step in rest[: rng.randint(1, min(3, len(rest) - 2))]:
                shown += rng.randint(*HANDS)
                alone.append(shown)
                if step.has(str):
                    units[shown]["screen"] = next(thing for _, thing in reversed(step.comes) if isinstance(thing, str))
        note |= {"stops": clear, "open": opened, "skipped": skipped, "by hand": alone}
        silent, unsure = wait + words[-1]["end"], range(int(wait + words[0]["t"]), clear)
        for part in order["said"][1:]:
            words = clips[part["clip"]]
            wide = BESIDE if len(order["said"]) == 3 or part["kind"] == "muse" else PAUSES
            while True:
                wait = start_after(words, words[-1]["end"], silent + wide[0], silent + wide[1], rng)
                if part["kind"] == "muse" or int(wait + words[-1]["end"]) >= shown:
                    break
                wide = wide[0], wide[1] + 1
            starts.append((part["clip"], wait))
            silent = wait + words[-1]["end"]
        if order["kind"] == "go on":
            note["goes on"] = int(silent)
            later, end = laid_out(rest[len(alone) :], int(silent))
            for number, fields in later.items():
                units[number] |= fields
        else:
            end = max(int(silent + rng.uniform(*AFTER) / (2 if len(order["said"]) > 1 else 1)), shown + 2)
    units[0]["screen"] = session.units[0].screen
    made = [StoredUnit(**fields | {"learn": fields.get("learn", True) and not ("reply" in fields and number in unsure)}) for number in range(end + 1) for fields in [units.get(number, {})]]
    note["said"] = [
        {"kind": part["kind"], "text": part["text"], "starts": round(wait + clips[part["clip"]][0]["t"], 3), "ends": round(wait + clips[part["clip"]][-1]["end"], 3)}
        | ({"clear": round(wait + key, 3)} if part["kind"] == "stop" else {})
        for part, (_, wait) in zip(order["said"], starts)
    ]
    return made, starts, note


def build(session: Session, order: dict, request: tuple[dict, Path], spoken: dict[str, tuple[dict, Path]], folder: Path, out: Path, codec: Codec, seed: int) -> Session | None:
    rng, (clip, sound) = random.Random(f"{seed}/{session.id}"), request
    begins = session.info["words"][0]["t"] - next(word["t"] for word in clip["words"] if word["role"] != "other")
    made = interrupted(session, order, {name: said["words"] for name, (said, _) in spoken.items()}, begins + clip["seconds"], rng)
    if not made:
        return None
    units, starts, note = made
    name = f"{session.id}-midway"
    (out / "audio" / f"{name}.wav").write_bytes(recording([(sound, begins), *((spoken[at][1], wait) for at, wait in starts)], len(units), rng.getrandbits(32)))
    voices = {tuple(sorted(source.items())): Source(**source) for at, _ in starts for source in spoken[at][0]["sources"]}
    words = session.info["words"] + [
        {"t": round(word["t"] + wait, 3), "end": round(word["end"] + wait, 3), "text": word["text"]} for at, wait in starts for word in spoken[at][0]["words"]
    ]
    asks = {"text": session.info["request"], "starts": session.info["words"][0]["t"], "ends": session.info["words"][-1]["end"]}
    requests = [asks, *({key: part[key] for key in asks} for part in note["said"] if part["kind"] == "go on")]
    changed = replace(
        session, id=name, audio=f"audio/{name}.wav", units=tuple(units), sources=tuple(dict.fromkeys([*session.sources, *voices.values(), WRITER])),
        info=session.info | {"requests": requests, "words": words, "midway": note},
    )
    sizes = {}
    for screen in {unit.screen for unit in units if unit.screen}:
        with Image.open(folder / screen) as picture:
            sizes[Path(screen).stem] = picture.size
    taken = positions(changed, out, sizes, codec)
    if taken + THOUGHT * sum(unit.reply.action is not None for unit in units) > codec.settings.context:
        return None
    return replace(changed, info=changed.info | {"positions": taken})


def write(sessions: Path, speech: list[Path], planned: Path, said: list[Path], out: Path, name: str, codec: Codec, seed: int, jobs: int) -> Counter:
    """Writes the planned sessions whose sentences were all spoken. `out` needs the folder with the screens of the old list."""
    orders, clips, spoken, counts, asked = {row["id"]: row for row in listed(planned)}, clips_of(speech), clips_of(said), Counter(), []
    (out / "audio").mkdir(parents=True, exist_ok=True)
    for session in read(sessions):
        if order := orders.get(session.id):
            parts = {part["clip"]: spoken[part["clip"]][0] for part in order["said"] if spoken[part["clip"]]}
            if len(parts) == len(order["said"]):
                asked.append((session, order, spoken_with(session, clips[session.id]), parts, sessions.parent, out, codec, seed))
            else:
                counts["left out: a sentence was not spoken"] += 1
    with workers(jobs) as pool:
        made = [done.result() for done in [pool.submit(build, *one) for one in asked]]
    kept = sorted((session for session in made if session), key=lambda session: rank(session.id, seed))
    write_list(out / f"{name}.jsonl", kept)
    counts["left out: no room for it"] = len(made) - len(kept)
    return counts + Counter(f"{session.info['language']} {session.info['midway']['kind']}" for session in kept) + Counter(sessions=len(kept))
