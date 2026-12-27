"""The steps that need a browser: looking for faults, judging the pictures, proving the goals and playing the tasks.

The pages were written by a model, so they stay in a container without a network.
"""

import json
import shutil
from collections import Counter
from pathlib import Path

from sd_server.native.format import Codec

from .agree import claims
from .contained import contained
from .design import ASK, fill, wanted
from .model import Model
from .page import brands, chosen, improved, page
from .steps import Row, after_goals, last

REPAIRS, JUDGED = 3, 2
FATAL = {"start", "error", "state", "forbidden", "typing", "choice", "handler", "modal", "few", "brand", "overlap", "layer", "empty", "place", "style", "twice", "wrap", "blank", "lost"}
WEIGHT = {"start": 100, "style": 30}
FEW, LEFT, ROUNDS = 1, 2, 3
TASKS = 10
SMALL = 48
SPARE = 22
SOUND = {"styled": "yes", "arranged": "yes", "sizes": "yes", "overlap": "no"}
VERDICT = {"type": "object", "required": ["worst", *SOUND], "additionalProperties": False, "properties": {"worst": {"type": "string", "maxLength": 200}} | {name: {"enum": ["yes", "no"]} for name in SOUND}}


def rare(task: Row, screen: list[float]) -> bool:
    """Whether a task needs what sessions seldom have: scrolling, a double click, or a small control, which mostly has a picture and no words."""
    def small(box: list[int]) -> bool:
        return all((box[side + 2] - box[side]) * screen[side] / 1000 <= SMALL for side in (0, 1))

    return any(line["kind"] == "scroll" or line.get("count") == 2 or line["kind"] == "click" and small(line["box"]) for line in task["log"])


def unseen(task: Row) -> bool:
    """Whether what a task is about can't be seen on its first screen."""
    return bool(task.get("hidden")) or task.get("first") in ("scroll", "tab or sidebar", "date or page") or any(line["kind"] == "scroll" for line in task["log"])


def without(app: Path, out: Path, cpus: str) -> Counter:
    """Looks for the entry that a task is about in the application without this entry (absent.py), for all tasks that need one entry which can't be seen at first."""
    said = {task["id"] for task in last(app).get("said", []) if "request" in task}
    rows = [json.loads(line) for name in ("tasks", "versions") if (path := app / "play" / f"{name}.jsonl").exists() for line in path.read_text(encoding="utf-8").splitlines()]
    rows = [task for task in rows if task["id"] in said and len(task["goals"]) == 1 and not task["look"] and unseen(task)]
    if not rows:
        return Counter()
    (out / "play").mkdir(parents=True)
    for name in ("app.html", "design.json", "goals.json", "pieces.json"):
        shutil.copyfile(app / name, out / name)
    (out / "twins.jsonl").write_text("".join(json.dumps(task, ensure_ascii=False) + "\n" for task in rows), encoding="utf-8")
    bad = contained("absent.py", out, out / "play", "1", seconds=900, cpus=cpus)
    sought = out / "play" / "sought.json"
    return Counter(json.loads(sought.read_text(encoding="utf-8")) if sought.exists() else {bad[-200:]: 1})


