"""Docs tasks."""

import re
from typing import Callable

from ..tasks import Action, Click, Key, Obs, Type, norm
from .core import A, Check, Goal, L, S, V, answer, data, fill, in_app, scroll, share_step, spec


def DC(o: Obs) -> dict:
    return S(o, "docs")


def words(lang: str) -> int:
    text = " ".join(b["text"] for b in data("docs", lang)["blocks"])
    cjk = len(re.findall(r"[㐀-鿿]", text))
    latin = [w for w in re.sub(r"[㐀-鿿]", " ", text).split() if re.search(r"[A-Za-z0-9]", w)]
    return cjk + len(latin)


def lines(blocks: list[dict]) -> list[dict]:
    return [{"type": b["type"], "text": " ".join(b["text"].split()), "bold": " ".join(b.get("boldText", "").split())} for b in blocks if b["text"].strip()]


def edited(lg: L, change: Callable[[dict], dict | None]) -> Check:
    want = [new for line in lines(data("docs", lg.lang)["blocks"]) if (new := change(line))]
    return lambda o: lines(DC(o)["blocks"]) == want


def closed(o: Obs) -> list[Action] | None:
    """None when no dialog is open; otherwise the way to close it."""
    d = DC(o).get("dialog")
    return None if d is None else [Click(("docs.fr_close", "docs.wc_ok", "docs.ai_later")), Key(("escape",))]


def index(o: Obs, pred) -> int | None:
    return next((i for i, b in enumerate(DC(o)["blocks"]) if pred(b)), None)


def to_block(o: Obs, i: int) -> list[Action]:
    name = f"docs.b_{i}"
    if name in o.rects:
        return [Click((name,))]
    shown = [int(r[7:]) for r in o.rects if r.startswith("docs.b_")]
    return scroll(o, "docs.doc_area", 1 if not shown or i > max(shown) else -1)


def selected_block(o: Obs, i: int) -> list[Action] | None:
    """None when block `i` is selected from its start to its end; otherwise the next key or click toward that."""
    s = DC(o)
    sel, text = s["sel"], s["blocks"][i]["text"]
    if sel and sel["block"] == i and sel["endBlock"] == i and sel["start"] == 0 and sel["end"] == len(text) and len(text) > 0:
        return None
    if sel and s["focus"] and sel["block"] == i and sel["collapsed"]:
        return [Key(("shift+end",))] if sel["start"] == 0 else [Key(("home",))]
    if sel and s["focus"] and sel["block"] == i:
        # A long paragraph goes on in the next line.
        return [Key(("shift+down",))] if sel["start"] == 0 and sel["endBlock"] == i else [Key(("home",))]
    return to_block(o, i)


def menu_item(o: Obs, menu: str, item: str, key: str | None = None) -> list[Action]:
    s = DC(o)
    if s.get("menu") == f"menu_{menu}_open":
        return [Click((f"docs.{item}",))]
    if s.get("menu"):
        return [Key(("escape",))]
    return [Click((f"docs.menu_{menu}",))] + ([Key((key,))] if key else [])


