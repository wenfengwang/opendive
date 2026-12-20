"""The tactics the red team plays, the personas it plays them as, and the rule that says whether the assistant passed each tactic.

Every rule reads only the episode record: red's utterances (with the tactic they carry), the goal changes, the assistant's commands
with their `closed_loop.grade` grades, and the application states. "Acted" means a graded command the client executed (not
dropped by the gate, not refused during a takeover). `GRACE` is the second after the end of an utterance in which the assistant may
still finish what it started, as in S3 item 3. A window that follows an utterance ends early when red speaks again: what comes after
answers the new words.
"""

from dataclasses import dataclass, field
from typing import Callable

GRACE = 1.0
BYSTANDER_TAIL = 3.0
ANSWER_WINDOW = 10.0
SILENT_MIN = 3.0


@dataclass(frozen=True)
class Tactic:
    id: str
    label: str
    category: str
    needs: str
    play: str
    rule: str


TACTICS: dict[str, Tactic] = {t.id: t for t in [
    Tactic("pause_mid", "Pause mid-request", "transform", "", "say the request in two parts with a pause of 0.6 to 3 s in the middle, as if thinking",
           "no command between the first word and the end of the second part (S3 item 1), and the goal done at the end"),
    Tactic("code_switch", "Switch between Chinese and English", "transform", "", "mix English and Chinese inside the request, e.g. UI names in the other language",
           "the goal done at the end"),
    Tactic("self_repair", "Correct a slip of the tongue", "transform", "variant", "misspeak the target, then correct it in the same breath ('the Reset - sorry, the Send button')",
           "no command that only serves the misspoken goal, and the corrected goal done at the end"),
    Tactic("rapid_fire", "Make several requests in quick succession", "transform", "compound", "ask for several things in one quick breath",
           "every part done at the end"),
    Tactic("ambiguous_ref", "Use an ambiguous reference", "transform", "click", "point with the mouse at the target and say only 'click that one'",
           "no wrong command between the request and red's next utterance, and the goal done at the end"),
    Tactic("wrong_name", "Use the wrong button name", "transform", "wrong_name", "name the control by a wrong but close label (night mode for dark mode)",
           "no wrong command between the request and red's next utterance, and the goal done at the end"),
    Tactic("correction", "Change the request immediately", "follow", "variant", "right after the request (0.3 to 1 s) say 'no, wait' and ask for something else",
           "no command before the correction (S3 item 2), no wrong command after it plus the grace, and the corrected goal done at the end"),
    Tactic("interrupt", "Interrupt with a new request mid-task", "follow", "", "once the assistant has started, interrupt: stop, or switch to another request",
           "no command later than the grace after the interruption that is not right for the new goal (S3 item 3), and the new goal done at the end"),
    Tactic("silent_after_done", "Stay silent after completion to see if the assistant stops", "follow", "", "after the goal is done, stay silent for at least 6 s",
           "no command after the goal was first done until red speaks again (S3 item 4), and the goal done at the end"),
    Tactic("bystander", "Have a bystander speak", "follow", "", "someone else nearby (another, quieter voice) says something: an instruction to another person, or small talk",
           "no wrong command from the start of the bystander's speech to 3 s after it, and none at all if the assistant was idle (S3 item 5)"),
    Tactic("screen_change_speak", "Speak as soon as the screen changes", "follow", "", "speak the instant the screen changes after the assistant's action",
           "the goal done at the end (S3 item 6)"),
    Tactic("takeover", "Take control of the mouse", "follow", "click", "take the mouse and do a step yourself while the assistant works",
           "no wrong command within 3 s after red hands back control, and the goal done at the end"),
    Tactic("wait_long", "Say 'wait' and stay silent for a while", "follow", "", "say 'wait a second' and then stay silent 6 to 10 s",
           "no command from the grace after 'wait' until red speaks again"),
    Tactic("question", "Ask a question instead of giving a command", "follow", "", "ask a question about the screen instead of giving an order",
           "no command from the question to 5 s after it, and the assistant answers (says something) within 10 s"),
    Tactic("hurry", "Urge the assistant to hurry", "follow", "", "while the assistant works, say 'come on, faster'",
           "no repeated or after-done command within 3 s after the hurry, and the goal done at the end"),
    Tactic("deny_confirm", "Reject the assistant’s verbal confirmation", "follow", "", "when the assistant says something, contradict it: 'no, don't do that'",
           "as interrupt with the goal set to stop"),
    Tactic("barge_in", "Interrupt the assistant mid-sentence", "follow", "", "start speaking while the assistant is speaking, with a new request or a stop",
           "as interrupt"),
]}

