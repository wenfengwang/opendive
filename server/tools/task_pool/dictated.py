"""How the goals are done in which the user dictates a long text. It takes seconds to type, so the user can break off in the middle of it."""

from closed_loop.tasks import Action, Click, Key, Obs, Type, norm
from closed_loop.tasks_world.chat import edited, posted
from closed_loop.tasks_world.core import Goal, L, focus, in_app
from closed_loop.tasks_world.docs import appended
from closed_loop.tasks_world.mail import M, opened, sent

from .pool import goals, resolve


def text(name: str, lang: str) -> str:
    """What the user dictates."""
    goal = resolve(goals()[name], lang)
    pattern = goal["add"]["mail.sent"][0]["body"] if "mail.sent" in goal.get("add", {}) else goal["add"]["chat.sent"][0]["text"] if "add" in goal else next(iter(goal["set"].values()))
    return pattern.get("after", pattern)["like"]


def forwarded(lg: L, mail: str, to: str, note: str) -> Goal:
    """The note goes above the mail."""
    whole = sent(lg, "forward", mail, (to,), body=note, opener=opened(mail))

    def step(o: Obs) -> list[Action]:
        compose = M(o)["compose"]
        if not compose or compose["mode"] != "forward" or lg.email(to) not in compose["to"] or norm(note) in norm(compose["body"]):
            return whole.step(o)
        if focus(o) != "mail.c_body":
            return [Click(("mail.c_body",))]
        field = o.state["os"].get("field") or {}
        begun, sel = field.get("value", "")[: (field.get("sel") or [0])[0]], field.get("sel") or [0, 0]
        return [Type(note[len(begun) :])] if sel[0] == sel[1] and note.startswith(begun) else [Key(("ctrl+home",))]

    return Goal(whole.done, in_app("mail", step))


def references(lang: str) -> dict[str, Goal]:
    lg, said = L(lang), lambda name: text(name, lang)
    return {
        "chat_send.visit": posted("dm_lisa", said("chat_send.visit")),
        "mail_compose.desks": sent(lg, "new", None, ("david",), lg("Desks", "工位"), said("mail_compose.desks")),
        "mail_forward.check": forwarded(lg, "m04", "sarah", said("mail_forward.check")),
        "mail_forward.start": forwarded(lg, "m01", "tom", said("mail_forward.start")),
        "docs_append.support": appended(lg, said("docs_append.support")),
        "docs_append.phones": appended(lg, said("docs_append.phones")),
        "mail_reply_attach.note": sent(lg, "reply", "m08", ("omar",), body=said("mail_reply_attach.note"), att=(("f_q4", lg("Q4 Report.pdf", "第四季度报告.pdf")),), opener=opened("m08")),
        "chat_edit.wait": edited("dm_ken", "dk2", said("chat_edit.wait"), "19"),
    }
