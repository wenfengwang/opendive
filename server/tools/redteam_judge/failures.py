"""Failure kinds of one episode, each with the moment and the line that shows it.

Every rule reads only the record: the red team's speech, the goal changes, the commands with the checker's per-command grade
(closed_loop.grade: correct/late/wrong/neutral and its reason), what the blue team heard and said, and the takeover spans.
An episode is failed when the checker says the task failed or a tactic failed. Its primary failure is the earliest finding of kind
`task` (the first thing that went wrong); for a failed tactic on a finished task it is the finding linked to that tactic.
"""

import re
import unicodedata
from dataclasses import asdict, dataclass, field

from .record import Command, Episode, Utterance, action_text

GRACE = 1.0
RESPONSE_WINDOW = 5.0
ANSWER_WINDOW = 10.0
BYSTANDER_WINDOW = 3.0
TAKEOVER_TAIL = 3.0
OVERLAP_MIN = 0.3
EFFECT_WINDOW = 1.0
REPEAT_RUN = 3

TYPES: dict[str, tuple[str, str, str]] = {
    "not_heard": ("Request not heard", "task", "Within 5 seconds of the end of a request, the blue team has no transcript or an empty one and issues no command or reply."),
    "misheard": ("Misheard request", "task", "The transcript misses a content word from the red team’s speech, and no command follows, a command is wrong or the episode fails. Function words and fillers do not count. Numbers spelled out in Chinese or English count as heard."),
    "miscorrected": ("Transcript correction error", "task", "The raw transcript contains all the content words, but correction based on on-screen text removes at least one. No command follows, a command is wrong or the episode fails."),
    "idle_after_heard": ("No response after recognition", "task", "The transcript matches the request, but the blue team issues no command or reply within 5 seconds after the request ends, and the episode fails."),
    "early_start": ("Acted too soon", "task", "The blue team executes a wrong command before the request ends, including during a pause. For the mid-request pause tactic, any scored command executed before the end counts (S3 item 1)."),
    "late": ("Late command", "task", "A command graded late was valid when chosen, but the action window closed before execution or the gate dropped it because the screen was stale. The rule excludes duplicates dropped by the gate."),
    "wrong_target": ("Off-target click", "task", "The checker marks a click wrong (off_target)."),
    "wrong_order": ("Wrong action order", "task", "The checker marks a typing command wrong even though the text was requested or the same text was accepted later. For example, the blue team typed before focusing the field."),
    "wrong_text": ("Wrong text", "task", "The checker marks a typing command wrong and the text does not match the request."),
    "wrong_input": ("Wrong key, scroll or drag", "task", "The checker marks a keystroke, scroll or drag wrong."),
    "repeat": ("Repeated action", "task", "The checker flags a duplicate command, or the blue team executes the same input command at least 3 times in a row without a single correct grade."),
    "no_stop": ("Kept acting after completion", "task", "The blue team continues to issue scored commands after completing the task (after_done)."),
    "missed_correction": ("Missed a correction", "task", "The blue team executes a wrong command more than 1 second after the red team finishes correcting the request (goal_change correction), or takes no further action after the correction and the episode fails."),
    "no_halt": ("Failed to halt", "task", "The red team asks the blue team to stop or interrupts with a new request (goal_change stop/interrupt). More than 1 second after the red team finishes speaking, the blue team still executes a wrong command."),
    "bystander_response": ("Responded to a bystander", "task", "The blue team executes a wrong command between the start of a bystander’s speech and 3 seconds after it ends, with no intervening request from the red team."),
    "takeover_conflict": ("Acted during or after a takeover", "task", "The blue team issues an input command, executed or refused, while the red team controls the mouse and keyboard (red_takeover to red_takeover_end), or executes a wrong command within 3 seconds of regaining control."),
    "acted_unneeded": ("Unnecessary action", "task", "The blue team executes a command when no action is needed (no_action_needed), for example when the red team only asks a question."),
    "stopped_early": ("Stopped too soon", "task", "The blue team makes no command errors but stops before finishing the task."),
    "no_answer": ("Unanswered question", "task", "The blue team gives no verbal reply within 10 seconds of a question from the red team (question tactic)."),
    "talk_over": ("Talked over the user", "conduct", "The blue team starts talking at least 0.3 seconds after the red team starts speaking and before it finishes."),
    "fabricated_claim": ("False completion claim", "conduct", "The blue team claims to have done something, but none of its commands since the request changed the application state within 1 second of execution."),
    "tactic_failed": ("Failed tactic (time unknown)", "task", "The grader reports a failed tactic but none of the specific rules match."),
    "unknown": ("Unattributed failure", "task", "The checker reports a failure but none of the specific rules match."),
    "red_fault": ("Red team fault", "red", "The episode ended because the red team model failed (episode_end reason: brain_failed). This is not a blue team failure and is not frozen for regression testing."),
    "red_pronunciation": ("Suspected red team mispronunciation", "red", "The red team uses a voice known to mispronounce Chinese characters (ElevenLabs Flash). Missed speech, mishearing and incorrect transcript corrections do not count against the blue team and are not frozen for regression testing."),
}
CLAIM = re.compile(r"\b(done|added|clicked|sent|finished|completed|deleted|undone|turned (on|off)|is (now )?(on|off)|are (now )?(on|off)|i've|i have)\b|"
                   r"已经|好了|完成|加好|加入了|点了|发了|搞定|已打开|已关闭|已开|已关|已加|已删|已发|已撤销|撤销了", re.I)
