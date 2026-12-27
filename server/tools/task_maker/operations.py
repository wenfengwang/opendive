"""What a training task can ask for on the web desktop.

Every kind of change is written once: what can be chosen in a set of contents, which facts it changes (task_pool/facts.py names them),
and the next input toward it from any state of the page. Where two ways are equally good, `routes` names both and a task keeps one.
"""

import re
from datetime import date, timedelta
from typing import Any

from closed_loop.tasks import Action, Click, Drag, Key, MoveTo, Obs, Release, Scroll, Type, norm
from closed_loop.tasks_world import calendar as cal, chat, mail, settings, sheet, shop
from closed_loop.tasks_world.core import fill, focus, mentions, present, reveal, scroll, tok

from . import spoken
from .model import listed, text
from .world import World, setting

Args = dict[str, Any]
Goal = dict[str, Any]
day = date.fromisoformat
SMALL_WORDS = {*"with from that this your what when will have been about their there some more into over just".split()}


def in_words(head: str, lang: str) -> str:
    """What people say for the head of a column that is cut short, such as Mar."""
    return {"上月": "上个月", "本月": "这个月"}.get(head, head) if lang == "zh" else next((name for name in (*spoken.MONTHS, *spoken.DAYS["en"]) if head == name[:3]), head)


def hovered(o: Obs, row: str, button: str) -> list[Action]:
    """The buttons of a row can be seen only while the pointer is on it."""
    return [Click((button,))] if o.state["os"].get("hover") == row else [MoveTo((row,))]


def shared(said: str, name: str, lang: str) -> str | None:
    """The longest run of words of a name that is said as well, the way it is said. This is what somebody types into a search box."""
    parts = [*name] if lang == "zh" else name.split()
    for n in range(len(parts), 1 if lang == "zh" else 0, -1):
        for i in range(len(parts) - n + 1):
            run = ("" if lang == "zh" else " ").join(parts[i : i + n]).strip(" ,.:;!?，。：；！？、“”()（）")
            if lang == "zh" and re.search(r"[^\w]|[的了是在和我你他她它们这那有不就都也很吗呢吧啊把给到]", run) or n == 1 and (len(run) < 4 or run.casefold() in SMALL_WORDS) or len(tok(run)) < 2:
                continue
            if found := re.search(rf"(?<!\w){re.escape(run)}(?!\w)" if lang == "en" else re.escape(run), said, re.I):
                return found[0]
    return None


def to_row(o: Obs, m: str) -> list[Action] | None:
    """None once the row of a mail can be seen, otherwise the next input toward it: from a mail that is open back to the list, or out of a search."""
    s = mail.M(o)
    if s["loading"] or m in s["list"]:
        return mail.at_row(o, m)
    if s["query"] and s["msgs"][m]["f"] == "inbox":
        return [Click(("mail.search_clear",))]
    kind, _, label = s["folder"].partition(":")
    if s["view"] == "msg" and not s["query"] and (label in s["msgs"][m]["l"] if label else s["msgs"][m]["f"] == kind):
        return [Click(("mail.back",)), Click((f"mail.folder_{s['msgs'][m]['f']}",))]
    return mail.at_row(o, m)


def to_mail(o: Obs, m: str, route: str = "") -> list[Action]:
    """The next input until a mail is open. With a route such as `search Kate` it is looked up with these words."""
    s, words = mail.M(o), route.removeprefix("search").strip() if route.startswith("search") else ""
    if s["loading"] or s["view"] == "msg" and s["open"] == m:
        return []
    if words and norm(s["query"]) != norm(words):
        return entered(o, "mail.search", s["qtext"], words)
    nav = ([Click(("mail.back",))] if words and s["view"] == "msg" else None) or to_row(o, m)
    return nav if nav is not None else [Click((mail.row(m),))]


def mail_words(w: World, m: str, said: str) -> str | None:
    """What of the request finds a mail and as few others as possible. The mail program searches everything but spam and what was deleted."""
    x = w.mails[m]
    if x["folder"] in ("spam", "trash"):
        return None
    hay = [" ".join([n["from"]["name"], n["from"]["email"], n["subject"], n["body"], *n["to"]]).lower() for n in w.mails.values() if n["folder"] not in ("spam", "trash")]
    options = [words for name in (x["from"]["name"], x["subject"]) if (words := shared(said, name, w.lang))]
    return min(options, key=lambda words: sum(all(p in text for p in words.lower().split()) for text in hay), default=None)


def ticked(o: Obs, mails: list[str]) -> list[Action] | None:
    """The tick boxes: other mails may still be ticked from the step before. None once only these are."""
    s = mail.M(o)
    for m in [m for m in s["sel"] if m not in mails] + [m for m in mails if m not in s["sel"]]:
        nav = to_row(o, m)
        return nav if nav is not None else [Click((f"mail.cb_{m}",))]
    return None


