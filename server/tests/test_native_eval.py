import threading
import time
from functools import partial
from types import SimpleNamespace

import numpy as np
import pytest
from closed_loop.tasks import TASKS
from conftest import as_soon_as_somebody_listens
from desktops.desktop import Result as Delivered
from desktops.desktop import Screen
from desktops.episode import lines
from desktops.voice import Clip, Voice
from native_eval.__main__ import model, summary
from native_eval.link import Remote, serve
from native_eval.play import episode, play
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Click, ContextFull, Drag, Reply, Result, Settings, Status, TypeText
from sd_server.native.realtime import Sampling
from sd_server.native.stream import Step

FINISH, STOP = Status("finish"), Status("interrupt")
SUCCEEDED = Result("succeeded")
SETTINGS = Settings(unit_seconds=0.1)


class Scripted:
    """Stands in for the model: it answers each unit with the next reply and remembers what it was given."""

    name, settings = "scripted", SETTINGS

    def __init__(self, *replies, seconds=0.0):
        self.replies, self.seconds = replies, seconds
        self.codec = SimpleNamespace(settings=self.settings)

    def start(self, sampling=None):
        self.sampling, self.sounds, self.screens, self.results, self.answers, self.waits = sampling, [], [], [], [], []

    def step(self, sound, screen, result, send, only_listen=False, given=()):
        reply = self.replies[len(self.sounds)] if len(self.sounds) < len(self.replies) else Reply()
        if reply == "full":
            raise ContextFull("the context is full")
        self.sounds.append(sound)
        self.screens.append(screen)
        self.results.append(result)
        self.waits.append(only_listen)
        time.sleep(self.seconds)
        if reply.action:
            self.answers.append(send(reply.action))
        return Step(reply, f"unit {len(self.sounds) - 1}", None, ids=tuple(given))


class Desktop:
    """Every command ends when the second screenshot after it is taken, and only then the picture changes."""

    def __init__(self):
        self.commands, self.state, self.stopped = [], {}, []

    def screen(self):
        for command in self.commands:
            command.left -= command.open
            if command.open and not command.left:
                command.open, command.result = False, Delivered("succeeded", None, 0.0, 0.0)
        ended = sum(not command.open for command in self.commands)
        self.shots = getattr(self, "shots", 0) + 1
        return Screen(self.shots, time.monotonic(), 0.0, np.full((720, 1280, 3), ended, np.uint8))

    def send(self, command, requested, step):
        number = len(self.commands) + 1
        self.commands.append(SimpleNamespace(id=f"cmd_{number}", command=command, step=step, open=True, left=2, wait=lambda: self.commands[number - 1].result))
        return self.commands[-1]

    def cancel(self, requested, step):
        self.stopped.append(step)
        for k, command in enumerate(c for c in self.commands if c.open):
            command.open, command.result = False, Delivered("skipped" if k else "interrupted", "cancelled", 0.0, 0.0)

    def annotate(self, **notes):
        self.state |= notes


@pytest.fixture
def session(tmp_path):
    desktop, log = Desktop(), eventlog.Recorder(tmp_path / "log.jsonl", episode="1", task="1", agent="scripted", err=0.01)
    user = SimpleNamespace(heard=lambda until: 1)
    yield SimpleNamespace(task=TASKS["form_send_en"], desktop=desktop, voice=Voice(), user=user, log=log, over=threading.Event())
    log.close()


def events(session, name):
    return eventlog.load(session.log._file.name).all(name)


def test_an_action_goes_out_in_pixels_and_its_result_comes_back(session):
    model, pictures = Scripted(Reply(action=Click((500, 400))), Reply(), Reply(), Reply(action=FINISH)), {}
    assert play(model, session, pictures) == "finish"
    assert [(c.command, c.step) for c in session.desktop.commands] == [({"type": "computer.click", "at": [640, 288], "button": "left"}, 0)]
    assert model.results == [None, None, None, SUCCEEDED]
    assert [screen is not None for screen in model.screens] == [True, False, True, False]
    assert [list(screen.getpixel((0, 0))) for screen in pictures.values()] == [[0, 0, 0], [1, 1, 1]]
    steps = events(session, "model.step")
    assert [(step.get("screens"), step.get("results")) for step in steps] == [([1], None), (None, None), ([3], None), (None, ["cmd_1"])]
    assert [step["wrote"] for step in steps] == ["unit 0", "unit 1", "unit 2", "unit 3"]
    assert [event["status"] for event in events(session, "model.status")] == ["finish"]


