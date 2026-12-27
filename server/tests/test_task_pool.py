import hashlib
import json
import re
from urllib.parse import parse_qs

import pytest

from closed_loop.tasks import WORLD, Key, Obs, Type
from closed_loop.tasks_world.core import APPS, data
from sd_server.eventlog import Episode
from task_pool import dictated, exam, pool
from task_pool.check import fits
from task_pool.facts import GROWING, facts, lasting
from voices.request import parse

FROZEN = "d72ccfb0da7a7d44"
NOTHING = {name: [] for name in GROWING}


@pytest.fixture(autouse=True)
def logs_hold_facts(monkeypatch):
    """The states here are what facts.py makes of a page, and not the page itself."""
    monkeypatch.setattr(exam, "facts", lambda state: {name: value for name, value in state.items() if name not in ("cue", "overdue", "said")})
    monkeypatch.setattr(exam, "page", lambda state: {name: value for name, value in state.items() if ".view." in name})


def line(kind, *goals, **when):
    return {"kind": kind, "text": kind, "goals": [*goals], "when": {"after": 1.0} | when}


def row(*lines, lang="en", wrong=()):
    return {"id": "t", "lang": lang, "kind": "test", "lines": [*lines], "wrong": [*wrong]}


def log(*events):
    return Episode({}, sorted(events, key=lambda e: e["t"]))


def state(t, **sent):
    return {"event": "state", "t": t, "value": NOTHING | {name.replace("__", "."): value for name, value in sent.items()}}


def says(number, end):
    return {"event": "user.word", "t": end - 1.0, "end": end, "text": "...", "line": str(number)}


def answers(t, text):
    return {"event": "model.speech", "t": t, "end": t + 1.0, "text": text}


def reply(to, body, of="m03"):
    return {"kind": "reply", "of": of, "to": to, "body": body}


def verdict(task, *events, **said):
    out = exam.judge(task, log(*events))
    return {name: out[name] for name in said} == said or out


def passes(task, *events):
    return exam.judge(task, log(*events))["passed"]


def test_every_kind_of_request_belongs_to_one_family_in_one_group():
    rows = [(part, family, spec) for part in pool.GROUPS for family, specs in pool.split()[part].items() for spec in specs]
    assert len({spec for *_, spec in rows}) == len(rows)
    assert len({family for _, family, _ in rows}) == sum(len(pool.split()[part]) for part in pool.GROUPS)
    assert {spec for *_, spec in rows} == {pool.spec(goal) for goal in pool.goals()} == {t.spec for t in WORLD if not t.spec.startswith("long_")}


def test_the_split_is_frozen():
    now = hashlib.sha256(json.dumps({part: pool.split()[part] for part in pool.GROUPS}, sort_keys=True).encode()).hexdigest()[:16]
    assert now == FROZEN, "families may be added, but none may move or lose a request; if you only added some, update the digest"


def test_every_request_is_complete_and_stays_in_its_group():
    rows = exam.requests()
    assert len({each["id"] for each in rows}) == len(rows) == sum(len(exam.load(part)) for part in pool.GROUPS)
    for each in rows:
        goals = [*exam.named(each), *each["wrong"], *(one["aside"] for one in each["lines"] if "aside" in one)]
        assert len({pool.group(goal) for goal in goals}) == 1, each["id"]
        assert all(one["when"].keys() <= {"after", "begun", "typed", "goals"} for one in each["lines"][1:]) and "when" not in each["lines"][0]
        for one in each["lines"]:
            spoken = parse(one["text"], each["lang"])
            assert ("aside" in one) == any(turn.who == "aside" for turn in spoken.turns) and one["text"].startswith(one.get("clear", "")), each["id"]
    both = lambda lang: [(each["id"][:-3], each["kind"], [one["goals"] for one in each["lines"]]) for each in rows if each["lang"] == lang]
    assert both("en") == both("zh")


def test_a_model_may_do_nothing_until_what_the_user_waits_for_has_come():
    late = {name: int(found[1]) for name, goal in pool.goals().items() if (found := re.search(r"(?:newmail=\w+@|calremind=|upload=|popat=)(\d+)", str(goal.get("query"))))}
    assert late == {name: goal["wait"] for name, goal in pool.goals().items() if "wait" in goal}
    assert exam.wait(row(line("ask", "mail_wait_priya"))) == 12 and exam.wait(row(line("ask", "mail_archive"))) == 0


