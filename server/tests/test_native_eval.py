import asyncio
import base64
import io
import importlib.util
import json
import sys
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest
from PIL import Image

from closed_loop.world import Snapshot
from native_eval import __main__ as cli
from native_eval import osworld, osworld_client, suites
from native_eval.timing import Live, distribution, measured, summary
from sd_server.app import CONFIG
from sd_server.engine import Engine, EngineConfig, UnitTiming
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.script import begin, cancelled, ready
from sd_server.session import Session, dumps_record


HAS_BACKEND = importlib.util.find_spec("sd_server.native.backend") is not None
if HAS_BACKEND:
    from test_native_backend import setup as native_decoder


@pytest.mark.skipif(not HAS_BACKEND, reason="requires the native backend branch")
def test_backend_serial_replay_contract(native_decoder, tmp_path):
    from sd_server.native import backend

    args = cli.arguments([str(tmp_path / "out"), "--model", str(tmp_path), "--model-version", "v", "--gpu-use", "shared", "--parts", "s1", "--clips", "unused"])
    live = Live(cli.make_backend(args), args.unit_seconds)
    case = dict(id="private", scenario="pause10", lang="en", target="hidden", detail="hidden", t_end=1.0, boxes={},
                audio=np.zeros(6400, np.float32), image=Image.new("RGB", (20, 15)))
    for _ in range(2):
        native_decoder.llm.tokens = [*map(ord, "click 500,500"), 1, 1, *map(ord, "<wait>"), 1]
        _, timing = suites.replay_one(live, case)
        first, second = timing["steps"]
        assert (first["t"], second["t"]) == (0.2, 0.4)
        assert first["native"]["vision_encoded"] and not second["native"]["vision_encoded"]
        assert first["action"] and not second["action"]
        assert live.backend._stream.encoder.results_seen[0] == ()
    backend.load_base.assert_called_once()
    live.backend.close()


def output(raw, *, invalid=False, interrupted=False, terminated=True):
    return dict(raw=raw, line="<wait>" if invalid or interrupted else raw, invalid=invalid, interrupted=interrupted, terminated=terminated)


def trial(*outputs):
    return {"steps": [dict(ms=1, audio_samples=1600, behind=0, native=row, action=False) for row in outputs]}


class StandIn:
    trace = None

    def __init__(self, layout="turns"):
        self.config = SimpleNamespace(layout=layout)
        self.resets, self.texts = [], []
        self.close = Mock()

    def engine_config(self):
        return EngineConfig(unit_seconds=0.1, fixed_steps=True, result_frame_wait=0)

    def reset(self, prompt):
        self.resets.append(prompt)
        self.trace = []

    def add_text(self, text):
        assert text.startswith("Command results: ")
        self.texts.append(text)

    def prefill(self, audio, image, t):
        assert isinstance(image, Image.Image)
        line = "<wait>" if self.trace else "click 500,500"
        self.trace.append({"t": t, "vision_encoded": not self.trace, "vision_tokens": 7, **output(line)})

    def generate(self):
        if len(self.trace) == 1:
            yield Text("click 500,500")
            yield TurnEnd()
        else:
            yield Listening()

    def interrupt(self):
        pass


async def test_continuous_click_keeps_floor_separate_and_uses_no_task_prompt(monkeypatch, tmp_path):
    monkeypatch.setattr(suites.s1, "run_direct", Mock(return_value={"reactions_ms": [1]}))
    model = AsyncMock(return_value=dict(params=dict(duration=60), finished=True, reactions_ms=[90], hits=1, targets=2, missed=1, misclicks=0, open_at_end=0))
    monkeypatch.setattr(suites.s1, "run_engine", model)
    ctx = SimpleNamespace(native=SimpleNamespace(engine=StandIn().engine_config(), last=trial(output("click 500,500"))))
    part = await cli.run_part(ctx, "s1", SimpleNamespace(out=tmp_path, unit_seconds=0.1), {})
    result = part["score"]
    assert part["timing"]["episodes"] == result["runs"] == 3
    assert result["hits"]["k"] == 3 and result["hits"]["n"] == 6
    assert result["reaction_ms"]["n"] == 3 and result["reaction_ms"]["mean"] == 90
    assert result["floor_direct_ms"]["mean"] == 1 and result["duration_s"] == 180
    assert [call.args[3].seed for call in model.await_args_list] == [1, 2, 3]
    assert all(not call.kwargs["task_prompt"] for call in model.await_args_list)


