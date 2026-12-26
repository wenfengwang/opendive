import json

import pytest
from osworld import near


def form(formula):
    return next(near.forms(formula))


@pytest.mark.parametrize("one, other", [
    ("=C2*D2/E2", "=H9/L9*K9"),
    ("=A1+B1+C1", "=SUM(D4:F4)"),
    ("=A1+B1+C1+D1", "=SUM(D4:F4)"),
    ("=B2-A2-C2", "=G7-(E7+F7)"),
    ("=PRODUCT(A2,B2)", "=B5*A5"),
    ('=A2&" "&B2', '=CONCATENATE(C7,", ",D7)'),
    ("=XLOOKUP(A2,F2:F9,G2:G9)*C2", "=C5*VLOOKUP(B5,$F$2:$H$9,3,FALSE)"),
    ("=IF(B2>=60%;\"pass\";\"\")", "=IF(C9>5,\"\",\"no\")"),
    ("=SUM(Prices.B2:Prices.B9)", "=SUM('My prices'!C1:C40)"),
])
def test_formulas_are_the_same_if_they_differ_only_in_cells_numbers_texts_and_order(one, other):
    assert form(one) == form(other)


@pytest.mark.parametrize("one, other", [
    ("=A2*B2", "=A2/B2"),
    ("=SUM(A1:A9)", "=SUM(A1:F1)"),
    ("=SUM(A1:A9)", "=SUM(A$1:A9)"),
    ("=SUM(A1:A9)", "=AVERAGE(A1:A9)"),
    ("=A2-B2", "=A2+B2"),
    ("=A2&B2", "=A2+B2"),
])
def test_formulas_that_calculate_something_else_are_not_the_same(one, other):
    assert form(one) != form(other)


def test_what_only_changes_how_a_result_looks_is_taken_off():
    assert form("=A2/B2") in [*near.forms('=IFERROR(ROUND(C7/D7,2),"")')]


TESTS = {
    "texts": [
        {"id": "calc-plums", "app": "libreoffice_calc", "text": "Tell me how many plums each cake needs."},
        {"id": "writer-frame", "app": "libreoffice_writer", "text": "Draw a wavy frame around the plum recipe."},
    ],
    "formulas": {"calc-plums": ["=SUM(B2:B9)*(1-F2)"]},
    "kinds": [["scalc", "Wavy", "en"]],
}


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    monkeypatch.setattr(near.make, "notes", lambda task: "\n".join(f"- {change['note']}" for change in task["changes"]))
    monkeypatch.setattr(near.overlap, "by_meaning", lambda ours, theirs: [(0.9, 1) if "wavy" in note else (0.1, 0) for note in ours])


def task(id, request, *changes, app="scalc", contents="a"):
    return {"id": id, "lang": "en", "app": app, "contents": contents, "request": request, "changes": list(changes)}


def formula(text):
    return {"function": "formula", "value": {"formula": text}, "note": "a new column"}


def why(*tasks, others=()):
    return near.reasons([*tasks], TESTS, [*others])


@pytest.mark.parametrize("text, goes", [("=1-C4", True), ("=SUM(H1:H4)", False), ("=SUM(H1:H4)*(1-C4)", True), ("=SUM(H1:H4)*C4", False), ("=MAX(H1:H4)", False), ("={1,2}", True)])
def test_a_task_goes_if_it_calculates_a_part_of_a_test_and_a_sum_alone_does_not_count(text, goes):
    assert bool(why(task("a", "Work this out.", formula(text)))["a"]) == goes


def test_words_count_only_against_tests_about_the_same_program():
    request = "Say how many plums each of these needs."
    assert why(task("a", request))["a"] and not why(task("a", request, app="swriter"))["a"]


def test_what_many_requests_have_in_common_is_taken_out_first():
    request = "Tell me how many plums there are."
    others = [task(what, f"Tell me how many {what} there are.", contents=what) for what in ("books", "boxes", "pots", "cups", "maps")]
    assert why(task("a", request))["a"] and not why(task("a", request), others=others)["a"]


def test_in_chinese_two_characters_that_stand_together_count_as_a_word():
    assert near.own_words("在右边加一列，写 VAT 税额", {tuple("右边加一")}) == {"列写", "vat", "税额"}


def test_a_part_of_a_long_request_counts_on_its_own():
    assert near.clauses("Make the first row bold, then tell me how many plums it needs.") == [
        "Make the first row bold", "then tell me how many plums it needs.", "Make the first row bold, then tell me how many plums it needs."
    ]
    assert near.clauses("Tell me how many plums it needs.") == []


def test_other_changes_go_by_their_description_or_their_kind():
    drawn = {"function": "Frame", "note": "a wavy line around the text"}
    bold = {"function": "Bold", "note": "the letters are bold"}
    found = why(task("a", "Do it.", drawn), task("b", "Do it.", bold), task("c", "Do it.", bold | {"function": "Wavy"}))
    assert found == {"a": ["note: writer-frame 0.90 0.24"], "b": [], "c": ["kind: Wavy"]}


def test_the_list_of_ids_says_nothing_about_the_tests(tmp_path, capsys):
    rows = [task("a", "Work this out.", formula("=1-C4")), task("b", "Work this out.", formula("=MAX(H1:H4)"))]
    (tmp_path / "tasks.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    (tmp_path / "tests.json").write_text(json.dumps(TESTS))
    near.write(tmp_path / "tasks.jsonl", tmp_path / "tests.json", [], tmp_path / "out")
    assert (tmp_path / "out" / "drop.txt").read_text() == "a\n"
    assert json.loads((tmp_path / "out" / "why.jsonl").read_text()) == {"id": "a", "why": ["formula: calc-plums"]}
    assert capsys.readouterr().out == "1 of 2 tasks are too close to a test. By reason, some for several: {'formula': 1}\n"
