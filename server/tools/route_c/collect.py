"""Closed-loop episodes on generated tasks with the cascade backend, recording every executor and judge call.

    PYTHONPATH=tools:src python -m route_c.collect --gen 0:6000 --split train --workers 12 --out DIR --clips GEN_CLIPS \\
        --chat-url URL --chat-model NAME --asr-url URL [cascade options] [worker options]

The episodes are those of `cascade.worker` (same backend, same executor prompt, same engine); `--gen A:N` registers the generated
tasks with seeds A..A+N-1 of `--split` (`train`, `dev` or `all`, see `gen.split`) that pass the leak check, and `--tasks` defaults to
all of them. `--lead` is the silence before the request (the worker's default is 4 s) and `--quiet` the silence that ends an episode.

Every executor call goes to DIR/calls/TASK_REP.jsonl as it ends: the request body exactly as sent (the picture is stored as
DIR/img/TASK_REP_N.jpg, the bytes that were sent, and the body names the file instead), the command lines the executor passed on
with their wall-clock times, whether the stream ended by itself or was cancelled, and the stage times. Judge calls are recorded too.
"""

import argparse
import base64
import json
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

from closed_loop import session, tasks, worker

from sd_server.cascade.backend import cascade_backend
from sd_server.cascade.prompt import executor_prompt

from .gen import generate, split, task
from .leak import verdict


class Recorder:
    def __init__(self, out: Path, name: str):
        self.out, self.name = out, name
        self.n = 0
        self.lock = threading.Lock()
        self.local = threading.local()
        (out / "calls").mkdir(parents=True, exist_ok=True)
        (out / "img").mkdir(parents=True, exist_ok=True)
        self.path = out / "calls" / f"{name}.jsonl"
        self.path.write_text("")

    def write(self, record: dict) -> None:
        with self.lock:
            with self.path.open("a") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def stored(self, body: dict) -> dict:
        with self.lock:
            self.n += 1
            n = self.n
        messages = []
        for m in body["messages"]:
            if isinstance(m["content"], list):
                parts = []
                for part in m["content"]:
                    if part.get("type") == "image_url":
                        url = part["image_url"]["url"]
                        head, _, data = url.partition(",")
                        name = f"{self.name}_{n}.{'png' if 'png' in head else 'jpg'}"
                        (self.out / "img" / name).write_bytes(base64.b64decode(data))
                        parts.append({"type": "image_url", "image_url": {"url": f"file:{name}"}})
                    else:
                        parts.append(part)
                messages.append({**m, "content": parts})
            else:
                messages.append(m)
        return {**{k: v for k, v in body.items() if k != "messages"}, "messages": messages}

    def attach(self, backend) -> None:
        ex = backend.executor
        body_of, stream_of = ex.body, ex.stream
        local = self.local

        def body(*args, **kwargs):
            out = body_of(*args, **kwargs)
            local.body = out
            return out

        def stream(system, said, frame, texts, history, token, mark=lambda stage: None):
            local.body = None
            times: dict[str, float] = {}

            def marked(stage: str) -> None:
                times.setdefault(stage, time.time())
                mark(stage)

            started, lines, completed = time.time(), [], False
            try:
                for line in stream_of(system, said, frame, texts, history, token, marked):
                    lines.append([line, time.time()])
                    yield line
                completed = True
            finally:
                if local.body is not None:
                    self.write({"kind": "exec", "started": started, "ended": time.time(), "said": said, "texts": texts, "lines": lines, "completed": completed,
                                "cancelled": token.cancelled, "reason": token.reason, "times": times, "body": self.stored(local.body)})

        ex.body, ex.stream = body, stream
        for judge in (backend.judge, backend.addressee):
            if judge is not None and hasattr(judge, "ask"):
                self._judge(judge)

    def _judge(self, judge) -> None:
        ask = judge.ask

        def wrapped(said, token):
            started = time.time()
            answer = None
            try:
                answer = ask(said, token)
                return answer
            finally:
                self.write({"kind": "judge", "started": started, "ended": time.time(), "prompt": judge.prompt, "said": said, "answer": answer, "cancelled": token.cancelled})

        judge.ask = wrapped


