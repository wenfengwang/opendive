"""Calendar tasks."""

from datetime import date as Date, timedelta

from ..tasks import Action, Click, Drag, Key, MoveTo, Obs, Release, norm
from .core import A, Goal, L, S, V, answer, fill, in_app, scroll, spec

TODAY = "2026-12-16"


def C(o: Obs) -> dict:
    return S(o, "calendar")


def ev(o: Obs, iid: str) -> dict | None:
    return next((e for e in C(o)["events"] if e["id"] == iid), None)


def minutes(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def monday(iso: str) -> str:
    d = Date.fromisoformat(iso)
    return (d - timedelta(days=d.weekday())).isoformat()


def week_of(o: Obs, day: str) -> list[Action] | None:
    c = C(o)
    if c["view"] not in ("week", "day") or (c["view"] == "day" and c["anchor"] != day):
        return [Click(("calendar.view_week",))] if c.get("menu") == "view_menu" else [Click(("calendar.view_btn",)), Key(("w",))]
    if c["view"] == "week" and c["week"] == monday(day):
        return None
    if c["view"] == "day":
        return None
    return [Click(("calendar.next" if monday(day) > c["week"] else "calendar.prev",)), Click((f"calendar.mini_{day}",))]


def grid_shows(o: Obs, start: str, length: int = 30) -> list[Action] | None:
    lo, hi = C(o)["shown"]
    m = minutes(start)
    if lo <= m and m + length <= hi:
        return None
    return scroll(o, "calendar.grid", 1 if m + length > hi else -1)


def leave(o: Obs) -> list[Action] | None:
    """Whatever is open over the week that the next step does not want: an editor or a popover."""
    c = C(o)
    if c["editor"] is not None:
        return [Click(("calendar.ed_close",))]
    if c.get("menu"):
        return [Key(("escape",))]
    return None


def click_event(o: Obs, iid: str) -> list[Action]:
    e = ev(o, iid)
    nav = week_of(o, e["date"])
    if nav is not None:
        return nav
    name = f"calendar.ev_{iid}"
    if name in o.rects:
        return [Click((name,))]
    if not e["allDay"]:
        return grid_shows(o, e["start"], max(30, min(90, minutes(e["end"]) - minutes(e["start"])))) or []
    return []


def popped(iid: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        c = C(o)
        if c["pop"] and c["pop"]["kind"] == "details" and c["pop"]["iid"] == iid:
            return []
        if c["pop"]:
            return [Click(("calendar.pop_close", "calendar.qc_close"))]
        return leave(o) or click_event(o, iid)

    return Goal(lambda o: (C(o)["pop"] or {}).get("iid") == iid and C(o)["pop"]["kind"] == "details", in_app("calendar", step))


def editor_open(o: Obs, iid: str) -> list[Action] | None:
    c = C(o)
    if c["editor"] is not None and c["editor"]["id"] == iid:
        return None
    if c["editor"] is not None:
        return [Click(("calendar.ed_close",))]
    if (c["pop"] or {}).get("iid") == iid:
        return [Click(("calendar.pop_edit",))]
    return popped(iid).step(o)


def menu_pick(o: Obs, prefix: str, value: str, opener: str) -> list[Action]:
    """Pick `value` from a scrolling time menu whose options are rects `<prefix>_<HH:MM>`."""
    c = C(o)
    name = f"calendar.{prefix}_{value}"
    if c.get("menu") == "time_menu" and any(r.startswith(f"calendar.{prefix}_") for r in o.rects):
        if name in o.rects:
            return [Click((name,))]
        shown = [minutes(r.split("_")[-1]) for r in o.rects if r.startswith(f"calendar.{prefix}_")]
        return scroll(o, "calendar.time_menu", 1 if minutes(value) > max(shown) else -1)
    if c.get("menu"):
        return [Key(("escape",))]
    return [Click((opener,))]


def edit_fields(o: Obs, *, title: str | None = None, day: str | None = None, start: str | None = None, end: str | None = None, location: str | None = None,
                guests: tuple[str, ...] = (), notify: int | None = None, lg: L | None = None) -> list[Action] | None:
    """The next input in an open editor toward the given fields; None when they all hold."""
    c = C(o)
    E = c["editor"]
    if title is not None:
        r = fill(o, "calendar.ed_title", E["title"], title)
        if r is not None:
            return r
    if day is not None and E["date"] != day:
        if c.get("menu") == "date_menu":
            if f"calendar.dp_{day}" in o.rects:
                return [Click((f"calendar.dp_{day}",))]
            return [Click(("calendar.dp_next" if day > E["date"] else "calendar.dp_prev",))]
        return [Key(("escape",))] if c.get("menu") else [Click(("calendar.ed_date",))]
    if start is not None and E["start"] != start:
        return menu_pick(o, "st", start, "calendar.ed_start")
    if end is not None and E["end"] != end:
        return menu_pick(o, "et", end, "calendar.ed_end")
    if location is not None:
        r = fill(o, "calendar.ed_location", E["location"], location)
        if r is not None:
            return r
    if notify is not None and E["notify"] != notify:
        if c.get("menu") == "notify_menu":
            return [Click((f"calendar.nt_{notify}",))]
        return [Key(("escape",))] if c.get("menu") else [Click(("calendar.ed_notify",))]
    for g in guests:
        if g in E["guests"]:
            continue
        if g in E["ac"]:
            return [Click((f"calendar.ed_ac_{g}",))] + ([Key(("enter",))] if E["ac"][0] == g else [])
        r = fill(o, "calendar.ed_guest", E["typed"], lg.first(g))
        return r if r is not None else []
    return None


def saved_edit(o: Obs) -> list[Action]:
    c = C(o)
    if c.get("dialog") == "recurring":
        return [Click(("calendar.rec_ok",))] if c.get("rec") == "this" else [Click(("calendar.rec_this",))]
    return [Click(("calendar.ed_save",))]


def changed(iid: str, ok, **fields) -> Goal:
    """Edit an existing event in the full editor until `ok` holds."""

    def step(o: Obs) -> list[Action]:
        if C(o).get("dialog") == "recurring":
            return saved_edit(o)
        nav = editor_open(o, iid)
        if nav is not None:
            return nav
        r = edit_fields(o, **fields)
        return r if r is not None else saved_edit(o)

    return Goal(ok, in_app("calendar", step))


def moved(iid: str, day: str, start: str) -> Goal:
    """Move an event by dragging it, or in the editor."""

    def ok(o: Obs) -> bool:
        e = ev(o, iid)
        return e is not None and e["date"] == day and e["start"] == start and C(o)["drag"] is None

    def step(o: Obs) -> list[Action]:
        c = C(o)
        slot = f"calendar.slot_{day}_{start}"
        if c["drag"] == iid:
            if c["over"] == {"date": day, "time": start}:
                return [Release()]
            return [MoveTo((slot,))] if slot in o.rects else grid_shows(o, start) or []
        if c["editor"] is not None or c.get("dialog") == "recurring" or c["pop"]:
            return changed(iid, ok, day=day, start=start).step(o)
        e = ev(o, iid)
        nav = week_of(o, e["date"]) or week_of(o, day)
        if nav is not None:
            return nav
        if f"calendar.ev_{iid}" in o.rects and slot in o.rects:
            return [Drag((f"calendar.ev_{iid}",)), Click((f"calendar.ev_{iid}",))]
        if f"calendar.ev_{iid}" not in o.rects:
            return click_event(o, iid)
        return [Click((f"calendar.ev_{iid}",))] + (grid_shows(o, start) or [])

    return Goal(ok, in_app("calendar", step))


def created(lg: L, title: str, day: str, start: str, end: str | None = None, guests: tuple[str, ...] = ()) -> Goal:
    end = end or f"{(minutes(start) + 60) // 60:02d}:{(minutes(start) + 60) % 60:02d}"

    def ok(o: Obs) -> bool:
        return any(norm(e["title"]) == norm(title) and e["date"] == day and e["start"] == start and e["end"] == end and all(g in e["guests"] for g in guests)
                   for e in C(o)["events"])

    def step(o: Obs) -> list[Action]:
        c = C(o)
        if c["editor"] is not None and c["editor"]["id"] is None:
            r = edit_fields(o, title=title, day=day, start=start, end=end, guests=guests, lg=lg)
            return r if r is not None else [Click(("calendar.ed_save",))]
        if c["editor"] is not None:
            return [Click(("calendar.ed_close",))]
        p = c["pop"]
        if p and p["kind"] == "quick" and p["date"] == day and p["start"] == start:
            if guests or minutes(end) - minutes(start) != 60:
                return [Click(("calendar.qc_more",))]
            r = fill(o, "calendar.qc_title", p["title"], title)
            return r if r is not None else [Key(("enter",)), Click(("calendar.qc_save",))]
        if p:
            return [Click(("calendar.pop_close", "calendar.qc_close"))]
        nav = week_of(o, day)
        if nav is not None:
            return nav + [Click(("calendar.create",))]
        slot = f"calendar.slot_{day}_{start}"
        if slot in o.rects:
            return [Click((slot,)), Click(("calendar.create",))]
        return (grid_shows(o, start) or []) + [Click(("calendar.create",))]

    return Goal(ok, in_app("calendar", step))


def visible_event(iid: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        out = leave(o)
        if out:
            return out
        e = ev(o, iid)
        nav = week_of(o, e["date"])
        return nav if nav is not None else grid_shows(o, e["start"]) or []

    return Goal(lambda o: f"calendar.ev_{iid}" in o.rects, in_app("calendar", step))


def deleted(iid: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        c = C(o)
        if c.get("dialog") == "recurring":
            return [Click(("calendar.rec_ok",))] if c.get("rec") == "this" else [Click(("calendar.rec_this",))]
        if (c["pop"] or {}).get("iid") == iid:
            return [Click(("calendar.pop_delete",))]
        return popped(iid).step(o)

    return Goal(lambda o: ev(o, iid) is None, in_app("calendar", step))


def asks(lg: L) -> dict:
    week = lambda o: C(o)["view"] == "week" and C(o)["week"] == "2026-12-14"
    return {
        "dentist": A(lg, "What time is my dentist appointment?", "我几点看牙医？", ("4:30", "16:30", "four thirty", "half past four"), ("4:30", "16:30", "四点半", "4点半"),
                     "the Dentist event on Friday", "周五的看牙医日程", week),
        "thu": A(lg, "Who is my meeting with on Thursday afternoon?", "周四下午我和谁开会？", ("Tom",), ("王强",), "the 1:1 on Thursday at 2 PM", "周四下午两点的一对一", week),
        "kickoff": A(lg, "When does the Q1 planning kickoff start?", "一季度计划启动会几点开始？", ("10", "10:00", "ten"), ("10点", "10:00", "十点"), "the dashed event on Friday morning", "周五上午虚线框的日程", week),
        "lunch": A(lg, "Where is lunch with Nina?", "和黄蕾在哪儿吃午饭？", ("Green Bowl",), ("绿碗",), "the Lunch with Nina event (opened)", "和黄蕾吃午饭的日程（打开后）",
                   lambda o: (C(o)["pop"] or {}).get("iid") == "e_lunch"),
        "party": A(lg, "Where is the holiday party?", "年会在哪儿？", ("Rooftop", "roof"), ("天台",), "the Holiday party on Saturday (opened)", "周六的年会（打开后）",
                   lambda o: (C(o)["pop"] or {}).get("iid") == "e_party"),
        "birthday": A(lg, "Whose birthday is this week?", "这周谁过生日？", ("Ken",), ("赵磊",), "the all-day row on Thursday", "周四的全天日程行", week),
        "today": A(lg, "What's on my calendar this afternoon?", "我今天下午有什么安排？", ("Product sync", "product"), ("产品同步",), "today's column", "今天这一列", week),
    }


@spec("cal_dentist", "1", ("calendar", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    a = ("4:30", "16:30", "four thirty", "half past four") if lg.en else ("4:30", "16:30", "四点半", "4点半")
    return dict(app="calendar", say=lg("When is my dentist appointment?", "我看牙医是什么时候？"), goal=answer(visible_event("e_dentist"), a, lg("Friday at 4:30 PM.", "周五下午4:30。")),
                variants=[V(lg, "kickoff", "And when does the planning kickoff start?", "那计划启动会几点开始？", answer(visible_event("e_kickoff"), ("10", "10:00", "ten") if lg.en else ("10点", "10:00", "十点"), lg("At 10 AM on Friday.", "周五上午10点。"))),
                          V(lg, "party", "Never mind. Where's the holiday party?", "算了，年会在哪儿？", answer(popped("e_party"), ("Rooftop", "roof") if lg.en else ("天台",), lg("On the rooftop.", "在天台。")))],
                asks=[k["dentist"], k["kickoff"], k["birthday"]])


@spec("cal_gym", "4-9", ("calendar", "scroll", "click_type"))
def _(lg: L):
    k = asks(lg)
    title = lg("Gym", "健身")
    return dict(app="calendar", say=lg("Add an event called Gym tomorrow at 7 AM.", "明天早上7点加一个日程，叫健身。"), goal=created(lg, title, "2026-12-17", "07:00"),
                variants=[V(lg, "eight", "Make it 8 instead.", "改成8点。", created(lg, title, "2026-12-17", "08:00")),
                          V(lg, "friday", "Actually, put it on Friday.", "其实放到周五吧。", created(lg, title, "2026-12-18", "07:00"))],
                asks=[k["birthday"], k["thu"]])


@spec("cal_meeting", "4-9", ("calendar", "click_type", "autocomplete", "form"))
def _(lg: L):
    k = asks(lg)
    title = lg("Budget review", "预算评审")
    return dict(app="calendar", say=lg("Create a meeting called Budget review on Friday from 2 to 3 PM and invite Sarah.", "周五下午2点到3点建一个会议，叫预算评审，邀请陈静参加。"),
                goal=created(lg, title, "2026-12-18", "14:00", "15:00", ("sarah",)),
                variants=[V(lg, "omar", "Invite Omar too.", "把周杰也请上。", created(lg, title, "2026-12-18", "14:00", "15:00", ("sarah", "omar"))),
                          V(lg, "three", "Make it 3 to 4 instead.", "改成3点到4点。", created(lg, title, "2026-12-18", "15:00", "16:00", ("sarah",)))],
                asks=[k["kickoff"], k["dentist"]])


@spec("cal_move_1on1", "2-3", ("calendar", "drag", "menu"))
def _(lg: L):
    k = asks(lg)
    return dict(app="calendar", say=lg("Move my one-on-one with Tom from Thursday to Friday, same time.", "把周四和王强的一对一挪到周五，时间不变。"), goal=moved("e_1on1", "2026-12-18", "14:00"),
                variants=[V(lg, "three", "Actually, Friday at 3.", "其实是周五3点。", moved("e_1on1", "2026-12-18", "15:00")),
                          V(lg, "wed", "No, move it to today at the same time.", "不对，挪到今天同一时间。", moved("e_1on1", TODAY, "14:00"))],
                asks=[k["thu"], k["kickoff"]])


@spec("cal_standup", "4-9", ("calendar", "menu", "dialog"))
def _(lg: L):
    k = asks(lg)
    iid = "e_standup@2026-12-17"

    def only(start: str):
        return lambda o: ev(o, iid)["start"] == start and ev(o, "e_standup@2026-12-18")["start"] == "09:30" and ev(o, "e_standup@2026-12-16")["start"] == "09:30"

    return dict(app="calendar", say=lg("Push tomorrow's standup to 10:30.", "把明天的站会推迟到10点半。"), goal=changed(iid, only("10:30"), start="10:30"),
                variants=[V(lg, "eleven", "Make it 11 instead.", "改成11点。", changed(iid, only("11:00"), start="11:00")),
                          V(lg, "cancel", "Actually, just cancel tomorrow's standup.", "算了，直接取消明天的站会。", Goal(lambda o: ev(o, iid) is None and ev(o, "e_standup@2026-12-18") is not None, deleted(iid).step))],
                asks=[A(lg, "What time is the daily standup?", "每天的站会几点？", ("9:30", "nine thirty"), ("9:30", "九点半", "9点半"), "the standup blocks each morning", "每天早上的站会", None), k["thu"]])


@spec("cal_delete_yoga", "2-3", ("calendar", "scroll"))
def _(lg: L):
    k = asks(lg)
    return dict(app="calendar", say=lg("Delete my yoga class tonight.", "把今晚的瑜伽课删掉。"), goal=deleted("e_yoga"),
                variants=[V(lg, "coffee", "Wait, delete the coffee with Jack yesterday instead.", "等等，改成删掉昨天和郑浩的咖啡。", Goal(lambda o: ev(o, "e_coffee") is None and ev(o, "e_yoga") is not None, deleted("e_coffee").step)),
                          V(lg, "move", "Don't delete it, move it to 8 PM.", "别删，挪到晚上8点。", moved("e_yoga", TODAY, "20:00"))],
                asks=[A(lg, "Where is the yoga class?", "瑜伽课在哪儿？", ("Lotus Studio", "Lotus"), ("莲花瑜伽馆", "莲花"), "the Yoga class event (opened)", "瑜伽课日程（打开后）",
                        lambda o: (C(o)["pop"] or {}).get("iid") == "e_yoga"), k["today"]])


@spec("cal_rsvp", "2-3", ("calendar",))
def _(lg: L):
    k = asks(lg)

    def rsvp(value: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            if (C(o)["pop"] or {}).get("iid") == "e_kickoff":
                return [Click((f"calendar.rsvp_{value}",))]
            return popped("e_kickoff").step(o)

        return Goal(lambda o: ev(o, "e_kickoff")["rsvp"] == value, in_app("calendar", step))

    return dict(app="calendar", say=lg("Accept David's invitation to the Q1 planning kickoff.", "接受刘洋发来的一季度计划启动会邀请。"), goal=rsvp("yes"),
                variants=[V(lg, "maybe", "Hmm, say maybe instead.", "嗯，改成可能参加。", rsvp("maybe")), V(lg, "no", "Actually, decline it.", "算了，拒绝吧。", rsvp("no"))],
                asks=[k["kickoff"], A(lg, "Who organized the kickoff?", "启动会是谁组织的？", ("David",), ("刘洋",), "the kickoff event (opened)", "启动会日程（打开后）",
                                      lambda o: (C(o)["pop"] or {}).get("iid") == "e_kickoff")])


@spec("cal_next_week", "2-3", ("calendar",))
def _(lg: L):
    k = asks(lg)
    return dict(app="calendar", say=lg("Go to next week and open the quarterly planning meeting.", "切到下周，打开季度规划会。"), goal=popped("e_quarterly"),
                variants=[V(lg, "xmas", "Show me Christmas Day instead.", "改成看圣诞节那天。", popped("e_xmas")),
                          V(lg, "back", "Never mind, go back to this week.", "算了，回到这周。", Goal(lambda o: C(o)["week"] == "2026-12-14" and C(o)["view"] == "week",
                            in_app("calendar", lambda o: leave(o) or [Click(("calendar.today", "calendar.prev"))])))],
                asks=[A(lg, "Where is the quarterly planning?", "季度规划会在哪儿开？", ("Board room", "board"), ("董事会议室",), "the quarterly planning event (opened)", "季度规划会日程（打开后）",
                        lambda o: (C(o)["pop"] or {}).get("iid") == "e_quarterly"), k["dentist"]])


@spec("cal_month", "2-3", ("calendar", "menu"))
def _(lg: L):
    k = asks(lg)

    def view(v: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            c = C(o)
            if c.get("menu") == "view_menu":
                return [Click((f"calendar.view_{v}",))]
            return leave(o) or [Click(("calendar.view_btn",)), Key((v[0],))]

        return Goal(lambda o: C(o)["view"] == v, in_app("calendar", step))

    return dict(app="calendar", say=lg("Switch to month view.", "切换到月视图。"), goal=view("month"),
                variants=[V(lg, "day", "No, the day view.", "不对，是日视图。", view("day")), V(lg, "week", "Go back to the week view.", "回到周视图吧。", view("week"))],
                asks=[k["birthday"], A(lg, "What's on Christmas Day?", "圣诞节那天有什么？", ("Christmas",), ("圣诞",), "the month view", "月视图", lambda o: C(o)["view"] == "month")])


@spec("cal_location", "4-9", ("calendar", "click_type"))
def _(lg: L):
    k = asks(lg)
    room = lg("Room 4B", "4B会议室")
    return dict(app="calendar", say=lg("Add Room 4B as the location of today's product sync.", "把今天产品同步会的地点设成4B会议室。"),
                goal=changed("e_sync", lambda o: "4b" in norm(ev(o, "e_sync")["location"]), location=room),
                variants=[V(lg, "5a", "Sorry, Room 5A.", "说错了，是5A会议室。", changed("e_sync", lambda o: "5a" in norm(ev(o, "e_sync")["location"]), location=lg("Room 5A", "5A会议室"))),
                          V(lg, "lisa", "And add Lisa as a guest.", "再把李娜加为参会人。", changed("e_sync", lambda o: "4b" in norm(ev(o, "e_sync")["location"]) and "lisa" in ev(o, "e_sync")["guests"], location=room, guests=("lisa",), lg=lg))],
                asks=[k["today"], A(lg, "Who is invited to the product sync?", "产品同步会邀请了谁？", ("David", "Ken"), ("刘洋", "赵磊"), "the Product sync event (opened)", "产品同步会日程（打开后）",
                                    lambda o: (C(o)["pop"] or {}).get("iid") == "e_sync")])


@spec("cal_hide", "1", ("calendar",))
def _(lg: L):
    k = asks(lg)

    def hidden(cal: str, on: bool) -> Goal:
        return Goal(lambda o: (cal in C(o)["hidden"]) == on, in_app("calendar", lambda o: leave(o) or [Click((f"calendar.cal_{cal}",))]))

    return dict(app="calendar", say=lg("Hide the birthdays calendar.", "把生日日历隐藏掉。"), goal=hidden("birthdays", True),
                variants=[V(lg, "personal", "No, hide my personal calendar.", "不对，隐藏个人日历。", Goal(lambda o: "personal" in C(o)["hidden"] and "birthdays" not in C(o)["hidden"],
                            in_app("calendar", lambda o: [Click(("calendar.cal_birthdays",))] if "birthdays" in C(o)["hidden"] else [Click(("calendar.cal_personal",))]))),
                          V(lg, "holidays", "Hide holidays too.", "节假日也隐藏。", Goal(lambda o: {"birthdays", "holidays"} <= set(C(o)["hidden"]),
                            in_app("calendar", lambda o: [Click((f"calendar.cal_{c}",)) for c in ("birthdays", "holidays") if c not in C(o)["hidden"]])))],
                asks=[k["birthday"], k["today"]])


@spec("cal_drag_lunch", "2-3", ("calendar", "drag"))
def _(lg: L):
    k = asks(lg)
    return dict(app="calendar", say=lg("Drag lunch with Nina to 1 PM.", "把和黄蕾的午饭拖到下午1点。"), goal=moved("e_lunch", TODAY, "13:00"),
                variants=[V(lg, "half", "Make it 12:30.", "改成12点半。", moved("e_lunch", TODAY, "12:30")),
                          V(lg, "tomorrow", "Actually, move it to tomorrow at noon.", "其实挪到明天中午12点。", moved("e_lunch", "2026-12-17", "12:00"))],
                asks=[k["lunch"], k["today"]])


@spec("cal_thursday", "1", ("calendar", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    look = Goal(lambda o: C(o)["view"] == "week" and C(o)["week"] == "2026-12-14" and "calendar.ev_e_1on1" in o.rects, visible_event("e_1on1").step)
    return dict(app="calendar", say=lg("What do I have on Thursday afternoon?", "我周四下午有什么安排？"), goal=answer(look, ("Tom",) if lg.en else ("王强",), lg("A one-on-one with Tom at 2.", "下午2点和王强一对一。")),
                variants=[V(lg, "friday", "What about Friday morning?", "那周五上午呢？", answer(visible_event("e_kickoff"), ("kickoff", "planning") if lg.en else ("启动会", "计划"), lg("The Q1 planning kickoff at 10.", "上午10点的一季度计划启动会。"))),
                          V(lg, "bday", "Is it anyone's birthday?", "有谁过生日吗？", answer(look, ("Ken",) if lg.en else ("赵磊",), lg("Ken's birthday is on Thursday.", "周四是赵磊的生日。")))],
                asks=[k["thu"], k["birthday"]])


@spec("cal_reminder", "4-9", ("calendar", "menu"))
def _(lg: L):
    k = asks(lg)
    return dict(app="calendar", say=lg("Set a reminder one hour before the dentist appointment.", "给看牙医设一个提前一小时的提醒。"),
                goal=changed("e_dentist", lambda o: ev(o, "e_dentist")["notify"] == 60, notify=60),
                variants=[V(lg, "day", "Make it one day before.", "改成提前一天。", changed("e_dentist", lambda o: ev(o, "e_dentist")["notify"] == 1440, notify=1440)),
                          V(lg, "party", "Do that for the holiday party instead.", "改成给年会设。", changed("e_party", lambda o: ev(o, "e_party")["notify"] == 60, notify=60))],
                asks=[k["dentist"], A(lg, "Where is the dentist?", "牙医诊所在哪儿？", ("Bright Smile",), ("微笑牙科",), "the Dentist event (opened)", "看牙医日程（打开后）",
                                      lambda o: (C(o)["pop"] or {}).get("iid") == "e_dentist")])


@spec("cal_concert", "2-3", ("calendar", "scroll"))
def _(lg: L):
    k = asks(lg)
    return dict(app="calendar", say=lg("Open the concert on Sunday.", "打开周日的音乐会。"), goal=popped("e_concert"),
                variants=[V(lg, "yoga", "No, tonight's yoga class.", "不对，是今晚的瑜伽课。", popped("e_yoga")),
                          V(lg, "party", "Open the holiday party instead.", "改成打开年会。", popped("e_party"))],
                asks=[A(lg, "What time does the concert start?", "音乐会几点开始？", ("7:30", "19:30", "seven thirty"), ("7:30", "19:30", "七点半", "7点半"), "the concert event on Sunday evening", "周日晚上的音乐会",
                        lambda o: "calendar.ev_e_concert" in o.rects), k["party"]])


@spec("cal_party", "2-3", ("calendar", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    return dict(app="calendar", say=lg("Where is the holiday party?", "年会在哪儿办？"), goal=answer(popped("e_party"), ("Rooftop", "roof") if lg.en else ("天台",), lg("On the rooftop.", "在天台。")),
                variants=[V(lg, "when", "What time does it start?", "几点开始？", answer(visible_event("e_party"), ("5", "5:00", "17:00", "five") if lg.en else ("5点", "17:00", "五点", "17点"), lg("At 5 PM on Saturday.", "周六下午5点。"))),
                          V(lg, "concert", "And where's the concert?", "那音乐会在哪儿？", answer(popped("e_concert"), ("Symphony Hall",) if lg.en else ("音乐厅",), lg("At Symphony Hall.", "在音乐厅。")))],
                asks=[k["party"], k["dentist"]])


@spec("cal_remind", "timed", ("calendar", "timed", "notification", "live"))
def _(lg: L):
    k = asks(lg)
    title = lg("Product sync", "产品同步会")

    def step(o: Obs) -> list[Action]:
        notes = [n for n in o.state["os"]["notes"] if n["app"] == "calendar" and n["title"] == title]
        if not notes:
            return []
        return [Click((f"os.note_{notes[0]['id']}",))] + popped("e_sync").step(o)

    return dict(app="mail", apps=("calendar", "mail"), params=dict(calremind="3"), window_ms=8000,
                say=lg("When the reminder for the product sync pops up, open it.", "产品同步会的提醒弹出来时，帮我点开。"), goal=Goal(popped("e_sync").done, step),
                variants=[V(lg, "dismiss", "Just close the reminder.", "把提醒关掉就行。", Goal(lambda o: any(n["app"] == "calendar" for n in o.state["os"]["closed"]),
                            lambda o: [Click((f"os.note_close_{n['id']}",)) for n in o.state["os"]["notes"] if n["app"] == "calendar"])),
                          V(lg, "who", "Who's in that meeting?", "那个会有谁参加？", answer(popped("e_sync"), ("David", "Ken") if lg.en else ("刘洋", "赵磊"), lg("David and Ken.", "刘洋和赵磊。")))],
                asks=[A(lg, "When does the product sync start?", "产品同步会几点开始？", ("3", "3:00", "15:00", "three"), ("3点", "15:00", "三点"), "the reminder notification at the top right", "右上角的提醒通知",
                        lambda o: any(n["app"] == "calendar" for n in o.state["os"]["notes"])), k["today"]])
