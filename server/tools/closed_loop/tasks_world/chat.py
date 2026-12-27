"""Chat tasks."""

from ..tasks import Action, Click, Key, Obs, Say, Type, norm
from .core import A, Goal, L, S, V, answer, data, fill, in_app, mentions, present, reveal, said, scroll, spec


def CH(o: Obs) -> dict:
    return S(o, "chat")


def conv_of(lg: L, mid: str) -> str:
    return next(m["conv"] for m in data("chat", lg.lang)["messages"] if m["id"] == mid)


def to_conv(o: Obs, cid: str) -> list[Action]:
    name, at_top = f"chat.conv_{cid}", "chat.nav_threads" in o.rects
    if name in o.rects:
        return [Click((name,))]
    if not at_top and CH(o).get("snack"):
        # The message in the corner hides the end of the list for five seconds.
        return [Click(("chat.snack_close",))]
    return scroll(o, "chat.side", 1 if at_top else -1)


def opened(cid: str) -> Goal:
    return Goal(lambda o: CH(o)["active"] == cid and not CH(o)["sent"], in_app("chat", lambda o: to_conv(o, cid)))


def shown(o: Obs, cid: str, mid: str) -> list[Action] | None:
    c = CH(o)
    if c["active"] != cid:
        return to_conv(o, cid)
    if present(o, f"chat.more_{mid}"):
        return None
    return reveal(o, "chat.msgs", c["list"], mid, lambda m: f"chat.msg_{m}")


def sent_ok(o: Obs, cid: str, ok, thread: str | None = None, file: str | None = None) -> bool:
    return any(x["conv"] == cid and x["thread"] == thread and (file is None or x["file"] == file) and ok(x["text"]) for x in CH(o)["sent"])


def has(*parts: str):
    return lambda text: all(norm(p) in norm(text) for p in parts)


def posted(cid: str, text: str, ok=None) -> Goal:
    ok = ok or has(text)

    def step(o: Obs) -> list[Action]:
        c = CH(o)
        if c["active"] != cid:
            return to_conv(o, cid)
        r = fill(o, "chat.composer", c["draft"], text)
        return r if r is not None else [Key(("enter",)), Click(("chat.send",))]

    return Goal(lambda o: sent_ok(o, cid, ok), in_app("chat", step))