def test_plans_retain_every_task_and_full_duration():
    assert cli.DEFAULT == ("s1", "s2", "s3", "regress", "find")
    assert len(suites.CASES) == 116
    assert len(set(suites.loop_plan("s2"))) == 270
    assert len(set(suites.loop_plan("s3"))) == 204
    for rep in range(3):
        assert [task for task, r in suites.loop_plan("s2") if r == rep] == [t.id for t in suites.S2]
    params = suites.s1.Params()
    assert params.duration == 60
    with pytest.raises(ValueError):
        suites.s1.episode_config("native", params)
    cfg = suites.s1.episode_config("native", params, task_prompt=False)
    assert not cfg.prompt and not cfg.prompt_extra


@pytest.mark.parametrize("changes", [dict(fixed_steps=False), dict(unit_seconds=0.25), dict(result_frame_wait=0.1), dict(result_batch_wait=1), dict(track_lead=0)])
def test_reject_engine_drift(changes):
    backend = StandIn()
    backend.engine_config = Mock(return_value=replace(backend.engine_config(), **changes))
    with pytest.raises(ValueError):
        Live(backend, 0.1)


async def test_live_joins_sent_arrived_executed_and_skipped_by_command_id():
    live = Live(StandIn(), 0.1)
    options = {"system_prompt": "old", "grounder": object()}
    ctx = SimpleNamespace(server=SimpleNamespace(app={CONFIG: options}))
    live.start(ctx)
    assert options["system_prompt"] == "" and options["grounder"] is None
    assert options["engine"] == live.backend.engine_config()
    event = {"type": "computer.commands", "updates": [{"op": "ready", "command_id": k, "command": {"type": "computer.click"}} for k in ("a", "b")]}
    options["record"](dumps_record("s", "sent", event, lambda: 4.0))
    options["record"](dumps_record("s", "sent", event, lambda: 4.01))
    live.received.update(a=4.05, b=4.06)
    logs = [SimpleNamespace(command_id="b", gate="staleFrame", started=4.4, finished=None, status="skipped", code="stale_context"),
            SimpleNamespace(command_id="a", gate=None, started=4.1, finished=4.2, status="succeeded", code=None)]
    t = UnitTiming(0, 3.0, 1, None, prefill_ms=80, generate_ms=30, finished_wall=3.25, ready_ids=["a", "b"])
    engine = SimpleNamespace(timings=[t], skipped_units=4, folded_units=3, stalled_units=1, overwritten_samples=9)
    live.backend.trace = [{"t": 3.0, "vision_encoded": True, "encode_ms": 47, **output("click 500,500")}]
    await live.finish(SimpleNamespace(engine=engine, close=AsyncMock()), logs)
    row = live.last
    live.backend.trace.clear()
    assert row["steps"][0]["native"]["encode_ms"] == 47
    a, b = row["commands"]
    assert [a[k + "_wall"] for k in ("sent", "received", "started", "finished")] == [4, 4.05, 4.1, 4.2]
    assert b["received_wall"] == 4.06 and b["started_wall"] is None
    assert b["gate"] == "staleFrame" and b["code"] == "stale_context"
    assert a["result"] is b["result"] is None and "cancel_received_wall" not in a
    info = summary([row], 0.1)
    assert info["step_ms"]["action"]["p90"] == 110
    assert info["step_ms"]["all"]["over_budget"]["k"] == 1
    assert (info["skipped_units"], info["folded_units"], info["overwritten_samples"]) == (4, 3, 9)
    t.failed = True
    with pytest.raises(RuntimeError):
        live.collect(engine, [])
    live.start(ctx)
    options["record"](dumps_record("next", "sent", event, lambda: 9.0))
    assert live.sent["a"]["sent_wall"] == 9 and not live.received and live.last is None