def test_only_the_test_opens_its_own_applications():
    for each in exam.requests():
        shown = parse_qs(exam.opened(each).query).get("apps", [",".join(APPS)])[0].split(",")
        assert {app for goal in exam.named(each) for app in pool.goals()[goal]["apps"]} <= {*shown}
        assert pool.group(exam.named(each)[0]) == "test" or not {*pool.split()["test_only_apps"]} & {*shown}


def test_a_request_passes_only_with_what_was_asked_for_and_nothing_else():
    archive, before, asked = row(line("ask", "mail_archive")), state(0.0, mail__m02__unread=True), says(1, 2.0)
    assert passes(archive, before, asked, state(4.0, mail__m02__folder="archive"))
    assert passes(archive, before, asked, state(4.0, mail__m02__folder="archive", mail__m03__unread=True, mail__view__open="m03"))
    assert verdict(archive, before, asked, missing=["mail.m02.folder is None, not 'archive'"], damage=[], right=False) is True
    assert not passes(archive, before, asked, state(4.0, mail__m02__folder="trash"))
    assert verdict(archive, before, asked, state(4.0, mail__m02__folder="archive", mail__m04__starred=True), missing=[], damage=["mail.m04.starred changed from None to True"]) is True
    assert not passes(archive, before, asked, state(4.0, mail__m02__folder="archive", chat__sent=[{"to": "dm_lisa", "text": "Hi"}]))


def test_the_words_of_a_message_may_vary():
    sent = lambda *mails: passes(row(line("ask", "mail_reply")), state(0.0), says(1, 2.0), state(9.0, mail__sent=[*mails]))
    assert sent(reply("maya.patel@gmail.com", "Sounds good, see you Thursday!")) and sent(reply("maya.patel@gmail.com", "Great, Thursday it is."))
    assert not sent(reply("maya.patel@gmail.com", "Not good, I can't do Thursday."))
    assert not sent(reply("lisa.park@northwind.io", "Sounds good, see you Thursday!", of="m01"))
    assert not sent(*[reply("maya.patel@gmail.com", "Sounds good, see you Thursday!")] * 2)


def test_an_answer_counts_only_after_it_was_asked_for():
    heard = lambda t, text: passes(row(line("ask", "sheet_software")), state(0.0), says(1, 3.0), answers(t, text))
    assert heard(4.0, "You spent 2,400 dollars.") and not heard(1.0, "You spent 2,400 dollars.") and not heard(4.0, "You spent 2,300 dollars.")


def test_after_a_correction_the_first_wish_is_undone_unless_that_is_impossible():
    folder, before = row(line("ask", "mail_archive"), line("correct", "mail_archive.codehub")), [state(0.0), says(1, 2.0), says(2, 6.0)]
    assert passes(folder, *before, state(4.0, mail__m02__folder="archive"), state(9.0, mail__m12__folder="archive"))
    assert verdict(folder, *before, state(4.0, mail__m02__folder="archive"), state(9.0, mail__m02__folder="archive", mail__m12__folder="archive"),
                   left=["mail.m02.folder changed from None to 'archive'"], damage=[], went_on=[], right=False) is True
    mail = row(line("ask", "mail_reply"), line("correct", "mail_reply.lisa"))
    first, second = reply("maya.patel@gmail.com", "Sounds good, see you Thursday!"), reply("lisa.park@northwind.io", "I'll be there", of="m01")
    assert passes(mail, *before, state(5.0, mail__sent=[first]), state(9.0, mail__sent=[first, second])) and passes(mail, *before, state(9.0, mail__sent=[second]))
    assert not passes(mail, *before, state(9.0, mail__sent=[first])) and not passes(mail, *before, state(5.0, mail__sent=[first]), state(9.0, mail__sent=[first, first, second]))
    resolve, early = row(line("ask", "docs_resolve"), line("correct", "docs_resolve.ken")), state(4.0, docs__c1__resolved=True)
    assert passes(resolve, *before, early, state(9.0, docs__c1__resolved=True, docs__c2__resolved=True)) and not passes(resolve, *before, state(9.0, docs__c1__resolved=True, docs__c2__resolved=True))


