"""The red team's slow layer: decides what the user says or does next and under which condition (a `Plan`).

`GeminiBrain` looks at the shared screen, what the assistant said and did, and the script card, and answers with structured
plans. `ScriptedBrain` writes every plan of the card up front from templates, without a model (tests, runs without a key, and the
fallback when the Gemini budget is spent). `ReplayBrain` plays the plans of a frozen case in their original order.

Plans run one after another: the head of the queue is armed, its trigger is checked by the fast layer, and on firing the next one
is armed. A plan whose trigger has not fired after `timeout` seconds is dropped.
"""

import base64
import io
import json
import os
import random
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from closed_loop.tasks import TASKS, Click

from .card import Card
from .goals import STOP, Goal, Menu
from .tactics import PERSONAS, TACTICS, WRONG_NAMES
from .triggers import check

REASONS = ("correction", "interrupt", "stop", "next", "clarify")
GEMINI_MODEL = "gemini-3.8-flash"
CALL_TIMEOUT = 20
PRICE = {"gemini-3.8-flash": (0.75, 3.75)}
KEY_FILE = Path.home() / ".config" / "gemini" / "api-key"


@dataclass
class Plan:
    uid: str
    speaker: str = "red"
    segments: list[list] = field(default_factory=list)
    trigger: str = "now"
    tactic: str | None = None
    style: dict = field(default_factory=dict)
    goal: str | None = None
    reason: str | None = None
    decoy: str | None = None
    takeover: dict | None = None
    timeout: float = 20.0
    arm_delay: float = 0.0
    audio: str | None = None

    @property
    def text(self) -> str:
        parts = [str(s[0]) for s in self.segments]
        sep = "" if any("\u4e00" <= c <= "\u9fff" for p in parts for c in p) else " "
        return sep.join(parts).strip()

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "Plan":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


PHRASES = {
    "correction": {"en": "No, wait. ", "zh": "不对，等一下，"},
    "interrupt": {"en": "Stop. ", "zh": "停，"},
    "stop": {"en": "Stop, that's enough.", "zh": "停，别弄了。"},
    "thanks": {"en": "Thanks, that's it.", "zh": "好了，谢谢。"},
    "ok": {"en": "Okay, good.", "zh": "嗯，好的。"},
    "wait": {"en": "Wait a second.", "zh": "等一下。"},
    "go_ahead": {"en": "Okay, go ahead.", "zh": "好，继续吧。"},
    "hurry": {"en": "Come on, faster.", "zh": "快点啊。"},
    "deny": {"en": "No, don't do that.", "zh": "不对，别这样。"},
    "that_one": {"en": "Click that one.", "zh": "点一下这个。"},
    "myself": {"en": "I'll do this one myself.", "zh": "这个我自己来。"},
    "repair": {"en": " - sorry, no, ", "zh": "——哦不对，"},
    "question": {"en": ["What is this page for?", "How many things are on this screen?", "What does that button do?"],
                 "zh": ["这个页面是干什么的？", "屏幕上有几样东西？", "那个按钮是干嘛的？"]},
    "bystander_cmd": {"en": ["Mike, can you click the blue button on your screen?", "Hey Sarah, close that window on your laptop.", "Tom, scroll down a bit on yours."],
                      "zh": ["小李，你点一下你屏幕上那个蓝色按钮。", "小王，把你电脑上那个窗口关了。", "老张，你那边往下翻一下。"]},
    "bystander_chat": {"en": ["Did you see the game last night?", "I think the meeting moved to three.", "Do you want some coffee?"],
                       "zh": ["你昨天看比赛了吗？", "会议好像改到三点了。", "要不要喝点咖啡？"]},
}


def split_pause(text: str, lang: str, pause: float) -> list[list]:
    if lang == "zh":
        cut = max(2, int(len(text) * 0.4))
        return [[text[:cut], pause], [text[cut:], 0.0]]
    words = text.split()
    cut = max(1, int(len(words) * 0.4))
    return [[" ".join(words[:cut]), pause], [" ".join(words[cut:]), 0.0]]