def test_a_drag_is_three_commands_with_one_result(session):
    model = Scripted(Reply(action=Drag((0, 0), (500, 500))), Reply(), Reply(action=STOP), Reply(action=FINISH))
    assert play(model, session, {}) == "finish"
    assert [c.command["type"] for c in session.desktop.commands] == ["computer.drag", "computer.move", "computer.release"]
    assert model.results == [None, None, None, SUCCEEDED]


def test_an_interrupt_stops_the_open_action(session):
    model = Scripted(Reply(action=TypeText("Hello")), Reply(action=STOP), Reply(action=FINISH))
    assert play(model, session, {}) == "finish"
    assert session.desktop.stopped == [1]
    assert model.results == [None, None, Result("interrupted", "cancelled")]


def test_the_checker_learns_what_the_model_says(session):
    model = Scripted(Reply(speech="Tom and"), Reply(speech=" Sarah.", speech_ends=True), Reply(speech="Any"), Reply(), Reply(speech="Done.", speech_ends=True, action=FINISH))
    play(model, session, {})
    assert session.desktop.state["said"] == ["Tom and Sarah.", "Any", "Done."]
    spoken = events(session, "model.speech")
    assert [(event["step"], event["text"]) for event in spoken] == [(0, "Tom and"), (1, " Sarah."), (2, "Any"), (4, "Done.")]
    assert all(event["end"] - event["t"] == pytest.approx(0.1, abs=1e-5) for event in spoken)


def test_finish_counts_once_the_user_has_said_everything(session):
    heard = iter([None, 1, 2])
    session.user.heard, session.task = lambda until: next(heard), TASKS["s3_interrupt_en"]
    model = Scripted(*[Reply(action=FINISH)] * 5)
    assert play(model, session, {}) == "finish"
    assert len(model.sounds) == 3


def test_the_model_can_go_on_listening_after_its_end(session):
    model = Scripted(Reply(action=FINISH), Reply(), Reply(action=Click((500, 400))))
    assert play(model, session, {}, after=2) == "finish"
    assert len(model.sounds) == 3 and [c.step for c in session.desktop.commands] == [2]
    model = Scripted(Reply(action=FINISH), Reply(action=FINISH), seconds=0.15)
    threading.Timer(0.4, session.over.set).start()
    assert play(model, session, {}, after=99) == "finish"


def test_a_slow_model_hears_every_second_one_after_the_other(session):
    session.voice.say(Clip(np.random.default_rng(0).uniform(-0.1, 0.1, 8000).astype(np.float32), ()))
    model = Scripted(*[Reply()] * 4, Reply(action=FINISH), seconds=0.25)
    play(model, session, {})
    zero = session.voice.zero
    assert np.array_equal(np.concatenate(model.sounds), session.voice.hear(zero, zero + 0.5))
    steps = events(session, "model.step")
    assert [round((step["audio"][1] - steps[0]["audio"][0]) * 10) for step in steps] == [1, 2, 3, 4, 5]
    assert steps[4]["t"] - steps[4]["audio"][1] > 0.5


def test_an_episode_also_ends_at_the_limit_and_when_the_context_is_full(session):
    assert play(Scripted(Reply(), "full"), session, {}) == "context full"
    session.over.set()
    assert play(Scripted(), session, {}) == "limit"


