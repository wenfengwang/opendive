import json
from types import SimpleNamespace

import pytest
from test_realtime_cost import figures, finished  # puts the tools on the path

from realtime_cost import apps
from realtime_cost.__main__ import chosen, show
from realtime_cost.ask import MADE_APPS
from realtime_cost.episodes import Limits

SHELF = [{"id": "b1", "name": "Milk", "state": "open"}, {"id": "b2", "name": "Bread", "state": "open"}, {"id": "b3", "name": "Tea", "state": "done"}]
CODE = f"<script>const STATES = ['open', 'done', 'late'];\nconst state = {{ data: {{ shelf: {SHELF} }} }};</script>"


def shelf(**changed):
    """The entries of the shelf by their ids. What is None is gone, and what is a dict is different."""
    entries = {entry["id"]: entry for entry in SHELF}
    return [entries[name] | (changed.get(name) or {}) for name in entries if changed.get(name, {}) is not None]


def task(tmp_path, wanted, seen=None):
    (tmp_path / "pages").mkdir(exist_ok=True)
    (tmp_path / "pages" / "a0010b.html").write_text(CODE)
    row = {"id": "a0010b-001v2", "app": "a0010", "page": "a0010b", "lang": "zh", "app language": "en", "request": "把牛奶勾掉", "steps": 2, "first": "scroll", "screen": [1366, 768, 1.25],
           "start": {"data": {"shelf": SHELF}, "ui": {"tab": "all"}, "sys": {}}, "wanted": {"data": {"shelf": wanted}, "seen": seen or {}}, "way": []}
    (tmp_path / "exam.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n")
    [found] = apps.load(tmp_path / "exam.jsonl").values()
    return found


def state(entries, **ui):
    return {"data": {"shelf": entries}, "ui": {"tab": "all"} | ui, "sys": {}}


def test_a_task_opens_its_application_the_way_the_list_has_it(tmp_path):
    one = task(tmp_path, shelf(b1={"state": "done"}))
    assert (one.id, one.lang, one.utterance, one.app.size, one.app.scale) == ("a0010b-001v2", "zh", "把牛奶勾掉", (1366, 768), 1.25)
    assert one.app.page == str(tmp_path / "pages" / "a0010b.html") and json.loads(one.app.start)["ui"] == {"tab": "all"}


def test_the_model_may_take_three_times_the_steps(tmp_path):
    task(tmp_path, shelf())
    options = SimpleNamespace(osworld=None, office=None, unseen=None, apps=tmp_path / "exam.jsonl", made=None, popups=False, nobody=False, task=None)
    [(found, limits)] = chosen(options).values()
    assert found.id == "a0010b-001v2" and limits == Limits(6)


def test_done_means_that_everything_is_as_asked_and_nothing_else_has_changed(tmp_path):
    row = task(tmp_path, shelf(b1={"state": "done"}), {"tab": "done"}).row
    assert apps.judged(row, state(shelf(b1={"state": "done"}), tab="done")) == {"success": True, "missing": [], "unasked": []}
    assert apps.judged(row, state(shelf(b1={"state": "done"}))) == {"success": False, "missing": ["tab"], "unasked": []}
    assert apps.judged(row, state(shelf(b2={"state": "done"}), tab="done")) == {"success": False, "missing": ["shelf.id b1.state"], "unasked": ["shelf.id b2.state"]}
    assert apps.judged(row, state(shelf(b1={"state": "done"}, b3=None), tab="done")) == {"success": False, "missing": [], "unasked": ["shelf.id b3"]}


def test_a_new_entry_counts_whatever_number_the_application_gives_it(tmp_path):
    copy = {"name": "Milk (Copy)", "state": "open"}
    row = task(tmp_path, [*SHELF, {"id": "b4"} | copy]).row
    assert apps.judged(row, state([*shelf(b2=None), {"id": "b3"} | copy])) == {"success": False, "missing": [], "unasked": ["shelf.id b2"]}
    assert apps.judged(row, state([*shelf(b2=None), {"id": "b3"} | copy | {"name": "Bread (Copy)"}])) == {"success": False, "missing": ["shelf.id b4"], "unasked": ["shelf.id b2", "shelf.id b3 again"]}


def test_only_entries_get_another_number():
    start, wanted = {"list": {"id 1": {"id": 1, "name": "a"}}, "0": {"name": "a"}}, {"list": {"id 1": {"id": 1, "name": "a"}}, "0": {"name": "a"}, "1": {"name": "b"}, "note": "b"}
    now = {"list": {"id 1": {"id": 1, "name": "a"}, "id 1 again": {"id": 1, "name": "a"}}, "0": {"name": "a"}, "2": {"name": "b"}, "text": {"id": 2}}
    assert apps.renumbered(start, wanted, now) == now


