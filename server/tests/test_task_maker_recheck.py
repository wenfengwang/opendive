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


def missing(w) -> list[dict]:
    """A mail that isn't there, with nothing after it and with another request, and something that the settings can't do."""
    asks = {"what": "cannot", "names": "", "apart": [], "places": [], "others": [], "broken off": False, "question": "Q"}
    gone = {"id": "a", "contents": w.name, "request": "R", "changes": [], "lines": [], "looks": {"places": [["mail.folder", "archive"]]}, "asks": asks}
    line = {"kind": "ask", "text": "A", "when": {}, "changes": [{"op": "mail_move", "args": {"mails": [next(iter(w.mails))], "to": "trash"}, "route": ""}]}
    return [gone, gone | {"id": "b", "lines": [line], "done": "D"}, gone | {"id": "c", "function": "The lid closes by itself.", "looks": {"places": [["settings.search", "lid"]]}}]


class Answers:
    """Finds nothing wrong, or gives this answer to one of the questions."""

    def __init__(self, name="", **said):
        self.name, self.said, self.asked, self.told = name, said, [], []

    def ask(self, system, prompt, schema, **_):
        fields = schema["properties"]
        name = next((name for name, question in QUESTIONS.items() if [*question["fields"]] == [*fields] and [*question["fields"].values()][-1].keys() == {*fields[[*fields][-1]]["enum"]}), "confirm")
        self.asked.append(name)
        self.told.append(prompt)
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


@pytest.mark.parametrize("number, asked", [(0, ["missing", "natural"]), (1, ["closing", "deed", "missing", "natural"]), (2, ["function", "missing", "natural"])])
def test_what_is_said_about_a_missing_thing_is_judged_by_what_there_is_of_the_dialogue(world, number, asked):
    row, writer = missing(world)[number], Answers()
    assert not recheck.wrong(world, row, writer, None) and sorted(writer.asked) == asked
    told = dict(zip(writer.asked, writer.told))
    assert "It has looked here: " in told["missing"] and ("The person goes on" in told["natural"]) == ("deed" in told)
    assert "deed" not in told or "now that they have said" in told["deed"]
    assert "function" not in told or "The lid closes by itself." in told["function"]


def test_a_dialogue_may_end_without_a_sentence(world):
    row = {k: v for k, v in dialogues(world)[0].items() if k != "done"}
    writer = Answers("deed", verdict="not all", wanted="more")
    reader = Answers()
    assert recheck.wrong(world, row, writer, reader) and "closing" not in writer.asked
    assert "At the end it says" not in reader.told[reader.asked.index("confirm")]


def test_a_dialogue_goes_on_without_its_last_sentence_if_only_that_is_wrong(world, tmp_path, monkeypatch):
    found = {"a": [], "b": ["closing: it was the other one"], "c": ["closing: it was the other one", "deed: nobody wanted that"]}
    monkeypatch.setattr(recheck, "wrong", lambda w, row, *_: found[row["id"]])
    tasks, out = tmp_path / "tasks.jsonl", tmp_path / "kept.jsonl"
    tasks.write_text("".join(json.dumps({"id": i, "contents": world.name, "done": "D"}) + "\n" for i in found))
    recheck.recheck(tasks, world.folder.parent, out, None, None, 2)
    kept, dropped = ([json.loads(line) for line in path.read_text().splitlines()] for path in (out, out.with_suffix(".dropped.jsonl")))
    assert [(row["id"], row.get("done"), row.get("wrong")) for row in kept] == [("a", "D", None), ("b", None, found["b"])]
    assert [(row["id"], row["done"], row["wrong"]) for row in dropped] == [("c", "D", found["c"])]


def test_the_models_are_told_what_a_photo_shows_and_where_a_thing_went(world):
    photo, saved = next(iter(world.photos)), next(iter(world.products))
    told = lambda op, **args: recheck.told(world, {"op": op, "args": args, "route": ""})
    scene = recheck.SCENES[world.photos[photo]["scene"]][0]
    assert scene in told("photo_open", photo=photo) and scene in told("photo_album", photo=photo, album=next(iter(world.albums)))
    assert "did not go into the cart" in told("saved_for_later", product=saved, to="gone") and "to the shopping cart" in told("saved_for_later", product=saved, to="cart")
