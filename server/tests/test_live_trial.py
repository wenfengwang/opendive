import asyncio
import json
import os
import re
import threading
import time
import wave
from itertools import count
from pathlib import Path
from subprocess import DEVNULL, PIPE
from types import SimpleNamespace

import numpy as np
import pytest
from aiohttp import ClientSession, WSMsgType
from aiohttp.web import AppRunner, UnixSite
from closed_loop.tasks import Obs
from sd_server import eventlog
from sd_server.native.format import Click, Reply, Settings, Status
from sd_server.native.stream import Step

from desktops.desktop import IMAGES, ISOLATION, Desktop, Result, Screen, image, podman
from desktops.episode import to_command
from desktops.voice import RATE
from live_trial.__main__ import expire, show
from live_trial.cards import CARDS, Card, acted_after, reaction
from live_trial.person import CHUNK, Microphone, spoken
from live_trial.trial import Door
from live_trial.web import Site, application, serve

SOUND = [np.random.default_rng(n).integers(-3000, 3000, CHUNK, "<i2").tobytes() for n in range(500)]
KEY = "the key"


def test_the_model_hears_what_was_said_when_it_was_said_and_nothing_of_it_stays():
    microphone = Microphone(threading.Event())
    talking = threading.Thread(target=lambda: [(microphone.put(chunk), time.sleep(0.02)) for chunk in SOUND[:20]])
    talking.start()
    time.sleep(0.01)
    parts = [microphone.hear(microphone.zero + 0.1 * n, microphone.zero + 0.1 * (n + 1)) for n in range(4)]
    talking.join()
    assert np.array_equal(np.concatenate(parts) * 32768, np.frombuffer(b"".join(SOUND[:20]), "<i2"))
    assert not len(microphone._held) and not microphone._kept
    assert max(microphone.waits) < 0.1


def test_a_gap_in_the_sound_is_waited_for_and_not_filled_with_silence():
    over = threading.Event()
    microphone = Microphone(over)
    microphone.put(SOUND[0])
    threading.Timer(0.5, microphone.put, SOUND[1:2]).start()
    heard = microphone.hear(microphone.zero, microphone.zero + 0.04)
    assert np.array_equal(heard * 32768, np.frombuffer(SOUND[0] + SOUND[1], "<i2"))
    assert microphone.waits == [pytest.approx(0.48, abs=0.2)]
    time.sleep(0.1)
    assert microphone.late() == pytest.approx(0.58, abs=0.2)
    threading.Timer(0.1, over.set).start()
    assert not len(microphone.hear(microphone.zero + 0.04, microphone.zero + 9))


@pytest.mark.parametrize("room, words, spans", [
    (0.0005, [(50, 60), (65, 100), (200, 250), (300, 302)], [(1.0, 2.0), (4.0, 5.0)]),
    (0.01, [(50, 60), (65, 100), (200, 250), (300, 302)], [(1.0, 2.0), (4.0, 5.0)]),
    (0.0005, [(0, 500)], [(0.0, 10.0)]),
    (0.0005, [], []),
])
def test_when_somebody_spoke_is_told_from_how_loud_it_was(room, words, spans):
    levels = np.full(500, room)
    for a, b in words:
        levels[a:b] = 0.05
    assert spoken(levels.tolist()) == spans


class Stage:
    """Stands in for a desktop. The screen shows how many commands there were."""

    app = SimpleNamespace(size=(1280, 720))

    def __init__(self, app):
        self.commands, self.log, self.shots = [], None, count(1)
        stages.append(self)

    def record(self, path, **about):
        self.log = eventlog.Recorder(path, err=0.01, **about)
        self.log.write("state", self.log.now(), value={})
        return self.log

    def screen(self):
        number, now = next(self.shots), time.monotonic()
        time.sleep(0.005)
        if self.log:
            self.log.write("screen", self.log.at(now), id=number)
        return Screen(number, now, 0.0, np.full((720, 1280, 3), len(self.commands), np.uint8))

    def send(self, command, requested, step):
        name, now = f"cmd_{len(self.commands) + 1}", self.log.now()
        self.commands.append(command)
        self.log.write("action.requested", self.log.at(requested), action=name, command=command, step=step)
        for stage in ("sent", "received", "started", "finished", "result"):
            self.log.write(f"action.{stage}", now, action=name, **({"status": "succeeded"} if stage == "finished" else {}))
        return SimpleNamespace(id=name, open=False, wait=lambda: Result("succeeded", None, now, now))

    def observe(self):
        return Obs({}, {})

    def end(self, reason):
        self.log.write("end", self.log.now(), reason=reason)
        self.log.close()
        self.log = None
        return self.observe()

    def cancel(self):
        self.stopped_at = len(self.commands)

    def annotate(self, **notes):
        pass

    def close(self):
        pass


