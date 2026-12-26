"""Runs in a container without a network: a browser on a page of this computer, with a recording as its microphone.

Every line on stdin is a command of the DevTools protocol with its parameters, and every line on stdout is what came back.
"""

import json
import os
import socket
import subprocess
import sys
import threading
from itertools import count

FLAGS = ["--headless=new", "--no-sandbox", "--no-first-run", "--disable-gpu", "--disable-background-networking", "--user-data-dir=/tmp/profile", "--window-size=1440,900",
         "--remote-debugging-pipe", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]


def copy(source, target):
    while data := source.recv(1 << 16):
        target.sendall(data)
    target.shutdown(socket.SHUT_WR)


def forward(server, path):
    """The page has to come from localhost, or the browser gives it no microphone."""
    while True:
        here, there = server.accept()[0], socket.socket(socket.AF_UNIX)
        there.connect(path)
        for pair in ((here, there), (there, here)):
            threading.Thread(target=copy, args=pair, daemon=True).start()


def main(page, port, path, sound):
    server = socket.create_server(("127.0.0.1", int(port)))
    threading.Thread(target=forward, args=(server, path), daemon=True).start()
    (theirs_in, ours_out), (ours_in, theirs_out) = os.pipe(), os.pipe()
    command = ["chromium", *FLAGS, f"--use-file-for-fake-audio-capture={sound}%noloop", "about:blank"]
    subprocess.Popen(["bash", "-c", f'exec "$@" 3<&{theirs_in} 4>&{theirs_out}', "bash", *command], pass_fds=(theirs_in, theirs_out), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    asks, answers, numbers, rest = os.fdopen(ours_out, "wb", 0), os.fdopen(ours_in, "rb", 0), count(1), b""

    def call(method, params, **session):
        nonlocal rest
        number = next(numbers)
        asks.write(json.dumps({"id": number, "method": method, "params": params, **session}).encode() + b"\0")
        while True:
            while b"\0" not in rest:
                rest += answers.read(1 << 20)
            one, rest = rest.split(b"\0", 1)
            if (answer := json.loads(one)).get("id") == number:
                return answer

    target = next(target["targetId"] for target in call("Target.getTargets", {})["result"]["targetInfos"] if target["type"] == "page")
    session = call("Target.attachToTarget", {"targetId": target, "flatten": True})["result"]["sessionId"]
    call("Page.navigate", {"url": page}, sessionId=session)
    for line in sys.stdin:
        print(json.dumps(call(*json.loads(line), sessionId=session)), flush=True)


main(*sys.argv[1:])