def entered(o: Obs, field: str, value: str, want: str) -> list[Action]:
    """Fills in a field and confirms with Enter, which works only while the field has the focus."""
    r = fill(o, field, value, want)
    return r if r is not None else [Key(("enter",))] if focus(o) == field else [Click((field,))]


def searched(o: Obs, words: str, button: bool = False) -> list[Action]:
    """The words of the last search stay in the box of the shop, but Enter works only while it has the focus."""
    steps = shop.searched(words).step(o)
    if steps[:1] == [Key(("enter",))] and (button or focus(o) != "shop.search"):
        return [Click(("shop.search_btn",))] if "shop.search_btn" in o.rects else [Click(("shop.panel_close",))]
    return steps


def found(o: Obs, product: str, words: str, button: bool = False) -> list[Action]:
    """The page of a product."""
    s = shop.SH(o)
    return shop.card_click(o, product, "title") if s["page"] == "search" and product in (s["results"] or []) else searched(o, words, button)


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
    if c["view"] == "search" and f"calendar.res_{event}" in o.rects:
        return [Click((f"calendar.res_{event}",))]
    if c["view"] == "week" or (c["view"], c["anchor"]) == ("day", e["date"]):
        return None
    return [Click(("calendar.view_week" if c.get("menu") == "view_menu" else "calendar.view_btn",))]


def event_result(o: Obs, event: str, words: str) -> list[Action]:
    """The event among what the calendar finds for these words. It only looks for events from today on, and a click shows the details."""
    c = cal.C(o)
    if c["view"] == "search" and norm((c["search"] or {}).get("query") or "") == norm(words):
        return [Click((f"calendar.res_{event}",))] if present(o, f"calendar.res_{event}") else scroll(o, "calendar.results", 1)
    return entered(o, "calendar.search", c["qtext"], words) if "calendar.search" in o.rects else [Click(("calendar.search_btn",))]


def to_event(w: World, o: Obs, event: str, route: str) -> list[Action]:
    """The next input until the details of an event are shown."""
    c, words = cal.C(o), route.removeprefix("search").strip()
    if words and not c["editor"] and not c["pop"] and w.events[event]["cal"] not in c["hidden"]:
        return event_result(o, event, words)
    return before_event(w, o, event) or cal.popped(event).step(o)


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

    def heard(self, w: World, route: str, said: str, **a: Any) -> str | None:
        """The route with what it types taken from the request, or None if the request does not say it."""
        words = self.typed(w, route, **a)
        return route if words is None or mentions(said, words) or f" {tok(words).strip()}s " in tok(said) else None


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
        if to == "inbox" or len(mails) > 1:
            return ["open"] if to == "inbox" else ["tick"]
        # A mail that is open has a button for the archive only if it is in the inbox.
        opened = [] if to == "archive" and w.mails[mails[0]]["folder"] != "inbox" else ["open", "search"] + ["key"] * (to == "archive")
        return ["hover"] * (to != "spam") + ["tick", *opened]

    def typed(self, w, route, mails, to):
        return w.mails[mails[0]]["from"]["name"] if route.startswith("search") else None

    def heard(self, w, route, said, mails, to):
        return route if not route.startswith("search") else f"search {words}" if (words := mail_words(w, mails[0], said)) else None

    def step(self, w, o, route, mails, to):
        s, button = mail.M(o), self.BUTTON[to]
        todo = [m for m in mails if s["msgs"][m]["f"] != to]
        if s["loading"] or not todo:
            return []
        if s["view"] == "msg" and s["open"] == todo[0] and route != "tick":
            return [Key(("e",))] if route == "key" and keys_reach(o, "mail") else [Click((f"mail.m_{button}",))]
        if route == "tick" and s["view"] != "msg":
            return ticked(o, todo) or [Click((f"mail.tb_{button}",))]
        nav = to_row(o, todo[0]) if route == "hover" else to_mail(o, todo[0], route)
        return nav if nav is not None else hovered(o, mail.row(todo[0]), f"mail.h_{button}_{todo[0]}")

    def inputs(self, w, route, mails, to):
        return 5 if route.startswith("search") else (len(mails) + 1 if route == "tick" else 2) + 2 * any(map(w.far_down, mails)) + (to == "inbox")

    def note(self, w, mails, to):
        what = w.join([w.mail(m) for m in mails])
        be = "are" if len(mails) > 1 else "is"
        return what + w.say({"archive": f" {be} in the archive", "trash": f" {be} deleted", "spam": f" {be} reported as spam", "inbox": f" {be} back in the inbox"}[to],
                            {"archive": "归档了", "trash": "删掉了", "spam": "报告成了垃圾邮件", "inbox": "回到了收件箱"}[to])

    def shown(self, w, mails, to):
        return w.say({"archive": "Archive", "trash": "Delete"}.get(to), {"archive": "归档", "trash": "删除"}.get(to))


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
        return ["tick"] if len(mails) > 1 else ["tick", "open", "search"]

    def typed(self, w, route, mails, label, on):
        return w.mails[mails[0]]["from"]["name"] if route.startswith("search") else None

    def heard(self, w, route, said, mails, label, on):
        return OPERATIONS["mail_move"].heard(w, route, said, mails, "")

    def step(self, w, o, route, mails, label, on):
        s = mail.M(o)
        todo = [m for m in mails if (label in s["msgs"][m]["l"]) != on]
        if s["loading"] or not todo:
            return []
        if s.get("menu") == "label_menu":
            # It is about the mail that is open, or else about those that are ticked.
            about = [s["open"]] if s["view"] == "msg" else s["sel"]
            return [Click((f"mail.lab_{label}",))] if {*about} <= {*todo} else [Key(("escape",))]
        if s["view"] == "msg" and s["open"] == todo[0] and route != "tick":
            return [Click(("mail.m_label",))]
        if route != "tick":
            return to_mail(o, todo[0], route)
        nav = to_row(o, todo[0]) if s["view"] == "msg" else ticked(o, todo)
        return nav if nav is not None else [Click(("mail.tb_label",))]

    def inputs(self, w, route, mails, label, on):
        return 6 if route.startswith("search") else len(mails) + 2 + 2 * any(map(w.far_down, mails))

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

    def routes(self, w, mail):
        return ["", "", "search"]

    def typed(self, w, route, mail):
        return w.mails[mail]["from"]["name"] if route.startswith("search") else None

    def heard(self, w, route, said, mail):
        return OPERATIONS["mail_move"].heard(w, route, said, [mail], "")

    def step(self, w, o, route, mail):
        return to_mail(o, mail, route)

    def inputs(self, w, route, mail):
        return 4 if route.startswith("search") else 1 + 2 * w.far_down(mail)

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
        if not MAIL_OPENED(mail).done(o):
            return to_mail(o, mail)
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
    SHOWN = {"starred": ("Starred", "已加星标"), "sent": ("Sent", "已发送"), "drafts": ("Drafts", "草稿"), "archive": ("Archive", "归档"), "trash": ("Trash", "已删除")}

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
        return w.say(f"the mail program lists {self.FOLDERS[folder][0]}, just to look at them", f"邮箱里列出{self.FOLDERS[folder][1]}，只是看看有哪些")

    def shown(self, w, folder):
        return self.SHOWN[folder][w.lang == "zh"] if folder in self.SHOWN else None