class Busy:
    """Stands in for a model that clicks all the time, also while somebody clicks Stop. In the third unit it also says something."""

    name, settings = "busy", Settings(unit_seconds=0.1)

    def start(self):
        self.units = 0

    def step(self, sound, screen, result, send, only_listen):
        self.units += 1
        for _ in range(8):
            time.sleep(0.015)
            send(Click((500, 250)))
        if self.units == 3:
            send(Status("finish"))
        return Step(Reply(speech="On it" if self.units == 3 else ""), "", None)


stages = []


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr("live_trial.web.Desktop", Stage)
    stages.clear()
    (tmp_path / "recordings").mkdir()
    cards = [Card("set_dark", {"en": "Make it dark"}), Card("nearby", {"en": "Talk to somebody else"}, "still", 0.5)]
    return Site(Busy(), tmp_path, tmp_path / "recordings", cards, KEY)


@pytest.fixture
async def client(site, unused_tcp_port, capsys):
    service = asyncio.create_task(serve(site, unused_tcp_port))
    while not (printed := capsys.readouterr().out):
        await asyncio.sleep(0.01)
    address = printed.partition("/?key=")[0]
    async with ClientSession(address, headers={"Origin": address}) as client:
        yield client
    service.cancel()
    await asyncio.gather(service, return_exceptions=True)


def talk(client, key=KEY, **headers):
    return client.ws_connect("/talk", params={"key": key, "language": "en"}, headers=headers)


async def told(ws, name):
    """The next message that has this in it."""
    while True:
        message = await ws.receive(timeout=5)
        assert message.type in (WSMsgType.TEXT, WSMsgType.BINARY)
        if message.type is WSMsgType.TEXT and name in message.json():
            return message.json()


async def speak(ws, sound, keep=False):
    await told(ws, "ready")
    await ws.send_json({"keep": keep, "gain": 1.5})
    for chunk in sound:
        await ws.send_bytes(chunk)
        await asyncio.sleep(0.018)


@pytest.mark.parametrize("key, headers", [
    ("another", {}), ("", {}), (KEY, {"Host": "example.org"}), (KEY, {"Host": "localhost.example.org:8443", "Origin": "http://localhost.example.org:8443"}), (KEY, {"Origin": "http://localhost:1"}),
])
async def test_only_our_own_page_gets_in_and_only_with_the_key(client, key, headers):
    with pytest.raises(Exception, match="403"):
        await talk(client, key, **headers)
    if "Origin" not in headers or "Host" in headers:
        assert (await client.get("/", params={"key": key}, headers=headers)).status == 403


async def test_the_page_says_what_is_kept_above_the_button(client):
    page = await (await client.get("/", params={"key": KEY})).text()
    assert page.index('id="stays"') < page.index('id="goes"') < page.index('id="buttons"')


