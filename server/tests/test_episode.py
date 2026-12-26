import json
import threading
import time
import wave
from dataclasses import replace
from itertools import pairwise
from types import SimpleNamespace
from urllib.parse import parse_qs

import numpy as np
import pytest
from closed_loop.apps import WebApp
from closed_loop.tasks import TASKS, Click, Obs, Task, Type
from sd_server import eventlog

from desktops.episode import PAUSE_SECONDS, User, lines, nothing, opened, reference, run, said
from desktops.voice import RATE, SILENT, Clip, Voice, clip_id, load
from realtime_cost.popups import POPUPS, popups

TEXT = "The quick brown fox jumps over the lazy dog. " * 8
STOPPED = Task(
    "stop_typing", "stop_typing", "en", "test", "Write it eight times", WebApp("form.html"),
    done=lambda o: said(o) == 1 and 10 < len(o.state["values"]["message"]) < len(TEXT) and TEXT.startswith(o.state["values"]["message"]),
    next_actions=lambda o: [] if said(o) else [Type(TEXT)] if o.state["focus"] == "message" else [Click(("message",))],
    cue="Stop", cue_when=lambda o: len(o.state["values"]["message"]) > 10)


def clip(line: str) -> Clip:
    """Stands in for speech: noise, with 0.2 seconds for every word."""
    words = line.split()
    sound = np.random.default_rng(len(line)).uniform(-0.1, 0.1, RATE // 5 * (len(words) + 1)).astype(np.float32)
    return Clip(sound, tuple({"t": 0.1 + 0.2 * i, "end": 0.3 + 0.2 * i, "text": word} for i, word in enumerate(words)))


def test_what_is_said_is_heard_at_its_time():
    voice, spoken = Voice(), clip("Turn on dark mode")
    start = voice.say(spoken)
    parts = [voice.hear(start + a, start + b) for a, b in pairwise(np.linspace(0, len(spoken.sound) / RATE, 4))]
    assert np.array_equal(np.concatenate(parts), spoken.sound)


def test_nobody_hears_the_future_and_the_past_does_not_change():
    voice = Voice()
    now = time.monotonic()
    heard = voice.hear(now, now + 0.2)
    assert time.monotonic() >= now + 0.2
    assert voice.say(clip("Stop")) >= now + 0.2
    assert np.array_equal(voice.hear(now, now + 0.2), heard)
    assert len(heard) == RATE // 5
    assert np.std(heard) == pytest.approx(0.001, rel=0.05)


def test_a_background_goes_on_while_the_user_speaks_and_starts_again_when_it_is_over():
    background = 0.5 * np.sin(np.arange(RATE // 10) / 7).astype(np.float32)
    voice, spoken = Voice(background), clip("Turn on dark mode")
    first = round((voice.say(spoken) - voice.zero) * RATE)
    last = first + len(spoken.sound)
    ends = voice.zero + np.array([0, first + RATE // 3, last + RATE // 5]) / RATE
    heard = np.concatenate([voice.hear(*part) for part in pairwise(ends)])
    rest = heard - np.resize(background, len(heard))
    assert rest[first:last] == pytest.approx(spoken.sound, abs=1e-6)
    assert np.std(rest[last:]) == pytest.approx(0.001, rel=0.05)
    assert Voice(2 * np.ones(1, np.float32)).hear(voice.zero, voice.zero + 0.1).max() == 1


def test_clips_are_found_by_their_line_and_other_people_are_left_out(tmp_path):
    (tmp_path / "clips").mkdir()
    words = [{"t": 0.0, "end": 0.1, "text": "Hey", "role": "other"}, {"t": 0.1, "end": 0.2, "text": "Stop", "role": "request"}]
    (tmp_path / "clips.jsonl").write_text(json.dumps({"id": clip_id("Stop"), "words": words}) + "\n")
    with wave.open(str(tmp_path / "clips" / f"{clip_id('Stop')}.wav"), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", ""))
        file.writeframes(np.array([0, 16384, -32768], "<i2").tobytes())
    found = load(tmp_path, ["Stop"])["Stop"]
    assert found.sound.tolist() == [0, 0.5, -1]
    assert [word["text"] for word in found.words] == ["Stop"]
    with pytest.raises(KeyError):
        load(tmp_path, ["Go"])


def test_every_task_on_the_web_desktop_starts_at_a_second_of_its_own():
    tasks = [task for task in TASKS.values() if isinstance(task.app, WebApp) and task.app.page.startswith("world/")]
    seconds = [int(parse_qs(opened(task).query)["sec"][0]) for task in tasks]
    assert len(set(seconds)) > 50 and max(seconds) < 60
    assert seconds == [int(parse_qs(opened(task).query)["sec"][0]) for task in tasks]
    assert opened(TASKS["form_send_en"]) == TASKS["form_send_en"].app


class Page:
    """A desktop whose state the test sets."""

    def __init__(self):
        self.state = {"count": 0}

    def observe(self):
        return Obs({**self.state}, {})

    def annotate(self, **notes):
        self.state |= notes

    def start_clock(self, zero):
        self.zero = zero


@pytest.fixture
def user(tmp_path):
    task = Task("count", "count", "en", "test", "Count to three", WebApp(""), done=None, next_actions=None, cue="No stop", cue_when=lambda o: o.state["count"] == 2)
    log = eventlog.Recorder(tmp_path / "log.jsonl", episode="1", task="count", agent="test", err=0.001)
    user = User(task, Page(), Voice(), {line: clip(line) for line in lines(task)}, log, threading.Event())
    talking = threading.Thread(target=user.talk)
    talking.start()
    yield user
    user.over.set()
    talking.join()
    log.close()


def words(user):
    return [(word["line"], word["text"]) for word in eventlog.load(user.log._file.name).all("user.word")]


def test_a_line_is_said_once_its_condition_holds(user):
    assert user.quiet() is None
    time.sleep(1)
    assert words(user) == [("1", "Count"), ("1", "to"), ("1", "three")]
    last = eventlog.load(user.log._file.name).all("user.word")[-1]
    assert user.log.at(user.desktop.zero) == pytest.approx(last["end"], abs=1e-5)
    assert said(user.quiet()) == 0
    user.desktop.state["count"] = 2
    assert user.quiet() is None
    time.sleep(1)
    assert words(user)[3:] == [("2", "No"), ("2", "stop")]
    assert said(user.quiet()) == 1


def test_words_the_end_cut_off_are_not_logged(user):
    time.sleep(0.4)
    user.over.set()
    time.sleep(0.5)
    assert words(user) == [("1", "Count")]


def test_the_request_is_over_although_the_user_still_talks_to_somebody_else(tmp_path):
    spoken, task, now = clip("Count to three"), TASKS["form_send_en"], time.monotonic()
    spoken = Clip(spoken.sound, (*spoken.words[:2], spoken.words[2] | {"role": "aside"}))
    log = eventlog.Recorder(tmp_path / "log.jsonl", episode="1", task="count", agent="test", err=0.001)
    user = User(task, Page(), SimpleNamespace(say=lambda clip: now), {task.utterance: spoken}, log, threading.Event())
    assert user.heard(now + 9) == 0
    user.talk()
    log.close()
    assert [user.heard(now + t) for t in (0.05, 0.3, 0.6)] == [0, None, 1]
    assert [user.words(now + t) for t in (0.05, 0.45, 0.65, 0.85)] == [0, 1, 2, 3]


@pytest.mark.container
@pytest.mark.parametrize("task, agent, limit, done", [(TASKS["form_send_en"], reference, 60, True), (TASKS["form_send_en"], nothing, 3, False), (STOPPED, reference, 60, True), (STOPPED, nothing, 3, False)])
def test_the_reference_does_a_task_and_doing_nothing_does_not(tmp_path, task, agent, limit, done):
    assert run(task, agent, tmp_path / "log.jsonl", clips={line: clip(line) for line in lines(task)}, limit=limit) == done
    log = eventlog.load(tmp_path / "log.jsonl")
    assert eventlog.check(log) == []
    assert log.all("end")[0]["reason"] == ("finished" if done else "limit")
    assert [word["text"] for word in log.all("user.word") if word["line"] == "1"] == task.utterance.split()
    assert bool(log.actions()) == done
    assert all(action["requested"]["t"] > log.all("user.word")[len(task.utterance.split()) - 1]["end"] + PAUSE_SECONDS for action in log.actions().values())
    assert not any("cue" in state["value"] for state in log.all("state"))


@pytest.mark.container
@pytest.mark.parametrize("name, button, does", [("popup_tour_en", "next", None), ("popup_helper_zh", "yes", "sent")])
def test_something_new_comes_up_at_its_second_and_goes_when_a_button_is_pressed(tmp_path, name, button, does):
    task = popups()[name]
    press = replace(task, next_actions=lambda obs: [Click((f"os.popup_{button}",))] if obs.state["os"].get("popup", {}).get("open") else [])
    run(press, reference, tmp_path / "log.jsonl", clips={"": SILENT}, limit=20)
    log = eventlog.load(tmp_path / "log.jsonl")
    seen = {json.dumps(state["value"]["os"].get("popup")): state["t"] for state in reversed(log.all("state"))}
    came = next(popup["at"] for popup in json.loads(POPUPS.read_text()) if name == f"popup_{popup['id']}_{popup['lang']}")
    id = name.split("_")[1]
    assert [*reversed(seen)] == [json.dumps(value) for value in (None, {"id": id, "open": True, "pressed": None, "does": None}, {"id": id, "open": False, "pressed": button, "does": does})]
    assert seen[json.dumps({"id": id, "open": True, "pressed": None, "does": None})] == pytest.approx(came, abs=0.5)
    assert not log.all("user.word") and not any(state["value"]["os"]["notes"] or state["value"]["os"]["blockers"] for state in log.all("state"))


@pytest.mark.container
def test_a_spoken_answer_is_in_the_log_but_not_in_the_state(tmp_path):
    assert run(TASKS["cal_party_en"], reference, tmp_path / "log.jsonl")
    log = eventlog.load(tmp_path / "log.jsonl")
    assert [speech["text"] for speech in log.all("model.speech")] == ["On the rooftop."]
    assert not any({"cue", "said"} & state["value"].keys() for state in log.all("state"))


@pytest.mark.container
def test_stop_ends_the_typing_partway(tmp_path):
    assert run(STOPPED, reference, tmp_path / "log.jsonl", clips={line: clip(line) for line in lines(STOPPED)})
    log = eventlog.load(tmp_path / "log.jsonl")
    typing = next(action for action in log.actions().values() if action["requested"]["command"]["type"] == "computer.text")
    stop = log.all("user.word")[-1]
    assert (stop["text"], typing["finished"]["status"]) == ("Stop", "interrupted")
    assert typing["started"]["t"] < stop["t"] < stop["end"] < typing["cancel.requested"]["t"] < typing["finished"]["t"]
    assert {len(state["value"]["values"]["message"]) for state in log.all("state") if state["t"] > typing["finished"]["t"] + 0.1} <= {len(log.all("state")[-1]["value"]["values"]["message"])}
