"""What a checker can see on the web desktop, as a flat {name: value} dict.

A name with `.view.` in it says what is on screen, `.unread` is a reading mark, and `.draft.` is what stands in an open form but has
not been sent, saved or searched for. These may change freely unless a goal names them; every other fact is lasting. Values that
mean "nothing special" (not starred, no guests, in the inbox) are left out, so a mail that arrives by itself adds nothing but its
reading mark.
"""

from collections.abc import Callable, Iterable
from typing import Any

Facts = dict[str, Any]

GROWING = ("mail.sent", "chat.sent", "calendar.new", "drive.new")


def lasting(name: str) -> bool:
    return ".view." not in name and ".draft." not in name and not name.endswith(".unread")


def undoable(name: str) -> bool:
    """The pages cannot take back what was sent or ordered, a deleted message and a resolved comment."""
    return name not in ("mail.sent", "chat.sent", "shop.orders") and not name.startswith("shop.order.") and name.split(".")[-1] not in ("deleted", "resolved")


def some(**fields: Any) -> Facts:
    return {k: v for k, v in fields.items() if v not in (None, "", [], False)}


def named(prefix: str, fields: Facts) -> Facts:
    return {f"{prefix}.{k}": v for k, v in fields.items()}


def each(prefix: str, names: Iterable[str]) -> Facts:
    return {f"{prefix}.{n}": True for n in names}


def draft(app: str, **fields: tuple[Any, Any]) -> Facts:
    """Every field is given with what the page itself puts there."""
    return named(f"{app}.draft", some(**{k: now for k, (now, shown) in fields.items() if now != shown}))


def share(app: str, s: dict[str, Any]) -> Facts:
    """The dialog for giving people access to a file."""
    box = s.get("share") or {"pending": [], "input": ""}
    return draft(app, share=([*box["pending"], *filter(None, [box["input"]])], []))


def written(text: str) -> str:
    """A mail without the one it forwards."""
    return text.split("\n---------- ")[0].strip()


def mail(s: dict[str, Any]) -> Facts:
    out: Facts = {"mail.sent": []}
    for i, m in s["msgs"].items():
        home = "sent" if i.startswith("s1") else "inbox"
        out |= named(f"mail.{i}", some(folder="" if m["f"] == home else m["f"], starred=m["s"], unread=not m["r"]) | each("label", m["l"]))
    for x in s["sent"]:
        subject = x["subject"] if x["mode"] in ("new", "draft") else ""
        out["mail.sent"] += [some(kind=x["mode"], of=x["ref"], to=to, subject=subject, body=written(x["body"]), files=sorted(x["att"])) for to in sorted(x["to"])]
    out |= draft("mail", search=(s["qtext"], s["query"]))
    if c := s["compose"]:
        subject = c["subject"] if c["mode"] in ("new", "draft") else ""
        out |= draft("mail", to=([*c["to"], *filter(None, [c["typed"]])], []), subject=(subject, ""), body=(written(c["body"]), ""), files=(sorted(c["att"]), []))
    return out | named("mail.view", some(folder=s["folder"], query=s["query"], open=s["open"], preview=s["preview"]))


def time_of(e: dict[str, Any]) -> str:
    return e["date"] if e["allDay"] else f"{e['date']} {e['start']}-{e['end']}"


def calendar(s: dict[str, Any]) -> Facts:
    out: Facts = {"calendar.new": []}
    for e in s["events"]:
        remind = "" if e["notify"] == 10 else str(e["notify"])
        fields = some(title=e["title"], when=time_of(e), place=e["location"], notes=e["desc"], answer=e["rsvp"].replace("yes", ""), remind=remind)
        if e["id"].startswith("e_"):
            out |= named(f"calendar.{e['id']}", fields | each("guest", e["guests"]))
        else:
            out["calendar.new"].append(fields | some(guests=sorted(e["guests"])))
    out |= each("calendar.hidden", s["hidden"])
    out |= draft("calendar", search=(s["qtext"], (s["search"] or {}).get("query")))
    if new := s["editor"]:
        stored = next((e for e in s["events"] if e["id"] == new["id"]), None)
        old = stored or {"title": "", "location": "", "desc": "", "guests": [], "notify": 10}
        guests = [*new["guests"], *filter(None, [new["typed"]])]
        out |= draft("calendar", title=(new["title"], old["title"]), when=(time_of(new), stored and time_of(stored)), place=(new["location"], old["location"]))
        out |= draft("calendar", notes=(new["desc"], old["desc"]), guests=(guests, old["guests"]), remind=(new["notify"], old["notify"]))
    elif s["pop"] and s["pop"]["kind"] == "quick":
        out |= draft("calendar", title=(s["pop"]["title"], ""), when=(f"{s['pop']['date']} {s['pop']['start']}", ""))
    return out | named("calendar.view", {"as": s["view"], "from": s["anchor"]} | some(open=(s["pop"] or {}).get("iid")))


def chat(s: dict[str, Any]) -> Facts:
    out: Facts = {"chat.sent": [some(to=m["conv"], under=m.get("thread"), text=m["text"], file=m.get("file")) for m in s["sent"]]}
    out |= {f"chat.{i}.deleted": True for i in s["deleted"]}
    out |= {f"chat.{i}.text": text for i, text in s["edited"].items()}
    for i, marks in s["reactions"].items():
        out |= each(f"chat.{i}.reaction", marks)
    out |= {f"chat.{i}.pinned": True for i in s["pinned"]}
    out |= {f"chat.{i}.muted": True for i in s["muted"]}
    out |= {f"chat.{i}.unread": n for i, n in s["unread"].items() if n}
    out |= draft("chat", message=(s["draft"], ""), reply=(s["thdraft"], ""), edit=(s["editText"], s["editFrom"]), search=(s["qtext"], (s["search"] or {}).get("query")))
    if s["picker"]:
        out |= draft("chat", file=(s["picker"]["sel"], None), caption=(s["pickText"], ""))
    return out | named("chat.view", some(open=s["active"], thread=s["thread"], at=s["jump"], search=s["qtext"], details=s["details"]))