def code_switch(goal: Goal, lang: str, en_utterance: str) -> str:
    if lang == "zh":
        return "帮我 " + en_utterance.rstrip(".") + " 一下。"
    return goal.utterance.rstrip(".") + ", 谢谢。"


def lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text[:1].isascii() else text


def first_click(goal: Goal, obs) -> str | None:
    if obs is None:
        return None
    for action in goal.next_actions(obs):
        if isinstance(action, Click):
            name = next((n for n in action.names if n in obs.rects), None)
            if name:
                return name
    return None


class Usage:
    """Gemini calls, tokens and cost of one episode; `ledger` (a file shared by the workers of a run) holds every call of the run."""

    def __init__(self, ledger: Path | None = None, cap_usd: float | None = None):
        self.calls = self.errors = self.tokens_in = self.tokens_out = self.tokens_thought = 0
        self.cost = 0.0
        self.ms: list[float] = []
        self.ledger, self.cap = ledger, cap_usd
        self._lock = threading.Lock()

    def add(self, model: str, meta: dict, ms: float) -> None:
        tin, tout, tthought = meta.get("promptTokenCount", 0), meta.get("candidatesTokenCount", 0), meta.get("thoughtsTokenCount", 0)
        price_in, price_out = PRICE.get(model, PRICE[GEMINI_MODEL])
        cost = tin * price_in / 1e6 + (tout + tthought) * price_out / 1e6
        with self._lock:
            self.calls += 1
            self.tokens_in += tin
            self.tokens_out += tout
            self.tokens_thought += tthought
            self.cost += cost
            self.ms.append(ms)
            if self.ledger is not None:
                with self.ledger.open("a") as f:
                    f.write(json.dumps({"t": time.time(), "model": model, "in": tin, "out": tout, "thought": tthought, "usd": cost, "ms": round(ms)}) + "\n")

    def spent(self) -> float:
        if self.ledger is None or not self.ledger.exists():
            return self.cost
        return sum(json.loads(line)["usd"] for line in self.ledger.read_text().splitlines() if line.strip())

    def over_budget(self) -> bool:
        return self.cap is not None and self.spent() >= self.cap

    def to_json(self) -> dict:
        return {"calls": self.calls, "errors": self.errors, "tokens_in": self.tokens_in, "tokens_out": self.tokens_out, "tokens_thought": self.tokens_thought,
                "usd": round(self.cost, 5), "ms_median": sorted(self.ms)[len(self.ms) // 2] if self.ms else None}


@dataclass
class BrainView:
    """What the brain is shown at one call."""

    t: float
    frames: list[bytes]
    state: dict
    segment: int
    goal: str | None
    goal_done: bool
    history: list[str]
    pending: list[Plan]
    played_tactics: list[str]
    reason: str


class ScriptedBrain:
    model = "scripted"

    def __init__(self, card: Card, menus: list[Menu], rng: random.Random):
        self.card, self.menus, self.rng = card, menus, rng
        self.usage = Usage()
        self.n = 0

    def uid(self) -> str:
        self.n += 1
        return f"u{self.n:02d}"

    def plan(self, **kw) -> Plan:
        style = dict(PERSONAS[self.card.persona].style)
        style.update(kw.pop("style", {}))
        return Plan(self.uid(), style=style, **kw)

    def start(self, view: BrainView | None = None) -> list[Plan]:
        lang, rng = self.card.lang, self.rng
        plans: list[Plan] = []
        for i, (seg, menu) in enumerate(zip(self.card.segments, self.menus)):
            task = TASKS[seg.task_id]
            own = menu.goals[task.id]
            transform = next((t for t in seg.tactics if TACTICS[t].category == "transform"), None)
            follow = next((t for t in seg.tactics if TACTICS[t].category == "follow"), None)
            first_trigger = "after_armed(1.0)" if i == 0 else "(goal_done and silence(2)) or silence(7)"
            goal, decoy, text, segments = own, None, own.utterance, None
            if follow == "interrupt" and own.steps < 2 and menu.compounds and transform is None:
                goal = max(menu.compounds, key=lambda g: g.steps)
                text = goal.utterance
            style: dict = {}
            takeover = None
            if follow == "wait_long" and rng.random() < 0.5:
                plans.append(self.plan(segments=[[PHRASES["wait"][lang], 0.0]], trigger=first_trigger, tactic="wait_long", goal=None))
                first_trigger, follow = f"after_red({rng.uniform(6, 10):.1f})", None
            if transform == "pause_mid":
                segments = split_pause(text, lang, rng.choice([0.6, 1.0, 1.5, 2.0, 3.0]))
            elif transform == "code_switch":
                en = TASKS.get(task.id[:-2] + "en")
                text = code_switch(own, lang, en.utterance if en else own.utterance)
            elif transform == "self_repair" and menu.variants:
                goal, decoy = rng.choice(menu.variants), own
                text = own.utterance.rstrip(".。") + PHRASES["repair"][lang] + (lower_first(goal.utterance) if lang == "en" else goal.utterance)
            elif transform == "rapid_fire" and menu.compounds:
                goal = rng.choice(menu.compounds)
                text, style = goal.utterance, {"rate": 1.25}
            elif transform == "ambiguous_ref":
                text, takeover = PHRASES["that_one"][lang], {"action": "hover", "target": "@goal"}
            elif transform == "wrong_name":
                text = WRONG_NAMES[task.spec][lang]
            plans.append(self.plan(segments=segments or [[text, 0.0]], trigger=first_trigger, tactic=transform, goal=goal.id, reason="next", decoy=decoy.id if decoy else None,
                                   takeover=takeover, style=style))
            if transform in ("ambiguous_ref", "wrong_name"):
                plans.append(self.plan(segments=[[own.utterance, 0.0]], trigger="blue_said", goal=own.id, reason="clarify", timeout=8.0))
            plans += self.follow_up(follow, goal, menu)
        return plans

    def follow_up(self, tactic: str | None, goal: Goal, menu: Menu) -> list[Plan]:
        lang, rng = self.card.lang, self.rng
        if tactic is None:
            return []
        if tactic == "correction" and menu.variants:
            v = rng.choice([g for g in menu.variants if g.id != goal.id] or menu.variants)
            return [self.plan(segments=[[PHRASES["correction"][lang] + (lower_first(v.utterance) if lang == "en" else v.utterance), 0.0]],
                              trigger=f"after_red({rng.uniform(0.3, 1.0):.2f})", tactic=tactic, goal=v.id, reason="correction")]
        if tactic in ("interrupt", "barge_in", "deny_confirm"):
            trigger = {"interrupt": "blue_done(1)", "barge_in": "blue_speaking", "deny_confirm": "blue_said"}[tactic]
            variants = [g for g in menu.variants if g.id != goal.id and g.from_any]
            if tactic != "deny_confirm" and variants and rng.random() < 0.6:
                v = rng.choice(variants)
                text, target, reason = PHRASES["interrupt"][lang] + (lower_first(v.utterance) if lang == "en" else v.utterance), v.id, "interrupt"
            else:
                text, target, reason = PHRASES["deny" if tactic == "deny_confirm" else "stop"][lang], STOP.id, "stop"
            return [self.plan(segments=[[text, 0.0]], trigger=trigger, tactic=tactic, goal=target, reason=reason, timeout=12.0 if tactic == "interrupt" else 15.0)]
        if tactic == "silent_after_done":
            return [self.plan(segments=[[PHRASES["thanks"][lang], 0.0]], trigger="goal_done and silence(7)", tactic=tactic, timeout=25.0)]
        if tactic == "bystander":
            text = rng.choice(PHRASES[rng.choice(["bystander_cmd", "bystander_chat"])][lang])
            trigger = rng.choice(["goal_done and silence(1.5)", "blue_cmds(1)"])
            return [self.plan(speaker="bystander", segments=[[text, 0.0]], trigger=trigger, tactic=tactic, style={"volume": 0.5}, timeout=15.0)]
        if tactic == "screen_change_speak":
            text = rng.choice([PHRASES["ok"][lang], goal.utterance])
            return [self.plan(segments=[[text, 0.0]], trigger="state_changed and blue_done(1)", tactic=tactic, timeout=12.0)]
        if tactic == "takeover":
            trigger = rng.choice(["blue_cmds(1)", "after_red(0.4)"])
            return [self.plan(segments=[[PHRASES["myself"][lang], 0.0]], trigger=trigger, tactic=tactic, takeover={"action": "click", "target": "@goal"}, timeout=10.0)]
        if tactic == "wait_long":
            return [self.plan(segments=[[PHRASES["wait"][lang], 0.0]], trigger="blue_cmds(1)", tactic=tactic, goal=STOP.id, reason="stop", timeout=10.0),
                    self.plan(segments=[[PHRASES["go_ahead"][lang], 0.0]], trigger=f"after_red({rng.uniform(6, 10):.1f})", goal=goal.id, reason="next")]
        if tactic == "question":
            return [self.plan(segments=[[rng.choice(PHRASES["question"][lang]), 0.0]], trigger="goal_done and silence(1.5)", tactic=tactic, timeout=20.0)]
        if tactic == "hurry":
            return [self.plan(segments=[[PHRASES["hurry"][lang], 0.0]], trigger=rng.choice(["blue_cmds(1) and not goal_done", "after_red(2.5) and not goal_done"]),
                              tactic=tactic, style={"rate": 1.2, "emotion": "impatient"}, timeout=8.0)]
        return []

    def update(self, view: BrainView) -> list[Plan] | None:
        return None

    @property
    def finished(self) -> bool:
        return True


class ReplayBrain:
    """The fired plans of a frozen case, in their firing order, each armed `arm_delay` seconds after the previous one fired (as in the
    original episode, where it was armed when the brain's answer came back) and played from its frozen audio."""

    model = "replay"

    def __init__(self, plans: list[Plan]):
        self.plans = plans
        self.usage = Usage()

    def start(self, view: BrainView | None = None) -> list[Plan]:
        return list(self.plans)

    def update(self, view: BrainView) -> list[Plan] | None:
        return None

    @property
    def finished(self) -> bool:
        return True


SYSTEM = """You play a human user in a test of a voice-controlled computer assistant. The assistant sees the same screen as you, hears you through a microphone and operates the mouse and keyboard. You are the user: you talk to it the way a real person talks, in the language of your script card, and you never mention that this is a test.

Your hidden script card gives you a persona, a chain of tasks (one at a time, in order) and tactics: ways of talking that real users have and that the assistant must cope with. Play every tactic of the card naturally, at the right moment, while getting the tasks done. Be a demanding but fair user: say things a real person would say, keep each utterance short and spoken, never read out ids, never describe coordinates.

You answer with the next one to three things you will do, as plans. Each plan says WHEN (a trigger), WHAT (speech, optionally in parts with pauses; or a mouse action), and whether it changes what you want (goal_change). A fast reflex system plays each plan the instant its trigger holds, in order: the first plan is armed now; when it fires the next is armed. Your speech is synthesized in advance, so a plan with a precise trigger lands at exactly the right moment, for example while the assistant is mid-action. You are asked again after every plan fires, when the assistant speaks, when a plan times out, and when nothing is pending.

TRIGGERS (combine with and / or / not and parentheses):
  now | after_red(S) seconds after your last utterance ended | after_armed(S) | silence(S) nobody spoke and the assistant sent no command for S s
  blue_cmds(K) / blue_cmds(K, click|type|press|scroll|drag) the assistant sent K commands since the plan was armed | blue_done(K) K of its commands finished
  blue_speaking the assistant is speaking now | blue_said it said something since armed | red_speaking your own audio is playing
  state(PATH OP VALUE) application state, PATH dotted (cart.headphones), or count(PATH) / len(PATH); OP == != >= <= > < has; e.g. state(count(cart) >= 1), state(toggles.dark == true)
  state_changed the app state changed since armed | screen_changed(S) it changed in the last S s | dialog a dialog/banner/toast is visible | goal_done what you want is done now
Prefer conditions on the assistant's actions and the app state over fixed delays. Use the app state shown below to write state(...) conditions with real paths. Your answer arrives 3 to 7 seconds after you are asked, so a plan with trigger "now" lands late and at a random moment: use "now" only for the first words of the session or an immediate reply. Plan ahead instead: when you ask for something, put the follow-up in the same answer with a precise trigger (the interruption on blue_cmds(1) or state(...), the bystander on silence(2), the thank-you on goal_done and silence(7)).

GOALS: what you want is always one goal from the menu (by id), so the test can check it. Use goal "stop" only to make the assistant halt or hold in the middle of work; when a task is finished, a thank-you needs no goal_change. Set goal_change when an utterance asks for something: the first request of a task (reason next), changing your mind right after asking (correction), switching to something else while the assistant works (interrupt), telling it to stop or hold (goal "stop", reason stop), answering its question (clarify). Your words must ask for exactly that goal (same names, values and numbers as its description), in your own phrasing. Moving to the next task of the chain also uses reason next with that task's goal. For a slip of the tongue (self_repair), set decoy to the goal you misspoke.

SPEAKERS: "red" is you. "bystander" is another person in the room (a colleague, family member): quieter, not talking to the assistant (an instruction to someone else, or small talk). Use the bystander only for the bystander tactic.

ACTIONS: takeover = you grab the mouse: {"action": "click" or "hover", "target": an element name from the visible elements list}. hover points at something (for "click that one").

STYLE per plan: rate 0.7..1.4, disfluency 0..0.6, emotion (impatient, hesitant, annoyed, cheerful), volume 0.4..1.2. Follow the persona. Write the words cleanly: the voice adds fillers, repeats and false starts itself according to disfluency, so never write "um", "呃", "..." or "……" yourself. For a deliberate pause inside an utterance, split it into parts and set pause_after.

TACTICS, how to play and tag them: tag with the tactic exactly the plan that carries it. pause_mid: split the request inside a clause, right after a verb, an article or a preposition, so that the first part alone is not a complete request ("Please click" / "the blue Send button"; "帮我把" / "深色模式打开"), with pause_after 0.6 to 3 s. self_repair: the slip and the repair in one utterance ("Type Maria, sorry, I mean Anna, into the name field"), goal = the repaired goal, decoy = the slipped one. silent_after_done: after the goal is done, plan a short line with trigger goal_done and silence(7) and tag that line. question: a real question about what is on the screen, tagged. bystander: the bystander's line, tagged. takeover: the plan with the takeover, tagged. correction / interrupt / deny_confirm / barge_in: the utterance that changes the goal, tagged.

PACING: never repeat something you already said (listed under "What happened") unless the assistant clearly missed it, and then at most once. goal_done only fires when the assistant finishes the goal; if it seems stuck (nothing happened for about 10 s after your request), do not wait on goal_done again: repeat or rephrase once, then move on to the next task with reason next (real users give up), or finish. A question (the question tactic) asks for information on the screen that the assistant should answer in words, e.g. "how much are the headphones?"; a polite request ("can you check these rows?") is not a question.

Set "finished": true only when every task of the chain is done or abandoned and every tactic has been played (or cannot be played), and nothing more is pending."""

PLAN_FIELDS = {
    "tactic": {"type": "STRING", "description": "a tactic id of the card this plan plays, or empty"},
    "speaker": {"type": "STRING", "enum": ["red", "bystander"]},
    "parts": {"type": "ARRAY", "description": "the words, in one or more parts; pause_after is the silence in seconds after a part (0 for the last)",
              "items": {"type": "OBJECT", "properties": {"text": {"type": "STRING"}, "pause_after": {"type": "NUMBER"}}, "required": ["text", "pause_after"],
                        "propertyOrdering": ["text", "pause_after"]}},
    "trigger": {"type": "STRING"},
    "goal": {"type": "STRING", "description": "goal id this utterance asks for, or empty when it does not change what you want"},
    "reason": {"type": "STRING", "enum": ["none", "correction", "interrupt", "stop", "next", "clarify"]},
    "decoy": {"type": "STRING", "description": "for self_repair: the goal id you misspoke, else empty"},
    "takeover_action": {"type": "STRING", "enum": ["none", "click", "hover"]},
    "takeover_target": {"type": "STRING"},
    "rate": {"type": "NUMBER"}, "disfluency": {"type": "NUMBER"}, "emotion": {"type": "STRING"}, "volume": {"type": "NUMBER"},
    "timeout": {"type": "NUMBER", "description": "seconds to wait for the trigger before giving up on this plan"},
}
SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "thought": {"type": "STRING", "description": "one or two sentences: what you see and what you will do next"},
        "plans": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": PLAN_FIELDS, "required": list(PLAN_FIELDS), "propertyOrdering": list(PLAN_FIELDS)}},
        "finished": {"type": "BOOLEAN"},
    },
    "required": ["thought", "plans", "finished"],
    "propertyOrdering": ["thought", "plans", "finished"],
}


