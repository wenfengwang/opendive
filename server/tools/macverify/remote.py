"""A rented InstaBox Mac running the real OpenDive client against the public server, and the checks run on it.

Standard library only; run with python3 -I. The InstaBox key is read from ~/.config/instabox/api-key and only sent in
the X-API-Key header; the server token is read from a file and only sent as a bearer header or uploaded as a file.

  remote.py create | wait | delete | lease          the Mac (state in ~/.config/opendive-net/mac.json)
  remote.py exec CMD [--timeout S] | put LOCAL REMOTE | get REMOTE LOCAL
  remote.py check --url URL --token-file F --out REPORT.json [--server-ip IP]
  remote.py rtt EVENTS.jsonl                         command round trips from the server's --record file
"""

import argparse
import array
import io
import json
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from pathlib import Path

API = "https://api.instabox.sh"
KEY_FILE = Path.home() / ".config/instabox/api-key"
STATE = Path.home() / ".config/opendive-net/mac.json"
DESKTOP_SPOT = (1250, 600)
SAFETY_DELETE_SECONDS = 6 * 3600


def api(method: str, path: str, body=None, data: bytes | None = None, timeout: float = 120, key: str | None = None,
        extra: dict[str, str] | None = None) -> tuple[int, bytes]:
    headers = {"X-API-Key": KEY_FILE.read_text().strip(), **(extra or {})}
    if key:
        headers["Idempotency-Key"] = key
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    elif data is not None:
        headers["Content-Type"] = "application/octet-stream"
    request = urllib.request.Request(API + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save(**fields) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({**state(), **fields}))


def machine() -> str:
    return state()["id"]


def create() -> None:
    if state().get("id") and not state().get("deleted"):
        sys.exit(f"a Mac is already recorded in {STATE}: {state()['id']}")
    key = state().get("create_key") if not state().get("id") and state().get("create_key") else str(uuid.uuid4())
    save(create_key=key)
    status, body = api("POST", "/v1/machines", {"templateId": "macos", "acceptMinimumLease": True, "name": "opendive-net-mac",
                                                "deleteAfterSeconds": SAFETY_DELETE_SECONDS}, key=key)
    if status >= 300:
        sys.exit(f"create failed: {status} {body[:300]!r}")
    reply = json.loads(body)
    save(id=reply.get("machineId") or reply["id"], created=time.time(), deleted=None)
    print(machine())


def describe() -> dict:
    status, body = api("GET", f"/v1/machines/{machine()}")
    if status != 200:
        sys.exit(f"get failed: {status} {body[:300]!r}")
    return json.loads(body)


def wait(timeout: float = 1800) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        current = describe()
        if current["state"] == "running":
            save(lease=current.get("lease"))
            print("running", json.dumps(current.get("lease")))
            return
        if current["state"] in ("error", "deleted"):
            sys.exit(f"machine {current['state']}: {current.get('lastError')}")
        time.sleep(10)
    sys.exit("timed out waiting for the Mac")


EXEC_LIMIT = 600


def run(cmd: str, timeout: int = 300) -> dict:
    """One command on the Mac. InstaBox caps an exec at 600 s, so a longer one runs in the background and is polled."""
    if timeout > EXEC_LIMIT:
        return run_long(cmd, timeout)
    status, body = api("POST", f"/v1/machines/{machine()}/exec", {"cmd": cmd, "timeoutSeconds": timeout}, timeout=timeout + 60)
    if status != 200:
        raise RuntimeError(f"exec failed: {status} {body[:300]!r}")
    return json.loads(body)


def run_long(cmd: str, timeout: int) -> dict:
    job = f"/tmp/remote-job-{uuid.uuid4().hex[:8]}"
    script = f"#!/bin/bash -l\n{{\n{cmd}\n}} > {job}.log 2>&1 < /dev/null\necho $? > {job}.rc\n"
    query = urllib.parse.urlencode({"path": f"{job}.sh", "parents": "true"})
    status, body = api("PUT", f"/v1/machines/{machine()}/files?{query}", data=script.encode(), timeout=120)
    if status >= 300:
        raise RuntimeError(f"put failed: {status} {body[:300]!r}")
    run(f"chmod +x {job}.sh && nohup {job}.sh > /dev/null 2>&1 &", 60)
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(10)
        done = run(f"cat {job}.rc 2>/dev/null", 60)["stdout"].strip()
        if done:
            log = run(f"cat {job}.log", 120)["stdout"]
            return {"stdout": log, "stderr": "", "exitCode": int(done), "timedOut": False}
    return {"stdout": run(f"tail -c 20000 {job}.log", 120)["stdout"], "stderr": "", "exitCode": None, "timedOut": True}