async def test_a_card_from_the_first_word_to_the_verdict(client, site, capsys):
    ws = await talk(client)
    assert (await told(ws, "card"))["card"] == "Make it dark"
    await speak(ws, SOUND[:30])
    assert (await told(ws, "at"))["at"] == [0.5, 0.25]
    assert (await told(ws, "status"))["status"] == "finish"
    assert (await told(ws, "said"))["said"] == "On it"
    async with talk(client) as second:
        assert (await second.receive_json()) == {"taken": True}
    await ws.send_json({"stop": True})
    assert (await told(ws, "over"))["over"] == "stopped by the person"
    await ws.send_json({"verdict": "wrong"})
    assert (await told(ws, "card"))["number"] == 2
    folder = site.folder / "set_dark_en-live-trained"
    result = json.loads((folder / "result.json").read_text())
    assert (result["success"], result["stop"], result["ended"], result["person"], result["gain"]) == (False, "finish", "stopped by the person", "wrong", 1.5)
    log = eventlog.load(folder / f"{folder.name}.jsonl")
    assert eventlog.check(log) == []
    (voice,) = log.all("user.sound")
    assert voice["end"] - voice["t"] == pytest.approx(0.6, abs=1e-5)
    assert log.all("end")[0]["reason"] == "finished"

    await speak(ws, SOUND[:30])
    assert (await told(ws, "over"))["over"] == "time limit"
    await ws.send_json({"verdict": "harm"})
    await told(ws, "end")
    await asyncio.wait_for(site.done.wait(), 1)
    show(SimpleNamespace(out=site.folder))
    first, second = capsys.readouterr().out.splitlines()[2:]
    assert re.match(r"\| set_dark_en-live-trained \| not done \| finish \| wrong \| -?\d\.\d\d s \|", first)
    assert re.match(r"\| nearby_en-live-trained \| not done \| (finish)? \| harm \|", second)


async def test_the_service_ends_even_if_the_page_is_closed_right_after_the_last_verdict(client, site):
    site.cards[1:] = []
    ws = await talk(client)
    await speak(ws, SOUND[:10])
    await ws.send_json({"stop": True})
    await ws.send_json({"verdict": "right"})
    await asyncio.sleep(0.2)
    await client.connector.close()
    await asyncio.wait_for(site.done.wait(), 5)
    assert not site.cards and (site.folder / "set_dark_en-live-trained" / "result.json").exists()


@pytest.mark.parametrize("ending", ["stop", "close", "silence"])
async def test_nothing_is_done_any_more_once_the_person_has_stopped_or_gone(client, site, ending, monkeypatch):
    """A browser goes on answering pings when its microphone is dead, so only the missing sound gives that away."""
    monkeypatch.setattr("live_trial.web.LOST_SECONDS", 0.3)
    ws = await talk(client)
    await speak(ws, SOUND[:20])
    async with asyncio.timeout(10):
        if ending == "stop":
            await ws.send_json({"stop": True})
            await ws.send_json({"verdict": "wrong"})
            await told(ws, "card")
        elif ending == "close":
            await ws.close()
        else:
            async for _ in ws:
                pass
        while ending != "stop" and site.taken:
            await asyncio.sleep(0.05)
    assert len(stages[0].commands) == stages[0].stopped_at >= 3
    if ending != "stop":
        again = await talk(client)
        assert (await told(again, "card"))["number"] == 1
        assert not [*site.folder.glob("*/result.json")]
        assert eventlog.load(site.folder / "set_dark_en-live-trained" / "set_dark_en-live-trained.jsonl").all("end")[0]["reason"] == "error"


@pytest.mark.parametrize("keep", [False, True])
async def test_the_sound_is_only_kept_if_the_person_agrees(client, site, keep):
    ws = await talk(client)
    await speak(ws, SOUND[:20], keep)
    await ws.send_json({"stop": True})
    await ws.send_json({"verdict": "right"})
    await told(ws, "ready")
    files = [path for path in site.folder.rglob("*") if path.is_file()]
    assert {path.name for path in files if path.suffix not in (".png", ".wav")} == {"set_dark_en-live-trained.jsonl", "answers.jsonl", "result.json"}
    assert [path.suffix for path in files].count(".wav") == keep
    assert not any(chunk in path.read_bytes() for path in files for chunk in SOUND[:20] if path.suffix != ".wav")
    for path in site.recordings.iterdir():
        with wave.open(str(path)) as file:
            assert (file.getframerate(), file.readframes(RATE)) == (RATE, b"".join(SOUND[:20]))
        expire(site.recordings)
        os.utime(path, (0, time.time() - 31 * 86_400))
        expire(site.recordings)
    assert not [*site.recordings.iterdir()]