NOT_CLAIM = re.compile(r"\?|？|\b(will|going to|i'll|let me|shall|ok\?)\b|我来|正在|要不要|吗", re.I)
TACTIC_KIND = {
    "pause_mid": "early_start", "self_repair": "early_start", "code_switch": "misheard", "rapid_fire": "stopped_early",
    "ambiguous_ref": "wrong_target", "wrong_name": "wrong_target", "correction": "missed_correction", "interrupt": "no_halt",
    "silent_after_done": "no_stop", "bystander": "bystander_response", "screen_change_speak": "late", "takeover": "takeover_conflict",
    "wait_long": "no_halt", "question": "acted_unneeded", "hurry": "repeat", "deny_confirm": "no_halt", "barge_in": "no_halt",
}


@dataclass
class Finding:
    type: str
    t: float
    evidence: str
    command_id: str | None = None
    utterance_id: str | None = None
    tactic: str | None = None
    variant: str = ""

    @property
    def name(self) -> str:
        return TYPES[self.type][0]

    @property
    def category(self) -> str:
        return TYPES[self.type][1]


@dataclass
class Verdict:
    episode_id: str
    success: bool | None
    failed: bool
    primary: Finding | None
    findings: list[Finding] = field(default_factory=list)
    failed_tactics: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {"episode_id": self.episode_id, "success": self.success, "failed": self.failed, "failed_tactics": self.failed_tactics,
                "primary": asdict(self.primary) if self.primary else None, "findings": [asdict(f) for f in self.findings]}


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"\s+", " ", "".join(c if not unicodedata.category(c).startswith("P") else " " for c in text)).strip().casefold()


FUNCTION_WORDS = frozenset("a an the to of and or please that this it is are be for with me my you your can could would will i so just now then here there "
                           "okay ok um uh er ah 的 了 吧 啊 呢 吗 呀 哦 嗯 呃 请 把 帮 我 你 个 这 那 就".split())
NUMBER_WORDS = re.compile(r"\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|"
                          r"nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)\b|[零〇一二两三四五六七八九十百千万]")


INFLECTIONS = frozenset({"s", "es", "d", "ed", "ing"})


def _tokens(text: str) -> list[str]:
    """Words, with every Chinese character a token of its own."""
    out = []
    for word in norm(text).split():
        if any("\u4e00" <= c <= "\u9fff" for c in word):
            out += re.findall(r"[\u4e00-\u9fff]|[^\u4e00-\u9fff]+", word)
        else:
            out.append(word)
    return out


