import asyncio
import time


from sd_server.cascade.asr import HttpTranscriber
from sd_server.cascade.backend import CascadeBackend
from sd_server.cascade.executor import Executor
from sd_server.cascade.fake import FakeOpenAI
from sd_server.cascade.judge import TextJudge
from sd_server.cascade.prompt import TEXT_JUDGE_PROMPT, executor_prompt
from sd_server.cascade.reflex import Reflex
from sd_server.engine import EngineConfig
from sd_server.grounding.fake import FakeGrounder
from sd_server.media import MediaConfig
from sd_server.model.turn_policy import DraftGate
from sd_server.simclient import NumberedVideoTrack, ToneAudioTrack

from conftest import TOKEN


class SpokenTrack(ToneAudioTrack):
    """A tone during the given windows (seconds after the first sample) and silence elsewhere."""

    def __init__(self, windows):
        super().__init__(220.0, 0.5)
        self.windows = windows

    async def recv(self):
        frame = await super().recv()
        t = (self._samples - 960) / 48_000
        if not any(start <= t < end for start, end in self.windows):
            frame.planes[0].update(bytes(len(bytes(frame.planes[0]))))
        return frame


def updates(client):
    return [u for e in client.events if e["type"] == "computer.commands" for u in e["updates"]]


async def until(predicate, timeout=15.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "timed out"
        await asyncio.sleep(0.05)


async def start(serve, clients, chat, *, said, windows, reflex=False, grounder=None):
    models = FakeOpenAI(lambda body: ["complete"] if body["messages"][0]["content"] == TEXT_JUDGE_PROMPT else chat(body), transcribe=lambda seconds: said(seconds))
    backend = CascadeBackend(HttpTranscriber(models.url, "asr"), Executor(models.url, "qwen3.8"), DraftGate(0.25, 0.25, use_judge=True, patience=2.5),
                             judge=TextJudge(models.url, "qwen3.8"), reflex=Reflex.load() if reflex else None)
    running = await serve(token=TOKEN, backend=lambda: backend, grounder=(lambda: grounder) if grounder else None,
                          system_prompt=executor_prompt(4, described=grounder is not None), engine=EngineConfig(unit_seconds=0.25),
                          media=MediaConfig(first_frame_timeout=5, clock_sync_timeout=3))
    client = clients(running.url, video=NumberedVideoTrack(), audio=SpokenTrack(windows))
    session = running.sessions[await client.connect()]
    return models, backend, session, client


async def test_speech_becomes_text_then_a_gated_executor_answer_then_a_command_update(serve, clients):
    replies = iter([["click 500,500\n"], ["none"]])
    models, backend, session, client = await start(serve, clients, lambda body: next(replies), said=lambda s: "click the send button", windows=[(2.0, 2.8)])
    try:
        await until(lambda: updates(client))
        [click] = updates(client)
        assert click["op"] == "ready" and click["command"] == {"type": "computer.click", "button": "left", "at": [640, 360]}
        assert click["input_video_capture_ntp_ms"] in {t.frame_capture_ntp_ms for t in session.engine.timings}
        assert len(models.transcriptions) == 1 and 0.6 < models.transcriptions[0] < 1.0
        executor = [b for b in models.requests if b["messages"][0]["content"] != TEXT_JUDGE_PROMPT]
        assert executor[0]["messages"][-1]["content"][-1]["text"] == "The user said: click the send button"
        await until(lambda: len(executor) < len([b for b in models.requests if b["messages"][0]["content"] != TEXT_JUDGE_PROMPT]))
        follow = [b for b in models.requests if b["messages"][0]["content"] != TEXT_JUDGE_PROMPT][1]
        assert follow["messages"][-1]["content"][-1]["text"] == "Command results: cmd_1 click at 640,360: succeeded"
        record = backend.trace[0]
        assert record["outcome"] == "committed" and record["said"] == "click the send button"
        times = record["times"]
        assert times["speech_end"] <= times["started"] <= times["transcribed"] <= times["first_line"] <= times["released"]
        assert times["released"] - times["speech_end"] < 1.5
    finally:
        models.close()


async def test_a_reflex_phrase_reaches_the_client_as_a_scroll_without_any_model_call(serve, clients):
    models, backend, session, client = await start(serve, clients, lambda body: ["none"], said=lambda s: "Scroll down.", windows=[(2.0, 2.6)], reflex=True)
    try:
        await until(lambda: updates(client))
        assert [u["command"] for u in updates(client)] == [{"type": "computer.scroll", "dy": 400, "dx": 0}]
        await asyncio.sleep(0.6)
        assert models.requests == []
        assert backend.trace[0]["source"] == "reflex:scroll_down"
    finally:
        models.close()


async def test_a_described_target_is_placed_by_the_grounder(serve, clients):
    grounder = FakeGrounder({"the Send button": (900.0, 650.0)})
    replies = iter([['click "the Send button"\n'], ["none"]])
    models, backend, session, client = await start(serve, clients, lambda body: next(replies), said=lambda s: "send it",
                                                   windows=[(2.0, 2.6)], grounder=grounder)
    try:
        await until(lambda: len(backend.trace) >= 2 and backend.trace[1]["outcome"] is not None)
        follow = backend.trace[1]
        assert follow["source"] == "follow" and follow["outcome"] == "committed" and follow["raw"] == "none"
        assert models.requests[-1]["messages"][-1]["content"][-1]["text"] == "Command results: cmd_1 click at 900,650: succeeded"
        [click] = updates(client)
        assert click["command"] == {"type": "computer.click", "button": "left", "at": [900, 650]}
        assert [e["updates"] for e in session.log.sent if e["type"] == "computer.commands"] == [[click]]
        assert grounder.calls == [((1280, 720), "the Send button")]
        assert "never write coordinates" in models.requests[-1]["messages"][0]["content"]
    finally:
        models.close()


async def test_speaking_again_stops_the_lines_the_executor_has_not_written(serve, clients):
    replies = iter([["click 100,100\n", 1.5, "click 900,900\n"], ["none"]])
    heard = iter(["fill in the form", "stop"])
    models, backend, session, client = await start(serve, clients, lambda body: next(replies, ["none"]), said=lambda s: next(heard, "stop"),
                                                   windows=[(2.0, 2.6), (3.4, 3.8)])
    try:
        await until(lambda: len(backend.trace) >= 2 and backend.trace[1]["outcome"] is not None)
        await asyncio.sleep(1.5)
        assert [u["command"]["at"] for u in updates(client)] == [[128, 72]]
        assert backend.trace[0]["outcome"] == "cancelled: speech resumed"
        assert models.aborted
    finally:
        models.close()
