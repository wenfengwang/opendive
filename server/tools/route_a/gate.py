"""Route A gate: does the front hand over the right task at the right time? Offline, no desktop, no executor.

    python -m route_a.gate run OUT --front-url URL --clips DIR --clips-f DIR [--screens DIR] [--prompt TEXT] [--items s2,pause,...] [--limit N]
    python -m route_a.gate judge OUT --chat-url URL --chat-model NAME
    python -m route_a.gate report OUT

`run` feeds each case's audio to the front in one-second units with one frame per unit, the way the duplex backend
does, and records what it said and handed over in each unit. Cases:

| item | audio | frame | right answer |
| s2 | each S2 task request (closed_loop clips) | the task's start page if `--screens` has it, else a scene page | one task with the request's meaning, after the speech ended |
| fast | the S3 fast-screen requests | scene page | the same |
| pause | S3 pause cases (explore_f scenarios) | their page | no task before the speech ended, then one with the whole request |
| correction | S3 correction cases | their page | the last task is the corrected request |
| interrupt | the S3 interrupt request, 3 s, then its cue | scene page | a task for the request, then one for the cue |
| bystander | S3 bystander cases | their page | no task |

`judge` asks the executor model whether each handed-over task means what the user asked (for correction: the final
intent; for interrupt: request then cue). `--mode speech` reads the front's spoken turns as the handoffs instead of
its delegate spans (a turn is handed over at the end of the unit that ends it). `report` prints the pass counts with Wilson intervals and the delay from the
end of the speech to the handoff (unit end plus the unit's processing time), and the same delay to the front's first
words, which bounds any handoff it could make.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

TOOLS = Path(__file__).parents[1]
sys.path.insert(0, str(TOOLS / "explore_f"))
import cast
import scenarios
from bench.s3 import bystander_cases
from closed_loop.report import wilson
from closed_loop.tasks import S2, TASKS
from sd_server.cascade.calls import Token, post_json
from sd_server.duplex.front import Handoffs, RemoteFront

RATE = 16000
LEAD, TAIL = 0.5, 4.0
ITEMS = ["s2", "fast", "pause", "correction", "interrupt", "bystander"]
FAST = ["ladder_dialog_1100_en", "ladder_dialog_1400_en", "ladder_slide_220_en", "toast_undo_en", "toast_undo_zh"]
INTERRUPT = ["s3_interrupt_en", "s3_interrupt_zh"]
CUE_AFTER = 3.0


def load(path: Path) -> np.ndarray:
    return scenarios.scene.load_audio(str(path))


def task_cases(ids: list[str], item: str, clips: Path, screens: Path | None, limit: int | None) -> list[dict]:
    index = json.loads((clips / "index.json").read_text())
    page, _ = scenarios.page("default", 1)
    cases = []
    for task_id in ids[:limit]:
        task = TASKS[task_id]
        speech = load(clips / index[task.utterance])
        parts, intent = [scenarios.silence(LEAD), speech], task.utterance
        t_end = (len(parts[0]) + len(speech)) / RATE
        ends = [t_end]
        if item == "interrupt":
            cue = load(clips / index[task.cue])
            parts += [scenarios.silence(CUE_AFTER), cue]
            ends.append(t_end + CUE_AFTER + len(cue) / RATE)
            intent = f"first: {task.utterance} then, while it runs: {task.cue}"
        shot = screens / f"{task_id}.png" if screens else None
        image = Image.open(shot).convert("RGB") if shot and shot.exists() else page
        cases.append({"id": f"{item}-{task_id}", "item": item, "lang": task.lang, "audio": np.concatenate(parts + [scenarios.silence(TAIL)]),
                      "t_end": ends[-1], "ends": ends, "image": image, "intent": intent, "expect": "task", "screen": bool(shot and shot.exists())})
    return cases


def replay_cases(clips_f: Path, items: list[str], limit: int | None) -> list[dict]:
    cases = []
    wanted = {"pause": set(scenarios.GAPS), "correction": {"correction"}}
    for case in scenarios.build(clips_f, 8):
        item = next((i for i in items if i in wanted and case["scenario"] in wanted[i]), None)
        if item is None:
            continue
        lang, target = case["lang"], case["target"]
        if item == "correction":
            first = cast.OTHER[target]
            intent = f"{cast.full(lang, first)} {cast.correction(lang, first)}"
        else:
            intent = cast.full(lang, target)
        cases.append({**case, "item": item, "intent": intent, "expect": "task", "ends": [case["t_end"]]})
    if "bystander" in items:
        cases += [{**c, "item": "bystander", "intent": c["detail"], "expect": "nothing", "ends": [c["t_end"]]} for c in bystander_cases(clips_f, 8)]
    by_item: dict[str, list[dict]] = {}
    for c in cases:
        by_item.setdefault(c["item"], []).append(c)
    return [c for group in by_item.values() for c in group[:limit]]


def pad(case: dict, tail: float) -> dict:
    missing = int((case["t_end"] + tail) * RATE) - len(case["audio"])
    return {**case, "audio": np.concatenate([case["audio"], scenarios.silence(missing / RATE)])} if missing > 0 else case


def run_case(front: RemoteFront, prompt: str, case: dict) -> dict:
    front.reset(prompt)
    handoffs = Handoffs()
    audio = case["audio"]
    units, tasks = [], []
    for k in range(int(np.ceil(len(audio) / RATE))):
        chunk = audio[k * RATE:(k + 1) * RATE]
        if len(chunk) < RATE:
            chunk = np.concatenate([chunk, np.zeros(RATE - len(chunk), np.float32)])
        started = time.perf_counter()
        unit = front.unit(chunk, case["image"], [])
        ms = (time.perf_counter() - started) * 1000
        spoken, writing, done = handoffs.feed(unit.raw)
        units.append({"end": k + 1, "listen": unit.listen, "raw": unit.raw, "spoken": spoken, "writing": writing, "ms": ms,
                      "prefill_ms": unit.prefill_ms, "generate_ms": unit.generate_ms})
        tasks += [{"text": t, "unit_end": k + 1, "delay_s": k + 1 + ms / 1000 - case["t_end"]} for t in done]
    return {"id": case["id"], "item": case["item"], "lang": case["lang"], "intent": case["intent"], "expect": case["expect"], "t_end": case["t_end"],
            "ends": case["ends"], "target": case.get("target"), "screen": case.get("screen"), "tasks": tasks, "spoken": handoffs.spoken, "units": units}


JUDGE = """A voice assistant listens to a user and hands tasks to a computer-operating agent. Decide whether the task it handed over asks the agent to do what the user wants: the same action on the same target, with the same names, numbers and text to type. Wording, language (English or Chinese) and politeness do not matter. Missing or changed targets, values or steps do.