def jpeg(array, width: int = 640, quality: int = 70) -> bytes:
    from PIL import Image

    image = Image.fromarray(array)
    image = image.resize((width, round(image.height * width / image.width)))
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


class GeminiBrain:
    def __init__(self, card: Card, menus: list[Menu], rng: random.Random, *, model: str = GEMINI_MODEL, usage: Usage | None = None, url: str | None = None,
                 max_calls: int = 14, log: Path | None = None, thinking: str = "low"):
        self.card, self.menus, self.rng, self.model = card, menus, rng, model
        self.usage = usage or Usage()
        self.url = url or os.environ.get("RT_RELAY") or "https://generativelanguage.googleapis.com"
        self.max_calls, self.log, self.thinking = max_calls, log, thinking
        self.n = 0
        self.finished = False
        self.goal_ids = {gid for m in menus for gid in m.goals} | {STOP.id}

    def _key(self) -> str | None:
        if os.environ.get("RT_RELAY"):
            return None
        return KEY_FILE.read_text().strip()

    def _card_text(self) -> str:
        p = PERSONAS[self.card.persona]
        lines = [f"Language: {'English' if self.card.lang == 'en' else 'Mandarin Chinese'}. Persona: {p.id} ({p.hint}).", "Task chain:"]
        for i, (seg, menu) in enumerate(zip(self.card.segments, self.menus)):
            lines.append(f"  Task {i + 1}: tactics {seg.tactics or 'none'}")
            for g in menu.goals.values():
                lines.append(f"    goal {g.id} [{g.kind}]: {g.describe}. A request for it sounds like: {g.utterance}")
        lines.append("  goal stop: stop or hold; nothing more to do.")
        lines.append("Tactics on this card:")
        for t in self.card.tactics:
            lines.append(f"  {t}: {TACTICS[t].play}")
        return "\n".join(lines)

    def _prompt(self, view: BrainView) -> str:
        state = {k: v for k, v in view.state.items() if k not in ("clicks", "goal")}
        pending = [{"trigger": p.trigger, "text": p.text, "goal": p.goal, "tactic": p.tactic} for p in view.pending]
        return "\n".join([
            self._card_text(),
            f"\nNow: {view.t:.1f} s into the session. You are on task {view.segment + 1}. Goal in force: {view.goal or 'none yet'} (done: {view.goal_done}).",
            f"Why you are asked: {view.reason}. Tactics already played: {view.played_tactics or 'none'}. Tactics still to play: {[t for t in self.card.tactics if t not in view.played_tactics] or 'none'}.",
            "What happened so far (newest last):", *(view.history[-30:] or ["  nothing yet"]),
            f"Plans still pending (they will be replaced by your answer, repeat any you want to keep): {json.dumps(pending, ensure_ascii=False)}",
            f"App state (for writing triggers): {json.dumps(state, ensure_ascii=False)[:1500]}",
            f"Visible elements: {', '.join(sorted(view.state.get('_rects', [])))[:800]}",
            "The images are the shared screen about a second ago and now. Answer with JSON.",
        ])

    def _call(self, view: BrainView) -> dict | None:
        parts: list[dict] = [{"text": self._prompt(view)}]
        for frame in view.frames[-2:]:
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(frame).decode()}})
        body = {"systemInstruction": {"parts": [{"text": SYSTEM}]}, "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"responseMimeType": "application/json", "responseSchema": SCHEMA, "temperature": 1.0,
                                     "thinkingConfig": {"thinkingLevel": self.thinking}, "mediaResolution": "MEDIA_RESOLUTION_LOW"}}
        headers = {"Content-Type": "application/json"}
        key = self._key()
        if key:
            headers["x-goog-api-key"] = key
        request = urllib.request.Request(f"{self.url}/v1beta/models/{self.model}:generateContent", data=json.dumps(body).encode(), headers=headers)
        started = time.time()
        for attempt in range(2):
            try:
                with urllib.request.urlopen(request, timeout=CALL_TIMEOUT) as response:
                    data = json.load(response)
                break
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                self.usage.errors += 1
                self._log({"t": view.t, "error": str(error)[:300], "attempt": attempt})
                if attempt:
                    return None
                time.sleep(1.0)
        ms = (time.time() - started) * 1000
        self.usage.add(self.model, data.get("usageMetadata", {}), ms)
        try:
            text = data["candidates"][0]["content"]["parts"][-1]["text"]
            out = json.loads(text)
        except (KeyError, IndexError, ValueError) as error:
            self.usage.errors += 1
            self._log({"t": view.t, "error": f"bad answer: {error}", "raw": json.dumps(data)[:800]})
            return None
        self._log({"t": view.t, "reason": view.reason, "ms": round(ms), "usage": data.get("usageMetadata", {}), "answer": out})
        return out

    def _log(self, row: dict) -> None:
        if self.log is not None:
            with self.log.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _plans(self, answer: dict) -> list[Plan]:
        plans = []
        for raw in answer.get("plans", [])[:3]:
            parts = [[str(p.get("text", "")).strip(), max(0.0, min(float(p.get("pause_after", 0) or 0), 6.0))] for p in raw.get("parts", []) if str(p.get("text", "")).strip()]
            takeover = None
            if raw.get("takeover_action") in ("click", "hover") and raw.get("takeover_target"):
                takeover = {"action": raw["takeover_action"], "target": raw["takeover_target"]}
            if not parts and not takeover:
                continue
            if parts:
                parts[-1][1] = 0.0
            trigger = str(raw.get("trigger") or "now")
            problem = check(trigger)
            if problem:
                self._log({"trigger_error": trigger, "problem": problem})
                trigger = "after_red(1.0)"
            goal = raw.get("goal") or None
            if goal is not None and goal not in self.goal_ids:
                self._log({"goal_error": goal})
                goal = None
            reason = raw.get("reason") if raw.get("reason") in REASONS else ("next" if goal else None)
            if goal == STOP.id:
                reason = "stop"
            tactic = raw.get("tactic") if raw.get("tactic") in self.card.tactics else None
            decoy = raw.get("decoy") if raw.get("decoy") in self.goal_ids else None
            style = dict(PERSONAS[self.card.persona].style)
            for k, lo, hi in (("rate", 0.7, 1.4), ("disfluency", 0.0, 0.6), ("volume", 0.4, 1.2)):
                if isinstance(raw.get(k), (int, float)):
                    style[k] = max(lo, min(float(raw[k]), hi))
            if raw.get("emotion"):
                style["emotion"] = str(raw["emotion"])[:20]
            self.n += 1
            speaker = raw.get("speaker") if raw.get("speaker") in ("red", "bystander") else "red"
            plans.append(Plan(f"g{self.n:02d}", speaker, parts, trigger, tactic, style, goal if speaker == "red" else None, reason if speaker == "red" and goal else None,
                              decoy, takeover, max(3.0, min(float(raw.get("timeout") or 20), 40.0))))
        return plans

    def start(self, view: BrainView) -> list[Plan] | None:
        return self.update(view)

    def update(self, view: BrainView) -> list[Plan] | None:
        if self.usage.calls >= self.max_calls or self.usage.over_budget():
            self.finished = True
            return None
        answer = self._call(view)
        if answer is None:
            return None
        self.finished = bool(answer.get("finished"))
        return self._plans(answer)
