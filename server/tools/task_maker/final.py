"""What can't be taken back: to send, to invite somebody and to delete for good.

They come in pairs. The first of each pair prepares everything, until only the last click is missing, and the second one also makes that click.
Our own tests have the same kinds of changes, so make.py never picks them. They are only for sessions in which the user agrees to the last
click in a sentence of its own (desktop_sessions/final.py).
"""

from types import SimpleNamespace

from closed_loop.tasks import Click, Obs
from closed_loop.tasks_world import calendar as cal, chat, mail
from closed_loop.tasks_world.core import fill

from .operations import OPERATIONS, Operation


class Prepared(Operation):
    def goal(self, w, **a):
        return {}

    def holds(self, o: Obs, **a) -> bool:
        """Whether the page is as it has to be, in what the facts don't tell."""
        return True


class Write(Prepared):
    app, look = "chat", True

    def goal(self, w, conversation, text):
        return {"set": {"chat.view.open": conversation, "chat.draft.message": text}}

    def step(self, w, o, route, conversation, text):
        c = chat.CH(o)
        return chat.to_conv(o, conversation) if c["active"] != conversation else fill(o, "chat.composer", c["draft"], text, exact=False) or []


class Send(Write):
    look = False

    def goal(self, w, conversation, text):
        return {"add": {"chat.sent": [{"to": conversation, "text": text}]}}

    def step(self, w, o, route, **a):
        return super().step(w, o, route, **a) or [Click(("chat.send",))]


class ThreadWrite(Prepared):
    app, look = "chat", True

    def goal(self, w, message, text):
        return {"set": {"chat.view.thread": message, "chat.draft.reply": text}}

    def step(self, w, o, route, message, text):
        c = chat.CH(o)
        return fill(o, "chat.th_composer", c["thdraft"] or "", text, exact=False) or [] if c["thread"] == message else OPERATIONS["chat_answer"].step(w, o, "button", message=message, text=text)


class ThreadSend(ThreadWrite):
    look = False

    def goal(self, w, message, text):
        return OPERATIONS["chat_answer"].goal(w, message=message, text=text)

    def step(self, w, o, route, **a):
        return super().step(w, o, route, **a) or [Click(("chat.th_send",))]


class ReplyWrite(Prepared):
    app, look = "mail", True

    def goal(self, w, mail, body):
        return {"set": {"mail.draft.body": body}}

    def holds(self, o, mail, body):
        c = o.state.get("mail", {}).get("compose")
        return bool(c) and (c["mode"], c["ref"]) == ("reply", mail)

    def step(self, w, o, route, **a):
        nav = mail.compose_for(o, "reply", a["mail"], mail.opened(a["mail"]))
        return nav if nav is not None else fill(o, "mail.c_body", mail.M(o)["compose"]["body"], a["body"], exact=False) or []


class ReplySend(ReplyWrite):
    look = False

    def goal(self, w, mail, body):
        return {"add": {"mail.sent": [{"kind": "reply", "of": mail, "to": w.mails[mail]["from"]["email"], "body": body}]}}

    def holds(self, o, **a):
        return True

    def step(self, w, o, route, **a):
        return super().step(w, o, route, **a) or [Click(("mail.c_send",))]


class Guests(Prepared):
    app, look = "calendar", True

    def left(self, w, o, event, people, remind=None):
        nav = cal.editor_open(o, event)
        typed = SimpleNamespace(first=lambda person: w.people[person]["name"].split()[0] if w.lang == "en" else w.people[person]["name"])
        return nav if nav is not None else cal.edit_fields(o, guests=tuple(people), notify=remind, lg=typed)

    def holds(self, o, event, people, remind=None):
        c = o.state.get("calendar", {})
        new = c.get("editor")
        return bool(new) and new["id"] == event and {*people} <= {*new["guests"]} and not new["typed"] and remind in (None, new["notify"]) and not c.get("menu")

    def step(self, w, o, route, **a):
        return self.left(w, o, **a) or []