class Trying:
    def __init__(self, judge: Model, icons: Path, codec: Codec, count: int, cpus: str):
        self.judge_, self.icons, self.codec, self.count, self.cpus = judge, icons, codec, count, cpus

    def save(self, folder: Path, row: Row) -> None:
        plan = row["design"]
        (folder / "design.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
        icons = chosen(json.loads((self.icons / f"{plan['icons']}.json").read_text(encoding="utf-8")), plan)
        (folder / "app.html").write_text(page(row["css"], row["js"], plan, icons), encoding="utf-8")

    def mend(self, folder: Path, row: Row, out: Path) -> Row:
        (folder / "draft.json").write_text(json.dumps({key: row[key] for key in ("css", "js", "answer")}, ensure_ascii=False), encoding="utf-8")
        contained("mend_app.py", folder, out, seconds=60, cpus=self.cpus)
        return json.loads((out / "mended.json").read_text(encoding="utf-8"))

    def inspect(self, folder: Path, out: Path) -> Row:
        (out / "look.json").unlink(missing_ok=True)
        bad = contained("inspect_app.py", folder, out, seconds=120, cpus=self.cpus)
        return json.loads((out / "look.json").read_text(encoding="utf-8")) if (out / "look.json").exists() else {"problems": [["start", f"the page does not answer {bad[-200:]}"]], "screens": []}

    def examine(self, folder: Path, row: Row, out: Path) -> Row:
        self.save(folder, row)
        found = self.inspect(folder, out)
        named = brands(row["js"])
        problems = found["problems"] + ([["brand", f"real brands or products are named: {', '.join(named[:12])}. Put invented names in their place"]] if named else [])
        score = sum(WEIGHT.get(kind, 10 if kind in FATAL else 1) for kind, _ in problems)
        return {"score": score, "css": row["css"], "js": row["js"], "problems": problems, "screens": len(found["screens"]), "controls": len(found.get("controls", {})), "map": found.get("map", ""), "longest": found.get("longest", 0)} | {key: found.get(key, []) for key in ("unmarked", "better", "faulty")}

    def look(self, folder: Path, row: Row) -> Row:
        out = folder / "look"
        out.mkdir(exist_ok=True)
        if row.get("answer"):
            row |= self.mend(folder, row, out) | {"answer": None}
        this = last = self.examine(folder, row, out)
        for _ in range(ROUNDS):
            for css, js in improved(this["css"], this["js"], this):
                last = self.examine(folder, row | {"css": css, "js": js}, out)
                if last["score"] < this["score"]:
                    this = last
                    break
            else:
                break
        best = row["best"] if row.get("best") and "longest" in row["best"] and row["best"]["score"] < this["score"] else this
        if best["js"] != last["js"] or best["css"] != last["css"]:
            best = self.examine(folder, row | {key: best[key] for key in ("css", "js")}, out)
        done = {"answer": None, "best": best, "fitted": row.get("fitted"), "history": [*row.get("history", []), dict(Counter(kind for kind, _ in this["problems"]))]} | {key: best[key] for key in ("css", "js", "problems", "screens", "controls", "map", "longest")}
        left = Counter(kind for kind, _ in best["problems"])
        if left["start"] and row["repairs"] and not row.get("again"):
            return done | {"next": "write", "again": True, "best": None}
        if not left or not FATAL & left.keys() and left.total() <= (FEW if row["repairs"] < REPAIRS else LEFT):
            return done | {"next": "goals" if row.get("grown") else "judge"}
        return done | ({"next": "repair"} if row["repairs"] < REPAIRS else {"next": "dropped", "why": f"still broken: {dict(left)}"})

    def judge(self, folder: Path, row: Row) -> Row:
        self.save(folder, row)
        plan = row["design"]
        said = self.judge_.ask(fill(ASK["judge"], purpose=plan["purpose"], look=plan["look"].replace("_", " ")), images=(folder / "look" / "judge.png",), schema=VERDICT, temperature=0, tokens=400)
        done = {"judged": row["judged"] + 1, "verdicts": [*row.get("verdicts", []), said]}
        if any(said[name] != sound for name, sound in SOUND.items()):
            if row["judged"] + 1 >= JUDGED:
                return done | {"next": "dropped", "why": f"looks broken: {said['worst']}"}
            return done | {"next": "repair", "repairs": REPAIRS - 1, "problems": [*row["problems"], ["look", f"seen by somebody who looked at the first screen: {said['worst']}"]], "best": None}
        return done | {"next": "goals" if row.get("grown") or row.get("longest", 0) > 0.8 * wanted(plan) else "grow"}

    def prove(self, folder: Path, row: Row) -> Row:
        self.save(folder, row)
        (folder / "goals.json").write_text(json.dumps(row["goals"], ensure_ascii=False), encoding="utf-8")
        out = folder / "play"
        out.mkdir(exist_ok=True)
        (out / "proof.json").unlink(missing_ok=True)
        bad = contained("play_app.py", folder, out, "0", "0", seconds=120, cpus=self.cpus)
        proof = json.loads((out / "proof.json").read_text(encoding="utf-8")) if (out / "proof.json").exists() else {"problem": f"the program ended: {bad[-200:]}", "goals": []}
        good = sum(bool(goal["cases"]) for goal in proof["goals"])
        short = {key: value for key, value in proof.items() if key != "first"} | {"goals": [goal | {"cases": len(goal["cases"])} for goal in proof["goals"]]}
        then = after_goals(good, row["asked"])
        return {"proof": short, "proofs": [*row.get("proofs", []), [good, len(proof["goals"])]], "claims": claims(proof) if then["next"] == "agree" else []} | then

    def play(self, folder: Path, row: Row) -> Row:
        """What is typed has to fit into the answers of the model, so a long text is typed in several pieces, with a picture after each."""
        out = folder / "play"
        (folder / "goals.json").write_text(json.dumps(row["goals"], ensure_ascii=False), encoding="utf-8")
        proof = json.loads((out / "proof.json").read_text(encoding="utf-8"))
        typed = {text for goal in proof["goals"] for case in goal["cases"] for text in case["typed"]}
        (folder / "pieces.json").write_text(json.dumps({text: [piece.text for piece in self.codec.cut_text(text, spare=SPARE)] for text in typed}, ensure_ascii=False), encoding="utf-8")
        bad = contained("play_app.py", folder, out, str(self.count), "1", seconds=1500, cpus=self.cpus)
        played = json.loads((out / "played.json").read_text(encoding="utf-8")) if (out / "played.json").exists() else {"problem": bad[-300:]}
        tasks = [json.loads(line) for line in (out / "tasks.jsonl").read_text(encoding="utf-8").splitlines()] if (out / "tasks.jsonl").exists() else []
        if len(tasks) < TASKS:
            return {"played": played, "next": "dropped", "why": f"only {len(tasks)} tasks could be played: {played}"}
        return {"played": played, "next": "say", "tasks": [{key: task[key] for key in ("id", "asked", "same", "others", "typed", "screen", "inputs")} | {"rare": rare(task, row["design"]["screen"])} for task in tasks]}