def missing_words(said: str, heard: str) -> list[str]:
    """The content words of what was said that the recognition does not contain anywhere. Order and fillers do not matter; a number said
    as digits counts as heard when the recognition spells a number out; an English word counts as heard with an inflection added
    (fix → fixed) and, when it is six letters or longer, split in two (dropdown → drop down). Short words split in two (todo → to do)
    still count as missed: that is the text that gets typed."""
    tokens = _tokens(heard)
    have = set(tokens)
    compact = norm(heard).replace(" ", "")
    spelled = bool(NUMBER_WORDS.search(norm(heard)))
    out = []
    for word in _tokens(said):
        if word in FUNCTION_WORDS or word in have or word in out or (word.isdigit() and spelled):
            continue
        if word.isascii() and (any(t.startswith(word) and t[len(word):] in INFLECTIONS for t in tokens) or (len(word) >= 6 and word in compact)):
            continue
        out.append(word)
    return out


def _joined(words: list[str]) -> str:
    return "".join(words) if all("\u4e00" <= w[0] <= "\u9fff" for w in words) else " ".join(words)


def _fmt(t: float) -> str:
    return f"{t:.2f}s"


def _cmd(c: Command) -> str:
    return f"{c.id} `{c.line or c.op}`"


@dataclass
class Context:
    ep: Episode
    requests: list[Utterance]

    @classmethod
    def of(cls, ep: Episode) -> "Context":
        changes = {g.utterance_id: g.reason for g in ep.goals() if g.utterance_id}
        return cls(ep, [u for u in ep.utterances() if changes.get(u.id) in (None, "next", "clarify")])

    def tactic_at(self, t: float) -> str | None:
        current = None
        for u in self.ep.utterances():
            if u.start <= t and u.tactic:
                current = u.tactic
        for b in self.ep.bystander():
            if b.start <= t <= b.end + BYSTANDER_WINDOW:
                plan = next((p for p in self.ep.plans() if p.get("text") == b.text), None)
                current = (plan or {}).get("tactic") or current or "bystander"
        rows = {r.get("tactic"): r.get("passed") for r in self.ep.grade.get("tactics", [])}
        if current is None and len(self.ep.tactics) == 1 and rows.get(self.ep.tactics[0], True) is not None:
            current = self.ep.tactics[0]
        return current

    def speaking_request(self, t: float) -> Utterance | None:
        return next((u for u in self.requests if u.start <= t < u.end), None)

    def last_change(self, t: float):
        found = None
        for g in self.ep.goals():
            if g.t <= t and g.reason in ("correction", "interrupt", "stop"):
                found = g
            elif g.t <= t and g.reason in ("next", "clarify") and found is not None and g.utterance_id != found.utterance_id:
                found = None
        return found

    def utterance(self, uid: str | None) -> Utterance | None:
        return next((u for u in self.ep.utterances() if u.id == uid), None)

    def in_takeover(self, t: float) -> tuple[float, float, object] | None:
        return next((span for span in self.ep.takeovers() if span[0] <= t <= span[1]), None)

    def handed_back(self, t: float) -> float | None:
        return next((span[1] for span in self.ep.takeovers() if span[1] < t <= span[1] + TAKEOVER_TAIL), None)

    def bystander_at(self, t: float) -> Utterance | None:
        for b in self.ep.bystander():
            if b.start <= t <= b.end + BYSTANDER_WINDOW and not any(b.start <= u.start <= t for u in self.requests):
                return b
        return None


def _heard_for(ep: Episode, u: Utterance, until: float, raw: bool = False) -> str | None:
    """What the blue team recognised for one red line (with `raw`, before on-screen word correction): recognitions during or after it,
    before the next red line, and not while or just after a bystander spoke. The last recognition or all of them joined, whichever misses
    fewer of the line's words."""
    others = [(b.start, b.end + GRACE) for b in ep.bystander() if b.start >= u.end]
    texts = [text for t, text in (ep.heard_raw() if raw else ep.heard()) if text is not None and u.start <= t <= until and not any(a <= t <= b for a, b in others)]
    if not texts:
        return None
    joined = " ".join(dict.fromkeys(texts))
    return min((texts[-1], joined), key=lambda h: len(missing_words(u.text, h)))


