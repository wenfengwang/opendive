"""Mail tasks."""

from ..tasks import Action, Click, Key, Obs, norm
from .core import A, Goal, L, S, V, answer, fill, in_app, reveal, seq, spec

UNREAD = ("m01", "m02", "m03", "m08", "m14")


def M(o: Obs) -> dict:
    return S(o, "mail")


def row(mid: str) -> str:
    return f"mail.row_{mid}"


def is_open(o: Obs, mid: str) -> bool:
    s = M(o)
    return s["view"] == "msg" and s["open"] == mid and not s["loading"]


def at_row(o: Obs, mid: str) -> list[Action] | None:
    """None when the row of `mid` is on screen; otherwise the way to it (its folder, or scrolling the list)."""
    s = M(o)
    if s["loading"]:
        return []
    if s["view"] != "msg" and mid in s["list"]:
        return None if row(mid) in o.rects else reveal(o, "mail.list", s["list"], mid, row)
    return [Click((f"mail.folder_{s['msgs'][mid]['f']}",))] + ([Click(("mail.back",))] if s["view"] == "msg" else [])


def opened(mid: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = M(o)
        if s["view"] == "msg" and s["open"] == mid:
            return []
        nav = at_row(o, mid)
        return nav if nav is not None else [Click((row(mid),))]

    return Goal(lambda o: is_open(o, mid), in_app("mail", step))


OPS = {"archive": ("m_archive", "h_archive", "tb_archive", "e"), "delete": ("m_delete", "h_delete", "tb_delete", "#"),
       "star": ("m_star", "star", None, "s"), "read": ("m_unread", "h_read", "tb_unread", None)}


def act(mid: str, op: str, done) -> Goal:
    in_msg, in_list, for_ticked, key = OPS[op]

    def step(o: Obs) -> list[Action]:
        s = M(o)
        if s["view"] == "msg" and s["open"] == mid:
            if s["loading"]:
                return []
            return [Click((f"mail.{in_msg}",))] + ([Key((key,))] if key else [])
        nav = at_row(o, mid)
        if nav is not None:
            return nav
        out: list[Action] = [Click((f"mail.{in_list}_{mid}",))]
        if for_ticked:
            out += [Click((f"mail.{for_ticked}",))] if s["sel"] == [mid] else [Click((f"mail.cb_{mid}",))]
        return out + [Click((row(mid),))]

    return Goal(done, in_app("mail", step))


def archived(mid: str) -> Goal:
    return act(mid, "archive", lambda o: M(o)["msgs"][mid]["f"] == "archive")


def trashed(mid: str) -> Goal:
    return act(mid, "delete", lambda o: M(o)["msgs"][mid]["f"] == "trash")


def starred(mid: str) -> Goal:
    return act(mid, "star", lambda o: M(o)["msgs"][mid]["s"])


def unread(mid: str) -> Goal:
    return act(mid, "read", lambda o: not M(o)["msgs"][mid]["r"])


def to_inbox(mid: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = M(o)
        snack = s.get("snack")
        if snack and snack.get("action"):
            return [Click(("mail.snack_action",))]
        if s["view"] == "msg" and s["open"] == mid:
            return [] if s["loading"] else [Click(("mail.m_inbox",))]
        nav = at_row(o, mid)
        return nav if nav is not None else [Click((row(mid),))]

    return Goal(lambda o: M(o)["msgs"][mid]["f"] == "inbox", in_app("mail", step))


def compose_for(o: Obs, mode: str, ref: str | None, opener: Goal | None) -> list[Action] | None:
    """None when the compose window is open for (`mode`, `ref`); otherwise the way to open it."""
    s = M(o)
    c = s["compose"]
    if c is not None and c["mode"] == mode and c["ref"] == ref:
        return None
    if c is not None:
        return [Click(("mail.c_discard",))]
    if mode == "new":
        return [Click(("mail.compose_btn",)), Key(("c",))]
    if mode == "draft":
        nav = at_row(o, ref)
        return nav if nav is not None else [Click((row(ref),))]
    if not opener.done(o):
        return opener.step(o)
    return [Click((f"mail.{mode}",)), Key((mode[0],))]


def recipient(o: Obs, email: str, typed: str) -> list[Action] | None:
    c = M(o)["compose"]
    if email in c["to"]:
        return None
    if email in c["ac"]:
        return [Click((f"mail.c_ac_{email}",))] + ([Key(("enter",))] if c["ac"][0] == email else [])
    out = fill(o, "mail.c_to", c["typed"], typed)
    return out if out is not None else []


def sent(lg: L, mode: str, ref: str | None, to: tuple[str, ...] = (), subject: str | None = None, body: str | None = None, att: tuple[tuple[str, str], ...] = (),
         opener: Goal | None = None) -> Goal:
    emails = tuple(lg.email(p) for p in to)

    def ok(x: dict) -> bool:
        return (x["mode"] == mode and (ref is None or x["ref"] == ref) and all(e in x["to"] for e in emails)
                and (subject is None or norm(x["subject"]) == norm(subject)) and (body is None or norm(body) in norm(x["body"]))
                and all(n in x["att"] for _, n in att))

    def step(o: Obs) -> list[Action]:
        nav = compose_for(o, mode, ref, opener)
        if nav is not None:
            return nav
        s = M(o)
        c = s["compose"]
        if s.get("picker") is not None:
            todo = [i for i, n in att if n not in c["att"] and i not in s["picker"]]
            if not todo:
                return [Click(("mail.pick_ok",))]
            shown = [Click((f"mail.pick_{i}",)) for i in todo if f"mail.pick_{i}" in o.rects]
            return shown or reveal(o, "mail.picker_list", s["pickerList"], todo[0], lambda i: f"mail.pick_{i}")
        for p, e in zip(to, emails):
            r = recipient(o, e, lg.first(p))
            if r is not None:
                return r
        if subject is not None:
            r = fill(o, "mail.c_subject", c["subject"], subject)
            if r is not None:
                return r
        if body is not None:
            r = fill(o, "mail.c_body", c["body"], body, exact=False)
            if r is not None:
                return r
        if any(n not in c["att"] for _, n in att):
            return [Click(("mail.c_attach",))]
        return [Click(("mail.c_send",))]

    return Goal(lambda o: any(ok(x) for x in M(o)["sent"]), in_app("mail", step))


def searched(want: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = M(o)
        if s["view"] == "search" and norm(s["query"]) == norm(want):
            return []
        r = fill(o, "mail.search", s["qtext"], want)
        return r if r is not None else [Key(("enter",))]

    return Goal(lambda o: M(o)["view"] == "search" and norm(M(o)["query"]) == norm(want) and not M(o)["loading"], in_app("mail", step))


def folder(name: str) -> Goal:
    return Goal(lambda o: M(o)["view"] == "list" and M(o)["folder"] == name and not M(o)["loading"], in_app("mail", lambda o: [Click((f"mail.folder_{name}",))]))


def note_click(o: Obs, app: str, title: str) -> list[Action]:
    return [Click((f"os.note_{n['id']}",)) for n in o.state["os"]["notes"] if n["app"] == app and n["title"] == title]


def asks(lg: L) -> dict:
    op = lambda mid: (lambda o: is_open(o, mid))
    inbox = lambda o: M(o)["view"] == "list" and M(o)["folder"] == "inbox"
    return {
        "review": A(lg, "What time is the design review?", "设计评审几点开始？", ("3:30", "15:30", "three thirty", "half past three"), ("3:30", "15:30", "三点半", "3点半"),
                    "Lisa's email about the design review (opened)", "李娜那封设计评审的邮件（打开后）", op("m01")),
        "room": A(lg, "Which room is the design review in?", "设计评审在哪个会议室？", ("4B",), ("4B",), "Lisa's email about the design review (opened)", "李娜那封设计评审的邮件（打开后）", op("m01")),
        "flight": A(lg, "What's my flight confirmation code?", "我的航班确认码是多少？", ("QX7P2M",), ("QX7P2M",), "the SkyAir email (opened)", "天航航空的邮件（打开后）", op("m06")),
        "invoice": A(lg, "How much is the Contoso invoice?", "康拓云那张账单多少钱？", ("1,240", "1240"), ("8,680", "8680"), "the Contoso invoice email (opened)", "康拓云账单邮件（打开后）", op("m04")),
        "offsite": A(lg, "Where is the offsite?", "团建在哪里？", ("Lakeview Lodge", "Lakeview"), ("湖景山庄",), "Tom's offsite email (opened)", "王强的团建邮件（打开后）", op("m05")),
        "unread": A(lg, "How many unread emails do I have?", "我有几封未读邮件？", ("5", "five"), ("5", "五"), "the Inbox count in the sidebar", "左侧收件箱旁边的数字", inbox),
        "dinner": A(lg, "Where are we having dinner on Thursday?", "周四在哪儿吃饭？", ("Luigi's", "Luigi"), ("路易吉",), "Maya's email (opened)", "张敏的邮件（打开后）", op("m03")),
        "badge": A(lg, "What's my conference badge number?", "我的大会胸牌编号是多少？", ("1187",), ("1187",), "Ken's badge email from last week (scrolled down, opened)", "赵磊上周关于胸牌的邮件（往下翻，打开后）", op("m20")),
        "omar": A(lg, "What does Omar want?", "周杰要什么？", ("Q4 report", "report"), ("第四季度报告", "报告"), "Omar's email (opened)", "周杰的邮件（打开后）", op("m08")),
        "top": A(lg, "Who sent the newest email?", "最新一封邮件是谁发的？", ("Lisa", "Lisa Park"), ("李娜",), "the first row of the inbox", "收件箱第一行", inbox),
    }


@spec("mail_open", "1", ("mail",))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", say=lg("Open the email from Lisa about the design review.", "打开李娜那封关于设计评审的邮件。"), goal=opened("m01"),
                variants=[V(lg, "maya", "Actually, open Maya's email instead.", "算了，打开张敏那封吧。", opened("m03")),
                          V(lg, "invoice", "No, I meant the invoice from Contoso.", "不对，我是说康拓云的账单。", opened("m04"))],
                asks=[k["review"], k["room"], k["top"]])


@spec("mail_archive", "1", ("mail", "hover"))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", say=lg("Archive the Cloudly newsletter.", "把云朵周刊那封邮件归档。"), goal=archived("m02"),
                variants=[V(lg, "delete", "Actually, just delete it.", "算了，直接删掉吧。", trashed("m02")),
                          V(lg, "codehub", "Wait, archive the CodeHub one instead.", "等等，改成归档 CodeHub 那封。", archived("m12"))],
                asks=[k["unread"], k["top"]])


@spec("mail_star", "1", ("mail",))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", say=lg("Star Tom's email about the offsite.", "给王强那封团建的邮件加星标。"), goal=starred("m05"),
                variants=[V(lg, "lisa", "Sorry, I meant Lisa's design review email.", "说错了，是李娜那封设计评审的。", starred("m01")),
                          V(lg, "flight", "Star the flight confirmation too.", "航班确认那封也加个星标。", Goal(lambda o: M(o)["msgs"]["m05"]["s"] and M(o)["msgs"]["m06"]["s"], starred("m06").step))],
                asks=[k["offsite"], k["unread"]])


