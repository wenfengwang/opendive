import json
import random
import wave
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from public_data import midway
from public_data.sessions import save_rows
from sd_server.native.format import Click, Codec, Reply, Result, Settings, Status, TypeText
from sd_server.native.session_file import Session, Source, StoredUnit, check, read, write
from test_native_format import ByteTokenizer

DONE, STOP = Result("succeeded"), Status("interrupt")
SENTENCES = {
    "stop": {"kind": "stop", "text": "Wait, stop it.", "clear": "Wait, stop"}, "go on": {"kind": "go on", "text": "Now go on."}, "muse": {"kind": "muse", "text": "What was it?"},
    "talk": {"kind": "talk", "text": "Lunch is ready."}, "word": {"kind": "word", "text": "The bus stopped."},
}


@pytest.fixture
def codec():
    return Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100))


def heard(text):
    return [{"t": 0.2 + 0.3 * at, "end": 0.45 + 0.3 * at, "text": word.strip(".,?"), "role": "request"} for at, word in enumerate(text.split())]


def recorded(name="a", actions=12, request="Open the picture and make it blue."):
    """One action after the other, each with its result in the next unit and a new screen in every second one."""
    units, words = [StoredUnit(screen="screens/0.webp"), StoredUnit()], heard(request)
    units += [StoredUnit()] * int(words[-1]["end"] + 1)
    first = len(units) - 1
    units[-1] = StoredUnit(reply=Reply("", Click((0, 0))))
    for number in range(1, actions + 1):
        action = Status("finish") if number == actions else TypeText("a") if number == 3 else Click((number, number))
        units.append(StoredUnit(result=DONE))
        units.append(StoredUnit(screen=f"screens/{number}.webp" if number % 2 else None, reply=Reply("", action)))
    said = [{key: round(value + first - 1 - words[-1]["end"] + 1.5, 3) if key != "text" else value for key, value in word.items() if key != "role"} for word in words]
    info = {"language": "en", "request": request, "words": said, "positions": 5000}
    return Session(name, "train", (Source("Screens", "1", "MIT"),), f"audio/{name}.wav", tuple(units), info)


def order(kind, *parts):
    return {"id": "a", "kind": kind, "said": [{"clip": f"a-{at}", **SENTENCES[part]} for at, part in enumerate(parts)]}


def changed(plan, seed, session=None):
    session = session or recorded()
    clips = {part["clip"]: heard(part["text"]) for part in plan["said"]}
    over = session.info["words"][-1]["end"] + 0.25
    return midway.interrupted(session, plan, clips, over, random.Random(seed))


def acts(units):
    return [(number, unit.reply.action) for number, unit in enumerate(units) if unit.reply.action]


def shown(units):
    return [unit.screen for unit in units if unit.screen]


def wanted(session=None):
    return [action for _, action in acts((session or recorded()).units)]


def with_more(session):
    """The session with a picture that is not ready, an action that is not learned, a note, and other pictures after the end."""
    units, at = list(session.units), acts(session.units)[4][0]
    units[at] = replace(units[at], learn=False, info={"step": 4})
    units[at - 1 : at - 1] = [StoredUnit(result=DONE), StoredUnit(screen="screens/1-early.webp"), StoredUnit()]
    units[at + 2] = replace(units[at + 2], result=None)
    return replace(session, units=(*units, StoredUnit(), StoredUnit(screen="screens/other.webp"), StoredUnit()))


@pytest.mark.parametrize("change", [lambda session: session, with_more])
def test_the_steps_of_a_session_make_the_same_session_again(change):
    session = change(recorded())
    units, end = midway.laid_out(midway.steps_of(session), acts(session.units)[0][0])
    units[0]["screen"] = session.units[0].screen
    assert tuple(StoredUnit(**units.get(number, {})) for number in range(end + 1)) == session.units


@pytest.mark.parametrize("parts", [("stop",), ("stop", "muse")])
def test_after_stop_nothing_new_is_done(parts):
    opened = 0
    for seed in range(300):
        units, starts, note = changed(order("stop", *parts), seed)
        said, stops = note["said"][0], note["stops"]
        assert stops == int(said["clear"]) and 0.1 <= said["clear"] % 1 <= 0.85 and said["starts"] < said["clear"] < said["ends"]
        done = acts(units)
        assert [action for number, action in done if number >= stops] == [STOP] * note["open"] and [action for number, action in done if number < stops] == wanted()[: len(done) - note["open"]]
        assert all(unit.learn or int(said["starts"]) <= number < stops and unit.reply.action for number, unit in enumerate(units))
        assert all(unit.learn for number, unit in enumerate(units) if number not in range(int(said["starts"]), stops) or not unit.reply.action)
        assert len(units) > note["said"][-1]["ends"] + 2 and len(done) - note["open"] <= len(wanted()) - 3
        opened += note["open"]
    assert 60 < opened < 200


