import sys

import pytest

from closed_loop import run


def test_each_worker_gets_its_own_desktop_and_the_other_options_pass_through(monkeypatch):
    launched = []

    class Proc:
        def __init__(self, argv):
            launched.append(argv[4:])

        def wait(self):
            return 0

    monkeypatch.setattr(run.subprocess, "Popen", Proc)
    monkeypatch.setattr(sys, "argv", ["closed_loop.run", "--workers", "2", "--display-base", "120", "--out", "OUT", "--disp", "x"])
    with pytest.raises(SystemExit) as end:
        run.main()
    assert end.value.code == 0
    assert launched == [["--display", "120", "--shard", "0", "--shards", "2", "--out", "OUT", "--disp", "x"],
                        ["--display", "121", "--shard", "1", "--shards", "2", "--out", "OUT", "--disp", "x"]]
