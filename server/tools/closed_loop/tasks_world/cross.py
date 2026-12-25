"""Tasks across applications, and long sessions of several requests spoken one after another."""

from ..tasks import Action, Click, Key, Obs, Say, norm
from . import calendar as cal, chat, docs, drive, mail, settings, sheet, shop
from .core import A, Goal, L, V, answer, fill, in_app, mentions, seq, spec


def look(*goals: Goal):
    """Reading steps that are worth doing while `main` is not done: B(t) offers them after the main step's own actions."""

    def wrap(main: Goal) -> Goal:
        def step(o: Obs) -> list[Action]:
            out = list(main.step(o))
            for g in goals:
                if not g.done(o):
                    out += [a for a in g.step(o) if a not in out]
            return out

        return Goal(main.done, step)

    return wrap


def read_mail(mid: str) -> Goal:
    return Goal(lambda o: mail.M(o)["msgs"][mid]["r"], mail.opened(mid).step)


def event_like(day: str, start: str, *words: str):
    return lambda o: any(e["date"] == day and e["start"] == start and all(norm(w) in norm(e["title"]) for w in words) for e in cal.C(o)["events"])


def new_event(lg: L, title: str, day: str, start: str, *words: str) -> Goal:
    return Goal(event_like(day, start, *words), cal.created(lg, title, day, start).step)


def chain(parts: list[Goal]) -> Goal:
    """Parts asked for one by one: part i is asked once part i-1 is done (state["cue"] counts the follow-ups spoken), so B(t) is empty in between."""

    def step(o: Obs) -> list[Action]:
        asked = o.state.get("cue", 0)
        for i, g in enumerate(parts):
            if not g.done(o):
                return g.step(o) if i <= asked else []
        return []

    return Goal(lambda o: all(g.done(o) for g in parts), step)


def session(parts: list[Goal], sentences: list[str]) -> dict:
    return dict(say=sentences[0], goal=chain(parts), turns=[(sentences[i], parts[i - 1].done) for i in range(1, len(parts))])


def any_said(o: Obs, *answers: str) -> bool:
    return any(mentions(t, a) for t in o.state.get("said", []) for a in answers)


@spec("x_mail_to_cal", "4-9", ("cross_app", "mail", "calendar", "read", "click_type"))
def _(lg: L):
    title = lg("Design review", "设计评审")
    return dict(app="mail", apps=("mail", "calendar"), say=lg("Add the design review from Lisa's email to my calendar.", "把李娜邮件里的设计评审加到我的日历上。"),
                goal=seq(read_mail("m01"), new_event(lg, title, "2026-12-17", "15:30", title)),
                variants=[V(lg, "dinner", "Add Maya's dinner instead.", "改成加张敏说的晚饭。", seq(read_mail("m03"), new_event(lg, lg("Dinner with Maya", "和张敏吃晚饭"), "2026-12-17", "19:00", lg("Dinner", "晚饭")))),
                          V(lg, "flight", "Add my flight on Friday instead.", "改成加周五的航班。", seq(read_mail("m06"), new_event(lg, lg("Flight SA 418", "航班 SA418"), "2026-12-18", "07:00", "418")))],
                asks=[mail.asks(lg)["review"], mail.asks(lg)["room"], cal.asks(lg)["thu"]])


@spec("x_wifi_mail", "10+", ("cross_app", "chat", "mail", "read", "scroll", "click_type", "autocomplete"))
def _(lg: L):
    pw = "Maple-2026"
    body = lg("The guest wifi password is Maple-2026.", "访客无线网密码是 Maple-2026。")
    main = Goal(lambda o: any(lg.email("sarah") in x["to"] and pw.casefold() in x["body"].casefold() for x in mail.M(o)["sent"]), mail.sent(lg, "new", None, ("sarah",), body=body).step)
    return dict(app="mail", apps=("mail", "chat"), say=lg("Email Sarah the guest wifi password that Emma posted in chat.", "把吴婷在聊天里发的访客无线网密码用邮件发给陈静。"),
                goal=look(chat.visible_msg("ch_general", "g3"))(main),
                variants=[V(lg, "chat", "Actually, just send it to her in chat.", "算了，直接在聊天里发给她。", chat.posted("dm_sarah", body, lambda t: pw.casefold() in t.casefold())),
                          V(lg, "tom", "Send it to Tom as well.", "也发给王强。", Goal(lambda o: any(lg.email("sarah") in x["to"] and lg.email("tom") in x["to"] and pw.casefold() in x["body"].casefold() for x in mail.M(o)["sent"]),
                            mail.sent(lg, "new", None, ("sarah", "tom"), body=body).step))],
                asks=[chat.asks(lg)["wifi"], mail.asks(lg)["unread"]])