@pytest.mark.parametrize("parts", [("stop", "go on"), ("stop", "muse", "go on")])
def test_later_the_work_goes_on_where_it_stopped(parts):
    waits, skipped = [], 0
    for seed in range(300):
        units, starts, note = changed(order("go on", *parts), seed)
        done, stops, goes = acts(units), note["stops"], note["goes on"]
        assert goes == int(note["said"][-1]["ends"]) and [number for number, _ in done if stops < number <= goes] == [goes] and done[-1] == (len(units) - 1, Status("finish"))
        actions = [action for _, action in done if action != STOP]
        if note["skipped"]:
            again = [number for number, _ in done if number < stops]
            assert units[goes].reply == units[again[-1]].reply and Result("skipped", "cancelled") in [unit.result for unit in units[stops:goes]]
            actions.pop(len(again))
            skipped += 1
        assert actions == wanted() and shown(units) == shown(recorded().units)
        waits.append(note["said"][-1]["starts"] - note["said"][0]["ends"])
    assert min(waits) < 4 and max(waits) > 11 and 20 < skipped < 100


@pytest.mark.parametrize("kind", ["talk", "word"])
def test_talk_changes_nothing(kind):
    for seed in range(100):
        units, starts, note = changed(order(kind, kind), seed)
        assert [action for _, action in acts(units)] == wanted() and all(unit.learn for unit in units) and "stops" not in note
        assert shown(units) == shown(recorded().units)


@pytest.mark.parametrize("parts", [("stop",), ("stop", "go on")])
def test_the_user_can_do_the_next_steps_by_hand(parts):
    alone = []
    for seed in range(300):
        asked = order(parts[-1], *parts)
        asked["said"][0] |= {"text": "Stop it now.", "clear": "Stop it"}
        units, _, note = changed(asked, seed)
        done = sum(number < note["stops"] for number, _ in acts(units)) - note["skipped"]
        by_hand = note["by hand"]
        screens = shown(recorded().units[: acts(recorded().units)[done + len(by_hand)][0] + 1])
        if "goes on" in note:
            assert [action for number, action in acts(units) if number > note["stops"]] == wanted()[done + len(by_hand) :] and shown(units) == shown(recorded().units)
            assert shown(units[: note["goes on"] + 1]) == screens
        else:
            assert not [number for number, _ in acts(units) if number > note["stops"]] and shown(units) == screens and shown(units[-2:]) == []
        assert all(number > note["stops"] for number in by_hand) and (not by_hand or by_hand[-1] <= note.get("goes on", len(units)))
        alone.append(len(by_hand))
    assert 180 < sum(map(bool, alone)) < 240 and set(alone) == {0, 1, 2, 3}


@pytest.mark.parametrize("kind, parts", [("go on", ("stop", "muse", "go on")), ("talk", ("talk",))])
def test_what_lies_between_two_actions_stays(kind, parts):
    session = with_more(recorded())
    for seed in range(100):
        units, _, note = changed(order(kind, *parts), seed, session)
        actions = [action for _, action in acts(units) if action != STOP]
        if not note.get("skipped"):
            assert actions == wanted(session) and [unit.reply.action for unit in units if unit.info] == [wanted(session)[4]]
            assert shown(units) == shown(session.units) and not next(unit for unit in units if unit.info).learn


def test_a_screen_can_still_come_after_stop():
    late = [
        any(unit.screen for unit in units[note["stops"] + 1 :])
        for units, _, note in (changed(order("stop", "stop"), seed) for seed in range(300))
    ]
    assert 30 < sum(late) < 200


def test_all_kinds_begin_at_the_same_moments():
    begins = {kind: np.sort([changed(order(kind, *parts), seed)[2]["said"][0]["starts"] for seed in range(1500)]) for kind, *parts in (("stop", "stop"), ("talk", "talk"), ("go on", "stop", "go on"))}
    assert np.abs(begins["stop"] - begins["go on"]).max() < 3 and np.abs(begins["stop"] - begins["talk"]).mean() < 1


def test_a_session_without_room_for_the_sentence_is_left_out():
    assert changed(order("stop", "stop"), 0, recorded(actions=2)) is None


def test_which_sessions_are_used():
    assert midway.suits(recorded()) and midway.suits(with_more(recorded())) and not midway.suits(recorded(actions=5))
    assert not midway.suits(replace(recorded(), units=recorded().units + recorded().units))
    for request in ("Put the shoes into the cart.", "Turn on dark mode.", "Delete the third row.", "Sign up for the letter.", "打开通知开关", "把第三行删掉", "按日期排序"):
        assert not midway.suits(recorded(request=request)), request