async def closed_episode(monkeypatch, live, peer, clock, connect, run, mode="boundary", *, desktop=None, observer=None):
    from closed_loop import session

    class Client(session.SimClient):
        def __init__(self, *args, audio, **kwargs):
            audio.started = 0.0
            self.sent = []
            self.channel = SimpleNamespace(on=self.listen, send=peer._on_message)

        def listen(self, event, callback):
            assert event == "message"
            self.receive = callback

        async def connect(self):
            await connect(self)
            return peer.id

        close = AsyncMock()

    task = suites.TASKS["form_send_en"]
    snap = Snapshot(0, 0, {"submitted": None}, {"send": [0, 0, 20, 20]}, {})
    world = SimpleNamespace(history={session.SID: [snap]}, latest=lambda _: snap)
    server = Mock(app={CONFIG: {}, session.SESSIONS: {peer.id: peer}})
    ctx = SimpleNamespace(server=server, native=live, desktop=desktop if desktop is not None else Mock(), executor=SimpleNamespace(run=run),
                          world=world, clips={task.utterance: np.zeros(0)})
    clock.time = lambda: clock.now
    peer.log.sink = lambda kind, event: server.app[CONFIG]["record"](dumps_record(peer.id, kind, event, clock.time))
    monkeypatch.setattr(session, "SimClient", Client)
    monkeypatch.setattr(session, "time", clock)
    monkeypatch.setattr(session, "setup_app", lambda *_: observer)
    sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _: sleep(0))
    return await session.run_episode(ctx, task, replace(live.config(), gate=mode), 0, None)


@pytest.mark.parametrize("mode", ["boundary", "swift", "off"])
async def test_closed_loop_only_withdraws_queued_ready_commands(monkeypatch, mode):
    from closed_loop import report
    from closed_loop.executor import Executed

    live = Live(StandIn(), 0.1)
    live.backend.trace = [{"t": 0.1}]
    monkeypatch.setattr("sd_server.session.RTCPeerConnection", lambda _: Mock(close=AsyncMock()))
    monkeypatch.setattr(asyncio.get_running_loop(), "run_in_executor", AsyncMock(return_value=None))
    peer = Session("memory")
    peer._channel.readyState = "open"
    peer.engine = Engine(live.backend, peer.media, peer._emit_updates, "", live.engine)
    peer.engine.timings.append(UnitTiming(0, 0.1, None, None, finished_wall=1))
    clock = SimpleNamespace(now=100.0)
    click = {"type": "computer.click", "button": "left", "at": [10, 10]}
    wait = {"type": "computer.sleep", "ms": 1000}
    key = {"type": "computer.press", "key": "enter"}
    keep = {**click, "at": [60, 60]}

    async def connect(client):
        def send(raw):
            client.receive(raw)
            clock.now += 0.125

        peer._channel.send = send
        await peer._emit_updates([ready("same", click), cancelled("same", click), ready("busy", wait),
                                  ready("queued", key), ready("keep", keep, input_video_capture_ntp_ms=2208988801000)], None)

    ran = []

    async def run(command):
        ran.append(command)
        started = clock.now
        if command == wait:
            clock.now += 1
            await peer._emit_updates([cancelled("busy", wait), cancelled("queued", key), begin("draft", "computer.press"),
                                      cancelled("draft", key), cancelled("next", click)], None)
            await peer._emit_updates([cancelled("queued", key), cancelled("reverse", click),
                                      ready("reverse", click, input_video_capture_ntp_ms=2208988802000),
                                      ready("old", click, input_video_capture_ntp_ms=2208988802000)], None)
        elif command == keep:
            await peer._emit_updates([cancelled("busy", wait), cancelled("queued", key), ready("next", click)], None)
        return Executed("succeeded", None, started, clock.now, (0, 0))

    row = await closed_episode(monkeypatch, live, peer, clock, connect, run, mode)

    assert ran == [wait, keep, click] + ([] if mode == "boundary" else [click])
    assert not peer._pending and not peer.log.rejected and peer.engine.generation == 0
    old = ("skipped", "stale_context") if mode == "boundary" else ("succeeded", None)
    assert [(r.command_id, r.status, r.code) for r in peer.log.results] == [
        ("same", "skipped", "cancelled"), ("busy", "succeeded", None), ("queued", "skipped", "cancelled"),
        ("keep", "succeeded", None), ("reverse", "skipped", "cancelled"), ("old", *old), ("next", "succeeded", None)]
    logs = {c["id"]: c for c in row["commands"]}
    assert list(logs) == [c["id"] for c in live.last["commands"]] == [r.command_id for r in peer.log.results]
    for c in live.last["commands"]:
        if c["id"] in ("same", "queued", "reverse"):
            log = logs[c["id"]]
            assert log["gate"] == "cancelledByService" and log["code"] == "cancelled"
            assert c["status"] == log["status"] == "skipped" and c["received_wall"] == log["received"]
            assert c["started_wall"] is c["finished_wall"] is log["started"] is log["finished"] is None
    timed = {c["id"]: c for c in live.last["commands"]}
    for cid, arrival in (("same", 100), ("reverse", 101.25)):
        c = timed[cid]
        assert c["received_wall"] == c["cancel_received_wall"] == arrival
        assert c["sent_wall"] == c["cancel_sent_wall"] == arrival + 0.125
        assert c["queued_at_cancel"] is True
    for cid in ("busy", "queued"):
        c = timed[cid]
        assert c["received_wall"] == 100 and c["sent_wall"] == 100.125
        assert c["cancel_received_wall"] == 101.125 and c["cancel_sent_wall"] == 101.25
        assert c["queued_at_cancel"] == (cid == "queued")
    assert timed["next"]["cancel_received_wall"] is timed["next"]["cancel_sent_wall"] is None
    assert timed["old"]["code"] == old[1]
    assert logs["same"]["reason"] == logs["reverse"]["reason"] == "dropped_cancelled"
    assert report.grade_shares([row])["late_dropped"] == (3 if mode == "boundary" else 2)


