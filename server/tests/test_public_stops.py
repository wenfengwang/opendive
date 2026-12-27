import math
import random
import wave
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from public_data import stops
from public_data.sessions import save_rows
from sd_server.native.format import Click, Codec, Reply, Result, Settings, Status, TypeText
from sd_server.native.session_file import SAMPLE_RATE, Session, Source, StoredUnit, check, read, write
from test_native_format import ByteTokenizer

DONE, INTERRUPT, FINISH = Result("succeeded"), Status("interrupt"), Status("finish")
SAID = {
    "stop": {"kind": "stop", "text": "Stop."}, "long": {"kind": "stop", "text": "Now please stop it there.", "clear": "Now please stop"}, "go on": {"kind": "go on", "text": "Now go on."},
    "rest": {"kind": "rest", "text": "Stop, the rest can wait.", "clear": "Stop"}, "talk": {"kind": "talk", "text": "Who is there?"}, "remark": {"kind": "remark", "text": "Wait for me, Tom!", "sounds": "Wait", "settles": "Wait for me, Tom"},
}


def heard(text, first=0.2):
    return [{"t": round(first + 0.3 * at, 3), "end": round(first + 0.25 + 0.3 * at, 3), "text": word.strip(".,?!"), "role": "request"} for at, word in enumerate(text.split())]


def recorded(actions=10, request="Open the picture and make it blue."):
    """One action after the other, each with its result in the next unit and a new picture in every second one."""
    words = heard(request, 1.2)
    units = [StoredUnit(screen="screens/0.webp"), *[StoredUnit(learn=False)] * int(words[-1]["end"])]
    for number in range(actions):
        units.append(StoredUnit(reply=Reply("", TypeText("a") if number == 3 else Click((number, number))), info={"step": number}))
        units.append(StoredUnit(result=DONE))
        units.append(StoredUnit(screen=f"screens/{number + 1}.webp" if number % 2 else None))
    units += [StoredUnit(reply=Reply("", FINISH)), StoredUnit(), StoredUnit()]
    info = {"language": "en", "request": request, "words": [{key: word[key] for key in ("t", "end", "text")} for word in words]}
    return Session("a", "train", (Source("Screens", "1", "MIT"),), "audio/a.wav", tuple(units), info)


def tone(words, seconds, level, pitch=200):
    """A quiet room with a tone while each word is said."""
    sound = np.random.default_rng(1).normal(0, 33, round(seconds * SAMPLE_RATE))
    for word in words:
        first, last = round(word["t"] * SAMPLE_RATE), round(word["end"] * SAMPLE_RATE)
        sound[first:last] += level * np.sin(np.arange(last - first) * 2 * math.pi * pitch / SAMPLE_RATE)
    return sound


def clip(part, level=9000):
    words = heard(SAID[part]["text"])
    return stops.Clip({"words": words, "sources": [{"name": "Voices", "version": "1", "license": "MIT", "item": "p1"}]}, tone(words, words[-1]["end"] + 0.3, level).astype("<i2"))


def order(kind, *parts, **cut):
    return {"id": "a", "name": f"a-{kind}", "kind": kind, "cut": cut, "said": [SAID[part] | {"clip": part} for part in parts]}


def changed(plan, seed, session=None):
    make = stops.remarked if plan["kind"] == "remark" else stops.stopped
    return make(session or recorded(), plan, {part["clip"]: clip(part["clip"]) for part in plan["said"]}, random.Random(seed))


def acts(units):
    return [(number, unit.reply.action) for number, unit in enumerate(units) if unit.reply.action]


def shown(units):
    return [unit.screen for unit in units if unit.screen]


def wanted():
    return [action for _, action in acts(recorded().units)]


CUTS = [{"after": 1}, {"after": 4}, {"after": 8}, {"after": 4, "late": 1}, {"after": 5, "late": 2}, {"after": 5, "late": 1, "undone": True}, {"after": 8, "late": 2, "undone": True}]


