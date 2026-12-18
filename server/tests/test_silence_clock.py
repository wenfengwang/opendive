"""The engine hands each unit the audio that arrived since the unit before, a packet or so off the unit's length; one quiet
unit after speech must still count as one unit of silence in both backends that use `DraftGate`."""

import numpy as np

from sd_server.cascade.backend import CascadeBackend
from sd_server.cascade.executor import Executor
from sd_server.cascade.fake import FakeTranscriber
from sd_server.model.gated_turn import GatedTurnBackend
from sd_server.model.turn_policy import DraftGate, silence

from test_cascade_backend import models  # noqa: F401
from test_gated_turn import FRAME, Respond, text

PACKET = 320
SPEECH = np.full(4000 + PACKET, 0.2, np.float32)
SHORT_QUIET = np.zeros(4000 - PACKET, np.float32)


def feed(backend, audio, t):
    backend.prefill(audio, FRAME, t)
    return list(backend.generate())


def test_silence_is_the_time_on_the_unit_clock_since_the_last_loud_unit():
    assert silence(0.5, 0.75) == 0.25
    assert silence(0.5, 1.0) == 0.5


def test_the_default_backend_drafts_and_commits_in_the_first_quiet_unit_when_it_carries_a_packet_less_audio():
    backend = GatedTurnBackend(Respond([["click 4,4", "\n"]]), DraftGate(0.25, 0.25))
    backend.reset("")
    feed(backend, SPEECH, 0.25)
    assert text(feed(backend, SHORT_QUIET, 0.5)) == "click 4,4\n"


def test_the_cascade_drafts_and_commits_in_the_first_quiet_unit_when_it_carries_a_packet_less_audio(models):
    m = models(act=lambda body: ["click 500,500\n"])
    backend = CascadeBackend(FakeTranscriber("click send"), Executor(m.server.url, "m"), DraftGate(0.25, 0.25), slice_seconds=0.5)
    backend.reset("PROMPT")
    feed(backend, SPEECH, 0.25)
    assert text(feed(backend, SHORT_QUIET, 0.5)) == "click 500,500\n"

