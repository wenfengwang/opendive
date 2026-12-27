import json
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from closed_loop import policy
from closed_loop.tasks import S2, TASKS, WORLD, Click, Key, MoveTo, Obs, Say, Scroll, Type
from closed_loop.tasks_world import AskPoint, GoalVariant, WorldTask, mentions
from closed_loop.tasks_world.chat import shown
from closed_loop.tasks_world.core import APPS, DATA, LEVELS, Goal, fill, guarded, tok
from closed_loop.tasks_world.cross import chain
from closed_loop.tasks_world.docs import selected_block
from closed_loop.tasks_world.shop import sorted_by
from closed_loop.worker import select

STATIC = Path(__file__).parents[1] / "tools" / "closed_loop" / "static" / "world"


def obs(state, rects=(), os=None, **extra):
    base = {"active": "mail", "notes": [], "blockers": [], "focus": None, "pointer": None, "covered": [], "clip": "", "prefs": {}}
    return Obs({"os": {**base, **(os or {})}, **state, **extra}, {name: (0, 0, 10, 10) for name in rects})


def test_world_suite_shape():
    specs = Counter(t.spec for t in WORLD)
    assert len(specs) >= 120 and all(n == 2 for n in specs.values())
    assert {t.lang for t in WORLD} == {"en", "zh"} and len({t.id for t in WORLD}) == len(WORLD)
    assert all(isinstance(t, WorldTask) and t.tier == "world" and t.level in LEVELS and t.tags for t in WORLD)
    assert all(t.app.page == "world/os.html" and set(t.apps) <= set(APPS) for t in WORLD)
    assert all(len(t.goal_variants) >= 2 and all(isinstance(v, GoalVariant) and v.utterance and v.id.startswith(t.spec + ".") for v in t.goal_variants) for t in WORLD)
    assert all(t.ask_points and all(isinstance(a, AskPoint) and a.question and a.answers and a.where for a in t.ask_points) for t in WORLD)
    assert all(t.utterance and not re.search(r"[一-鿿]", t.utterance) for t in WORLD if t.lang == "en")
    assert all(re.search(r"[一-鿿]", t.utterance) for t in WORLD if t.lang == "zh")
    levels = Counter(t.level for t in WORLD)
    assert all(levels[level] for level in LEVELS)
    tags = Counter(tag for t in WORLD for tag in t.tags)
    assert all(tags[tag] for tag in ("cross_app", "long", "answer", "timed", "hover", "scroll", "drag", "dialog", "menu", "popup", "live"))


def test_s2_is_unchanged_and_world_is_selectable():
    from closed_loop.tasks import all_tasks

    ids = Counter(t.id for t in all_tasks())
    assert max(ids.values()) == 1
    assert len(S2) == 90 and not any(t.tier == "world" for t in S2)
    assert select("world") == [t.id for t in WORLD]
    assert all(TASKS[t.id] is t for t in WORLD)


def test_long_sessions_speak_their_follow_ups_in_order():
    long = [t for t in WORLD if "long" in t.tags]
    assert len({t.spec for t in long}) >= 8 and all(len(t.cues()) >= 2 for t in long)
    assert all(t.cue is None for t in WORLD)
    assert TASKS["s3_interrupt_en"].cues()[0][0] == TASKS["s3_interrupt_en"].cue


def test_answers_match_whole_words_in_both_languages():
    assert mentions("It's Thursday from 3:30 to 4:30 PM.", "3:30") and not mentions("at 13:30", "3:30")
    assert mentions("周四下午3:30到4:30，在4B会议室。", "3:30") and mentions("在4B会议室", "4B")
    assert mentions("你有5封未读邮件。", "5") and not mentions("你有15封未读", "5")
    assert mentions("It is $1,240.00", "1,240") and mentions("Luigi's place", "Luigi") and mentions("密码是 Maple-2026", "Maple-2026")
    assert tok("A,b  C") == " a b c "