def shop(s: dict[str, Any]) -> Facts:
    def lines(items: list[dict[str, Any]]) -> dict[str, int]:
        return {".".join(str(x) for x in (i["id"], i["color"], i["size"], "deal" if i.get("deal") else "") if x): i["qty"] for i in items}

    out: Facts = {"shop.orders": s["orders"]}
    out |= named("shop.cart", lines(s["cart"])) | {f"shop.saved.{i}": True for i in s["saved"]}
    out |= named("shop", some(promo=s["promo"], signup=s["signup"]))
    if s["order"]:
        out |= named("shop.order", lines(s["order"]["items"]) | some(shipping=s["order"]["ship"], promo=s["order"]["promo"]))
    out |= draft("shop", search=(s["qtext"], s["query"]), promo=(s["promoText"], s["promo"]), email=(s["nlText"], ""))
    if s["page"] == "product":
        out |= draft("shop", color=(s["color"], None), size=(s["size"], None), quantity=(s["qty"], 1))
    if s["page"] == "checkout":
        out |= draft("shop", shipping=(s["ship"], "standard"))
    return out | named("shop.view", some(**{k: s[k] for k in ("page", "query", "product", "sort")})) | named("shop.view.filter", some(**s["filters"]))


def sheet(s: dict[str, Any]) -> Facts:
    out: Facts = {"sheet.title": s["title"], "sheet.tabs": s["sheets"], "sheet.view.tab": s["sheet"]}
    for tab, cells in s["cells"].items():
        out |= {f"sheet.{tab}.{ref}": c["v"] for ref, c in cells.items() if c["v"] not in (None, "")}
    for tab, marks in s["fmt"].items():
        out |= {f"sheet.{tab}.{ref}.{mark}": True for mark, refs in marks.items() for ref in refs if ref.isalpha() or f"sheet.{tab}.{ref}" in out}
    cell = s["cells"][s["sheet"]].get(s["sel"], {"raw": ""})
    out |= draft("sheet", cell=(s["editText"] if s["editing"] else s["barText"], str(cell["raw"])), title=(s["titleText"], s["title"]), tab=(s["tabText"], s["tabEdit"]))
    return out | share("sheet", s) | some(**{"sheet.filter": s["filter"]})


def photos(s: dict[str, Any]) -> Facts:
    out: Facts = {}
    for i, p in s["photos"].items():
        out |= each(f"photos.{i}.album", p["albums"])
    return out | named("photos.view", some(album=s["album"], open=s["open"]))


def docs(s: dict[str, Any]) -> Facts:
    out: Facts = {"docs.title": s["title"], "docs.body": [f"{b['type']}{' bold' if b['bold'] else ''}: {b['text']}" for b in s["blocks"] if b["text"].strip()], "docs.access": s["access"]}
    out |= {f"docs.{c['id']}.resolved": True for c in s["comments"] if c["resolved"]}
    find = s["fr"] or {"find": "", "replace": ""}
    out |= draft("docs", title=(s["titleText"], s["title"]), find=(find["find"], ""), replace=(find["replace"], "")) | share("docs", s)
    return out | {f"docs.shared.{p['id']}": p["role"] for p in s["shared"]}


def drive(s: dict[str, Any]) -> Facts:
    files = s["files"]

    def path(i: str) -> str:
        return "" if i == "root" or i not in files else f"{path(files[i]['parent'])}/{files[i]['name']}"

    out: Facts = {"drive.new": []}
    for i, f in files.items():
        shared = {f"shared.{p['id']}": p["role"] for p in f["shared"]}
        fields = {"name": f["name"], "in": path(f["parent"]) or "/"} | some(starred=f["starred"], trashed=f["trashed"], access=f["access"].replace("restricted", "")) | shared
        if i.startswith(("f_", "fld_", "s_")):
            out |= named(f"drive.{i}", fields)
        else:
            out["drive.new"].append(fields)
    out |= draft("drive", search=(s["qtext"], s["query"])) | share("drive", s)
    if s["rename"]:
        out |= draft("drive", name=(s["rename"]["text"], files[s["rename"]["id"]]["name"]))
    if s["nf"] and s["nf"]["text"] not in ("Untitled folder", "无标题文件夹"):
        out |= draft("drive", folder=(s["nf"]["text"], ""))
    out |= named("drive.view", some(section=s["section"], query=s["query"], preview=s["preview"]))
    return out | {"drive.view.folder": path(s["folder"]) or "/", "drive.view.sort": s["sort"]["key"]}


def settings(s: dict[str, Any]) -> Facts:
    out: Facts = {}

    def walk(name: str, value: Any) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                walk(f"{name}.{k}", v)
        elif isinstance(value, list):
            out.update(each(name, value))
        elif value is not None:
            out[name] = value

    walk("settings", s["values"])
    out |= draft("settings", search=(s["search"], ""), password=((s["pw"] or {}).get("text"), ""))
    return out | {"settings.update": s["update"]["state"], "settings.view.page": s["page"]}


READERS: dict[str, Callable[[dict[str, Any]], Facts]] = {f.__name__: f for f in (mail, calendar, chat, shop, sheet, docs, drive, settings, photos)}


def facts(page: dict[str, Any]) -> Facts:
    """The `value` of a `state` event for one snapshot of the page."""
    out: Facts = {}
    for app, read in READERS.items():
        if app in page:
            out |= read(page[app])
    return out