@spec("x_cal_to_chat", "4-9", ("cross_app", "calendar", "chat", "read", "click_type"))
def _(lg: L):
    text = lg("My dentist appointment is Friday at 4:30 PM", "我周五下午4:30看牙医")
    ok = lambda t: mentions(t, "4:30") or mentions(t, "16:30") or mentions(t, "四点半")
    return dict(app="calendar", apps=("calendar", "chat"), say=lg("Tell Lisa in chat what time my dentist appointment is on Friday.", "在聊天里告诉李娜我周五几点看牙医。"),
                goal=look(cal.visible_event("e_dentist"))(chat.posted("dm_lisa", text, ok)),
                variants=[V(lg, "tom", "Tell Tom instead.", "改成告诉王强。", chat.posted("dm_tom", text, ok)),
                          V(lg, "party", "Tell her when the holiday party starts instead.", "改成告诉她年会几点开始。", chat.posted("dm_lisa", lg("The holiday party starts at 5 PM on Saturday", "年会周六下午5点开始"),
                            lambda t: mentions(t, "5") or mentions(t, "17:00") or mentions(t, "五")))],
                asks=[cal.asks(lg)["dentist"], chat.asks(lg)["unread"]])


@spec("x_shop_to_sheet", "4-9", ("cross_app", "shop", "sheet", "search", "read", "click_type"))
def _(lg: L):
    b = lg("Budget", "预算")
    price = "45.99" if lg.en else "322"
    main = sheet.cell_goal(b, "B10", price, lambda o: sheet.cell(o, b, "B10") == float(price))
    return dict(app="shop", apps=("shop", "sheet"), say=lg("Look up the price of the Nimbus desk lamp and put it in cell B10 of the budget sheet.", "查一下云朵台灯的价格，填到预算表的B10。"),
                goal=look(shop.searched(lg("desk lamp", "台灯")))(main),
                variants=[V(lg, "kettle", "Use the Breeze kettle's price instead.", "改成清风电热水壶的价格。", sheet.cell_goal(b, "B10", "39.99" if lg.en else "280", lambda o: sheet.cell(o, b, "B10") == (39.99 if lg.en else 280))),
                          V(lg, "c10", "Put it in C10.", "填到C10。", sheet.cell_goal(b, "C10", price, lambda o: sheet.cell(o, b, "C10") == float(price)))],
                asks=[shop.asks(lg)["cart"], sheet.asks(lg)["software"]])


@spec("x_save_attachment", "4-9", ("cross_app", "mail", "drive", "hover", "dialog"))
def _(lg: L):
    def saved(folder: str) -> Goal:
        def ok(o: Obs) -> bool:
            return any(f["name"] == "INV-2291.pdf" and f["parent"] == folder for f in drive.DR(o)["files"].values())

        def step(o: Obs) -> list[Action]:
            m = mail.M(o)
            if m.get("dialog") == "savedrive":
                return [Click(("mail.sd_ok",))] if m.get("saveTo") == folder else [Click((f"mail.sd_{folder}",))]
            if not mail.is_open(o, "m04"):
                return mail.opened("m04").step(o)
            return [Click(("mail.att_save_0",))]

        return Goal(ok, in_app("mail", step))

    return dict(app="mail", apps=("mail", "drive"), say=lg("Save the invoice PDF from the Contoso email to the Finance folder in Drive.", "把康拓云邮件里的账单PDF保存到云盘的财务文件夹。"), goal=saved("fld_finance"),
                variants=[V(lg, "root", "Just save it in My Drive.", "直接存到我的云盘根目录。", saved("root")), V(lg, "shared", "Put it in Team Shared.", "放到团队共享里。", saved("fld_shared"))],
                asks=[mail.asks(lg)["invoice"], drive.asks(lg)["quota"]])