@spec("mail_mark_unread", "1", ("mail", "hover"))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", say=lg("Mark the Contoso invoice email as unread.", "把康拓云账单那封邮件标为未读。"), goal=unread("m04"),
                variants=[V(lg, "ken", "No, mark Ken's launch checklist as unread.", "不对，把赵磊的上线检查清单标为未读。", unread("m07")),
                          V(lg, "star", "Actually, star it instead.", "算了，改成加星标。", starred("m04"))],
                asks=[k["invoice"], k["unread"]])


@spec("mail_delete", "1", ("mail", "hover"))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", say=lg("Delete the new sign-in security alert.", "把那封新登录的安全提醒删了。"), goal=trashed("m13"),
                variants=[V(lg, "archive", "Hmm, archive it instead.", "嗯，还是归档吧。", archived("m13")),
                          V(lg, "bank", "Delete the bank statement email too.", "银行账单那封也删了。", Goal(lambda o: M(o)["msgs"]["m13"]["f"] == "trash" and M(o)["msgs"]["m17"]["f"] == "trash", trashed("m17").step))],
                asks=[k["unread"], k["top"]])


@spec("mail_reply", "4-9", ("mail", "click_type"))
def _(lg: L):
    k = asks(lg)
    text = lg("Sounds good, see you Thursday!", "好的，周四见！")
    return dict(app="mail", say=lg("Reply to Maya's email and say: sounds good, see you Thursday.", "回复张敏的邮件，说：好的，周四见。"),
                goal=sent(lg, "reply", "m03", ("maya",), body=text, opener=opened("m03")),
                variants=[V(lg, "cant", "Actually, tell her I can't make it this week.", "算了，告诉她这周去不了。", sent(lg, "reply", "m03", ("maya",), body=lg("I can't make it this week", "这周去不了"), opener=opened("m03"))),
                          V(lg, "lisa", "Wait, reply to Lisa instead and say I'll be there.", "等等，改成回复李娜，说我会到。", sent(lg, "reply", "m01", ("lisa",), body=lg("I'll be there", "我会到"), opener=opened("m01")))],
                asks=[k["dinner"], k["top"]])