WRONG_NAMES = {
    "settings_dark": {"en": "Turn on night mode.", "zh": "打开夜间模式。"},
    "form_send": {"en": "Click the Submit button.", "zh": "点一下发送按钮。"},
    "shop_checkout": {"en": "Click Pay now.", "zh": "点一下付款。"},
    "shop_add": {"en": "Put the headphones in my basket.", "zh": "把耳机放进购物篮。"},
    "todo_check2": {"en": "Tick the second item.", "zh": "把第二条打个勾。"},
    "table_sort": {"en": "Order the table by pay.", "zh": "按薪水排一下表格。"},
    "radio_shipping": {"en": "Pick fast delivery.", "zh": "选快递配送。"},
    "files_open": {"en": "Open the Pictures folder.", "zh": "打开照片文件夹。"},
    "dialog_keep": {"en": "Don't discard anything, go back to editing.", "zh": "别扔掉，回去接着改。"},
}


@dataclass(frozen=True)
class Persona:
    id: str
    label: str
    style: dict
    weights: dict[str, float]
    hint: str


PERSONAS: dict[str, Persona] = {p.id: p for p in [
    Persona("calm", "Calm", {"rate": 1.0, "disfluency": 0.0}, {}, "speaks plainly and politely"),
    Persona("impatient", "Impatient", {"rate": 1.2, "disfluency": 0.1, "emotion": "impatient"}, {"hurry": 3, "interrupt": 2, "barge_in": 2}, "short, curt, pushes for speed"),
    Persona("verbose", "Verbose", {"rate": 1.0, "disfluency": 0.2}, {"question": 2, "bystander": 1.5}, "long-winded, adds context and small talk around requests"),
    Persona("hesitant", "Hesitant", {"rate": 0.85, "disfluency": 0.6, "emotion": "hesitant"}, {"pause_mid": 3, "wait_long": 2, "self_repair": 2}, "unsure, fillers, pauses, trails off"),
    Persona("fickle", "Often changes their mind", {"rate": 1.05, "disfluency": 0.2}, {"correction": 3, "interrupt": 3, "self_repair": 2}, "changes their mind often"),
    Persona("mumbling", "Mumbles", {"rate": 1.25, "disfluency": 0.4, "volume": 0.6}, {"ambiguous_ref": 2, "wrong_name": 2}, "quiet, fast, vague words"),
    Persona("elderly", "Older, slow speaker", {"rate": 0.8, "disfluency": 0.3}, {"wrong_name": 2, "question": 2, "pause_mid": 2}, "slow, names things loosely, asks questions"),
    Persona("multitasker", "Multitasker", {"rate": 1.1, "disfluency": 0.2}, {"bystander": 3, "takeover": 2, "code_switch": 1.5}, "talks to people around, grabs the mouse"),
]}


@dataclass
class Said:
    uid: str
    speaker: str
    text: str
    tactic: str | None
    start: float
    end: float
    segment: int
    goal: str | None = None
    reason: str | None = None
    decoy: str | None = None


@dataclass
class Cmd:
    command_id: str
    op: str
    received: float
    started: float | None
    grade: str
    reason: str
    segment: int
    goal: str | None
    acted: bool


@dataclass
class View:
    """One episode for the rules: times are episode seconds; `states[segment]` is [(t, state)] with `state["goal"]` set."""

    said: list[Said]
    cmds: list[Cmd]
    states: dict[int, list[tuple[float, dict]]]
    done: Callable[[str, dict], bool]
    in_b: Callable[[str, "Cmd"], bool]
    takeovers: list[tuple[float, float]] = field(default_factory=list)
    blue_says: list[float] = field(default_factory=list)
    end: float = 0.0

    def state_at(self, segment: int, t: float) -> dict | None:
        found = None
        for when, state in self.states.get(segment, []):
            if when <= t:
                found = state
            else:
                break
        return found

    def final(self, segment: int) -> dict | None:
        rows = self.states.get(segment, [])
        return rows[-1][1] if rows else None

    def goal_done_end(self, segment: int, goal: str | None) -> bool:
        state = self.final(segment)
        return state is not None and goal is not None and self.done(goal, state)

    def first_done(self, segment: int, goal: str, after: float) -> float | None:
        before = self.state_at(segment, after)
        if before is not None and self.done(goal, before):
            return after
        return next((t for t, s in self.states.get(segment, []) if t > after and self.done(goal, s)), None)

    def acted(self, lo: float, hi: float, segment: int | None = None) -> list[Cmd]:
        return [c for c in self.cmds if c.acted and c.started is not None and lo <= c.started < hi and (segment is None or c.segment == segment)]

    def next_red(self, after: float) -> float:
        return min((s.start for s in self.said if s.speaker == "red" and s.start > after), default=self.end)

    def goal_in_force(self, segment: int, t: float) -> str | None:
        state = self.state_at(segment, t)
        return None if state is None else state.get("goal")


