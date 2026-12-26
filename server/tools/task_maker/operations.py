"""What a training task can ask for on the web desktop.

Every kind of change is written once: what can be chosen in a set of contents, which facts it changes (task_pool/facts.py names them),
and the next input toward it from any state of the page. Where two ways are equally good, `routes` names both and a task keeps one.
"""

import re
from datetime import date, timedelta
from typing import Any

from closed_loop.tasks import Action, Click, Drag, Key, MoveTo, Obs, Release, Scroll, Type, norm
from closed_loop.tasks_world import calendar as cal, chat, mail, settings, sheet, shop
from closed_loop.tasks_world.core import fill, focus, present, reveal, scroll

from . import spoken
from .model import listed, text
from .world import World, setting

Args = dict[str, Any]
Goal = dict[str, Any]
day = date.fromisoformat


def hovered(o: Obs, row: str, button: str) -> list[Action]:
    """The buttons of a row can be seen only while the pointer is on it."""
    return [Click((button,))] if o.state["os"].get("hover") == row else [MoveTo((row,))]


def ticked(o: Obs, mails: list[str]) -> list[Action] | None:
    """The tick boxes: other mails may still be ticked from the step before. None once only these are."""
    s = mail.M(o)
    for m in [m for m in s["sel"] if m not in mails] + [m for m in mails if m not in s["sel"]]:
        nav = mail.at_row(o, m)
        return nav if nav is not None else [Click((f"mail.cb_{m}",))]
    return None


def entered(o: Obs, field: str, value: str, want: str) -> list[Action]:
    """Fills in a field and confirms with Enter, which works only while the field has the focus."""
    r = fill(o, field, value, want)
    return r if r is not None else [Key(("enter",))] if focus(o) == field else [Click((field,))]


def searched(o: Obs, words: str) -> list[Action]:
    """The words of the last search stay in the box of the shop, but Enter works only while it has the focus."""
    steps = shop.searched(words).step(o)
    if steps[:1] == [Key(("enter",))] and focus(o) != "shop.search":
        return [Click(("shop.search_btn",))] if "shop.search_btn" in o.rects else [Click(("shop.panel_close",))]
    return steps


def found(o: Obs, product: str, words: str) -> list[Action]:
    """The page of a product."""
    s = shop.SH(o)
    return shop.card_click(o, product, "title") if s["page"] == "search" and product in (s["results"] or []) else searched(o, words)


def cart_button(o: Obs, button: str, product: str) -> list[Action]:
    """A button on the page of the cart, where the list saved for later stands below what is in the cart."""
    s = shop.SH(o)
    rows = {**{x["id"]: f"shop.del_{x['line']}" for x in s["cart"]}, **{p: f"shop.sdel_{p}" for p in s["saved"]}}
    return [Click((button,))] if present(o, button) else reveal(o, "shop.page", [*rows], product, rows.get) or scroll(o, "shop.page", 1 if present(o, "shop.checkout") else -1)


def before_event(w: World, o: Obs, event: str) -> list[Action] | None:
    """The steps to an event start from a week, or from its own day, and need its calendar to be shown."""
    c, e = cal.C(o), w.events[event]
    if c["editor"] or c["pop"]:
        return None
    if e["cal"] in c["hidden"]:
        return cal.leave(o) or [Click((f"calendar.cal_{e['cal']}",))]
    if c["view"] == "week" or (c["view"], c["anchor"]) == ("day", e["date"]):
        return None
    return [Click(("calendar.view_week" if c.get("menu") == "view_menu" else "calendar.view_btn",))]


def keys_reach(o: Obs, app: str) -> bool:
    """Shortcuts work once something in the application, or its icon, has been clicked, and not while a text field has the focus."""
    last = (o.state.get("clicks") or [{}])[-1].get("id") or ""
    return "field" not in o.state["os"] and (last.startswith(f"{app}.") or last in (f"os.app_{app}", f"os.grid_{app}"))


class Operation:
    app = ""
    look = False

    def fields(self, w: World) -> Args:
        """The arguments as a JSON schema."""
        raise NotImplementedError

    def choices(self, w: World) -> list[Args]:
        raise NotImplementedError

    def goal(self, w: World, **a: Any) -> Goal:
        raise NotImplementedError

    def routes(self, w: World, **a: Any) -> list[str]:
        return [""]

    def step(self, w: World, o: Obs, route: str, **a: Any) -> list[Action]:
        raise NotImplementedError

    def inputs(self, w: World, route: str, **a: Any) -> int:
        """About how many inputs it takes once the application is open, so that short and long tasks can be picked."""
        return 1

    def note(self, w: World, **a: Any) -> str:
        """How things are afterwards, for the model that writes the request."""
        raise NotImplementedError

    def shown(self, w: World, **a: Any) -> str | None:
        """What the button or the switch is called on the screen."""
        return None

    def typed(self, w: World, route: str, **a: Any) -> str | None:
        """What this route types into a search box. It has to come from the request."""
        return None


class MailMove(Operation):
    app = "mail"
    BUTTON = {"archive": "archive", "trash": "delete", "spam": "spam", "inbox": "inbox"}

    def fields(self, w):
        return {"mails": listed({"enum": [*w.mails]}, 1, 4), "to": {"enum": [*self.BUTTON]}}

    def choices(self, w):
        received = [m for m in w.mails.values() if m["folder"] in ("inbox", "archive", "trash", "spam")]
        out = [{"mails": [m["id"]], "to": to} for m in received for to in (("archive", "trash", "spam") if m["folder"] == "inbox" else ("inbox",))]
        inbox = [m["id"] for m in received if m["folder"] == "inbox"]
        for n in (2, 2, 2, 3, 3):
            for to in ("archive", "trash"):
                out.append({"mails": sorted(w.rng.sample(inbox, n)), "to": to})
        return out

    def goal(self, w, mails, to):
        return {"set": {f"mail.{m}.folder": None if to == "inbox" else to for m in mails}}

    def routes(self, w, mails, to):
        if to == "inbox":
            return ["open"]
        return ["tick"] if len(mails) > 1 else ["hover", "tick", "open"] + ["key"] * (to == "archive") if to != "spam" else ["tick", "open"]

    def step(self, w, o, route, mails, to):
        s, button = mail.M(o), self.BUTTON[to]
        todo = [m for m in mails if s["msgs"][m]["f"] != to]
        if s["loading"] or not todo:
            return []
        if s["view"] == "msg" and s["open"] == todo[0] and route != "tick":
            return [Key(("e",))] if route == "key" and keys_reach(o, "mail") else [Click((f"mail.m_{button}",))]
        if route == "tick" and s["view"] != "msg":
            return ticked(o, todo) or [Click((f"mail.tb_{button}",))]
        nav = mail.at_row(o, todo[0])
        if nav is not None:
            return nav
        return hovered(o, mail.row(todo[0]), f"mail.h_{button}_{todo[0]}") if route == "hover" else [Click((mail.row(todo[0]),))]

    def inputs(self, w, route, mails, to):
        return (len(mails) + 1 if route == "tick" else 2) + 2 * any(map(w.far_down, mails)) + (to == "inbox")

    def note(self, w, mails, to):
        what = w.join([w.mail(m) for m in mails])
        be = "are" if len(mails) > 1 else "is"
        return what + w.say({"archive": f" {be} in the archive", "trash": f" {be} deleted", "spam": f" {be} reported as spam", "inbox": f" {be} back in the inbox"}[to],
                            {"archive": "归档了", "trash": "删掉了", "spam": "报告成了垃圾邮件", "inbox": "回到了收件箱"}[to])

    def shown(self, w, mails, to):
        return w.say({"archive": "Archive", "trash": "Delete", "spam": "spam", "inbox": "inbox"}[to], {"archive": "归档", "trash": "删除", "spam": "垃圾邮件", "inbox": "收件箱"}[to])


