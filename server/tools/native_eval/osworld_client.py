"""Run with the pinned OSWorld interpreter, from its checkout, over a private stdio connection."""

import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REVISION = "824274da89357f35f0be3d2dcb5c1f568c0ebf80"


def action(command):
    kind = command["type"].removeprefix("computer.")
    if kind == "finish":
        return "DONE"
    if kind == "click":
        x, y = command["at"]
        return f"pyautogui.click({int(x)}, {int(y)}, clicks={int(command.get('count', 1))}, button={command.get('button', 'left')!r})"
    if kind in ("move", "drag"):
        op = "moveTo" if kind == "move" else "mouseDown"
        return f"pyautogui.{op}({int(command['x']['absolute'])}, {int(command['y']['absolute'])})"
    if kind == "release":
        return "pyautogui.mouseUp()"
    if kind == "scroll":
        def ticks(x):
            return (1 if x > 0 else -1) * max(1, round(abs(x) / 50)) if x else 0

        return f"pyautogui.scroll({-ticks(command['dy'])}); pyautogui.hscroll({ticks(command['dx'])})"
    if kind == "text":
        return f"pyautogui.write({command['text']!r})"
    if kind == "press":
        return f"pyautogui.press({command['key']!r})"
    if kind == "hotkey":
        return f"pyautogui.hotkey(*{command['keys']!r})"
    if kind in ("sleep", "label"):
        return "WAIT"
    raise ValueError(kind)


def request(env, allowed, data):
    if data["op"] == "reset":
        app, uid = data["app"], data["id"]
        if uid not in allowed.get(app, []):
            raise ValueError("task is not in test_nogdrive.json")
        task = json.loads(Path("evaluation_examples/examples", app, uid + ".json").read_text())
        env.reset(task_config=task)
        time.sleep(60)
        return {"revision": REVISION, "instruction": task["instruction"], "proxy_requested": task.get("proxy", False),
                "screen": base64.b64encode(env.controller.get_screenshot()).decode()}
    if data["op"] == "grade":
        time.sleep(20)
        return {"score": float(env.evaluate())}
    if data["op"] != "step":
        raise ValueError(data["op"])
    received = time.time()
    op = action(data["command"])
    started = time.time()
    if op == "WAIT":
        time.sleep(min(5, float(data["command"].get("ms", 0)) / 1000))
    obs, _, done, _ = env.step(op, pause=0)
    return {"received_wall": received, "started_wall": started, "finished_wall": time.time(), "done": done,
            "screen": base64.b64encode(obs["screenshot"]).decode()}


def main():
    channel = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    if subprocess.check_output(["git", "-C", os.getcwd(), "rev-parse", "HEAD"], text=True).strip() != REVISION:
        raise RuntimeError("unexpected OSWorld revision")
    sys.path.insert(0, os.getcwd())
    from desktop_env.desktop_env import DesktopEnv

    allowed = json.loads(Path("evaluation_examples/test_nogdrive.json").read_text())
    env = DesktopEnv(provider_name="docker", headless=True, action_space="pyautogui", require_a11y_tree=False, enable_proxy=False)
    try:
        for line in sys.stdin:
            print(json.dumps(request(env, allowed, json.loads(line)), allow_nan=False), file=channel, flush=True)
    finally:
        env.close()


if __name__ == "__main__":
    main()
