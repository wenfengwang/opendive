"""Offline step agreement and per-call latency of an executor model on held-out samples, over the serving endpoint.

    PYTHONPATH=tools:src python -m route_c.offline SAMPLES.jsonl --url http://127.0.0.1:PORT/v1 --model NAME --out OUT.json [--n 400] [--concurrency 1]

Each sample's recorded request is sent again (picture as a data URL, same `max_tokens`, thinking off, temperature 0, streamed) and
the answer goes through the cascade's own line filter (`executor.command_lines`, at most 4 lines). The first command is compared
with the teacher's first command: same verb, and for pointer commands a point inside the screen element the teacher's point fell
in (`target_rect`, from the episode's world state at that moment) or within `NEAR` pixels when the teacher pointed at no element;
same text for `type` (case, punctuation and spaces aside), same key for `press`/`hotkey`, same direction for `scroll`. Reported:
agreement overall and per verb with Wilson intervals, valid-command rate, and call time (request sent to stream end) and first
line time, median and 90th percentile.
"""

import argparse
import base64
import json
import math
import re
import statistics
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sd_server.cascade.calls import Token
from sd_server.cascade.executor import NO_THINKING, chat_deltas, command_lines

NEAR = 40
SIZE = (1280, 720)
POINTERS = ("click", "double", "rclick", "move", "drag")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", "".join(c for c in unicodedata.normalize("NFKC", text) if not unicodedata.category(c).startswith("P"))).strip().casefold()


def point(line: str) -> tuple[float, float] | None:
    m = re.match(r"^\w+\s+(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", line)
    if not m:
        return None
    return float(m.group(1)) / 1000 * SIZE[0], float(m.group(2)) / 1000 * SIZE[1]


def arg(line: str) -> str:
    return line.partition(" ")[2].strip()


def agree(student: str | None, teacher: str, rect: list[int] | None) -> bool:
    if not student:
        return False
    sv, tv = student.split()[0].lower(), teacher.split()[0].lower()
    if sv != tv:
        return False
    if sv in POINTERS:
        sp, tp = point(student), point(teacher)
        if sp is None or tp is None:
            return False
        if rect is not None:
            return rect[0] <= sp[0] <= rect[2] and rect[1] <= sp[1] <= rect[3]
        return math.dist(sp, tp) <= NEAR
    if sv == "type":
        return norm(arg(student).strip('"')) == norm(arg(teacher).strip('"'))
    if sv in ("press", "hotkey"):
        return arg(student).lower().replace(" ", "") == arg(teacher).lower().replace(" ", "")
    if sv == "scroll":
        try:
            return (float(arg(student)) > 0) == (float(arg(teacher)) > 0)
        except ValueError:
            return False
    return True


def request(sample: dict, model: str, extra: dict) -> dict:
    messages = []
    for m in sample["messages"]:
        if isinstance(m["content"], list):
            parts = []
            for part in m["content"]:
                if part["type"] == "image":
                    data = base64.b64encode(Path(part["image"]).read_bytes()).decode()
                    parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}})
                else:
                    parts.append(part)
            messages.append({"role": m["role"], "content": parts})
        else:
            messages.append(m)
    return {"model": model, "messages": messages, "stream": True, "max_tokens": sample.get("request") or 192, "temperature": 0.0, **extra}


def run_one(sample: dict, url: str, model: str, extra: dict, lines: int) -> dict:
    body = request(sample, model, extra)
    started = time.perf_counter()
    first = None
    out = []
    try:
        deltas = chat_deltas(url, body, Token(), 30.0)
        for line in command_lines(deltas, lines):
            if first is None:
                first = time.perf_counter()
            out.append(line.rstrip("\n"))
        error = None
    except Exception as e:
        error = repr(e)
    ended = time.perf_counter()
    teacher = sample["target"].splitlines()[0]
    return {"id": sample["id"], "family": sample.get("family"), "teacher": sample["target"], "student": "\n".join(out), "error": error,
            "agree": agree(out[0] if out else None, teacher, sample.get("target_rect")), "valid": bool(out),
            "call_ms": (ended - started) * 1000, "first_line_ms": None if first is None else (first - started) * 1000}


def summary(results: list[dict]) -> dict:
    n = len(results)
    k = sum(r["agree"] for r in results)
    by_verb: dict[str, list[bool]] = {}
    for r in results:
        by_verb.setdefault(r["teacher"].split()[0].lower(), []).append(r["agree"])
    calls = sorted(r["call_ms"] for r in results if not r["error"])
    firsts = sorted(r["first_line_ms"] for r in results if r["first_line_ms"] is not None)
    q = lambda xs, f: xs[min(len(xs) - 1, int(len(xs) * f))] if xs else None
    return {"n": n, "agree": k, "agree_rate": k / max(n, 1), "agree_ci": wilson(k, n), "valid": sum(r["valid"] for r in results), "errors": sum(bool(r["error"]) for r in results),
            "by_verb": {v: {"n": len(xs), "agree": sum(xs), "ci": wilson(sum(xs), len(xs))} for v, xs in sorted(by_verb.items())},
            "call_ms_p50": statistics.median(calls) if calls else None, "call_ms_p90": q(calls, 0.9), "first_line_ms_p50": statistics.median(firsts) if firsts else None,
            "first_line_ms_p90": q(firsts, 0.9)}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("samples")
    p.add_argument("--url", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--n", type=int, default=400)
    p.add_argument("--concurrency", type=int, default=1)
    p.add_argument("--lines", type=int, default=4)
    p.add_argument("--extra", type=json.loads, default=NO_THINKING)
    p.add_argument("--warmup", type=int, default=5)
    args = p.parse_args()
    rows = [json.loads(line) for line in Path(args.samples).read_text().splitlines() if line.strip()]
    rows = [r for r in rows if r.get("kind", "exec") == "exec"][:args.n]
    for r in rows[:args.warmup]:
        run_one(r, args.url, args.model, args.extra, args.lines)
    with ThreadPoolExecutor(args.concurrency) as pool:
        results = list(pool.map(lambda r: run_one(r, args.url, args.model, args.extra, args.lines), rows))
    report = {"model": args.model, "url": args.url, "samples": args.samples, "concurrency": args.concurrency, **summary(results)}
    Path(args.out).write_text(json.dumps({"summary": report, "results": results}, ensure_ascii=False, indent=1))
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
