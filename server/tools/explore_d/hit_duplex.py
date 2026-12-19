"""Click hit rate and timing of a duplex `StreamingBackend` on the synthetic page set of ground_cases.py.

    python hit_duplex.py BACKEND OUT.jsonl [--variants 6] [--zh] [--limit N] [--gander-mode tools|text]

BACKEND is `minicpm` or `gander`; paths come from SD_MINICPM_MODEL, SD_GANDER_THINKER and SD_GANDER_REPO.
Each case renders one page, speaks the instruction after `lead` silent units and feeds the same frame every unit. A hit
is the first click command landing inside the target box. `--summary OUT.jsonl ...` prints the table with Wilson 95% intervals.
"""

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
import ground_cases
import scene
from sd_server.model.backend import Listening, Text, TurnEnd
from sd_server.model.commandlang import CommandParser, FrameRef
from sd_server.model.prompt import SYSTEM_PROMPT
from stats import fmt

ZH = {"Submit": "提交", "Cancel": "取消", "OK": "确定", "Help": "帮助"}
ZH_COLOR = {"Submit": "蓝色", "Cancel": "灰色", "OK": "蓝色", "Help": "灰色"}


def speech_for(text: str, voice: str, clips: str | None) -> np.ndarray:
    if clips:
        index = json.loads((Path(clips) / "clips.json").read_text())
        return scene.load_audio(str(Path(clips) / index[text]))
    return scene.speak(text, voice=voice)


def utterance(case: dict, zh: bool) -> tuple[str, str]:
    if case["set"] == "screenspot":
        return f"Please click on: {case['target']}.", "en-us"
    if case["set"] == "desktop":
        return f"Please click {case['target']}.", "en-us"
    label = case["target"].split()[-2]
    if zh:
        return f"请点击{ZH_COLOR[label]}的{ZH[label]}按钮。", "cmn"
    return f"Please click {case['target']}.", "en-us"


def make_backend(name: str, gander_mode: str):
    if name.startswith("openai"):
        from sd_server.model.openai_chat import OpenAIChat
        from sd_server.model.turn import TurnBackend

        return TurnBackend(OpenAIChat(os.environ.get("SD_OPENAI_URL", "http://127.0.0.1:8000/v1"), os.environ["SD_OPENAI_MODEL"],
                                      temperature=float(os.environ.get("SD_TEMPERATURE", "0.2")), extra=json.loads(os.environ.get("SD_OPENAI_EXTRA", "{}"))))
    if name in ("gemma", "roma"):
        from sd_server.model.hf_turn import HFOmni
        from sd_server.model.turn import TurnBackend

        return TurnBackend(HFOmni(os.environ["SD_HF_MODEL"], kind=name, temperature=float(os.environ.get("SD_TEMPERATURE", "0.2"))))
    if name == "minicpm":
        from fast_minicpm import FastMiniCPM

        return FastMiniCPM(os.environ["SD_MINICPM_MODEL"])
    from sd_server.model.gander import GanderBackend

    return GanderBackend(os.environ["SD_GANDER_THINKER"], os.environ["SD_MINICPM_MODEL"], os.environ["SD_GANDER_REPO"], mode=gander_mode)


def gpu_used_mb() -> int:
    import subprocess

    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout
    return int(out.split()[0])


def run_case(backend, image, speech: np.ndarray, box: list[int] | None, size: tuple[int, int], prompt: str, lead: int, tail: int, settle: int) -> dict:
    audio = np.concatenate([np.zeros(lead * 16000, np.float32), speech, np.zeros(tail * 16000, np.float32)])
    units = len(audio) // 16000
    speech_end_unit = lead + int(np.ceil(len(speech) / 16000))
    backend.reset(prompt)
    parser = CommandParser()
    frame = FrameRef(1, size[0], size[1])
    rows, commands, first_click, first_ready_unit, stop_at = [], [], None, None, None
    for unit in range(units):
        chunk = audio[unit * 16000:(unit + 1) * 16000]
        t0 = time.perf_counter()
        backend.prefill(chunk, image, time.time())
        t1 = time.perf_counter()
        events = list(backend.generate())
        t2 = time.perf_counter()
        updates = []
        for event in events:
            if isinstance(event, Text):
                updates += parser.feed(event.text, frame)
            elif isinstance(event, TurnEnd):
                updates += parser.finish_line()
        ready = [u["command"] for u in updates if u["op"] == "ready"]
        for command in ready:
            commands.append({"unit": unit, **command})
            if first_ready_unit is None:
                first_ready_unit = unit
            if first_click is None and command["type"] == "computer.click":
                first_click = {"unit": unit, "at": command["at"], "button": command.get("button")}
        inner = {k: v for k, v in getattr(backend, "last_generate", {}).items() if k in ("first_piece_ms", "total_ms")}
        rows.append({"unit": unit, "listen": any(isinstance(e, Listening) for e in events), "text": "".join(e.text for e in events if isinstance(e, Text)),
                     "prefill_ms": (t1 - t0) * 1000, "generate_ms": (t2 - t1) * 1000, "ready": ready, **inner})
        if first_ready_unit is not None and stop_at is None:
            stop_at = unit + settle
        if stop_at is not None and unit >= stop_at:
            break
    hit = None
    if first_click and box:
        x, y = first_click["at"]
        hit = box[0] <= x <= box[2] and box[1] <= y <= box[3]
        first_click["miss_px"] = max(box[0] - x, x - box[2], box[1] - y, y - box[3], 0)
        raw = (x * 1000 / size[0], y * 1000 / size[1])
        first_click["raw"] = [round(raw[0]), round(raw[1])]
        first_click["hit_if_pixels"] = box[0] <= raw[0] <= box[2] and box[1] <= raw[1] <= box[3]
    return {"hit": hit, "clicked": first_click is not None, "first_click": first_click, "commands": commands, "speech_end_unit": speech_end_unit,
            "first_ready_unit": first_ready_unit, "units": rows, "rejected": parser.rejected, "gpu_used_mb": gpu_used_mb()}