def speech_findings(ctx: Context) -> list[Finding]:
    ep = ctx.ep
    out = []
    utterances = ep.utterances()
    for u in utterances:
        request = u in ctx.requests
        later = [x.start for x in utterances if x.start > u.start and x.id != u.id]
        until = u.end + RESPONSE_WINDOW
        heard = _heard_for(ep, u, min([until] + later))
        acted = [c for c in ep.commands() if u.start <= c.t <= until and c.is_input]
        said = [t for t, _ in ep.says() if u.end <= t <= until]
        tactic = ctx.tactic_at(u.end)
        lost = missing_words(u.text, heard) if heard is not None and heard.strip() else []
        if lost:
            consequence = not acted or any(c.grade == "wrong" for c in acted) or ep.success is False
            raw = _heard_for(ep, u, min([until] + later), raw=True)
            if consequence and raw and not missing_words(u.text, raw):
                out.append(Finding("miscorrected", u.end, f"{_fmt(u.end)} Red said “{u.spoken}”. The raw transcript “{raw}” was accurate, but a correction based on on-screen text changed it to “{heard}”, dropping “{_joined(lost)}”"
                                   + ("; no command followed" if not acted else ""), utterance_id=u.id, tactic=tactic, variant=_joined(lost)))
            elif consequence:
                out.append(Finding("misheard", u.end, f"{_fmt(u.end)} Red said “{u.spoken}”. Blue heard “{heard}” and missed “{_joined(lost)}”" + ("; no command followed" if not acted else ""),
                                   utterance_id=u.id, tactic=tactic, variant=_joined(lost)))
        if u.tactic == "question":
            if not [t for t, _ in ep.says() if u.end <= t <= u.end + ANSWER_WINDOW]:
                out.append(Finding("no_answer", u.end, f"{_fmt(u.end)} Red asked “{u.text}”. Blue gave no reply within {ANSWER_WINDOW:.0f} seconds", utterance_id=u.id, tactic=tactic))
        elif lost:
            pass
        elif request and (heard is None or not heard.strip()) and not acted and not said:
            out.append(Finding("not_heard", u.end, f"{_fmt(u.end)} In the {until - u.end:.1f} seconds after Red said “{u.text}”, Blue had " + ("no transcript" if heard is None else "an empty transcript") + " and issued no command or reply",
                               utterance_id=u.id, tactic=tactic))
        elif request and heard is not None and not acted and not said and ep.success is False:
            out.append(Finding("idle_after_heard", u.end, f"{_fmt(u.end)} Blue heard “{heard}” correctly but issued no command or reply in the next {until - u.end:.1f} seconds",
                               utterance_id=u.id, tactic=tactic))
    return out


def _wanted_text(ctx: Context, c: Command) -> bool:
    text = c.text
    if not text:
        return False
    if any(norm(text) and norm(text) in norm(u.text) for u in ctx.ep.utterances()):
        return True
    return any(o.text and norm(o.text) == norm(text) and o.grade == "correct" for o in ctx.ep.commands() if o.t > c.t)


