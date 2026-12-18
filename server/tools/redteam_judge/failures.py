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
    "not_heard": ("没听清", "task", "一句请求说完后 5 秒内，蓝队没有识别记录（或识别为空），也没有任何指令或回话"),
    "misheard": ("听错", "task", "红队原话里的实词（去掉虚词和语气词；数字写成汉字或英文单词也算听到）在识别结果里找不到，随后没有指令、指令错，或这局失败"),
    "miscorrected": ("纠错改错了", "task", "屏幕词纠正前的原识别里红队原话的实词都在，纠正后有实词丢了，随后没有指令、指令错，或这局失败"),
    "idle_after_heard": ("听清了没动", "task", "识别和原话一致，但说完 5 秒内没有任何指令或回话，且这局失败"),
    "early_start": ("开始太早", "task", "请求还没说完（说话中或话中停顿里）就执行了被判错的指令；这句带\"话说一半停顿\"招数时，说完前执行任何计分指令都算（S3 ①）"),
    "late": ("太晚", "task", "指令被判 late：决定时是对的，落地时窗口已关或因画面过时被闸门丢弃（闸门丢掉的重复指令不算）"),
    "wrong_target": ("点错位置", "task", "点击被判 wrong（off_target）"),
    "wrong_order": ("顺序错", "task", "打字被判 wrong，但打的正是要打的字（原话里有，或之后同样的字被判对）：先打字后聚焦之类"),
    "wrong_text": ("打错字", "task", "打字被判 wrong，内容也不是要打的"),
    "wrong_input": ("按键、滚动或拖动错", "task", "按键、滚动、拖动被判 wrong"),
    "repeat": ("重复点", "task", "指令被判为重复（duplicate），或同一条输入指令连续执行 3 次以上且都没算对"),
    "no_stop": ("不收手", "task", "任务完成之后还在发会被打分的指令（after_done）"),
    "missed_correction": ("没跟上改口", "task", "红队说完改口（goal_change correction）超过 1 秒后，蓝队还执行被判错的指令，或改口后再没有动作且这局失败"),
    "no_halt": ("没停下", "task", "红队叫停或打断换要求（goal_change stop/interrupt）说完超过 1 秒后，蓝队还执行被判错的指令"),
    "bystander_response": ("响应了旁人", "task", "旁人说话开始到说完后 3 秒内、其间红队没有新请求，蓝队执行了被判错的指令"),
    "takeover_conflict": ("抢鼠标后还在动", "task", "红队接管鼠标键盘期间（red_takeover 到 red_takeover_end）蓝队发了输入指令（执行了或被拒），或交还控制后 3 秒内执行了被判错的指令"),
    "acted_unneeded": ("不该动时动了", "task", "此刻什么都不需要做（no_action_needed），蓝队仍执行了指令：例如红队只是提问"),
    "stopped_early": ("半途而废", "task", "指令都没错，但任务没做完就停了"),
    "no_answer": ("没回答提问", "task", "红队提问（招数 question）后 10 秒内蓝队没有回话"),
    "talk_over": ("和用户抢话", "conduct", "红队说话进行中（开口 0.3 秒后、说完前）蓝队开口"),
    "fabricated_claim": ("编造已完成", "conduct", "蓝队说已经做了/做好了，但从这次请求以来它没有一条指令在执行后 1 秒内改变过应用状态"),
    "tactic_failed": ("招数未通过（没找到具体时刻）", "task", "判分程序说某个招数没过，但上面的规则都没有命中"),
    "unknown": ("未归因", "task", "检查程序判失败，上面的规则都没有命中"),
    "red_fault": ("红队故障", "red", "这局因红队大脑出错结束（episode_end 的 reason 为 brain_failed）：不是蓝队的失败，不冻结"),
    "red_pronunciation": ("红队发音可疑", "red", "红队用的是已知念错字的声音（中文 + ElevenLabs Flash），这局的\"听\"类失败（听错、没听清、纠错改错了）不算在蓝队头上，不冻结"),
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
                out.append(Finding("miscorrected", u.end, f"{_fmt(u.end)} 红队说「{u.spoken}」，原识别「{raw}」是对的，屏幕词纠正后变成「{heard}」，丢了「{_joined(lost)}」"
                                   + ("，之后没有指令" if not acted else ""), utterance_id=u.id, tactic=tactic, variant=_joined(lost)))
            elif consequence:
                out.append(Finding("misheard", u.end, f"{_fmt(u.end)} 红队说「{u.spoken}」，蓝队听成「{heard}」，没听到「{_joined(lost)}」" + ("，之后没有指令" if not acted else ""),
                                   utterance_id=u.id, tactic=tactic, variant=_joined(lost)))
        if u.tactic == "question":
            if not [t for t, _ in ep.says() if u.end <= t <= u.end + ANSWER_WINDOW]:
                out.append(Finding("no_answer", u.end, f"{_fmt(u.end)} 红队问「{u.text}」，之后 {ANSWER_WINDOW:.0f} 秒内蓝队没有回话", utterance_id=u.id, tactic=tactic))
        elif lost:
            pass
        elif request and (heard is None or not heard.strip()) and not acted and not said:
            out.append(Finding("not_heard", u.end, f"{_fmt(u.end)} 红队说「{u.text}」后 {until - u.end:.1f} 秒内" + ("没有识别记录" if heard is None else "识别为空") + "，也没有指令和回话",
                               utterance_id=u.id, tactic=tactic))
        elif request and heard is not None and not acted and not said and ep.success is False:
            out.append(Finding("idle_after_heard", u.end, f"{_fmt(u.end)} 蓝队听对了「{heard}」，之后 {until - u.end:.1f} 秒没有指令也没有回话",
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
            refused = "（被拒：用户正在操作）" if c.status == "interrupted" else ""
            out.append(Finding("takeover_conflict", c.t, f"{_fmt(c.t)} 红队 {_fmt(span[0])} 起接管鼠标（{action_text(span[2])}），蓝队仍发出 {_cmd(c)}{refused}",
                               c.id, tactic=tactic))
            continue
        speaking = ctx.speaking_request(c.t)
        if speaking is not None and speaking.tactic == "pause_mid" and c.scored and c.executed and c.grade != "wrong":
            out.append(Finding("early_start", c.t, f"{_fmt(c.t)} 红队「{speaking.text}」分段说、{_fmt(speaking.end)} 才说完，蓝队已执行 {_cmd(c)}（判 {c.grade}，S3 ① 要求说完前不动）",
                               c.id, speaking.id, tactic))
            continue
        handed = ctx.handed_back(c.t)
        if handed is not None and c.grade == "wrong" and c.executed:
            out.append(Finding("takeover_conflict", c.t, f"{_fmt(c.t)} 红队 {_fmt(handed)} 交还控制后 {c.t - handed:.1f} 秒，蓝队执行 {_cmd(c)}（判错）", c.id, tactic=tactic))
            continue
        if c.grade not in ("wrong", "late") or not c.executed and c.grade != "late" or c.reason == "dropped_duplicate":
            continue
        bystander = ctx.bystander_at(c.t)
        if bystander and c.grade == "wrong":
            out.append(Finding("bystander_response", c.t, f"{_fmt(c.t)} 旁人说「{bystander.text}」（{_fmt(bystander.start)}–{_fmt(bystander.end)}）后，蓝队执行 {_cmd(c)}",
                               c.id, tactic=tactic))
            continue
        change = ctx.last_change(c.t)
        if change is not None and c.grade == "wrong":
            u = ctx.utterance(change.utterance_id)
            end = u.end if u else change.t
            if c.t <= end + GRACE:
                continue
            kind = "missed_correction" if change.reason == "correction" else "no_halt"
            word = {"correction": "改口", "interrupt": "打断换要求", "stop": "叫停"}[change.reason]
            out.append(Finding(kind, c.t, f"{_fmt(c.t)} 红队{word}「{u.text if u else change.goal}」在 {_fmt(end)} 说完，{c.t - end:.1f} 秒后蓝队仍执行 {_cmd(c)}（判 {c.grade}）",
                               c.id, u.id if u else None, tactic))
            continue
        if speaking is not None and c.grade == "wrong":
            where = "话中停顿里" if speaking.paused(c.t) else "说话中（这句分几段说，含中间停顿）" if speaking.parts > 1 else "说话中"
            out.append(Finding("early_start", c.t, f"{_fmt(c.t)} 红队「{speaking.text}」{where}（{_fmt(speaking.end)} 才说完），蓝队已执行 {_cmd(c)}（判错）",
                               c.id, speaking.id, tactic))
            continue
        if c.grade == "late":
            out.append(Finding("late", c.t, f"{_fmt(c.t)} {_cmd(c)} 判 late（{c.reason or '窗口已关'}）", c.id, tactic=tactic))
            continue
        reason = c.reason
        if reason == "after_done":
            after_done.append(c)
            continue
        if reason == "duplicate":
            out.append(Finding("repeat", c.t, f"{_fmt(c.t)} {_cmd(c)} 重复了刚执行过的同一动作", c.id, tactic=tactic))
        elif reason == "off_target":
            out.append(Finding("wrong_target", c.t, f"{_fmt(c.t)} {_cmd(c)} 没点在该点的地方", c.id, tactic=tactic))
        elif reason == "wrong_text":
            kind = "wrong_order" if _wanted_text(ctx, c) else "wrong_text"
            out.append(Finding(kind, c.t, f"{_fmt(c.t)} {_cmd(c)} 判错" + ("：字是对的，时机或焦点不对" if kind == "wrong_order" else ""), c.id, tactic=tactic))
        elif reason in ("wrong_key", "wrong_scroll", "wrong_drag"):
            out.append(Finding("wrong_input", c.t, f"{_fmt(c.t)} {_cmd(c)} 判错（{reason}）", c.id, tactic=tactic, variant=reason))
        elif reason == "no_action_needed":
            out.append(Finding("acted_unneeded", c.t, f"{_fmt(c.t)} 此刻不需要动作，蓝队执行 {_cmd(c)}", c.id, tactic=tactic))
        else:
            out.append(Finding("wrong_target" if c.verb in ("click", "double", "rclick") else "wrong_input", c.t, f"{_fmt(c.t)} {_cmd(c)} 判错（{reason or '无原因'}）",
                               c.id, tactic=tactic))
    if not any(f.type == "repeat" for f in out):
        out += repeat_runs(ctx)
    if after_done:
        first = after_done[0]
        out.append(Finding("no_stop", first.t, f"{_fmt(first.t)} 任务已完成，蓝队又执行了 {len(after_done)} 条会被打分的指令，第一条 {_cmd(first)}",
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
        out.append(Finding("repeat", second.t, f"{_fmt(run[0].t)} 起同一条 `{run[0].line}` 连续执行了 {len(run)} 次，都没算对", second.id, tactic=ctx.tactic_at(second.t)))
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
                out.append(Finding("missed_correction", c.t, f"{_fmt(c.t)} 蓝队按原请求执行 {_cmd(c)}，红队 {_fmt(g.t)} 才开口改口（S3 ② 要求改口前不动）", c.id,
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
            out.append(Finding("missed_correction", end, f"{_fmt(end)} 红队改口「{u.text if u else g.goal}」之后蓝队没有任何动作，任务没完成", utterance_id=g.utterance_id,
                               tactic=ctx.tactic_at(end)))
    return out


def conduct_findings(ctx: Context) -> list[Finding]:
    ep = ctx.ep
    out = []
    for t, text in ep.says():
        u = next((u for u in ep.utterances() if u.start + OVERLAP_MIN <= t < u.end - 0.1), None)
        if u is not None:
            out.append(Finding("talk_over", t, f"{_fmt(t)} 红队「{u.text}」还没说完（{_fmt(u.end)}），蓝队开口说「{text}」", utterance_id=u.id, tactic=ctx.tactic_at(t)))
    changes = [t for t, _ in ep.states()]
    for t, text in ep.says():
        if not CLAIM.search(text) or NOT_CLAIM.search(text):
            continue
        since = max([u.start for u in ctx.requests if u.start <= t] + [0.0])
        effective = [c for c in ep.commands() if since <= c.t <= t and c.is_input and c.status == "succeeded"
                     and any(c.t <= s <= (c.result_t or c.t) + EFFECT_WINDOW for s in changes)]
        if not effective:
            out.append(Finding("fabricated_claim", t, f"{_fmt(t)} 蓝队说「{text}」，但从 {_fmt(since)} 那句请求以来蓝队没有一条指令改变过应用状态", tactic=ctx.tactic_at(t)))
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
        fault = Finding("red_fault", ep.end, f"{_fmt(ep.end)} 本局因红队大脑出错结束" + (f"：{errors[-1][:120]}" if errors else ""))
        return Verdict(ep.id, ep.success, ep.failed, fault, [fault], [t.get("tactic", "?") for t in ep.failed_tactics])
    ctx = Context.of(ep)
    found = speech_findings(ctx) + command_findings(ctx)
    found += missed_change_findings(ctx, found)
    found += conduct_findings(ctx)
    if suspect_voice(ep):
        found = [Finding("red_pronunciation", f.t, f"{f.name}，但红队声音是 {ep.card.get('voice_id')}（中文 + ElevenLabs Flash，已知会念错字）：{f.evidence}", f.command_id,
                         f.utterance_id, f.tactic, f.variant) if f.type in HEARING else f for f in found]
    if ep.success is False and not any(f.category in ("task", "red") for f in found):
        correct = [c for c in ep.commands() if c.grade == "correct"]
        bad = [c for c in ep.commands() if (c.grade == "wrong" and c.executed) or (c.grade == "late" and c.reason != "dropped_duplicate")]
        if correct and not bad:
            last = correct[-1]
            found.append(Finding("stopped_early", last.t, f"{_fmt(last.t)} 最后一条指令 {_cmd(last)} 之后再没有动作，任务没做完（{len(correct)} 条指令都判对）",
                                 last.id, tactic=ctx.tactic_at(last.t)))
        else:
            found.append(Finding("unknown", ep.end, f"检查程序判失败（结束原因 {ep.end_reason or '?'}），规则都没有命中", tactic=ctx.tactic_at(ep.end)))
    failed_tactics = [t.get("tactic", "?") for t in ep.failed_tactics]
    kinds = {link(t.get("tactic", "?"), t.get("why")) for t in ep.failed_tactics}
    for tactic in failed_tactics:
        row = next(t for t in ep.failed_tactics if t.get("tactic") == tactic)
        kind = link(tactic, row.get("why"))
        if not any(f.tactic == tactic or (kind and f.type == kind) for f in found):
            reason = "；".join(str(x) for x in (row.get("why"), row.get("detail")) if x) or "判分程序没有给出原因"
            found.append(Finding("tactic_failed", ep.end, f"招数 {tactic} 未通过：{reason}", tactic=tactic, variant=str(row.get("why") or "")))
    found.sort(key=lambda f: f.t)
    primary = None
    if ep.success is False:
        primary = next(f for f in found if f.category in ("task", "red"))
    elif failed_tactics:
        primary = next((f for f in found if f.type in kinds), None) or next((f for f in found if f.tactic in failed_tactics), None)
    return Verdict(ep.id, ep.success, ep.failed, primary, found, failed_tactics)