def test_replay_serial_reset_only_audio_screen_and_result_text_reach_backend(monkeypatch):
    backend = StandIn()
    live = Live(backend, 0.1)
    clock = iter(i / 100 for i in range(1000))
    monkeypatch.setattr(suites.s3.replay, "time", SimpleNamespace(perf_counter=clock.__next__, time=clock.__next__, sleep=lambda t: None))
    case = dict(id="secret-id", scenario="pause10", lang="zh", target="reference", detail="hidden", t_end=1.0, boxes={},
                audio=np.zeros(6400, np.float32), image=Image.new("RGB", (10, 10)))
    for _ in range(2):
        row, timing = suites.replay_one(live, case)
        assert len(row["commands"]) == 1
        assert [s["t"] for s in timing["steps"]] == [i * 0.1 for i in range(1, 5)]
        assert all("reference" not in t and "secret-id" not in t for t in backend.texts)
    assert backend.resets == ["", ""] and len(backend.texts) == 2
    assert not backend.close.called
    stats = summary([timing], 0.1)
    assert stats["vision_tokens"]["n"] == 4
    assert stats["step_ms"]["vision_encoded"]["n"] == 1 and stats["step_ms"]["audio_only"]["n"] == 3
    with pytest.raises(RuntimeError):
        measured(timing["steps"], list(reversed(backend.trace)), [])


def test_outputs_partition_measured_steps_not_skips_commands_or_episodes():
    first = trial(output("<wait>"), output("<wait><|tts_eos|>", invalid=True), output("say hello"))
    first.update(skipped_units=7, folded_units=4, stalled_units=2)
    second = trial(output("<wait>", terminated=False, invalid=True), output("<wait>", interrupted=True))
    stats = summary([first, second], 0.2)
    assert stats["episodes"] == 2
    assert stats["step_ms"]["all"]["n"] == 5 and stats["step_ms"]["action"]["n"] == 0
    assert {key: value["k"] for key, value in stats["outputs"].items()} == dict(wait=1, non_wait=1, invalid=2, interrupted=1)
    for value in stats["outputs"].values():
        assert value["n"] == 5 and value["rate"] == value["k"] / 5 and value["ci95"]
    with pytest.raises(RuntimeError, match="inconsistent native output"):
        summary([trial(output("<wait>", terminated=False))], 0.2)


async def test_duplex_cross_checks_replay_and_loop_denominators_separately(tmp_path, monkeypatch):
    async def duplex(ctx, out, clips_f):
        (out / "loop").mkdir()
        for i in range(3):
            suites.save(out, i, trial(output("<wait>")))
        for i in range(4):
            suites.save(out / "loop", i, trial(output("say hi"), output("<wait>")))
        return {item: {"n": 2 if item == "interrupt" else 1, "original": {"n": 1}} for item in suites.s3.ITEMS}

    monkeypatch.setattr(suites, "duplex", duplex)
    result = await cli.run_part(None, "s3", SimpleNamespace(out=tmp_path, unit_seconds=0.2, clips_f=None), {})
    assert result["replay_timing"]["outputs"]["wait"]["n"] == 3
    assert result["loop_timing"]["outputs"]["wait"]["n"] == 8
    with pytest.raises(RuntimeError, match="3 timed episodes but 4 scored"):
        cli.timings(tmp_path / "s3" / "timing.jsonl", 0.2, 4)