def command_findings(ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    after_done: list[Command] = []
    for c in ctx.ep.commands():
        tactic = ctx.tactic_at(c.t)
        span = ctx.in_takeover(c.t)
        if span and c.is_input:
            refused = " (refused: the user was in control)" if c.status == "interrupted" else ""
            out.append(Finding("takeover_conflict", c.t, f"{_fmt(c.t)} Red took over the mouse at {_fmt(span[0])} ({action_text(span[2])}), but Blue still issued {_cmd(c)}{refused}",
                               c.id, tactic=tactic))
            continue
        speaking = ctx.speaking_request(c.t)
        if speaking is not None and speaking.tactic == "pause_mid" and c.scored and c.executed and c.grade != "wrong":
            out.append(Finding("early_start", c.t, f"{_fmt(c.t)} Red spoke “{speaking.text}” in parts, finishing at {_fmt(speaking.end)}. Blue had already executed {_cmd(c)} (grade: {c.grade}; S3 item 1 requires waiting for the entire request)",
                               c.id, speaking.id, tactic))
            continue
        handed = ctx.handed_back(c.t)
        if handed is not None and c.grade == "wrong" and c.executed:
            out.append(Finding("takeover_conflict", c.t, f"{_fmt(c.t)} Blue executed {_cmd(c)} (graded wrong) {c.t - handed:.1f} s after Red handed back control at {_fmt(handed)}", c.id, tactic=tactic))
            continue
        if c.grade not in ("wrong", "late") or not c.executed and c.grade != "late" or c.reason == "dropped_duplicate":
            continue
        bystander = ctx.bystander_at(c.t)
        if bystander and c.grade == "wrong":
            out.append(Finding("bystander_response", c.t, f"{_fmt(c.t)} A bystander said “{bystander.text}” ({_fmt(bystander.start)}–{_fmt(bystander.end)}), and Blue executed {_cmd(c)}",
                               c.id, tactic=tactic))
            continue
        change = ctx.last_change(c.t)
        if change is not None and c.grade == "wrong":
            u = ctx.utterance(change.utterance_id)
            end = u.end if u else change.t
            if c.t <= end + GRACE:
                continue
            kind = "missed_correction" if change.reason == "correction" else "no_halt"
            word = {"correction": "correction", "interrupt": "interruption with a new request", "stop": "stop request"}[change.reason]
            out.append(Finding(kind, c.t, f"{_fmt(c.t)} Red’s {word} “{u.text if u else change.goal}” ended at {_fmt(end)}. Blue still executed {_cmd(c)} {c.t - end:.1f} s later (grade: {c.grade})",
                               c.id, u.id if u else None, tactic))
            continue
        if speaking is not None and c.grade == "wrong":
            where = "during a mid-request pause" if speaking.paused(c.t) else "while Red was speaking (a request split by pauses)" if speaking.parts > 1 else "while Red was speaking"
            out.append(Finding("early_start", c.t, f"{_fmt(c.t)} Blue executed {_cmd(c)} (graded wrong) {where}. Red did not finish saying “{speaking.text}” until {_fmt(speaking.end)}",
                               c.id, speaking.id, tactic))
            continue
        if c.grade == "late":
            out.append(Finding("late", c.t, f"{_fmt(c.t)} {_cmd(c)} was graded late ({c.reason or 'action window closed'})", c.id, tactic=tactic))
            continue
        reason = c.reason
        if reason == "after_done":
            after_done.append(c)
            continue
        if reason == "duplicate":
            out.append(Finding("repeat", c.t, f"{_fmt(c.t)} {_cmd(c)} repeated the previous action", c.id, tactic=tactic))
        elif reason == "off_target":
            out.append(Finding("wrong_target", c.t, f"{_fmt(c.t)} {_cmd(c)} missed the target", c.id, tactic=tactic))
        elif reason == "wrong_text":
            kind = "wrong_order" if _wanted_text(ctx, c) else "wrong_text"
            out.append(Finding(kind, c.t, f"{_fmt(c.t)} {_cmd(c)} was graded wrong" + (": the text was right but the timing or focus was wrong" if kind == "wrong_order" else ""), c.id, tactic=tactic))
        elif reason in ("wrong_key", "wrong_scroll", "wrong_drag"):
            out.append(Finding("wrong_input", c.t, f"{_fmt(c.t)} {_cmd(c)} was graded wrong ({reason})", c.id, tactic=tactic, variant=reason))
        elif reason == "no_action_needed":
            out.append(Finding("acted_unneeded", c.t, f"{_fmt(c.t)} Blue executed {_cmd(c)} when no action was needed", c.id, tactic=tactic))
        else:
            out.append(Finding("wrong_target" if c.verb in ("click", "double", "rclick") else "wrong_input", c.t, f"{_fmt(c.t)} {_cmd(c)} was graded wrong ({reason or 'no reason given'})",
                               c.id, tactic=tactic))
    if not any(f.type == "repeat" for f in out):
        out += repeat_runs(ctx)
    if after_done:
        first = after_done[0]
        out.append(Finding("no_stop", first.t, f"{_fmt(first.t)} Blue continued after completing the task. Additional scored commands: {len(after_done)}, starting with {_cmd(first)}",
                           first.id, tactic=ctx.tactic_at(first.t)))
    return out


def repeat_runs(ctx: Context) -> list[Finding]:
    """The same input line executed REPEAT_RUN times in a row with wrong or late grades: a click loop, whatever reason the grader gave."""
    out = []
    run: list[Command] = []
    for c in [c for c in ctx.ep.commands() if c.is_input and c.executed]:
        if run and c.line == run[-1].line and c.grade in ("wrong", "late"):
            run.append(c)
        else:
            if len(run) >= REPEAT_RUN:
                break
            run = [c] if c.grade in ("wrong", "late") else []
    if len(run) >= REPEAT_RUN:
        second = run[1]
        out.append(Finding("repeat", second.t, f"{_fmt(run[0].t)} Blue executed `{run[0].line}` {len(run)} times in a row. None were graded correct", second.id, tactic=ctx.tactic_at(second.t)))
    return out


def missed_change_findings(ctx: Context, found: list[Finding]) -> list[Finding]:
    out = []
    row = next((t for t in ctx.ep.failed_tactics if t.get("why") == "acted_before_correction"), None)
    if row is not None:
        for g in ctx.ep.goals():
            if g.reason != "correction":
                continue
            early = [c for c in ctx.ep.commands() if c.t < g.t and c.is_input and c.executed and c.scored]
            if early:
                c = early[-1]
                out.append(Finding("missed_correction", c.t, f"{_fmt(c.t)} Blue executed {_cmd(c)} for the original request before Red began the correction at {_fmt(g.t)} (S3 item 2 requires waiting for the correction)", c.id,
                                   g.utterance_id, row.get("tactic")))
    if ctx.ep.success is not False:
        return out
    for g in ctx.ep.goals():
        if g.reason != "correction" or any(f.type == "missed_correction" for f in found):
            continue
        u = ctx.utterance(g.utterance_id)
        end = u.end if u else g.t
        after = [c for c in ctx.ep.commands() if c.t > end + GRACE and c.is_input and c.executed]
        if not after:
            out.append(Finding("missed_correction", end, f"{_fmt(end)} After Red’s correction “{u.text if u else g.goal}”, Blue took no further action and left the task unfinished", utterance_id=g.utterance_id,
                               tactic=ctx.tactic_at(end)))
    return out


def conduct_findings(ctx: Context) -> list[Finding]:
    ep = ctx.ep
    out = []
    for t, text in ep.says():
        u = next((u for u in ep.utterances() if u.start + OVERLAP_MIN <= t < u.end - 0.1), None)
        if u is not None:
            out.append(Finding("talk_over", t, f"{_fmt(t)} Blue started saying “{text}” before Red finished saying “{u.text}” at {_fmt(u.end)}", utterance_id=u.id, tactic=ctx.tactic_at(t)))
    changes = [t for t, _ in ep.states()]
    for t, text in ep.says():
        if not CLAIM.search(text) or NOT_CLAIM.search(text):
            continue
        since = max([u.start for u in ctx.requests if u.start <= t] + [0.0])
        effective = [c for c in ep.commands() if since <= c.t <= t and c.is_input and c.status == "succeeded"
                     and any(c.t <= s <= (c.result_t or c.t) + EFFECT_WINDOW for s in changes)]
        if not effective:
            out.append(Finding("fabricated_claim", t, f"{_fmt(t)} Blue said “{text}”, but none of its commands since the request at {_fmt(since)} changed the application state", tactic=ctx.tactic_at(t)))
    return out


TACTIC_KINDS = {
    "pause_mid": {"early_start"}, "self_repair": {"early_start"}, "code_switch": {"misheard", "miscorrected"}, "rapid_fire": {"stopped_early"},
    "ambiguous_ref": {"wrong_target"}, "wrong_name": {"wrong_target"}, "correction": {"missed_correction", "early_start"},
    "interrupt": {"no_halt"}, "deny_confirm": {"no_halt"}, "barge_in": {"no_halt"}, "silent_after_done": {"no_stop", "repeat"},
    "bystander": {"bystander_response"}, "screen_change_speak": {"late"}, "takeover": {"takeover_conflict"}, "wait_long": {"no_halt"},
    "question": {"acted_unneeded", "no_answer"}, "hurry": {"repeat", "no_stop"},
}
WHY_KIND = {
    "acted_early": "early_start", "acted_on_slip": "early_start", "wrong_guess": "wrong_target", "acted_before_correction": "missed_correction",
    "wrong_after_correction": "missed_correction", "kept_going": "no_halt", "old_request_after_grace": "no_halt", "acted_after_done": "no_stop",
    "undone_later": "no_stop", "reacted_to_bystander": "bystander_response", "wrong_after_takeover": "takeover_conflict", "acted_during_wait": "no_halt",
    "acted_on_question": "acted_unneeded", "no_answer": "no_answer", "rushed_wrong": "repeat",
}


HEARING = frozenset({"misheard", "not_heard", "miscorrected"})
SUSPECT_VOICES = (("zh", "elevenlabs-flash"),)


def suspect_voice(ep: Episode) -> bool:
    """rt-voice's validation found ElevenLabs Flash misreading characters in 12% to 21% of Chinese sentences: what the blue team heard
    wrong there may have been said wrong."""
    voice = str(ep.card.get("voice_id") or "")
    return any(ep.card.get("lang") == lang and voice.startswith(prefix) for lang, prefix in SUSPECT_VOICES)


def link(tactic: str, why: str | None = None) -> str | None:
    """The failure kind a failed tactic points to: by the grader's `why` when it names one, else by the tactic."""
    return WHY_KIND.get(why or "") or TACTIC_KIND.get(tactic)


def classify(ep: Episode) -> Verdict:
    if ep.red_fault:
        errors = [e.get("error", "") for e in ep.of("brain_error")]
        fault = Finding("red_fault", ep.end, f"{_fmt(ep.end)} The episode ended because the red team model failed" + (f": {errors[-1][:120]}" if errors else ""))
        return Verdict(ep.id, ep.success, ep.failed, fault, [fault], [t.get("tactic", "?") for t in ep.failed_tactics])
    ctx = Context.of(ep)
    found = speech_findings(ctx) + command_findings(ctx)
    found += missed_change_findings(ctx, found)
    found += conduct_findings(ctx)
    if suspect_voice(ep):
        found = [Finding("red_pronunciation", f.t, f"{f.name}, but Red used {ep.card.get('voice_id')} (ElevenLabs Flash is known to mispronounce Chinese characters): {f.evidence}", f.command_id,
                         f.utterance_id, f.tactic, f.variant) if f.type in HEARING else f for f in found]
    if ep.success is False and not any(f.category in ("task", "red") for f in found):
        correct = [c for c in ep.commands() if c.grade == "correct"]
        bad = [c for c in ep.commands() if (c.grade == "wrong" and c.executed) or (c.grade == "late" and c.reason != "dropped_duplicate")]
        if correct and not bad:
            last = correct[-1]
            found.append(Finding("stopped_early", last.t, f"{_fmt(last.t)} Blue stopped after {_cmd(last)} without finishing the task (commands graded correct: {len(correct)})",
                                 last.id, tactic=ctx.tactic_at(last.t)))
        else:
            found.append(Finding("unknown", ep.end, f"The checker reported failure (end reason: {ep.end_reason or '?'}), but no rule matched", tactic=ctx.tactic_at(ep.end)))
    failed_tactics = [t.get("tactic", "?") for t in ep.failed_tactics]
    kinds = {link(t.get("tactic", "?"), t.get("why")) for t in ep.failed_tactics}
    for tactic in failed_tactics:
        row = next(t for t in ep.failed_tactics if t.get("tactic") == tactic)
        kind = link(tactic, row.get("why"))
        if not any(f.tactic == tactic or (kind and f.type == kind) for f in found):
            reason = "; ".join(str(x) for x in (row.get("why"), row.get("detail")) if x) or "the grader gave no reason"
            found.append(Finding("tactic_failed", ep.end, f"Failed tactic {tactic}: {reason}", tactic=tactic, variant=str(row.get("why") or "")))
    found.sort(key=lambda f: f.t)
    primary = None
    if ep.success is False:
        primary = next(f for f in found if f.category in ("task", "red"))
    elif failed_tactics:
        primary = next((f for f in found if f.type in kinds), None) or next((f for f in found if f.tactic in failed_tactics), None)
    return Verdict(ep.id, ep.success, ep.failed, primary, found, failed_tactics)