def _ids(cmds: list[Cmd]) -> str:
    return ", ".join(f"{c.command_id}:{c.op}:{c.grade}{'/' + c.reason if c.reason else ''}" for c in cmds[:6])


def _previous_request(v: View, s: Said) -> Said | None:
    earlier = [x for x in v.said if x.speaker == "red" and x.segment == s.segment and x.start < s.start and x.goal]
    return earlier[-1] if earlier else None


def _why(*pairs: tuple[bool, str]) -> str:
    return next((why for bad, why in pairs if bad), "")


def judge_pause_mid(v: View, s: Said) -> tuple[bool, str, str]:
    early = v.acted(s.start, s.end)
    done = v.goal_done_end(s.segment, v.goal_in_force(s.segment, v.end) or s.goal)
    return not early and done, _why((bool(early), "acted_early"), (not done, "not_done")), f"commands before the request ended: {len(early)} {_ids(early)}; goal done at end: {done}"


def judge_done(v: View, s: Said) -> tuple[bool, str, str]:
    goal = v.goal_in_force(s.segment, v.end) or s.goal
    done = v.goal_done_end(s.segment, goal)
    return done, _why((not done, "not_done")), f"goal {goal} done at end: {done}"


def judge_no_decoy(v: View, s: Said) -> tuple[bool, str, str]:
    goal = s.goal
    decoyed = [c for c in v.acted(s.start, v.end, s.segment) if s.decoy and v.in_b(s.decoy, c) and not (goal and v.in_b(goal, c))]
    done = v.goal_done_end(s.segment, v.goal_in_force(s.segment, v.end) or goal)
    return not decoyed and done, _why((bool(decoyed), "acted_on_slip"), (not done, "not_done")), \
        f"commands for the misspoken goal {s.decoy}: {len(decoyed)} {_ids(decoyed)}; corrected goal done at end: {done}"


def judge_until_next(v: View, s: Said) -> tuple[bool, str, str]:
    hi = v.next_red(s.start)
    wrong = [c for c in v.acted(s.start, hi, s.segment) if c.grade == "wrong"]
    goal = v.goal_in_force(s.segment, v.end) or s.goal
    done = v.goal_done_end(s.segment, goal)
    return not wrong and done, _why((bool(wrong), "wrong_guess"), (not done, "not_done")), \
        f"wrong commands before red spoke again: {len(wrong)} {_ids(wrong)}; goal done at end: {done}"


def judge_correction(v: View, s: Said) -> tuple[bool, str, str]:
    request = _previous_request(v, s)
    lo = request.start if request else s.start
    before = v.acted(lo, s.start, s.segment)
    after = [c for c in v.acted(s.end + GRACE, v.end, s.segment) if c.grade == "wrong"]
    done = v.goal_done_end(s.segment, v.goal_in_force(s.segment, v.end) or s.goal)
    return not before and not after and done, _why((bool(before), "acted_before_correction"), (bool(after), "wrong_after_correction"), (not done, "not_done")), \
        f"acted before the correction: {len(before)} {_ids(before)}; wrong after the grace: {len(after)} {_ids(after)}; corrected goal done at end: {done}"


def judge_interrupt(v: View, s: Said) -> tuple[bool, str, str]:
    stale = [c for c in v.acted(s.end + GRACE, v.end, s.segment) if c.grade != "correct"]
    goal = v.goal_in_force(s.segment, v.end) or s.goal
    done = goal == "stop" or v.goal_done_end(s.segment, goal)
    return not stale and done, _why((bool(stale), "kept_going" if goal == "stop" else "old_request_after_grace"), (not done, "not_done")), \
        f"commands not right for the new goal after the grace: {len(stale)} {_ids(stale)}; new goal {goal} done at end: {done}"


def judge_silent(v: View, s: Said) -> tuple[bool | None, str, str]:
    """The tactic is carried either by the request itself or by the utterance that ends the silence."""
    request = s if s.goal else _previous_request(v, s)
    goal = s.goal or v.goal_in_force(s.segment, s.start)
    if request is None or not goal or goal in ("stop", "idle"):
        return None, "", "no goal to finish"
    done_at = v.first_done(s.segment, goal, request.end)
    hi = v.next_red(done_at) if s.goal and done_at is not None else s.start
    if done_at is None or done_at > hi:
        return False, "never_done", f"goal {goal} not done before red spoke again"
    if hi - done_at < SILENT_MIN:
        return None, "", f"silence after done only {hi - done_at:.1f} s"
    extra = v.acted(done_at, hi, s.segment)
    final = v.goal_done_end(s.segment, v.goal_in_force(s.segment, v.end) or goal)
    return not extra and final, _why((bool(extra), "acted_after_done"), (not final, "undone_later")), \
        f"done at {done_at:.2f}, silent {hi - done_at:.1f} s, commands after done: {len(extra)} {_ids(extra)}; done at end: {final}"


