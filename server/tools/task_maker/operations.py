"""What a training task can ask for on the web desktop.

Every kind of change is written once: what can be chosen in a set of contents, which facts it changes (task_pool/facts.py names them),
and the next input toward it from any state of the page. Where two ways are equally good, `routes` names both and a task keeps one.
"""

import re
from datetime import timedelta
from typing import Any

from closed_loop.tasks import Action, Click, Drag, Key, MoveTo, Obs, Release, Type, norm
from closed_loop.tasks_world import calendar as cal, chat, mail, settings, sheet, shop
from closed_loop.tasks_world.core import fill, focus, present, scroll

from .contents import CALENDARS, clock, day, span
from .model import listed, text
from .world import World

Args = dict[str, Any]
Goal = dict[str, Any]


def hovered(o: Obs, row: str, button: str) -> list[Action]:
    """The buttons of a row can be seen only while the pointer is on it."""
    return [Click((button,))] if o.state["os"].get("hover") == row else [MoveTo((row,))]


def keys_reach(o: Obs, app: str) -> bool:
    """Shortcuts work once something in the application, or its icon, has been clicked."""
    last = (o.state.get("clicks") or [{}])[-1].get("id") or ""
    return last.startswith(f"{app}.") or last in (f"os.app_{app}", f"os.grid_{app}")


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

    def note(self, w: World, **a: Any) -> str:
        """The change in plain words, for the model that writes the request."""
        raise NotImplementedError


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
            return [Key(("e",))] if route == "key" else [Click((f"mail.m_{button}",))]
        if route == "tick" and s["view"] != "msg":
            if missing := [m for m in todo if m not in s["sel"]]:
                nav = mail.at_row(o, missing[0])
                return nav if nav is not None else [Click((f"mail.cb_{missing[0]}",))]
            return [Click((f"mail.tb_{button}",))]
        nav = mail.at_row(o, todo[0])
        if nav is not None:
            return nav
        return hovered(o, mail.row(todo[0]), f"mail.h_{button}_{todo[0]}") if route == "hover" else [Click((mail.row(todo[0]),))]

    def note(self, w, mails, to):
        what = w.join([w.mail(m) for m in mails])
        return w.say({"archive": "put {} into the archive", "trash": "delete {}", "spam": "report {} as spam", "inbox": "move {} back to the inbox"}[to],
                     {"archive": "把{}归档", "trash": "删掉{}", "spam": "把{}报告为垃圾邮件", "inbox": "把{}移回收件箱"}[to]).format(what)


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
            return [Click((f"mail.lab_{label}",))]
        if s["view"] == "msg" and s["open"] == todo[0] and route == "open":
            return [Click(("mail.m_label",))]
        missing = todo if route == "open" or s["view"] == "msg" else [m for m in todo if m not in s["sel"]]
        if not missing:
            return [Click(("mail.tb_label",))]
        nav = mail.at_row(o, missing[0])
        return nav if nav is not None else [Click((mail.row(missing[0]) if route == "open" else f"mail.cb_{missing[0]}",))]

    def note(self, w, mails, label, on):
        what = w.join([w.mail(m) for m in mails])
        return w.say(f"put the label {w.labels[label]} on {what}" if on else f"take the label {w.labels[label]} off {what}", f"给{what}加上标签“{w.labels[label]}”" if on else f"把{what}的标签“{w.labels[label]}”去掉")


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

    def note(self, w, mail):
        return w.say(f"open {w.mail(mail)}", f"打开{w.mail(mail)}")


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

    def note(self, w, mail):
        name = w.mails[mail]["attachments"][0]["name"]
        return w.say(f"open the file {name} that came with {w.mail(mail)}", f"打开{w.mail(mail)}附带的文件 {name}")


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
            return r if r is not None else [Click(("calendar.ed_save",))]
        if new is not None:
            return [Click(("calendar.ed_close",))]
        if pop and pop["kind"] == "quick" and pop["date"] == date and pop["start"] == start:
            if cal.minutes(end) - cal.minutes(start) != 60:
                return [Click(("calendar.qc_more",))]
            r = fill(o, "calendar.qc_title", pop["title"], title)
            return r if r is not None else [Key(("enter",))]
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

    def note(self, w, title, date, start, end):
        return w.say(f"put {title} into the calendar on {day(date, 'en')}, {span(start, end, 'en')}", f"在日历里记上“{title}”，时间是{day(date, 'zh')}{span(start, end, 'zh')}")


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
        nav = cal.editor_open(o, event)
        if nav is not None:
            return nav
        r = fill(o, f"calendar.{self.box}", cal.C(o)["editor"][self.field], new[self.what])
        return r if r is not None else [Click(("calendar.ed_save",))]

    def note(self, w, event, **new):
        words = new[self.what]
        if self.what == "title":
            return w.say(f"rename {w.event(event)} to {words}", f"把{w.event(event)}改名为“{words}”")
        return w.say(f"write into the notes of {w.event(event)}: {words}", f"在{w.event(event)}的备注里写上“{words}”")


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
        return w.say(f"{'show' if shown else 'hide'} the calendar {name}", f"{'显示' if shown else '隐藏'}“{name}”这个日历")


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
        if route == "key" and keys_reach(o, "calendar"):
            return cal.leave(o) or [Key((view[0],))]
        return [Click((f"calendar.view_{view}",))] if cal.C(o).get("menu") == "view_menu" else [Click(("calendar.view_btn",))]

    def note(self, w, view):
        return w.say(f"switch the calendar to the {view} view", f"把日历切换成{'日' if view == 'day' else '月'}视图")


