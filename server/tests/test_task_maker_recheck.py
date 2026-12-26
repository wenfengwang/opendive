import json

import pytest
from test_task_maker import world  # noqa: F401
from test_task_maker_asks import rows

from task_maker import recheck  # noqa: E402
from task_maker.asks import WHICH  # noqa: E402
from task_maker.recheck import QUESTIONS, facts, objections  # noqa: E402


def dialogues(w) -> list[dict]:
    """A finished dialogue about everything that can be left open here, and the same requests with nothing left open."""
    out = []
    for row in rows(w):
        line, asks = row["lines"][0], row["asks"]
        out.append(row | {"request": "R", "done": "D", "lines": [line | {"text": "A"}], "asks": asks | {"question": "Q"}})
        out.append({k: v for k, v in row.items() if k not in ("asks", "lines")} | {"id": f"{row['id']}-whole", "request": "R", "done": "D", "changes": line["changes"]})
    return out


class Answers:
    """Finds nothing wrong, or gives this answer to one of the questions."""

    def __init__(self, name="", **said):
        self.name, self.said, self.asked = name, said, []

    def ask(self, system, prompt, schema, **_):
        fields = schema["properties"]
        name = next((name for name, question in QUESTIONS.items() if [*question["fields"]] == [*fields] and [*question["fields"].values()][-1].keys() == {*fields[[*fields][-1]]["enum"]}), "confirm")
        self.asked.append(name)
        good = {k: v["enum"][0] if "enum" in v else [{"words": "D", "really": "D", "called": "right"}] if v["type"] == "array" else "w" for k, v in fields.items()}
        return good | (self.said if name == self.name else {})


def test_the_models_are_told_what_was_done_and_all_that_fits(world):
    for row in dialogues(world):
        known, changes = facts(world, row), (row["lines"][0] if "asks" in row else row)["changes"]
        assert known["changes"].count("\n- ") == len(changes) - 1
        assert "None" not in known["changes"] + known["fits"]
        if "asks" in row and row["asks"]["what"] in WHICH and row["asks"]["apart"]:
            other = [world.mails[c["args"]["mails"][0]]["subject"] for c in row["asks"]["others"] if "mails" in c["args"]] + [world.events[c["args"]["event"]]["title"] for c in row["asks"]["others"] if "event" in c["args"]]
            assert all(name in known["fits"] for name in other)


def test_everything_that_can_be_wrong_has_an_objection(world):
    known = facts(world, next(row for row in dialogues(world) if "asks" in row))
    for name, question in QUESTIONS.items():
        first = {k: "w" if isinstance(v, int) else [] if isinstance(v, list) else next(iter(v)) for k, v in question["fields"].items()}
        assert not objections(question["fields"], first, known)
        for field, values in question["fields"].items():
            if isinstance(values, dict):
                assert not values[first[field]] and all(objections(question["fields"], first | {field: value}, known) for value in [*values][1:]), (name, field)
    thing = {"words": "the plan", "really": "a mail", "called": "wrong"}
    assert ["the plan" in x and "a mail" in x for x in objections({"things": QUESTIONS["closing"]["fields"]["things"]}, {"things": [thing, thing | {"called": "right"}]}, known)] == [True]


def test_a_dialogue_is_dropped_once_both_models_agree(world, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(recheck, "contents", lambda folder: world)
    tasks, out = tmp_path / "tasks.jsonl", tmp_path / "kept.jsonl"
    made = dialogues(world)[:6]
    tasks.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in made), encoding="utf-8")
    read = lambda path: [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    writer, reader = Answers("deed", verdict="not all", wanted="more"), Answers()
    recheck.recheck(tasks, tmp_path, out, writer, reader, 4)
    dropped = read(out.with_suffix(".dropped.jsonl"))
    assert not read(out) and [row["id"] for row in dropped] == [row["id"] for row in made]
    assert all(why.startswith("deed: ") and "more" in why for row in dropped for why in row["wrong"])
    assert sorted(reader.asked) == ["confirm"] * len(made) + ["deed"] * len(made)
    assert "deed 6" in capsys.readouterr().out

    recheck.recheck(tasks, tmp_path, out, writer, Answers("confirm", verdict="fussy"), 4)
    assert read(out) == made and not read(out.with_suffix(".dropped.jsonl"))

    # Nobody has to tell the other model what is wrong if it finds something itself.
    reader = Answers("deed", verdict="other thing")
    recheck.recheck(tasks, tmp_path, out, writer, reader, 4)
    assert not read(out) and reader.asked == ["deed"] * len(made)


@pytest.mark.parametrize("sort", ["asks", "whole"])
def test_a_dialogue_gets_only_the_questions_that_are_about_it(world, sort):
    for row in dialogues(world):
        if ("asks" in row) != (sort == "asks"):
            continue
        writer = Answers()
        assert not recheck.wrong(world, row, writer, None)
        changes = (row["lines"][0] if "asks" in row else row)["changes"]
        assert ("number" in writer.asked) == any(c["op"] == "cell" for c in changes)
        assert ("one" in writer.asked, "settled" in writer.asked, "closing" in writer.asked) == (sort == "whole", sort == "asks", True)