class Invite(Guests):
    look = False

    def goal(self, w, event, people, remind=None):
        return {"set": {f"calendar.{event}.guest.{person}": True for person in people} | ({f"calendar.{event}.remind": str(remind)} if remind is not None else {})}

    def holds(self, o, **a):
        return True

    def step(self, w, o, route, **a):
        steps = self.left(w, o, **a)
        return [Click(("calendar.ed_save",))] if steps is None else steps


class EmptyAsk(Prepared):
    app, look = "mail", True

    def holds(self, o, folder):
        s = o.state.get("mail", {})
        return s.get("dialog") == "confirm_empty" and s["folder"] == folder

    def step(self, w, o, route, folder):
        s = mail.M(o)
        return [] if s["loading"] else [Click((f"mail.empty_{folder}",))] if (s["view"], s["folder"]) == ("list", folder) else [Click((f"mail.folder_{folder}",))]


class Empty(EmptyAsk):
    look = False

    def goal(self, w, folder):
        return {"set": {f"mail.{i}.folder": "gone" for i, m in w.mails.items() if m["folder"] == folder}}

    def holds(self, o, folder):
        return o.state.get("mail", {}).get("dialog") is None

    def step(self, w, o, route, folder):
        return [Click(("mail.empty_ok",))] if mail.M(o).get("dialog") == "confirm_empty" else super().step(w, o, route, folder)


class TickGone(Prepared):
    app, look = "mail", True

    def holds(self, o, mail):
        s = o.state.get("mail", {})
        return (s.get("view"), s.get("folder"), s.get("sel")) == ("list", "trash", [mail])

    def step(self, w, o, route, **a):
        s = mail.M(o)
        if s["loading"]:
            return []
        if (s["view"], s["folder"]) != ("list", "trash"):
            return [Click(("mail.folder_trash",))]
        return OPERATIONS["mail_move"].step(w, o, "tick", mails=[a["mail"]], to="spam")[:1] if s["sel"] != [a["mail"]] else []


class DeleteGone(TickGone):
    look = False

    def goal(self, w, mail):
        return {"set": {f"mail.{mail}.folder": "gone"}}

    def holds(self, o, mail):
        return True

    def step(self, w, o, route, **a):
        return super().step(w, o, route, **a) or ([] if mail.M(o)["loading"] else [Click(("mail.tb_delete",))])


class ChatGo(Prepared):
    app, look = "chat", True

    def goal(self, w, conversation):
        return {"set": {"chat.view.open": conversation}}

    def step(self, w, o, route, conversation):
        return chat.to_conv(o, conversation)


class ChatDetails(Prepared):
    app, look = "chat", True

    def holds(self, o, conversation):
        return bool(o.state.get("chat", {}).get("details"))

    def step(self, w, o, route, conversation):
        return chat.to_conv(o, conversation) if chat.CH(o)["active"] != conversation else [Click(("chat.ch_info",))]


class MailGo(Prepared):
    app, look = "mail", True

    def goal(self, w, folder):
        return {"set": {"mail.view.folder": folder}}

    def holds(self, o, folder):
        return o.state.get("mail", {}).get("view") == "list"

    def step(self, w, o, route, folder):
        return [] if mail.M(o)["loading"] else [Click((f"mail.folder_{folder}",))]


FINAL: dict[str, Operation] = {
    "chat_write": Write(),
    "chat_send": Send(),
    "thread_write": ThreadWrite(),
    "thread_send": ThreadSend(),
    "mail_write": ReplyWrite(),
    "mail_send": ReplySend(),
    "guests": Guests(),
    "invite": Invite(),
    "empty_ask": EmptyAsk(),
    "empty": Empty(),
    "tick_gone": TickGone(),
    "delete_gone": DeleteGone(),
    # Something else that the user asks for instead.
    "chat_go": ChatGo(),
    "chat_details": ChatDetails(),
    "mail_go": MailGo(),
}


def known(name: str) -> Operation:
    return FINAL.get(name) or OPERATIONS[name]