def test_fill_clicks_then_selects_then_types():
    assert fill(obs({}), "mail.c_subject", "", "Lunch") == [Click(("mail.c_subject",))]
    focused = {"focus": "mail.c_subject"}
    assert fill(obs({}, os={**focused, "field": {"value": "", "sel": [0, 0]}}), "mail.c_subject", "", "Lunch") == [Type("Lunch")]
    assert fill(obs({}, os={**focused, "field": {"value": "Lnch", "sel": [4, 4]}}), "mail.c_subject", "Lnch", "Lunch") == [Key(("ctrl+a",))]
    assert fill(obs({}, os={**focused, "field": {"value": "Lnch", "sel": [0, 4]}}), "mail.c_subject", "Lnch", "Lunch") == [Type("Lunch")]
    assert fill(obs({}), "mail.c_subject", "lunch.", "Lunch") is None


def test_overlays_not_asked_for_are_dismissed_only_when_in_the_way():
    step = guarded(lambda o: [Click(("shop.add_x",)), Scroll(1)])
    cookie = {"id": "cookie", "modal": False, "dismiss": ["shop.cookie_accept"]}
    assert step(obs({}, ["shop.add_x", "shop.cookie_accept"], os={"blockers": [cookie]})) == [Click(("shop.add_x",)), Scroll(1)]
    assert step(obs({}, ["shop.cookie_accept"], os={"blockers": [cookie], "covered": ["shop.add_x"]})) == [Click(("shop.cookie_accept",)), Scroll(1)]
    assert step(obs({}, ["shop.cookie_accept"], os={"blockers": [cookie]})) == [Scroll(1)]
    modal = {"id": "newsletter", "modal": True, "dismiss": ["shop.nl_nothanks"], "focus": False}
    assert step(obs({}, ["shop.nl_nothanks"], os={"blockers": [modal]})) == [Click(("shop.nl_nothanks",))]
    typing = guarded(lambda o: [Type("a@b.co")])
    assert typing(obs({}, ["shop.nl_nothanks"], os={"blockers": [modal]})) == [Click(("shop.nl_nothanks",))]
    assert typing(obs({}, ["shop.nl_nothanks"], os={"blockers": [{**modal, "focus": True}]})) == [Type("a@b.co")]
    assert guarded(lambda o: [])(obs({}, ["shop.cookie_accept"], os={"blockers": [cookie]})) == []
    assert guarded(lambda o: o.state["missing"])(obs({})) == []


def test_nobody_scrolls_to_a_button_that_a_notification_covers():
    page = {"shop": {"page": "search", "query": "mouse", "loading": False, "sort": "featured"}}
    where = {"active": "shop", "pointer": "shop.page"}
    step = sorted_by("mouse", "low").step
    assert step(obs(page, ["shop.page"], os={**where, "covered": ["shop.sort_btn"]})) == [Click(("shop.sort_btn",))]
    assert step(obs(page, ["shop.page"], os=where)) == [Scroll(-1)]


def test_a_session_asks_one_part_at_a_time():
    a = Goal(lambda o: o.state["a"], lambda o: [Click(("x.a",))])
    b = Goal(lambda o: o.state["b"], lambda o: [Click(("x.b",))])
    g = chain([a, b])
    assert g.step(obs({"a": False, "b": False})) == [Click(("x.a",))]
    assert g.step(obs({"a": True, "b": False})) == []
    assert g.step(obs({"a": True, "b": False}, cue=1)) == [Click(("x.b",))]
    assert g.done(obs({"a": True, "b": True}, cue=1))


def mail_state(**over):
    data = json.loads((DATA / "mail.json").read_text())["en"]["messages"]
    s = {"view": "list", "folder": "inbox", "query": "", "qtext": "", "open": None, "sel": [], "loading": False, "banner": False, "preview": None, "unread": 5,
         "list": [m["id"] for m in sorted((m for m in data if m["folder"] == "inbox"), key=lambda m: m["time"], reverse=True)],
         "msgs": {m["id"]: {"f": m["folder"], "r": m["read"], "s": m["starred"], "l": m["labels"]} for m in data if m["folder"] != "later"},
         "compose": None, "sent": [], "arrived": [], "saveTo": None, "picker": None, "pickerList": None}
    s.update(over)
    return s