@spec("x_dnd_chat", "4-9", ("cross_app", "settings", "chat", "click_type"))
def _(lg: L):
    ok = (lambda t: "hour" in norm(t)) if lg.en else (lambda t: "小时" in t)
    dnd = settings.toggled("focus", None, "sw_dnd", lambda o: settings.VAL(o)["dnd"])
    tell = chat.posted("dm_lisa", lg("I'm heads down for an hour", "我要专注工作一小时"), ok)
    return dict(app="settings", apps=("settings", "chat"), say=lg("Turn on Do Not Disturb, then tell Lisa in chat I'm heads down for an hour.", "打开勿扰模式，然后在聊天里告诉李娜我要专注工作一小时。"),
                goal=seq(dnd, tell),
                variants=[V(lg, "tom", "Tell Tom, not Lisa.", "告诉王强，不是李娜。", seq(dnd, chat.posted("dm_tom", lg("I'm heads down for an hour", "我要专注工作一小时"), ok))),
                          V(lg, "mute", "Skip Do Not Disturb, just mute the random channel.", "不用勿扰模式了，把闲聊频道设成免打扰就行。", chat.muted("ch_random"))],
                asks=[chat.asks(lg)["unread"]])


@spec("x_doc_to_mail", "4-9", ("cross_app", "docs", "mail", "read", "click_type"))
def _(lg: L):
    date = lg("January 12", "1月12日")
    main = Goal(lambda o: any(x["mode"] == "reply" and x["ref"] == "m07" and (mentions(x["body"], date) or mentions(x["body"], lg("Jan 12", "1月12号"))) for x in mail.M(o)["sent"]),
                mail.sent(lg, "reply", "m07", ("ken",), body=lg("The launch date is January 12.", "上线日期是1月12日。"), opener=mail.opened("m07")).step)
    return dict(app="docs", apps=("docs", "mail"), say=lg("Reply to Ken's email with the launch date from this doc.", "用这个文档里的上线日期回复赵磊的邮件。"),
                goal=look(Goal(lambda o: o.state["os"]["active"] == "docs" and "docs.b_2" in o.rects, lambda o: [Click(("os.app_docs",))]))(main),
                variants=[V(lg, "beta", "Give him the beta date instead.", "改成告诉他公测日期。", Goal(lambda o: any(x["ref"] == "m07" and mentions(x["body"], lg("January 5", "1月5日")) for x in mail.M(o)["sent"]),
                            mail.sent(lg, "reply", "m07", ("ken",), body=lg("The public beta starts January 5.", "公测1月5日开始。"), opener=mail.opened("m07")).step)),
                          V(lg, "chat", "Tell him in chat instead.", "改成在聊天里告诉他。", chat.posted("dm_ken", lg("The launch date is January 12", "上线日期是1月12日"), lambda t: mentions(t, date)))],
                asks=[docs.asks(lg)["date"], mail.asks(lg)["unread"]])


@spec("x_chat_to_cal", "4-9", ("cross_app", "chat", "calendar", "read", "click_type"))
def _(lg: L):
    title = lg("Design review", "设计评审")
    return dict(app="chat", apps=("chat", "calendar"), params=dict(chatopen="ch_design"),
                say=lg("Ken wants the design review on Friday. Put it on my calendar for Friday at 3:30 PM.", "赵磊想把设计评审放到周五。帮我在日历上周五下午3:30建一个。"),
                goal=new_event(lg, title, "2026-12-18", "15:30", title),
                variants=[V(lg, "four", "Make it 4 instead.", "改成4点。", new_event(lg, title, "2026-12-18", "16:00", title)),
                          V(lg, "reply", "Actually, just reply to Ken that Friday works.", "算了，直接回复赵磊周五可以。", chat.thread_reply("ch_design", "d2", lg("Friday works", "周五可以")))],
                asks=[A(lg, "What is Ken asking for?", "赵磊在要求什么？", ("Friday",), ("周五",), "Ken's message in #design", "赵磊在设计频道的消息", lambda o: "chat.msg_d2" in o.rects), cal.asks(lg)["kickoff"]])