class Clips(dict):
    """Sentence -> 16 kHz speech, read from the clip directories' indexes when first asked for (thousands of clips, one episode at a time)."""

    def __init__(self, directories: list[Path]):
        super().__init__()
        self.files: dict[str, Path] = {}
        for d in directories:
            if (d / "index.json").exists():
                for text, name in json.loads((d / "index.json").read_text()).items():
                    self.files[text] = d / name

    def __missing__(self, text: str):
        import scene

        audio = self[text] = scene.load_audio(str(self.files[text]), 16_000)
        return audio

    def __contains__(self, text: object) -> bool:
        return text in self.files


def gen_ids(spec: str, which: str) -> list[str]:
    start, _, count = spec.partition(":")
    ids = []
    for seed in range(int(start), int(start) + int(count)):
        g = generate(seed)
        if which != "all" and split(seed) != which:
            continue
        if not all(verdict(t)[0] for t in (g.sentence, g.cue) if t):
            continue
        t = task(g)
        tasks.TASKS[t.id] = t
        ids.append(t.id)
    return ids


def options() -> tuple[argparse.Namespace, list[str]]:
    p = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--display-base", type=int, default=100)
    p.add_argument("--gen", default="0:100")
    p.add_argument("--split", choices=["train", "dev", "all"], default="train")
    p.add_argument("--lead", type=float, default=1.5)
    p.add_argument("--quiet", type=float, default=5.0, help="seconds without commands that end an episode (the worker's default is 3)")
    p.add_argument("--policy", choices=["cascade", "scripted"], default="cascade", help="scripted: the perfect-perceiver policy of closed_loop (checks pages, B(t) and checkers; no model, nothing recorded)")
    p.add_argument("--extra-clips", default="")
    p.add_argument("--chat-url", default="http://127.0.0.1:30000/v1")
    p.add_argument("--chat-model", default="qwen3.8")
    p.add_argument("--chat-extra", type=json.loads)
    p.add_argument("--asr-url", default="http://127.0.0.1:30001/v1")
    p.add_argument("--asr-model", default="Qwen/Qwen3-ASR-1.7B")
    p.add_argument("--asr-language")
    p.add_argument("--screen-words", choices=["off", "ocr"], default="off")
    p.add_argument("--exec-lines", type=int, default=4)
    p.add_argument("--judge", choices=["text", "audio", "off"], default="text")
    p.add_argument("--reflex", choices=["on", "off"], default="on")
    return p.parse_known_args()


def main() -> None:
    args, rest = options()
    if args.workers > 1:
        procs = [subprocess.Popen([sys.executable, "-u", "-m", "route_c.collect", *sys.argv[1:], "--workers", "1",
                                   "--display", str(args.display_base + i), "--shard", str(i), "--shards", str(args.workers)])
                 for i in range(args.workers)]
        sys.exit(max(proc.wait() for proc in procs))
    out = Path(rest[rest.index("--out") + 1])
    ids = gen_ids(args.gen, args.split)
    if "--tasks" not in rest:
        rest += ["--tasks", "gen"]

    def make_backend(kind: str, **given):
        backend = cascade_backend(args.chat_url, args.chat_model, args.asr_url, args.asr_model, asr_language=args.asr_language, extra=args.chat_extra,
                                  lines=args.exec_lines, judge=args.judge, reflex=args.reflex == "on", seconds=given["turn_seconds"],
                                  patience=given["turn_patience"], screen_words=args.screen_words)
        Recorder(out, f"{given['task'].id}_{given['seed']}").attach(backend)
        return backend

    base_run, base_select = worker.run_episode, worker.select

    def load(directory: Path) -> "Clips":
        return Clips([directory, *map(Path, filter(None, args.extra_clips.split(",")))])

    worker.load = load
    worker.run_episode = lambda ctx, t, cfg, rep, workdir: base_run(ctx, t, replace(cfg, lead=args.lead, quiet=args.quiet), rep, workdir)
    worker.select = lambda spec: ids if spec == "gen" else base_select(spec)
    if args.policy == "scripted":
        sys.argv = [sys.argv[0], "--backend", "scripted", "--scripted", json.dumps({"latency": 0.2, "jitter": 0.0, "idle": "wait 100"}), *rest]
    else:
        session.make_backend = make_backend
        session.prompt_text = lambda name: executor_prompt(args.exec_lines)
        sys.argv = [sys.argv[0], "--backend", "cascade", "--cascade", json.dumps({"chat_url": args.chat_url, "chat_model": args.chat_model}), *rest]
    worker.main()


if __name__ == "__main__":
    main()
