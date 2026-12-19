"""A spoken-instruction variant; only DesktopEnv sees the evaluator and its reference data."""

import asyncio
import base64
import io
import json
import statistics
import time
from functools import partial
from types import SimpleNamespace

import numpy as np
from PIL import Image

from sd_server.engine import Engine
from sd_server.media import MediaIngest

from .osworld_client import REVISION
from .suites import append, local_voices, save

DISPATCH_WINDOW = 300
RPC_TIMEOUT = 600
MAX_COMMANDS = 50


def screen(media, data, seq):
    received = time.time()
    image = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
    media.video.push(SimpleNamespace(seq=seq, received_wall=received, width=image.width, height=image.height,
                                     capture=lambda: None, image=lambda: image))


async def microphone(media, voice):
    pcm = (np.clip(voice, -1, 1) * 32767).astype(np.int16)
    start = time.monotonic()
    i = 0
    while True:
        await asyncio.sleep(max(0, start + (i + 320) / 16000 - time.monotonic()))
        chunk = np.zeros(320, np.int16)
        data = pcm[i:i + 320]
        chunk[:len(data)] = data
        media.audio._append(chunk)
        media.audio_received_wall = time.time()
        i += len(chunk)


async def play(live, ask, first, voice):
    """ask writes synchronously and returns the coroutine reading the reply. A slot stays taken until that reply."""
    media = MediaIngest()
    screen(media, first, 0)
    commands = []

    async def emit(updates, ref):
        if dispatched.done():
            return False
        ready = [u for u in updates if u["op"] == "ready"]
        if not ready:
            return False
        u, = ready
        command = u["command"]
        if time.monotonic() >= deadline:
            dispatched.set_result(None)
            return False
        row = {"id": u["command_id"], "type": command["type"], "command": command, "sent_wall": time.time()}
        response = ask(op="step", command=command)
        dispatched.set_result((row, group.create_task(response)))
        return True

    engine = Engine(live.backend, media, emit, "", live.engine)
    reason = "dispatch_deadline"
    async with asyncio.TaskGroup() as group:
        runner = group.create_task(engine.run())
        mic = group.create_task(microphone(media, np.concatenate((np.zeros(16000, np.float32), voice))))
        deadline = time.monotonic() + DISPATCH_WINDOW
        for i in range(MAX_COMMANDS):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            dispatched = asyncio.get_running_loop().create_future()
            await asyncio.wait((dispatched,), timeout=remaining)
            if not dispatched.done() or dispatched.result() is None:
                break
            row, response = dispatched.result()
            reply = await response
            screen(media, reply.pop("screen"), i + 1)
            # DesktopEnv.step supplies an observation and episode termination, not an execution receipt.
            commands.append({**reply, **row, "status": None})
            if reply["done"]:
                reason = "done"
                break
        else:
            reason = "limit"
        mic.cancel()
        runner.cancel()
    return reason, live.collect(engine, commands)


def request(proc, **payload):
    if proc.stdin.is_closing():
        raise ConnectionError("OSWorld command channel is closing")
    deadline = asyncio.get_running_loop().time() + RPC_TIMEOUT
    proc.stdin.write((json.dumps(payload) + "\n").encode())

    async def receive():
        # Drain the matching response even after dispatch stops; a timeout invalidates the connection.
        async with asyncio.timeout_at(deadline):
            await proc.stdin.drain()
            return json.loads(await proc.stdout.readline())

    return receive()


async def run(live, out, args):
    manifest = json.loads(args.osworld_manifest.read_text())
    tasks = [(app, uid) for app, ids in manifest.items() for uid in ids]
    if not tasks or len(tasks) != len(set(tasks)):
        raise ValueError("empty or duplicate OSWorld tasks")
    speaker = local_voices(find=False).get("piper-lessac")
    proc = await asyncio.create_subprocess_exec(*args.osworld_command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=32 << 20)
    ask = partial(request, proc)
    scores = []
    try:
        for app, uid in tasks:
            initial = await ask(op="reset", app=app, id=uid)
            if initial["revision"] != REVISION:
                raise RuntimeError("unexpected OSWorld revision")
            voice = speaker.synthesize(initial["instruction"])
            reason, timing = await play(live, ask, initial["screen"], voice)
            save(out, uid, timing)
            score = (await ask(op="grade"))["score"]
            append(out / "tasks.jsonl", {"app": app, "id": uid, "score": score, "end": reason, "proxy_requested": initial["proxy_requested"]})
            scores.append(score)
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 120)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise
    if proc.returncode:
        raise RuntimeError("OSWorld client failed")
    return {"revision": REVISION, "n": len(scores), "mean_score": statistics.fmean(scores), "voice": speaker.id,
            "max_commands": MAX_COMMANDS, "dispatch_window_s": DISPATCH_WINDOW, "rpc_timeout_s": RPC_TIMEOUT,
            "client_clock": "OSWorld host", "sent_clock": "model host"}
