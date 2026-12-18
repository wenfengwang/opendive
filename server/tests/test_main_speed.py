import sys

from sd_server import __main__ as cli
from sd_server.cascade import backend as cascade


def run(monkeypatch, *argv):
    made, seen = {}, {}
    monkeypatch.setattr(cli, "create_app", lambda **kwargs: made.update(kwargs) or object())
    monkeypatch.setattr(cli.web, "run_app", lambda *a, **k: None)
    monkeypatch.setattr(cascade, "cascade_backend", lambda *a, **kwargs: seen.update(kwargs) or object())
    monkeypatch.setattr(sys, "argv", ["sd_server", "--backend", "cascade", *argv])
    cli.main()
    made["backend"]()
    return made, seen


def test_the_speed_switches_reach_the_cascade_and_the_engine(monkeypatch):
    made, seen = run(monkeypatch, "--speculate-at", "0.1", "--trailing-silence", "on", "--early-lines", "off", "--exec-image", "640",
                     "--track-lead", "0.02", "--audio-prefetch", "1", "--unit-seconds", "0.1")
    assert (seen["speculate_at"], seen["trailing_silence"], seen["early_lines"], seen["image_longest"]) == (0.1, True, False, 640)
    assert made["engine"].track_lead == 0.02 and made["engine"].unit_seconds == 0.1 and made["media"].audio_prefetch == 1


def test_without_the_switches_the_backend_keeps_its_own_defaults(monkeypatch):
    made, seen = run(monkeypatch)
    assert not {"speculate_at", "trailing_silence", "early_lines"} & set(seen) and seen["image_longest"] == 1280
    assert made["engine"].track_lead is None and made["media"].audio_prefetch is None