def test_the_user_can_say_stop_after_every_step_but_the_last_one():
    assert stops.moments(recorded()) == [*range(9)]
    assert stops.moments(recorded(request="Open the picture and make it blue, and then send it to all of my friends, please.")) == [*range(9)]


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("first", ["stop", "long"])
def test_nothing_is_done_until_the_user_says_go_on(cut, first):
    waits = []
    for seed in range(100):
        units, starts, note = changed(order("go on", first, "go on", **cut), seed)
        stop, go = note["said"]
        done, clear, goes = acts(units), note["stops"], note["goes on"]
        assert clear == int(stop["clear"]) and goes == int(go["ends"]) and 2 <= go["starts"] - stop["ends"] <= 6
        assert [action for number, action in done if clear <= number < goes] == [INTERRUPT] * bool(cut.get("late")) and goes in [number for number, _ in done]
        actions = [action for _, action in done if action != INTERRUPT]
        if cut.get("undone"):
            assert actions.pop(cut["after"] + 1) == wanted()[cut["after"]] and units[clear + 1].result == stops.CANCELLED
        assert actions == wanted() and shown(units) == shown(recorded().units)
        assert all(unit.learn for unit in units[clear:]) and all(unit.learn for number, unit in enumerate(units) if unit.reply.action and number not in range(int(stop["starts"]), clear))
        assert [unit.learn for number, unit in enumerate(units) if unit.reply.action and number in range(int(stop["starts"]), clear)] in ([], [False])
        assert sum(unit.result == DONE for unit in units) == 10 and units[-3:] == list(recorded().units[-3:])
        waits.append(go["starts"] - stop["ends"])
    assert min(waits) < 2.6 and max(waits) > 5.4


@pytest.mark.parametrize("cut", CUTS)
def test_if_the_rest_is_not_needed_the_model_says_so_after_a_second_of_quiet(cut):
    for seed in range(100):
        units, _, note = changed(order("rest", "rest", **cut), seed)
        done, (said,) = acts(units), note["said"]
        done_at = done[-1][0]
        assert done[-1][1] == FINISH and done_at + 1 >= said["ends"] + 1 and [action for number, action in done if note["stops"] <= number < done_at] == [INTERRUPT] * bool(cut.get("late"))
        assert done_at + 1 < said["ends"] + 2 or units[done_at].result or units[done_at].screen
        assert [action for number, action in done if number < note["stops"]] == wanted()[: cut["after"] + 1] and 3 <= len(units) - 1 - done_at <= 6
        assert shown(units) == shown(recorded().units[: acts(recorded().units)[cut["after"] + (not cut.get("undone"))][0] + 1])


@pytest.mark.parametrize("cut", CUTS)
def test_the_model_does_not_answer_what_is_said_to_others(cut):
    for seed in range(100):
        units, starts, note = changed(order("talk", "stop", "talk", "talk", **cut), seed)
        assert [action for number, action in acts(units) if number >= note["stops"]] == [INTERRUPT] * bool(cut.get("late")) and len(starts) == 3
        assert len(units) > note["said"][-1]["ends"] + 2 and "goes on" not in note


def test_a_remark_changes_nothing():
    for seed in range(200):
        units, ((_, start),), note = changed(order("remark", "remark"), seed)
        words = clip("remark").words
        assert units == [*recorded().units] and int(start + words[0]["end"]) == int(start + words[-1]["end"])
        assert recorded().info["words"][-1]["end"] + 0.5 <= note["said"][0]["starts"] and note["said"][0]["ends"] <= acts(units)[-1][0]


def test_there_is_no_room_before_the_request_is_over():
    session = recorded(request="Open the picture and make it blue, and then send it to all of my friends, please.")
    units = [StoredUnit(screen="screens/0.webp"), *recorded().units[3:]]
    assert changed(order("go on", "stop", "go on", after=0), 1, Session("a", "train", session.sources, "audio/a.wav", tuple(units), session.info)) is None


def test_the_sound_stays_and_the_user_speaks_as_loud_as_before(tmp_path):
    session = recorded()
    (tmp_path / "audio").mkdir()
    sound = tone(session.info["words"], len(session.units), 3000)
    stops.write_sound(tmp_path / session.audio, sound)
    clips = {"stop": clip("stop", 9000), "go on": clip("go on", 500)}
    made, new = stops.build(session, order("go on", "stop", "go on", after=4), clips, tmp_path, "a-go on", session.audio, 1)
    said = made.info["midway"]["said"]
    first = round((said[0]["starts"] - 0.21) * SAMPLE_RATE)
    assert len(new) == len(made.units) * SAMPLE_RATE and np.abs(new[:first] - np.round(sound[:first])).max() <= 1
    request = stops.loudness(sound, session.info["words"])
    for part in said:
        words = [word for word in made.info["words"] if part["starts"] <= word["t"] and word["end"] <= part["ends"]]
        assert request * 0.85 < stops.loudness(new, words) < request * 1.5
    assert made.info["requests"][0]["text"] == session.info["request"] and [row["text"] for row in made.info["requests"][1:]] == ["Now go on."] and made.info["cut from"] == "a"