def test_the_start_of_a_sentence_ends_with_a_whole_word():
    assert midway.beginnings("Don't, wait a sec.") == ["Don't", "Don't, wait", "Don't, wait a", "Don't, wait a sec"]
    assert midway.beginnings("先别动，OK吗？") == ["先", "先别", "先别动", "先别动，OK", "先别动，OK吗"]
    words = heard("Wait, stop it.")
    assert midway.end_of(words, "Wait") == words[0]["end"] and midway.end_of(words, "Wait, stop") == words[1]["end"] and midway.end_of(words, "Wait, stop it.") == words[2]["end"]


class Model:
    """Takes everything with "stop" in it for an order to stop, once the word is complete."""

    def __init__(self):
        self.asked = []

    def __call__(self, url, images, text, shape, temperature=0.0, count=1, tokens=200, reason=0, priority=0):
        self.asked.append(text)
        if "sentences" in shape["required"]:
            return [{"sentences": ["Hey, stop it", "Hey, stop it!", "Nice weather", "The bus will stop here", "Go 5"]}]
        if "answer" in shape["required"]:
            return [{"answer": "line" in text}] * count
        remark = next(line for line in text.splitlines() if line.startswith("Now this person"))
        return [{"does": "stop" if "stop" in remark and "watch" not in remark else "go on", "odd": "weather" in remark}] * count


def test_sentences_are_sorted_without_saying_what_they_are_for(monkeypatch, tmp_path):
    model = Model()
    monkeypatch.setattr(midway.open_model, "ask", model)
    counts = midway.remarks(tmp_path / "said.jsonl", "http://model", {"stop": 1}, 0, 2, 0)
    rows = [json.loads(line) for line in open(tmp_path / "said.jsonl")]
    assert [(row["text"], row["fault"]) for row in rows if row["lang"] == "en"] == [
        ("Hey, stop it", None), ("Nice weather", "go on"), ("The bus will stop here", None), ("Go 5", "can't be spoken")]
    assert [row["clear"] for row in rows if not row["fault"] and row["lang"] == "en"] == ["Hey, stop", "The bus will stop"]
    assert counts["en stop: good"] == 2


@pytest.mark.parametrize("kind, text, want", [
    ("talk", "The bus is here", {"fault": None}), ("talk", "Nice weather", {"fault": "odd"}), ("talk", "Hold the line", {"fault": "could mean something else"}),
    ("word", "The bus is here", {"fault": "no such word in it"}), ("word", "We stop here", {"fault": "stop"}), ("word", "Hey stop watch", {"fault": None, "sounds": "Hey stop", "settles": "Hey stop watch"}),
])
def test_talk_must_not_sound_like_an_order(monkeypatch, kind, text, want):
    monkeypatch.setattr(midway.open_model, "ask", Model())
    assert midway.judged(midway.Judge("http://model", 0), {"lang": "en", "kind": kind, "text": text}) == {"lang": "en", "kind": kind, "text": text} | want


@pytest.mark.parametrize("kind, text, fault", [
    ("rest", "Hey, stop, that's all", None), ("rest", "Hey, stop", "could mean something else"), ("stop", "Hey, stop", None), ("stop", "Hey, stop, that's all", "could mean something else"),
])
def test_only_who_says_so_leaves_the_rest(monkeypatch, kind, text, fault):
    model = Model()

    def ask(url, images, question, *more, **other):
        return [{"answer": "that's all" in question}] * midway.VERDICTS if midway.LEAVES_THE_REST in question else model(url, images, question, *more, **other)

    monkeypatch.setattr(midway.open_model, "ask", ask)
    assert midway.judged(midway.Judge("http://model", 0), {"lang": "en", "kind": kind, "text": text})["fault"] == fault


@pytest.mark.parametrize("lang, word", [("en", '"stop"'), ("zh", "“停”")])
@pytest.mark.parametrize("kind, named, least, most", [("stop", True, 200, 200), ("stop", False, 20, 70), ("rest", False, 200, 200), ("shout", False, 1, 40)])
def test_how_many_questions_demand_the_word(lang, word, kind, named, least, most):
    questions = midway.orders(kind, lang, random.Random(1), named)
    assert least <= sum(word in next(questions) for _ in range(200)) <= most