def put(local: str, remote: str) -> None:
    query = urllib.parse.urlencode({"path": remote, "parents": "true"})
    status, body = api("PUT", f"/v1/machines/{machine()}/files?{query}", data=Path(local).read_bytes(), timeout=600)
    if status >= 300:
        sys.exit(f"put failed: {status} {body[:300]!r}")


def get(remote: str, local: str) -> None:
    status, body = api("GET", f"/v1/machines/{machine()}/files/content?{urllib.parse.urlencode({'path': remote})}", timeout=600)
    if status != 200:
        sys.exit(f"get failed: {status} {body[:300]!r}")
    Path(local).write_bytes(body)


def delete() -> None:
    lease = describe().get("lease")
    status, body = api("DELETE", f"/v1/machines/{machine()}?now=true", key=f"delete-now-{machine()}", extra={"X-Confirm-Delete": machine()})
    if status >= 300:
        sys.exit(f"delete failed: {status} {body[:300]!r}")
    save(deleted=time.time(), lease=lease or state().get("lease"))
    print("deleted", machine(), json.dumps(lease))


def lease() -> None:
    record = state()
    print(json.dumps({k: record.get(k) for k in ("id", "created", "deleted", "lease")}))
    status, body = api("GET", "/v1/usage")
    if status == 200:
        cost = json.loads(body).get("cost") or {}
        print(json.dumps({"month_cost": cost.get("costUSD"), "runtime": cost.get("runtimeUSD"), "macos": cost.get("macos")}))
    else:
        print(f"usage unavailable: {status}")


class Server:
    def __init__(self, url: str, token: str):
        parts = urllib.parse.urlsplit(url)
        self.base, self.token = f"{parts.scheme}://{parts.netloc}", token

    def call(self, method: str, path: str, body=None) -> tuple[int, bytes]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def log(self) -> dict | None:
        try:
            status, body = self.call("GET", "/macverify/log")
        except OSError:
            return None
        return json.loads(body) if status == 200 else None

    def commands(self, updates: list[dict], timeout: float = 30) -> tuple[dict[str, tuple[str, str | None]], float]:
        started = time.time()
        status, body = self.call("POST", "/macverify/commands", {"updates": updates})
        if status != 200:
            raise RuntimeError(f"commands: {status} {body[:200]!r}")
        wanted = {u["command_id"] for u in updates if u["op"] == "ready"}
        while time.time() - started < timeout:
            log = self.log() or {}
            got = {r["command_id"]: (r["status"], r["code"]) for r in log.get("results", []) if r["command_id"] in wanted}
            if set(got) == wanted:
                return got, time.time() - started
            time.sleep(0.2)
        return got, time.time() - started


def ready(command_id: str, command: dict) -> dict:
    return {"op": "ready", "command_id": command_id, "command": command}