@spec("mail_search", "2-3", ("mail", "search", "click_type"))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", say=lg("Search my email for invoice.", "在邮箱里搜索账单。"), goal=searched(lg("invoice", "账单")),
                variants=[V(lg, "flight", "Search for flight instead.", "改成搜索航班。", searched(lg("flight", "航班"))),
                          V(lg, "lisa", "Actually, search for Lisa.", "算了，搜李娜。", searched(lg("Lisa", "李娜")))],
                asks=[k["unread"], k["invoice"]])


@spec("mail_find_hotel", "2-3", ("mail", "scroll"))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", say=lg("Find the hotel booking confirmation and open it.", "找到那封酒店预订确认邮件并打开。"), goal=opened("m22"),
                variants=[V(lg, "badge", "No, open Ken's email about the conference badge.", "不对，打开赵磊那封大会胸牌的邮件。", opened("m20")),
                          V(lg, "flight", "Actually I need the flight one.", "其实我要的是航班那封。", opened("m06"))],
                asks=[k["badge"], A(lg, "When do I check in at the hotel?", "酒店哪天入住？", ("December 18", "Dec 18", "18th", "Friday"), ("12月18日", "18日", "周五"),
                                     "the hotel booking email (opened)", "酒店预订邮件（打开后）", lambda o: is_open(o, "m22"))])