def replaced(lg: L, find: str, rep: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = DC(o)
        fr = s.get("fr")
        if fr is not None:
            r = fill(o, "docs.fr_find", fr["find"], find)
            if r is not None:
                return r
            r = fill(o, "docs.fr_replace", fr["replace"], rep)
            return r if r is not None else [Click(("docs.fr_all",))]
        return menu_item(o, "edit", "m_find", "ctrl+h")

    return Goal(edited(lg, lambda b: {**b, "text": re.sub(re.escape(find), rep, b["text"], flags=re.IGNORECASE)}), in_app("docs", step))


def bolded(lg: L, pred) -> Goal:
    def step(o: Obs) -> list[Action]:
        i = index(o, pred)
        r = selected_block(o, i)
        return r if r is not None else [Click(("docs.fmt_bold",)), Key(("ctrl+b",))]

    return Goal(edited(lg, lambda b: {**b, "bold": b["text"]} if pred(b) else b), in_app("docs", step))


def styled(lg: L, text: str, kind: str) -> Goal:
    def find(b: dict) -> bool:
        return norm(b["text"]) == norm(text)

    def step(o: Obs) -> list[Action]:
        s = DC(o)
        i = index(o, find)
        if s.get("menu") == "style_menu" and s["sel"] and s["sel"]["block"] == i:
            return [Click((f"docs.st_{kind}",))]
        if s.get("menu"):
            return [Key(("escape",))]
        if s["sel"] and s["focus"] and s["sel"]["block"] == i:
            return [Click(("docs.style_btn",))]
        return to_block(o, i)

    return Goal(edited(lg, lambda b: {**b, "type": kind} if find(b) else b), in_app("docs", step))


def appended(lg: L, text: str) -> Goal:
    *before, last = lines(data("docs", lg.lang)["blocks"])
    old = last["text"]

    def ok(o: Obs) -> bool:
        now = lines(DC(o)["blocks"])
        end = " ".join(b["text"] for b in now[len(before):])
        return now[:len(before)] == before and end.startswith(last["text"]) and norm(end[len(last["text"]):]) == norm(text)

    def step(o: Obs) -> list[Action]:
        s = DC(o)
        last = len(s["blocks"]) - 1
        sel = s["sel"]
        if s["focus"] and sel and sel["collapsed"] and sel["block"] == last and sel["start"] == len(s["blocks"][last]["text"]):
            there = s["blocks"][last]["text"].replace("\xa0", " ")
            begun = there.removeprefix(old).lstrip()
            return [Type(text[len(begun):] if begun and text.startswith(begun) else " " + text if there.strip() else text), Key(("enter",))]
        if s["focus"]:
            return [Key(("ctrl+end",))]
        return to_block(o, last)

    return Goal(ok, in_app("docs", step))


def removed(lg: L, prefix: str) -> Goal:
    def find(b: dict) -> bool:
        return b["text"].startswith(prefix)

    def step(o: Obs) -> list[Action]:
        i = index(o, find)
        r = selected_block(o, i)
        return r if r is not None else [Key(("delete",)), Key(("backspace",))]

    return Goal(edited(lg, lambda b: None if find(b) else b), in_app("docs", step))


def shared(lg: L, pid: str, role: str) -> Goal:
    def ok(o: Obs) -> bool:
        return any(p["id"] == pid and p["role"] == role for p in DC(o)["shared"])

    return Goal(ok, in_app("docs", lambda o: share_step(o, "docs", lambda: [Click(("docs.share",))], pid, role, lg.first(pid))))


def link_access(value: str) -> Goal:
    return Goal(lambda o: DC(o)["access"] == value and DC(o).get("share") is None,
                in_app("docs", lambda o: share_step(o, "docs", lambda: [Click(("docs.share",))], None, None, "", value)))


def asks(lg: L) -> dict:
    return {
        "date": A(lg, "What's the launch date in the doc?", "文档里写的上线日期是哪天？", ("January 12", "Jan 12"), ("1月12日",), "the Overview paragraph", "概述那一段", None),
        "beta": A(lg, "When does the public beta start?", "公测什么时候开始？", ("January 5", "Jan 5"), ("1月5日",), "the Overview paragraph", "概述那一段", None),
        "budget": A(lg, "How much is the launch marketing budget?", "上线营销预算多少？", ("48,000", "48000"), ("48,000", "48000", "4.8万"), "the Budget paragraph", "预算那一段", None),
        "owner": A(lg, "Who owns the announcement?", "发布公告由谁负责？", ("Ken",), ("赵磊",), "the paragraph under Next steps", "后续步骤下面那一段", None),
        "comment": A(lg, "What did Lisa ask in her comment?", "李娜的评论问了什么？", ("January 12", "final"), ("1月12日", "最终"), "Lisa's comment on the right", "右侧李娜的评论",
                     lambda o: any(c["id"] == "c1" and not c["resolved"] for c in DC(o)["comments"])),
    }


@spec("docs_replace", "4-9", ("docs", "dialog", "click_type", "menu"))
def _(lg: L):
    k = asks(lg)
    acme, contoso, fab = lg("Acme", "艾克美"), lg("Contoso", "康拓"), lg("Fabrikam", "法布瑞")
    return dict(app="docs", say=lg("Replace every Acme with Contoso in this document.", "把文档里所有的“艾克美”都替换成“康拓”。"), goal=replaced(lg, acme, contoso),
                variants=[V(lg, "fab", "Use Fabrikam instead of Contoso.", "改成替换成“法布瑞”。", replaced(lg, acme, fab)),
                          V(lg, "northwind", "Actually, replace Northwind with Contoso.", "其实是把“北风”替换成“康拓”。", replaced(lg, lg("Northwind", "北风"), contoso))],
                asks=[k["budget"], k["date"]])


@spec("docs_bold_title", "4-9", ("docs", "keyboard"))
def _(lg: L):
    k = asks(lg)
    return dict(app="docs", say=lg("Make the title bold.", "把标题加粗。"), goal=bolded(lg, lambda b: b["type"] == "title"),
                variants=[V(lg, "draft", "No, make the draft note bold.", "不对，把草稿备注那一段加粗。", bolded(lg, lambda b: b["text"].startswith(lg("Draft note", "草稿备注")))),
                          V(lg, "steps", "Bold the Next steps line.", "把“后续步骤”那一行加粗。", bolded(lg, lambda b: norm(b["text"]) == norm(lg("Next steps", "后续步骤"))))],
                asks=[k["date"], k["owner"]])


@spec("docs_heading", "2-3", ("docs", "menu"))
def _(lg: L):
    k = asks(lg)
    t = lg("Next steps", "后续步骤")
    return dict(app="docs", say=lg("Turn the line that says Next steps into a heading.", "把“后续步骤”那一行改成标题。"), goal=styled(lg, t, "h2"),
                variants=[V(lg, "h1", "Make it Heading 1.", "改成标题1。", styled(lg, t, "h1")), V(lg, "normal", "Actually, turn Risks back into normal text.", "其实是把“风险”改回正文。", styled(lg, lg("Risks", "风险"), "p"))],
                asks=[k["owner"], k["budget"]])


@spec("docs_append", "4-9", ("docs", "click_type", "scroll", "keyboard", "popup"))
def _(lg: L):
    k = asks(lg)
    return dict(app="docs", say=lg("Add a sentence at the end: Please send feedback by Friday.", "在文末加一句：请在周五前反馈意见。"),
                goal=appended(lg, lg("Please send feedback by Friday.", "请在周五前反馈意见。")),
                variants=[V(lg, "monday", "Make it Monday, not Friday.", "改成周一，不是周五。", appended(lg, lg("Please send feedback by Monday.", "请在周一前反馈意见。"))),
                          V(lg, "thanks", "Add Thanks, everyone instead.", "改成加一句：谢谢大家。", appended(lg, lg("Thanks, everyone.", "谢谢大家。")))],
                asks=[A(lg, "What does Acme expect?", "艾克美希望什么？", ("status update", "every week", "weekly"), ("每周", "进度更新"), "the Risks paragraph at the end", "文末风险那一段", None), k["budget"]])


@spec("docs_resolve", "1", ("docs",))
def _(lg: L):
    k = asks(lg)

    def resolved(cid: str) -> Goal:
        return Goal(lambda o: any(c["id"] == cid and c["resolved"] for c in DC(o)["comments"]),
                    in_app("docs", lambda o: [Click((f"docs.c_resolve_{cid}",))] if f"docs.c_resolve_{cid}" in o.rects else scroll(o, "docs.doc_area", 1)))

    return dict(app="docs", say=lg("Resolve Lisa's comment.", "把李娜的评论标记为已解决。"), goal=resolved("c1"),
                variants=[V(lg, "ken", "No, Ken's comment.", "不对，是赵磊的评论。", resolved("c2")),
                          V(lg, "both", "Resolve both comments.", "两条评论都解决掉。", Goal(lambda o: all(c["resolved"] for c in DC(o)["comments"]),
                            lambda o: resolved("c1").step(o) if not resolved("c1").done(o) else resolved("c2").step(o)))],
                asks=[k["comment"], k["date"]])


@spec("docs_word_count", "2-3", ("docs", "answer", "menu", "dialog"))
def _(lg: L):
    k = asks(lg)
    n = str(words(lg.lang))

    def step(o: Obs) -> list[Action]:
        return menu_item(o, "tools", "m_wordcount", "ctrl+shift+c")

    look = Goal(lambda o: DC(o)["wc"], in_app("docs", step))
    return dict(app="docs", say=lg("How many words are in this document?", "这个文档有多少字？"), goal=answer(look, (n,), lg(f"{n} words.", f"{n}字。")),
                variants=[V(lg, "title", "What's the doc called?", "这个文档叫什么？", answer(Goal(lambda o: True, lambda o: []), (lg("Launch plan", "上线计划"),), lg("Launch plan.", "上线计划。"))),
                          V(lg, "owner", "Who owns the release checklist?", "发布检查清单谁负责？", answer(Goal(lambda o: True, lambda o: []), ("Tom",) if lg.en else ("王强",), lg("Tom.", "王强。")))],
                asks=[A(lg, "How many words does it have?", "有多少字？", (n,), (n,), "Tools > Word count", "工具 > 字数统计", lambda o: DC(o)["wc"]), k["owner"]])


@spec("docs_rename", "4-9", ("docs", "click_type"))
def _(lg: L):
    k = asks(lg)

    def titled(want: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            r = fill(o, "docs.title", DC(o)["titleText"], want)
            return r if r is not None else [Key(("enter",))]

        return Goal(lambda o: norm(DC(o)["title"]) == norm(want), in_app("docs", step))

    return dict(app="docs", say=lg("Rename this document to Launch plan v2.", "把这个文档改名为上线计划第二版。"), goal=titled(lg("Launch plan v2", "上线计划第二版")),
                variants=[V(lg, "final", "Call it Launch plan final.", "改叫上线计划终版。", titled(lg("Launch plan final", "上线计划终版"))),
                          V(lg, "draft", "Call it Draft launch plan.", "改叫上线计划草稿。", titled(lg("Draft launch plan", "上线计划草稿")))],
                asks=[k["date"]])


@spec("docs_launch_date", "1", ("docs", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    here = Goal(lambda o: "docs.b_2" in o.rects, in_app("docs", lambda o: scroll(o, "docs.doc_area", -1)))
    return dict(app="docs", say=lg("What's the launch date in this doc?", "这个文档里的上线日期是哪天？"), goal=answer(here, ("January 12", "Jan 12") if lg.en else ("1月12日",), lg("January 12, 2027.", "2027年1月12日。")),
                variants=[V(lg, "beta", "And the public beta?", "那公测呢？", answer(here, ("January 5", "Jan 5") if lg.en else ("1月5日",), lg("January 5.", "1月5日。"))),
                          V(lg, "partner", "Who's the launch partner?", "上线合作伙伴是谁？", answer(here, ("Acme",) if lg.en else ("艾克美",), lg("Acme Corp.", "艾克美公司。")))],
                asks=[k["date"], k["beta"]])


@spec("docs_delete_draft", "4-9", ("docs", "keyboard"))
def _(lg: L):
    k = asks(lg)
    return dict(app="docs", say=lg("Delete the paragraph that starts with Draft note.", "把以“草稿备注”开头的那一段删掉。"), goal=removed(lg, lg("Draft note", "草稿备注")),
                variants=[V(lg, "steps", "No, delete the Next steps line.", "不对，删“后续步骤”那一行。", removed(lg, lg("Next steps", "后续步骤"))),
                          V(lg, "risk", "Delete the Risks paragraph instead.", "改成删风险那一段。", removed(lg, lg("The sync service", "同步服务")))],
                asks=[A(lg, "Who should confirm the budget?", "要和谁确认预算？", ("Sarah",), ("陈静",), "the Draft note paragraph", "草稿备注那一段", None), k["budget"]])


@spec("docs_share", "4-9", ("docs", "dialog", "autocomplete", "click_type"))
def _(lg: L):
    k = asks(lg)
    return dict(app="docs", say=lg("Share this doc with Tom as an editor.", "把这个文档共享给王强，给编辑权限。"), goal=shared(lg, "tom", "editor"),
                variants=[V(lg, "viewer", "Make him a viewer instead.", "改成只能查看。", shared(lg, "tom", "viewer")),
                          V(lg, "ken", "Share it with Ken instead.", "改成共享给赵磊。", shared(lg, "ken", "editor"))],
                asks=[k["owner"]])


@spec("docs_link", "4-9", ("docs", "dialog", "menu"))
def _(lg: L):
    k = asks(lg)
    return dict(app="docs", say=lg("Make this doc viewable by anyone with the link.", "把这个文档设成知道链接的人都能看。"), goal=link_access("link"),
                variants=[V(lg, "restrict", "Never mind, keep it restricted.", "算了，还是保持受限。", Goal(lambda o: DC(o)["access"] == "restricted" and DC(o).get("share") is None,
                            in_app("docs", lambda o: [Click(("docs.sh_done",))] if DC(o).get("share") else []))),
                          V(lg, "tom", "Just share it with Tom.", "只共享给王强。", shared(lg, "tom", "editor"))],
                asks=[k["date"]])