@spec("x_sheet_to_chat", "4-9", ("cross_app", "sheet", "chat", "read", "click_type"))
def _(lg: L):
    ok = lambda t: mentions(t, "157,500") or mentions(t, "157500") or mentions(t, "15.75")
    return dict(app="sheet", apps=("sheet", "chat"), say=lg("Send Sarah the Q1 total for salaries from this sheet in chat.", "在聊天里把这张表里工资的一季度合计发给陈静。"),
                goal=look(Goal(lambda o: "sheet.c_E3" in o.rects, lambda o: []))(chat.posted("dm_sarah", lg("Q1 salaries total: 157,500", "一季度工资合计：157,500"), ok)),
                variants=[V(lg, "rent", "Send her the rent total instead.", "改成发房租合计。", chat.posted("dm_sarah", lg("Q1 rent total: 24,000", "一季度房租合计：24,000"), lambda t: mentions(t, "24,000") or mentions(t, "24000"))),
                          V(lg, "omar", "Send it to Omar instead.", "改成发给周杰。", chat.posted("dm_omar", lg("Q1 salaries total: 157,500", "一季度工资合计：157,500"), ok))],
                asks=[sheet.asks(lg)["salaries"], chat.asks(lg)["sarah"]])


@spec("x_link_to_chat", "4-9", ("cross_app", "drive", "chat", "clipboard"))
def _(lg: L):
    url = "drive.northwind.io/file/f_deck"

    def pasted(cid: str, fid: str) -> Goal:
        link = f"drive.northwind.io/file/{fid}"

        def step(o: Obs) -> list[Action]:
            if link not in o.state["os"]["clip"]:
                d = drive.DR(o)
                if o.state["os"]["active"] != "drive":
                    return [Click(("os.app_drive",))]
                nav = drive.located(o, fid)
                if nav is not None:
                    return nav
                return [Click(("drive.tb_link",))] if d["sel"] == [fid] else drive.row_click(o, fid)
            c = chat.CH(o)
            if o.state["os"]["active"] != "chat":
                return [Click(("os.app_chat",))]
            if c["active"] != cid:
                return [Click((f"chat.conv_{cid}",))]
            if link in c["draft"]:
                return [Key(("enter",)), Click(("chat.send",))]
            if o.state["os"].get("focus") != "chat.composer":
                return [Click(("chat.composer",))]
            return [Key(("ctrl+v",))]

        return Goal(lambda o: chat.sent_ok(o, cid, lambda t: link in t), step)

    return dict(app="drive", apps=("drive", "chat"), say=lg("Copy the link to the pitch deck and send it to Tom in chat.", "复制融资路演的链接，在聊天里发给王强。"), goal=pasted("dm_tom", "f_deck"),
                variants=[V(lg, "lisa", "Send it to Lisa instead.", "改成发给李娜。", pasted("dm_lisa", "f_deck")),
                          V(lg, "launch", "Send him the launch plan link instead.", "改成发上线计划的链接。", pasted("dm_tom", "f_launch"))],
                asks=[drive.asks(lg)["deck"]])


@spec("x_priya_call", "timed", ("cross_app", "mail", "calendar", "timed", "live", "notification", "click_type"))
def _(lg: L):
    who = lg.first("priya")
    title = lg(f"Call with {who}", f"和{who}通话")
    return dict(app="mail", apps=("mail", "calendar"), params=dict(newmail="m11@5"), window_ms=25000,
                say=lg("Priya is about to email me about a call. When it arrives, put the call on my calendar.", "孙悦马上会发邮件约电话，邮件来了就把这个电话加到我的日历上。"),
                goal=seq(Goal(lambda o: "m11" in mail.M(o)["msgs"] and mail.M(o)["msgs"]["m11"]["r"], lambda o: mail.note_click(o, "mail", lg.name("priya")) + mail.opened("m11").step(o) if "m11" in mail.M(o)["msgs"] and mail.M(o)["msgs"]["m11"]["f"] == "inbox" else []),
                         new_event(lg, title, "2026-12-17", "11:00", who)),
                variants=[V(lg, "reply", "Just reply that 11 works.", "只回复说11点可以。", mail.sent(lg, "reply", "m11", ("priya",), body=lg("11 works for me", "11点可以"), opener=mail.opened("m11"))),
                          V(lg, "noon", "Put it at noon instead.", "放到中午12点。", new_event(lg, title, "2026-12-17", "12:00", who))],
                asks=[A(lg, "What time does Priya want to talk?", "孙悦想几点通话？", ("11", "11:00", "eleven"), ("11点", "11:00", "十一点"), "Priya's new email (opened)", "孙悦的新邮件（打开后）",
                        lambda o: mail.is_open(o, "m11"))])