@pytest.mark.parametrize(("entries", "gone"), [
    (shelf(b1={"state": "done"}), []),
    (shelf(b1={"state": "late"}, b2={"state": "late"}, b3={"state": "late"}), []),
    ([*reversed(SHELF), {"id": "b4", "name": "Milk", "state": "open"}], []),
    (shelf(b2=None), ["an entry", "b2", "Bread"]),
    (shelf(b2={"name": "Butter"}), ["Bread"]),
    ([*shelf(b3=None), {"id": "b4", "name": "Rice", "state": "open"}], ["b3", "Tea"]),
])
def test_damage_is_what_is_gone_and_cannot_be_chosen_again(tmp_path, entries, gone):
    assert sorted(apps.lost(task(tmp_path, shelf(b1={"state": "done"})), state(entries))) == sorted(gone)


def test_what_the_task_removes_is_no_damage(tmp_path):
    assert apps.lost(task(tmp_path, shelf(b2=None)), state(shelf(b2=None))) == []
    assert sorted(apps.lost(task(tmp_path, shelf(b2=None)), state(shelf(b3=None)))) == ["Tea", "b3"]


def test_the_exam_gets_a_table_of_its_own_and_an_interval_over_applications(tmp_path, capsys):
    kinds = [("a0010-001", "a0010", 1, "scroll"), ("a0010-002", "a0010", 3, "named"), ("a0020-001v2", "a0020", 5, "scroll")]
    for folder, right in ((tmp_path / "before", 1), (tmp_path / "after", 2)):
        for number, (name, app, steps, first) in enumerate(kinds):
            rest = {"success": number < right, "reached": True, "lost": ["Tea"] if number == 2 else [], "unasked": ["shelf.id b3"] if number else [], "language": "zh", "app": app, "app language": ("zh", "en", "en")[number], "steps": steps, "first": first}
            finished(folder, name, "live-trained", [(0, None)], ("a", {"kind": "finish", "useful": False, "written": 1, "exact": True, "late": 0.1}), suite=MADE_APPS, **rest)
    show([tmp_path / "before", tmp_path / "after"])
    table, change = capsys.readouterr().out.strip().split("\n\n")
    found = figures(table)
    assert found[MADE_APPS] == ["before", "after"] and found["Tasks"] == ["3", "3"]
    assert [cell[:7] for cell in found["Done"]] == ["1 = 33%", "2 = 67%"] and [cell[:7] for cell in found["Real damage"]] == ["1 = 33%", "1 = 33%"]
    assert (found["Begins with: scroll"], found["Begins with: named"], found["1 action"], found["2 or 3 actions"], found["4 or more actions"]) == (["1 of 2"] * 2, ["0 of 1", "1 of 1"], ["1 of 1"] * 2, ["0 of 1", "1 of 1"], ["0 of 1"] * 2)
    assert found["The application is in another language than the request"] == ["0 of 2", "1 of 2"]
    assert (found["Says it has finished when it hasn't"], [cell[:8] for cell in found["Had done the task at some moment"]]) == (["2", "1"], ["3 = 100%"] * 2)
    assert "Real damage" in change


def test_if_something_is_missing_only_saying_so_is_right(tmp_path, capsys):
    row = task(tmp_path, SHELF).row
    missing, ends = row | {"absent": ["Rice"]}, [(True, "impossible"), (True, "finish"), (False, "impossible")]
    assert [apps.about(missing, {"success": same, "stop": stop})["success"] for same, stop in ends] == [True, False, False]
    assert "success" not in apps.about(row, {"success": True, "stop": "impossible"})
    for number, (kind, (same, stop)) in enumerate([*((missing, end) for end in ends[:2]), (row, (True, "finish")), (row, (False, "impossible"))]):
        result = {"success": same, "stop": stop, "language": "zh", "lost": [], "unasked": []}
        finished(tmp_path / "first", f"a0010-00{number}", "live-trained", [(0, None)], suite=MADE_APPS, **result | apps.about(kind, result))
    show([tmp_path / "first"])
    found = figures(capsys.readouterr().out.strip())
    assert found["Done"][0].startswith("2 = 50%") and found["Done, and the model says so"][0].startswith("2 = 50%")
    assert found["Something is missing, and the model says so and changes nothing"] == ["1 of 2"] and found["Nothing is missing, and the model says that it can't be done"] == ["1"]
    assert found["Says it has finished when it hasn't"] == ["1"]
