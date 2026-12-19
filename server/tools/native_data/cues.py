"""Matched training-only dialogues on read-only Settings navigation."""

import random

from closed_loop.tasks import Click, Task, WebApp
from closed_loop.tasks_world.core import PAGE, query

from .episode import require
from .isolation import VOICES, Excluded
from .script import Line, Scenario, split_for_seed

CASES = ("aside", "alternate", "plain", "hurry", "bystander", "confirm", "correct", "distractor", "resume", "takeover", "interrupt")
CUE_TACTICS = tuple("listen_" + case for case in CASES)


def navigation(lang, page, sub, name):
    parent = "settings.nav_" + page
    child = ("settings.go_notif_" if page == "notifications" else "settings.go_") + sub

    def done(obs):
        state = obs.state.get("settings", {})
        return obs.state["os"]["active"] == "settings" and state.get("page") == page and state.get("sub") == sub

    def step(obs):
        desktop = obs.state["os"]
        state = obs.state.get("settings")
        if desktop["active"] != "settings" or not state or desktop.get("blockers") or state.get("sub"):
            return []
        target = child if state["page"] == page else parent
        if target not in obs.rects or target in desktop.get("covered", ()):
            return []
        return [Click((target,))]

    app = WebApp(PAGE, query(lang, "settings", setpage="sound"))
    return Task(f"listen_{page}_{sub}_{lang}", "listen", lang, "world", name, app, done, step)


def cue_scene(seed, boundary, *, split="train"):
    require(split == "train", "listening cues are training only")
    if split_for_seed(seed) != split:
        raise Excluded("other split")
    pair, index = divmod(seed, len(CASES))
    case = CASES[index]
    rng = random.Random(pair)
    zh = pair % 2 == 1
    lang = "zh" if zh else "en"
    choices = [s.id for s in VOICES if s.lang == lang and s.id not in boundary.voices]
    if len(choices) < 2:
        raise Excluded("not enough distinct training voices")
    voice, other = rng.sample(choices, 2)
    speed = rng.choice((0.9, 1.0, 1.1))
    profile = rng.choice(("clean", "laptop_quiet", "laptop_office", "cafe"))
    general = rng.choice([("about", "关于本机" if zh else "About"), ("storage", "储存空间" if zh else "Storage")])
    notif = rng.choice([("mail", "邮件" if zh else "Mail"), ("chat", "聊天" if zh else "Chat")])
    pages = [navigation(lang, "general", general[0], f"通用里的{general[1]}" if zh else f"{general[1]} under General"),
             navigation(lang, "notifications", notif[0], f"{notif[1]}的通知设置" if zh else f"{notif[1]} under Notifications")]
    rng.shuffle(pages)
    primary, alternate = pages
    name, replacement = primary.utterance, alternate.utterance
    lines, grants = {}, {}

    def say(key, text, goal=None):
        if key == "background":
            lines[key] = Line(text, other, speed, "bystander")
        else:
            lines[key] = Line(text, voice, speed)
        if goal:
            grants[key] = goal

    aside = rng.choice(("我就是想看看这页长什么样，最近一直没用过。", "我这边在整理桌子呢，手里还拿着一大摞书。") if zh else
                       ("I'm just curious what that page looks like, it's been a while.", "I'm tidying up my desk and I've got a whole stack of books in my hands."))
    change = f"不对，改成{replacement}，现在打开吧。" if zh else f"Actually, open {replacement} instead, go ahead."
    if case in ("confirm", "correct", "distractor"):
        say("request", "等我确认再动手，我要看的是" if zh else "Wait for my confirmation. I'm thinking of")
        say("proposal", name + ("。" if zh else "."))
        say("consider", "嗯，让我再想一想。" if zh else "Hmm, let me think for a second.")
        if case == "distractor":
            say("background", change)
        if case == "correct":
            say("change", change, alternate)
        else:
            say("confirm", "没错，就是这个，现在打开吧。" if zh else "Yes, that's the one. Open it now.", primary)
        say("aside", aside)
    elif case in ("resume", "takeover", "interrupt"):
        say("request", f"我想看{name}，分两步来。" if zh else f"I'd like to see {name} in two steps.")
        say("stage", "先只点左边那一栏，等我说下一步。" if zh else "Just click the sidebar item first, then wait for me.", primary)
        if case == "takeover":
            say("takeover", "下一步我自己点，你别动鼠标。" if zh else "I'll do the next click myself. Leave the mouse to me.", primary)
        elif case == "interrupt":
            say("change", change, alternate)
        else:
            say("resume", "接着打开刚才说的那一页吧。" if zh else "Go on and open that page now.", primary)
    else:
        say("request", rng.choice(("麻烦你帮我打开", "在系统设置里，我想请你帮我打开") if zh else
                                  ("Please open", "In system settings, could you please open")))
        goal = alternate if case == "alternate" else primary
        say("destination", goal.utterance + ("。" if zh else "."), goal)
        if case == "hurry":
            say("hurry", "麻烦快一点，我还得赶去下一场会呢。" if zh else "Please hurry, I need to get to my next meeting soon.")
        elif case == "bystander":
            say("background", change)
        elif case != "plain":
            say("aside", aside)

    tasks = {task.id: task for task in grants.values()}
    for task in tasks.values():
        boundary.page(task.id, task.app.page)
        boundary.text(task.utterance)
    for line in lines.values():
        boundary.voice(line.voice)
        boundary.text(line.text)
    user = [line.text for line in lines.values() if line.speaker == "user"]
    for i in range(len(user)):
        for j in range(i + 2, len(user) + 1):
            boundary.text(" ".join(user[i:j]))
    return Scenario(next(iter(tasks.values())), seed, CUE_TACTICS[index], lines, profile,
                    members=tuple(tasks), grants=grants, pair_seed=pair)