@spec("mail_compose", "4-9", ("mail", "click_type", "autocomplete"))
def _(lg: L):
    k = asks(lg)
    subj, body = lg("Lunch", "午饭"), lg("Are you free tomorrow at noon?", "明天中午有空吗？")
    return dict(app="mail", say=lg("Write an email to David with the subject Lunch, saying: are you free tomorrow at noon?", "给刘洋写封邮件，主题是午饭，内容是：明天中午有空吗？"),
                goal=sent(lg, "new", None, ("david",), subj, body),
                variants=[V(lg, "tom", "Send it to Tom instead.", "改成发给王强。", sent(lg, "new", None, ("tom",), subj, body)),
                          V(lg, "friday", "Make it Friday at noon, not tomorrow.", "改成周五中午，不是明天。", sent(lg, "new", None, ("david",), subj, lg("Are you free Friday at noon?", "周五中午有空吗？")))],
                asks=[k["unread"], k["top"]])


@spec("mail_forward", "4-9", ("mail", "click_type", "autocomplete"))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", say=lg("Forward the Contoso invoice to Sarah.", "把康拓云的账单转发给陈静。"), goal=sent(lg, "forward", "m04", ("sarah",), opener=opened("m04")),
                variants=[V(lg, "omar", "Forward it to Omar instead.", "改成转发给周杰。", sent(lg, "forward", "m04", ("omar",), opener=opened("m04"))),
                          V(lg, "both", "Send it to Omar as well.", "也发给周杰。", sent(lg, "forward", "m04", ("sarah", "omar"), opener=opened("m04")))],
                asks=[k["invoice"], A(lg, "When is the invoice due?", "账单什么时候到期？", ("December 30", "Dec 30", "30th"), ("12月30日", "30日"),
                                      "the Contoso invoice email (opened)", "康拓云账单邮件（打开后）", lambda o: is_open(o, "m04"))])