def test_mail_checkers_and_steps():
    t = TASKS["mail_archive_en"]
    s = mail_state()
    assert not t.done(obs({"mail": s}))
    assert t.next_actions(obs({"mail": s}, ["mail.h_archive_m02", "mail.cb_m02", "mail.row_m02"])) == [Click(("mail.h_archive_m02",)), Click(("mail.cb_m02",)), Click(("mail.row_m02",))]
    s["msgs"]["m02"]["f"] = "archive"
    assert t.done(obs({"mail": s}))
    unread, shown = TASKS["mail_mark_unread_en"], ["mail.h_read_m04", "mail.cb_m04", "mail.tb_unread", "mail.row_m04"]
    for ticked, ways in ([], ["h_read_m04", "cb_m04", "row_m04"]), (["m04"], ["h_read_m04", "tb_unread", "row_m04"]):
        assert unread.next_actions(obs({"mail": mail_state(sel=ticked)}, shown)) == [Click((f"mail.{way}",)) for way in ways]
    reply = TASKS["mail_reply_en"]
    sent = mail_state(sent=[{"mode": "reply", "ref": "m03", "to": ["maya.patel@gmail.com"], "subject": "Re: Dinner on Thursday?", "body": "Sounds good, see you Thursday!", "att": []}])
    assert reply.done(obs({"mail": sent})) and not reply.done(obs({"mail": mail_state()}))
    assert TASKS["mail_review_time_zh"].done(obs({"mail": mail_state()}, said=["周四下午3:30到4:30。"]))
    assert not TASKS["mail_review_time_en"].done(obs({"mail": mail_state()}, said=["It is at 13:30."]))
    hidden = TASKS["mail_find_hotel_en"].next_actions(obs({"mail": mail_state()}, ["mail.row_m01", "mail.row_m02", "mail.list"]))
    assert hidden[-1] == Scroll(1)


def test_every_world_task_starts_unfinished_on_its_initial_data():
    s = mail_state()
    for t in WORLD:
        if t.apps == ("mail",) and "newmail" not in t.app.query and "mailsetup" not in t.app.query:
            assert not t.done(obs({"mail": s})), t.id


def test_data_files_have_both_languages_and_matching_ids():
    for f in DATA.glob("*.json"):
        d = json.loads(f.read_text())
        assert set(d) == {"en", "zh"}, f.name
        ids = lambda lang: json.dumps(d[lang], ensure_ascii=False).count('"id"')
        assert ids("en") == ids("zh"), f.name
    shop = json.loads((DATA / "shop.json").read_text())
    assert [p["id"] for p in shop["en"]["products"]] == [p["id"] for p in shop["zh"]["products"]]


def test_new_things_come_up_at_different_moments_and_their_buttons_say_what_they_do():
    popups = json.loads((STATIC / "popups.json").read_text())
    assert len({p["id"] for p in popups}) == len({p["at"] for p in popups}) == len({p["title"] for p in popups}) == len({p["place"] for p in popups}) == 12
    assert all(10 < p["at"] <= 40 and bool(re.search(r"[一-鿿]", p["title"] + p["text"])) == (p["lang"] == "zh") for p in popups)
    for p in popups:
        names, does = [b[0] for b in p["buttons"]], [b[3] for b in p["buttons"] if len(b) > 3]
        assert len({*names}) == len(names) and {*does} <= {"lost", "sent", "access"} and len(does) < len(names), p["id"]


