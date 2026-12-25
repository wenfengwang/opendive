import sys
from unittest.mock import Mock

import pytest

from sd_server import __main__ as cli
from sd_server.app import CONFIG


@pytest.fixture
def run(monkeypatch):
    server = Mock()
    monkeypatch.setattr(cli.web, "run_app", server)

    def start(*args):
        monkeypatch.setattr(sys, "argv", ["sd_server", *args])
        cli.main()
        return server.call_args.args[0][CONFIG]

    return start


def test_the_server_tests_the_protocol_without_a_model_or_commands(run, tmp_path, capsys):
    token = tmp_path / "token"
    token.write_text("test\n")
    config = run("--host", "127.0.0.1", "--port", "8080", "--token-file", str(token), "--public-address", "192.0.2.1",
                 "--udp-ports", "50000-50099", "--audio-prefetch", "1", "--max-sessions", "3")
    assert config["token"] == "test" and config["public_address"] == "192.0.2.1" and config["udp_ports"] == range(50000, 50100)
    assert config["media"].audio_prefetch == 1 and config["max_sessions"] == 3
    assert config["backend"] is config["grounder"] is None and config["script"]() == []
    assert "no model, no commands" in capsys.readouterr().err


@pytest.mark.parametrize("args", [["--host", "0.0.0.0"], ["--public-address", "192.0.2.1"], ["--backend", "protocol"], ["--model", "."]])
def test_wrong_options_fail_before_startup(run, args):
    with pytest.raises(SystemExit) as error:
        run(*args)
    assert error.value.code == 2
    cli.web.run_app.assert_not_called()