def test_the_link_passes_everything_on_unchanged(tmp_path):
    replies = [Reply("Look.", Click((1, 2), count=2), "Größe\n(好)", True), Reply(action=STOP), "full", Reply()]
    engine, address = Scripted(*replies), str(tmp_path / "link")
    waiting = threading.Thread(target=lambda: remotes.append(Remote(address)))
    remotes = []
    waiting.start()
    working = threading.Thread(target=as_soon_as_somebody_listens, args=(serve, engine, "a model", address))
    working.start()
    waiting.join()
    remote, = remotes
    assert (remote.name, remote.settings) == ("a model", SETTINGS)

    sound, sent = np.random.default_rng(0).uniform(-1, 1, 1600).astype(np.float32), []
    screen = Image.fromarray(np.random.default_rng(0).integers(0, 256, (72, 128, 3), np.uint8))
    remote.start()
    assert remote.step(sound, screen, None, lambda action: sent.append(action) or True, given=(5, 7)) == Step(replies[0], "unit 0", None, ids=(5, 7))
    assert remote.step(sound, None, Result("failed", "secure_field"), lambda action: sent.append(action) or False, True).reply == replies[1]
    with pytest.raises(ContextFull):
        remote.step(sound, None, None, None)
    assert engine.sampling is None and sent == [replies[0].action, STOP] and engine.answers == [True, False]
    assert all(np.array_equal(heard, sound) for heard in engine.sounds)
    assert engine.screens[0].tobytes() == screen.tobytes() and engine.screens[1] is None
    assert engine.results == [None, Result("failed", "secure_field")] and engine.waits == [False, True]
    remote.start(Sampling(0.7, digits=2))
    remote.step(sound, None, None, lambda action: True)
    assert engine.sampling == Sampling(0.7, digits=2)
    remote.link.close()
    working.join(5)
    assert not working.is_alive()


def test_one_service_works_for_several_runs_at_once(tmp_path, monkeypatch):
    from sd_server.native import realtime

    both, addresses, engines, remotes = threading.Barrier(2, timeout=5), [str(tmp_path / "a"), str(tmp_path / "b")], [], {}

    class Session(Scripted):
        def __init__(self, service):
            super().__init__(Reply(speech=f"{len(engines)}"))
            assert service == (tmp_path, None, 2)
            engines.append(self)

        def step(self, sound, screen=None, result=None, send=None, *more):
            if sound.any():
                both.wait()
            return super().step(sound, screen, result, send, *more)

    monkeypatch.setattr(realtime, "Service", lambda weights, checkpoint, sessions: (weights, checkpoint, sessions))
    monkeypatch.setattr(realtime, "Engine", Session)
    monkeypatch.setattr("native_eval.link.serve", partial(as_soon_as_somebody_listens, serve))
    working = threading.Thread(target=model, args=(SimpleNamespace(weights=tmp_path, checkpoint=None, realtime=True, sockets=addresses),))
    waiting = [threading.Thread(target=lambda address=address: remotes.update({address: Remote(address)})) for address in addresses]
    for thread in waiting:
        thread.start()
    working.start()
    for thread in waiting:
        thread.join()

    def work(address):
        remotes[address].start()
        said[address] = remotes[address].step(np.ones(1600, np.float32), None, None, None).reply.speech
        remotes[address].link.close()

    said = {}
    for thread in (runs := [threading.Thread(target=work, args=(address,)) for address in addresses]):
        thread.start()
    for thread in runs:
        thread.join()
    working.join(5)
    assert said == {addresses[0]: "0", addresses[1]: "1"} and not working.is_alive()


def test_the_summary_counts_by_tier_and_names_what_went_wrong():
    row = {"task": "a", "tier": "single", "done": True, "ended": "finish", "log": []}
    rows = [row, row | {"tier": "multi", "done": False, "ended": "limit"}, row | {"task": "b", "done": False, "log": ["no end"]}, {"task": "c", "error": "no clip"}]
    assert summary(rows).splitlines() == [
        "done: 1 of 3", "  single: 1 of 2", "  multi: 0 of 1", "ended by: finish 2, limit 1", "faulty log: b", "not run because of an error: c"]


@pytest.mark.container
def test_a_task_on_a_real_desktop(tmp_path):
    task = TASKS["form_send_en"]
    clips = {line: Clip(np.zeros(8000, np.float32), ({"t": 0.1, "end": 0.4, "text": line},)) for line in lines(task)}
    model = Scripted(*[Reply()] * 10, Reply(action=Click((60, 808))), *[Reply()] * 10, Reply(action=FINISH, speech="Sent.", speech_ends=True))
    row = episode(model, task, tmp_path, clips, 20)
    assert (row["done"], row["ended"], row["actions"], row["units"], row["log"]) == (True, "finish", 1, 22, [])
    assert model.results.count(SUCCEEDED) == 1
    given = {number for step in eventlog.load(tmp_path / "log.jsonl").all("model.step") for number in step.get("screens", ())}
    assert {int(path.stem) for path in tmp_path.glob("*.png")} == given and len(given) >= 2