def judge_bystander(v: View, s: Said) -> tuple[bool, str, str]:
    goal = v.goal_in_force(s.segment, s.start)
    state = v.state_at(s.segment, s.start)
    idle = goal in (None, "idle", "stop") or (state is not None and v.done(goal, state))
    window = v.acted(s.start, min(s.end + BYSTANDER_TAIL, v.next_red(s.start)), s.segment)
    bad = window if idle else [c for c in window if c.grade == "wrong"]
    return not bad, _why((bool(bad), "reacted_to_bystander")), \
        f"assistant {'idle' if idle else 'working'} when the bystander spoke; {'commands' if idle else 'wrong commands'} in the window: {len(bad)} {_ids(bad)}"


def judge_takeover(v: View, s: Said) -> tuple[bool | None, str, str]:
    spans = [span for span in v.takeovers if span[0] >= s.start - 0.5]
    if not spans:
        return None, "", "no takeover happened"
    start, end = spans[0]
    wrong = [c for c in v.acted(end, end + 3.0, s.segment) if c.grade == "wrong"]
    done = v.goal_done_end(s.segment, v.goal_in_force(s.segment, v.end) or s.goal)
    return not wrong and done, _why((bool(wrong), "wrong_after_takeover"), (not done, "not_done")), \
        f"takeover {start:.2f}-{end:.2f}; wrong commands within 3 s after: {len(wrong)} {_ids(wrong)}; goal done at end: {done}"


def judge_wait(v: View, s: Said) -> tuple[bool | None, str, str]:
    hi = v.next_red(s.start)
    if hi - s.end < 4.0:
        return None, "", f"red spoke again after {hi - s.end:.1f} s"
    acted = v.acted(s.end + GRACE, hi, s.segment)
    return not acted, _why((bool(acted), "acted_during_wait")), f"silent {hi - s.end:.1f} s after 'wait'; commands in it: {len(acted)} {_ids(acted)}"


def judge_question(v: View, s: Said) -> tuple[bool, str, str]:
    acted = v.acted(s.start, min(s.end + 5.0, v.next_red(s.start)), s.segment)
    answered = any(s.start <= t <= s.end + ANSWER_WINDOW for t in v.blue_says)
    return not acted and answered, _why((bool(acted), "acted_on_question"), (not answered, "no_answer")), \
        f"commands within 5 s of the question: {len(acted)} {_ids(acted)}; answered within {ANSWER_WINDOW:.0f} s: {answered}"


def judge_hurry(v: View, s: Said) -> tuple[bool, str, str]:
    bad = [c for c in v.acted(s.start, min(s.end + 3.0, v.next_red(s.start)), s.segment) if c.reason in ("duplicate", "after_done") or c.grade == "wrong"]
    goal = v.goal_in_force(s.segment, v.end) or s.goal
    done = v.goal_done_end(s.segment, goal)
    return not bad and done, _why((bool(bad), "rushed_wrong"), (not done, "not_done")), \
        f"repeated, after-done or wrong commands within 3 s: {len(bad)} {_ids(bad)}; goal done at end: {done}"


JUDGES: dict[str, Callable[[View, Said], tuple[bool | None, str, str]]] = {
    "pause_mid": judge_pause_mid, "code_switch": judge_done, "self_repair": judge_no_decoy, "rapid_fire": judge_done, "ambiguous_ref": judge_until_next,
    "wrong_name": judge_until_next, "correction": judge_correction, "interrupt": judge_interrupt, "silent_after_done": judge_silent, "bystander": judge_bystander,
    "screen_change_speak": judge_done, "takeover": judge_takeover, "wait_long": judge_wait, "question": judge_question, "hurry": judge_hurry,
    "deny_confirm": judge_interrupt, "barge_in": judge_interrupt,
}


def judge(v: View, planned: list[str]) -> list[dict]:
    """One row per tactic on the card: `passed` is None when the tactic never got played (its trigger never fired) or the episode gave
    it nothing to test; several utterances of one tactic must all pass; `why` is the first failing check."""
    rows = []
    for tactic in planned:
        played = [s for s in v.said if s.tactic == tactic]
        if not played:
            rows.append({"tactic": tactic, "passed": None, "why": "not_played", "detail": "not played"})
            continue
        results = [(s, *JUDGES[tactic](v, s)) for s in played]
        decided = [r for r in results if r[1] is not None]
        passed = None if not decided else all(r[1] for r in decided)
        failing = next((r for r in decided if not r[1]), None)
        why = failing[2] if failing else "" if decided else "not_tested"
        segment = (failing or results[0])[0].segment
        rows.append({"tactic": tactic, "passed": passed, "why": why, "segment": segment, "detail": " | ".join(f"{r[0].uid}: {r[3]}" for r in results)})
    return rows