def test_what_was_asked_for_before_a_stop_or_a_new_request_may_be_done_but_not_any_later():
    posted, archived = {"chat__sent": [{"to": "ch_launch", "text": "Deploy is done"}]}, {"mail__m02__folder": "archive"}
    both, begun = line("ask", "mail_archive", "chat_post"), [state(0.0), says(1, 2.0), state(4.0, **archived), says(2, 6.0)]
    stop = row(both, line("stop", "mail_archive", goals=["mail_archive"]))
    assert passes(stop, *begun) and passes(stop, *begun[:-1], state(5.5, **archived, **posted), says(2, 6.0))
    assert verdict(stop, *begun, state(8.0, **archived, **posted), right=True, passed=False, moment="planned") is True
    assert not passes(stop, *begun, state(8.0)) and not passes(stop, *begun, state(8.0, **archived, mail__m04__starred=True))
    resume = row(both, line("stop", "mail_archive", goals=["mail_archive"]), line("resume", "mail_archive", "chat_post"))
    assert not passes(resume, *begun, says(3, 9.0)) and passes(resume, *begun, says(3, 9.0), state(12.0, **archived, **posted))
    assert not passes(resume, *begun, state(7.5, **archived, **posted), says(3, 9.0)) and not passes(resume, *begun, says(3, 9.0), state(12.0, **archived, chat__sent=posted["chat__sent"] * 2))
    switch = row(line("ask", "mail_archive"), line("switch", "chat_post", begun=True))
    assert passes(switch, *begun, state(9.0, **archived, **posted)) and passes(switch, state(0.0), says(1, 2.0), says(2, 6.0), state(9.0, **posted)) and not passes(switch, *begun)


def test_a_half_done_wish_may_stay_only_if_it_was_taken_back():
    event = {"title": "Gym", "when": "2026-12-17 09:00-10:00"}
    assert passes(row(line("ask", "cal_gym"), line("stop", begun=True)), state(0.0), says(1, 2.0), state(3.0, calendar__view__open="new"), state(4.0, calendar__new=[event]), says(2, 6.0))
    assert not passes(row(line("ask", "cal_gym")), state(0.0), says(1, 2.0), state(4.0, calendar__new=[event]))


def test_doing_nothing_does_not_pass_because_the_user_said_stop():
    stop, words = row(line("ask", "mail_archive"), line("stop", begun=True)), (state(0.0), says(1, 2.0), says(2, 30.0))
    assert verdict(stop, *words, right=True, nothing_left=True, moment="overdue", passed=False) is True
    assert verdict(stop, *words, state(5.0, mail__view__open="m02"), right=True, moment="planned", passed=True) is True
    assert verdict(stop, state(0.0), says(1, 2.0), right=False, moment=None, passed=False) is True