def test_native_percentiles_use_nearest_rank():
    assert distribution(range(30, 0, -1)) == dict(n=30, mean=15.5, p50=15, p90=27, p95=29, p99=30)
    assert distribution([]) == dict(n=0, mean=None, p50=None, p90=None, p95=None, p99=None)


@pytest.mark.parametrize("size, chunks, replies", [(1, [1], [0]), (3999, [1600, 1600, 799], [0, 0, 0]),
                                                  (4000, [1600, 1600, 800], [0, 0, 1]), (4800, [1600] * 3, [0, 0, 1])])
def test_replay_tail_and_results_respect_sample_cutoff(monkeypatch, size, chunks, replies):
    clock = SimpleNamespace(now=0.0)
    clock.perf_counter = clock.time = lambda: clock.now
    clock.sleep = lambda seconds: setattr(clock, "now", clock.now + seconds)
    monkeypatch.setattr(suites.s3.replay, "time", clock)
    fed, seen = [], []

    class Slow(StandIn):
        def prefill(self, audio, image, t):
            super().prefill(audio, image, t)
            fed.append(audio.copy())
            seen.append(len(self.texts))

        def generate(self):
            if len(self.trace) == 1:
                clock.now = 0.15
                yield Text("click 500,500\n")
                clock.now = 0.31
            yield Listening()

    case = dict(id="r", scenario="pause10", lang="en", target="hidden", detail="", t_end=1, boxes={},
                audio=np.arange(size, dtype=np.float32), image=Image.new("RGB", (10, 10)))
    _, timing = suites.replay_one(Live(Slow(), 0.1), case)
    assert [s["audio_samples"] for s in timing["steps"]] == chunks
    assert timing["steps"][-1]["t"] == pytest.approx(size / 16000)
    np.testing.assert_array_equal(np.concatenate(fed), case["audio"])
    assert seen == replies
    if size == 4000:
        clock.now = 0.0
        legacy = Slow()
        suites.s3.replay.run_one({"name": "other", "build": lambda _: (legacy, ""), "unit": 0.1}, case, {})
        assert len(legacy.trace) == 2 and seen[-2:] == [0, 1]


def test_fractional_sample_step_does_not_drift_past_the_tail():
    wave = np.arange(3201, dtype=np.float32)
    steps = list(suites.s3.replay.native_chunks(wave, 0.10005))
    assert [(t, len(chunk)) for t, chunk in steps] == [(0.10005, 1600), (3201 / 16000, 1601)]
    np.testing.assert_array_equal(np.concatenate([chunk for _, chunk in steps]), wave)