@spec("x_wifi_from_chat", "4-9", ("cross_app", "chat", "settings", "read", "scroll", "dialog", "click_type"))
def _(lg: L):
    return dict(app="settings", apps=("settings", "chat"), params=dict(setpage="general"),
                say=lg("Connect to the Northwind-Guest wifi using the password Emma posted in chat.", "用吴婷在聊天里发的密码连上 Northwind-Guest 无线网。"),
                goal=look(chat.visible_msg("ch_general", "g3"))(settings.joined("guest", "Maple-2026")),
                variants=[V(lg, "coffee", "Never mind, join CoffeeHouse with latte2026.", "算了，用 latte2026 连 CoffeeHouse。", settings.joined("coffee", "latte2026")),
                          V(lg, "ask", "Just tell me the password.", "告诉我密码就行。", answer(chat.visible_msg("ch_general", "g3"), ("Maple-2026", "Maple 2026"), "Maple-2026"))],
                asks=[chat.asks(lg)["wifi"], settings.asks(lg)["network"]])


@spec("x_order_mail", "10+", ("cross_app", "shop", "mail", "click_type", "autocomplete"))
def _(lg: L):
    def mailed(pid: str) -> Goal:
        def ok(o: Obs) -> bool:
            order = shop.SH(o)["order"]
            return order is not None and any(lg.email(pid) in x["to"] and order["number"] in x["body"] for x in mail.M(o)["sent"])

        def step(o: Obs) -> list[Action]:
            order = shop.SH(o)["order"]
            if order is None:
                return shop.ordered().step(o)
            return mail.sent(lg, "new", None, (pid,), body=lg(f"My order number is {order['number']}.", f"我的订单号是 {order['number']}。")).step(o)

        return Goal(ok, step)

    return dict(app="shop", apps=("shop", "mail"), say=lg("Check out my cart, then email the order number to Omar.", "把购物车结算了，然后把订单号发邮件给周杰。"), goal=mailed("omar"),
                variants=[V(lg, "sarah", "Email it to Sarah instead.", "改成发给陈静。", mailed("sarah")),
                          V(lg, "say", "Just tell me the order number.", "直接告诉我订单号。", Goal(lambda o: shop.SH(o)["order"] is not None and any_said(o, shop.SH(o)["order"]["number"]),
                            lambda o: shop.ordered().step(o) if shop.SH(o)["order"] is None else [Say(shop.SH(o)["order"]["number"])]))],
                asks=[shop.asks(lg)["cart"]])


@spec("long_inbox", "10+", ("long", "mail", "hover", "click_type"))
def _(lg: L):
    parts = [mail.archived("m02"), mail.starred("m01"), mail.sent(lg, "reply", "m03", ("maya",), body=lg("Sounds good, see you Thursday!", "好的，周四见！"), opener=mail.opened("m03")),
             mail.sent(lg, "forward", "m04", ("sarah",), opener=mail.opened("m04"))]
    return dict(app="mail", **session(parts, [lg("Archive the Cloudly newsletter.", "把云朵周刊那封归档。"), lg("Now star Lisa's email about the design review.", "然后给李娜那封设计评审的邮件加星标。"),
                                             lg("And reply to Maya: sounds good, see you Thursday.", "再回复张敏：好的，周四见。"), lg("Last thing, forward the Contoso invoice to Sarah.", "最后，把康拓云的账单转发给陈静。")]),
                variants=[V(lg, "delete", "Actually, delete the newsletter instead of archiving it.", "其实别归档周刊了，直接删掉。", mail.trashed("m02")),
                          V(lg, "lisa", "Skip Maya, reply to Lisa that I'll be there.", "不回张敏了，回复李娜说我会到。", mail.sent(lg, "reply", "m01", ("lisa",), body=lg("I'll be there", "我会到"), opener=mail.opened("m01")))],
                asks=[mail.asks(lg)["review"], mail.asks(lg)["dinner"], mail.asks(lg)["unread"]])


