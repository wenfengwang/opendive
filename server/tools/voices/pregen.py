"""Synthesizes many lines ahead of time into the disk cache, optionally also as wav files.

    python -m voices.pregen JOBS.json [--out DIR] [--bank BANK.json] [--threads N]
    python -m voices.pregen --lines LINES.json|common|tasks --voices ID[,ID...] [--styles NAME[,NAME...]] [--out DIR]

JOBS.json is a list of {"voice", "text", "style": {...}?, "name"?}; LINES.json is a list of strings or a {"lang": [strings]} map
(each voice gets the lines of its language). "common" is voices/lines.json (short interjections, corrections, hurry-ups);
"tasks" is every request and cue sentence of closed_loop.tasks. Named styles: plain, casual, hesitant, impatient, fast, slow.
With --out, writes DIR/<name or hash>.wav and appends one JSON line per item to DIR/index.jsonl, including the
pronunciation self-check (skip it with --no-check). Jobs may carry "keywords" for the check.
ElevenLabs items not yet cached are counted first; the run stops if they would exceed the character budget, and the
account's character count is printed before and after.
"""

import argparse
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from . import audio as au
from .bank import VoiceBank
from .style import Style

STYLES = {
    "plain": Style(),
    "casual": Style(disfluency=0.4),
    "hesitant": Style(disfluency=0.7, emotion="hesitant"),
    "impatient": Style(rate=1.1, emotion="impatient"),
    "fast": Style(rate=1.25),
    "slow": Style(rate=0.85),
}


def read_lines(source: str):
    if source == "common":
        return json.loads(Path(__file__).with_name("lines.json").read_text())
    if source == "tasks":
        from closed_loop.tasks import TASKS

        lines: dict[str, list[str]] = {}
        for task in TASKS.values():
            for text in (task.utterance, task.cue):
                if text and text not in lines.setdefault(task.lang, []):
                    lines[task.lang].append(text)
        return lines
    return json.loads(Path(source).read_text())


def expand(args, bank: VoiceBank) -> list[dict]:
    if args.jobs:
        return json.loads(Path(args.jobs).read_text())
    lines = read_lines(args.lines)
    jobs = []
    for voice_id in args.voices.split(","):
        voice = bank.get(voice_id)
        texts = lines if isinstance(lines, list) else lines.get(voice.lang, [])
        for style in args.styles.split(","):
            jobs += [{"voice": voice_id, "text": t, "style": asdict(STYLES[style])} for t in texts]
    return jobs


def uncached_elevenlabs_chars(bank: VoiceBank, jobs: list[dict]) -> int:
    total = 0
    for job in jobs:
        voice = bank.get(job["voice"])
        if voice.engine.startswith("elevenlabs"):
            total += sum(len(s) for s in voice.missing_segments(job["text"], Style(**job.get("style", {}))))
    return total


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("jobs", nargs="?")
    parser.add_argument("--lines")
    parser.add_argument("--voices")
    parser.add_argument("--styles", default="plain")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--bank")
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--batch", type=int, default=1)
    parser.add_argument("--no-check", action="store_true")
    args = parser.parse_args()
    bank = VoiceBank.load(args.bank, check=not args.no_check)
    jobs = expand(args, bank)
    chars = uncached_elevenlabs_chars(bank, jobs)
    if chars:
        from .engines import elevenlabs

        ledger = next(v._engine.ledger for v in bank.voices if v.engine.startswith("elevenlabs"))
        sub = elevenlabs.subscription()
        print(f"elevenlabs: {chars} new characters; ledger {ledger.used()}/{ledger.budget}; account {sub['character_count']}/{sub['character_limit']}", flush=True)
        if ledger.used() + chars > ledger.budget or sub["character_count"] + chars > sub["character_limit"]:
            sys.exit("elevenlabs: not enough budget for this run")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    index = (args.out / "index.jsonl").open("a") if args.out else None

    def run(job: dict) -> dict:
        voice = bank.get(job["voice"])
        style = Style(**job.get("style", {}))
        start = time.time()
        audio, check = voice.render(job["text"], style, tuple(job.get("keywords", ())))
        row = {"voice": voice.id, "engine": voice.engine, "text": job["text"], "style": asdict(style), "spoken": voice.spoken(job["text"], style),
               "seconds": round(len(audio) / au.RATE, 3), "synth_s": round(time.time() - start, 3), "check": check.to_json()}
        if args.out:
            name = job.get("name") or hashlib.sha1(json.dumps([voice.id, job["text"], row["style"]], ensure_ascii=False).encode()).hexdigest()[:16]
            au.write_wav(args.out / f"{name}.wav", audio)
            row["file"] = f"{name}.wav"
        return row

    if args.batch > 1:
        groups: dict = {}
        for job in jobs:
            groups.setdefault((job["voice"], json.dumps(job.get("style", {}), sort_keys=True)), []).append(job["text"])
        for (voice_id, style), texts in groups.items():
            start = time.time()
            n = bank.get(voice_id).prefetch(texts, Style(**json.loads(style)), args.batch)
            print(f"{voice_id}: {n} segments in {time.time() - start:.1f}s", flush=True)

    done = 0
    with ThreadPoolExecutor(args.threads) as pool:
        for row in pool.map(run, jobs):
            done += 1
            if index:
                index.write(json.dumps(row, ensure_ascii=False) + "\n")
                index.flush()
            if done % 50 == 0 or done == len(jobs):
                print(f"{done}/{len(jobs)}", flush=True)
    if chars:
        print(f"elevenlabs: account {elevenlabs.subscription()['character_count']} after the run", flush=True)


if __name__ == "__main__":
    main()