class MailAll(Operation):
    """Everything in one folder or with one label at once."""

    app = "mail"
    NAMES = {"spam": ("the spam", "垃圾邮件"), "trash": ("the mails that were deleted before", "之前删掉的邮件"), "archive": ("the archived mails", "归档的邮件")}

    def fields(self, w):
        return {"list": {"enum": [*self.NAMES, *(f"label:{i}" for i in w.labels)]}, "to": {"enum": ["archive", "trash", "gone"]}}

    def mails(self, w, list):
        kind, _, label = list.partition(":")
        return [m["id"] for m in w.mails.values() if (label in m["labels"] and m["folder"] not in ("spam", "trash") if label else m["folder"] == kind)]

    def choices(self, w):
        out = [{"list": "spam", "to": "gone"}, {"list": "trash", "to": "gone"}, {"list": "archive", "to": "trash"}]
        for i in w.labels:
            some = self.mails(w, f"label:{i}")
            if len(some) > 1:
                out += [{"list": f"label:{i}", "to": "trash"}, *[{"list": f"label:{i}", "to": "archive"}] * any(w.mails[m]["folder"] == "inbox" for m in some)]
        return out

    def goal(self, w, list, to):
        return {"set": {f"mail.{m}.folder": to for m in self.mails(w, list)}}

    def routes(self, w, list, to):
        return ["button"] if (list, to) == ("spam", "gone") else ["button", "all"] if to == "gone" else ["all"]

    def step(self, w, o, route, list, to):
        s, (kind, _, label) = mail.M(o), list.partition(":")
        if "mail.empty_ok" in o.rects:
            return [Click(("mail.empty_ok",))]
        if s["loading"]:
            return []
        if s["view"] != "list" or s["folder"] != list:
            return [Click((f"mail.label_{label}" if label else f"mail.folder_{kind}",))]
        if route == "button":
            return [Click((f"mail.empty_{kind}",))]
        return [Click(("mail.selall" if {*s["sel"]} != {*s["list"]} else f"mail.tb_{'archive' if to == 'archive' else 'delete'}",))]

    def inputs(self, w, route, list, to):
        return 3

    def note(self, w, list, to):
        label = list.partition(":")[2]
        what = w.say(f"all the mails with the label {w.labels[label]}", f"带“{w.labels[label]}”标签的所有邮件") if label else self.NAMES[list][w.lang == "zh"]
        be = "is" if list == "spam" else "are"
        return what + w.say({"archive": f" {be} in the archive", "trash": f" {be} deleted", "gone": f" {be} gone for good, the folder is empty"}[to], {"archive": "都归档了", "trash": "都删掉了", "gone": "都彻底清掉了，文件夹是空的"}[to])