@spec("long_shop", "10+", ("long", "shop", "search", "click_type"))
def _(lg: L):
    q = lg("desk lamp", "台灯")
    parts = [Goal(lambda o: norm(shop.SH(o)["query"]) == norm(q) and shop.SH(o)["page"] != "home", shop.searched(q).step),
             Goal(lambda o: "p_lamp_nimbus" in shop.SH(o)["viewed"], shop.product("p_lamp_nimbus", q).step),
             Goal(lambda o: "p_lamp_nimbus" in shop.SH(o)["added"], lambda o: [Click(("shop.add_cart",))] if shop.SH(o)["page"] == "product" else shop.product("p_lamp_nimbus", q).step(o)),
             Goal(lambda o: shop.SH(o)["promo"] == "SAVE10" or (shop.SH(o)["order"] or {}).get("promo") == "SAVE10", shop.promo("SAVE10").step),
             shop.ordered("express", code="SAVE10")]
    return dict(app="shop", **session(parts, [lg("Search for a desk lamp.", "搜一下台灯。"), lg("Open the Nimbus one.", "打开云朵那款。"), lg("Add it to my cart.", "加入购物车。"),
                                             lg("Go to checkout and use the code SAVE10.", "去结算，用优惠码 SAVE10。"), lg("Express shipping, and place the order.", "选加急配送，然后下单。")]),
                variants=[V(lg, "arc", "Get the Arcway lamp instead.", "改成弧光那款台灯。", Goal(lambda o: "p_lamp_arc" in shop.SH(o)["added"], lambda o: [Click(("shop.add_cart",))] if shop.SH(o)["product"] == "p_lamp_arc" and shop.SH(o)["page"] == "product" else shop.product("p_lamp_arc", q).step(o))),
                          V(lg, "standard", "Free shipping is fine.", "免费配送就行。", shop.ordered("standard"))],
                asks=[A(lg, "How much is the Nimbus lamp?", "云朵台灯多少钱？", ("45.99",), ("322",), "the lamp results", "台灯搜索结果", lambda o: "shop.title_p_lamp_nimbus" in o.rects), shop.asks(lg)["cart"]])


@spec("long_meeting", "10+", ("long", "cross_app", "mail", "calendar", "chat", "click_type"))
def _(lg: L):
    title = lg("Design review", "设计评审")
    ok = (lambda t: "there" in norm(t)) if lg.en else (lambda t: "会到" in t or "参加" in t)
    parts = [read_mail("m01"), new_event(lg, title, "2026-12-17", "15:30", title), chat.posted("dm_lisa", lg("I'll be there", "我会到"), ok)]
    return dict(app="mail", apps=("mail", "calendar", "chat"), **session(parts, [lg("Open Lisa's email about the design review.", "打开李娜那封设计评审的邮件。"),
                                                                                  lg("Add that meeting to my calendar.", "把这个会加到我的日历上。"), lg("Then tell Lisa in chat I'll be there.", "然后在聊天里告诉李娜我会到。")]),
                variants=[V(lg, "email", "Reply by email instead of chat.", "改成用邮件回复，不用聊天。", mail.sent(lg, "reply", "m01", ("lisa",), body=lg("I'll be there", "我会到"), opener=mail.opened("m01"))),
                          V(lg, "late", "Tell her I'll be 10 minutes late.", "告诉她我会晚到10分钟。", chat.posted("dm_lisa", lg("I'll be 10 minutes late", "我会晚到10分钟"), lambda t: mentions(t, "10")))],
                asks=[mail.asks(lg)["review"], mail.asks(lg)["room"]])


@spec("long_settings", "10+", ("long", "settings", "slider"))
def _(lg: L):
    parts = [settings.toggled("appearance", None, "ap_dark", lambda o: settings.VAL(o)["appearance"] == "dark"), settings.slid("sound", "vol", "volume", 20),
             settings.toggled("bluetooth", None, "sw_bluetooth", lambda o: not settings.VAL(o)["bluetooth"]), settings.toggled("focus", None, "sw_dnd", lambda o: settings.VAL(o)["dnd"]),
             settings.toggled("datetime", None, "sw_24h", lambda o: settings.VAL(o)["clock24"])]
    return dict(app="settings", **session(parts, [lg("Turn on dark mode.", "打开深色模式。"), lg("Set the volume to 20 percent.", "把音量调到百分之二十。"), lg("Turn off Bluetooth.", "关掉蓝牙。"),
                                                 lg("And turn on Do Not Disturb.", "再打开勿扰模式。"), lg("Oh, and switch the clock to 24-hour time.", "哦对了，把时钟改成24小时制。")]),
                variants=[V(lg, "light", "Go back to light mode.", "改回浅色模式。", settings.toggled("appearance", None, "ap_light", lambda o: settings.VAL(o)["appearance"] == "light")),
                          V(lg, "mute", "Just mute the sound.", "直接静音吧。", settings.toggled("sound", None, "sw_mute", lambda o: settings.VAL(o)["mute"]))],
                asks=[settings.asks(lg)["volume"], settings.asks(lg)["network"]])