def test_no_unit_ends_while_talk_sounds_like_an_order():
    plan = order("word", "word")
    plan["said"][0] |= {"text": "Stop signs are everywhere.", "sounds": "Stop", "settles": "Stop signs"}
    for seed in range(100):
        starts = changed(plan, seed)[1][0][1]
        assert int(starts + 0.45) == int(starts + 0.75)
    plan["said"][0] |= {"settles": "Stop signs are everywhere."}
    assert changed(plan, 0) is None or int(changed(plan, 0)[1][0][1] + 0.45) == int(changed(plan, 0)[1][0][1] + 1.35)


@pytest.fixture
def folder(tmp_path):
    """Forty sessions, their requests, and a sentence of every kind in several lengths."""
    old = tmp_path / "old"
    (old / "screens").mkdir(parents=True)
    for number in range(12):
        Image.new("RGB", (64, 36), (number * 20, 0, 0)).save(old / "screens" / f"{number}.webp", lossless=True)
    sessions = [recorded(f"s{number}") for number in range(40)]
    write(old / "old.jsonl", sessions)
    speech = {"noise": None, "distance": None, "seed": 7, "voice": "libritts-103", "lang": "en", "seconds": 3.0, "sources": [{"name": "Voices", "version": "1", "license": "MIT"}]}
    sounds(tmp_path / "speech", [{"id": session.id, "words": heard(session.info["request"]), **speech} for session in sessions])
    texts = {kind: [" ".join(["word"] * (1 + number % 6) + [f"{kind.replace(' ', '')}{'abcdefghijklmnopqrst'[number]}"]) for number in range(20)] for kind in midway.FITTING}
    save_rows(tmp_path / "said.jsonl", [{"lang": "en", "kind": kind, "text": text, "fault": None} | ({"clear": text} if kind == "stop" else {}) for kind, some in texts.items() for text in some])
    return tmp_path, speech


def sounds(folder, rows):
    (folder / "clips").mkdir(parents=True)
    save_rows(folder / "clips.jsonl", rows)
    for row in rows:
        with wave.open(str(folder / "clips" / f"{row['id']}.wav"), "wb") as file:
            file.setparams((1, 2, 16000, 0, "NONE", ""))
            file.writeframes(np.full(round(row["seconds"] * 16000), 9000, "<i2").tobytes())


def test_from_the_plan_to_the_sessions(folder, codec, monkeypatch):
    out, speech = folder
    counts = midway.plan(out / "old/old.jsonl", [out / "speech"], out / "said.jsonl", out / "plan.jsonl", out / "lines.jsonl", 60, 1)
    plan, lines = ([json.loads(line) for line in open(out / f"{name}.jsonl")] for name in ("plan", "lines"))
    assert counts["sessions"] == len(plan) == 30 and sorted(row["kind"] for row in plan) == ["go on"] * 6 + ["stop"] * 6 + ["talk"] * 12 + ["word"] * 6
    assert {(row["voice"], row["seed"]) for row in lines} == {("libritts-103", 7)} and len({row["id"] for row in lines}) == len(lines)
    lengths = {kind: [len(row["said"][0]["text"].split()) for row in plan if row["kind"] in kinds] for kind, kinds in {"stops": ("stop", "go on"), "talks": ("talk", "word")}.items()}
    assert abs(np.mean(lengths["stops"]) - np.mean(lengths["talks"])) < 1.2

    sounds(out / "new", [{**speech, "id": row["id"], "words": heard(row["text"]), "seconds": 0.3 * len(row["text"].split()) + 0.5} for row in lines[:-1]])
    (out / "made").mkdir()
    (out / "made/screens").symlink_to(out / "old/screens")
    counts = midway.write(out / "old/old.jsonl", [out / "speech"], out / "plan.jsonl", [out / "new"], out / "made", "list", codec, 1, 2)
    made = list(read(out / "made/list.jsonl"))
    assert counts["sessions"] == len(made) == 29 and counts["left out: a sentence was not spoken"] == 1
    assert check([out / "made/list.jsonl"], codec) == []
    for session in made:
        with wave.open(str(out / "made" / session.audio), "rb") as file:
            sound = np.abs(np.frombuffer(file.readframes(file.getnframes()), "<i2").astype(int))
        assert len(sound) == 16000 * len(session.units) and sound.reshape(len(session.units), -1).max(axis=1).min() > 0
        for part in session.info["midway"]["said"]:
            assert sound[round(part["starts"] * 16000) + 100 : round(part["ends"] * 16000) - 100].min() == 9000
        assert session.info["words"][len(recorded().info["words"])]["t"] == session.info["midway"]["said"][0]["starts"]
        asks = session.info["requests"]
        assert asks[0]["starts"] == session.info["words"][0]["t"] and len(asks) == 1 + (session.info["midway"]["kind"] == "go on")
        assert all(session.units[int(ask["ends"])].reply.action for ask in asks)