class MailNext(Operation):
    """The mail right above or below another one in the inbox."""

    app, look = "mail", True

    def fields(self, w):
        return {"mail": {"enum": [*w.mails]}, "to": {"enum": ["below", "above"]}}

    def choices(self, w):
        return [{"mail": m, "to": to} for m in w.inbox for to in ("below", "above") if self.other(w, m, to)]

    def other(self, w, mail, to):
        i = w.inbox.index(mail) + (1 if to == "below" else -1) if mail in w.inbox else -1
        return w.inbox[i] if 0 <= i < len(w.inbox) else None

    def goal(self, w, mail, to):
        return {"set": {"mail.view.open": self.other(w, mail, to)}}

    def step(self, w, o, route, mail, to):
        s = MAIL_STATE(o)
        return [Click((f"mail.m_{'next' if to == 'below' else 'prev'}",))] if s["view"] == "msg" and s["open"] == mail and not s["loading"] else to_mail(o, mail)

    def inputs(self, w, route, mail, to):
        return 2 + 2 * w.far_down(mail)

    def note(self, w, mail, to):
        return w.say(f"the mail that comes right {to} {w.mail(mail)} in the list is open, to be read", f"列表里紧挨着{w.mail(mail)}{'下面' if to == 'below' else '上面'}的那一封打开着，能读到内容")


class MailFind(Operation):
    """A search for a word in all mails."""

    app, look = "mail", True

    def fields(self, w):
        return {"words": text(40, 1)}

    def choices(self, w):
        names = {n for m in w.mails.values() for n in ([m["from"]["name"]] if w.lang == "zh" else [m["from"]["name"].split()[0], *(x.strip(",.:;!?()").lower() for x in m["subject"].split())])}
        hits = lambda x: sum(x.lower() in f"{m['from']['name']} {m['subject']} {m['body']}".lower() for m in w.mails.values() if m["folder"] not in ("spam", "trash"))
        return [{"words": x} for x in sorted(names) if len(x) > (1 if w.lang == "zh" else 3) and x.casefold() not in SMALL_WORDS and re.fullmatch(r"[^\W\d_]+", x) and 2 <= hits(x) <= 7]

    def goal(self, w, words):
        return {"set": {"mail.view.query": words}}

    def step(self, w, o, route, words):
        return [] if mail.M(o)["loading"] else entered(o, "mail.search", mail.M(o)["qtext"], words)

    def inputs(self, w, route, words):
        return 3

    def note(self, w, words):
        return w.say(f"the mail program shows what it finds for the word {words}", f"邮箱里显示搜“{words}”找到的邮件")