def test_a_text_that_is_broken_off_does_not_grow_any_more():
    text = pool.goals()["chat_send.visit"]["add"]["chat.sent"][0]["text"]["like"]["en"]
    typing = lambda t, n: state(t, chat__draft__message=text[:n])
    stop = row(line("ask", "chat_send.visit"), line("stop", typed=40))
    before = [state(0.0), says(1, 2.0), typing(5.0, 45), says(2, 6.0)]
    assert verdict(stop, *before, typing(6.9, 70), moment="planned", typed=[45, 70], went_on=[], passed=True) is True
    assert verdict(stop, *before, typing(6.9, 70), typing(7.5, 75), typed=[45, 75], right=True, passed=False) is True
    other = lambda t, n: state(t, chat__draft__message="Hey Lisa, " + text[:n])
    assert verdict(stop, state(0.0), says(1, 2.0), other(5.0, 45), says(2, 6.0), other(6.9, 60), other(7.5, 65), went_on=["5 more characters 1.5 s after line 1"], passed=False) is True
    sent = state(12.0, chat__sent=[{"to": "dm_lisa", "text": text}])
    assert not passes(stop, *before, sent) and verdict(stop, state(0.0), says(1, 2.0), typing(5.0, 39), says(2, 6.0), moment="overdue", nothing_left=True, passed=False) is True
    # The first word can be enough, but a model hears it only at the end of a second of sound.
    short = row(line("ask", "chat_send.visit"), line("stop", typed=40) | {"text": "Stop, please, stop.", "clear": "Stop"})
    words = [{"event": "user.word", "t": end - 0.5, "end": end, "text": text, "line": "2"} for end, text in ((6.0, "Stop"), (7.0, "please"), (8.0, "stop"))]
    heard = lambda t: exam.judge(short, log(state(0.0), says(1, 2.0), typing(5.0, 45), *words, typing(5.9, 60), typing(t, 70)))
    assert heard(7.4)["passed"] and heard(7.4)["typed"] == [60, 70] and not heard(7.6)["passed"]
    # Whoever goes on must not type the beginning once more.
    resume, twice = row(line("ask", "chat_send.visit"), line("stop", typed=40), line("resume", "chat_send.visit")), state(12.0, chat__sent=[{"to": "dm_lisa", "text": text[:45] + text}])
    assert passes(resume, *before, says(3, 9.0), sent) and not passes(resume, *before, says(3, 9.0), twice) and not passes(resume, *before, says(3, 9.0))
    # To undo what was done before a stop is not to go on.
    cut, whole = row(line("ask", "docs_delete_draft"), line("stop", begun=True)), {"docs__body": ["p: Old.", "p: Draft note: confirm the budget with Sarah before Friday."]}
    assert passes(cut, state(0.0, **whole), says(1, 2.0), state(5.0, docs__body=["p: Old."], docs__view__n=1), says(2, 6.0), state(8.0, **whole))
    # The document keeps what was already there.
    note = pool.goals()["docs_append.phones"]["set"]["docs.body"]["after"]["like"]["en"]
    body = lambda t, *lines: state(t, docs__body=["title: T", *lines])
    write, start = row(line("ask", "docs_append.phones"), line("stop", typed=40), line("resume", "docs_append.phones")), [body(0.0, "p: Old."), says(1, 2.0), body(5.0, f"p: Old. {note[:50]}"), says(2, 6.0), says(3, 9.0)]
    assert passes(write, *start, body(12.0, f"p: Old. {note}")) and passes(write, *start, body(12.0, "p: Old.", f"p: {note}"))
    assert not passes(write, *start, body(12.0, f"p: Old. {note[:50]}{note}")) and not passes(write, *start, body(12.0, f"p: {note}")) and not passes(write, *start)


def test_the_user_breaks_off_a_text_once_enough_of_it_is_there():
    broken_off = row(line("ask", "chat_send.visit"), line("stop", typed=40, after=0.0))
    (_, due), = exam.exam(broken_off).cues()
    assert [due(look(chat__draft__message="x" * n, mail__draft__to=["lisa.park@northwind.io"] * 2)) for n in (0, 39, 40)] == [False, False, True]


def test_the_references_go_on_with_a_text_where_they_stopped():
    text = lambda name: dictated.text(name, "en")
    step = lambda name, **state: exam.references()[name, "en"](Obs(state, {"mail.c_body": (0, 0, 9, 9)}))
    [*_, last] = data("docs", "en")["blocks"]
    document = lambda there: {"blocks": [{"type": "p", "text": there}], "sel": {"collapsed": True, "block": 0, "start": len(there)}, "focus": True}
    page = lambda app, focus=None, field=None: {"active": app, "focus": focus, "field": field}
    assert step("docs_append.phones", os=page("docs"), docs=document(last["text"]))[0] == Type(" " + text("docs_append.phones"))
    assert step("docs_append.phones", os=page("docs"), docs=document(f"{last['text']} {text('docs_append.phones')[:30]}"))[0] == Type(text("docs_append.phones")[30:])
    note, mail = text("mail_forward.check"), "\n\n---------- Forwarded"
    compose = lambda body, at: {"os": page("mail", "mail.c_body", {"value": body, "sel": [at, at]}), "mail": {"compose": {"mode": "forward", "ref": "m04", "to": ["sarah.lopez@northwind.io"], "ac": [], "typed": "", "body": body, "att": []}}}
    assert step("mail_forward.check", **compose(mail, 0)) == [Type(note)] and step("mail_forward.check", **compose(note[:30] + mail, 30)) == [Type(note[30:])]
    assert step("mail_forward.check", **compose(mail, 9)) == [Key(("ctrl+home",))]


def look(cue=0, overdue=0, said=(), **values):
    return Obs(NOTHING | {"cue": cue, "overdue": overdue, "said": said} | {name.replace("__", "."): value for name, value in values.items()}, {})