class MailLabel(Operation):
    app = "mail"

    def fields(self, w):
        return {"mails": listed({"enum": [*w.mails]}, 1, 4), "label": {"enum": [*w.labels]}, "on": {"type": "boolean"}}

    def choices(self, w):
        shown = [m for m in w.mails.values() if m["folder"] == "inbox"]
        out = [{"mails": [m["id"]], "label": label, "on": label not in m["labels"]} for m in shown for label in w.labels]
        for _ in range(6):
            label = w.rng.choice([*w.labels])
            free = [m["id"] for m in shown if label not in m["labels"]]
            out.append({"mails": sorted(w.rng.sample(free, w.rng.choice([2, 2, 3]))), "label": label, "on": True})
        return out

    def goal(self, w, mails, label, on):
        return {"set": {f"mail.{m}.label.{label}": True if on else None for m in mails}}

    def routes(self, w, mails, label, on):
        return ["tick"] if len(mails) > 1 else ["tick", "open"]

    def step(self, w, o, route, mails, label, on):
        s = mail.M(o)
        todo = [m for m in mails if (label in s["msgs"][m]["l"]) != on]
        if s["loading"] or not todo:
            return []
        if s.get("menu") == "label_menu":
            # It is about the mail that is open, or else about those that are ticked.
            about = [s["open"]] if s["view"] == "msg" else s["sel"]
            return [Click((f"mail.lab_{label}",))] if {*about} <= {*todo} else [Key(("escape",))]
        if s["view"] == "msg" and s["open"] == todo[0] and route == "open":
            return [Click(("mail.m_label",))]
        nav = mail.at_row(o, todo[0]) if route == "open" or s["view"] == "msg" else ticked(o, todo)
        return nav if nav is not None else [Click((mail.row(todo[0]) if route == "open" else "mail.tb_label",))]

    def inputs(self, w, route, mails, label, on):
        return len(mails) + 2 + 2 * any(map(w.far_down, mails))

    def note(self, w, mails, label, on):
        what = w.join([w.mail(m) for m in mails])
        have = "have" if len(mails) > 1 else "has"
        return w.say(f"{what} {have} the label {w.labels[label]}" + ("" if on else " no more"), f"{what}{'带上了' if on else '不再带'}标签“{w.labels[label]}”")


class MailOpen(Operation):
    app, look = "mail", True

    def fields(self, w):
        return {"mail": {"enum": [*w.mails]}}

    def choices(self, w):
        return [{"mail": m["id"]} for m in w.mails.values() if m["folder"] == "inbox"]

    def goal(self, w, mail):
        return {"set": {"mail.view.open": mail}}

    def step(self, w, o, route, mail):
        return MAIL_OPENED(mail).step(o)

    def inputs(self, w, route, mail):
        return 1 + 2 * w.far_down(mail)

    def note(self, w, mail):
        return w.say(f"{w.mail(mail)} is open, to be read", f"{w.mail(mail)}打开着，能读到内容")


class MailFile(Operation):
    app, look = "mail", True

    def fields(self, w):
        return {"mail": {"enum": [m["id"] for m in w.mails.values() if m["attachments"]] or [""]}}

    def choices(self, w):
        return [{"mail": m["id"]} for m in w.mails.values() if m["attachments"] and m["folder"] == "inbox"]

    def goal(self, w, mail):
        return {"set": {"mail.view.open": mail, "mail.view.preview": w.mails[mail]["attachments"][0]["name"]}}

    def step(self, w, o, route, mail):
        opened = MAIL_OPENED(mail)
        if not opened.done(o):
            return opened.step(o)
        return [Click(("mail.att_0",))] if present(o, "mail.att_0") else scroll(o, "mail.msg", 1)

    def inputs(self, w, route, mail):
        return 2 + 2 * w.far_down(mail)

    def note(self, w, mail):
        return w.say(f"the file that came with {w.mail(mail)} is open", f"{w.mail(mail)}附带的文件打开着")


class MailFolder(Operation):
    """One of the folders, or all mails with one label."""

    app, look = "mail", True
    FOLDERS = {"inbox": ("the inbox", "收件箱"), "starred": ("the starred mails", "加了星标的邮件"), "sent": ("the mails that were sent", "已经发出去的邮件"), "drafts": ("the drafts of mails", "邮件草稿"),
               "archive": ("the archived mails", "归档的邮件"), "spam": ("the spam mails", "垃圾邮件"), "trash": ("the deleted mails", "删掉的邮件")}
    SHOWN = {"inbox": ("Inbox", "收件箱"), "starred": ("Starred", "已加星标"), "sent": ("Sent", "已发送"), "drafts": ("Drafts", "草稿"), "archive": ("Archive", "归档"), "spam": ("Spam", "垃圾邮件"), "trash": ("Trash", "已删除")}

    def fields(self, w):
        return {"folder": {"enum": [*self.FOLDERS, *(f"label:{i}" for i in w.labels)]}}

    def choices(self, w):
        return [{"folder": f} for f in (*self.FOLDERS, *(f"label:{i}" for i in w.labels)) if f != "inbox"]

    def goal(self, w, folder):
        return {"set": {"mail.view.folder": folder}}

    def step(self, w, o, route, folder):
        kind, _, label = folder.partition(":")
        return [] if mail.M(o)["loading"] else [Click((f"mail.label_{label}" if label else f"mail.folder_{kind}",))]

    def note(self, w, folder):
        label = folder.partition(":")[2]
        if label:
            return w.say(f"the mail program lists the mails with the label {w.labels[label]}", f"邮箱里列出带“{w.labels[label]}”标签的邮件")
        return w.say(f"the mail program lists {self.FOLDERS[folder][0]}", f"邮箱里列出{self.FOLDERS[folder][1]}")

    def shown(self, w, folder):
        return self.SHOWN[folder][w.lang == "zh"] if folder in self.SHOWN else None