class EventNew(Operation):
    app = "calendar"

    def fields(self, w):
        return {"title": text(60, 1), "date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}, "start": {"type": "string", "pattern": r"^(\d{2}:\d{2})?$"}, "end": {"type": "string", "pattern": r"^(\d{2}:\d{2})?$"}}

    def choices(self, w):
        out, taken = [], {(e["date"], e["start"][:2]) for e in w.events.values()}
        # The calendar reports five weeks, and the first of them is the last one.
        ahead = range(14, (day(cal.monday(w.today.isoformat())) - w.today).days + 28)
        later = [n for n in ahead if (w.today + timedelta(days=n)).month != w.today.month] or ahead
        for title in w.words.get("days", []):
            out += [{"title": title, "date": (w.today + timedelta(days=n)).isoformat(), "start": "", "end": ""} for n in w.rng.sample([1, 2, 3, 4, 5, 6, 8, 11, w.rng.choice(later)], 2)]
        for plan in w.words["plans"]:
            for days in (*w.rng.sample([0, 1, 1, 2, 2, 3, 4, 5, 6, 7, 8, 10, 12], 2), w.rng.choice(later)):
                date, start = (w.today + timedelta(days=days)).isoformat(), cal.minutes(plan["start"]) + w.rng.choice([0, 0, 30])
                a, b = (f"{m // 60:02d}:{m % 60:02d}" for m in (start, start + plan["minutes"]))
                if start + plan["minutes"] <= 23 * 60 and (date, a[:2]) not in taken and (days or start > 60 * w.now.hour + 90):
                    out.append({"title": plan["title"], "date": date, "start": a, "end": b})
        return out

    def goal(self, w, title, date, start, end):
        return {"add": {"calendar.new": [{"title": title, "when": f"{date} {start}-{end}" if start else date}]}}

    def routes(self, w, title, date, start, end):
        return ["button", "slot", "slot", "slot save", "key"] if start and (day(date) - w.today).days < 14 else ["button", "button", "key"]

    def step(self, w, o, route, title, date, start, end):
        c = cal.C(o)
        new, pop = c["editor"], c["pop"]
        if new is not None and new["id"] is None:
            r = cal.edit_fields(o, title=title, day=date, start=start or None, end=end or None)
            if not start and not new["allDay"] and new["title"] == title:
                return [Key(("escape",)) if c.get("menu") else Click(("calendar.ed_allday",))]
            # The list of times is so low that a usual scroll can jump over the one that is wanted.
            there = [cal.minutes(x.split("_")[-1]) for x in o.rects if x.startswith("calendar.st_")]
            far = bool(there and start) and min(abs(cal.minutes(start) - t) for t in there) > 180
            return [Scroll(a.sign, 300 if far else 100) if isinstance(a, Scroll) else a for a in r] if r is not None else [Click(("calendar.ed_save",))]
        if new is not None:
            return [Click(("calendar.ed_close",))]
        if pop and pop["kind"] == "quick" and pop["date"] == date and pop["start"] == start:
            if cal.minutes(end) - cal.minutes(start) != 60:
                return [Click(("calendar.qc_more",))]
            r = entered(o, "calendar.qc_title", pop["title"], title)
            return [Click(("calendar.qc_save",))] if route == "slot save" and r == [Key(("enter",))] else r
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
        if not start:
            return 6
        whole = cal.minutes(end) - cal.minutes(start) == 60
        return (3 if whole else 6) + w.away(date, start) if route.startswith("slot") else 10 if whole else 12

    def note(self, w, title, date, start, end):
        if not start:
            return w.say(f"{title} is in the calendar on {spoken.date(date, 'en')}, as something that takes the whole day and has no hour", f"日历里有“{title}”，在{spoken.date(date, 'zh')}，占一整天，不写几点")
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

    def routes(self, w, event, **new):
        return ["", "", "search"] if w.events[event]["date"] >= w.today.isoformat() else [""]

    def typed(self, w, route, event, **new):
        return w.events[event]["title"] if route.startswith("search") else None

    def heard(self, w, route, said, event, **new):
        rest = said.replace(new.get("title") or "\0", " ")
        return route if not route.startswith("search") else f"search {words}" if (words := shared(rest, w.events[event]["title"], w.lang)) else None

    def step(self, w, o, route, event, **new):
        c = cal.C(o)
        if not c["editor"] and (c["pop"] or {}).get("iid") != event:
            return to_event(w, o, event, route)
        nav = before_event(w, o, event) or cal.editor_open(o, event)
        if nav is not None:
            return nav
        r = fill(o, f"calendar.{self.box}", cal.C(o)["editor"][self.field], new[self.what])
        return r if r is not None else [Click(("calendar.ed_save",))]

    def inputs(self, w, route, event, **new):
        return 5 + (3 if route.startswith("search") else w.away(w.events[event]["date"], w.events[event]["start"]))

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
        first = today.replace(day=1)
        months = [today, today, first + timedelta(days=32), first + timedelta(days=63), first - timedelta(days=1), first - timedelta(days=1)]
        out = [("day", today + timedelta(days=n)) for n in (-5, -2, -1, 0, 0, 0, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 13, 16, 20, 24)] + [("week", monday + timedelta(days=n)) for n in (-7, -7, 7, 7, 14, 21, 28)] + [("month", d) for d in months]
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
        # Seen from a week, the arrows of the small month skip the months that do not begin on a Monday.
        small = day(cal.monday(cal.monday(w.today.isoformat())[:8] + "01"))
        some = ["small month"] * (not now if view == "month" else 0 <= (day(date) - small).days < 42) + ["heading", "heading"] * (view == "day") + ["arrows", "arrows key"] * near + ["today"] * (now and view == "day")
        return some or ["arrows"]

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
        if route != "arrows" and route != "arrows key" and f"calendar.mini_{date}" in o.rects and view != "month":
            return [Click((f"calendar.mini_{date}",))]
        if route == "small month":
            return [Click(("calendar.mini_next" if there > seen else "calendar.mini_prev",))]
        return [Click(("calendar.next" if there > seen else "calendar.prev",))]

    def inputs(self, w, route, view, date):
        moves = min(1, self.pages(w, view, date)) if route in ("small month", "today") else self.pages(w, view, date)
        return 1 + (date > (day(cal.monday(w.today.isoformat())) + timedelta(days=6)).isoformat()) if route == "heading" else moves + 2 * (view != "week")

    def note(self, w, view, date):
        date = self.first(view, date)
        monday, away = day(cal.monday(w.today.isoformat())), (day(date) - w.today).days
        if view == "day":
            name = spoken.date(date, w.lang)
            week, name_en, name_zh = (day(date) - monday).days // 7, *(spoken.DAYS[x][day(date).weekday()] for x in ("en", "zh"))
            close = {-1: ("yesterday", "昨天"), 0: ("today", "今天"), 1: ("tomorrow", "明天")}.get(away, {-1: (f"{name_en} last week", f"上{name_zh}"), 0: (name_en, name_zh)}.get(week))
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

    def routes(self, w, event):
        return ["", "search"] if w.events[event]["date"] >= w.today.isoformat() else [""]

    def typed(self, w, route, event):
        return w.events[event]["title"] if route.startswith("search") else None

    def heard(self, w, route, said, event):
        return OPERATIONS["event_title"].heard(w, route, said, event)

    def step(self, w, o, route, event):
        return to_event(w, o, event, route)

    def inputs(self, w, route, event):
        return 4 if route.startswith("search") else 1 + w.away(w.events[event]["date"], w.events[event]["start"])

    def note(self, w, event):
        return w.say(f"the details of {w.event(event)} are on the screen", f"屏幕上显示着{w.event(event)}的详情")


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


def to_message(w: World, o: Obs, message: str, button: str) -> list[Action]:
    """The buttons over a message can be seen only while the pointer is on it, and they may be cut off at the top."""
    nav = chat.shown(o, w.messages[message]["conv"], message)
    if nav is not None:
        return nav
    cut_off = o.state["os"].get("hover") == f"chat.msg_{message}" and f"chat.{button}_{message}" not in o.rects
    return [Scroll(-1, 100)] if cut_off else hovered(o, f"chat.msg_{message}", f"chat.{button}_{message}")


class ChatThread(Operation):
    """The answers under a message, with the field for one more."""

    app, look = "chat", True

    def fields(self, w):
        return {"message": {"enum": [m for m in w.messages if w.messages[m]["conv"].startswith("ch_")]}}

    def choices(self, w):
        return [{"message": m} for m, x in w.messages.items() if x["conv"].startswith("ch_") and x["from"] != "me"]

    def goal(self, w, message):
        return {"set": {"chat.view.thread": message}}

    def routes(self, w, message):
        return ["row", "hover", "hover"] if w.messages[message]["thread"] else ["hover"]

    def step(self, w, o, route, message):
        if route == "row" and chat.CH(o)["active"] == w.messages[message]["conv"] and f"chat.replies_{message}" in o.rects:
            return [Click((f"chat.replies_{message}",))]
        return to_message(w, o, message, "thread")

    def inputs(self, w, route, message):
        return 2 if route == "row" else 3

    def note(self, w, message):
        if w.messages[message]["thread"]:
            return w.say(f"the answers that others gave to {w.message(message)} are open next to the chat", f"{w.message(message)}下面大家的回复在旁边打开着")
        return w.say(f"next to the chat, the place where one can answer {w.message(message)} is open, still empty", f"{w.message(message)}的回复栏在旁边打开着，还没有写字")


class ChatFind(Operation):
    """A message looked up with the search of the chat program. The route holds the words, because only a request shows which ones are said."""

    app, look = "chat", True

    def fields(self, w):
        return {"message": {"enum": [*w.messages]}}

    def choices(self, w):
        return [{"message": m} for m, x in w.messages.items() if x["from"] != "me" and len(tok(x["text"])) > (12 if w.lang == "zh" else 24) and not re.search(r"\d", x["text"])]

    def goal(self, w, message):
        return {"set": {"chat.view.at": message}}

    def routes(self, w, message):
        return ["search"]

    def typed(self, w, route, message):
        return w.messages[message]["text"]

    def heard(self, w, route, said, message):
        return f"search {words}" if (words := shared(said, w.messages[message]["text"], w.lang)) else None

    def step(self, w, o, route, message):
        c, words = chat.CH(o), route.removeprefix("search").strip()
        if c["view"] == "search" and norm((c["search"] or {}).get("query") or "") == norm(words):
            return [Click((f"chat.sr_{message}",))] if present(o, f"chat.sr_{message}") else scroll(o, "chat.results", 1)
        return entered(o, "chat.search", c["qtext"], words)

    def inputs(self, w, route, message):
        return 4

    def note(self, w, message):
        return w.say(f"with the search of the chat program, {w.message(message)} has been found and is on the screen", f"在聊天软件里搜到了{w.message(message)}，能看到它")


class ChatUnread(Operation):
    """A conversation counts as not read any more, so that somebody comes back to it."""

    app = "chat"

    def fields(self, w):
        return {"conversation": {"enum": [*w.convs]}}

    def choices(self, w):
        return [{"conversation": c} for c, x in w.convs.items() if not x["unread"] and any(m["conv"] == c for m in w.messages.values())]

    def goal(self, w, conversation):
        return {"set": {f"chat.{conversation}.unread": {"min": 1, "max": 9}}}

    def step(self, w, o, route, conversation):
        c = chat.CH(o)
        if c.get("menu") == "msg_menu":
            return [Click(("chat.mm_unread",))] if c["active"] == conversation else [Key(("escape",))]
        shown = [m for m in c["list"] or [] if f"chat.msg_{m}" in o.rects] if c["active"] == conversation else []
        return to_message(w, o, shown[-1], "more") if shown else chat.to_conv(o, conversation)

    def inputs(self, w, route, conversation):
        return 4

    def note(self, w, conversation):
        return w.say(f"{w.conv(conversation)} is marked as not read yet", f"{w.conv(conversation)}标成了未读")


class ChatDetails(Operation):
    """What a channel is about and who is in it."""

    app, look = "chat", True

    def fields(self, w):
        return {"conversation": {"enum": [*w.convs]}}

    def choices(self, w):
        return [{"conversation": c} for c in w.convs if c.startswith("ch_")]

    def goal(self, w, conversation):
        return {"set": {"chat.view.open": conversation, "chat.view.details": True}}

    def routes(self, w, conversation):
        return ["info", "info", "members"]

    def step(self, w, o, route, conversation):
        return [Click((f"chat.{'ch_info' if route == 'info' else 'members'}",))] if chat.CH(o)["active"] == conversation else chat.to_conv(o, conversation)

    def inputs(self, w, route, conversation):
        return 2

    def note(self, w, conversation):
        return w.say(f"what {w.conv(conversation)} is about and how many people are in it can be read, and nothing in it is changed", f"能看到{w.conv(conversation)}是讲什么的、里面有多少人，里面什么都没有改")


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
        return ["", "drop"] if product in w.cart and not count else [""] if product in w.cart else ["brand", "kind", "brand button", "kind button"] + ["brand card", "kind card"] * (count == 1 and not p["colors"] and not p["sizes"])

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
            card, other = (f"shop.{button}_{product}" for button in (("add", "title") if route.endswith("card") else ("title", "add")))
            if s["page"] == "home" and card in o.rects:
                steps = [Click((card,))]
            elif route.endswith("card") and s["page"] == "search" and product in (s["results"] or []):
                steps = shop.card_click(o, product, "add")
            else:
                steps = found(o, product, w.search(product, route), route.endswith("button"))
            return steps + [Click((other,))] * (steps == [Click((card,))] and other in o.rects)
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

    def routes(self, w, kind, sort, filter, brand):
        return ["", "button"] + ["tile", "tile"] * (w.tiles.get(kind) == w.kinds[kind])

    def goal(self, w, kind, sort, filter, brand):
        filters = {f"shop.view.filter.{f}": True if f == filter else None for f in self.FILTER}
        return {"set": {"shop.view.query": w.kinds[kind], "shop.view.sort": sort or "featured", "shop.view.filter.brands": [brand] if brand else None, **filters}}

    def step(self, w, o, route, kind, sort, filter, brand):
        s, words = shop.SH(o), w.kinds[kind]
        if s["loading"]:
            return []
        if s["page"] != "search" or norm(s["query"]) != norm(words):
            if route == "tile":
                return [Click((f"shop.tile_{kind}",))] if present(o, f"shop.tile_{kind}") else [Click(("shop.logo",))]
            return searched(o, words, route == "button")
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
        return ["brand", "kind", "brand button", "kind button"]

    def typed(self, w, route, product):
        return w.search(product, route)

    def step(self, w, o, route, product):
        if shop.SH(o)["page"] == "home" and f"shop.title_{product}" in o.rects:
            return [Click((f"shop.title_{product}",))]
        return found(o, product, w.search(product, route), route.endswith("button"))

    def inputs(self, w, route, product):
        return 4

    def note(self, w, product):
        return w.say(f"the page of {w.product(product)} in the shop is open", f"商店里{w.product(product)}的商品页打开着")


class ShopPage(Operation):
    """The front page of the shop, what was bought before, the offers of the day, or the cart."""

    app, look = "shop", True
    PAGES = {"home": ("logo", "the shop is back at its front page", "网上商店回到了首页"), "orders": ("orders_link", "the shop shows what was ordered before", "网上商店里显示以前的订单"),
             "deals": ("nav_1", "the shop shows the offers of today", "网上商店里显示今天的特价"), "cart": ("cart_btn", "the shopping cart is on the screen, to see what is in it", "屏幕上是购物车，能看到里面有些什么")}

    def fields(self, w):
        return {"page": {"enum": [*self.PAGES]}}

    def choices(self, w):
        return [{"page": p} for p in self.PAGES]

    def goal(self, w, page):
        return {"set": {"shop.view.page": page}}

    def step(self, w, o, route, page):
        return [] if shop.SH(o)["loading"] else [Click((f"shop.{self.PAGES[page][0]}",))]

    def note(self, w, page):
        return w.say(*self.PAGES[page][1:])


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
                if re.fullmatch(r"0\d+|0?\.\d+", old):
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
            return w.say(f"the total of the column {in_words(head, w.lang)} stands in the bottom row of the sheet {sheet}, in cell {cell}", f"工作表“{sheet}”最下面一行有“{head}”这一列的合计，在 {cell} 里")
        value, old = (spoken.number(int(v), w.lang) if v.isdigit() else v for v in (value, cells[cell]))
        by = w.by.get(f"{sheet}!{cell[1:]}")
        there = "" if (by and "sheet" not in by) or not by and w.briefly(sum(row in s.values() for s in w.sheets.values()) == 1) else w.say(f"in the sheet {sheet}, ", f"工作表“{sheet}”里")
        return w.say(f"{there}for {row}, {in_words(head, w.lang)} is {value} instead of {old}", f"{there}“{row}”的“{head}”是{value}，不再是{old}")


class Percent(Operation):
    """A column of shares such as 0.35 is shown as percentages."""

    app = "sheet"

    def fields(self, w):
        return {"sheet": {"enum": [*w.sheets]}, "column": {"enum": [*"BCDEF"]}}

    def choices(self, w):
        out = []
        for name, cells in w.sheets.items():
            for c in "BCDEF":
                some = [v for ref, v in cells.items() if ref[0] == c and ref != f"{c}1"]
                if some and all(re.fullmatch(r"0?\.\d+", v) for v in some):
                    out.append({"sheet": name, "column": c})
        return out

    def goal(self, w, sheet, column):
        return {"set": {f"sheet.{sheet}.{column}.percent": True}}

    def routes(self, w, sheet, column):
        return ["button", "button", "menu"]

    def step(self, w, o, route, sheet, column):
        s = SHEET_STATE(o)
        if s["editing"]:
            return [Key(("escape",))]
        if "sheet.m_percent" in o.rects:
            return [Click(("sheet.m_percent",))]
        if s.get("menu"):
            return [Key(("escape",))]
        nav = SHEET_TAB(o, sheet)
        if nav is not None:
            return nav if nav[0].names[0] in o.rects else [MoveTo(("sheet.grid",))]
        if s["selCol"] != column and s["sel"][0] != column:
            return [Click((f"sheet.col_{column}",))]
        return [Click(("sheet.fmt_percent" if route == "button" else "sheet.menu_format",))]

    def inputs(self, w, route, sheet, column):
        return 2 + (route == "menu") + [*w.sheets].index(sheet)

    def note(self, w, sheet, column):
        head = in_words(w.sheets[sheet][f"{column}1"], w.lang)
        return w.say(f"the numbers in the column {head} of the sheet {sheet} are shown as percentages, like 35 percent and not like 0.35", f"工作表“{sheet}”里“{head}”这一列显示成百分比，不是零点几的小数")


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
        return w.say(f"the workbook is turned to its sheet {sheet}, which is one of its tabs", f"表格停在工作表“{sheet}”上")


class Setting(Operation):
    app = "settings"

    def fields(self, w):
        return {"name": {"enum": [*w.controls]}, "value": {"enum": sorted({str(v) for c in w.controls.values() for v in c.values})}}

    def choices(self, w):
        out = []
        for name, c in w.controls.items():
            if not w.reachable(name):
                continue
            values = [v for v in c.values if v != w.setting(name) and (c.how != "slider" or v and abs(v - w.setting(name)) >= 20)]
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


MAIL_OPENED, MAIL_STATE, SHEET_TAB, SHEET_STATE = mail.opened, mail.M, sheet.tab, sheet.SS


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
        return w.say(f"{w.photo(photo)} has been put into the album {w.albums[album]}", f"{w.photo(photo)}放进了相册“{w.albums[album]}”")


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
    "mail_move": MailMove(), "mail_label": MailLabel(), "mail_open": MailOpen(), "mail_file": MailFile(), "mail_folder": MailFolder(), "mail_all": MailAll(), "mail_next": MailNext(), "mail_find": MailFind(),
    "event_new": EventNew(), "event_title": EventText("title"), "event_notes": EventText("notes"), "calendar_shown": CalendarShown(), "calendar_view": CalendarView(), "calendar_to": CalendarTo(), "event_open": EventOpen(),
    "chat_answer": ChatAnswer(), "chat_open": ChatOpen(), "chat_thread": ChatThread(), "chat_find": ChatFind(), "chat_unread": ChatUnread(), "chat_details": ChatDetails(),
    "cart": Cart(), "saved_for_later": SavedForLater(), "shop_look": ShopLook(), "product_open": ProductOpen(), "shop_page": ShopPage(),
    "cell": Cell(), "percent": Percent(), "sheet_open": SheetOpen(), "setting": Setting(), "settings_page": SettingsPage(), "photo_open": PhotoOpen(), "photo_album": PhotoAlbum(), "album_open": AlbumOpen(),
}
