"""A spoken-instruction variant; only DesktopEnv sees the evaluator and its reference data."""

import asyncio
import base64
import io
import json
import statistics
import time
from types import SimpleNamespace

import numpy as np
from PIL import Image

from sd_server.engine import Engine
from sd_server.media import MediaIngest
from sd_server.protocol import CommandResult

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
    media = MediaIngest()
    screen(media, first, 0)
    ready = asyncio.Queue()
    commands = []

    async def emit(updates, ref):
        for u in updates:
            if u["op"] == "ready":
                ready.put_nowait(u)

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
            try:
                u = await asyncio.wait_for(ready.get(), remaining)
            except TimeoutError:
                break
            if time.monotonic() >= deadline:
                break
            command = u["command"]
            row = {"id": u["command_id"], "type": command["type"], "command": command, "sent_wall": time.time()}
            reply = await ask(op="step", command=command)
            screen(media, reply.pop("screen"), i + 1)
            commands.append({**row, **reply})
            engine.report([CommandResult(u["command_id"], "succeeded", None)])
            if reply["done"]:
                reason = "done"
                break
        else:
            reason = "limit"
        mic.cancel()
        runner.cancel()
    return reason, live.collect(engine, commands)


async def run(live, out, args):
    manifest = json.loads(args.osworld_manifest.read_text())
    tasks = [(app, uid) for app, ids in manifest.items() for uid in ids]
    if not tasks or len(tasks) != len(set(tasks)):
        raise ValueError("empty or duplicate OSWorld tasks")
    speaker = local_voices(find=False).get("piper-lessac")
    proc = await asyncio.create_subprocess_exec(*args.osworld_command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=32 << 20)

    async def ask(**payload):
        # Drain the matching response even after dispatch stops; a timeout invalidates the connection.
        async with asyncio.timeout(RPC_TIMEOUT):
            proc.stdin.write((json.dumps(payload) + "\n").encode())
            await proc.stdin.drain()
            return json.loads(await proc.stdout.readline())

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