def build_cases(kind: str, cases_dir: Path, variants: int, per_group: int, screenspot: str | None, native: bool) -> list[dict]:
    if kind == "synth":
        return ground_cases.synth_cases(cases_dir, variants)
    import random

    pool = ground_cases.desktop_cases(cases_dir, 3) if kind == "desktop" else ground_cases.screenspot_cases(cases_dir, Path(screenspot), per_group, native)
    random.Random(5).shuffle(pool)
    counts: dict[str, int] = {}
    cases = []
    for case in pool:
        if counts.get(case["group"], 0) < per_group:
            counts[case["group"]] = counts.get(case["group"], 0) + 1
            cases.append(case)
    return cases


def run(args) -> None:
    import tempfile

    cases_dir = Path(tempfile.mkdtemp(prefix="hitcases_"))
    cases = build_cases(args.set, cases_dir, args.variants, args.per_group, args.screenspot, args.native)
    if args.limit:
        cases = cases[:args.limit]
    started = time.perf_counter()
    backend = make_backend(args.backend, args.gander_mode)
    load_s = time.perf_counter() - started
    loaded_mb = gpu_used_mb()
    prompt = Path(args.prompt).read_text() if args.prompt else SYSTEM_PROMPT
    print(f"loaded in {load_s:.1f}s, gpu used {loaded_mb} MB", flush=True)
    from PIL import Image

    with open(args.out, "w") as sink:
        sink.write(json.dumps({"meta": {"backend": args.backend, "mode": args.gander_mode, "zh": args.zh, "set": args.set, "clips": args.clips, "load_s": load_s, "loaded_gpu_mb": loaded_mb, "cases": len(cases)}}) + "\n")
        for case in cases:
            text, voice = utterance(case, args.zh)
            image = Image.open(cases_dir / case["image"]).convert("RGB")
            speech = speech_for(text, voice, args.clips)
            result = run_case(backend, image, speech, case["box"], tuple(case["size"]), prompt, args.lead, args.tail, args.settle)
            row = {**{k: case[k] for k in ("id", "group", "target", "box", "size")}, "utterance": text, **result}
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            sink.flush()
            print(case["id"], "HIT" if result["hit"] else ("miss" if result["clicked"] else "no-click"), result["first_click"], flush=True)
        sink.write(json.dumps({"peak_gpu_mb": gpu_used_mb()}) + "\n")


def load(path: str) -> tuple[dict, list[dict]]:
    meta, rows = {}, []
    for line in Path(path).read_text().splitlines():
        row = json.loads(line)
        if "meta" in row:
            meta.update(row["meta"])
        elif "id" in row:
            rows.append(row)
        else:
            meta.update(row)
    return meta, rows


def summary(paths: list[str]) -> None:
    for path in paths:
        meta, rows = load(path)
        print(f"== {path}: {meta}")
        def line(label: str, group: list[dict]) -> None:
            if not group:
                return
            hits = sum(1 for r in group if r["hit"])
            px = sum(1 for r in group if r["clicked"] and r["first_click"]["hit_if_pixels"])
            clicked = sum(1 for r in group if r["clicked"])
            lat = [r["first_click"]["unit"] - r["speech_end_unit"] for r in group if r["clicked"]]
            miss = [r["first_click"]["miss_px"] for r in group if r["clicked"] and not r["hit"]]
            print(f"  {label:26s} hit {fmt(hits, len(group))}  (as pixels {fmt(px, len(group))})  clicked {clicked}/{len(group)}  first-click units after speech p50 {statistics.median(lat) if lat else '-'}  miss px p50 {statistics.median(miss) if miss else '-'}")
        line("ALL", rows)
        for g in sorted({r["group"] for r in rows}):
            line(g, [r for r in rows if r["group"] == g])
        pre = [u["prefill_ms"] for r in rows for u in r["units"]]
        gen_l = [u["generate_ms"] for r in rows for u in r["units"] if u["listen"]]
        gen_s = [u["generate_ms"] for r in rows for u in r["units"] if not u["listen"]]
        med = lambda v: f"{statistics.median(v):.0f}" if v else "-"
        print(f"  units {len(pre)}  prefill p50 {med(pre)} ms  generate listening p50 {med(gen_l)} ms (n={len(gen_l)})  generate active p50 {med(gen_s)} ms (n={len(gen_s)})  gpu used {(meta.get('peak_gpu_mb') or meta.get('peak_gb', 0) * 1024) / 1024:.1f} GB (nvidia-smi whole card, or torch peak in old files)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", nargs="+")
    parser.add_argument("backend", nargs="?")
    parser.add_argument("out", nargs="?")
    parser.add_argument("--variants", type=int, default=6)
    parser.add_argument("--zh", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--set", choices=["synth", "desktop", "screenspot"], default="synth")
    parser.add_argument("--per-group", type=int, default=20)
    parser.add_argument("--lead", type=int, default=2)
    parser.add_argument("--tail", type=int, default=10)
    parser.add_argument("--settle", type=int, default=2)
    parser.add_argument("--prompt")
    parser.add_argument("--clips")
    parser.add_argument("--screenspot")
    parser.add_argument("--native", action="store_true")
    parser.add_argument("--gander-mode", default="tools")
    args = parser.parse_args()
    summary(args.summary) if args.summary else run(args)


if __name__ == "__main__":
    main()