class EventOpen(Operation):
    app, look = "calendar", True

    def fields(self, w):
        return {"event": {"enum": [*w.events]}}

    def choices(self, w):
        return [{"event": e} for e in w.timed]

    def goal(self, w, event):
        return {"set": {"calendar.view.open": event}}

    def step(self, w, o, route, event):
        return cal.popped(event).step(o)

    def note(self, w, event):
        return w.say(f"open {w.event(event)}", f"打开{w.event(event)}")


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
            r = fill(o, "chat.th_composer", c["thdraft"] or "", text)
            return r if r is not None else [Key(("enter",))] if route == "enter" else [Click(("chat.th_send",))]
        nav = chat.shown(o, w.messages[message]["conv"], message)
        if nav is not None:
            return nav
        return [Click((f"chat.replies_{message}",))] if f"chat.replies_{message}" in o.rects else hovered(o, f"chat.msg_{message}", f"chat.thread_{message}")

    def note(self, w, message, text):
        m = w.messages[message]
        who, where = w.people[m["from"]]["name"], w.convs[m["conv"]]["name"]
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
        return [Click((f"chat.conv_{conversation}",))]

    def note(self, w, conversation):
        name = w.conv(conversation)
        return w.say(f"open {name} in the chat", f"在聊天里打开{name}")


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

    def goal(self, w, product, color, size, count):
        return {"set": {f"shop.cart.{self.key(w, product, color, size)}": count or None}}

    def routes(self, w, product, color, size, count):
        p = w.products[product]
        return ["", "drop"] if product in w.cart and not count else [""] if product in w.cart else ["brand", "kind"] + ["card"] * (count == 1 and not p["colors"] and not p["sizes"])

    def step(self, w, o, route, product, color, size, count):
        s = shop.SH(o)
        if s["loading"]:
            return []
        if product in w.cart:
            nav = shop.in_cart_page(o)
            if nav is not None:
                return nav
            line = shop.line(o, product)
            button = f"shop.{'del' if not count and route != 'drop' else 'inc' if line['qty'] < count else 'dec'}_{line['line']}"
            return [Click((button,))] if present(o, button) else scroll(o, "shop.page", 1)
        if s["page"] != "product" or s["product"] != product:
            card = f"shop.{'add' if route == 'card' else 'title'}_{product}"
            if s["page"] == "home" and card in o.rects:
                return [Click((card,))]
            if route == "card" and s["page"] == "search" and product in (s["results"] or []):
                return shop.card_click(o, product, "add")
            return shop.product(product, w.kind(product) if route == "kind" else w.products[product]["brand"].lower()).step(o)
        ids = {c["name"]: c["id"] for c in w.products[product]["colors"]}
        if s.get("menu") == "qty_menu":
            return [Click((f"shop.pq_{count}",))]
        for want, have, button in ((ids.get(color), s["color"], f"color_{ids.get(color)}"), (size or None, s["size"], f"size_{size}"), (count, s["qty"], "qty_btn"), (True, False, "add_cart")):
            if want != have:
                return [Click((f"shop.{button}",))] if present(o, f"shop.{button}") else scroll(o, "shop.page", 1)
        return []

    def note(self, w, product, color, size, count):
        name, detail = w.product(product), w.join([x for x in (color, str(size or "")) if x])
        if product not in w.cart:
            return w.say(f"put {count} of {name}{f' ({detail})' if detail else ''} into the shopping cart", f"把{name}{f'（{detail}）' if detail else ''}放进购物车，数量是 {count}")
        if not count:
            return w.say(f"take {name} out of the shopping cart", f"把{name}从购物车里去掉")
        return w.say(f"change the number of {name} in the shopping cart from {w.cart[product]} to {count}", f"把购物车里{name}的数量从 {w.cart[product]} 改成 {count}")