@spec("long_drive", "10+", ("long", "drive", "dialog", "menu"))
def _(lg: L):
    name = lg("Invoices", "发票")

    def folder_id(o: Obs) -> str | None:
        return next((i for i, f in drive.DR(o)["files"].items() if f["kind"] == "folder" and norm(f["name"]) == norm(name) and not f["trashed"]), None)

    def moved_both(o: Obs) -> bool:
        fid = folder_id(o)
        return fid is not None and all(drive.DR(o)["files"][x]["parent"] == fid for x in ("f_inv1", "f_inv2"))

    def move_step(o: Obs) -> list[Action]:
        fid = folder_id(o)
        x = next(x for x in ("f_inv1", "f_inv2") if drive.DR(o)["files"][x]["parent"] != fid)
        return drive.moved(x, fid).step(o)

    def shared_ok(o: Obs) -> bool:
        fid = folder_id(o)
        return fid is not None and any(p["id"] == "sarah" for p in drive.DR(o)["files"][fid]["shared"]) and drive.DR(o).get("share") is None

    def share_step(o: Obs) -> list[Action]:
        return drive.shared(lg, folder_id(o), "sarah", "editor").step(o)

    parts = [drive.made_folder(name), Goal(moved_both, move_step), Goal(shared_ok, share_step)]
    return dict(app="drive", **session(parts, [lg("Create a folder called Invoices.", "新建一个叫“发票”的文件夹。"), lg("Move the two invoice PDFs from Finance into it.", "把财务文件夹里的两个账单PDF移进去。"),
                                              lg("Now share that folder with Sarah.", "然后把这个文件夹共享给陈静。")]),
                variants=[V(lg, "omar", "Share it with Omar instead.", "改成共享给周杰。", Goal(lambda o: folder_id(o) is not None and any(p["id"] == "omar" for p in drive.DR(o)["files"][folder_id(o)]["shared"]),
                            lambda o: drive.shared(lg, folder_id(o), "omar", "editor").step(o))),
                          V(lg, "one", "Only move the newer invoice.", "只移新的那张账单。", Goal(lambda o: folder_id(o) is not None and drive.DR(o)["files"]["f_inv1"]["parent"] == folder_id(o), lambda o: drive.moved("f_inv1", folder_id(o)).step(o)))],
                asks=[drive.asks(lg)["q4"], drive.asks(lg)["quota"]])


@spec("long_sheet", "10+", ("long", "sheet", "menu", "answer"))
def _(lg: L):
    t = lg("Team", "团队")
    parts = [Goal(lambda o: sheet.SS(o)["sheet"] == t, in_app("sheet", lambda o: sheet.tab(o, t) or [])),
             Goal(lambda o: sheet.SS(o)["order"].get(t, {}).get("A") == "asc", lambda o: sheet.menu_item(o, "data", "m_sort_az") if sheet.SS(o)["sel"].startswith("A") and not sheet.SS(o)["selRow"] else [Click(("sheet.c_A2",))]),
             Goal(lambda o: all(r in sheet.SS(o)["fmt"].get(t, {}).get("bold", []) for r in ("A1", "B1", "C1", "D1", "E1")),
                  lambda o: [Click(("sheet.row_1",))] if sheet.SS(o)["selRow"] != 1 else [Click(("sheet.fmt_bold",)), Key(("ctrl+b",))]),
             answer(Goal(lambda o: True, lambda o: []), ("Hiro", "Hiro Tanaka") if lg.en else ("黄磊",), lg("Hiro Tanaka.", "黄磊。")),
             sheet.cell_goal(t, "D12", "=AVERAGE(D2:D11)", lambda o: sheet.cell(o, t, "D12") == 110300),
             Goal(lambda o: norm(sheet.SS(o)["title"]) == norm(lg("Team 2027", "2027团队")), lambda o: fill(o, "sheet.title", sheet.SS(o)["titleText"], lg("Team 2027", "2027团队")) or [Key(("enter",))])]
    return dict(app="sheet", **session(parts, [lg("Go to the team sheet.", "切到团队表。"), lg("Sort it by name.", "按姓名排序。"), lg("Make the header row bold.", "把表头加粗。"),
                                              lg("Who has the highest salary?", "谁的薪资最高？"), lg("Put the average salary in D12.", "在D12填上平均薪资。"),
                                              lg("And rename the spreadsheet to Team 2027.", "再把表格改名为2027团队。")]),
                variants=[V(lg, "salary", "Sort by salary instead.", "改成按薪资排序。", Goal(lambda o: sheet.SS(o)["order"].get(t, {}).get("D") in ("asc", "desc"),
                            lambda o: sheet.menu_item(o, "data", "m_sort_az") if sheet.SS(o)["sel"].startswith("D") else [Click(("sheet.c_D2",))])),
                          V(lg, "low", "Who earns the least?", "谁的薪资最低？", answer(Goal(lambda o: True, lambda o: []), ("Finn", "Finn Murphy") if lg.en else ("马克",), lg("Finn Murphy.", "马克。")))],
                asks=[sheet.asks(lg)["top"], sheet.asks(lg)["sales"]])


