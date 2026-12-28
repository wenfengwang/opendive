import io
import json
import os
import tarfile
import time
from pathlib import Path
from subprocess import PIPE
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from closed_loop.apps import Ubuntu
from desktops.desktop import podman
from osworld import exam, examiner, tasks
from osworld.__main__ import prove
from osworld.exam import run
from sd_server import eventlog

container = pytest.mark.container
COPIES = [os.environ.get(name) for name in ("OSWORLD_CODE", "OSWORLD_FILES")]
needs_copies = pytest.mark.skipif(None in COPIES, reason="OSWORLD_CODE and OSWORLD_FILES say where the copies of OSWorld are")


def spec(**changes):
    return {"id": "0001-a", "instruction": 'Sum column "B".', "config": [], "evaluator": {"func": "exact_match"}, **changes}


def copies(tmp_path, *names, **changes):
    examples = tmp_path / "evaluation_examples"
    (examples / "examples" / "libreoffice_calc").mkdir(parents=True)
    (examples / "test_all.json").write_text(json.dumps({"libreoffice_calc": names}))
    for name in names:
        (examples / "examples" / "libreoffice_calc" / f"{name}.json").write_text(json.dumps(spec(id=name, **changes)))
    return tasks.Copies(tmp_path, tmp_path / "files")


def test_a_task_is_asked_for_in_every_language_that_has_a_request(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, "REQUESTS", tmp_path / "requests.json")
    tasks.REQUESTS.write_text(json.dumps({"libreoffice_calc-0002": {"en": "Sum column B.", "zh": "给 B 列求和。"}}))
    here = copies(tmp_path, "0001-a", "0002-b")
    assert {name: task.utterance for name, task in tasks.every(here).items()} == {"libreoffice_calc-0001": 'Sum column "B".', "libreoffice_calc-0002": 'Sum column "B".'}
    found = tasks.load(here)
    assert {name: (task.id, task.lang, task.utterance) for name, task in found.items()} == {
        "libreoffice_calc-0002_en": ("libreoffice_calc-0002_en", "en", "Sum column B."), "libreoffice_calc-0002_zh": ("libreoffice_calc-0002_zh", "zh", "给 B 列求和。")}
    assert found["libreoffice_calc-0002_zh"].spec["id"] == "0002-b"


def test_a_task_says_whether_it_needs_an_application_that_no_training_desktop_has(tmp_path):
    for app, needed in (("chrome", False), ("vscode", True)):
        assert tasks.every(copies(tmp_path / app, "0001-a", related_apps=["os", app]))["libreoffice_calc-0001"].needs_test_desktop is needed


def test_downloads_come_from_the_copy(tmp_path, monkeypatch):
    here = f"{examiner.HUB}/main/"
    monkeypatch.setitem(examiner.COPIES, here, tmp_path)
    (tmp_path / "libreoffice_calc").mkdir()
    (tmp_path / "libreoffice_calc" / "a b.xlsx").write_bytes(b"cells")
    for ending in ("", "?download=true"):
        found = examiner.get(f"{here}libreoffice_calc/a%20b.xlsx{ending}", stream=True)
        found.raise_for_status()
        assert b"".join(found.iter_content(2)) == b"cells"
    assert examiner.get(f"{here}libreoffice_calc/c.xlsx").status_code == 404
    assert examiner.get("http://127.0.0.1:5000/platform", online=lambda url: url) == "http://127.0.0.1:5000/platform"


def test_an_answered_task_starts_with_the_correct_files():
    table = {"type": "vm_file", "path": ["a.xlsx", "a.csv"], "multi": True}
    correct = {"type": "cloud_file", "path": ["hub/a_gold.xlsx", "hub/a_gold.csv"], "multi": True}
    page = {"type": "vm_file", "path": "a.pdf"}
    found = examiner.correct_files({"result": [page, table, page], "expected": [{"type": "rule"}, correct, None]})
    assert found == {"a.xlsx": "hub/a_gold.xlsx", "a.csv": "hub/a_gold.csv"}
    assert examiner.correct_files({"result": page, "expected": {"type": "cloud_file", "path": "hub/b.pdf"}}) == {"a.pdf": "hub/b.pdf"}
    assert examiner.correct_files({"result": page, "expected": {"type": "local_file", "path": "patches/a.pdf"}}) == {"a.pdf": "file:///osworld/patches/a.pdf"}
    assert examiner.correct_files({"func": "infeasible"}) == {}

    def download(**files):
        return {"type": "download", "parameters": {"files": [{"url": url, "path": path} for path, url in files.items()]}}

    opened = {"type": "open", "parameters": {"path": "a.xlsx"}}
    before = [download(**{"b.xlsx": "hub/b.xlsx", "a.xlsx": "hub/a.xlsx"}), opened]
    after = [download(**{"b.xlsx": "hub/b.xlsx", "a.xlsx": "hub/a_gold.xlsx"}), opened, download(**{"a.csv": "hub/a_gold.csv"})]
    assert examiner.answered(before, found) == after


def test_what_somebody_has_made_by_hand_can_be_the_correct_file(tmp_path, monkeypatch):
    assert examiner.made_by_hand(tmp_path) == {}
    for name in ("Desktop/a b.png", ".config/Code/User/settings.json"):
        (tmp_path / name).parent.mkdir(parents=True)
        (tmp_path / name).write_text(name)
    found = examiner.made_by_hand(tmp_path)
    assert list(found) == ["/home/user/.config/Code/User/settings.json", "/home/user/Desktop/a b.png"]
    monkeypatch.setitem(examiner.COPIES, f"{tmp_path.as_uri()}/", tmp_path)
    assert examiner.get(found["/home/user/Desktop/a b.png"]).raw.read() == b"Desktop/a b.png"