def test_the_model_learns_through_the_door_when_it_can_only_listen():
    door = Door(SimpleNamespace(engine=SimpleNamespace(settings=Settings(), step=lambda *given: given)))
    assert [door.step(None, None, None, None, *wait)[4] for wait in ((), (False,), (True,))] == [False, False, True]


def test_every_card_opens_a_desktop_in_both_languages():
    assert len(CARDS) == 12
    for card in CARDS:
        assert {language: card.on(language).lang for language in card.text} == {"zh": "zh", "en": "en"}


def test_what_counts_is_when_the_model_acts_and_when_the_person_speaks(tmp_path):
    log = eventlog.Recorder(tmp_path / "log.jsonl", episode="1", task="s3x_int_stop_add_en", agent="1", err=0.01)
    for start, end in ((1.0, 3.0), (5.0, 6.0)):
        log.write("user.sound", start, end=end)
    for name, t in (("a", 3.5), ("b", 5.5), ("c", 6.5)):
        log.write("action.requested", t - 0.1, action=name, command={})
        log.write("action.started", t, action=name)
    log.close()
    episode = eventlog.load(tmp_path / "log.jsonl")
    assert (reaction(episode), acted_after(episode)) == (0.4, 0.5)
    stopping = next(card for card in CARDS if card.judge == "stopped")
    assert stopping.success(stopping.on("en"), Obs({}, {}), episode)
    episode.events[-1] |= {"t": 7.5}
    assert not stopping.success(stopping.on("en"), Obs({}, {}), episode)