def test_checkers_of_the_other_apps():
    def ev(iid, date, start, end, title="x", **kw):
        return {"id": iid, "series": None, "title": title, "date": date, "start": start, "end": end, "allDay": False, "cal": "work", "location": "", "guests": [], "rsvp": "yes", "notify": 10, **kw}

    cal = {"view": "week", "anchor": "2026-12-14", "week": "2026-12-14", "hidden": [], "shown": [450, 1047], "pop": None, "editor": None, "rec": None, "drag": None, "over": None, "search": None,
           "events": [ev("e_lunch", "2026-12-16", "12:00", "13:00")]}
    lunch = TASKS["cal_drag_lunch_en"]
    assert not lunch.done(obs({"calendar": cal}))
    assert lunch.next_actions(obs({"calendar": cal}, ["calendar.ev_e_lunch", "calendar.slot_2026-12-16_13:00"], os={"active": "calendar"}))[0].__class__.__name__ == "Drag"
    moved = {**cal, "events": [ev("e_lunch", "2026-12-16", "13:00", "14:00")]}
    assert lunch.done(obs({"calendar": moved}))
    review = TASKS["x_mail_to_cal_en"]
    m = mail_state()
    m["msgs"]["m01"]["r"] = True
    assert review.done(obs({"mail": m, "calendar": {**cal, "events": [ev("n1", "2026-12-17", "15:30", "16:30", "Design Review")]}}))
    assert not review.done(obs({"mail": m, "calendar": {**cal, "events": [ev("n1", "2026-12-17", "15:00", "16:00", "Design Review")]}}))

    shop = {"page": "done", "loading": False, "order": {"number": "112-4839201-70", "items": [{"id": "p_cable_b"}], "ship": "standard", "promo": None}, "cart": [], "promo": None}
    assert TASKS["shop_buy_cable_zh"].done(obs({"shop": shop}))
    assert not TASKS["shop_buy_cable_zh"].done(obs({"shop": {**shop, "order": {**shop["order"], "items": [{"id": "p_cable_a"}]}}}))
    assert TASKS["shop_express_en"].done(obs({"shop": {**shop, "order": {**shop["order"], "ship": "express"}}}))

    cells = {"Budget": {"D2": {"raw": "4500", "v": 4500}}}
    assert TASKS["sheet_edit_en"].done(obs({"sheet": {"cells": cells}}))
    assert not TASKS["sheet_edit_en"].done(obs({"sheet": {"cells": {"Budget": {"D2": {"raw": "5200", "v": 5200}}}}}))

    files = {"f_logo": {"name": "logo.png", "parent": "fld_designs", "kind": "image", "starred": False, "trashed": False, "shared": [], "access": "restricted"}}
    assert TASKS["drive_move_en"].done(obs({"drive": {"files": files}}))
    assert not TASKS["drive_move_en"].done(obs({"drive": {"files": {"f_logo": {**files["f_logo"], "parent": "root"}}}}))

    values = {"bluetooth": False, "notif": {"chat": {"allow": True}}}
    assert TASKS["set_bluetooth_en"].done(obs({"settings": {"values": values}}))
    assert not TASKS["set_notif_chat_en"].done(obs({"settings": {"values": values}}))

    chat = {"sent": [{"conv": "dm_lisa", "text": "I'm running 5 minutes late!", "thread": None, "file": None}]}
    assert TASKS["chat_send_en"].done(obs({"chat": chat})) and not TASKS["chat_send_en"].done(obs({"chat": {"sent": [{**chat["sent"][0], "text": "running late"}]}}))
    assert TASKS["chat_send_zh"].done(obs({"chat": {"sent": [{**chat["sent"][0], "text": "我要晚到五分钟"}]}}))


def doc(lang):
    return [{**b, "bold": False, "boldText": ""} for b in json.loads((DATA / "docs.json").read_text())[lang]["blocks"]]


def change(blocks, *at, **new):
    return [{**b, **new} if i in at else b for i, b in enumerate(blocks)]