def reacted(cid: str, mid: str, emoji: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        c = CH(o)
        if c.get("menu") == "react_picker" and c.get("menuFor") == mid:
            return [Click((f"chat.em_{emoji}",))]
        if c.get("menu"):
            return [Key(("escape",))]
        nav = shown(o, cid, mid)
        if nav is not None:
            return nav
        return [Click((f"chat.react_{mid}", f"chat.chip_{mid}_{emoji}")), Click((f"chat.chip_{mid}_{emoji}",))]

    return Goal(lambda o: emoji in CH(o)["reactions"].get(mid, []), in_app("chat", step))


def menu_op(cid: str, mid: str, item: str, done, then=None) -> Goal:
    """Pick `item` from the message's More menu; `then` handles what the item opens."""

    def step(o: Obs) -> list[Action]:
        c = CH(o)
        if then is not None:
            r = then(o)
            if r is not None:
                return r
        if c.get("menu") == "msg_menu" and c.get("menuFor") == mid:
            return [Click((f"chat.{item}",))]
        if c.get("menu"):
            return [Key(("escape",))]
        nav = shown(o, cid, mid)
        return nav if nav is not None else [Click((f"chat.more_{mid}",))]

    return Goal(done, in_app("chat", step))


def thread_reply(cid: str, mid: str, text: str, ok=None) -> Goal:
    ok = ok or has(text)

    def step(o: Obs) -> list[Action]:
        c = CH(o)
        if c["thread"] == mid:
            r = fill(o, "chat.th_composer", c["thdraft"] or "", text)
            return r if r is not None else [Key(("enter",)), Click(("chat.th_send",))]
        nav = shown(o, cid, mid)
        return nav if nav is not None else [Click((f"chat.thread_{mid}", f"chat.replies_{mid}"))]

    return Goal(lambda o: sent_ok(o, cid, ok, thread=mid), in_app("chat", step))


def shared(cid: str, fid: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        c = CH(o)
        p = c.get("picker")
        if p and p["kind"] == "drive":
            if p["sel"] == fid:
                return [Click(("chat.pick_ok",))]
            name = f"chat.pick_{fid}"
            return [Click((name,))] if name in o.rects else reveal(o, "chat.pick_list", p["list"], fid, lambda i: f"chat.pick_{i}")
        if c["active"] != cid:
            return to_conv(o, cid)
        if c.get("menu") == "attach_menu":
            return [Click(("chat.att_drive",))]
        return [Click(("chat.attach",))]

    return Goal(lambda o: sent_ok(o, cid, lambda t: True, file=fid), in_app("chat", step))


def muted(cid: str, on: bool = True) -> Goal:
    def step(o: Obs) -> list[Action]:
        c = CH(o)
        if c["active"] != cid:
            return to_conv(o, cid)
        if c.get("menu") == "ch_menu":
            return [Click(("chat.cm_mute",))]
        if c["details"]:
            return [Click(("chat.mute_toggle",))]
        return [Click(("chat.ch_name",)), Click(("chat.ch_info",))]

    return Goal(lambda o: (cid in CH(o)["muted"]) == on, in_app("chat", step))


def visible_msg(cid: str, mid: str) -> Goal:
    return Goal(lambda o: CH(o)["active"] == cid and f"chat.msg_{mid}" in o.rects, in_app("chat", lambda o: shown(o, cid, mid) or []))


def said_all(names: tuple[str, ...]):
    return lambda o: all(any(mentions(t, n) for t in o.state.get("said", [])) for n in names)


def asks(lg: L) -> dict:
    on = lambda cid: (lambda o: CH(o)["active"] == cid)
    return {
        "wifi": A(lg, "What's the guest wifi password?", "访客无线网的密码是什么？", ("Maple-2026", "Maple 2026"), ("Maple-2026", "Maple 2026"), "Emma's message in #general (scroll up)", "吴婷在综合频道的消息（往上翻）",
                  lambda o: "chat.msg_g3" in o.rects),
        "david": A(lg, "What did David ask me?", "刘洋问了我什么？", ("product sync", "sync"), ("产品同步",), "the DM from David", "刘洋的私信", on("dm_david")),
        "link": A(lg, "What's the link for the design review?", "设计评审的链接是什么？", ("design-review", "meet.northwind.io"), ("design-review", "meet.northwind.io"), "Lisa's last message in #design", "李娜在设计频道的最后一条消息",
                  lambda o: "chat.msg_d3" in o.rects),
        "sarah": A(lg, "What does Sarah need from me?", "陈静要我做什么？", ("budget",), ("预算",), "the DM from Sarah", "陈静的私信", on("dm_sarah")),
        "members": A(lg, "How many people are in the general channel?", "综合频道有多少人？", ("24", "twenty-four"), ("24", "二十四"), "the member count at the top right of #general", "综合频道右上角的人数", on("ch_general")),
        "unread": A(lg, "Who has unread direct messages for me?", "哪些人给我发了未读私信？", ("Tom", "David", "Sarah"), ("王强", "刘洋", "陈静"), "the bold names under Direct messages", "私信下面加粗的名字", None),
        "lunch": A(lg, "What are people ordering for Friday's lunch?", "大家周五午餐点了什么？", ("pizza", "salad"), ("披萨", "沙拉"), "the thread under David's lunch message in #general", "综合频道里刘洋午餐消息下的话题",
                   lambda o: CH(o)["thread"] == "g5"),
    }


@spec("chat_open", "1", ("chat",))
def _(lg: L):
    k = asks(lg)
    return dict(app="chat", say=lg("Open my chat with Tom.", "打开我和王强的聊天。"), goal=opened("dm_tom"),
                variants=[V(lg, "david", "No, David.", "不对，是刘洋。", opened("dm_david")), V(lg, "design", "Actually, open the design channel.", "其实是打开设计频道。", opened("ch_design"))],
                asks=[k["unread"], A(lg, "What did Tom ask?", "王强问了什么？", ("offsite", "agenda"), ("团建", "议程"), "the DM from Tom", "王强的私信", lambda o: CH(o)["active"] == "dm_tom")])


@spec("chat_send", "2-3", ("chat", "click_type"))
def _(lg: L):
    k = asks(lg)
    text = lg("I'm running 5 minutes late", "我要晚到五分钟")
    late = (lambda t: "late" in norm(t) and (mentions(t, "5") or mentions(t, "five"))) if lg.en else (lambda t: "晚" in t and ("5" in t or "五" in t))
    return dict(app="chat", say=lg("Send Lisa a message saying I'm running five minutes late.", "给李娜发消息，说我要晚到五分钟。"), goal=posted("dm_lisa", text, late),
                variants=[V(lg, "ten", "Make that ten minutes.", "改成十分钟。", posted("dm_lisa", lg("I'm running 10 minutes late", "我要晚到十分钟"),
                            (lambda t: "late" in norm(t) and (mentions(t, "10") or mentions(t, "ten"))) if lg.en else (lambda t: "晚" in t and ("10" in t or "十" in t)))),
                          V(lg, "tom", "Send it to Tom instead.", "改成发给王强。", posted("dm_tom", text, late))],
                asks=[k["unread"], A(lg, "What did Lisa ask me last?", "李娜最后问了我什么？", ("review", "Thursday"), ("周四", "看一下"), "the DM with Lisa", "和李娜的私信", lambda o: CH(o)["active"] == "dm_lisa")])


@spec("chat_react", "2-3", ("chat", "hover", "menu"))
def _(lg: L):
    k = asks(lg)
    return dict(app="chat", say=lg("React with a thumbs up to Ken's question in the design channel.", "给设计频道里赵磊的问题点个赞。"), goal=reacted("ch_design", "d2", "thumbsup"),
                variants=[V(lg, "eyes", "Use the eyes emoji instead.", "改成用眼睛表情。", reacted("ch_design", "d2", "eyes")),
                          V(lg, "lisa", "No, react to Lisa's meeting link.", "不对，是给李娜的会议链接点赞。", reacted("ch_design", "d3", "thumbsup"))],
                asks=[k["link"], A(lg, "What is Ken asking?", "赵磊在问什么？", ("Friday", "design review"), ("周五", "设计评审"), "Ken's message in #design", "赵磊在设计频道的消息", lambda o: "chat.msg_d2" in o.rects)])


@spec("chat_post", "2-3", ("chat", "click_type"))
def _(lg: L):
    k = asks(lg)
    text = lg("Deploy is done", "部署完成了")
    return dict(app="chat", say=lg("Post 'Deploy is done' in the launch channel.", "在上线频道发一句：部署完成了。"), goal=posted("ch_launch", text),
                variants=[V(lg, "general", "Post it in general instead.", "改成发到综合频道。", posted("ch_general", text)),
                          V(lg, "more", "Say 'Deploy is done, all checks passed' instead.", "改成：部署完成了，检查全部通过。", posted("ch_launch", lg("Deploy is done, all checks passed", "部署完成了，检查全部通过")))],
                asks=[A(lg, "How many checklist items are done?", "检查清单完成了多少项？", ("14",), ("14",), "David's message in #launch", "刘洋在上线频道的消息", lambda o: CH(o)["active"] == "ch_launch"), k["members"]])


@spec("chat_send_image", "4-9", ("chat", "menu", "dialog", "drive"))
def _(lg: L):
    k = asks(lg)
    return dict(app="chat", apps=("chat", "drive"), say=lg("Send Tom the photo of the whiteboard.", "把白板的照片发给王强。"), goal=shared("dm_tom", "f_whiteboard"),
                variants=[V(lg, "lisa", "Send it to Lisa instead.", "改成发给李娜。", shared("dm_lisa", "f_whiteboard")),
                          V(lg, "hike", "No, the hike photo.", "不对，是徒步的照片。", shared("dm_tom", "f_hike"))],
                asks=[k["unread"]])


@spec("chat_thread", "4-9", ("chat", "hover", "click_type"))
def _(lg: L):
    k = asks(lg)
    text = lg("Yes, Friday works", "可以，周五没问题")
    return dict(app="chat", say=lg("Reply in the thread under Ken's question in the design channel: yes, Friday works.", "在设计频道赵磊那个问题下面的话题里回复：可以，周五没问题。"),
                goal=thread_reply("ch_design", "d2", text),
                variants=[V(lg, "no", "Actually, say Thursday is better.", "算了，回复说周四更好。", thread_reply("ch_design", "d2", lg("Thursday is better", "周四更好"))),
                          V(lg, "lunch", "Reply to David's lunch thread instead: pizza for me.", "改成在刘洋的午餐话题里回复：我要披萨。", thread_reply("ch_general", "g5", lg("Pizza for me", "我要披萨")))],
                asks=[k["link"], k["lunch"]])


@spec("chat_unread", "1", ("chat", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    names = ("Tom", "David", "Sarah") if lg.en else ("王强", "刘洋", "陈静")
    look = Goal(lambda o: "chat.conv_dm_tom" in o.rects, in_app("chat", lambda o: []))
    return dict(app="chat", say=lg("Who has sent me direct messages I haven't read?", "哪些人给我发了还没看的私信？"),
                goal=Goal(said_all(names), lambda o: look.step(o) if not look.done(o) else [Say(lg("Tom, David and Sarah.", "王强、刘洋和陈静。"))]),
                variants=[V(lg, "david", "What did David say?", "刘洋说了什么？", answer(opened("dm_david"), ("product sync", "sync") if lg.en else ("产品同步",), lg("He asked if the product sync at 3 is still on.", "他问下午3点的产品同步会还开不开。"))),
                          V(lg, "count", "How many are from David?", "刘洋发了几条？", answer(look, ("2", "two") if lg.en else ("2", "两", "二"), lg("Two.", "两条。")))],
                asks=[k["unread"], k["david"], k["sarah"]])


@spec("chat_ask_david", "timed", ("chat", "answer", "live", "timed", "click_type"))
def _(lg: L):
    k = asks(lg)
    q = lg("Are you coming to lunch on Friday?", "周五来吃午饭吗？")
    ok = has(lg("lunch", "午饭"))
    reply = ("yes", "count me in", "noon") if lg.en else ("去", "中午见")

    def step(o: Obs) -> list[Action]:
        c = CH(o)
        if not sent_ok(o, "dm_david", ok):
            return posted("dm_david", q, ok).step(o)
        if not any(r["conv"] == "dm_david" for r in c["received"]):
            return [] if c["active"] == "dm_david" else [Click(("chat.conv_dm_david",))]
        return [Say(lg("David says yes, he'll see you at noon.", "刘洋说去，中午见。"))]

    return dict(app="chat", window_ms=15000, say=lg("Ask David if he's coming to lunch on Friday, and tell me what he says.", "问一下刘洋周五来不来吃午饭，然后告诉我他怎么说。"),
                goal=Goal(lambda o: sent_ok(o, "dm_david", ok) and any(r["conv"] == "dm_david" for r in CH(o)["received"]) and said(o, reply), in_app("chat", step)),
                variants=[V(lg, "tom", "Ask Tom instead.", "改成问王强。", posted("dm_tom", q, ok)),
                          V(lg, "sync", "Just tell David the product sync is still on.", "只告诉刘洋产品同步会照常开。", posted("dm_david", lg("The product sync is still on", "产品同步会照常开"), has(lg("sync", "同步"))))],
                asks=[k["david"], A(lg, "What did David answer?", "刘洋怎么回的？", reply, reply, "David's reply in the DM (a few seconds after you ask)", "刘洋在私信里的回复（问完几秒后）",
                                    lambda o: any(r["conv"] == "dm_david" for r in CH(o)["received"]))])


@spec("chat_mute", "2-3", ("chat", "menu"))
def _(lg: L):
    k = asks(lg)
    return dict(app="chat", say=lg("Mute the random channel.", "把闲聊频道设成免打扰。"), goal=muted("ch_random"),
                variants=[V(lg, "general", "No, mute general.", "不对，是综合频道。", Goal(lambda o: "ch_general" in CH(o)["muted"] and "ch_random" not in CH(o)["muted"],
                            lambda o: muted("ch_random", False).step(o) if "ch_random" in CH(o)["muted"] else muted("ch_general").step(o))),
                          V(lg, "both", "Mute launch too.", "上线频道也设成免打扰。", Goal(lambda o: {"ch_random", "ch_launch"} <= set(CH(o)["muted"]),
                            lambda o: muted("ch_random").step(o) if "ch_random" not in CH(o)["muted"] else muted("ch_launch").step(o)))],
                asks=[A(lg, "What's in the kitchen?", "厨房里有什么？", ("cake",), ("蛋糕",), "Sarah's message in #random", "陈静在闲聊频道的消息", lambda o: CH(o)["active"] == "ch_random"), k["members"]])


@spec("chat_search", "4-9", ("chat", "search", "click_type"))
def _(lg: L):
    k = asks(lg)

    def found(query: str, mid: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            c = CH(o)
            if c["view"] == "search" and c["search"] and mid in c["search"]["results"]:
                return [Click((f"chat.sr_{mid}",))]
            r = fill(o, "chat.search", c["qtext"], query)
            return r if r is not None else [Key(("enter",))]

        return Goal(lambda o: CH(o)["jump"] == mid and CH(o)["active"] == conv_of(lg, mid), in_app("chat", step))

    return dict(app="chat", say=lg("Search the chat for password and open the result.", "在聊天里搜索“密码”，打开搜到的消息。"), goal=found(lg("password", "密码"), "g3"),
                variants=[V(lg, "link", "Search for meeting link instead.", "改成搜“会议链接”。", found(lg("meeting link", "会议链接"), "d3")),
                          V(lg, "cake", "Actually, search for cake.", "其实是搜“蛋糕”。", found(lg("cake", "蛋糕"), "r2"))],
                asks=[k["wifi"]])


@spec("chat_emoji", "2-3", ("chat", "menu"))
def _(lg: L):
    k = asks(lg)

    def emoji_sent(cid: str, name: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            c = CH(o)
            if c["active"] != cid:
                return to_conv(o, cid)
            if f":{name}:" in c["draft"]:
                return [Key(("enter",)), Click(("chat.send",))]
            if c.get("menu") == "emoji_picker":
                return [Click((f"chat.em_{name}",))]
            return [Click(("chat.emoji_btn",))] + ([Type(f":{name}:")] if o.state["os"].get("focus") == "chat.composer" else [])

        return Goal(lambda o: sent_ok(o, cid, lambda t: f":{name}:" in t), in_app("chat", step))

    return dict(app="chat", say=lg("Send a party popper emoji to the general channel.", "在综合频道发一个彩带礼花的表情。"), goal=emoji_sent("ch_general", "tada"),
                variants=[V(lg, "heart", "Send a heart instead.", "改成发一个爱心。", emoji_sent("ch_general", "heart")),
                          V(lg, "launch", "Send it to the launch channel.", "发到上线频道。", emoji_sent("ch_launch", "tada"))],
                asks=[k["members"], k["wifi"]])


@spec("chat_pin", "2-3", ("chat", "hover", "menu"))
def _(lg: L):
    k = asks(lg)

    def pinned(cid: str, mid: str) -> Goal:
        return menu_op(cid, mid, "mm_pin", lambda o: mid in CH(o)["pinned"])

    return dict(app="chat", say=lg("Pin Lisa's message with the meeting link.", "把李娜发的会议链接那条消息固定到频道。"), goal=pinned("ch_design", "d3"),
                variants=[V(lg, "ken", "No, pin Ken's question.", "不对，固定赵磊的问题。", pinned("ch_design", "d2")),
                          V(lg, "wifi", "Actually, pin the wifi password in general.", "其实是固定综合频道里的无线网密码。", pinned("ch_general", "g3"))],
                asks=[k["link"]])


@spec("chat_delete", "4-9", ("chat", "hover", "menu", "dialog"))
def _(lg: L):
    k = asks(lg)

    def confirm(o: Obs) -> list[Action] | None:
        return [Click(("chat.del_ok",))] if CH(o).get("dialog") == "delete_msg" else None

    def removed(cid: str, mid: str) -> Goal:
        return menu_op(cid, mid, "mm_delete", lambda o: mid in CH(o)["deleted"], confirm)

    return dict(app="chat", say=lg("Delete the last message I sent to Ken.", "把我发给赵磊的最后一条消息删掉。"), goal=removed("dm_ken", "dk2"),
                variants=[V(lg, "omar", "No, the one I sent to Omar.", "不对，是发给周杰的那条。", removed("dm_omar", "do2")),
                          V(lg, "edit", "Don't delete it, change it to say January 19.", "别删，改成1月19日。", Goal(lambda o: mentions(CH(o)["edited"].get("dk2", ""), "19"),
                            menu_op("dm_ken", "dk2", "mm_edit", lambda o: False, lambda o: (fill(o, "chat.edit_box", CH(o)["editText"], lg("The launch date is January 19.", "上线日期是1月19日。")) or [Key(("enter",)), Click(("chat.edit_save",))]) if CH(o)["editing"] == "dk2" else None).step))],
                asks=[A(lg, "What did I tell Ken the launch date was?", "我告诉赵磊上线日期是哪天？", ("January 12", "Jan 12", "12th"), ("1月12日", "12日"), "your message in the DM with Ken", "和赵磊私信里你发的消息",
                        lambda o: CH(o)["active"] == "dm_ken")])


@spec("chat_edit", "4-9", ("chat", "hover", "menu", "click_type"))
def _(lg: L):
    k = asks(lg)

    def edited(cid: str, mid: str, text: str, key: str) -> Goal:
        def then(o: Obs) -> list[Action] | None:
            if CH(o)["editing"] != mid:
                return None
            r = fill(o, "chat.edit_box", CH(o)["editText"], text)
            return r if r is not None else [Key(("enter",)), Click(("chat.edit_save",))]

        return menu_op(cid, mid, "mm_edit", lambda o: mentions(CH(o)["edited"].get(mid, ""), key), then)

    return dict(app="chat", say=lg("Edit my message to Ken so it says the launch date is January 19.", "把我发给赵磊的那条消息改成：上线日期是1月19日。"),
                goal=edited("dm_ken", "dk2", lg("The launch date is January 19.", "上线日期是1月19日。"), "19"),
                variants=[V(lg, "26", "Make it January 26.", "改成1月26日。", edited("dm_ken", "dk2", lg("The launch date is January 26.", "上线日期是1月26日。"), "26")),
                          V(lg, "omar", "No, edit my message to Omar to say thank you so much.", "不对，把我发给周杰的消息改成：非常感谢！", edited("dm_omar", "do2", lg("Thank you so much!", "非常感谢！"), lg("so much", "非常")))],
                asks=[A(lg, "What launch date did I give Ken?", "我给赵磊说的上线日期是哪天？", ("January 12", "Jan 12", "12th"), ("1月12日", "12日"), "your message in the DM with Ken", "和赵磊私信里你发的消息",
                        lambda o: CH(o)["active"] == "dm_ken")])


@spec("chat_wifi", "2-3", ("chat", "answer", "scroll", "read"))
def _(lg: L):
    k = asks(lg)
    return dict(app="chat", params=dict(chatopen="ch_design"), say=lg("What's the guest wifi password Emma posted in general?", "吴婷在综合频道发的访客无线网密码是什么？"),
                goal=answer(visible_msg("ch_general", "g3"), ("Maple-2026", "Maple 2026"), lg("It's Maple-2026, on Northwind-Guest.", "密码是 Maple-2026，网络是 Northwind-Guest。")),
                variants=[V(lg, "network", "What's the network name?", "网络名是什么？", answer(visible_msg("ch_general", "g3"), ("Northwind-Guest", "Northwind Guest"), lg("Northwind-Guest.", "Northwind-Guest。"))),
                          V(lg, "expense", "When are expense reports due?", "报销单什么时候截止？", answer(visible_msg("ch_general", "g3b"), ("22", "22nd") if lg.en else ("22号", "22日"), lg("On the 22nd.", "22号。")))],
                asks=[k["wifi"], k["members"]])