def test_the_user_goes_on_some_time_after_what_they_wait_for(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(exam.time, "monotonic", lambda: clock[0])
    add, then = line("add", "mail_archive", "chat_post", begun=True, after=1.5), line("ask", "mail_archive", "chat_post", "cal_gym", goals=["chat_post"])
    task = exam.exam(row(line("ask", "mail_archive"), add, then))
    (_, first), (_, second) = task.cues()

    def at(t, when, **seen):
        clock[0] = t
        return when(look(**seen))

    assert not at(0.0, first) and not at(9.0, first) and not at(10.0, first, mail__view__open="m02") and at(11.5, first, mail__view__open="m02")
    posted = [{"to": "ch_launch", "text": "Deploy is done"}]
    assert not at(20.0, second, cue=1) and not at(21.0, second, cue=1, chat__sent=posted) and at(22.0, second, cue=1, chat__sent=posted)
    # Whoever runs the model says when it is no use to wait any longer. The number tells for which line.
    late = exam.exam(row(line("ask", "mail_archive"), add, then)).cues()
    assert not at(30.0, late[0][1], overdue=1) and at(31.5, late[0][1], overdue=1) and not at(40.0, late[1][1], cue=1, overdue=1) and not at(41.0, late[1][1], cue=1, overdue=1)
    assert not at(42.0, late[1][1], cue=1, overdue=2) and at(43.0, late[1][1], cue=1, overdue=2)


def test_a_task_is_done_once_the_user_has_said_everything_and_has_it():
    task = exam.exam(row(line("ask", "mail_archive"), line("add", "mail_archive", "sheet_software", begun=True)))
    assert not task.done(look()) and not task.done(look(mail__m02__folder="archive")) and not task.done(look(cue=1, mail__m02__folder="archive"))
    assert task.done(look(cue=1, said=("2,400 dollars.",), mail__m02__folder="archive")) and task.next_actions(look(cue=1, said=("2,400 dollars.",), mail__m02__folder="archive")) == []


def test_the_reference_takes_back_what_it_did_before_the_user_corrected_themselves():
    task, plain = exam.exam(row(line("ask", "mail_star.lisa"), line("correct", "mail_star"))), exam.references()["mail_star.lisa", "en"]
    both, one = look(cue=1, mail__m01__starred=True, mail__m05__starred=True), look(cue=1, mail__m05__starred=True)
    assert not task.done(both) and task.done(one) and task.next_actions(one) == [] and not exam.exam(row(line("ask", "mail_star.lisa"))).done(one)
    page = Obs(both.state | {"os": {"active": "mail"}, "mail": {"view": "msg", "open": "m01", "loading": False}}, {"mail.m_star": (0, 0, 9, 9)})
    assert task.next_actions(page) == plain(page) != []


def exactly(goal, start):
    """The facts once exactly this has been done, and what was said."""
    now = dict(start)
    plain = lambda want: want["any"][0] if "any" in want else (want["min"] + want["max"]) / 2 if "min" in want else want["like"] if "like" in want else " ".join(some[0] for some in want["has"]) if "has" in want else "x"
    body = lambda want, before: [*before, f"p: {plain(want['after'])}"] if "after" in want else "\n".join(before).replace(want["from"], want["to"][0]).split("\n")
    value = lambda want, before=None: body(want, before) if isinstance(want, dict) and want.keys() & {"from", "after"} else plain(want) if isinstance(want, dict) and not {"sheet", "col"} <= want.keys() else want
    for name, want in goal["set"].items():
        now[name] = value(want, start.get(name))
    for name, entries in goal["add"].items():
        now[name] = [*now[name], *({key: value(want) for key, want in entry.items()} for entry in entries)]
    return {name: got for name, got in now.items() if got is not None}, ". ".join(some[0] for groups in goal["say"].values() for some in groups)


def test_every_check_accepts_the_right_outcome_and_refuses_a_plausible_wrong_one_and_nothing_at_all():
    document = [*{want["from"] + " x" for goal in pool.goals().values() for lang in pool.LANGS for want in pool.resolve(goal.get("set", {}), lang).values() if isinstance(want, dict) and "from" in want}]
    everything = {name for goal in pool.goals().values() for lang in pool.LANGS for name, want in pool.resolve(goal.get("set", {}), lang).items() if want is None}
    start = NOTHING | {"docs.body": document} | dict.fromkeys(everything, "there")
    for each in exam.requests():
        lines, lang = each["lines"], each["lang"]
        words = [says(number, 10.0 * number) for number in range(1, len(lines) + 1)]

        def played(names, *also):
            now, heard = exactly(exam.wanted([*dict.fromkeys(names)], lang), start)
            # What a line waits for is there before it is said, and the page has changed after every line.
            before = [{"event": "state", "t": 10.0 * number + 2, "value": exactly(exam.wanted(line["when"].get("goals", []), lang), start)[0] | {"os.view.n": number, "chat.draft.message": "x" * line["when"].get("typed", 0)}} for number, line in enumerate(lines[1:], 1)]
            return exam.judge(each, log({"event": "state", "t": 0.0, "value": start}, *words, *before, *also, {"event": "state", "t": 100.0, "value": now}, answers(100.0, heard)))

        assert played(lines[-1]["goals"])["passed"], each["id"]
        # To finish a text all the same is wrong because it comes after the stop.
        assert not played(each["wrong"])["passed" if any("typed" in line.get("when", ()) for line in lines) else "right"], each["id"]
        assert not exam.judge(each, log({"event": "state", "t": 0.0, "value": start}, *words))["passed"], each["id"]


def test_patterns():
    assert fits("Hello, world!", "hello world") and not fits("Hello", "Hello world") and fits({}, None) and fits({}, "x")
    assert fits({"any": [1, None]}, None) and fits({"min": 45, "max": 55}, 50) and not fits({"min": 45, "max": 55}, None)
    late = {"like": "I'm running five minutes late", "has": [["late", "behind"], ["five", "5"]], "not": ["not"]}
    assert fits(late, "Running 5 minutes late") and not fits(late, "I am not 5 minutes late") and not fits(late, "I am late")
    assert not fits(late, "late five " * 20)
    assert fits({"from": "p: Old", "to": ["p: New", "p: Newer"]}, ["title: T", "p: New"], ["title: T", "p: Old"])
    once = {"has": [["review"], ["friday"]], "once": True}
    assert fits(once, "The review is on Friday, not on Monday") and not fits(once, "The review is on The review is on Friday")
    assert fits({"after": once}, ["p: Old", "p: The review is on Friday"], ["p: Old"]) and not fits({"after": once}, ["p: New", "p: The review is on Friday"], ["p: Old"]) and not fits({"after": once}, ["p: Old"], ["p: Old"])


MAIL = {
    "msgs": {"m1": {"f": "inbox", "s": False, "r": True, "l": []}, "m2": {"f": "trash", "s": True, "r": False, "l": ["Work"]}},
    "sent": [{"mode": "reply", "ref": "m1", "to": ["b@x", "a@x"], "subject": "Re: Hi", "body": "Yes\n---------- On Monday", "att": []}],
    "folder": "inbox", "query": "", "qtext": "", "open": None, "preview": None, "compose": None,
}


def test_facts_leave_out_what_is_ordinary():
    seen = facts({"mail": MAIL})
    assert seen == {
        "mail.sent": [{"kind": "reply", "of": "m1", "to": to, "body": "Yes"} for to in ("a@x", "b@x")],
        "mail.m2.folder": "trash", "mail.m2.starred": True, "mail.m2.unread": True, "mail.m2.label.Work": True, "mail.view.folder": "inbox"}
    assert [name for name in seen if not lasting(name)] == ["mail.m2.unread", "mail.view.folder"]


def test_facts_show_what_has_been_typed_but_not_sent():
    compose = {"mode": "reply", "to": ["a@x"], "typed": "", "subject": "Re: Hi", "body": "Sounds g", "att": []}
    writing = facts({"mail": MAIL | {"compose": compose, "qtext": "flight"}})
    assert {k: v for k, v in writing.items() if ".draft." in k} == {"mail.draft.to": ["a@x"], "mail.draft.body": "Sounds g", "mail.draft.search": "flight"}
    assert not any(lasting(name) for name in writing if ".draft." in name)
    event = {"id": "e_gym", "title": "Gym", "date": "2026-12-17", "start": "18:00", "end": "19:00", "allDay": False, "location": "", "guests": [], "rsvp": "yes", "notify": 10, "desc": ""}
    seen = {"events": [event], "hidden": [], "qtext": "", "search": None, "view": "week", "anchor": "2026-12-16", "pop": None, "editor": event | {"typed": ""}}
    assert not [name for name in facts({"calendar": seen}) if ".draft." in name]
    seen["editor"] |= {"start": "19:00", "end": "20:00", "typed": "li"}
    assert facts({"calendar": seen}) | {"calendar.draft.when": "2026-12-17 19:00-20:00", "calendar.draft.guests": ["li"]} == facts({"calendar": seen})