def test_the_document_has_the_keyboard_when_it_is_saved():
    def python(code):
        return [{"type": "sleep", "parameters": {"seconds": 0.5}}, {"type": "execute", "parameters": {"command": ["python", "-c", f"import pyautogui; {code}"]}}]

    for save in ("pyautogui.hotkey('ctrl', 's');", 'pyautogui.hotkey("ctrl", "s"); time.sleep(0.5);'):
        assert examiner.focused(python(save)) == python(f"pyautogui.hotkey('ctrl', 'f6'); {save}")
    other = python("pyautogui.hotkey('ctrl', 'alt', 't');")
    assert examiner.focused(other) == other


def test_the_user_does_what_osworld_does_as_the_administrator():
    def steps(command):
        return [{"type": "execute", "parameters": {"command": command, "shell": True}}, {"type": "sleep", "parameters": {"seconds": 0.5}}]

    sudo = "echo {CLIENT_PASSWORD} | sudo -S"
    for theirs, ours in (
            (f"{sudo} apt update && {sudo} apt install -y jq", "true && true"),
            (f"{sudo} apt-get install -y sysstat", "true"),
            (f"{sudo} chmod 777 /home/user/a && ls", "chmod 777 /home/user/a && ls"),
            (["bash", "-c", f"{sudo} mkdir -p /home/user/b"], ["bash", "-c", "mkdir -p /home/user/b"]),
            ("echo 'sudo' > /home/user/c", "echo 'sudo' > /home/user/c")):
        assert examiner.without_administrator(steps(theirs)) == steps(ours)


def test_the_check_container_gets_the_answers_to_its_own_task_and_no_others(tmp_path, monkeypatch):
    started, answers = [], tmp_path / "answers"
    monkeypatch.setattr(exam, "podman", lambda *command, **options: started.append(command) or SimpleNamespace(stdin=io.StringIO()))
    (answers / "os-1").mkdir(parents=True)
    for name in ("os-1", "os-2"):
        task = tasks.Task(name, "en", "", {}, tasks.Copies(tmp_path, tmp_path, answers), Ubuntu())
        exam.Exam(task, SimpleNamespace(name="desktop", app=task.app), tmp_path / f"{name}.txt")._log.close()
    assert [[word for word in command if ":/answers" in word] for command in started] == [[f"{answers / 'os-1'}:/answers:ro"], []]


def test_the_check_waits_as_long_as_in_osworlds_own_program(tmp_path, monkeypatch):
    did = MagicMock()
    for name in ("open_desktop", "examine", "play", "eventlog", "time"):
        monkeypatch.setattr(exam, name, getattr(did, name))
    run(MagicMock(), None, tmp_path / "log.jsonl")
    order = ["play", "time.sleep", "examine().__enter__().score"]
    assert [call[0] for call in did.mock_calls if call[0] in order] == order
    did.time.sleep.assert_called_once_with(20)


@container
@needs_copies
def test_an_untouched_task_fails_and_a_known_answer_passes(tmp_path):
    every = tasks.every(tasks.Copies(*map(Path, COPIES)))
    for name in ("libreoffice_calc-6e99a1ad", "libreoffice_calc-2bd59342", "multi_apps-7f35355e"):
        row = prove(every[name], tmp_path)
        assert (row["untouched"], row["answered"]) == (0, 1)


@container
@needs_copies
def test_a_task_is_done_by_mouse_and_keyboard_alone(tmp_path):
    task, found = tasks.every(tasks.Copies(*map(Path, COPIES)))["libreoffice_calc-6e99a1ad"], {}

    def two_decimals(session):
        look = "import os, socket; print(socket.socket().connect_ex(('127.0.0.1', 5000)), os.path.exists('/files'))"
        found["other ways"] = podman("exec", session.desktop.name, "python3", "-I", "-c", look, stdout=PIPE, text=True).communicate()[0].split()
        for x, y in ((336, 216), (1082, 147)):
            assert session.desktop.act({"type": "computer.click", "at": [x, y]}).status == "succeeded"
            time.sleep(1)
        session.log.write("model.status", session.log.now(), status="finish")

    assert run(task, two_decimals, tmp_path / "log.jsonl") == 1
    log = eventlog.load(tmp_path / "log.jsonl")
    assert eventlog.check(log) == []
    assert log.all("state")[-1]["value"] == {"windows": ["Keep_Two_decimal_points.xlsx - LibreOffice Calc"]}
    assert found["other ways"] == ["111", "False"]
    with tarfile.open(tmp_path / "log.files.tar") as files:
        table = files.extractfile("./Keep_Two_decimal_points.xlsx").read()
    assert table[:2] == b"PK" and table != next(Path(COPIES[1]).rglob("Keep_Two_decimal_points.xlsx")).read_bytes()


@container
@needs_copies
@pytest.mark.parametrize("name, program", [("vs_code-0ed39f63", "VSCodium"), ("chrome-bb5e4c0d", "Chromium")])
def test_a_task_begins_when_its_program_is_open_and_the_check_can_start_it_again(tmp_path, name, program):
    task, seen = tasks.every(tasks.Copies(*map(Path, COPIES)))[name], []
    assert run(task, lambda session: seen.extend(session.desktop.observe().state["windows"]), tmp_path / "log.jsonl") == 0
    assert program in " ".join(seen)