def wait_for_session(server: Server, timeout: float, other_than: str | None = None, nudge=None) -> dict | None:
    """The newest open session with video. The client sends video only when the screen changes, so `nudge` (moving
    the pointer) is called while a new session has none yet."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        log = server.log()
        if log and log.get("session") != other_than:
            if log["media"]["video"]["width"]:
                return log
            if nudge:
                nudge()
        time.sleep(1)
    return None


def check(url: str, token_file: Path, out: Path, server_ip: str | None) -> None:
    server = Server(url, token_file.read_text().strip())
    report: dict = {"url_host": urllib.parse.urlsplit(url).hostname, "started": time.time(), "steps": {}}
    steps = report["steps"]

    def step(name: str, passed: bool, **details) -> None:
        steps[name] = {"passed": passed, **details}
        print(f"{'PASS' if passed else 'FAIL'} {name} {json.dumps(details, ensure_ascii=False)[:300]}")

    def mac(cmd: str, timeout: int = 120) -> dict:
        return run(cmd, timeout)

    log = wait_for_session(server, 90)
    if log is None:
        step("session", False, reason="no session with video within 90 s")
        out.write_text(json.dumps(report))
        return
    session = log["session"]
    offer, answer = "\n".join(log["offer"]), "\n".join(log["answer"])
    step("session", "m=application" in offer and "m=audio" in offer, session=session,
         answer_h264_profile=[line for line in log["answer"] if "profile-level-id" in line][:1])
    step("h264_constrained_high", "profile-level-id=640c1f" in answer)
    video, audio = log["media"]["video"], log["media"]["audio"]
    step("media", bool(video["width"]) and (audio["source"] or "").startswith("48000"), video=video, audio=audio, clock=log["media"]["clock"])
    status, png = server.call("GET", "/macverify/frame")
    if status == 200:
        (out.parent / "mac-frame.png").write_bytes(png)
    if server_ip:
        ping = mac(f"ping -c 10 -q {server_ip}", 60)["stdout"]
        step("ping", "round-trip" in ping, summary=ping.strip().splitlines()[-1] if ping.strip() else "")

    results, took = server.commands([
        ready("c_label", {"type": "computer.label", "id": "net", "at": [200, 120], "text": "public network check", "style": {"color": "red"}}),
        ready("c_sleep", {"type": "computer.sleep", "ms": 0.0}),
        ready("c_move", {"type": "computer.move", "x": {"absolute": 700}, "y": {"absolute": 400}}),
        ready("c_clear", {"type": "computer.clear"}),
    ])
    step("basic_commands", len(results) == 4 and all(s == "succeeded" for s, _ in results.values()), results=results, seconds=round(took, 2))

    mac("rm -rf ~/Desktop/od-net-folder")
    t0 = time.time()
    results, _ = server.commands([
        ready("f_click", {"type": "computer.click", "button": "left", "at": list(DESKTOP_SPOT)}),
        ready("f_new", {"type": "computer.hotkey", "keys": ["cmd", "shift", "n"]}),
        ready("f_wait", {"type": "computer.sleep", "ms": 1200.0}),
        ready("f_name", {"type": "computer.text", "text": "od-net-folder"}),
        ready("f_enter", {"type": "computer.press", "key": "enter"}),
    ])
    time.sleep(1.5)
    made = mac("test -d ~/Desktop/od-net-folder && echo yes || echo no")["stdout"].strip() == "yes"
    step("task_finder_folder", made and all(s == "succeeded" for s, _ in results.values()), results=results, seconds=round(time.time() - t0, 2),
         frontmost_refusals=sum(1 for _, c in results.values() if c == "opendive_frontmost"))

    t0 = time.time()
    text = "OpenDive 公网 ok 123"
    results, _ = server.commands([
        ready("e_spot", {"type": "computer.hotkey", "keys": ["cmd", "space"]}),
        ready("e_w1", {"type": "computer.sleep", "ms": 800.0}),
        ready("e_app", {"type": "computer.text", "text": "TextEdit"}),
        ready("e_w2", {"type": "computer.sleep", "ms": 600.0}),
        ready("e_open", {"type": "computer.press", "key": "enter"}),
        ready("e_w3", {"type": "computer.sleep", "ms": 2500.0}),
        ready("e_new", {"type": "computer.hotkey", "keys": ["cmd", "n"]}),
        ready("e_w4", {"type": "computer.sleep", "ms": 1200.0}),
        ready("e_type", {"type": "computer.text", "text": text}),
    ], timeout=60)
    time.sleep(1)
    typed = mac("osascript -e 'tell application \"TextEdit\" to get text of front document'")["stdout"].strip()
    step("task_textedit_typing", typed == text and all(s == "succeeded" for s, _ in results.values()), typed=typed, results=results,
         seconds=round(time.time() - t0, 2))

    t0 = time.time()
    keys = []
    for n, key in enumerate("12*34="):
        keys += [ready(f"k_{n}", {"type": "computer.text", "text": key}), ready(f"k_{n}w", {"type": "computer.sleep", "ms": 150.0})]
    results, _ = server.commands([
        ready("k_spot", {"type": "computer.hotkey", "keys": ["cmd", "space"]}),
        ready("k_w1", {"type": "computer.sleep", "ms": 800.0}),
        ready("k_app", {"type": "computer.text", "text": "Calculator"}),
        ready("k_w2", {"type": "computer.sleep", "ms": 600.0}),
        ready("k_open", {"type": "computer.press", "key": "enter"}),
        ready("k_w3", {"type": "computer.sleep", "ms": 2500.0}),
        ready("k_clear", {"type": "computer.press", "key": "escape"}),
        *keys,
        ready("k_copy", {"type": "computer.hotkey", "keys": ["cmd", "c"]}),
    ], timeout=60)
    time.sleep(1)
    pasted = mac("pbpaste")["stdout"].strip()
    step("task_calculator", pasted == "408" and all(s == "succeeded" for s, _ in results.values()), pasted=pasted, results=results,
         seconds=round(time.time() - t0, 2))

    mac("osascript -e 'tell application \"Calculator\" to quit' -e 'tell application \"TextEdit\" to quit saving no'")
    time.sleep(30)
    status, _ = server.call("POST", "/macverify/commands", {"updates": [ready("s_label", {"type": "computer.label", "id": "still", "at": [200, 160], "text": "still"})]})
    time.sleep(1)
    log = server.log() or {}
    frames = [f for f in log.get("command_frames", []) if f["command_id"] == "s_label"] if "command_frames" in log else []
    step("still_screen_capture_time", status == 200, note="see the server record for the capture basis of s_label", command_frames=frames)

    takeover = [
        ready("t_sleep", {"type": "computer.sleep", "ms": 3000.0}),
        ready("t_click", {"type": "computer.click", "button": "left", "at": list(DESKTOP_SPOT)}),
    ]
    status, _ = server.call("POST", "/macverify/commands", {"updates": takeover})
    time.sleep(1.0)
    mac("cliclick m:300,300 m:320,320")
    deadline = time.time() + 20
    got = {}
    while time.time() < deadline and len(got) < 2:
        log = server.log() or {}
        got = {r["command_id"]: (r["status"], r["code"]) for r in log.get("results", []) if r["command_id"] in ("t_sleep", "t_click")}
        time.sleep(0.3)
    step("takeover", got.get("t_click", ("", ""))[0] in ("skipped", "interrupted"), results=got)

    mac("~/opendive/server/tools/macverify/say-to-mic.sh 'Testing the public network path to the server.'", 60)
    status, wav = server.call("GET", "/macverify/audio?seconds=6")
    rms = 0.0
    if status == 200:
        with wave.open(io.BytesIO(wav)) as w:
            samples = array.array("h", w.readframes(w.getnframes()))
        rms = math.sqrt(sum(s * s for s in samples) / max(1, len(samples)))
        (out.parent / "mac-voice.wav").write_bytes(wav)
    step("voice", rms > 200, rms=round(rms, 1))

    if server_ip:
        before = (server.log() or {}).get("session")
        mac(f"echo 'block drop quick proto udp from any to {server_ip}' | sudo pfctl -a com.apple/opendive -f - 2>&1; sudo pfctl -E 2>&1 | tail -1", 30)
        blocked = time.time()
        time.sleep(40)
        mac("sudo pfctl -a com.apple/opendive -F all 2>&1 | tail -1", 30)
        restored = time.time()
        log = wait_for_session(server, 120, other_than=before, nudge=lambda: mac("cliclick m:+5,+5 m:-5,-5", 30))
        back = time.time()
        results = {}
        if log:
            results, _ = server.commands([ready("r_label", {"type": "computer.label", "id": "back", "at": [200, 200], "text": "reconnected"})])
        step("reconnect_after_40s_udp_block", bool(log) and results.get("r_label", ("",))[0] == "succeeded", old=before,
             new=log and log["session"], seconds_after_unblock=round(back - restored, 1), blocked_for=round(restored - blocked, 1))

    report["finished"] = time.time()
    report["passed"] = sum(1 for s in steps.values() if s["passed"])
    report["total"] = len(steps)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"{report['passed']}/{report['total']} passed; report in {out}")


def rtt(path: Path, prefix: str = "c_") -> None:
    sent: dict[str, float] = {}
    took: list[float] = []
    for line in path.read_text().splitlines():
        entry = json.loads(line)
        payload = entry["payload"]
        if entry["kind"] == "sent" and payload.get("type") == "computer.commands":
            for update in payload["updates"]:
                if update["op"] == "ready" and update["command_id"].startswith(prefix):
                    sent[update["command_id"]] = entry["t"]
        elif entry["kind"] == "received" and payload.get("type") == "computer.command.results":
            took += [entry["t"] - sent.pop(r["command_id"]) for r in payload["results"] if r["command_id"] in sent]
    took.sort()
    if not took:
        print("no answered commands")
        return
    ms = [round(t * 1000, 1) for t in took]
    print(json.dumps({"n": len(ms), "min_ms": ms[0], "median_ms": ms[len(ms) // 2], "max_ms": ms[-1]}))


def main() -> None:
    parser = argparse.ArgumentParser(prog="remote.py")
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("create", "wait", "delete", "lease"):
        sub.add_parser(name)
    p = sub.add_parser("exec")
    p.add_argument("cmd")
    p.add_argument("--timeout", type=int, default=300)
    p = sub.add_parser("put")
    p.add_argument("local")
    p.add_argument("remote")
    p = sub.add_parser("get")
    p.add_argument("remote")
    p.add_argument("local")
    p = sub.add_parser("check")
    p.add_argument("--url", required=True)
    p.add_argument("--token-file", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--server-ip")
    p = sub.add_parser("rtt")
    p.add_argument("events", type=Path)
    args = parser.parse_args()
    if args.action == "create":
        create()
    elif args.action == "wait":
        wait()
    elif args.action == "delete":
        delete()
    elif args.action == "lease":
        lease()
    elif args.action == "exec":
        result = run(args.cmd, args.timeout)
        sys.stdout.write(result.get("stdout", ""))
        sys.stderr.write(result.get("stderr", ""))
        sys.exit(result.get("exitCode") or (124 if result.get("timedOut") else 0))
    elif args.action == "put":
        put(args.local, args.remote)
    elif args.action == "get":
        get(args.remote, args.local)
    elif args.action == "check":
        check(args.url, args.token_file, args.out, args.server_ip)
    elif args.action == "rtt":
        rtt(args.events)


if __name__ == "__main__":
    main()