def with_a_line(line="Stop it. Make the sky red instead.", later=1.3):
    """The user says something else after the fifth action, and two more actions follow."""
    session, words = recorded(), heard(line, 0)
    at, stop = acts(session.units)[4][0], len(line.split(".")[0].split())
    words = [word | {"t": round(word["t"] + at + later + 0.4 * (number >= stop), 3), "end": round(word["end"] + at + later + 0.4 * (number >= stop), 3)} for number, word in enumerate(words)]
    following = int(words[-1]["end"]) + 1
    units = [*session.units[: at + 3], *[StoredUnit()] * (following - at - 3), *session.units[acts(session.units)[7][0] :]]
    said = {"kind": "switch", "text": line, "starts": words[0]["t"], "ends": words[-1]["end"], "clear": words[stop - 1]["end"]}
    info = session.info | {"words": session.info["words"] + [{key: word[key] for key in ("t", "end", "text")} for word in words], "midway": {"kind": "switch", "said": [said]}}
    return Session("b", "train", session.sources, "audio/b.wav", tuple(units), info)


@pytest.mark.parametrize("seconds", [2, 5])
def test_what_the_user_wants_instead_comes_later(tmp_path, seconds):
    session = with_a_line()
    (tmp_path / "audio").mkdir()
    sound = tone(session.info["words"], len(session.units), 3000)
    stops.write_sound(tmp_path / session.audio, sound)
    made, new = stops.build_parted(session, "Stop it", "Make the sky red instead.", seconds, tmp_path, "b-then", session.audio, 1)
    stop, then = made.info["midway"]["said"]
    assert (stop["text"], then["text"], stop["kind"], then["kind"]) == ("Stop it", "Make the sky red instead.", "stop", "switch")
    assert then["starts"] - stop["ends"] >= seconds and then["ends"] == round(session.info["midway"]["said"][0]["ends"] + seconds, 3)
    before, after = acts(session.units), acts(made.units)
    assert [action for _, action in before] == [action for _, action in after] and [number for number, _ in after] == [number + seconds * (number > stop["ends"]) for number, _ in before]
    assert made.info["midway"]["goes on"] == after[5][0] and shown(made.units) == shown(session.units) and len(new) == len(made.units) * SAMPLE_RATE
    assert not [number for number, _ in after if stop["clear"] <= number < then["ends"] - 1] and all(unit.learn for unit in made.units[int(stop["ends"]) : int(then["ends"])])
    here = round((stop["ends"] + 0.1) * SAMPLE_RATE)
    assert np.array_equal(np.round(sound[here + 4800 :]), np.round(new[here + 4800 + seconds * SAMPLE_RATE :])) or np.abs(np.round(sound[here + 4800 :]) - new[here + 4800 + seconds * SAMPLE_RATE :]).max() <= 1
    assert [row["text"] for row in made.info["requests"]] == [session.info["request"], "Make the sky red instead."]


def test_a_step_while_the_user_is_saying_stop_is_not_learned(tmp_path):
    session = with_a_line(later=0.6)
    (tmp_path / "audio").mkdir()
    stops.write_sound(tmp_path / session.audio, tone(session.info["words"], len(session.units), 3000))
    made, _ = stops.build_parted(session, "Stop it", "Make the sky red instead.", 3, tmp_path, "b-then", session.audio, 1)
    stop, steps = made.info["midway"]["said"][0], acts(made.units)
    assert int(stop["starts"]) == steps[4][0] < int(stop["clear"]) and session.units[steps[4][0]].learn
    assert [number for number, _ in steps if not made.units[number].learn] == [steps[4][0]]


