import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from closed_loop.tasks import Click, Obs, Say, Task, Type, WebApp
from native_data.capture import audit, feedback, record
from native_data.episode import WAIT, dump, parse_ready, rows
from native_data.isolation import Boundary
from native_data.script import SCREEN, Line, Scenario
from native_data.sound import CheckedClips
from sd_server.model.commandlang import CommandParser


def test_capture_import_without_webrtc():
    server = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-I", "-c", """
import sys
sys.path[:0] = sys.argv[1:]
sys.modules['aiortc'] = None
from native_data.capture import audit, record
assert 'sd_server.engine' not in sys.modules
""", str(server / "src"), str(server / "tools")], check=True)


def test_consecutive_commands_use_parser_ids_and_simulated_next_step():
    parser = CommandParser(next_id=9)
    updates = [parse_ready(line, SCREEN, parser) for line in ("double 125,750", "press enter")]
    assert [feedback(u, i * 3200, 3200) for i, u in enumerate(updates, 1)] == [
        {"t": 0.4, "text": "Command results: cmd_9 click at 160,540: succeeded"},
        {"t": 0.6, "text": "Command results: cmd_10 press: succeeded"},
    ]


class Driver:
    def __init__(self):
        self.commands = []
        self.frame = bytes(1280 * 720 * 3)

    async def observe(self, now, end_request):
        rects = {"first": (600, 340, 680, 380), "user": (100, 160, 156, 200)}
        return Obs({"count": len(self.commands)}, rects), self.frame

    async def execute(self, command):
        self.commands.append(command)


@pytest.mark.asyncio
async def test_audit_reconstructs_model_feedback_excluding_wait_and_takeover(tmp_path):
    actions = [Click(("first",)), Click(("user",)), Type('星"河'), Say("violet quartz")]
    task = Task("fixture", "example", "en", "gen", "try it", WebApp("gen/app.html"),
                lambda o: o.state["count"] == len(actions), lambda o: [actions[o.state["count"]]])
    lines = {k: Line(k, "kokoro-af_heart-en", 1.0) for k in ("request", "takeover")}
    scene = Scenario(task, 84, "takeover", lines, "clean")
    clips = CheckedClips({k: np.zeros(3200, dtype=np.float32) for k in lines}, {k: {"passed": True} for k in lines})
    driver = Driver()
    boundary = Boundary([])
    await record(driver, scene, clips, boundary, 0.2, tmp_path)
    root = tmp_path / "train" / scene.metadata(0.2)["id"]
    proof = tmp_path / "private" / (root.name + ".json.gz")
    steps = list(rows(root / "steps.jsonl"))
    episode = json.loads((root / "episode.json").read_text())
    assert driver.commands[1]["at"] == [128, 180] and driver.commands[2]["text"] == '星"河'
    takeover, = episode["takeover"]
    assert next(s for s in steps if s["t1"] == takeover["t"])["target"] == WAIT
    expected = [
        "Command results: cmd_1 click at 640,360: succeeded",
        "Command results: cmd_2 type 3 characters: succeeded",
        "Command results: cmd_3 label at 26,29: succeeded",
    ]
    commands = [s for s in steps if s["target"] != WAIT]
    assert [(s["i"], s["results"]) for s in steps if s["results"]] == [
        (s["i"] + 1, [text]) for s, text in zip(commands, expected, strict=True)
    ]

    legacy = "Command results: cmd_1: succeeded"
    episode["arrivals"][0]["text"] = legacy
    steps[commands[0]["i"] + 1]["results"] = [legacy]
    (root / "episode.json").write_text(dump(episode))
    (root / "steps.jsonl").write_text("".join(map(dump, steps)))
    with pytest.raises(ValueError, match="event mismatch"):
        audit(root, proof, scene, clips, boundary, 0.2)
