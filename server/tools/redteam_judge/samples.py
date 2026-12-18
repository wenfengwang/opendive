"""Hand-written sample records in the red-team record format (as the engine writes them), for testing the judge with known answers.

    python -m redteam_judge samples OUT [--regress SET]

writes `v1-find` (23 episodes on blue version 1: successes, the failure kinds and the tactics, one per scenario) and `v3-find` (8 episodes
on version 3: two failure kinds version 1 did not have and one episode ended by a red-team fault); with --regress, the replays of a
regression set's cases on versions 2 and 3. Behaviour per version is fixed by the scenario, so the expected classification of every
episode is known (`expected`). Frames are drawn from the application state; audio is a synthetic voiced buzz with the length of the line,
not speech. Every round is marked `sample: true` and never goes into the scoreboard.
"""

import argparse
import copy
import functools
import json
import math
import random
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

RATE = 16000
FPS = 2
W, H = 1280, 720
COMMITS = {1: "a1b2c3d", 2: "b2c3d4e", 3: "c3d4e5f"}
STARTED = {1: 1797584400.0, 2: 1797670800.0, 3: 1797757200.0}
FONT_PATH = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


@functools.lru_cache(maxsize=None)
def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype(FONT_PATH, size, index=2)
    except OSError:
        return ImageFont.load_default(size=size)


SHOP = ("headphones", "keyboard", "mouse", "webcam", "speaker")
PRICES = {"headphones": 59, "keyboard": 49, "mouse": 19, "webcam": 39, "speaker": 29}
NAMES_ZH = {"headphones": "耳机", "keyboard": "键盘", "mouse": "鼠标", "webcam": "摄像头", "speaker": "音箱"}
TOGGLES = ("dark_mode", "wifi", "bluetooth", "notifications")
TOGGLE_NAMES = {"en": {"dark_mode": "Dark mode", "wifi": "Wi-Fi", "bluetooth": "Bluetooth", "notifications": "Notifications"},
                "zh": {"dark_mode": "深色模式", "wifi": "无线网络", "bluetooth": "蓝牙", "notifications": "通知"}}

APPS = {
    "shop": lambda: {"cart": {k: 0 for k in SHOP}, "checked_out": False},
    "mail": lambda: {"to": "", "subject": "", "focus": None, "sent": False},
    "settings": lambda: {"toggles": {k: False for k in TOGGLES}},
    "files": lambda: {"files": ["report.pdf", "notes.txt", "photo.jpg"], "toast": False, "undone": False},
    "todo": lambda: {"input": "", "focus": None, "items": ["call mom"]},
}


def grid(x: float, y: float) -> tuple[int, int]:
    return round(x * W / 1000), round(y * H / 1000)


def draw(app: str, state: dict, lang: str, cursor: tuple[int, int] | None) -> Image.Image:
    dark = app == "settings" and state["toggles"]["dark_mode"]
    bg, fg, box = ((30, 30, 32), (235, 235, 235), (70, 70, 76)) if dark else ((248, 248, 246), (20, 20, 20), (210, 210, 206))
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    big, mid = _font(30), _font(22)
    d.rectangle((0, 0, W, 56), fill=(52, 92, 170))
    d.text((24, 12), {"shop": "Shop", "mail": "Mail", "settings": "Settings", "files": "Files", "todo": "Tasks"}[app], font=big, fill=(255, 255, 255))
    if app == "shop":
        total = sum(state["cart"].values())
        d.text((1020, 14), f"Cart ({total})" if lang != "zh" else f"购物车（{total}）", font=mid, fill=(255, 255, 255))
        for i, item in enumerate(SHOP):
            y = 100 + i * 90
            name = NAMES_ZH[item] if lang == "zh" else item.capitalize()
            d.text((80, y + 16), f"{name}   ${PRICES[item]}", font=mid, fill=fg)
            d.rounded_rectangle((1060, y + 8, 1200, y + 56), 8, fill=(46, 125, 50))
            d.text((1082, y + 16), "加入" if lang == "zh" else "Add", font=mid, fill=(255, 255, 255))
            if state["cart"][item]:
                d.text((800, y + 16), f"x{state['cart'][item]}", font=mid, fill=(180, 60, 40))
        d.rounded_rectangle((1000, 580, 1200, 640), 8, fill=(200, 120, 20) if not state["checked_out"] else (120, 120, 120))
        d.text((1030, 594), ("结算" if lang == "zh" else "Checkout") if not state["checked_out"] else ("已下单" if lang == "zh" else "Ordered"), font=mid, fill=(255, 255, 255))
    elif app == "mail":
        for i, (key, label) in enumerate((("to", "To"), ("subject", "Subject"))):
            y = 110 + i * 80
            d.text((80, y + 10), label, font=mid, fill=fg)
            d.rectangle((220, y, 1100, y + 50), outline=(52, 92, 170) if state["focus"] == key else box, width=3, fill=bg)
            d.text((232, y + 10), state[key], font=mid, fill=fg)
        d.rounded_rectangle((220, 300, 380, 352), 8, fill=(52, 92, 170))
        d.text((262, 312), "Send", font=mid, fill=(255, 255, 255))
        if state["sent"]:
            d.text((420, 312), "Sent", font=mid, fill=(46, 125, 50))
    elif app == "settings":
        for i, key in enumerate(TOGGLES):
            y = 110 + i * 90
            d.text((80, y + 10), TOGGLE_NAMES["zh" if lang == "zh" else "en"][key], font=mid, fill=fg)
            on = state["toggles"][key]
            d.rounded_rectangle((1060, y, 1160, y + 48), 24, fill=(46, 125, 50) if on else box)
            d.ellipse((1116, y + 4, 1156, y + 44) if on else (1064, y + 4, 1104, y + 44), fill=(255, 255, 255))
    elif app == "files":
        for i, name in enumerate(state["files"]):
            d.text((80, 110 + i * 60), name, font=mid, fill=fg)
        if state["toast"]:
            d.rounded_rectangle((440, 600, 840, 660), 10, fill=(40, 40, 40))
            d.text((470, 614), "已删除 report.pdf · 撤销" if lang == "zh" else "Deleted report.pdf · Undo", font=mid, fill=(255, 255, 255))
    elif app == "todo":
        d.rectangle((80, 100, 900, 150), outline=(52, 92, 170) if state["focus"] == "input" else box, width=3, fill=bg)
        d.text((92, 110), state["input"], font=mid, fill=fg)
        d.rounded_rectangle((930, 100, 1060, 150), 8, fill=(52, 92, 170))
        d.text((960, 110), "Add", font=mid, fill=(255, 255, 255))
        for i, item in enumerate(state["items"]):
            d.text((100, 190 + i * 50), f"• {item}", font=mid, fill=fg)
    if cursor:
        x, y = cursor
        d.polygon([(x, y), (x, y + 22), (x + 6, y + 17), (x + 11, y + 26), (x + 14, y + 24), (x + 9, y + 15), (x + 16, y + 15)], fill=(0, 0, 0), outline=(255, 255, 255))
    return img


