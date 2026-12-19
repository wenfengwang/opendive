import sys
from unittest.mock import Mock

import pytest

from sd_server import __main__ as cli
from sd_server.app import CONFIG
from sd_server.native import backend


@pytest.fixture
def run(monkeypatch):
    server = Mock()
    monkeypatch.setattr(cli.web, "run_app", server)
    monkeypatch.setattr(backend, "load_base", Mock(side_effect=AssertionError("unexpected model load")))

    def start(*args):
        monkeypatch.setattr(sys, "argv", ["sd_server", *args])
        cli.main()
        return server.call_args.args[0][CONFIG]

    return start


def test_native_uses_one_local_model_and_its_own_engine(run, tmp_path, monkeypatch):
    export = tmp_path / "export"
    export.mkdir()
    model = Mock()
    monkeypatch.setattr(backend, "NativeBackend", model)
    config = run("--model", str(tmp_path), "--native-checkpoint", str(export), "--unit-seconds", "0.1",
                 "--native-max-output", "64", "--native-layout", "segments", "--audio-prefetch", "1")
    model.assert_called_once_with(str(tmp_path), checkpoint=export, layout="segments", step_seconds=0.1, max_new_tokens=64)
    assert config["backend"]() is config["backend"]() is model.return_value
    assert config["engine"] is model.return_value.engine_config.return_value
    assert config["media"].audio_prefetch == 1 and config["max_sessions"] == 1
    assert config["grounder"] is None and config["script"]() == []


def test_protocol_only_deployment_has_no_commands_or_model(run, tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "sd_server.native.backend", None)
    token = tmp_path / "token"
    token.write_text("test\n")
    config = run("--host", "127.0.0.1", "--port", "8080", "--token-file", str(token), "--public-address", "192.0.2.1",
                 "--udp-ports", "50000-50099", "--backend", "protocol")
    assert config["token"] == "test" and config["public_address"] == "192.0.2.1" and config["udp_ports"] == range(50000, 50100)
    assert config["backend"] is config["grounder"] is None and config["script"]() == []
    assert "no model, no commands" in capsys.readouterr().err


@pytest.mark.parametrize("args", [
    [], ["--backend", "native"], ["--model", "."], ["--model", "", "--untrained"],
    ["--model", "not-a-local/model", "--untrained"], ["--model", ".", "--native-checkpoint", ".", "--untrained"],
    ["--model", ".", "--untrained", "--public-address", "192.0.2.1", "--token", "test"],
    ["--backend", "protocol", "--model", "."], ["--backend", "protocol", "--unit-seconds", "0.2"],
    ["--backend", "protocol", "--public-address", "192.0.2.1"],
    ["--backend", "cascade"], ["--backend", "qwen"], ["--backend", "minicpm"], ["--backend", "script"],
    ["--backend", "protocol", "--step-delay", "1"], ["--backend", "protocol", "--judge", "off"],
    ["--backend", "protocol", "--reflex", "off"], ["--backend", "protocol", "--turn-policy", "draft"],
])
def test_invalid_modes_and_missing_weights_fail_before_startup(run, args):
    with pytest.raises(SystemExit) as error:
        run(*args)
    assert error.value.code == 2
    backend.load_base.assert_not_called()
    cli.web.run_app.assert_not_called()


def test_bad_export_does_not_fall_back_to_base_or_simulation(run, tmp_path):
    with pytest.raises(FileNotFoundError, match="layout.json"):
        run("--model", str(tmp_path), "--native-checkpoint", str(tmp_path))
    backend.load_base.assert_not_called()
    cli.web.run_app.assert_not_called()