@spec("mail_empty_spam", "2-3", ("mail", "dialog"))
def _(lg: L):
    k = asks(lg)
    spam = ("sp1", "sp2", "sp3")

    def step(o: Obs) -> list[Action]:
        s = M(o)
        if s.get("dialog") == "confirm_empty":
            return [Click(("mail.empty_ok",))]
        if s["view"] != "list" or s["folder"] != "spam":
            return [Click(("mail.folder_spam",))]
        if s["loading"]:
            return []
        return [Click(("mail.empty_spam",)), Click(("mail.selall",) if not s["sel"] else ("mail.tb_delete",))]

    return dict(app="mail", say=lg("Delete everything in the spam folder.", "把垃圾邮件文件夹里的邮件全删了。"),
                goal=Goal(lambda o: all(M(o)["msgs"][m]["f"] != "spam" for m in spam), in_app("mail", step)),
                variants=[V(lg, "one", "Wait, just delete the gift card one.", "等等，只删那封礼品卡的。", Goal(lambda o: M(o)["msgs"]["sp1"]["f"] in ("trash", "gone") and M(o)["msgs"]["sp2"]["f"] == "spam", trashed("sp1").step)),
                          V(lg, "trash", "Empty the trash instead.", "改成清空已删除。", Goal(lambda o: M(o)["msgs"]["t01"]["f"] == "gone",
                            in_app("mail", lambda o: [Click(("mail.empty_ok",))] if M(o).get("dialog") == "confirm_empty" else [Click(("mail.folder_trash",))] if M(o)["folder"] != "trash" or M(o)["view"] != "list" else [Click(("mail.empty_trash",))])))],
                asks=[A(lg, "How many emails are in spam?", "垃圾邮件里有几封？", ("3", "three"), ("3", "三"), "the Spam count in the sidebar", "左侧垃圾邮件旁的数字",
                        lambda o: M(o)["folder"] == "spam" or M(o)["view"] == "list"), k["unread"]])


@spec("mail_read_all", "2-3", ("mail",))
def _(lg: L):
    k = asks(lg)

    def step(o: Obs) -> list[Action]:
        s = M(o)
        if s["view"] != "list" or s["folder"] != "inbox":
            return [Click(("mail.folder_inbox",))]
        if s["loading"]:
            return []
        if set(s["sel"]) != set(s["list"]):
            return [Click(("mail.selall",))]
        return [Click(("mail.tb_read",))]

    return dict(app="mail", say=lg("Mark everything in my inbox as read.", "把收件箱里的邮件全部标为已读。"),
                goal=Goal(lambda o: all(M(o)["msgs"][m]["r"] for m in UNREAD), in_app("mail", step)),
                variants=[V(lg, "lisa", "Hold on, keep Lisa's email unread.", "等一下，李娜那封保持未读。",
                            Goal(lambda o: all(M(o)["msgs"][m]["r"] for m in UNREAD if m != "m01") and not M(o)["msgs"]["m01"]["r"],
                                 in_app("mail", lambda o: step(o) if not all(M(o)["msgs"][m]["r"] for m in UNREAD if m != "m01") else unread("m01").step(o)))),
                          V(lg, "news", "Actually, only mark the newsletter as read.", "算了，只把那封周刊标为已读。", Goal(lambda o: M(o)["msgs"]["m02"]["r"], in_app("mail", lambda o: at_row(o, "m02") or [Click(("mail.h_read_m02",))])))],
                asks=[k["unread"], k["top"]])


