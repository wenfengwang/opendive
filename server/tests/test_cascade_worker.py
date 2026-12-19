import sys

import pytest

from closed_loop import session, worker

import cascade.worker as cascade_worker
from sd_server.cascade.backend import CascadeBackend
from sd_server.cascade.prompt import executor_prompt


def test_the_closed_loop_worker_runs_with_the_cascade_backend_and_prompt(monkeypatch):
    monkeypatch.setattr(session, "make_backend", session.make_backend)
    monkeypatch.setattr(session, "prompt_text", session.prompt_text)
    passed = []
    monkeypatch.setattr(worker, "main", lambda: passed.append(list(sys.argv[1:])))
    monkeypatch.setattr(sys, "argv", ["cascade.worker", "--chat-url", "http://127.0.0.1:1/v1", "--asr-url", "http://127.0.0.1:2/v1", "--reflex", "off",
                                      "--exec-lines", "2", "--screen-words", "off", "--out", "OUT", "--clips", "CLIPS", "--tasks", "headline", "--turn-seconds", "0.5"])
    cascade_worker.main()
    assert passed == [["--out", "OUT", "--clips", "CLIPS", "--tasks", "headline", "--turn-seconds", "0.5"]]
    backend = session.make_backend("qwen", silence_units=2, temperature=0.2, pause=None, resume=None, freeze=False, turn_seconds=0.5, turn_patience=2.5, task=None, observe=None, seed=0)
    assert isinstance(backend, CascadeBackend) and backend.reflex is None and backend.executor.max_lines == 2
    assert backend.policy.release_at == 0.5 and backend.trace == []
    assert backend.screen is None and backend.transcriber.context is None
    assert session.prompt_text("prompt_wait.txt") == executor_prompt(2)


def test_each_of_several_workers_gets_its_own_desktop(monkeypatch):
    monkeypatch.setattr(session, "make_backend", session.make_backend)
    monkeypatch.setattr(session, "prompt_text", session.prompt_text)
    launched = []

    class Proc:
        def __init__(self, argv):
            launched.append(argv[4:])

        def wait(self):
            return 0

    monkeypatch.setattr(cascade_worker.subprocess, "Popen", Proc)
    monkeypatch.setattr(sys, "argv", ["cascade.worker", "--workers", "2", "--display-base", "120", "--out", "OUT", "--clips", "CLIPS"])
    with pytest.raises(SystemExit):
        cascade_worker.main()
    passed = []
    monkeypatch.setattr(worker, "main", lambda: passed.append(list(sys.argv[1:])))
    for argv in launched:
        monkeypatch.setattr(sys, "argv", ["cascade.worker", *argv])
        cascade_worker.main()
    assert [(a[a.index("--display") + 1], a[a.index("--shard") + 1]) for a in passed] == [("120", "0"), ("121", "1")]