def test_a_session_that_does_not_stop_is_not_cut(tmp_path):
    session = with_a_line()
    (tmp_path / "audio").mkdir()
    stops.write_sound(tmp_path / session.audio, tone(session.info["words"], len(session.units), 3000))
    at = acts(session.units)[4][0]

    def cut(changes):
        units = [changes.get(number - at, unit) for number, unit in enumerate(session.units)]
        return stops.build_parted(replace(session, units=tuple(units)), "Stop it", "Make the sky red instead.", 2, tmp_path, "b-then", session.audio, 1)

    late = {1: StoredUnit(), 2: StoredUnit(result=DONE)}
    assert cut({}) and not cut(late) and cut(late | {1: StoredUnit(reply=Reply("", INTERRUPT))}) and not cut({1: StoredUnit(result=DONE, reply=Reply("", Click((1, 1))))})


def test_a_line_is_only_cut_at_a_pause_and_where_these_words_are_said():
    assert stops.in_two(with_a_line("Stop it now please."), "Stop it", "now please.") is None
    session = with_a_line()
    assert stops.in_two(session, "Stop it", "Make the sky red instead.") and not stops.in_two(session, "Please stop", "make the sky red instead.") and not stops.in_two(session, "Stop it", "Paint the sky red instead.")
    line = session.info["midway"]["said"][0]
    late = replace(session, info=session.info | {"midway": {"kind": "switch", "said": [line | {"starts": line["starts"] + 1}]}})
    assert not stops.in_two(late, "Stop it", "Make the sky red instead.")


def test_the_command_writes_a_list_that_passes_the_check(tmp_path):
    old, out = tmp_path / "old", tmp_path / "out"
    (old / "audio").mkdir(parents=True), (old / "screens").mkdir()
    for number in range(11):
        Image.new("RGB", (64, 64), (number * 20, 0, 0)).save(old / f"screens/{number}.webp", lossless=True)
    first, second = replace(recorded(), info=recorded().info | {"functions": ["Blue"]}), with_a_line()
    for session in (first, second):
        stops.write_sound(old / session.audio, tone(session.info["words"], len(session.units), 3000))
    write(old / "list.jsonl", [first, second])
    said = tmp_path / "said"
    (said / "clips").mkdir(parents=True)
    rows = []
    for name, part in (("1", "stop"), ("2", "go on"), ("3", "rest"), ("4", "remark")):
        one = clip(part)
        rows.append(one.row | {"id": name, "noise": None})
        stops.write_sound(said / "clips" / f"{name}.wav", one.sound)
    save_rows(said / "clips.jsonl", rows)
    plan = [
        order("go on", "stop", "go on", after=4) | {"name": "new/a-go"}, order("rest", "rest", after=2, late=1) | {"name": "new/a-rest"}, order("remark", "remark") | {"name": "new/a-remark", "cut": None},
        {"id": "b", "name": "new/b-then", "kind": "then", "first": "Stop it", "second": "Make the sky red instead.", "seconds": 3}, order("talk", "stop", after=3) | {"name": "new/lost", "id": "c"}, order("talk", "stop", after=3) | {"name": "new/unspoken"},
    ]
    for row, clips in zip(plan, (("1", "2"), ("3",), ("4",), (), ("1",), ("9",))):
        if "said" in row:
            row["said"] = [part | {"clip": name} for part, name in zip(row["said"], clips)]
    save_rows(tmp_path / "plan.jsonl", plan)
    counts = stops.write(old / "list.jsonl", tmp_path / "plan.jsonl", [said], out, "stops", 48, 2)
    assert counts["sessions"] == 4 and counts["left out: a sentence was not spoken"] == 1 and counts["left out: not in the list"] == 1 and counts["left out: no room for it"] == 0
    made = {session.id: session for session in read(out / "stops.jsonl")}
    assert made.keys() == {"new/a-go", "new/a-rest", "new/a-remark", "new/b-then"} and not check([out / "stops.jsonl"], Codec(ByteTokenizer(), Settings(max_output=400, max_speech=100)))
    assert made["new/a-go"].info["functions"] == ["Blue"] and made["new/a-rest"].info["functions"] == []
    with wave.open(str(out / made["new/a-go"].audio)) as file:
        assert file.getnframes() == len(made["new/a-go"].units) * SAMPLE_RATE
