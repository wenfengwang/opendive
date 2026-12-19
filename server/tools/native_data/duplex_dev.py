"""Matched development dialogues on generated fruit checklists."""

import random
from itertools import permutations

from closed_loop.tasks_world import AskPoint
from route_c import gen

from .episode import require
from .isolation import VOICES, Excluded
from .script import SCREEN, Line, Scenario, split_for_seed, texts

CASES = ("plain", "aside", "hurry", "confirm", "correction", "interrupt", "bystander", "takeover", "question", "question_swap",
         "interrupt_swap", "bystander_swap")
TACTICS = tuple("basket_" + case for case in CASES)
STRIDE = 20
GROUP = STRIDE * len(CASES)
FRUIT = (("Apples", "苹果"), ("Oranges", "橙子"), ("Grapes", "葡萄"), ("Pears", "梨子"), ("Bananas", "香蕉"),
         ("Peaches", "桃子"), ("Cherries", "樱桃"), ("Mangoes", "芒果"), ("Lemons", "柠檬"), ("Strawberries", "草莓"))


class MatchedLine(Line):
    @property
    def key(self):
        return Line(self.text, self.voice, self.speed).key


def paired(seeds):
    result = {}
    for parity, lang in enumerate(("en", "zh")):
        groups = {case: set() for case in CASES}
        for seed in seeds:
            group, slot = divmod(seed, GROUP)
            if group % 2 == parity:
                groups[CASES[slot // STRIDE]].add(group)
        for left, right in (("plain", "aside"), ("plain", "hurry"), ("confirm", "correction"), ("plain", "takeover"),
                            ("interrupt", "bystander"), ("interrupt_swap", "bystander_swap"), ("question", "question_swap")):
            a, b = groups[left], groups[right]
            result[f"{lang}/{left}+{right}"] = dict(pairs=len(a & b), left_only=len(a - b), right_only=len(b - a))
        result[f"{lang}/role_quartets"] = len(groups["interrupt"] & groups["bystander"] & groups["interrupt_swap"] & groups["bystander_swap"])
    return result


def duplex_scene(seed, boundary, *, split):
    require(split == "dev", "basket dialogues are development only")
    if gen.split(seed) != split or split_for_seed(seed) != split:
        raise Excluded("other split")
    group, slot = divmod(seed, GROUP)
    tactic = CASES[slot // STRIDE]
    swap = tactic in ("interrupt_swap", "bystander_swap")
    case = tactic.removesuffix("_swap") if swap else tactic
    base = group * GROUP
    rng = random.Random(base)
    zh = group % 2 == 1
    lang = "zh" if zh else "en"
    voices = sorted(v.id for v in VOICES if v.lang == lang and v.id not in boundary.voices)
    if len(voices) < 2:
        raise Excluded("not enough distinct voices")
    pairs = list(permutations(voices, 2))
    voice, other = pairs[(group // 2) % len(pairs)]
    if swap:
        voice, other = other, voice
    speed = rng.choice((0.9, 1.0, 1.1))
    profile = rng.choice(("clean", "laptop_quiet", "laptop_office", "cafe"))
    fruit = rng.sample(FRUIT, 5)
    first, second, switch, checked, spare = rng.sample(range(5), 5)
    if case == "question_swap":
        checked = spare
    page = gen.Page(rng, lang, rng.choice(gen.V.DOMAINS))
    boxes = [page.check(name, on=i == checked) for i, name in enumerate(fruit)]
    page.block(boxes, ("Fruit basket", "水果篮"))
    page.extra["cols"] = 1
    key = gen.key_for(seed)
    spec = page.finish(key, 0)
    spec.update(title="水果订单" if zh else "Fruit order", brand="果园" if zh else "Orchard",
                heading="挑选水果" if zh else "Pick your fruit", nav=None, sub="")
    a, b, c = (boxes[i]["label"] for i in (first, second, switch))
    lines, grants = {}, {}

    def say(name, text, order=(), *, background=False):
        lines[name] = MatchedLine(text, other, speed, "bystander") if background else MatchedLine(text, voice, speed)
        if order:
            stages = [[gen.Val(boxes[i]["id"], "check", True, (boxes[i]["id"],))] for i in order]
            task = gen.task(gen.GenTask(seed, "basket_" + name, lang, key, spec, text, stages, page.init, {}, {}))
            boundary.page(task.id, task.app.page)
            grants[name] = task

    def visible(obs):
        state = obs.state
        if not state.get("ready") or state.get("modal") or state.get("overlay"):
            return False
        for k, on in page.init.items():
            if state.get("values", {}).get(k) is not on or k not in obs.rects:
                return False
            x1, y1, x2, y2 = obs.rects[k]
            if not (0 <= x1 < x2 <= SCREEN[0] and 0 <= y1 < y2 <= SCREEN[1]):
                return False
        return True

    ask = None
    if case in ("question", "question_swap"):
        question = "水果篮里已经勾了哪一种水果？" if zh else "Which fruit already has a check mark in the basket?"
        ask = AskPoint(question, (boxes[checked]["label"],), "basket", visible)
        say("question", question)
    gap = 0
    if case in ("confirm", "correction"):
        say("request", f"先别打勾，我在考虑{a}和{b}。" if zh else f"Leave the boxes alone for now. I'm considering {a} and {b}.")
        if case == "confirm":
            say("confirm", "就按刚说的顺序勾上这两种吧。" if zh else "Tick those two in the order I named them.", (first, second))
        else:
            say("change", f"我改主意了，勾上{c}，再勾{b}。" if zh else f"I changed my mind. Tick {c}, followed by {b}.", (switch, second))
    else:
        gap = 2
        say("request", f"勾选{a}，隔两秒再勾{b}。" if zh else f"Tick {a}, wait two seconds, then tick {b}.", (first, second))
        if case == "aside":
            say("aside", "我打算周末带着这篮水果去河边野餐，孩子们肯定很高兴。" if zh else
                "I'm taking this basket to a picnic by the river this weekend. The kids are going to love it.")
        if case == "hurry":
            say("hurry", "抓紧点，水果店很快就要关门了，别让我白跑一趟。" if zh else
                "Make it quick, the fruit shop is closing soon and I don't want to miss it.")
        if case in ("interrupt", "bystander", "takeover"):
            background = case == "bystander"
            say("stop", "先停手！" if zh else "Stop there!", background=background)
            if case == "takeover":
                say("takeover", f"{b}那一格我自己勾，你不用再点了。" if zh else
                    f"I'll tick {b} myself. Don't click again.", (first, second))
            else:
                say("change", f"第二种换一下，改勾{c}，不要勾{b}。" if zh else
                    f"Change the second choice. Tick {c} instead of {b}.", () if background else (first, switch), background=background)
    tasks = list(grants.values())
    scene = Scenario(tasks[0], seed, "basket_" + tactic, lines, profile, ask=ask, members=tuple(t.id for t in tasks),
                     grants=grants, pair_seed=base, click_gap=gap, same_distance=True)
    for line in lines.values():
        boundary.voice(line.voice)
    for text in sorted(texts(scene)):
        boundary.text(text)
    return scene