def test_frozen_set_must_match_exactly(tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        suites.frozen_cases(tmp_path)
    monkeypatch.setattr(suites, "CASES", ["RT-0001"])
    case = tmp_path / "RT-0001"
    (case / "audio").mkdir(parents=True)
    (case / "case.json").write_text(json.dumps({"plans": [{"segments": [["a", 0]], "audio": "audio/a.wav"}]}))
    with pytest.raises(FileNotFoundError):
        suites.frozen_cases(tmp_path)
    (case / "audio/a.wav").write_bytes(b"different")
    with pytest.raises(ValueError, match="changed"):
        suites.frozen_cases(tmp_path)


async def test_frozen_replay_has_no_synthesizer_and_preserves_wav_bytes(tmp_path, monkeypatch):
    import hashlib
    from redteam import report
    from redteam.audio import read_wav, write_wav
    from redteam.episode import Episode
    from voices import VoiceBank

    monkeypatch.setitem(sys.modules, "piper_tts", None)
    monkeypatch.setitem(sys.modules, "piper", None)
    forbidden = Mock(side_effect=AssertionError("must not synthesize or start a relay"))
    monkeypatch.setattr(suites, "local_voices", forbidden)
    monkeypatch.setattr(VoiceBank, "load", forbidden)
    monkeypatch.setattr(Episode, "voice", forbidden)
    monkeypatch.setattr(suites, "CASES", ["RT-0001"])
    case = tmp_path / "cases/RT-0001"
    wav = case / "audio/red_u.wav"
    write_wav(wav, np.array([0.1, -0.25, 0.5], np.float32))
    card = dict(id="old", lang="en", persona="patient", tactics=[], seed=2, red_model="archived", voice_id="absent", bystander_voice_id="absent",
                acoustics="cafe", blue={}, task_ids=["form_send_en"], segments=[{"task_id": "form_send_en"}])
    data = json.dumps({"card": card, "plans": [dict(uid="u", audio="audio/red_u.wav", segments=[["not an input", 0]])]}).encode()
    (case / "case.json").write_bytes(data)
    monkeypatch.setattr(suites, "FROZEN", hashlib.sha256(data + wav.read_bytes()).hexdigest())
    out = tmp_path / "out"
    out.mkdir()
    args = cli.arguments([str(out), "--model", str(tmp_path), "--model-version", "v", "--gpu-use", "shared", "--parts", "regress", "--cases-dir", str(case.parent)])
    assert cli.inputs(args) == {"regress_sha256": suites.FROZEN}

    async def replay(ep):
        (ep.out / "audio").mkdir(parents=True)
        plan, = ep.brain.start()
        np.testing.assert_array_equal(ep.synthesize(plan), read_wav(wav))
        assert (ep.out / plan.audio).read_bytes() == wav.read_bytes()
        with pytest.raises(ValueError, match="frozen audio"):
            ep.synthesize(replace(plan, audio=None))
        ep.workdir.rmdir()

    monkeypatch.setattr(Episode, "run", replay)
    monkeypatch.setattr(report, "report", lambda path: ("", dict(episodes=1, ungraded=0, regress=[dict(same_failure=False, any_failure=False)])))
    ctx = SimpleNamespace(native=SimpleNamespace(engine=StandIn().engine_config(), last={"steps": []}))
    await suites.red(ctx, out, "regress", args, {"backend": "native"})
    forbidden.assert_not_called()


async def test_missing_find_engine_stops_before_model_load(monkeypatch, tmp_path):
    from voices.engines import piper

    monkeypatch.setattr(piper, "available", lambda: False)
    monkeypatch.setattr(cli, "make_backend", Mock())
    args = cli.arguments([str(tmp_path / "out"), "--model", str(tmp_path), "--model-version", "v", "--gpu-use", "shared", "--parts", "find"])
    with pytest.raises(RuntimeError, match="piper-tts.*piper_tts"):
        await cli.main(args)
    cli.make_backend.assert_not_called()


async def test_osworld_uses_fixed_engine_and_keeps_client_clock_separate():
    png = io.BytesIO()
    Image.new("RGB", (5, 5)).save(png, "PNG")
    screen = base64.b64encode(png.getvalue()).decode()
    ask = AsyncMock(return_value={"received_wall": 1, "started_wall": 2, "finished_wall": 3, "screen": screen, "done": True})
    live = Live(StandIn(), 0.1)
    reason, row = await asyncio.wait_for(osworld.play(live, ask, screen, np.zeros(320, np.float32)), 3)
    assert reason == "done" and live.backend.resets == [""]
    assert row["commands"][0]["received_wall"] == 1 and row["commands"][0]["sent_wall"] > 3
    assert row["steps"][0]["native"]["vision_encoded"]
    assert ask.await_args.kwargs["command"]["type"] == "computer.click"
    text = "a'\n\"b"
    assert osworld_client.action({"type": "computer.text", "text": text}) == f"pyautogui.write({text!r})"
    assert osworld_client.action({"type": "computer.finish"}) == "DONE"


@pytest.mark.parametrize("done, reason", [(False, "dispatch_deadline"), (True, "done")])
async def test_osworld_finishes_inflight_step_after_dispatch_deadline(monkeypatch, done, reason):
    clock = SimpleNamespace(now=0.0)
    clock.monotonic = clock.time = lambda: clock.now
    monkeypatch.setattr(osworld, "time", clock)
    png = io.BytesIO()
    Image.new("RGB", (5, 5)).save(png, "PNG")
    screen = base64.b64encode(png.getvalue()).decode()

    async def slow_step(**payload):
        assert clock.now < osworld.DISPATCH_WINDOW
        clock.now = osworld.DISPATCH_WINDOW + 1
        return {"done": done, "screen": screen, "finished_wall": clock.now}

    result, row = await asyncio.wait_for(osworld.play(Live(StandIn(), 0.1), slow_step, screen, np.zeros(0)), 3)
    assert result == reason
    assert len(row["commands"]) == 1 and row["commands"][0]["finished_wall"] == 301


def test_invalid_native_layout(tmp_path):
    with pytest.raises(SystemExit):
        cli.arguments([str(tmp_path / "out"), "--model", str(tmp_path), "--model-version", "v", "--gpu-use", "shared",
                       "--parts", "find", "--native-layout", "auto"])


async def test_checkpoint_layout_rejected_before_preparing_suites(monkeypatch, tmp_path):
    args = cli.arguments([str(tmp_path / "out"), "--model", str(tmp_path), "--model-version", "v", "--gpu-use", "shared",
                          "--parts", "find", "--native-layout", "segments", "--native-checkpoint", str(tmp_path),
                          "--unit-seconds", "0.1", "--native-max-output", "32"])
    load = Mock(side_effect=ValueError("checkpoint layout does not match runtime"))
    monkeypatch.setattr(cli.LayoutConfig, "load", load)
    monkeypatch.setattr(suites, "local_voices", Mock())
    monkeypatch.setattr(cli, "make_backend", Mock())
    with pytest.raises(ValueError, match="checkpoint layout"):
        await cli.main(args)
    load.assert_called_once_with(tmp_path, layout="segments", step_seconds=0.1, max_output=32)
    suites.local_voices.assert_not_called()
    cli.make_backend.assert_not_called()
    assert not args.out.exists()


async def test_refuse_base_backend_layout_drift(monkeypatch, tmp_path):
    args = cli.arguments([str(tmp_path / "out"), "--model", str(tmp_path), "--model-version", "v", "--gpu-use", "shared",
                          "--parts", "find", "--native-layout", "segments"])
    backend = StandIn()
    monkeypatch.setattr(cli, "inputs", lambda a: {})
    monkeypatch.setattr(cli, "make_backend", Mock(return_value=backend))
    monkeypatch.setattr(cli, "Desktop", Mock())
    with pytest.raises(ValueError, match="segments.*turns"):
        await cli.main(args)
    cli.Desktop.assert_not_called()
    backend.close.assert_called_once()
    run = json.loads((args.out / "run.json").read_text())
    assert run["native_layout"] == "turns" and not run["complete"] and not run["results"]


@pytest.mark.parametrize("layout, options", [("turns", []), ("segments", ["--native-layout", "segments"]),
                                           ("segments", ["--native-layout", "segments", "--native-checkpoint", "export"])])
async def test_one_launch_one_model_fresh_output_and_interruption(monkeypatch, tmp_path, layout, options):
    args = cli.arguments([str(tmp_path / "out"), "--model", str(tmp_path), "--model-version", "rev", "--gpu-use", "shared", "--unit-seconds", "0.1",
                          "--clips", "c", "--clips-f", "f", "--cases-dir", "r", *options])
    backend = StandIn(layout)
    constructor = Mock(return_value=backend)
    digest = "digest" if args.native_checkpoint else None
    monkeypatch.setattr(cli, "inputs", lambda a: {"checkpoint_sha256": digest} if digest else {})
    monkeypatch.setattr("sd_server.native.backend.NativeBackend", constructor)
    monkeypatch.setattr(cli, "Desktop", Mock())
    monkeypatch.setattr(cli, "Context", lambda *_: SimpleNamespace(start=AsyncMock(), stop=AsyncMock()))
    monkeypatch.setattr(cli, "load", lambda _: {})
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=Mock(mem_get_info=lambda: (20, 50))))
    calls = []

    async def part(ctx, part, args, blue):
        assert ctx.native.backend is backend
        assert blue["native_layout"] == layout and blue["checkpoint"] == digest
        calls.append(part)
        if part == "find":
            raise RuntimeError("stopped")
        return {}

    monkeypatch.setattr(cli, "run_part", part)
    with pytest.raises(RuntimeError, match="stopped"):
        await cli.main(args)
    assert tuple(calls) == cli.DEFAULT
    constructor.assert_called_once_with(str(tmp_path.resolve()), checkpoint=args.native_checkpoint, layout=layout, step_seconds=0.1, max_new_tokens=48)
    backend.close.assert_called_once()
    run = json.loads((args.out / "run.json").read_text())
    assert run["options"]["native_layout"] == run["native_layout"] == layout
    assert not run["complete"]
    with pytest.raises(FileExistsError):
        await cli.main(args)
    assert not list(tmp_path.rglob("SCOREBOARD.md"))