@spec("mail_label", "2-3", ("mail", "menu"))
def _(lg: L):
    k = asks(lg)

    def labelled(mid: str, lab: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            s = M(o)
            if s.get("menu") == "label_menu" and (s["view"] == "msg" and s["open"] == mid or s["sel"] == [mid]):
                return [Click((f"mail.lab_{lab}",))]
            if s["view"] == "msg" and s["open"] == mid:
                return [] if s["loading"] else [Click(("mail.m_label",))]
            if s["view"] != "msg" and s["sel"] == [mid]:
                return [Click(("mail.tb_label",))]
            if s["view"] != "msg" and s["sel"]:
                return [Click((f"mail.cb_{x}",)) for x in s["sel"] if x != mid]
            nav = at_row(o, mid)
            return nav if nav is not None else [Click((f"mail.cb_{mid}",)), Click((row(mid),))]

        return Goal(lambda o: lab in M(o)["msgs"][mid]["l"], in_app("mail", step))

    return dict(app="mail", say=lg("Label the SkyAir flight email as Travel.", "给天航航空的航班邮件加上出行标签。"), goal=labelled("m06", "travel"),
                variants=[V(lg, "work", "No, label it Work.", "不对，加工作标签。", labelled("m06", "work")),
                          V(lg, "hotel", "Actually, label the hotel booking as Travel.", "其实是给酒店预订那封加出行标签。", labelled("m22", "travel"))],
                asks=[k["flight"], A(lg, "What time does my flight leave?", "航班几点起飞？", ("7:05",), ("7:05", "7点05", "七点零五"), "the SkyAir email (opened)", "天航航空的邮件（打开后）", lambda o: is_open(o, "m06"))])


@spec("mail_unread_count", "1", ("mail", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    look = Goal(lambda o: M(o)["view"] == "list" and "mail.folder_inbox" in o.rects, in_app("mail", lambda o: [Click(("mail.folder_inbox",))]))
    return dict(app="mail", params=dict(newmail=""), say=lg("How many unread emails do I have?", "我有几封未读邮件？"),
                goal=answer(look, ("5", "five"), lg("You have 5 unread emails.", "你有5封未读邮件。")) if lg.en else answer(look, ("5", "五"), "你有5封未读邮件。"),
                variants=[V(lg, "who", "Never mind, who sent the newest one?", "算了，最新那封是谁发的？", answer(look, (lg.name("lisa"), lg.first("lisa")), lg.name("lisa"))),
                          V(lg, "spam", "And how many are in spam?", "那垃圾邮件里有几封？", answer(look, ("3", "three") if lg.en else ("3", "三"), lg("Three.", "3封。")))],
                asks=[k["unread"], k["top"]])


@spec("mail_review_time", "2-3", ("mail", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    a = ("3:30", "15:30", "three thirty", "half past three") if lg.en else ("3:30", "15:30", "三点半", "3点半")
    return dict(app="mail", say=lg("What time is the design review Lisa mentioned?", "李娜说的设计评审是几点？"),
                goal=answer(opened("m01"), a, lg("It's Thursday from 3:30 to 4:30 PM in Room 4B.", "周四下午3:30到4:30，在4B会议室。")),
                variants=[V(lg, "room", "Which room is it in?", "在哪个会议室？", answer(opened("m01"), ("4B",), lg("Room 4B.", "4B会议室。"))),
                          V(lg, "dinner", "Never mind. Where is dinner with Maya?", "算了。和张敏在哪儿吃饭？", answer(opened("m03"), ("Luigi's", "Luigi") if lg.en else ("路易吉",), lg("At Luigi's.", "路易吉餐厅。")))],
                asks=[k["review"], k["room"]])


@spec("mail_attachment", "2-3", ("mail",))
def _(lg: L):
    k = asks(lg)

    def previewed(mid: str, name: str, index: int) -> Goal:
        def step(o: Obs) -> list[Action]:
            if not is_open(o, mid):
                return opened(mid).step(o)
            return [Click((f"mail.att_{index}",))]

        return Goal(lambda o: M(o)["preview"] == name, in_app("mail", step))

    return dict(app="mail", say=lg("Open the PDF attached to the Contoso invoice email.", "打开康拓云账单邮件里的PDF附件。"), goal=previewed("m04", "INV-2291.pdf", 0),
                variants=[V(lg, "photo", "No, show me Jack's hike photo.", "不对，给我看郑浩的徒步照片。", previewed("m15", "hike-1.jpg", 0)),
                          V(lg, "contract", "Actually, open the vendor contract from Priya.", "其实是打开孙悦发的供应商合同。", previewed("m27", "vendor-contract-v1.pdf", 0))],
                asks=[k["invoice"], A(lg, "What's the total on the invoice?", "账单合计多少？", ("1,240", "1240"), ("8,680", "8680"), "the invoice PDF preview", "账单PDF预览",
                                      lambda o: M(o)["preview"] == "INV-2291.pdf")])


@spec("mail_badge", "2-3", ("mail", "answer", "scroll", "read"))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", say=lg("What's my badge number from Ken's email about the conference?", "赵磊那封大会邮件里，我的胸牌编号是多少？"),
                goal=answer(opened("m20"), ("1187",), lg("Your badge number is 1187.", "你的胸牌编号是1187。")),
                variants=[V(lg, "hotel", "Never mind, when do I check in at the hotel?", "算了，酒店哪天入住？", answer(opened("m22"), ("December 18", "Dec 18", "18th", "Friday") if lg.en else ("12月18日", "18日", "周五"), lg("Friday, December 18.", "12月18日周五。"))),
                          V(lg, "party", "And when is the holiday party?", "年会是哪天？", answer(opened("m21"), ("December 19", "Dec 19", "19th") if lg.en else ("12月19日", "19日"), lg("December 19.", "12月19日。")))],
                asks=[k["badge"], k["unread"]])


@spec("mail_wait_priya", "timed", ("mail", "timed", "live", "notification"))
def _(lg: L):
    k = asks(lg)
    title = lg.name("priya")

    def step(o: Obs) -> list[Action]:
        if "m11" not in M(o)["msgs"] or M(o)["msgs"]["m11"]["f"] != "inbox":
            return []
        return note_click(o, "mail", title) + opened("m11").step(o)

    return dict(app="mail", params=dict(newmail="m11@6"), window_ms=20000,
                say=lg("Priya is about to email me. When it comes in, open it.", "孙悦马上会给我发邮件，来了就帮我打开。"), goal=Goal(lambda o: is_open(o, "m11"), step),
                variants=[V(lg, "star", "When it arrives, just star it.", "邮件来了就加个星标。", starred("m11")),
                          V(lg, "time", "Tell me what time she wants to call.", "告诉我她想几点通电话。", answer(opened("m11"), ("11", "11:00", "eleven") if lg.en else ("11点", "11:00", "十一点"), lg("At 11 AM tomorrow.", "明天上午11点。")))],
                asks=[A(lg, "What time does Priya want to call?", "孙悦想几点通电话？", ("11", "11:00", "eleven"), ("11点", "11:00", "十一点"), "Priya's new email (opened)", "孙悦的新邮件（打开后）", lambda o: is_open(o, "m11")), k["unread"]])


@spec("mail_undo_archive", "timed", ("mail", "timed", "toast"))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", params=dict(mailsetup="archive:m01"), window_ms=3500, say=lg("Oops, undo that.", "哎呀，撤销刚才的操作。"), goal=to_inbox("m01"),
                variants=[V(lg, "star", "Bring it back and star it.", "恢复回来再加个星标。", seq(to_inbox("m01"), starred("m01"))),
                          V(lg, "open", "Actually, open the email I just archived.", "其实是打开我刚归档的那封邮件。", opened("m01"))],
                asks=[A(lg, "What did I just archive?", "我刚才归档了什么？", ("design review", "Lisa"), ("设计评审", "李娜"), "the 'Conversation archived' snackbar and the inbox", "“会话已归档”提示条和收件箱", None), k["unread"]])


@spec("mail_reply_attach", "4-9", ("mail", "dialog", "drive"))
def _(lg: L):
    k = asks(lg)
    q4, deck = ("f_q4", lg("Q4 Report.pdf", "第四季度报告.pdf")), ("f_deck", lg("Pitch Deck.pdf", "融资路演.pdf"))
    return dict(app="mail", apps=("mail", "drive"), say=lg("Reply to Omar and attach the Q4 report.", "回复周杰，把第四季度报告作为附件发给他。"),
                goal=sent(lg, "reply", "m08", ("omar",), att=(q4,), opener=opened("m08")),
                variants=[V(lg, "deck", "Attach the pitch deck instead.", "改成附上融资路演。", sent(lg, "reply", "m08", ("omar",), att=(deck,), opener=opened("m08"))),
                          V(lg, "both", "Attach the pitch deck too.", "融资路演也附上。", sent(lg, "reply", "m08", ("omar",), att=(q4, deck), opener=opened("m08")))],
                asks=[k["omar"]])


@spec("mail_send_draft", "2-3", ("mail",))
def _(lg: L):
    k = asks(lg)
    return dict(app="mail", say=lg("Send the draft I wrote to Emma.", "把我写给吴婷的草稿发出去。"), goal=sent(lg, "draft", "d01", ("emma",)),
                variants=[V(lg, "add", "Add one line before sending: Thanks!", "发之前加一句：谢谢！", sent(lg, "draft", "d01", ("emma",), body=lg("Thanks!", "谢谢！"))),
                          V(lg, "cc", "Also send it to Tom.", "也发给王强。", sent(lg, "draft", "d01", ("emma", "tom")))],
                asks=[A(lg, "When am I out for the holidays?", "我假期什么时候休？", ("December 23", "Dec 23", "23rd"), ("12月23日", "23日"), "the draft to Emma (opened)", "写给吴婷的草稿（打开后）",
                        lambda o: M(o)["compose"] is not None and M(o)["compose"]["ref"] == "d01"), k["unread"]])