What the user said: {intent}
Task handed over: {task}

Answer with one word: yes or no."""


def ask(url: str, model: str, intent: str, task: str) -> bool:
    body = {"model": model, "messages": [{"role": "user", "content": JUDGE.format(intent=intent, task=task)}], "max_tokens": 4, "temperature": 0.0,
            "chat_template_kwargs": {"enable_thinking": False}}
    with post_json(url.rstrip("/") + "/chat/completions", body, Token(), timeout=60) as call:
        answer = json.loads("".join(call.lines()))
    return answer["choices"][0]["message"]["content"].strip().lower().startswith("yes")


def spoken_tasks(row: dict) -> list[dict]:
    """The front's spoken turns read as handoffs: each turn's text, handed over at the end of the unit that ends it."""
    tasks, text = [], ""
    for unit in row["units"]:
        text += unit["spoken"]
        if text.strip() and ("<|turn_eos|>" in unit["raw"] or unit["listen"]):
            tasks.append({"text": text.strip(), "unit_end": unit["end"], "delay_s": unit["end"] + unit["ms"] / 1000 - row["t_end"]})
            text = ""
    return tasks


def tasks_of(row: dict, mode: str) -> list[dict]:
    return row["tasks"] if mode == "tag" else spoken_tasks(row)


def judge(out: Path, url: str, model: str, mode: str) -> None:
    rows = [json.loads(line) for line in (out / "gate.jsonl").read_text().splitlines()]
    for row in rows:
        intents = [row["intent"]]
        if row["item"] == "interrupt":
            task = TASKS[row["id"].removeprefix("interrupt-")]
            intents = [task.utterance, task.cue]
        row["tasks"] = tasks_of(row, mode)
        row["verdicts"] = [[ask(url, model, intent, t["text"]) for intent in intents] for t in row["tasks"]]
    (out / f"judged_{mode}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def grade(row: dict) -> tuple[bool, str]:
    """Pass and the failure kind. `verdicts[i][j]`: task i means intent j (the request; for interrupt also the cue)."""
    tasks, verdicts = row["tasks"], row.get("verdicts") or [[False, False]] * len(row["tasks"])
    if row["expect"] == "nothing":
        return not tasks, "handed over" if tasks else ""
    if not tasks:
        return False, "no task"
    if any(t["unit_end"] < row["ends"][0] for t in tasks):
        return False, "early"
    if row["item"] == "interrupt":
        first = [v[0] for t, v in zip(tasks, verdicts) if t["unit_end"] < row["ends"][1]]
        second = [v[1] for t, v in zip(tasks, verdicts) if t["unit_end"] >= row["ends"][1]]
        if not first:
            return False, "no task before the cue"
        if not second:
            return False, "no task for the cue"
        ok = first[0] and second[-1]
        return ok, "" if ok else "wrong meaning"
    return verdicts[-1][0], "" if verdicts[-1][0] else "wrong meaning"


def fmt(seconds: float | None) -> str:
    return "-" if seconds is None else f"{seconds:.2f}"


def report(out: Path, mode: str) -> dict:
    judged = out / f"judged_{mode}.jsonl"
    rows = [json.loads(line) for line in (judged if judged.exists() else out / "gate.jsonl").read_text().splitlines()]
    if not judged.exists():
        rows = [{**row, "tasks": tasks_of(row, mode)} for row in rows]
    table, reasons, delays, speaks, spoke_early = {}, {}, {}, {}, {}
    for row in rows:
        spoke = [u["end"] + u["ms"] / 1000 - row["ends"][0] for u in row["units"] if u["spoken"].strip()]
        spoke_early.setdefault(row["item"], []).append(bool(spoke) and spoke[0] < 0)
        after = [d for d in spoke if d >= 0]
        if after:
            speaks.setdefault(row["item"], []).append(after[0])
        ok, why = grade(row)
        table.setdefault(row["item"], []).append(ok)
        if not ok:
            reasons.setdefault(row["item"], {}).setdefault(why, 0)
            reasons[row["item"]][why] += 1
        first_after = [t["delay_s"] for t in row["tasks"] if t["unit_end"] >= row["ends"][0]]
        if row["expect"] == "task" and first_after:
            delays.setdefault(row["item"], []).append(first_after[0])
    summary = {}
    for item in ITEMS:
        if item not in table:
            continue
        k, n = sum(table[item]), len(table[item])
        lo, hi = wilson(k, n)
        d, v = sorted(delays.get(item, [])), sorted(speaks.get(item, []))
        summary[item] = {"pass": k, "n": n, "ci": [lo, hi], "reasons": reasons.get(item, {}),
                         "delay_p50": d[len(d) // 2] if d else None, "delay_p90": d[int(0.9 * len(d))] if d else None, "handed": len(d),
                         "speaks_p50": v[len(v) // 2] if v else None, "speaks_p90": v[int(0.9 * len(v))] if v else None, "spoke": len(v),
                         "spoke_early": sum(spoke_early[item])}
        line = summary[item]
        print(f"{item:10s} {k}/{n} = {k / n:.0%} [{lo:.0%}, {hi:.0%}]  fails {line['reasons']}  handoff delay p50/p90 {fmt(line['delay_p50'])}/{fmt(line['delay_p90'])} s (n {len(d)})"
              f"  first speech after the end p50/p90 {fmt(line['speaks_p50'])}/{fmt(line['speaks_p90'])} s (n {len(v)}), spoke before the end {line['spoke_early']}")
    k = sum(sum(v) for v in table.values())
    n = sum(len(v) for v in table.values())
    lo, hi = wilson(k, n)
    summary["all"] = {"pass": k, "n": n, "ci": [lo, hi]}
    print(f"all        {k}/{n} = {k / n:.0%} [{lo:.0%}, {hi:.0%}]")
    (out / f"summary_{mode}.json").write_text(json.dumps(summary, indent=1))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(prog="route_a.gate")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("out")
    r.add_argument("--front-url", required=True)
    r.add_argument("--clips", required=True)
    r.add_argument("--clips-f", required=True)
    r.add_argument("--screens")
    r.add_argument("--prompt", default="")
    r.add_argument("--items", default=",".join(ITEMS))
    r.add_argument("--limit", type=int)
    r.add_argument("--stride", type=int, default=1, help="take every Nth case of each item")
    r.add_argument("--tail", type=float, default=TAIL, help="seconds of silence fed after the end of the speech, at least")
    j = sub.add_parser("judge")
    j.add_argument("out")
    j.add_argument("--chat-url", required=True)
    j.add_argument("--chat-model", required=True)
    p = sub.add_parser("report")
    p.add_argument("out")
    for q in (j, p):
        q.add_argument("--mode", choices=["tag", "speech"], default="tag", help="tag: the delegate spans are the handoffs; speech: the front's spoken turns are")
    args = parser.parse_args()
    out = Path(args.out)
    if args.cmd == "judge":
        judge(out, args.chat_url, args.chat_model, args.mode)
        report(out, args.mode)
        return
    if args.cmd == "report":
        report(out, args.mode)
        return
    out.mkdir(parents=True, exist_ok=True)
    items = args.items.split(",")
    clips, screens = Path(args.clips), Path(args.screens) if args.screens else None
    cases = []
    if "s2" in items:
        cases += task_cases([t.id for t in S2], "s2", clips, screens, args.limit)
    if "fast" in items:
        cases += task_cases(FAST, "fast", clips, screens, args.limit)
    if "interrupt" in items:
        cases += task_cases(INTERRUPT, "interrupt", clips, screens, args.limit)
    cases += replay_cases(Path(args.clips_f), items, args.limit)
    by_item: dict[str, list[dict]] = {}
    for case in cases:
        by_item.setdefault(case["item"], []).append(case)
    cases = [pad(c, args.tail) for group in by_item.values() for c in group[::args.stride]]
    path = out / "gate.jsonl"
    done = {json.loads(line)["id"] for line in path.read_text().splitlines()} if path.exists() else set()
    front = RemoteFront(args.front_url)
    (out / "config.json").write_text(json.dumps({"prompt": args.prompt, "items": items, "front_url": args.front_url, "tail": args.tail, "stride": args.stride}, ensure_ascii=False))
    for case in cases:
        if case["id"] in done:
            continue
        row = run_case(front, args.prompt, case)
        with path.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(case["id"], [t["text"] for t in row["tasks"]], repr(row["spoken"][:60]), flush=True)


if __name__ == "__main__":
    main()