class EventNew(Operation):
    app = "calendar"

    def fields(self, w):
        return {"title": text(60, 1), "date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}, "start": {"type": "string", "pattern": r"^\d{2}:\d{2}$"}, "end": {"type": "string", "pattern": r"^\d{2}:\d{2}$"}}

    def choices(self, w):
        out, taken = [], {(e["date"], e["start"][:2]) for e in w.events.values()}
        for plan in w.words["plans"]:
            for days in w.rng.sample([0, 1, 1, 2, 2, 3, 4, 5, 6, 7, 8, 10, 12], 2):
                date, start = (w.today + timedelta(days=days)).isoformat(), cal.minutes(plan["start"]) + w.rng.choice([0, 0, 30])
                a, b = (f"{m // 60:02d}:{m % 60:02d}" for m in (start, start + plan["minutes"]))
                if start + plan["minutes"] <= 23 * 60 and (date, a[:2]) not in taken and (days or start > 60 * w.now.hour + 90):
                    out.append({"title": plan["title"], "date": date, "start": a, "end": b})
        return out

    def goal(self, w, title, date, start, end):
        return {"add": {"calendar.new": [{"title": title, "when": f"{date} {start}-{end}"}]}}

    def routes(self, w, title, date, start, end):
        return ["button", "slot", "slot", "key"]

    def step(self, w, o, route, title, date, start, end):
        c = cal.C(o)
        new, pop = c["editor"], c["pop"]
        if new is not None and new["id"] is None:
            r = cal.edit_fields(o, title=title, day=date, start=start, end=end)
            # The list of times is so low that a usual scroll can jump over the one that is wanted.
            there = [cal.minutes(x.split("_")[-1]) for x in o.rects if x.startswith("calendar.st_")]
            far = bool(there) and min(abs(cal.minutes(start) - t) for t in there) > 180
            return [Scroll(a.sign, 300 if far else 100) if isinstance(a, Scroll) else a for a in r] if r is not None else [Click(("calendar.ed_save",))]
        if new is not None:
            return [Click(("calendar.ed_close",))]
        if pop and pop["kind"] == "quick" and pop["date"] == date and pop["start"] == start:
            if cal.minutes(end) - cal.minutes(start) != 60:
                return [Click(("calendar.qc_more",))]
            return entered(o, "calendar.qc_title", pop["title"], title)
        if pop:
            return [Click(("calendar.pop_close", "calendar.qc_close"))]
        if route == "key" and keys_reach(o, "calendar"):
            return [Key(("c",))]
        if route in ("button", "key"):
            return [Click(("calendar.create",))]
        nav = cal.week_of(o, date)
        if nav is None and (slot := f"calendar.slot_{date}_{start}") in o.rects:
            return [Click((slot,))]
        return nav if nav is not None else cal.grid_shows(o, start) or [Click(("calendar.create",))]

    def inputs(self, w, route, title, date, start, end):
        whole = cal.minutes(end) - cal.minutes(start) == 60
        return (3 if whole else 6) + w.away(date, start) if route == "slot" else 10 if whole else 12

    def note(self, w, title, date, start, end):
        return w.say(f"{title} is in the calendar on {spoken.date(date, 'en')}, {spoken.span(start, end, 'en')}", f"日历里有“{title}”，时间是{spoken.date(date, 'zh')}{spoken.span(start, end, 'zh')}")


class EventText(Operation):
    """The title or the notes of an event."""

    app = "calendar"

    def __init__(self, what: str):
        self.what, self.box, self.field = what, *{"title": ("ed_title", "title"), "notes": ("ed_desc", "desc")}[what]

    def fields(self, w):
        return {"event": {"enum": [*w.timed]}, self.what: text(90, 1)}

    def choices(self, w):
        return [{"event": e, self.what: words} for e, words in w.words["titles" if self.what == "title" else "notes"].items() if self.what == "title" or not w.events[e]["desc"]]

    def goal(self, w, event, **new):
        return {"set": {f"calendar.{event}.{self.what}": new[self.what]}}

    def step(self, w, o, route, event, **new):
        nav = before_event(w, o, event) or cal.editor_open(o, event)
        if nav is not None:
            return nav
        r = fill(o, f"calendar.{self.box}", cal.C(o)["editor"][self.field], new[self.what])
        return r if r is not None else [Click(("calendar.ed_save",))]

    def inputs(self, w, route, event, **new):
        return 5 + w.away(w.events[event]["date"], w.events[event]["start"])

    def note(self, w, event, **new):
        words = new[self.what]
        if self.what == "title":
            return w.say(f"{w.event(event)} has another title: {words}", f"{w.event(event)}换了标题，叫“{words}”")
        return w.say(f"in the notes of {w.event(event)} stands: {words}", f"{w.event(event)}的备注里写着“{words}”")


class CalendarShown(Operation):
    app = "calendar"

    def fields(self, w):
        return {"calendar": {"enum": [*w.calendars]}, "shown": {"type": "boolean"}}

    def choices(self, w):
        return [{"calendar": c, "shown": False} for c in w.calendars]

    def goal(self, w, calendar, shown):
        return {"set": {f"calendar.hidden.{calendar}": None if shown else True}}

    def step(self, w, o, route, calendar, shown):
        return cal.leave(o) or [Click((f"calendar.cal_{calendar}",))]

    def note(self, w, calendar, shown):
        name = w.calendars[calendar]
        return w.say(f"the calendar {name} is {'shown again' if shown else 'hidden, its events cannot be seen'}", f"“{name}”这个日历{'又显示出来了' if shown else '隐藏了，看不到里面的日程'}")


class CalendarView(Operation):
    app, look = "calendar", True

    def fields(self, w):
        return {"view": {"enum": ["day", "month"]}}

    def choices(self, w):
        return [{"view": "day"}, {"view": "month"}]

    def goal(self, w, view):
        return {"set": {"calendar.view.as": view}}

    def routes(self, w, view):
        return ["menu", "menu", "key"]

    def step(self, w, o, route, view):
        if cal.C(o).get("menu") == "view_menu":
            return [Click((f"calendar.view_{view}",))]
        if cal.C(o)["pop"]:
            return [Click(("calendar.pop_close", "calendar.qc_close"))]
        return cal.leave(o) or ([Key((view[0],))] if route == "key" and keys_reach(o, "calendar") else [Click(("calendar.view_btn",))])

    def inputs(self, w, route, view):
        return 2

    def note(self, w, view):
        return w.say(f"the calendar shows {'nothing but today' if view == 'day' else 'the whole month at once'}", f"日历{'只显示今天这一天' if view == 'day' else '一次显示整个月'}")

    def shown(self, w, view):
        return w.say(view, {"day": "日视图", "month": "月视图"}[view])


class CalendarTo(Operation):
    """Which day, week or month the calendar shows."""

    app, look = "calendar", True

    def fields(self, w):
        return {"view": {"enum": ["day", "week", "month"]}, "date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}}

    def first(self, view, date):
        """The first of the days that are shown together with this one."""
        return cal.monday(date) if view == "week" else date[:8] + "01" if view == "month" else date

    def choices(self, w):
        today, monday = w.today, day(cal.monday(w.today.isoformat()))
        months = [today, today, today.replace(day=1) + timedelta(days=32)]
        out = [("day", today + timedelta(days=n)) for n in (0, 0, 0, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9)] + [("week", monday + timedelta(days=n)) for n in (-7, 7, 7, 14, 21)] + [("month", d) for d in months]
        return [{"view": view, "date": self.first(view, d.isoformat())} for view, d in out]

    def goal(self, w, view, date):
        one, more = day(self.first(view, date)), {"day": 1, "week": 7, "month": 31}[view]
        days = [(one + timedelta(days=n)).isoformat() for n in range(more)]
        return {"set": {"calendar.view.as": view, "calendar.view.from": {"any": [d for d in days if self.first(view, d) == self.first(view, date)]}}}

    def pages(self, w, view, date):
        """How many times the arrow has to be clicked, seen from the week in which everything starts."""
        old, new = day(self.first(view, cal.monday(w.today.isoformat()))), day(self.first(view, date))
        return abs((new - old).days) // {"day": 1, "week": 7, "month": 28}[view]

    def routes(self, w, view, date):
        near, now = self.pages(w, view, date) < 4, self.first(view, date) == self.first(view, w.today.isoformat())
        return ["small month"] * (view != "month") + ["heading", "heading"] * (view == "day") + ["arrows", "arrows key"] * near + ["today"] * (now and view == "day")

    def step(self, w, o, route, view, date):
        c = cal.C(o)
        if c.get("menu") == "view_menu":
            return [Key(("escape",)) if c["view"] == view else Click((f"calendar.view_{view}",))]
        if c["pop"]:
            return [Click(("calendar.pop_close", "calendar.qc_close"))]
        if away := cal.leave(o):
            return away
        seen, there = (self.first(c["view"], d) for d in (c["anchor"], date))
        if route == "heading" and c["view"] != view and seen == there:
            return [Click((f"calendar.day_{date}", f"calendar.mday_{date}"))]
        if c["view"] != view and (route != "heading" or c["view"] == "search"):
            return [Key((view[0],))] if route == "arrows key" and keys_reach(o, "calendar") else [Click(("calendar.view_btn",))]
        if seen == there:
            return []
        if route == "today":
            return [Click(("calendar.today",))]
        if route != "arrows" and route != "arrows key" and f"calendar.mini_{date}" in o.rects:
            return [Click((f"calendar.mini_{date}",))]
        return [Click(("calendar.next" if there > seen else "calendar.prev",))]

    def inputs(self, w, route, view, date):
        moves = min(1, self.pages(w, view, date)) if route in ("small month", "today") else self.pages(w, view, date)
        return 1 + (date > (day(cal.monday(w.today.isoformat())) + timedelta(days=6)).isoformat()) if route == "heading" else moves + 2 * (view != "week")

    def note(self, w, view, date):
        date = self.first(view, date)
        monday, away = day(cal.monday(w.today.isoformat())), (day(date) - w.today).days
        if view == "day":
            name = spoken.date(date, w.lang)
            close = {0: ("today", "今天"), 1: ("tomorrow", "明天")}.get(away, (spoken.DAYS["en"][day(date).weekday()], spoken.DAYS["zh"][day(date).weekday()]) if (day(date) - monday).days < 7 else None)
            name = close[w.lang == "zh"] if close and w.briefly(True) else w.say(f"today ({name})", f"今天（{name}）") if away == 0 else name
            return w.say(f"the calendar is turned to the page of a single day, {name}", f"日历翻到了{name}那一天，只看这一天")
        if view == "month":
            now = self.first(view, w.today.isoformat()) == date
            month = w.say(spoken.MONTHS[int(date[5:7]) - 1], f"{spoken.number(int(date[5:7]), 'zh')}月")
            if now and w.briefly(True):
                return w.say("the calendar shows this whole month at once", "日历一次显示这一整个月")
            return w.say(f"the calendar shows the whole month of {month}{', which is this month,' if now else ''} at once", f"日历一次显示{month}{'（这个月）' if now else ''}整个月")
        end = (day(date) + timedelta(days=6)).isoformat()
        name = {-1: ("last week", "上一周"), 0: ("this week", "这一周"), 1: ("next week", "下一周"), 2: ("the week after next", "下下周")}.get((day(date) - monday).days // 7)
        if name and w.briefly(True):
            return w.say(f"the calendar shows {name[0]}", f"日历显示{name[1]}")
        return w.say(f"the calendar shows {name[0] if name else 'a week'}, from {spoken.date(date, 'en')} to {spoken.date(end, 'en')}", f"日历显示{name[1] if name else '一周'}，从{spoken.date(date, 'zh')}到{spoken.date(end, 'zh')}")


class EventOpen(Operation):
    app, look = "calendar", True

    def fields(self, w):
        return {"event": {"enum": [*w.events]}}

    def choices(self, w):
        return [{"event": e} for e in w.timed]

    def goal(self, w, event):
        return {"set": {"calendar.view.open": event}}

    def step(self, w, o, route, event):
        return before_event(w, o, event) or cal.popped(event).step(o)

    def inputs(self, w, route, event):
        return 1 + w.away(w.events[event]["date"], w.events[event]["start"])

    def note(self, w, event):
        return w.say(f"{w.event(event)} is open, with its details", f"{w.event(event)}打开着，能看到详情")


class ChatAnswer(Operation):
    app = "chat"

    def fields(self, w):
        return {"message": {"enum": [m for m in w.messages if w.messages[m]["conv"].startswith("ch_")]}, "text": text(120, 1)}

    def choices(self, w):
        return [{"message": m, "text": words} for m, words in w.words["answers"].items()]

    def goal(self, w, message, text):
        return {"add": {"chat.sent": [{"to": w.messages[message]["conv"], "under": message, "text": text}]}}

    def routes(self, w, message, text):
        return ["enter", "button"]

    def step(self, w, o, route, message, text):
        c = chat.CH(o)
        if c["thread"] == message:
            draft = c["thdraft"] or ""
            return entered(o, "chat.th_composer", draft, text) if route == "enter" else fill(o, "chat.th_composer", draft, text) or [Click(("chat.th_send",))]
        nav = chat.shown(o, w.messages[message]["conv"], message)
        if nav is not None:
            return nav
        if f"chat.replies_{message}" in o.rects:
            return [Click((f"chat.replies_{message}",))]
        cut_off = o.state["os"].get("hover") == f"chat.msg_{message}" and f"chat.thread_{message}" not in o.rects
        return [Scroll(-1, 100)] if cut_off else hovered(o, f"chat.msg_{message}", f"chat.thread_{message}")

    def note(self, w, message, text):
        m = w.messages[message]
        who, where = w.people[m["from"]]["name"], w.convs[m["conv"]]["name"]
        if w.briefly(sum((x["conv"], x["from"]) == (m["conv"], m["from"]) for x in w.messages.values()) == 1):
            return w.say(f"under what {who} wrote in the channel {where} stands this answer: {text}", f"频道“{where}”里{who}那条消息下面有一条回复：{text}")
        return w.say(f'under what {who} wrote in the channel {where} ("{m["text"]}"), this answer: {text}', f"频道“{where}”里{who}那条消息（“{m['text']}”）下面有一条回复：{text}")


class ChatOpen(Operation):
    app, look = "chat", True

    def fields(self, w):
        return {"conversation": {"enum": [*w.convs]}}

    def choices(self, w):
        return [{"conversation": c} for c in w.convs]

    def goal(self, w, conversation):
        return {"set": {"chat.view.open": conversation}}

    def step(self, w, o, route, conversation):
        return chat.to_conv(o, conversation)

    def note(self, w, conversation):
        name = w.conv(conversation)
        return w.say(f"{name} is open", f"{name}打开着")


class Cart(Operation):
    """How many of a product are in the shopping cart."""

    app = "shop"

    def fields(self, w):
        colors, sizes = ({x for p in w.products.values() for x in p[k]} if k == "sizes" else {c["name"] for p in w.products.values() for c in p[k]} for k in ("colors", "sizes"))
        return {"product": {"enum": [*w.products]}, "color": {"enum": ["", *sorted(colors)]}, "size": {"enum": [0, *sorted(sizes)]}, "count": {"type": "integer", "minimum": 0, "maximum": 5}}

    def choices(self, w):
        out = []
        for i, p in w.products.items():
            if not p["stock"] or i in (w.deal, *w.saved):
                continue
            if i in w.cart:
                out += [{"product": i, "color": "", "size": 0, "count": n} for n in range(6) if n != w.cart[i] and abs(n - w.cart[i]) < 4 or n == 0]
                continue
            for n in (1, 1, 1, 2, 3):
                color, size = w.rng.choice([c["name"] for c in p["colors"]] or [""]), w.rng.choice(p["sizes"] or [0])
                out.append({"product": i, "color": color, "size": size, "count": n})
        return out

    def key(self, w, product, color, size):
        p = w.products[product]
        ids = {c["name"]: c["id"] for c in p["colors"]}
        return ".".join(filter(None, [product, ids.get(color), str(size) if size in p["sizes"] else ""]))

    def typed(self, w, route, product, color, size, count):
        return None if product in w.cart else w.search(product, route)

    def goal(self, w, product, color, size, count):
        return {"set": {f"shop.cart.{self.key(w, product, color, size)}": count or None}}

    def routes(self, w, product, color, size, count):
        p = w.products[product]
        return ["", "drop"] if product in w.cart and not count else [""] if product in w.cart else ["brand", "kind"] + ["brand card", "kind card"] * (count == 1 and not p["colors"] and not p["sizes"])

    def step(self, w, o, route, product, color, size, count):
        s = shop.SH(o)
        if s["loading"]:
            return []
        ids = {c["name"]: c["id"] for c in w.products[product]["colors"]}
        line = next((x for x in s["cart"] if (x["id"], x["color"], x["size"]) == (product, ids.get(color), size or None)), None)
        if line or product in s["saved"]:
            button = f"{'del' if not count and route != 'drop' else 'inc' if line['qty'] < count else 'dec'}_{line['line']}" if line else f"move_{product}"
            return shop.in_cart_page(o) or cart_button(o, f"shop.{button}", product)
        if s["page"] != "product" or s["product"] != product:
            card = f"shop.{'add' if route.endswith('card') else 'title'}_{product}"
            if s["page"] == "home" and card in o.rects:
                return [Click((card,))]
            if route.endswith("card") and s["page"] == "search" and product in (s["results"] or []):
                return shop.card_click(o, product, "add")
            return found(o, product, w.search(product, route))
        if s.get("menu") == "qty_menu":
            return [Click((f"shop.pq_{count}",))]
        for want, have, button in ((ids.get(color), s["color"], f"color_{ids.get(color)}"), (size or None, s["size"], f"size_{size}"), (count, s["qty"], "qty_btn"), (True, False, "add_cart")):
            if want != have:
                return [Click((f"shop.{button}",))] if present(o, f"shop.{button}") else scroll(o, "shop.page", -1 if present(o, "shop.reviews") else 1)
        return []

    def inputs(self, w, route, product, color, size, count):
        if product in w.cart:
            return 1 + (abs(w.cart[product] - count) if count or route == "drop" else 1)
        return (4 if route.endswith("card") else 5) + bool(color) + bool(size) + 2 * (count > 1)

    def note(self, w, product, color, size, count):
        name, detail = w.product(product), w.join([x for x in (color, str(size or "")) if x])
        if product not in w.cart:
            return w.say(f"{spoken.number(count, 'en')} of {name}{f' ({detail})' if detail else ''} {'is' if count == 1 else 'are'} in the shopping cart", f"购物车里有了{name}{f'（{detail}）' if detail else ''}，数量是{spoken.number(count, 'zh')}")
        if not count:
            return w.say(f"{name} is no longer in the shopping cart", f"购物车里没有{name}了")
        now, old = (spoken.number(n, w.lang) for n in (count, w.cart[product]))
        return w.say(f"there are {now} of {name} in the shopping cart instead of {old}", f"购物车里{name}的数量是{now}，不再是{old}")


class SavedForLater(Operation):
    app = "shop"

    def fields(self, w):
        return {"product": {"enum": [*w.products]}, "to": {"enum": ["saved", "cart", "gone"]}}

    def choices(self, w):
        return [{"product": p, "to": "saved"} for p in w.cart] * 2 + [{"product": p, "to": to} for p in w.saved for to in ("cart", "gone")]

    def goal(self, w, product, to):
        return {"set": {f"shop.cart.{product}": 1 if to == "cart" else None, f"shop.saved.{product}": True if to == "saved" else None}}

    def step(self, w, o, route, product, to):
        s, line = shop.SH(o), shop.line(o, product)
        if s["loading"]:
            return []
        if line is None and product not in s["saved"]:
            return OPERATIONS["cart"].step(w, o, "", product=product, color="", size=0, count=1)
        button = f"{'save' if to == 'saved' else 'del'}_{line['line']}" if line else f"{'move' if to == 'cart' else 'sdel'}_{product}"
        return shop.in_cart_page(o) or cart_button(o, f"shop.{button}", product)

    def inputs(self, w, route, product, to):
        return 2 if to == "saved" else 4

    def note(self, w, product, to):
        name = w.product(product)
        return w.say({"saved": f"{name} is not in the shopping cart now but on the list saved for later", "cart": f"{name} is back in the shopping cart, from the list saved for later", "gone": f"{name} is gone from the list saved for later"}[to],
                     {"saved": f"{name}不在购物车里了，留在“稍后购买”里", "cart": f"“稍后购买”里的{name}回到了购物车", "gone": f"“稍后购买”里没有{name}了"}[to])

    def shown(self, w, product, to):
        return w.say({"saved": "Save for later", "cart": "Move to cart", "gone": "Delete"}[to], {"saved": "稍后购买", "cart": "移至购物车", "gone": "删除"}[to])


class ShopLook(Operation):
    """Searches the shop, and sorts or filters what it finds."""

    app, look = "shop", True
    SORT = {"low": ("cheapest first", "价格从低到高"), "high": ("most expensive first", "价格从高到低"), "rating": ("best rated first", "评分高的在前")}
    FILTER = {"rating4": ("only with four stars or more", "只看四星及以上"), "free": ("only with free delivery", "只看包邮的")}

    def fields(self, w):
        return {"kind": {"enum": [*w.kinds]}, "sort": {"enum": ["", *self.SORT]}, "filter": {"enum": ["", *self.FILTER]}, "brand": {"enum": ["", *(p["brand"] for p in w.products.values())]}}

    def choices(self, w):
        out = []
        for k in w.kinds:
            plain = {"kind": k, "sort": "", "filter": "", "brand": ""}
            brands = [p["brand"] for p in w.products.values() if p["cat"] == k]
            out += [plain, plain | {"sort": w.rng.choice([*self.SORT])}, plain | {"filter": w.rng.choice([*self.FILTER])}, plain | {"brand": w.rng.choice(brands)}, plain | {"sort": "low", "filter": w.rng.choice([*self.FILTER])}]
        return out

    def typed(self, w, route, kind, sort, filter, brand):
        return w.kinds[kind]

    def goal(self, w, kind, sort, filter, brand):
        filters = {f"shop.view.filter.{f}": True if f == filter else None for f in self.FILTER}
        return {"set": {"shop.view.query": w.kinds[kind], "shop.view.sort": sort or "featured", "shop.view.filter.brands": [brand] if brand else None, **filters}}

    def step(self, w, o, route, kind, sort, filter, brand):
        s, words = shop.SH(o), w.kinds[kind]
        if s["loading"]:
            return []
        if s["page"] != "search" or norm(s["query"]) != norm(words):
            return searched(o, words)
        ticked = {f"brand_{b}" for b in s["filters"]["brands"]} | {f for f in self.FILTER if s["filters"].get(f)}
        for name in sorted(ticked ^ {x for x in (filter, brand and f"brand_{brand}") if x}):
            above = any(present(o, f"shop.{x}") for x in ("sort_btn", "f_rating4", "f_free"))
            return [Click((f"shop.f_{name}",))] if present(o, f"shop.f_{name}") else scroll(o, "shop.page", 1 if above else -1)
        return shop.sorted_by(words, sort or "featured").step(o)

    def inputs(self, w, route, kind, sort, filter, brand):
        return 3 + 2 * bool(sort) + bool(filter) + bool(brand)

    def note(self, w, kind, sort, filter, brand):
        i = 0 if w.lang == "en" else 1
        extra = [x for x in (self.FILTER[filter][i] if filter else "", w.say(f"only by {brand}", f"只看{brand}这个品牌") if brand else "", self.SORT[sort][i] if sort else "") if x]
        return w.say(f"the online shop shows what it finds for the word {w.kinds[kind]}", f"网上商店里显示搜“{w.kinds[kind]}”找到的东西") + "".join(w.say(", ", "，") + x for x in extra)


class ProductOpen(Operation):
    app, look = "shop", True

    def fields(self, w):
        return {"product": {"enum": [*w.products]}}

    def choices(self, w):
        return [{"product": p} for p in w.products]

    def goal(self, w, product):
        return {"set": {"shop.view.product": product}}

    def routes(self, w, product):
        return ["brand", "kind"]

    def typed(self, w, route, product):
        return w.search(product, route)

    def step(self, w, o, route, product):
        if shop.SH(o)["page"] == "home" and f"shop.title_{product}" in o.rects:
            return [Click((f"shop.title_{product}",))]
        return found(o, product, w.search(product, route))

    def inputs(self, w, route, product):
        return 4

    def note(self, w, product):
        return w.say(f"the page of {w.product(product)} in the shop is open", f"商店里{w.product(product)}的商品页打开着")


class Cell(Operation):
    app = "sheet"

    def fields(self, w):
        return {"sheet": {"enum": [*w.sheets]}, "cell": {"type": "string", "pattern": "^[A-J][0-9]{1,2}$"}, "value": text(40)}

    def choices(self, w):
        out = []
        for name, cells in w.sheets.items():
            heads = {ref[0]: v for ref, v in cells.items() if ref[1:] == "1"}
            for ref, old in cells.items():
                if ref[1:] == "1" or ref[0] == "A" or old.startswith("="):
                    continue
                if re.fullmatch(r"0\d+", old):
                    continue
                if re.fullmatch(r"\d+(\.\d+)?", old):
                    new = str(round(float(old) * w.rng.uniform(0.6, 1.5) + w.rng.randint(1, 9)))
                    if new != old and len(new) < 6 and len(old) < 8:
                        out.append({"sheet": name, "cell": ref, "value": new})
                else:
                    others = {v for r, v in cells.items() if r[0] == ref[0] and r[1:] != "1" and v != old}
                    repeated = [v for v in others if sum(x == v for x in cells.values()) > 1]
                    if repeated:
                        out.append({"sheet": name, "cell": ref, "value": w.rng.choice(sorted(repeated))})
            if "A11" in cells:
                for c in "BCD":
                    if c in heads:
                        out += [{"sheet": name, "cell": f"{c}11", "value": f"=SUM({c}2:{c}9)"}] * 2
        return out

    def goal(self, w, sheet, cell, value):
        cells = w.sheets[sheet] | {cell: value}
        old, new = w.values(w.sheets[sheet]), w.values(cells)
        return {"set": {f"sheet.{sheet}.{ref}": {"min": v - 1e-6, "max": v + 1e-6} if isinstance(v := new.get(ref), int | float) else v for ref in {**old, **new} if old.get(ref) != new.get(ref)}}

    def routes(self, w, sheet, cell, value):
        return ["type", "type", "double", "double", "bar"] if w.sheets[sheet].get(cell) else ["type"]

    def step(self, w, o, route, sheet, cell, value):
        s, name = SHEET_STATE(o), f"sheet.c_{cell}"
        to_row = lambda ref: reveal(o, "sheet.grid", [str(r) for r in range(1, 100)], ref[1:], lambda r: f"sheet.c_{ref[0]}{r}")
        if s["editing"] and focus(o) != "sheet.cell_input":
            return [Click(("sheet.cell_input",))] if "sheet.cell_input" in o.rects else to_row(s["sel"])
        if focus(o) == "sheet.title":
            return [Key(("enter",))]
        nav = SHEET_TAB(o, sheet)
        if nav is not None:
            # The name of the icon in the dock can cover the tab while the pointer is still there.
            return nav if not isinstance(nav[0], Click) or nav[0].names[0] in o.rects else [MoveTo(("sheet.grid",))]
        if s.get("menu"):
            return [Key(("escape",))]
        here = s["sel"] == cell and not s["selRow"] and not s["selCol"]
        if here and not s["editing"] and (route == "bar" or focus(o) == "sheet.fx"):
            return entered(o, "sheet.fx", s["barText"], value)
        if s["editing"]:
            if not here:
                return [Key(("escape",))]
            return entered(o, "sheet.cell_input", s["editText"], value)
        if route == "type" and here and focus(o) == "sheet.cell_input":
            return [Type(value) if value else Key(("delete",))]
        return [Click((name,), 2 if route == "double" else 1)] if name in o.rects else to_row(cell)

    def inputs(self, w, route, sheet, cell, value):
        return {"type": 3, "double": 4, "bar": 5}[route] + [*w.sheets].index(sheet)

    def note(self, w, sheet, cell, value):
        cells = w.sheets[sheet]
        row, head = cells.get(f"A{cell[1:]}", ""), cells.get(f"{cell[0]}1", "")
        if value.startswith("="):
            return w.say(f"cell {cell} in the bottom row of the sheet {sheet} holds the total of the column {head}", f"工作表“{sheet}”最下面一行的 {cell} 里是“{head}”这一列的合计")
        value, old = (spoken.number(int(v), w.lang) if v.isdigit() else v for v in (value, cells[cell]))
        there = "" if w.briefly(sum(row in s.values() for s in w.sheets.values()) == 1) else w.say(f"in the sheet {sheet}, ", f"工作表“{sheet}”里")
        return w.say(f"{there}{head} of {row} is {value} instead of {old}", f"{there}“{row}”的“{head}”是{value}，不再是{old}")


class SheetOpen(Operation):
    app, look = "sheet", True

    def fields(self, w):
        return {"sheet": {"enum": [*w.sheets]}}

    def choices(self, w):
        return [{"sheet": s} for s in w.sheets]

    def goal(self, w, sheet):
        return {"set": {"sheet.view.tab": sheet}}

    def step(self, w, o, route, sheet):
        s = SHEET_STATE(o)
        if s.get("menu"):
            return [Key(("escape",))]
        nav = SHEET_TAB(o, sheet) or []
        # The name of the icon in the dock can cover the tab while the pointer is still there.
        return [MoveTo(("sheet.grid",))] if nav and isinstance(nav[0], Click) and nav[0].names[0] not in o.rects else nav

    def note(self, w, sheet):
        return w.say(f"the workbook shows its sheet {sheet}", f"表格停在工作表“{sheet}”上")


class Setting(Operation):
    app = "settings"

    def fields(self, w):
        return {"name": {"enum": [*w.controls]}, "value": {"enum": sorted({str(v) for c in w.controls.values() for v in c.values})}}

    def choices(self, w):
        out = []
        for name, c in w.controls.items():
            if not w.reachable(name):
                continue
            values = [v for v in c.values if v != w.setting(name) and (c.how != "slider" or abs(v - w.setting(name)) >= 20)]
            out += [{"name": name, "value": str(v)} for v in values]
        return out

    def goal(self, w, name, value):
        want = w.controls[name].parse(value)
        return {"set": {f"settings.{name}": {"min": want - 5, "max": want + 5} if w.controls[name].how == "slider" else want}}

    def routes(self, w, name, value):
        c = w.controls[name]
        return [side + how for side in ("side", "side", "search") for how in ([" click", " drag"] if c.how == "slider" else [""])]

    def typed(self, w, route, name, value):
        return w.controls[name].search[w.lang == "zh"] if route.startswith("search") else None

    def step(self, w, o, route, name, value):
        c, s = w.controls[name], settings.ST(o)
        want = c.parse(value)
        if (other := w.needed(name)) and not setting(s["values"], other):
            return self.step(w, o, "side", other, "True")
        if c.how == "slider" and s.get("sliding") == name:
            return [Release()] if abs(s["values"][name] - want) <= 2 else [MoveTo((f"settings.{c.rect}_tick_{want}",))]
        if c.how == "menu" and s.get("menu") == f"menu_{name}":
            return [Click((f"settings.opt_{name}_{want}",))]
        if (s["page"], s["sub"]) != (c.page, c.sub) and route.startswith("search") and s["page"] != c.page:
            words, found = c.search[w.lang == "zh"], f"settings.sr_{c.found or c.page}"
            return [Click((found,))] if found in o.rects and norm(s["search"]) == norm(words) else fill(o, "settings.search", s["search"], words) or [Click((found,))]
        nav = settings.on_page(o, c.page, c.sub)
        if nav is not None:
            return nav
        if c.how == "slider":
            return [Drag((f"settings.{c.rect}_thumb",), (f"settings.{c.rect}_tick_{want}",))] if route.endswith("drag") else [Click((f"settings.{c.rect}_tick_{want}",))]
        return [Click((f"settings.{c.rect.format(want)}",))]

    def inputs(self, w, route, name, value):
        c = w.controls[name]
        return (3 if route.startswith("search") else 1 + bool(c.sub)) + (2 if c.how == "menu" else 1)

    def note(self, w, name, value):
        return w.controls[name].note(w, value)

    def shown(self, w, name, value):
        return w.controls[name].label[w.lang == "zh"]


class SettingsPage(Operation):
    app, look = "settings", True
    PAGES = {"wifi": ("Wi-Fi", "无线局域网"), "bluetooth": ("Bluetooth", "蓝牙"), "notifications": ("Notifications", "通知"), "sound": ("Sound", "声音"), "focus": ("Focus", "专注模式"), "appearance": ("Appearance", "外观"),
             "displays": ("Displays", "显示器"), "battery": ("Battery", "电池"), "privacy": ("Privacy & Security", "隐私与安全性"), "datetime": ("Date & Time", "日期与时间")}

    def fields(self, w):
        return {"page": {"enum": [*self.PAGES]}}

    def choices(self, w):
        return [{"page": p} for p in self.PAGES]

    def goal(self, w, page):
        return {"set": {"settings.view.page": page}}

    def step(self, w, o, route, page):
        return settings.on_page(o, page) or []

    def note(self, w, page):
        en, zh = self.PAGES[page]
        return w.say(f"the settings of the computer are open at the page {en.replace('&', 'and')}, nothing in them is changed", f"系统设置打开着，停在“{zh}”那一页，里面什么都没改")


MAIL_OPENED, SHEET_TAB, SHEET_STATE = mail.opened, sheet.tab, sheet.SS


def photo_shown(w: World, o: Obs, photo: str) -> list[Action]:
    """What it takes until the photo can be seen among all others."""
    s = o.state["photos"]
    if s["open"]:
        return [Click(("photos.close",))]
    if s["album"]:
        return [Click(("photos.all",))]
    return [] if present(o, f"photos.{photo}") else reveal(o, "photos.grid", s["shown"], photo, lambda i: f"photos.{i}") or scroll(o, "photos.grid", 1)


class PhotoOpen(Operation):
    app, look = "photos", True

    def fields(self, w):
        return {"photo": {"enum": [*w.photos]}}

    def choices(self, w):
        return [{"photo": i} for i in w.photos]

    def goal(self, w, photo):
        return {"set": {"photos.view.open": photo}}

    def step(self, w, o, route, photo):
        return photo_shown(w, o, photo) or [Click((f"photos.{photo}",), 2)]

    def note(self, w, photo):
        return w.say(f"{w.photo(photo)} is open, large enough to look at", f"{w.photo(photo)}打开着，能看大图")


class PhotoAlbum(Operation):
    """A photo is dragged onto the name of an album. It stays among all photos."""

    app = "photos"

    def fields(self, w):
        return {"photo": {"enum": [*w.photos]}, "album": {"enum": [*w.albums]}}

    def choices(self, w):
        return [{"photo": p, "album": a} for p, a in w.loose.items()]

    def goal(self, w, photo, album):
        return {"set": {f"photos.{photo}.album.{album}": True}}

    def step(self, w, o, route, photo, album):
        if drag := o.state["photos"]["drag"]:
            return [Release()] if drag["over"] == album else [MoveTo((f"photos.{album}",))]
        return photo_shown(w, o, photo) or [Drag((f"photos.{photo}",), (f"photos.{album}",))]

    def note(self, w, photo, album):
        return w.say(f"{w.photo(photo)} is in the album {w.albums[album]}", f"{w.photo(photo)}在相册“{w.albums[album]}”里")


class AlbumOpen(Operation):
    app, look = "photos", True

    def fields(self, w):
        return {"album": {"enum": [*w.albums]}}

    def choices(self, w):
        return [{"album": a} for a in w.albums]

    def goal(self, w, album):
        return {"set": {"photos.view.album": album}}

    def step(self, w, o, route, album):
        if drag := o.state["photos"]["drag"]:
            return [Release()] if drag["over"] is None else [MoveTo(("photos.grid",))]
        return [Click(("photos.close",))] if o.state["photos"]["open"] else [Click((f"photos.{album}",))]

    def note(self, w, album):
        return w.say(f"the photos program shows the photos of the album {w.albums[album]}", f"照片里打开着相册“{w.albums[album]}”")


OPERATIONS: dict[str, Operation] = {
    "mail_move": MailMove(), "mail_label": MailLabel(), "mail_open": MailOpen(), "mail_file": MailFile(), "mail_folder": MailFolder(),
    "event_new": EventNew(), "event_title": EventText("title"), "event_notes": EventText("notes"), "calendar_shown": CalendarShown(), "calendar_view": CalendarView(), "calendar_to": CalendarTo(), "event_open": EventOpen(),
    "chat_answer": ChatAnswer(), "chat_open": ChatOpen(),
    "cart": Cart(), "saved_for_later": SavedForLater(), "shop_look": ShopLook(), "product_open": ProductOpen(),
    "cell": Cell(), "sheet_open": SheetOpen(), "setting": Setting(), "settings_page": SettingsPage(), "photo_open": PhotoOpen(), "photo_album": PhotoAlbum(), "album_open": AlbumOpen(),
}