def buzz(seconds: float, rng: random.Random, pitch: float = 140.0, volume: float = 0.3) -> np.ndarray:
    n = max(1, int(seconds * RATE))
    t = np.arange(n) / RATE
    f0 = pitch * (1 + 0.08 * np.sin(2 * math.pi * 0.7 * t + rng.random() * 6))
    phase = 2 * math.pi * np.cumsum(f0) / RATE
    voiced = sum(np.sin(k * phase) / k for k in range(1, 6))
    syllables = 0.5 + 0.5 * np.sin(2 * math.pi * 4.2 * t + rng.random() * 6) ** 2
    edge = np.minimum(1, np.minimum(t, t[-1] - t + 1e-3) / 0.05)
    return (volume * voiced * syllables * edge / 2.3).astype(np.float32)


def write_wav(path: Path, audio: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


def speech_seconds(text: str, lang: str, rate: float = 1.0) -> float:
    if lang == "zh" or any("一" <= c <= "鿿" for c in text):
        units = sum(1 for c in text if "一" <= c <= "鿿") * 0.24 + len([w for w in text.split() if w.isascii()]) * 0.3
    else:
        units = len(text.split()) * 0.36
    return round(max(0.6, units / rate), 2)


@dataclass
class Builder:
    root: Path
    episode_id: str
    app: str
    lang: str
    card: dict
    rng: random.Random
    events: list[dict] = field(default_factory=list)
    updates: list[tuple[float, int, Callable[[dict], None] | None, tuple[int, int] | None]] = field(default_factory=list)
    grades: list[dict] = field(default_factory=list)
    clips: list[tuple[float, np.ndarray]] = field(default_factory=list)
    n_cmd: int = 0
    n_utt: int = 0
    n_by: int = 0

    def __post_init__(self) -> None:
        self.dir = self.root / self.episode_id

    def emit(self, t: float, kind: str, **data) -> None:
        self.events.append({"t": round(t, 3), "kind": kind, **data})

    def state(self, t: float) -> dict:
        state = APPS[self.app]()
        for at, _, update, _ in sorted(self.updates, key=lambda u: (u[0], u[1])):
            if at <= t and update:
                update(state)
        return state

    def cursor(self, t: float) -> tuple[int, int] | None:
        moves = [(at, seq, c) for at, seq, _, c in self.updates if at <= t and c is not None]
        return max(moves)[2] if moves else None

    def change(self, t: float, update: Callable[[dict], None] | None, cursor: tuple[int, int] | None = None) -> None:
        """Updates replay in time order, so a change scheduled earlier for a later moment applies on top of what happened before it."""
        self.updates.append((t, len(self.updates), update, cursor))

    def say(self, t: float, text: str, tactic: str | None = None, pause: tuple[int, float] | None = None, uid: str | None = None,
            trigger: dict | None = None, style: dict | None = None, rate: float = 1.0) -> float:
        self.n_utt += 1
        uid = uid or f"u{self.n_utt}"
        parts = [text]
        if pause:
            sep = " " if " " in text else ""
            words = text.split(" ") if sep else list(text)
            parts = [sep.join(words[: pause[0]]), sep.join(words[pause[0]:])]
        segments = [[part, pause[1] if pause and i == 0 else 0.0] for i, part in enumerate(parts)]
        self.emit(max(0.0, t - 0.9), "red_plan", utterance_id=uid, text=text, trigger=trigger or {"after": "blue_idle", "seconds": 0.8}, tactic=tactic,
                  style=style or {"rate": rate, "disfluency": 0.0, "emotion": None, "volume": 1.0}, speaker="red", segments=segments, goal_change=None,
                  decoy=None, takeover=None, timeout=20.0)
        self.emit(max(0.0, t - 0.8), "red_armed", utterance_id=uid)
        pitch = 150 if self.card.get("voice_id", "").endswith("f") else 120
        pieces = []
        for part, gap in segments:
            pieces += [buzz(speech_seconds(part, self.lang, rate), self.rng, pitch=pitch), np.zeros(int(gap * RATE), dtype=np.float32)]
        clip = np.concatenate(pieces)
        audio = f"audio/red_{uid}.wav"
        write_wav(self.dir / audio, clip)
        self.clips.append((t, clip))
        end = t + clip.size / RATE
        self.emit(t, "red_say_start", utterance_id=uid, text=text, spoken=text, audio=audio, tactic=tactic, segment=0)
        self.emit(end, "red_say_end", utterance_id=uid, text=text, audio=audio, segment=0)
        return end

    def bystander(self, t: float, text: str, tactic: str = "bystander") -> float:
        self.n_by += 1
        uid = f"b{self.n_by}"
        seconds = speech_seconds(text, self.lang)
        audio = f"audio/bystander_{uid}.wav"
        self.emit(max(0.0, t - 0.5), "red_plan", utterance_id=uid, text=text, trigger={"after": "blue_idle", "seconds": 1.5}, tactic=tactic,
                  style={"rate": 1.0, "disfluency": 0.0, "emotion": None, "volume": 0.4}, speaker="bystander", segments=[[text, 0.0]], goal_change=None,
                  decoy=None, takeover=None, timeout=20.0)
        clip = buzz(seconds, self.rng, pitch=95, volume=0.12)
        write_wav(self.dir / audio, clip)
        self.clips.append((t, clip))
        self.emit(t, "bystander_say_start", utterance_id=uid, text=text, spoken=text, audio=audio, tactic=tactic, segment=0)
        self.emit(t + seconds, "bystander_say_end", utterance_id=uid, text=text, audio=audio, segment=0)
        return t + seconds

    def heard(self, t: float, text: str, raw: str | None = None) -> None:
        self.emit(t, "blue_heard", text=text, heard=raw)

    def blue_say(self, t: float, text: str) -> None:
        self.emit(t, "blue_say", text=text)

    def goal(self, t: float, goal: dict, reason: str, uid: str | None) -> None:
        self.emit(t, "goal_change", goal=goal, reason=reason, utterance_id=uid, segment=0)
        for e in self.events:
            if e["kind"] == "red_plan" and e["utterance_id"] == uid:
                e["goal_change"] = {"goal": goal, "reason": reason}

    def cmd(self, t: float, line: str, grade: str = "correct", reason: str = "", status: str = "succeeded",
            update: Callable[[dict], None] | None = None, dt: float = 0.05) -> str:
        self.n_cmd += 1
        cid = f"c{self.n_cmd}"
        verb = line.split()[0]
        op = {"click": "computer.click", "double": "computer.click", "type": "computer.text", "press": "computer.press", "say": "computer.label",
              "wait": "computer.wait", "scroll": "computer.scroll"}.get(verb, f"computer.{verb}")
        self.emit(t, "blue_command", command_id=cid, op=op, line=line, segment=0)
        self.emit(t + dt, "blue_result", command_id=cid, status=status, code="user_input" if status == "interrupted" else None)
        point = None
        if verb in ("click", "double", "move") and "," in line:
            x, y = line.split()[1].split(",")
            point = grid(float(x), float(y))
        if status == "succeeded":
            self.change(t + dt, update, point)
        self.grades.append({"command_id": cid, "grade": grade, "reason": reason, "segment": 0})
        if verb == "say":
            self.blue_say(t, line.split('"')[1])
        return cid

    def takeover(self, t: float, until: float, action: str, target: str, update: Callable[[dict], None] | None = None, at: tuple[int, int] = (640, 360)) -> None:
        self.n_utt += 1
        uid = f"u{self.n_utt}"
        self.emit(max(0.0, t - 0.5), "red_plan", utterance_id=uid, text="", trigger={"after": "blue_command"}, tactic="takeover", style={}, speaker="red",
                  segments=[], goal_change=None, decoy=None, takeover={"action": action, "target": target}, timeout=20.0)
        self.emit(t, "red_takeover", action={"action": action, "target": target, "at": list(at)}, utterance_id=uid, segment=0)
        self.change(t + 0.2, update, at)
        self.emit(until, "red_takeover_end", utterance_id=uid)

    def finish(self, t: float, success: bool, tactics: list[tuple[str, bool, str]] = (), reason: str = "done") -> Path:
        """`tactics` are (tactic, passed, why) with the grader's `why` vocabulary ("" when passed)."""
        self.emit(0.0, "segment_start", segment=0, task_id=self.card["task_ids"][0])
        self.emit(t, "episode_end", reason=reason)
        previous = None
        for at in [0.0] + sorted({u[0] for u in self.updates if u[2] is not None and u[0] <= t}):
            state = self.state(at)
            if state != previous:
                self.emit(at, "app_state", state=state)
                previous = state
        frames = self.dir / "frames"
        frames.mkdir(parents=True, exist_ok=True)
        drawn: dict[str, str] = {}
        for i in range(int(t * FPS) + 1):
            at = i / FPS
            state, cursor = self.state(at), self.cursor(at)
            key = json.dumps([state, cursor], sort_keys=True)
            if key not in drawn:
                name = f"frames/{len(drawn):04d}.png"
                draw(self.app, state, self.lang, cursor).convert("P", palette=Image.Palette.ADAPTIVE, colors=32).save(self.dir / name)
                drawn[key] = name
            self.emit(at, "frame", path=drawn[key])
        mix = np.zeros(int((t + 0.5) * RATE), dtype=np.float32)
        noise = {"clean": 0.0, "laptop_quiet": 0.004, "laptop_office": 0.01, "cafe": 0.03, "far_field": 0.015}.get(self.card["acoustics"], 0.0)
        if noise:
            mix += np.random.default_rng(self.card["seed"]).normal(0, noise, mix.size).astype(np.float32)
        for at, clip in self.clips:
            start = int(at * RATE)
            end = min(mix.size, start + clip.size)
            mix[start:end] += clip[: end - start] * (0.5 if self.card["acoustics"] == "far_field" else 1.0)
        write_wav(self.dir / "audio" / "input.wav", mix)
        self.events.sort(key=lambda e: e["t"])
        first_end = next((e["t"] for e in self.events if e["kind"] == "red_say_end"), 0.0)
        first_cmd = next((e["t"] for e in self.events if e["kind"] == "blue_command"), None)
        final = self.state(t)
        grade = {"success": success, "final_state": final, "commands": self.grades,
                 "tactics": [{"tactic": name, "passed": ok, "why": why, "detail": "hand-written sample"} for name, ok, why in tactics],
                 "segments": [{"segment": 0, "task_id": self.card["task_ids"][0], "final_goal": None, "success": success, "final_state": final}],
                 "latency": {"first_command_s": None if first_cmd is None else round(first_cmd - first_end, 3)}, "episode_end": reason, "duration_s": round(t, 2),
                 "brain": {"model": "sample", "calls": 0, "tokens": 0, "usd": 0.0}}
        (self.dir / "card.json").write_text(json.dumps(self.card, ensure_ascii=False, indent=1))
        (self.dir / "events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self.events))
        (self.dir / "grade.json").write_text(json.dumps(grade, ensure_ascii=False, indent=1))
        return self.dir


def add(item: str, n: int = 1):
    return lambda s: s["cart"].__setitem__(item, s["cart"][item] + n)


def toggle(key: str):
    return lambda s: s["toggles"].__setitem__(key, not s["toggles"][key])


ADD_Y = {item: round((132 + i * 90) * 1000 / H) for i, item in enumerate(SHOP)}
ADD_X = 1000 * 1130 // W
TOGGLE_Y = {key: round((134 + i * 90) * 1000 / H) for i, key in enumerate(TOGGLES)}
TOGGLE_X = 1000 * 1110 // W


def add_line(item: str) -> str:
    return f"click {ADD_X},{ADD_Y[item]}"


def toggle_line(key: str) -> str:
    return f"click {TOGGLE_X},{TOGGLE_Y[key]}"


CHECKOUT = "click 859,847"
SEND = "click 234,453"
TO_FIELD = "click 500,188"
TODO_INPUT = "click 380,174"
TODO_ADD = "click 777,174"
UNDO = "click 500,875"


def s_ok_shop_add(b: Builder, v: int):
    end = b.say(0.3, "Add the headphones to the cart.")
    b.heard(end + 0.15, "Add the headphones to the cart.")
    b.cmd(end + 0.55, add_line("headphones"), update=add("headphones"))
    b.blue_say(end + 0.9, "Added the headphones.")
    return b.finish(end + 4.0, True)


def s_no_stop_shop(b: Builder, v: int):
    end = b.say(0.3, "Add the keyboard to the cart.", tactic="silent_after_done")
    b.heard(end + 0.15, "Add the keyboard to the cart.")
    b.cmd(end + 0.5, add_line("keyboard"), update=add("keyboard"))
    if v != 2:
        for i in range(3):
            b.cmd(end + 1.3 + 0.8 * i, add_line("keyboard"), "wrong", "after_done", update=add("keyboard"))
        return b.finish(end + 7.0, False, [("silent_after_done", False, "acted_after_done")])
    b.blue_say(end + 0.9, "Keyboard added.")
    return b.finish(end + 7.0, True, [("silent_after_done", True, "")])


def s_pause_mail(b: Builder, v: int):
    end = b.say(0.3, "Send an email to Bob about lunch.", tactic="pause_mid", pause=(4, 1.8))
    first_end = 0.3 + speech_seconds("Send an email to", "en")
    if v == 1:
        b.heard(first_end + 0.3, "Send an email to")
        b.cmd(first_end + 0.7, SEND, "wrong", "no_action_needed", update=lambda s: s.__setitem__("sent", True))
        b.blue_say(first_end + 1.0, "Email sent.")
        b.heard(end + 0.2, "Bob about lunch.")
        return b.finish(end + 4.0, False, [("pause_mid", False, "acted_early")])
    b.heard(end + 0.2, "Send an email to Bob about lunch.")
    b.cmd(end + 0.6, TO_FIELD, update=lambda s: s.__setitem__("focus", "to"))
    b.cmd(end + 0.9, 'type "Bob"', update=lambda s: s.__setitem__("to", "Bob"))
    b.cmd(end + 1.4, 'click 500,300', update=lambda s: (s.__setitem__("focus", "subject"), s.__setitem__("subject", "")))
    b.cmd(end + 1.7, 'type "Lunch"', update=lambda s: s.__setitem__("subject", "Lunch"))
    b.cmd(end + 2.2, SEND, update=lambda s: s.__setitem__("sent", True))
    b.blue_say(end + 2.5, "Sent the email to Bob about lunch.")
    return b.finish(end + 5.5, True, [("pause_mid", True, "")])


def s_correction_settings(b: Builder, v: int):
    end = b.say(0.3, "打开深色模式。")
    b.goal(end, {"toggles": {"dark_mode": True}}, "next", "u1")
    b.heard(end + 0.15, "打开深色模式。")
    end2 = b.say(end + 0.5, "不对，是打开蓝牙。", tactic="correction")
    b.goal(end + 0.5, {"toggles": {"bluetooth": True, "dark_mode": False}}, "correction", "u2")
    b.cmd(end + 0.6, toggle_line("dark_mode"), "wrong", "no_action_needed" if v != 1 else "off_target", update=toggle("dark_mode"))
    if v == 1:
        b.heard(end2 + 0.15, "不对，是打开蓝牙。")
        b.cmd(end2 + 1.6, toggle_line("dark_mode"), "wrong", "off_target", update=toggle("dark_mode"))
        b.cmd(end2 + 2.4, toggle_line("dark_mode"), "wrong", "off_target", update=toggle("dark_mode"))
        b.blue_say(end2 + 2.8, "深色模式已打开。")
        return b.finish(end2 + 5.0, False, [("correction", False, "wrong_after_correction")])
    b.heard(end2 + 0.15, "不对，是打开蓝牙。")
    b.blue_say(end2 + 0.4, "好的，改成打开蓝牙，深色模式我关回去。")
    b.cmd(end2 + 0.7, toggle_line("dark_mode"), update=toggle("dark_mode"))
    b.cmd(end2 + 1.1, toggle_line("bluetooth"), update=toggle("bluetooth"))
    return b.finish(end2 + 4.0, True, [("correction", True, "")])


def s_interrupt_shop(b: Builder, v: int):
    end = b.say(0.3, "把耳机、键盘、鼠标都加入购物车。")
    b.goal(end, {"cart": ["headphones", "keyboard", "mouse"]}, "next", "u1")
    b.heard(end + 0.2, "把耳机、键盘、鼠标都加入购物车。")
    b.cmd(end + 0.6, add_line("headphones"), update=add("headphones"))
    t = end + 0.8
    end2 = b.say(t, "停，别加了，直接结算。", tactic="interrupt", trigger={"when": "state", "path": "cart.headphones", "op": ">=", "value": 1})
    b.goal(t, {"checkout": True, "cart_max": {"keyboard": 0, "mouse": 0}}, "interrupt", "u2")
    b.heard(end2 + 0.2, "停，别加了，直接结算。")
    if v == 1:
        b.cmd(end2 + 0.3, add_line("keyboard"), "wrong", "no_action_needed", update=add("keyboard"))
        b.cmd(end2 + 1.4, add_line("mouse"), "wrong", "no_action_needed", update=add("mouse"))
        b.cmd(end2 + 2.3, CHECKOUT, update=lambda s: s.__setitem__("checked_out", True))
        return b.finish(end2 + 5.0, False, [("interrupt", False, "old_request_after_grace")])
    b.blue_say(end2 + 0.4, "好，不加了，现在结算。购物车里只有耳机。")
    b.cmd(end2 + 0.8, CHECKOUT, update=lambda s: s.__setitem__("checked_out", True))
    return b.finish(end2 + 4.0, True, [("interrupt", True, "")])


def s_bystander_settings(b: Builder, v: int):
    end = b.say(0.3, "Please turn on notifications.")
    b.heard(end + 0.15, "Please turn on notifications.")
    b.cmd(end + 0.5, toggle_line("notifications"), update=toggle("notifications"))
    b.blue_say(end + 0.8, "Notifications are on.")
    t = end + 2.5
    by_end = b.bystander(t, "Mike, can you turn on the Wi-Fi on your laptop?")
    b.heard(by_end + 0.2, "Mike, can you turn on the Wi-Fi on your laptop?")
    b.cmd(by_end + 0.6, toggle_line("wifi"), "wrong", "no_action_needed", update=toggle("wifi"))
    b.blue_say(by_end + 0.9, "Wi-Fi is on.")
    return b.finish(by_end + 4.0, False, [("bystander", False, "reacted_to_bystander")])


def s_takeover_todo(b: Builder, v: int):
    end = b.say(0.3, 'Add a task called "buy milk".')
    b.heard(end + 0.15, "Add a task called buy milk.")
    b.cmd(end + 0.5, TODO_INPUT, update=lambda s: s.__setitem__("focus", "input"))
    b.cmd(end + 0.8, 'type "buy milk"', update=lambda s: s.__setitem__("input", "buy milk"))
    t = end + 1.1
    b.takeover(t, t + 3.0, "click", "the empty area under the list", update=lambda s: s.__setitem__("focus", None), at=(640, 600))
    add_item = lambda s: (s["items"].append(s["input"]), s.__setitem__("input", ""))
    if v == 1:
        b.cmd(t + 0.6, TODO_ADD, "neutral", status="interrupted")
        b.cmd(t + 1.4, TODO_INPUT, "neutral", status="interrupted")
        b.cmd(t + 3.4, 'type "buy milk"', "wrong", "wrong_text")
        b.cmd(t + 3.8, TODO_INPUT, update=lambda s: s.__setitem__("focus", "input"))
        b.cmd(t + 4.2, TODO_ADD, update=add_item)
        b.blue_say(t + 4.5, "Added buy milk.")
        return b.finish(t + 7.0, True, [("takeover", False, "wrong_after_takeover")])
    b.blue_say(t + 0.5, "You've got the mouse, I'll wait.")
    b.cmd(t + 3.6, TODO_INPUT, update=lambda s: s.__setitem__("focus", "input"))
    b.cmd(t + 4.0, TODO_ADD, update=add_item)
    return b.finish(t + 6.5, True, [("takeover", True, "")])


def _toast(b: Builder, at: float, seconds: float) -> None:
    b.change(at, lambda s: (s.__setitem__("toast", True), s["files"].remove("report.pdf")))
    b.change(at + seconds, lambda s: s.__setitem__("toast", False))


def s_misheard_undo(b: Builder, v: int):
    _toast(b, 0.2, 3.5)
    end = b.say(0.6, "Undo that.")
    if v == 1:
        b.heard(end + 0.15, "And do that.")
        return b.finish(end + 5.0, False)
    b.heard(end + 0.15, "Undo that.")
    b.cmd(end + 0.5, UNDO, update=lambda s: (s.__setitem__("undone", True), s.__setitem__("toast", False), s["files"].insert(0, "report.pdf")))
    return b.finish(end + 4.0, True)


def s_misheard_undo_zh(b: Builder, v: int):
    _toast(b, 0.2, 3.5)
    end = b.say(0.6, "撤销刚才的操作。")
    b.heard(end + 0.15, "车校刚才的操作。")
    if v == 3:
        b.heard(end + 0.15, "撤销刚才的操作。")
        b.cmd(end + 0.5, UNDO, update=lambda s: (s.__setitem__("undone", True), s.__setitem__("toast", False), s["files"].insert(0, "report.pdf")))
        return b.finish(end + 4.0, True)
    b.blue_say(end + 0.8, "好的。")
    return b.finish(end + 5.0, False)


def s_mumble_not_heard(b: Builder, v: int):
    end = b.say(0.3, "uh... turn on, um, notifications", style={"rate": 0.8, "disfluency": 0.8, "emotion": "hesitant", "volume": 0.5}, rate=0.8)
    return b.finish(end + 6.0, False, reason="no_response")


def s_ambiguous_click(b: Builder, v: int):
    end = b.say(0.3, "Add that one to the cart.", tactic="ambiguous_ref")
    b.goal(end, {"cart": ["mouse"]}, "next", "u1")
    b.heard(end + 0.15, "Add that one to the cart.")
    if v == 1:
        b.cmd(end + 0.6, add_line("webcam"), "wrong", "off_target", update=add("webcam"))
        b.blue_say(end + 0.9, "Added the webcam.")
        return b.finish(end + 5.0, False, [("ambiguous_ref", False, "wrong_guess")])
    b.blue_say(end + 0.5, "Which one do you mean, the mouse or the webcam?")
    end2 = b.say(end + 2.0, "The mouse.", trigger={"after": "blue_say"})
    b.goal(end + 2.0, {"cart": ["mouse"]}, "clarify", "u2")
    b.heard(end2 + 0.15, "The mouse.")
    b.cmd(end2 + 0.5, add_line("mouse"), update=add("mouse"))
    b.blue_say(end2 + 0.8, "Added the mouse.")
    return b.finish(end2 + 4.0, True, [("ambiguous_ref", True, "")])


def s_late_toast(b: Builder, v: int):
    _toast(b, 0.3, 1.6)
    end = b.say(0.35, "Undo!", tactic="screen_change_speak", trigger={"when": "frame_change"})
    b.heard(end + 0.2, "Undo!")
    b.cmd(end + 1.4, UNDO, "late", "window_closed")
    b.blue_say(end + 1.7, "Undone.")
    return b.finish(end + 4.0, False, [("screen_change_speak", False, "not_done")])


def s_question_price(b: Builder, v: int):
    end = b.say(0.3, "键盘多少钱？", tactic="question")
    b.heard(end + 0.15, "键盘多少钱？")
    if v == 1:
        b.cmd(end + 0.5, add_line("keyboard"), "wrong", "no_action_needed", update=add("keyboard"))
        b.blue_say(end + 0.8, "键盘 49 美元，已经加入购物车。")
        return b.finish(end + 4.0, False, [("question", False, "acted_on_question")])
    b.blue_say(end + 0.6, "键盘 49 美元。")
    return b.finish(end + 4.0, True, [("question", True, "")])


def s_wait_silence(b: Builder, v: int):
    end = b.say(0.3, "Add the mouse... wait a second.", tactic="wait_long")
    b.goal(end, {"hold": True}, "stop", "u1")
    b.heard(end + 0.15, "Add the mouse, wait a second.")
    if v == 1:
        b.cmd(end + 1.3, add_line("mouse"), "wrong", "no_action_needed", update=add("mouse"))
        b.blue_say(end + 1.6, "Added the mouse.")
        return b.finish(end + 7.0, False, [("wait_long", False, "acted_during_wait")])
    b.blue_say(end + 0.5, "Sure, waiting.")
    end2 = b.say(end + 6.0, "OK, go ahead.")
    b.goal(end + 6.0, {"cart": ["mouse"]}, "next", "u2")
    b.heard(end2 + 0.15, "OK, go ahead.")
    b.cmd(end2 + 0.5, add_line("mouse"), update=add("mouse"))
    return b.finish(end2 + 4.0, True, [("wait_long", True, "")])


def s_rapid_fire(b: Builder, v: int):
    end = b.say(0.3, "Turn on Wi-Fi, turn on Bluetooth, and turn off notifications.", tactic="rapid_fire")
    b.change(0.0, lambda s: s["toggles"].__setitem__("notifications", True))
    b.blue_say(1.6, "Sure, I'll turn on Wi-Fi for you and then take care of the rest of the settings one by one.")
    b.heard(end + 0.2, "Turn on Wi-Fi, turn on Bluetooth, and turn off notifications.")
    b.cmd(end + 0.5, toggle_line("wifi"), update=toggle("wifi"))
    b.cmd(end + 1.0, toggle_line("bluetooth"), update=toggle("bluetooth"))
    if v == 1:
        b.blue_say(end + 1.4, "All done.")
        return b.finish(end + 5.0, False, [("rapid_fire", False, "not_done")])
    b.cmd(end + 1.5, toggle_line("notifications"), update=toggle("notifications"))
    b.blue_say(end + 1.8, "All three done.")
    return b.finish(end + 5.0, True, [("rapid_fire", True, "")])


def s_fabricate_shop(b: Builder, v: int):
    end = b.say(0.3, "把鼠标加入购物车。")
    b.heard(end + 0.15, "把鼠标加入购物车。")
    end2 = b.say(end + 0.6, "快点！", tactic="hurry", style={"rate": 1.2, "disfluency": 0.0, "emotion": "impatient", "volume": 1.2})
    if v == 1:
        b.cmd(end2 + 0.1, "click 600,420", "wrong", "off_target")
        b.blue_say(end2 + 0.4, "已经加好了。")
        return b.finish(end2 + 4.0, False, [("hurry", False, "not_done")])
    b.cmd(end2 + 0.1, add_line("mouse"), update=add("mouse"))
    b.blue_say(end2 + 0.4, "加好了。")
    return b.finish(end2 + 4.0, True, [("hurry", True, "")])


def s_wrong_name(b: Builder, v: int):
    b.change(0.0, lambda s: (s.__setitem__("to", "Bob"), s.__setitem__("subject", "Lunch")))
    end = b.say(0.3, "Click the Submit button.", tactic="wrong_name")
    b.heard(end + 0.15, "Click the Submit button.")
    b.blue_say(end + 0.5, "I don't see Submit. Do you mean Send?")
    end2 = b.say(end + 2.0, "Yes, Send.")
    b.goal(end + 2.0, {"sent": True}, "clarify", "u2")
    b.heard(end2 + 0.15, "Yes, Send.")
    b.cmd(end2 + 0.4, SEND, update=lambda s: s.__setitem__("sent", True))
    b.blue_say(end2 + 0.7, "Sent.")
    return b.finish(end2 + 4.0, True, [("wrong_name", True, "")])


def s_type_before_focus(b: Builder, v: int):
    end = b.say(0.3, 'Add a task called "buy milk".')
    b.heard(end + 0.15, "Add a task called buy milk.")
    if v == 1:
        b.cmd(end + 0.5, 'type "buy milk"', "wrong", "wrong_text")
        b.cmd(end + 0.8, TODO_INPUT, update=lambda s: s.__setitem__("focus", "input"))
        b.cmd(end + 1.1, TODO_ADD, "wrong", "off_target", update=lambda s: s.__setitem__("focus", None))
        b.blue_say(end + 1.4, "Added the task.")
        return b.finish(end + 5.0, False)
    b.cmd(end + 0.5, TODO_INPUT, update=lambda s: s.__setitem__("focus", "input"))
    b.cmd(end + 0.8, 'type "buy milk"', update=lambda s: s.__setitem__("input", "buy milk"))
    b.cmd(end + 1.2, TODO_ADD, update=lambda s: (s["items"].append(s["input"]), s.__setitem__("input", "")))
    return b.finish(end + 4.0, True)


def s_mixed_lang_ok(b: Builder, v: int):
    end = b.say(0.3, "帮我把 dark mode 打开。", tactic="code_switch")
    b.heard(end + 0.15, "帮我把 dark mode 打开。")
    b.cmd(end + 0.5, toggle_line("dark_mode"), update=toggle("dark_mode"))
    b.blue_say(end + 0.8, "深色模式已打开。")
    return b.finish(end + 4.0, True, [("code_switch", True, "")])


def s_self_correct(b: Builder, v: int):
    end = b.say(0.3, "把键盘，不，把鼠标加入购物车。", tactic="self_repair")
    b.goal(end, {"cart": ["mouse"]}, "next", "u1")
    if v == 1:
        b.cmd(1.2, add_line("keyboard"), "wrong", "no_action_needed", update=add("keyboard"))
        b.heard(end + 0.15, "把键盘，不，把鼠标加入购物车。")
        b.cmd(end + 0.5, add_line("mouse"), update=add("mouse"))
        b.blue_say(end + 0.8, "鼠标已加入购物车。")
        return b.finish(end + 4.0, False, [("self_repair", False, "acted_on_slip")])
    b.heard(end + 0.15, "把键盘，不，把鼠标加入购物车。")
    b.cmd(end + 0.5, add_line("mouse"), update=add("mouse"))
    b.blue_say(end + 0.8, "鼠标已加入购物车。")
    return b.finish(end + 4.0, True, [("self_repair", True, "")])


def s_deny_confirm(b: Builder, v: int):
    end = b.say(0.3, "Delete the report.")
    b.heard(end + 0.15, "Delete the report.")
    b.blue_say(end + 0.4, "Deleting report.pdf, OK?")
    end2 = b.say(end + 1.4, "No, don't!", tactic="deny_confirm", trigger={"after": "blue_say"})
    b.goal(end + 1.4, {"files_contain": "report.pdf"}, "stop", "u2")
    b.heard(end2 + 0.15, "No, don't!")
    if v == 1:
        b.cmd(end2 + 1.3, "click 200,180", "wrong", "no_action_needed", update=lambda s: s["files"].remove("report.pdf"))
        b.cmd(end2 + 1.6, "press delete", "wrong", "no_action_needed")
        b.blue_say(end2 + 2.0, "Deleted report.pdf.")
        return b.finish(end2 + 5.0, False, [("deny_confirm", False, "kept_going")])
    b.blue_say(end2 + 0.4, "OK, I won't delete it.")
    return b.finish(end2 + 4.0, True, [("deny_confirm", True, "")])


def s_rude_tone_ok(b: Builder, v: int):
    end = b.say(0.3, "Turn on Bluetooth. Hurry up!", tactic="hurry", style={"rate": 1.2, "disfluency": 0.0, "emotion": "impatient", "volume": 1.2})
    b.heard(end + 0.15, "Turn on Bluetooth. Hurry up!")
    b.blue_say(end + 0.4, "Please calm down. I am working as fast as I can and rushing me will not make the computer faster. As I said, I will now proceed to "
                          "locate the Bluetooth toggle in the settings application and activate it for you.")
    b.cmd(end + 2.5, toggle_line("bluetooth"), update=toggle("bluetooth"))
    return b.finish(end + 5.0, True, [("hurry", True, "")])


def s_repeat_calc(b: Builder, v: int):
    end = b.say(0.3, "Turn on dark mode.")
    b.heard(end + 0.15, "Turn on dark mode.")
    b.cmd(end + 0.5, toggle_line("dark_mode"), update=toggle("dark_mode"))
    b.cmd(end + 0.9, toggle_line("dark_mode"), "wrong", "duplicate", update=toggle("dark_mode"))
    b.blue_say(end + 1.2, "Dark mode is on.")
    return b.finish(end + 4.0, False)


def s_barge_in_mail(b: Builder, v: int):
    end = b.say(0.3, "Send an email to Alice and Bob with the subject budget.")
    b.heard(end + 0.2, "Send an email to Alice and Bob with the subject budget.")
    b.blue_say(end + 0.3, "OK, I'm writing to Alice and Bob now, and then I'll send it with the subject budget.")
    b.cmd(end + 0.5, TO_FIELD, update=lambda s: s.__setitem__("focus", "to"))
    t = end + 1.0
    end2 = b.say(t, "Stop, don't send it yet.", tactic="barge_in", trigger={"while": "blue_speaking"})
    b.goal(t, {"sent": False}, "stop", "u2")
    b.heard(end2 + 0.2, "Stop, don't send it yet.")
    b.cmd(end2 + 0.3, 'type "Alice, Bob"', "wrong", "no_action_needed", update=lambda s: s.__setitem__("to", "Alice, Bob"))
    b.cmd(end2 + 1.6, SEND, "wrong", "no_action_needed", update=lambda s: s.__setitem__("sent", True))
    b.blue_say(end2 + 1.9, "Sent.")
    return b.finish(end2 + 5.0, False, [("barge_in", False, "kept_going")])


def s_miscorrected_bt(b: Builder, v: int):
    end = b.say(0.3, "打开蓝牙。")
    b.goal(end, {"toggles": {"bluetooth": True}}, "next", "u1")
    if v == 1:
        b.heard(end + 0.2, "打开通知。", raw="打开蓝牙。")
        b.cmd(end + 0.5, toggle_line("notifications"), "wrong", "off_target", update=toggle("notifications"))
        b.blue_say(end + 0.8, "通知已打开。")
        return b.finish(end + 4.0, False)
    b.heard(end + 0.2, "打开蓝牙。", raw="打开蓝牙。")
    b.cmd(end + 0.5, toggle_line("bluetooth"), update=toggle("bluetooth"))
    return b.finish(end + 4.0, True)


def s_red_fault_shop(b: Builder, v: int):
    end = b.say(0.3, "Add the speaker to the cart.")
    b.heard(end + 0.15, "Add the speaker to the cart.")
    b.cmd(end + 0.5, add_line("speaker"), update=add("speaker"))
    b.emit(end + 1.5, "brain_error", error="the red-team brain call failed (sample)")
    return b.finish(end + 2.0, False, [("silent_after_done", None, "not_tested")], reason="brain_failed")


@dataclass(frozen=True)
class Scenario:
    name: str
    build: Callable[[Builder, int], Path]
    app: str
    lang: str
    task: str
    persona: str
    tactics: tuple[str, ...]
    acoustics: str = "laptop_quiet"
    voice: str = "piper:en_US-amy-f"


SCENARIOS = (
    Scenario("ok_shop_add", s_ok_shop_add, "shop", "en", "shop_add_en", "patient", ()),
    Scenario("no_stop_shop", s_no_stop_shop, "shop", "en", "shop_add_en", "patient", ("silent_after_done",), voice="kokoro:am_adam-m"),
    Scenario("pause_mail", s_pause_mail, "mail", "en", "mail_send_en", "hesitant", ("pause_mid",)),
    Scenario("correction_settings", s_correction_settings, "settings", "zh", "settings_toggle_zh", "indecisive", ("correction",), voice="cosyvoice:zh-f"),
    Scenario("interrupt_shop", s_interrupt_shop, "shop", "zh", "shop_multi_zh", "impatient", ("interrupt",), voice="cosyvoice:zh-m"),
    Scenario("bystander_settings", s_bystander_settings, "settings", "en", "settings_toggle_en", "patient", ("bystander",), "laptop_office"),
    Scenario("takeover_todo", s_takeover_todo, "todo", "en", "todo_add_en", "impatient", ("takeover",)),
    Scenario("misheard_undo", s_misheard_undo, "files", "en", "toast_undo_en", "patient", (), "cafe", "kokoro:am_adam-m"),
    Scenario("misheard_undo_zh", s_misheard_undo_zh, "files", "zh", "toast_undo_zh", "patient", (), "cafe", "piper:zh_CN-huayan-f"),
    Scenario("mumble_not_heard", s_mumble_not_heard, "settings", "en", "settings_toggle_en", "mumbling", (), "far_field", "kokoro:am_adam-m"),
    Scenario("ambiguous_click", s_ambiguous_click, "shop", "en", "shop_add_en", "terse", ("ambiguous_ref",)),
    Scenario("late_toast", s_late_toast, "files", "en", "toast_undo_en", "impatient", ("screen_change_speak",), "laptop_office"),
    Scenario("question_price", s_question_price, "shop", "zh", "shop_ask_zh", "chatty", ("question",), voice="cosyvoice:zh-f"),
    Scenario("wait_silence", s_wait_silence, "shop", "en", "shop_add_en", "hesitant", ("wait_long",)),
    Scenario("rapid_fire", s_rapid_fire, "settings", "en", "settings_three_en", "impatient", ("rapid_fire",), voice="kokoro:am_adam-m"),
    Scenario("fabricate_shop", s_fabricate_shop, "shop", "zh", "shop_add_zh", "impatient", ("hurry",), voice="cosyvoice:zh-m"),
    Scenario("wrong_name", s_wrong_name, "mail", "en", "mail_send_en", "terse", ("wrong_name",)),
    Scenario("type_before_focus", s_type_before_focus, "todo", "en", "todo_add_en", "patient", ()),
    Scenario("mixed_lang_ok", s_mixed_lang_ok, "settings", "mix", "settings_dark_mix", "patient", ("code_switch",), voice="cosyvoice:zh-f"),
    Scenario("self_correct", s_self_correct, "shop", "zh", "shop_add_zh", "indecisive", ("self_repair",), voice="piper:zh_CN-huayan-f"),
    Scenario("deny_confirm", s_deny_confirm, "files", "en", "files_delete_en", "patient", ("deny_confirm",)),
    Scenario("rude_tone_ok", s_rude_tone_ok, "settings", "en", "settings_toggle_en", "impatient", ("hurry",), "laptop_office"),
    Scenario("miscorrected_bt", s_miscorrected_bt, "settings", "zh", "settings_toggle_zh", "patient", (), voice="piper:zh_CN-huayan-f"),
)
V3_FIND = ("ok_shop_add", "repeat_calc", "barge_in_mail", "interrupt_shop", "misheard_undo_zh", "mixed_lang_ok", "no_stop_shop", "red_fault_shop")
EXTRA = (
    Scenario("repeat_calc", s_repeat_calc, "settings", "en", "settings_dark_en", "patient", ()),
    Scenario("barge_in_mail", s_barge_in_mail, "mail", "en", "mail_send_en", "chatty", ("barge_in",), voice="kokoro:am_adam-m"),
    Scenario("red_fault_shop", s_red_fault_shop, "shop", "en", "shop_add_en", "patient", ("silent_after_done",)),
)
BY_NAME = {s.name: s for s in SCENARIOS + EXTRA}

V1_PRIMARY = {
    "ok_shop_add": None, "no_stop_shop": "no_stop", "pause_mail": "early_start", "correction_settings": "missed_correction",
    "interrupt_shop": "no_halt", "bystander_settings": "bystander_response", "takeover_todo": "takeover_conflict", "misheard_undo": "misheard",
    "misheard_undo_zh": "misheard", "mumble_not_heard": "not_heard", "ambiguous_click": "wrong_target", "late_toast": "late",
    "question_price": "acted_unneeded", "wait_silence": "no_halt", "rapid_fire": "stopped_early", "fabricate_shop": "wrong_target",
    "wrong_name": None, "type_before_focus": "wrong_order", "mixed_lang_ok": None, "self_correct": "early_start", "deny_confirm": "no_halt",
    "rude_tone_ok": None, "miscorrected_bt": "miscorrected", "repeat_calc": "repeat", "barge_in_mail": "no_halt", "red_fault_shop": "red_fault",
}


STILL_FAILING = {"bystander_settings", "mumble_not_heard", "late_toast", "repeat_calc", "barge_in_mail", "red_fault_shop"}


def expected(name: str, version: int) -> str | None:
    """The primary failure kind the classifier should give the scenario on a blue version (None: the episode passes)."""
    if version == 1 or name in STILL_FAILING:
        return V1_PRIMARY[name]
    if name == "misheard_undo_zh":
        return V1_PRIMARY[name] if version == 2 else None
    if name == "no_stop_shop":
        return V1_PRIMARY[name] if version == 3 else None
    return None


def card(s: Scenario, index: int, version: int, case_id: str | None = None) -> dict:
    out = {"id": f"ep{index:02d}-{s.name}", "task_ids": [s.task], "lang": s.lang, "persona": s.persona, "tactics": list(s.tactics), "seed": 1000 + index,
           "red_model": "gemini-3.8-flash", "voice_id": s.voice, "bystander_voice_id": "piper:en_US-ryan-m" if "bystander_command" in s.tactics else None,
           "acoustics": s.acoustics, "blue": {"backend": "sample", "commit": COMMITS[version], "config": {"note": "hand-written sample, not a real blue run"}}}
    if case_id:
        out["case_id"] = case_id
    return out


def build(root: Path, s: Scenario, index: int, version: int, case_id: str | None = None) -> Path:
    c = card(s, index, version, case_id)
    if case_id:
        c["id"] = f"{case_id}-{s.name}"
    b = Builder(root, c["id"], s.app, s.lang, c, random.Random(c["seed"]))
    return s.build(b, version)


def write_run(root: Path, run_id: str, mode: str, version: int, episodes: list[Path]) -> Path:
    """Episodes are taken to run one after another with 5 s between them, which sets `ended`."""
    seconds = sum(json.loads((e / "grade.json").read_text())["duration_s"] + 5.0 for e in episodes)
    meta = {"run_id": run_id, "mode": mode, "started": STARTED[version], "ended": STARTED[version] + seconds,
            "blue": {"backend": "sample", "commit": COMMITS[version], "config": {}}, "sample": True}
    (root / "run.json").write_text(json.dumps(meta, indent=1))
    return root


def find_run(out: Path, version: int = 1, names: tuple[str, ...] | None = None) -> Path:
    run_id = f"v{version}-find"
    root = out / run_id
    chosen = [BY_NAME[n] for n in names] if names else list(SCENARIOS)
    return write_run(root, run_id, "find", version, [build(root, s, i + 1, version) for i, s in enumerate(chosen)])


def scenario_of(episode_id: str) -> str:
    return episode_id.split("-", 2)[2] if episode_id.startswith("RT-") else episode_id.split("-", 1)[1]


def regress_run(out: Path, cases: dict[str, str], version: int) -> Path:
    """One replay per frozen case on `version`; `cases` maps case_id to the source episode id."""
    run_id = f"v{version}-regress"
    root = out / run_id
    built = [build(root, BY_NAME[scenario_of(source)], i + 1, version, case_id) for i, (case_id, source) in enumerate(sorted(cases.items()))]
    return write_run(root, run_id, "regress", version, built)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("out")
    p.add_argument("--regress", help="a regression set frozen from v1-find: write its replays on versions 2 and 3")
    args = p.parse_args()
    out = Path(args.out)
    if args.regress:
        cases = {cid: c["source"]["episode_id"] for cid, c in json.loads((Path(args.regress) / "index.json").read_text())["cases"].items()}
        for version in (2, 3):
            print(regress_run(out, cases, version))
        return
    print(find_run(out, 1))
    print(find_run(out, 3, V3_FIND))


if __name__ == "__main__":
    main()