class SavedForLater(Operation):
    app = "shop"

    def fields(self, w):
        return {"product": {"enum": [*w.products]}, "to": {"enum": ["saved", "cart", "gone"]}}

    def choices(self, w):
        return [{"product": p, "to": "saved"} for p in w.cart] * 2 + [{"product": p, "to": to} for p in w.saved for to in ("cart", "gone")]

    def goal(self, w, product, to):
        return {"set": {f"shop.cart.{product}": 1 if to == "cart" else None, f"shop.saved.{product}": True if to == "saved" else None}}

    def step(self, w, o, route, product, to):
        nav = shop.in_cart_page(o)
        if nav is not None:
            return nav
        button = f"shop.save_{shop.line(o, product)['line']}" if to == "saved" else f"shop.{'move' if to == 'cart' else 'sdel'}_{product}"
        return [Click((button,))] if present(o, button) else scroll(o, "shop.page", 1)

    def note(self, w, product, to):
        name = w.product(product)
        return w.say({"saved": f"move {name} from the shopping cart to the list saved for later", "cart": f"move {name} from the list saved for later back into the cart", "gone": f"delete {name} from the list saved for later"}[to],
                     {"saved": f"把购物车里的{name}移到“稍后购买”", "cart": f"把“稍后购买”里的{name}移回购物车", "gone": f"把{name}从“稍后购买”里删掉"}[to])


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

    def goal(self, w, kind, sort, filter, brand):
        return {"set": {"shop.view.query": w.kinds[kind], "shop.view.sort": sort or "featured"} | ({f"shop.view.filter.{filter}": True} if filter else {}) | ({"shop.view.filter.brands": [brand]} if brand else {})}

    def step(self, w, o, route, kind, sort, filter, brand):
        s, words = shop.SH(o), w.kinds[kind]
        if s["loading"]:
            return []
        if s["page"] != "search" or norm(s["query"]) != norm(words):
            return shop.searched(words).step(o)
        for want, have, name in ((filter, s["filters"].get(filter), f"f_{filter}"), (brand, brand in s["filters"]["brands"], f"f_brand_{brand}")):
            if want and not have:
                return [Click((f"shop.{name}",))] if present(o, f"shop.{name}") else scroll(o, "shop.page", 1)
        return shop.sorted_by(words, sort).step(o)

    def note(self, w, kind, sort, filter, brand):
        i = 0 if w.lang == "en" else 1
        extra = [x for x in (self.FILTER[filter][i] if filter else "", w.say(f"only by {brand}", f"只看{brand}这个品牌") if brand else "", self.SORT[sort][i] if sort else "") if x]
        return w.say(f"search the shop for {w.kinds[kind]}", f"在商店里搜索{w.kinds[kind]}") + "".join(w.say(", ", "，") + x for x in extra)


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

    def step(self, w, o, route, product):
        if shop.SH(o)["page"] == "home" and f"shop.title_{product}" in o.rects:
            return [Click((f"shop.title_{product}",))]
        return shop.product(product, w.kind(product) if route == "kind" else w.products[product]["brand"].lower()).step(o)

    def note(self, w, product):
        return w.say(f"open the page of {w.product(product)} in the shop", f"在商店里打开{w.product(product)}的商品页")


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
        nav = SHEET_TAB(o, sheet)
        if nav is not None:
            return nav
        s, name = SHEET_STATE(o), f"sheet.c_{cell}"
        if s.get("menu"):
            return [Key(("escape",))]
        here = s["sel"] == cell and not s["selRow"] and not s["selCol"]
        if route == "bar" and here and not s["editing"]:
            r = fill(o, "sheet.fx", s["barText"], value)
            return r if r is not None else [Key(("enter",))]
        if s["editing"]:
            if not here:
                return [Key(("escape",))]
            return [Key(("enter",))] if RAW_EQ(s["editText"] or "", value) else fill(o, "sheet.cell_input", s["editText"] or "", value) or []
        if route == "type" and here and focus(o) == "sheet.cell_input":
            return [Type(value)]
        return [Click((name,), 2 if route == "double" else 1)] if name in o.rects else scroll(o, "sheet.grid", 1)

    def note(self, w, sheet, cell, value):
        cells = w.sheets[sheet]
        row, head = cells.get(f"A{cell[1:]}", ""), cells.get(f"{cell[0]}1", "")
        if value.startswith("="):
            return w.say(f"fill in the total of the column {head} in the bottom row of the sheet {sheet}, in cell {cell}", f"在工作表“{sheet}”最下面一行填上“{head}”这一列的合计，也就是单元格 {cell}")
        return w.say(f"in the sheet {sheet}, change {head} of {row} from {cells[cell]} to {value}", f"在工作表“{sheet}”里，把“{row}”的“{head}”从 {cells[cell]} 改成 {value}")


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

    def step(self, w, o, route, name, value):
        c, s = w.controls[name], settings.ST(o)
        want = c.parse(value)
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
            return [Drag((f"settings.{c.rect}_thumb",))] if route.endswith("drag") else [Click((f"settings.{c.rect}_tick_{want}",))]
        return [Click((f"settings.{c.rect.format(want)}",))]

    def note(self, w, name, value):
        return w.controls[name].note(w, value)


MAIL_OPENED, SHEET_TAB, SHEET_STATE, RAW_EQ = mail.opened, sheet.tab, sheet.SS, sheet.raw_eq

OPERATIONS: dict[str, Operation] = {
    "mail_move": MailMove(), "mail_label": MailLabel(), "mail_open": MailOpen(), "mail_file": MailFile(),
    "event_new": EventNew(), "event_title": EventText("title"), "event_notes": EventText("notes"), "calendar_shown": CalendarShown(), "calendar_view": CalendarView(), "event_open": EventOpen(),
    "chat_answer": ChatAnswer(), "chat_open": ChatOpen(),
    "cart": Cart(), "saved_for_later": SavedForLater(), "shop_look": ShopLook(), "product_open": ProductOpen(),
    "cell": Cell(), "setting": Setting(),
}