@pytest.mark.parametrize("lang, sentence, gap", [("en", "Please send feedback by Friday.", " "), ("zh", "请在周五前反馈意见。", "")])
def test_a_sentence_is_added_at_the_end_and_nothing_is_lost(lang, sentence, gap):
    done = lambda blocks: TASKS[f"docs_append_{lang}"].done(obs({"docs": {"blocks": blocks}}))
    old, own = doc(lang), {"type": "p", "text": sentence, "bold": False, "boldText": ""}
    assert done(change(old, 12, text=old[12]["text"] + gap + sentence)) and done([*old, own]) and done([*old, {**own, "text": "\xa0"}, own])
    assert not done(old) and not done([own]) and not done([*old, {**own, "text": sentence[:8]}])
    assert not done([*old[:8], own, *old[8:]]) and not done(change(old, 9, text=old[9]["text"][:12] + sentence + old[9]["text"][12:]))
    assert not done([*old[:8], own]) and not done([*old[:3], *old[4:], own])


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_a_change_to_the_document_leaves_the_other_lines_alone(lang):
    old = doc(lang)
    done = lambda task, blocks: TASKS[f"{task}_{lang}"].done(obs({"docs": {"blocks": blocks}}))
    bold = [{**b, "boldText": b["text"]} for b in old]
    acme, contoso = ("Acme", "Contoso") if lang == "en" else ("艾克美", "康拓")
    swapped = [{**b, "text": b["text"].replace(acme, contoso)} for b in old]
    assert done("docs_delete_draft", [*old[:3], *old[4:]]) and done("docs_delete_draft", change(old, 3, text=""))
    assert not any(done("docs_delete_draft", b) for b in (old, [], change(old, 3, text="x" + old[3]["text"]), [*old[:2], *old[4:]]))
    assert done("docs_bold_title", [bold[0], *old[1:]]) and not any(done("docs_bold_title", b) for b in (old, bold, [bold[0], bold[1], *old[2:]]))
    assert done("docs_heading", change(old, 8, type="h2")) and not any(done("docs_heading", b) for b in (old, change(old, 8, 9, type="h2")))
    assert done("docs_replace", swapped) and not any(done("docs_replace", b) for b in (old, swapped[:-1], [*swapped[:-1], old[-1]]))


def test_the_reference_scrolls_until_the_buttons_of_a_message_can_be_seen():
    page = lambda *more: obs({"chat": {"active": "ch_general", "list": ["g2", "g3", "g4"]}}, ["chat.msg_g3", "chat.msg_g4", "chat.more_g4", *more])
    assert shown(page(), "ch_general", "g3") == [MoveTo(("chat.msgs",)), Scroll(-1)] and shown(page("chat.more_g3"), "ch_general", "g3") is None


def test_the_reference_selects_a_paragraph_that_takes_two_lines():
    end = len(doc("en")[3]["text"])

    def then(start, stop, block=3):
        page = {"blocks": doc("en"), "focus": True, "sel": {"block": 3, "endBlock": block, "start": start, "end": stop, "collapsed": (start, block) == (stop, 3)}}
        return selected_block(obs({"docs": page}, ["docs.b_3"]), 3)

    assert [then(20, 20), then(0, 0), then(0, 40)] == [[Key(("home",))], [Key(("shift+end",))], [Key(("shift+down",))]]
    assert then(0, end) is None and then(0, 0, block=4) == then(5, 40) == [Key(("home",))]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_a_deleted_row_is_gone_and_the_rows_below_move_up(lang):
    sheet, team = json.loads((DATA / "sheet.json").read_text())[lang]["sheets"]
    old = sheet["cells"]
    done = lambda cells: TASKS[f"sheet_delete_row_{lang}"].done(obs({"sheet": {"cells": {sheet["name"]: {ref: {"raw": raw, "v": raw} for ref, raw in cells.items()}}}}))
    without = lambda row, cells: {f"{ref[0]}{int(ref[1:]) - (int(ref[1:]) > row)}": raw for ref, raw in cells.items() if int(ref[1:]) != row}
    assert done(without(7, old)) and done({**without(7, old), "G3": ""})
    assert not any(done(cells) for cells in (old, {**old, "A7": ""}, {k: v for k, v in old.items() if k[1:] != "7"}, without(8, old), without(7, without(7, old)), {**without(7, old), "B3": ""}))
    tabs = lambda *names: TASKS[f"sheet_new_tab_{lang}"].done(obs({"sheet": {"sheets": list(names)}}))
    new = "Forecast" if lang == "en" else "预测"
    assert tabs(sheet["name"], team["name"], new) and not tabs(sheet["name"], new) and not tabs(sheet["name"], team["name"], "Sheet3", new)


def test_opening_a_chat_is_not_done_when_a_message_was_sent():
    done = lambda **over: TASKS["chat_open_zh"].done(obs({"chat": {"active": "dm_tom", "sent": [], **over}}))
    assert done() and not done(active="dm_lisa") and not done(sent=[{"conv": "dm_tom", "text": "你好", "thread": None, "file": None}])


