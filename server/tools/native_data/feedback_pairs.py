"""Training-only contrasts after the same successful Settings sidebar click."""

import hashlib
import random
from collections import Counter
from dataclasses import replace

from .cues import navigation
from .episode import WAIT, dump, require
from .isolation import VOICES, Excluded
from .script import Line, Scenario, split_for_seed, texts

CASES = ("go", "late", "done", "resume", "stop", "takeover", "aside")
TACTICS = tuple("feedback_" + case for case in CASES)
PAIRS = (("go", "late"), ("go", "done"), ("go", "resume"), ("late", "stop"), ("late", "takeover"), ("go", "aside"))


def paired(seeds):
    groups = {case: set() for case in CASES}
    for seed in seeds:
        group, index = divmod(seed, len(CASES))
        groups[CASES[index]].add(group)
    return {f"{lang}/{a}+{b}": sum(g % 2 == parity for g in groups[a] & groups[b])
            for parity, lang in enumerate(("en", "zh")) for a, b in PAIRS}


def complete_groups(seeds, cases, name):
    groups = {seed // len(cases) for seed in seeds}
    require(len(set(seeds)) == len(seeds) == len(groups) * len(cases), f"incomplete {name} group")
    return {lang: sum(g % 2 == parity for g in groups) for parity, lang in enumerate(("en", "zh"))}


def check_prefix(history, decisions, step, target):
    history.update(step.audio.tobytes())
    history.update(dump((step.frame is not None, step.results)).encode())
    if step.frame is not None:
        history.update(step.frame.tobytes())
    require(decisions.setdefault(history.digest(), target) == target, "conflicting targets for identical visible history")
    history.update(dump(target).encode())


def check_recording(scene, steps, pivots, decisions):
    """Compare full visible prefixes before adding this step's target. Count blind sends, not command correctness."""
    history = hashlib.sha256()
    predicted = False
    sent = received = 0
    counts = Counter()
    for step, target in steps:
        check_prefix(history, decisions, step, target)
        if target != WAIT:
            counts["hit" if predicted else "missed_later" if sent else "missed_first"] += 1
            sent += 1
        elif predicted:
            counts["extra"] += 1
        predicted = any(line.endswith(": succeeded") for line in step.results)
        if predicted:
            if not received:
                require(pivots.setdefault(scene.sound_seed, step.results) == step.results, "different first result within feedback group")
            received += 1
    require(sent == received > 0 and not predicted, "missing feedback or terminal wait")
    return counts


def feedback_scene(seed, boundary, *, split="train"):
    require(split == "train", "feedback pairs are training only")
    if split_for_seed(seed) != split:
        raise Excluded("other split")
    group, index = divmod(seed, len(CASES))
    case = CASES[index]
    base = group * len(CASES)
    rng = random.Random(base)
    zh = group % 2 == 1
    lang = "zh" if zh else "en"
    voices = [v.id for v in VOICES if v.lang == lang and v.id not in boundary.voices]
    if not voices:
        raise Excluded("no training voice")
    voice = rng.choice(voices)
    speed = rng.choice((.9, 1., 1.1))
    profile = rng.choice(("clean", "laptop_quiet", "laptop_office", "cafe"))
    page, sub, name = rng.choice((("general", "about", "关于本机" if zh else "About"),
                                  ("general", "storage", "储存空间" if zh else "Storage"),
                                  ("notifications", "mail", "邮件" if zh else "Mail"),
                                  ("notifications", "chat", "聊天" if zh else "Chat")))
    section = ("通用" if page == "general" else "通知") if zh else page.title()
    request = (f"在设置侧栏选{section}，右边列表出来后再点{name}。" if zh else
               f"Select {section} in the settings sidebar. When the list appears on the right, click {name}.")
    only = (f"在设置侧栏选{section}就行，留在列表页，不用点里面的项目。" if zh else
            f"Just select {section} in the settings sidebar. Stay on the list without opening any items.")
    full = navigation(lang, page, sub, request)

    def at_list(obs):
        desktop = obs.state["os"]
        state = obs.state.get("settings", {})
        return (desktop["active"] == "settings" and not desktop.get("blockers")
                and state.get("page") == page and not state.get("sub"))

    def sidebar(obs):
        return full.next_actions(obs) if obs.state.get("settings", {}).get("page") == "sound" else []

    parent = replace(full, id=f"feedback_list_{page}_{lang}", utterance=only, done=at_list, next_actions=sidebar)
    lines, grants = {}, {}

    def say(key, text, goal=None):
        lines[key] = Line(text, voice, speed)
        if goal:
            grants[key] = goal

    if case == "done":
        say("request", only, parent)
    elif case == "resume":
        say("request", f"我打算看{section}里的{name}，但先别进去。" if zh else
            f"I want to see {name} under {section}, but don't go in yet.")
        say("stage", f"现在先选侧栏的{section}，等我同意再往下点。" if zh else
            f"Select {section} in the sidebar now, then wait for my permission.", full)
        say("resume", f"可以了，点开{name}吧。" if zh else f"You can click {name} now.", full)
    else:
        say("request", request, full)
        if case == "aside":
            say("aside", "我刚才在给家里人讲这台电脑的用法，他们还在旁边记笔记呢。" if zh else
                "I've been showing my family how to use this computer and they're sitting here taking notes.")
        if case in ("stop", "takeover"):
            say("stop", "停，别点了！" if zh else "Stop clicking!")
            if case == "stop":
                say("change", "看到列表就够了，后面的我不看了。" if zh else
                    "The list is enough. I don't need to see anything else.", parent)
            else:
                say("takeover", f"我自己来点{name}，鼠标交给我。" if zh else
                    f"I'll click {name} myself. Let me take the mouse.", full)

    tasks = {goal.id: goal for goal in grants.values()}
    gap = rng.randint(7, 12) if case in ("late", "stop", "takeover") else 1
    scene = Scenario(next(iter(tasks.values())), seed, TACTICS[index], lines, profile,
                     members=tuple(tasks), grants=grants, pair_seed=base, frame_gap=gap)
    for task in tasks.values():
        boundary.page(task.id, task.app.page)
    boundary.voice(voice)
    for text in sorted(texts(scene)):
        boundary.text(text)
    return scene