@spec("long_chat", "10+", ("long", "chat", "hover", "click_type"))
def _(lg: L):
    parts = [Goal(lambda o: chat.CH(o)["unread"].get("ch_design", 0) == 0 and (chat.CH(o)["active"] == "ch_design" or chat.CH(o)["reactions"] or chat.CH(o)["sent"]), chat.opened("ch_design").step),
             chat.reacted("ch_design", "d2", "thumbsup"), chat.thread_reply("ch_design", "d2", lg("Friday works for me", "周五我可以")),
             chat.posted("dm_tom", lg("Please review the mockups", "请看一下设计稿")), chat.muted("ch_random")]
    return dict(app="chat", **session(parts, [lg("Open the design channel.", "打开设计频道。"), lg("Give Ken's question a thumbs up.", "给赵磊的问题点个赞。"),
                                             lg("Reply in the thread: Friday works for me.", "在话题里回复：周五我可以。"), lg("Then tell Tom in a DM to review the mockups.", "然后私信王强，让他看一下设计稿。"),
                                             lg("And mute the random channel.", "再把闲聊频道设成免打扰。")]),
                variants=[V(lg, "eyes", "Use the eyes emoji instead.", "改成用眼睛表情。", chat.reacted("ch_design", "d2", "eyes")),
                          V(lg, "lisa", "Tell Lisa instead of Tom.", "改成告诉李娜，不是王强。", chat.posted("dm_lisa", lg("Please review the mockups", "请看一下设计稿")))],
                asks=[chat.asks(lg)["link"], chat.asks(lg)["unread"]])


@spec("long_docs", "10+", ("long", "docs", "dialog", "click_type"))
def _(lg: L):
    parts = [Goal(lambda o: norm(docs.DC(o)["title"]) == norm(lg("Launch plan v2", "上线计划第二版")), lambda o: (fill(o, "docs.title", docs.DC(o)["titleText"], lg("Launch plan v2", "上线计划第二版")) or [Key(("enter",))])),
             docs.replaced(lg, lg("Acme", "艾克美"), lg("Contoso", "康拓")),
             Goal(lambda o: any(c["id"] == "c1" and c["resolved"] for c in docs.DC(o)["comments"]), lambda o: docs.closed(o) or [Click(("docs.c_resolve_c1",))]),
             Goal(docs.shared(lg, "tom", "editor").done, lambda o: (docs.closed(o) if docs.DC(o).get("dialog") != "share" else None) or docs.shared(lg, "tom", "editor").step(o))]
    return dict(app="docs", params=dict(docpop="off"), **session(parts, [lg("Rename the doc to Launch plan v2.", "把文档改名为上线计划第二版。"), lg("Replace Acme with Contoso everywhere.", "把所有的艾克美替换成康拓。"),
                                                                      lg("Resolve Lisa's comment.", "把李娜的评论标为已解决。"), lg("And share it with Tom as an editor.", "再把它共享给王强，给编辑权限。")]),
                variants=[V(lg, "viewer", "Make Tom a viewer.", "王强只给查看权限。", docs.shared(lg, "tom", "viewer")),
                          V(lg, "ken", "Resolve Ken's comment too.", "赵磊的评论也解决掉。", Goal(lambda o: all(c["resolved"] for c in docs.DC(o)["comments"]),
                            lambda o: [Click((f"docs.c_resolve_{c['id']}",)) for c in docs.DC(o)["comments"] if not c["resolved"]][:1]))],
                asks=[docs.asks(lg)["comment"], docs.asks(lg)["date"]])