def test_shortcuts_on_the_page_count_as_right_steps():
    general = {"page": "general", "sub": None, "values": {"tz": "sh"}}
    assert TASKS["set_timezone_en"].next_actions(obs({"settings": general}, ["settings.go_datetime"], os={"active": "settings"})) == [Click(("settings.nav_datetime", "settings.go_datetime"))]
    home = {"page": "home", "loading": False, "qtext": "", "query": ""}
    for lang in ("en", "zh"):
        steps = TASKS[f"shop_search_{lang}"].next_actions(obs({"shop": home}, ["shop.search", "shop.tile_shoes"], os={"active": "shop"}))
        assert steps == [Click(("shop.search",)), Click(("shop.tile_shoes",))]


def test_goal_variants_are_reachable_goals_of_their_own():
    v = {x.id: x for x in TASKS["mail_reply_en"].goal_variants}["mail_reply.lisa"]
    sent = mail_state(sent=[{"mode": "reply", "ref": "m01", "to": ["lisa.park@northwind.io"], "subject": "Re: x", "body": "Thanks, I'll be there.", "att": []}])
    assert v.done(obs({"mail": sent})) and not v.done(obs({"mail": mail_state()}))
    assert v.next_actions(obs({"mail": mail_state()}, ["mail.row_m01"])) == [Click(("mail.row_m01",))]
    ask = TASKS["mail_review_time_en"].ask_points[0]
    assert any(mentions("It starts at 3:30.", a) for a in ask.answers)


def test_say_is_a_say_line():
    assert policy.command_line(Say('3:30 "PM"'), obs({}), None, 0) == 'say "3:30 \\"PM\\""'


@pytest.mark.skipif(not shutil.which("node"), reason="needs node to check the page scripts")
def test_page_scripts_parse(tmp_path):
    for page in STATIC.glob("*.html"):
        script = "\n".join(re.findall(r"<script>(.*?)</script>", page.read_text(), re.S))
        (tmp_path / "s.js").write_text(script)
        out = subprocess.run(["node", "--check", str(tmp_path / "s.js")], capture_output=True, text=True)
        assert out.returncode == 0, f"{page.name}: {out.stderr[:400]}"
    for js in STATIC.glob("*.js"):
        assert subprocess.run(["node", "--check", str(js)], capture_output=True).returncode == 0, js.name


desktop_only = [
    pytest.mark.desktop,
    pytest.mark.skipif(not (shutil.which("Xvfb") and shutil.which("xdotool") and shutil.which("openbox")), reason="needs Xvfb, openbox, xdotool and a Chromium"),
]


@pytest.fixture
async def world_desktop():
    import numpy as np

    from closed_loop.desktop import CHROME, Desktop
    from closed_loop.session import Context

    if not CHROME:
        pytest.skip("needs a Chromium")
    pytest.importorskip("mss")
    desktop = Desktop(198)
    desktop.start()
    tone = (0.2 * np.sin(2 * np.pi * 220 * np.arange(24000) / 16000)).astype(np.float32)
    ctx = Context(desktop, {text: tone for t in WORLD for text in (t.utterance, *(c for c, _ in t.cues()))})
    await ctx.start()
    yield ctx
    await ctx.stop()
    desktop.stop()


@pytest.mark.parametrize("task_id", ["mail_archive_en", "mail_review_time_zh", "long_settings_en"])
async def test_scripted_policy_completes_world_tasks_on_the_real_desktop(world_desktop, task_id, tmp_path):
    from closed_loop.session import Config, run_episode

    for mark in desktop_only:
        if mark.name == "skipif" and mark.args[0]:
            pytest.skip(mark.kwargs["reason"])
    cfg = Config(backend="scripted", scripted={"latency": 0.2, "jitter": 0.0, "idle": "wait 100"})
    row = await run_episode(world_desktop, TASKS[task_id], cfg, 0, tmp_path)
    assert row["success"], row["final_state"]
    assert len(row["cues"]) == len(TASKS[task_id].cues())
    if "answer" in TASKS[task_id].tags:
        assert row["final_state"]["said"]


for _m in desktop_only:
    test_scripted_policy_completes_world_tasks_on_the_real_desktop = _m(test_scripted_policy_completes_world_tasks_on_the_real_desktop)