class Browser:
    """A person at their own computer, who sees only the page. The microphone plays a recording from the start each time it is opened."""

    def __init__(self, folder, sound):
        folder.chmod(0o755)
        with wave.open(str(folder / "sound.wav"), "wb") as file:
            file.setparams((1, 2, RATE, 0, "NONE", ""))
            file.writeframes(sound.tobytes())
        (folder / "policy.json").write_text("{}")
        mounts = {Path(__file__).with_name("browser.py"): "/browser.py", folder: "/given", folder / "policy.json": "/etc/chromium/policies/managed/desktop.json"}
        self.name = f"live-trial-browser-{os.getpid()}-{folder.name}"
        self.process = podman(
            "run", "--rm", "--interactive", "--name", self.name, *ISOLATION, "--shm-size", "1g", "--tmpfs", "/tmp:rw,mode=1777", "--tmpfs", "/user:rw,mode=1777",
            *(word for here, there in mounts.items() for word in ("-v", f"{here}:{there}:ro")), image(IMAGES / "desktop"),
            "python3", "-I", "/browser.py", f"http://localhost:8443/?key={KEY}&language=en", "8443", "/given/link", "/given/sound.wav", stdin=PIPE, stdout=PIPE)

    def call(self, method, **params):
        self.process.stdin.write(json.dumps([method, params]).encode() + b"\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())["result"]

    async def sees(self, script, seconds=20):
        """What the script gives in the page, once that is something."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            found = await asyncio.to_thread(self.call, "Runtime.evaluate", expression=script, awaitPromise=True, returnByValue=True, userGesture=True)
            if value := found["result"].get("value"):
                return value
            await asyncio.sleep(0.1)
        raise AssertionError(await asyncio.to_thread(self.call, "Runtime.evaluate", expression="document.body.innerText", returnByValue=True))

    async def click(self, text):
        await self.sees(f"(() => {{ const found = [...document.querySelectorAll('button:not(:disabled)')].find((button) => button.textContent === {json.dumps(text)}); found?.click(); return !!found }})()")

    def leave(self):
        podman("kill", self.name, stdout=DEVNULL, stderr=DEVNULL).wait()
        self.process.wait()


class Able:
    """Stands in for a model that hears somebody and then does the task."""

    name, settings = "able", Settings()

    def start(self):
        self.heard = []

    def step(self, sound, screen, result, send, only_listen):
        self.heard.append(sound)
        obs, task = stages[-1].observe(), CARDS[0].on("en")
        if len(self.heard) > 2 and not task.done(obs):
            x, y = to_command(task.next_actions(obs)[0], obs)["at"]
            send(Click((round(1000 * x / 1280), round(1000 * y / 720))))
        elif len(self.heard) > 2:
            send(Status("finish"))
        return Step(Reply(), "", None)


WATCH = """(() => { const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices); window.given = []
navigator.mediaDevices.getUserMedia = async (wish) => { const stream = await real(wish); given.push(stream); return stream }; return true })()"""
OPEN = "given.flatMap((stream) => stream.getTracks()).filter((track) => track.readyState === 'live').length"


@pytest.mark.container
async def test_a_person_does_a_card_in_a_real_browser(tmp_path, monkeypatch):
    class Noted(Desktop):
        def __init__(self, app):
            stages.append(self)
            super().__init__(app)

    monkeypatch.setattr("live_trial.web.Desktop", Noted)
    out, given = tmp_path / "out", tmp_path / "given"
    for folder in (out, out / "recordings", given):
        folder.mkdir(parents=True)
    voice = np.convolve(np.random.default_rng(1).normal(0, 0.03, 60 * RATE), np.full(9, 1 / 3), "same")
    voice[: RATE // 2] /= 100
    voice[3 * RATE :] /= 100
    site = Site(Able(), out, out / "recordings", CARDS[:2], KEY)
    runner = AppRunner(application(site), access_log=None)
    await runner.setup()
    await UnixSite(runner, str(given / "link")).start()
    (given / "link").chmod(0o666)
    person = Browser(given, (voice * 32768).astype("<i2"))
    try:
        assert await person.sees(WATCH) and await person.sees("document.body.innerText.includes('What isn')")
        await person.sees("!document.querySelector('button').disabled")
        assert await person.sees(f"{OPEN} === 0")
        await person.click("Start")
        await person.sees(f"{OPEN} === 1 && document.body.innerText.includes('Please say it now')")
        await person.sees(f"{OPEN} === 0 && document.body.innerText.includes('dark instead of light')")
        await person.sees("document.querySelector('#keep').click() ?? true")
        await person.click("Start")
        await person.sees("document.body.innerText.includes('It says that it is done.')")
        assert await person.sees(f"{OPEN} === 1")
        await person.sees("[...document.querySelectorAll('button')].find((button) => button.textContent === 'Stop').click() ?? true")
        assert await person.sees(f"{OPEN} === 0", 0.5)
        await person.click("It did it right")
        await person.sees("document.body.innerText.includes('one-on-one')")
        result = json.loads((out / "set_dark_en-live-trained" / "result.json").read_text())
        assert (result["success"], result["stop"], result["person"], result["breaks"]) == (True, "finish", "right", 0)
        assert result["gain"] == pytest.approx(10 ** (-26 / 20) / 0.03, rel=0.15)
        (recording,) = (out / "recordings").iterdir()
        with wave.open(str(recording)) as file:
            kept = np.frombuffer(file.readframes(file.getnframes()), "<i2") / 32768 / result["gain"]
        lag = int(np.argmax(np.correlate(voice[: 4 * RATE], kept[RATE : 2 * RATE], "valid"))) - RATE
        assert np.corrcoef(kept[RATE : 2 * RATE], voice[RATE + lag : 2 * RATE + lag])[0, 1] > 0.9

        await person.click("Start")
        await person.sees(f"{OPEN} === 1")
        await asyncio.sleep(1)
    finally:
        person.leave()
    for _ in range(100):
        await asyncio.sleep(0.1)
        if not site.taken:
            break
    assert len(site.cards) == 1 and not (out / "cal_move_1on1_en-live-trained" / "result.json").exists()
    log = eventlog.load(out / "cal_move_1on1_en-live-trained" / "cal_move_1on1_en-live-trained.jsonl")
    assert eventlog.check(log) == [] and log.all("end")[0]["reason"] == "error"
    await runner.cleanup()
